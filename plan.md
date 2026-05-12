# Preserve Telegram topic routing for background and scheduled outputs

## Problem
Background and delayed outputs must return to the exact Telegram topic/thread where the user launched the work. User reported launches from `dpos.space` and `Perp prime bot` topics later replying into the unrelated `Фарм кроны` topic.

## Root-cause hypotheses checked
- Cron delivery already stores `origin.thread_id` when `HERMES_SESSION_THREAD_ID` is available and `_resolve_delivery_targets()` preserves that value.
- Gateway process watchers preserve `thread_id` in their watcher dict and pass it to Telegram metadata for direct watcher sends.
- Gap found in the unified process completion queue: `_move_to_finished()` enqueues `completion` events without `session_key`, platform, chat, user, or thread metadata. If the queue is drained outside the original foreground turn, routing must not depend on the current active topic.
- Gateway currently drops completion events from the queue because it expects the per-process watcher to handle them later. This creates a race and makes queue-based completion delivery unable to preserve origin topic.

## Fix plan
1. Persist routing metadata (`session_key`, platform/chat/user/thread) on completion queue events.
2. Add a registry helper to mark a completion consumed after the gateway injects it, preventing duplicate watcher delivery.
3. Teach the gateway queue drain to handle completion events with the same synthetic-message path as watch events, using event-owned routing metadata.
4. Mark completions consumed after successful watcher injection as well.
5. Add regression tests for queued completion metadata and Telegram topic-preserving completion injection.

## Verification
- Run focused tests through `scripts/run_tests.sh`:
  - `tests/tools/test_notify_on_complete.py`
  - `tests/gateway/test_background_process_notifications.py`
- Inspect `git diff` and commit on a feature branch.
- Push to fork and open PR against `NousResearch/hermes-agent`.
