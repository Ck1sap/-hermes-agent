"""Tests for P1-P6 kanban system fixes.

Covers:
  P1 - subscribe parameter on create_task
  P2 - review-required blocked treated as done for promotion
  P3 - auto-dispatch after unblock
  P5 - rerun_task()
  P6 - parent workspace paths in worker context
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from hermes_cli import kanban_db as kb


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    """Isolated HERMES_HOME with an empty kanban DB."""
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    kb.init_db()
    return home


# ---------------------------------------------------------------------------
# P1: subscribe parameter on create_task
# ---------------------------------------------------------------------------

def test_create_task_with_subscribe(kanban_home):
    """create_task with subscribe dict creates notify_sub row."""
    with kb.connect() as conn:
        tid = kb.create_task(
            conn,
            title="subscribed task",
            assignee="alice",
            subscribe={
                "platform": "telegram",
                "chat_id": "12345",
                "thread_id": "67890",
            },
        )
        subs = kb.list_notify_subs(conn, task_id=tid)
    assert len(subs) == 1
    assert subs[0]["platform"] == "telegram"
    assert subs[0]["chat_id"] == "12345"
    assert subs[0]["thread_id"] == "67890"


def test_create_task_without_subscribe(kanban_home):
    """create_task without subscribe should not create notify_sub."""
    with kb.connect() as conn:
        tid = kb.create_task(conn, title="no sub", assignee="bob")
        subs = kb.list_notify_subs(conn, task_id=tid)
    assert len(subs) == 0


def test_create_task_subscribe_missing_required_skips(kanban_home):
    """subscribe dict without platform or chat_id should be skipped gracefully."""
    with kb.connect() as conn:
        tid = kb.create_task(
            conn,
            title="partial sub",
            assignee="carol",
            subscribe={"platform": "telegram"},  # missing chat_id
        )
        subs = kb.list_notify_subs(conn, task_id=tid)
    assert len(subs) == 0


def test_create_task_subscribe_with_user_id(kanban_home):
    """subscribe dict with user_id works."""
    with kb.connect() as conn:
        tid = kb.create_task(
            conn,
            title="user sub",
            assignee="dave",
            subscribe={
                "platform": "feishu",
                "chat_id": "oc_xxx",
                "user_id": "user_123",
            },
        )
        subs = kb.list_notify_subs(conn, task_id=tid)
    assert len(subs) == 1
    assert subs[0]["user_id"] == "user_123"


# ---------------------------------------------------------------------------
# P2: review-required blocked treated as done for promotion
# ---------------------------------------------------------------------------

def test_review_required_blocked_promotes_child(kanban_home):
    """Child of a review-required blocked parent should promote to ready."""
    with kb.connect() as conn:
        # Create parent and child
        parent = kb.create_task(conn, title="writer", assignee="writer")
        child = kb.create_task(
            conn, title="reviewer", assignee="reviewer", parents=[parent]
        )
        assert kb.get_task(conn, child).status == "todo"

        # Claim and block parent with review-required
        kb.claim_task(conn, parent)
        kb.block_task(conn, parent, reason="review-required: needs eyes")

        # The block_reason should be persisted
        pt = kb.get_task(conn, parent)
        assert pt.block_reason == "review-required: needs eyes"

        # recompute_ready should now promote the child
        promoted = kb.recompute_ready(conn)
        assert promoted >= 1
        assert kb.get_task(conn, child).status == "ready"


def test_non_review_required_blocked_does_not_promote(kanban_home):
    """Blocked parent with non-review-required reason should NOT promote child."""
    with kb.connect() as conn:
        parent = kb.create_task(conn, title="parent", assignee="p")
        child = kb.create_task(
            conn, title="child", assignee="c", parents=[parent]
        )
        assert kb.get_task(conn, child).status == "todo"

        kb.claim_task(conn, parent)
        kb.block_task(conn, parent, reason="waiting for credentials")

        pt = kb.get_task(conn, parent)
        assert pt.block_reason == "waiting for credentials"

        promoted = kb.recompute_ready(conn)
        # Child should NOT be promoted
        assert kb.get_task(conn, child).status == "todo"


def test_review_required_claim_task_allows_child(kanban_home):
    """claim_task should allow child when parent is review-required blocked."""
    with kb.connect() as conn:
        parent = kb.create_task(conn, title="parent", assignee="p")
        child = kb.create_task(
            conn, title="child", assignee="c", parents=[parent]
        )

        kb.claim_task(conn, parent)
        kb.block_task(conn, parent, reason="review-required: ok")
        kb.recompute_ready(conn)

        # Claim the child — should succeed
        claimed = kb.claim_task(conn, child)
        assert claimed is not None
        assert claimed.id == child
        assert claimed.status == "running"


def test_review_required_mixed_parents(kanban_home):
    """One parent done, one review-required blocked — child should promote."""
    with kb.connect() as conn:
        p1 = kb.create_task(conn, title="p1 done", assignee="a")
        p2 = kb.create_task(conn, title="p2 review", assignee="b")
        child = kb.create_task(
            conn, title="child", assignee="c", parents=[p1, p2]
        )
        assert kb.get_task(conn, child).status == "todo"

        # Complete p1
        kb.complete_task(conn, p1)

        # Block p2 with review-required
        kb.claim_task(conn, p2)
        kb.block_task(conn, p2, reason="review-required: mixed test")

        # Both parents are now "done-from-promotion-perspective"
        promoted = kb.recompute_ready(conn)
        assert promoted >= 1
        assert kb.get_task(conn, child).status == "ready"


def test_unblock_clears_block_reason(kanban_home):
    """Unblocking a task should clear its block_reason."""
    with kb.connect() as conn:
        tid = kb.create_task(conn, title="to block", assignee="x")
        kb.claim_task(conn, tid)
        kb.block_task(conn, tid, reason="review-required: test")

        pt = kb.get_task(conn, tid)
        assert pt.block_reason is not None

        kb.unblock_task(conn, tid)
        pt = kb.get_task(conn, tid)
        assert pt.block_reason is None


# ---------------------------------------------------------------------------
# P3: auto-dispatch after unblock
# ---------------------------------------------------------------------------

def test_unblock_ready_triggers_dispatch(kanban_home):
    """Unblocking a ready task should not raise and should transition."""
    with kb.connect() as conn:
        tid = kb.create_task(conn, title="ready after block", assignee="alice")
        kb.claim_task(conn, tid)
        kb.block_task(conn, tid, reason="test block")

        # Unblock should work (dispatch_once is best-effort, may fail silently)
        ok = kb.unblock_task(conn, tid)
        assert ok
        t = kb.get_task(conn, tid)
        assert t.status in ("ready", "running")


def test_unblock_todo_does_not_dispatch(kanban_home):
    """Unblocking a task that goes to todo (undone parents) should not error."""
    with kb.connect() as conn:
        parent = kb.create_task(conn, title="parent", assignee="p")
        child = kb.create_task(
            conn, title="child", assignee="c", parents=[parent]
        )

        # Manually set child to blocked (bypassing normal flow for test)
        conn.execute(
            "UPDATE tasks SET status = 'blocked', block_reason = 'test' WHERE id = ?",
            (child,),
        )
        conn.commit()

        # Unblock — should go to todo since parent is not done
        ok = kb.unblock_task(conn, child)
        assert ok
        t = kb.get_task(conn, child)
        assert t.status == "todo"


# ---------------------------------------------------------------------------
# P5: rerun_task
# ---------------------------------------------------------------------------

def test_rerun_completed_task(kanban_home):
    """rerun_task should reset a completed task to ready."""
    with kb.connect() as conn:
        tid = kb.create_task(conn, title="rerun me", assignee="alice")
        kb.claim_task(conn, tid)
        kb.complete_task(conn, tid, result="first pass")

        # Rerun
        ok = kb.rerun_task(conn, tid, reason="retry needed")
        assert ok

        t = kb.get_task(conn, tid)
        assert t.status == "ready"
        assert t.claim_lock is None
        assert t.consecutive_failures == 0


def test_rerun_blocked_task(kanban_home):
    """rerun_task should reset a blocked task."""
    with kb.connect() as conn:
        tid = kb.create_task(conn, title="blocked rerun", assignee="alice")
        kb.claim_task(conn, tid)
        kb.block_task(conn, tid, reason="review-required: test")

        ok = kb.rerun_task(conn, tid, reason="re-review")
        assert ok

        t = kb.get_task(conn, tid)
        assert t.status == "ready"
        assert t.block_reason is None


def test_rerun_with_new_assignee(kanban_home):
    """rerun_task should reassign if new_assignee given."""
    with kb.connect() as conn:
        tid = kb.create_task(conn, title="reassign me", assignee="alice")
        kb.claim_task(conn, tid)
        kb.complete_task(conn, tid)

        ok = kb.rerun_task(conn, tid, reason="retry", new_assignee="bob")
        assert ok

        t = kb.get_task(conn, tid)
        assert t.assignee == "bob"
        assert t.status == "ready"


def test_rerun_rejects_active_tasks(kanban_home):
    """rerun_task should return False for running/ready/todo tasks."""
    with kb.connect() as conn:
        tid = kb.create_task(conn, title="active", assignee="alice")
        # It's 'ready' — should be rejected
        ok = kb.rerun_task(conn, tid)
        assert not ok


def test_rerun_with_parents_goes_to_todo(kanban_home):
    """rerun_task with undone parents should land in todo."""
    with kb.connect() as conn:
        parent = kb.create_task(conn, title="parent", assignee="p")
        child = kb.create_task(
            conn, title="child", assignee="c", parents=[parent]
        )
        # Complete the parent so the child can be claimed
        kb.claim_task(conn, parent)
        kb.complete_task(conn, parent)

        # Now the child should be ready (promoted)
        kb.recompute_ready(conn)
        t_before = kb.get_task(conn, child)
        assert t_before.status == "ready"

        # Claim and complete the child so it's done
        kb.claim_task(conn, child)
        kb.complete_task(conn, child)

        # Now set the parent back to running/ready to simulate undone parent
        conn.execute("UPDATE tasks SET status = 'ready' WHERE id = ?", (parent,))
        conn.commit()

        # Rerun — parent is ready again (not done), so child → todo
        ok = kb.rerun_task(conn, child, reason="retry")
        assert ok
        t = kb.get_task(conn, child)
        assert t.status == "todo"


def test_rerun_with_review_required_parent(kanban_home):
    """rerun_task with review-required blocked parent should go to ready."""
    with kb.connect() as conn:
        parent = kb.create_task(conn, title="parent", assignee="p")
        child = kb.create_task(
            conn, title="child", assignee="c", parents=[parent]
        )
        # Block parent with review-required, then promote child
        kb.claim_task(conn, parent)
        kb.block_task(conn, parent, reason="review-required: test")
        kb.recompute_ready(conn)

        # Now child should be ready
        t_before = kb.get_task(conn, child)
        assert t_before.status == "ready"

        # Claim and complete the child
        kb.claim_task(conn, child)
        kb.complete_task(conn, child)

        # Rerun — parent is review-required blocked → treated as done
        ok = kb.rerun_task(conn, child, reason="retry")
        assert ok
        t = kb.get_task(conn, child)
        assert t.status == "ready"


# ---------------------------------------------------------------------------
# P6: parent workspace in worker context
# ---------------------------------------------------------------------------

def test_parent_workspace_in_worker_context(kanban_home, tmp_path):
    """Worker context should include parent workspace path."""
    ws_dir = tmp_path / "parent_ws"
    ws_dir.mkdir()

    with kb.connect() as conn:
        parent = kb.create_task(
            conn,
            title="parent with workspace",
            assignee="writer",
            workspace_kind="dir",
            workspace_path=str(ws_dir),
        )
        kb.claim_task(conn, parent)
        kb.complete_task(conn, parent, result="done")

        child = kb.create_task(
            conn, title="child task", assignee="reviewer",
            parents=[parent], body="review this",
        )

        ctx = kb.build_worker_context(conn, child)
        # The workspace path appears after "_Workspace:" in parent results
        assert str(ws_dir) in ctx
        assert "_Workspace_:" in ctx


def test_parent_workspace_scratch(kanban_home):
    """Scratch workspace parent path should appear in context."""
    with kb.connect() as conn:
        # Use a scratch workspace path explicitly
        parent = kb.create_task(
            conn, title="scratch parent", assignee="writer",
        )
        # Manually set workspace_path to mimic dispatched state
        conn.execute(
            "UPDATE tasks SET workspace_path = '/tmp/test_ws' WHERE id = ?",
            (parent,),
        )
        conn.commit()
        kb.claim_task(conn, parent)
        kb.complete_task(conn, parent, result="done")

        child = kb.create_task(
            conn, title="child", assignee="reviewer", parents=[parent],
        )

        ctx = kb.build_worker_context(conn, child)
        assert "/tmp/test_ws" in ctx
        assert "_Workspace_:" in ctx


# ---------------------------------------------------------------------------
# Integration: full review-required workflow
# ---------------------------------------------------------------------------

def test_full_review_required_flow(kanban_home):
    """End-to-end: writer → review-required block → reviewer promoted."""
    with kb.connect() as conn:
        # Create writer task
        writer_tid = kb.create_task(
            conn, title="implement feature", assignee="coder",
        )
        # Create reviewer child
        reviewer_tid = kb.create_task(
            conn,
            title="review feature",
            assignee="reviewer",
            parents=[writer_tid],
            subscribe={"platform": "telegram", "chat_id": "12345"},
        )

        assert kb.get_task(conn, reviewer_tid).status == "todo"

        # Writer claims and does work, then blocks with review-required
        claimed_w = kb.claim_task(conn, writer_tid)
        assert claimed_w is not None
        kb.block_task(conn, writer_tid, reason="review-required: code shipped")

        # Check block_reason persisted
        pt = kb.get_task(conn, writer_tid)
        assert pt.block_reason is not None
        assert pt.block_reason.startswith("review-required")

        # recompute_ready should promote reviewer
        promoted = kb.recompute_ready(conn)
        assert promoted >= 1
        assert kb.get_task(conn, reviewer_tid).status == "ready"

        # Reviewer can claim
        claimed_r = kb.claim_task(conn, reviewer_tid)
        assert claimed_r is not None
        assert claimed_r.id == reviewer_tid

        # Notification subscription should exist
        subs = kb.list_notify_subs(conn, task_id=reviewer_tid)
        assert len(subs) == 1
        assert subs[0]["platform"] == "telegram"
