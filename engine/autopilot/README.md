# autopilot-skill

**Give an agent a goal, go to sleep, wake up to the result — with a keep-alive protocol that actually survives the night.**

An unattended autonomous task-execution engine for agentic coding harnesses (Trae / WorkBuddy / Claude Code / any tool-agent loop). The agent decomposes the goal, researches, executes an OODA-R loop, verifies and iterates, and delivers a final report — with every step checkpointed to disk so any crash, sandbox reset, or context compaction resumes from the exact breakpoint.

```
any message → checkpoint detect (auto-recover orphan tasks)
  ├─ running task found → resume from breakpoint (resume-first)
  └─ none → accept goal → init state → Phase 1–4 → final report + delivery
Stop: goal met / max iterations / converged / hard blocker / safety boundary / user abort
```

## Why this exists: the two failure modes that kill long tasks

Real overnight/long-horizon agent runs die in two specific ways, and most "autonomous agent" prompts do nothing about either:

1. **The session dies mid-task.** The agent ends a turn with a wall of text ("…to summarize, I will now continue!"), the harness releases control, the sandbox idles out, and nobody ever picks the task back up. Or a single 10-minute shell command times out and the turn dies inside it.
2. **One mega-turn kills the harness.** The agent tries to think through the *entire* problem and emit a giant plan/document in a single turn. The oversized generation overwhelms the harness — the task dies mid-output, often taking the session with it.

v2 attacks both with structural mechanisms, not exhortations.

## The six keep-alive rules

| # | Rule | Mechanism |
|---|------|-----------|
| 1 | **Resume-first** | Every invocation starts with `checkpoint.sh detect`. A `running` task is resumed immediately — never re-created, never re-asked. Lost `.active` pointer? Orphan scan recovers the sole unfinished task automatically. |
| 2 | **No-idle turn** | While `status ∈ {running, paused}`, every turn must **end with a tool call** (real progress or a heartbeat). Text may appear mid-turn but must be followed by another tool call. Pure-text endings only at `completed`. |
| 3 | **Checkpoint-per-step** | `state.json` + `events.log` atomically written after *every* action (flock + verify). Kill the process anytime — `detect` restores the exact breakpoint. |
| 4 | **Crash = replay** | `events.log` is an immutable append-only stream. If `state.json` corrupts, `state.sh rebuild` reconstructs control state from the log. |
| 5 | **Long-action discipline** | Any tool call expected to exceed ~2 minutes runs in the **background**; poll every ≤60 s with a short tool call — each poll is itself a heartbeat. Never gamble a whole task on one giant foreground command. |
| 6 | **Output budget (anti-mega-turn)** | Single reply ≤ ~120 lines. Anything bigger goes to disk first (`$WIP_DIR`/`$WORK_DIR`); chat keeps ≤3 sentences + verification + path. Long docs/code are written in **multiple small Write/Edit chunks** — each chunk landing is also a heartbeat. Deep reasoning is split across turns; panoramic plans go to a plan file, later turns reference, never re-derive. |

## The structured heartbeat (what makes v2 different)

Rule 2 as commonly written ("always remember to pulse!") relies on model discipline, which is exactly what fails at 3 a.m. v2 makes the heartbeat an **observable side effect of work**:

- **Piggyback refresh** — every script sources `workspace.sh`, which touches `$GOAL_DIR/.heartbeat` with the current epoch whenever an active task exists. Calling *any* script (eventlog, state, checkpoint, pulse…) refreshes the heartbeat. Staying alive is a byproduct of doing work, not a separate chore.
- **Staleness verdict** — `checkpoint.sh detect` reports `heartbeat=<age>s`. Missing or >600 s ⇒ the previous session is **dead**; the current turn must `resume` and drive to completion. This turns "keep-alive" from a prayer into a measurable signal: any session taking over sees instantly when the last one died and how long ago.
- `pulse.sh` remains as the explicit fallback heartbeat for turns that genuinely have no other tool call (e.g. waiting on an external result).

## How it works

- **Phase 0** — detect/resume-or-init; workspace auto-provisioning (`workspace.sh` resolves a persistent root via env → pointer file → established-root probe → writable probe, with `/tmp` fallback warning).
- **Phase 1** — goal decomposition (DoD per subtask) + multi-source research with cross-validation.
- **Phase 2** — the OODA-R execution loop (Observe → Orient → Decide → Act → Reflect) with per-turn quality scoring, fail-streak convergence, WIP folder for half-done work, and context condensation for long runs.
- **Phase 3** — self-verification against the original goal (≤3 repair rounds); artifact existence audit.
- **Phase 4** — final report + delivery.

State lives in four layers: `state.json` (control state), `events.log` (event-sourced ledger), `wip/` (half-done work, survives restarts), `work/` (finished artifacts), plus the `.active` pointer (the persistent thread-id).

## Quick start

1. Copy this folder into your agent's skills directory (e.g. `~/.agent/skills/autopilot-skill/`).
2. Trigger it naturally: *"run this overnight"*, "你自己搞定，明早给我", "autopilot: …", "任务没做完别停".
3. Useful commands (paths auto-resolve; only the skill install path is ever handwritten):

```bash
sh scripts/checkpoint.sh detect   # resume-first: NEW / RESUMABLE / COMPLETED / BLOCKED / CORRUPT / AMBIGUOUS
eval "$(sh scripts/checkpoint.sh resume)"   # restore GOAL_ID / phase / iteration / wip paths
sh scripts/pulse.sh               # explicit heartbeat + next-action hint
sh scripts/workspace.sh probe     # where is my persistent root, how was it chosen, how many tasks
```

Requirements: POSIX sh, `python3`, `flock`. No other dependencies; no cron, no daemons.

## Scripts

| Script | Purpose |
|---|---|
| `workspace.sh` | Persistent-root detection (single source of truth, sourced by all scripts; piggyback heartbeat lives here) |
| `state.sh` | Control state: `init` / `patch` / `append` / `rebuild` / `show` |
| `eventlog.sh` | Immutable JSONL event ledger: `append` / `recent` / `timeline` / `artifacts` / `wip` / `audit` |
| `checkpoint.sh` | `detect` (with heartbeat-age verdict + orphan recovery) / `resume` / `blockers` / `list` / `done` |
| `pulse.sh` | Explicit heartbeat + progress line + next-action hint |
| `condense.sh` | Context compression for long runs (OpenHands-condenser style) |
| `progress.sh` | Progress reports: `summary` / `full` / `markdown` / `stats` |
| `guard.sh` | Safety self-check for a proposed action |

`references/` holds the detailed protocols: keep-alive, loop, goal decomposition, research, safety guardrails, deliverables.

## Design lineage

- **AutoGPT** — ReAct-style autonomous loop
- **BabyAGI** — task-driven progression
- **LangGraph** — checkpoint + resume (the `.active` pointer is a persistent thread-id)
- **OpenHands SDK** — event-sourced single source of truth + context condensation

## License

MIT — see [LICENSE](LICENSE).
