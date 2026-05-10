---
name: islo
description: "Delegate work to islo.dev sandboxes — each sandbox runs a Cursor or Claude agent on a chosen GitHub repo and returns a PR. Use for autonomous build, code review, refinement, parallel planning, issue triage, log analysis, and skill research."
version: 1.0.0
author: Hermes Agent + islo-labs
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [Coding-Agent, Sandbox, Cloud, PR-Automation, Code-Review, Cross-Repo, Cursor, Claude, Delegation]
    homepage: https://islo.dev
    related_skills: [claude-code, codex, opencode, github-pr-workflow]
prerequisites:
  cli: [islo, gh]
---

# islo.dev — Hermes Orchestration Guide

[islo.dev](https://islo.dev) brokers cloud sandboxes that run a coding agent (Cursor or Claude) on a chosen GitHub repo. Each sandbox: clones the repo, runs the task autonomously, opens a PR, returns. Hermes acts as the orchestrator — fan out tasks, poll for completion, report PRs back.

**The mental model.** `delegate_task` spawns *in-process* Hermes children that share your machine. `islo use` spawns *external* sandbox agents that run on islo's cloud and produce PRs as the return value. Reach for islo when the work is heavy enough to deserve its own machine, parallel enough to deserve fan-out, or cross-repo enough that a single Hermes session shouldn't try.

## Prerequisites

- **Install:** `curl -fsSL https://islo.dev/install.sh | sh` — installs the `islo` CLI
- **Auth:** `islo login` (opens browser; one-time per machine)
- **Verify:** `islo whoami` and `islo list`
- **Dashboard:** every sandbox has a UI at `https://app.islo.dev/sandboxes/<NAME>`
- **gh CLI:** required for parsing GitHub URLs and polling for PRs (`gh auth status`)

If any of these are missing, prompt the user before launching sandboxes — most failure modes (no auth, no `gh`, no `islo.yaml` in cwd) surface here.

## CLI Surface

| Command | Purpose |
|---------|---------|
| `islo use NAME --source github://ORG/REPO --agent {cursor,claude} --workdir REPO --task "..."` | Lease a fresh sandbox and start an agent on a task |
| `islo status NAME` | Check whether a sandbox's agent is running, idle, or crashed |
| `islo list` | List your active sandboxes |
| `islo rm NAME -f` | Tear down a sandbox |
| `islo logs NAME` | Stream agent logs (debugging only — don't poll for completion this way) |

**Completion detection is by GitHub PR existence**, not by `islo status`. Poll for the PR on the expected branch; the sandbox is "done" when the PR appears. There is no reliable agent-finished signal yet.

## Cleanup safety (read this first)

- **Never use wildcards** with `islo rm`. There is no recycle bin.
- **Never remove sandboxes you didn't create.** Always `islo list` and confirm the name matches a sandbox spawned in the current session before deleting.
- After every fan-out, only `rm` the exact `$SANDBOX` names you launched. Other users (or other Hermes sessions) may have parallel sandboxes you'd be destroying.

## Patterns

### Pattern 1: Build a feature or fix a bug (autonomous PR)

When the user says *"implement #42"*, *"fix this bug in repo X"*, or *"add a /health endpoint to these three repos"*:

```bash
# Parse the issue URL
ORG=incredibuild; REPO=ibguard; ISSUE_NUM=42
TS=$(date +%s)
SANDBOX="build-${REPO}-${ISSUE_NUM}-cursor-${TS}"

# Check for existing work first
gh pr list -R $ORG/$REPO --search "linked:$ORG/$REPO#$ISSUE_NUM" --json number,title,state,url
gh api "repos/$ORG/$REPO/branches" --jq '.[].name' | grep -i "$ISSUE_NUM" || true

# Launch (background, in parallel for multiple tasks)
islo use "$SANDBOX" \
  --source "github://${ORG}/${REPO}" \
  --agent cursor \
  --workdir "$REPO" \
  --task "$BUILD_PROMPT"
```

**The `BUILD_PROMPT`** must include the full instruction set: read the issue, explore the codebase, plan, branch, implement matching existing conventions, run tests, commit (explicit file paths only — never `git add -A`), open the PR with `Closes #N`. Reuse the prompt template from the `references/build-prompt.md` of this skill (or build it inline from the user's task).

**Dual mode** (long PRs, contested designs): launch two sandboxes per task in parallel — one `--agent cursor`, one `--agent claude`. First PR wins; the second adds its perspective as a review comment. Trigger when: PR > 500 lines, > 15 files, > 10 commits, or user requests it.

**Multi-repo builds** (an API change in service-A consumed by SDK-B and web-C): launch one sandbox per repo, all in parallel via `&` and `wait`. Each PR cross-references the others ("part 1/3 of …"). Note dependency order in every PR description.

**Polling for completion:**

```bash
TIMEOUT=$(($(date +%s) + 1800))   # 30 min cap
while [ $(date +%s) -lt $TIMEOUT ]; do
  PR=$(gh pr list -R $ORG/$REPO --head "$BRANCH_NAME" --json url -q '.[0].url' 2>/dev/null)
  [ -n "$PR" ] && { echo "PR: $PR"; break; }
  sleep 30
done
```

After the PR is confirmed, `islo rm "$SANDBOX" -f`.

### Pattern 2: Review a PR (cloud-based code review)

When the user pastes a PR URL and asks *"review this"*:

```bash
ORG=...; REPO=...; PR_NUM=...; TS=$(date +%s)
SANDBOX="pr-${REPO}-${PR_NUM}-cursor-${TS}"
islo use "$SANDBOX" \
  --source "github://${ORG}/${REPO}" \
  --agent cursor \
  --workdir "$REPO" \
  --task "$REVIEW_PROMPT"
```

The `REVIEW_PROMPT` instructs the sandbox agent to:

1. **Check PR state**: MERGED/CLOSED → run review, skip formal action; Draft → COMMENT only, never APPROVE/REQUEST_CHANGES; OPEN → full review with formal action.
2. **Gather context**: `gh pr view`, `gh pr diff`, prior reviews, prior comments, repo metadata, sibling repos for cross-repo impact.
3. **Clean up prior islo.dev review artifacts** (scorecard comments, inline comments, dismissed reviews) before posting new ones — match by the `islo.dev Review` marker and severity emojis.
4. **Review as an array of engineers**: backend (correctness, errors, concurrency), frontend (only if .tsx/.jsx/.vue/CSS touched), security (injection, auth, secrets), DevOps (deploy safety, observability, migrations), product (does it solve the issue), cross-repo (if impact suspected, clone consumers).
5. **Run tests if possible** (`go test`, `npm test`, `pytest`, `cargo test`).
6. **Post inline-first review** (max 10 comments, prioritized critical > warning > suggestion > question > nitpick > praise) with severity prefixes, then a single scorecard comment, then a formal review action mapped from score: ≥4.0 APPROVE, 3.5–3.9 COMMENT, <3.5 REQUEST_CHANGES.
7. **Large PRs** (>2000 changed lines or >30 files): focus on highest-risk files (security, data, public APIs); skip nitpick/praise; note "Partial review — focused on highest-risk files due to PR size" in the scorecard.

### Pattern 3: Refine — iterate on existing PR feedback

When the user says *"address the review comments on PR #N"*:

```bash
SANDBOX="refine-${REPO}-${PR_NUM}-cursor-${TS}"
islo use "$SANDBOX" \
  --source "github://${ORG}/${REPO}" \
  --agent cursor \
  --workdir "$REPO" \
  --task "Read PR #${PR_NUM} on ${ORG}/${REPO}, fetch all unresolved review comments, address each one with a focused commit, push to the same branch, then reply on each thread with a one-line summary of what changed. Don't merge."
```

The agent should:
- Fetch unresolved review threads via `gh api repos/$ORG/$REPO/pulls/$PR_NUM/reviews` and `pulls/$PR_NUM/comments`
- Group by file/topic and address in logical commits
- Re-run tests after the changes
- Reply to each thread inline (`gh api ... pulls/comments/$ID/replies`)
- Never resolve threads itself — leave that for the reviewer

### Pattern 4: Parallel Planner (runs locally, not in a sandbox)

When the user says *"plan how we'd implement X"* — produce a structured plan by fanning out to **Hermes subagents**, not islo sandboxes. islo sandboxes are for write work; planning is read-only investigation.

Use Hermes's `delegate_task` to spawn 5 parallel children, each a focused worker:

| Worker | Goal | Sources |
|--------|------|---------|
| Requirements Analyst | What needs to be built | Issue body, Linear, Slack threads |
| Architecture Analyst | Where/how changes go | Codebase, dependency graph, existing patterns |
| Risk & Dependencies | What could go wrong, blockers | Cross-repo search, CI configs, security surface |
| Prior Art | What's been tried before | PRs, issues, git history, abandoned branches |
| Operations | Deploy, monitor, runbook | CI/CD, Dockerfiles, monitoring, infra-as-code |

After all workers return, merge their structured outputs into a single `./plans/${PLAN_ID}.md` document with: executive summary, requirements (P0/P1/P2/out-of-scope), architecture (current/target/files-to-modify), implementation phases (T-shirt sized), risk register, decision points, prior art, operations checklist, and a Linear-ready task breakdown table.

**Depth flags** control worker thoroughness: `quick` (~30s), `deep` (~2min, default), `exhaustive` (~5min, includes cross-repo cloning and dependency analysis). Total time = slowest worker, since they run in parallel.

**Output suggestion**: at the end, suggest concrete next actions — `/islo build <issue>` (if this skill's build pattern can take it), creating Linear issues from the breakdown, resolving the Open Questions table.

### Pattern 5: Triage Linear issues

When the user says *"triage open bugs"* or pastes `ISL-NNN`:

**This is read-only.** Do not create, edit, or close anything in Linear, Slack, GitHub, or the filesystem.

1. **Pull issues** via the Linear MCP server (configure with `hermes mcp add linear-server` if not already). Use `mcp__linear-server__list_issues` with filters from the user's flags (`--label`, `--status`, `--priority`, `--assignee`).
2. **Enrich from Slack** if the issue body has Slack URLs — parse `channel_id`/`message_ts` and call the Slack MCP server (`mcp__claude_ai_Slack__slack_read_thread`).
3. **Cross-reference the codebase** — discover local repo paths under `~/repos`, then delegate up to 3 parallel `delegate_task` workers (one per repo group) to verify whether each issue's described bug still exists in the code. Each worker uses `git log --grep="ISL-NNN"`, `gh pr list --search "ISL-NNN"`, and reads the relevant source files.
4. **Classify**: FIXED / STALE / ACTIVE / NEEDS_INFO / BLOCKED / IN_PROGRESS, with confidence HIGH/MEDIUM/LOW, and a suggested action (Close / Prioritize / Assign / Investigate / Design / Defer).
5. **Output** a triage report grouped by recommended action, then a per-issue detail section citing concrete code evidence (file paths, line numbers, commit hashes).

### Pattern 6: Log analysis

When the user says *"why is this failing in production?"* or pastes a Logfire/Grafana link:

Logs are best analyzed locally — don't spin up an islo sandbox just to read JSON. Use Hermes's `terminal` to fetch the logs (gcloud, `gh run view`, `kubectl logs`, Logfire MCP), then summarize with structured findings: error patterns, time clusters, affected users/services, suspected root cause, recommended next step.

If the root cause points to a code fix, *then* hand off to Pattern 1 (Build) with the suspected fix as the task. If it points to a Linear issue, hand off to Pattern 5 (Triage). Don't conflate the read and the write.

### Pattern 7: Skill autoresearch

When the user says *"is there a Hermes skill for X already?"* or *"what skills cover Y?"*:

1. Search the local install: `ls ~/.hermes/skills`, `ls $HERMES_INSTALL/skills`, `ls $HERMES_INSTALL/optional-skills` for matching names and tags.
2. Search the [Skills Hub](https://agentskills.io) — Hermes is compatible with the agentskills.io standard, so external skills may exist.
3. Search the Hermes GitHub repo: `gh search code "X" -R NousResearch/hermes-agent --filename SKILL.md`.
4. Report: which skills already exist (with paths/links), what gaps remain, and a recommendation — install an existing skill, port one from another agent platform, or write a new one.

If the user wants the gap filled, propose a `feat(skills): add X` PR and offer to scaffold the SKILL.md against this skill's frontmatter conventions.

## Sandbox best practices

- **Always use a unique sandbox name** with a timestamp suffix (`${prefix}-${repo}-${id}-${agent}-${ts}`) so parallel work doesn't collide.
- **`islo.yaml` in cwd** — if the working directory has no `islo.yaml`, the setup wizard may interfere with the agent start. Either run `islo init` first or pass `--skip-setup`.
- **Avoid many `--new-session` exec commands** within the same sandbox — they can destabilize the agent. Compose the work into a single `--task` prompt instead.
- **Sandbox test environments** may lack databases, external services, or credentials needed for integration tests. The sandbox agent should run what it can and note skipped tests in the PR description.
- **Merge conflicts** — if multiple build sandboxes target the same repo, their branches may conflict. The PRs will show conflicts for the human reviewer to resolve; don't try to auto-resolve from the orchestrator.

## Reporting

After every fan-out, the orchestrator (Hermes) reports back to the user with:

- Sandbox name(s) and dashboard link(s): `https://app.islo.dev/sandboxes/$SANDBOX`
- What each sandbox is working on
- PR URL(s) once available (or sandbox names + `islo status` hint if the timeout fires)

For long fan-outs, prefer the Hermes messaging gateway: schedule a notification on PR creation and let the user keep their TUI free.

## Known limitations

1. **No reliable completion API** — poll for the PR on the expected branch; `islo status` is for liveness, not done-ness.
2. **`--agent claude` doesn't pin Opus vs Sonnet** — that's controlled by the user's Anthropic integration settings on islo.dev, not by the CLI flag.
3. **Sandbox lacks production parity** — integration tests that need real databases, external APIs, or org-private credentials will be skipped. The sandbox agent should call this out in the PR.
4. **`islo.yaml` interference** — without one in cwd, the setup wizard can race with the `--task` agent start.
5. **Wildcard `islo rm`** — there is no safety net. Always `islo list` first, then remove only the names you created.
6. **Cross-org search via `gh`** — workers searching across orgs only see what the authenticated `gh` token can access. Private repos in other orgs won't appear.
7. **Large plans** spanning 5+ repos — run separate plans per repo and merge the phase dependencies manually; one mega-plan tends to lose fidelity.

## Related

- `claude-code` skill — for delegating to Claude Code CLI on the local machine instead of an islo cloud sandbox
- `codex` skill — same, for OpenAI Codex
- `github-pr-workflow` skill — for PR mechanics that don't need a sandbox
- Hermes `delegate_task` tool — for in-process subagent fan-out (read-only investigation, planning)

islo.dev's value over local-CLI delegation is *parallel cloud execution with PRs as the return value*. Use local-CLI delegation when the work is small or read-only; use islo when the work is heavy, parallel, or cross-repo.
