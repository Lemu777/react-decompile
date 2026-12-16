# Swarm Orchestrator

> An agent skill that turns a single host agent into a swarm conductor: decompose into a DAG, dispatch ALL available subagents in parallel, share discoveries via a blackboard, and enforce an aggregation gate — so the whole is genuinely greater than the sum of its parts (1+1>2).

## Why

Most multi-agent usage fails in one of two ways: everything runs serially (no speedup), or everything runs in parallel but results never get synthesized (a pile of parts, not a machine). Swarm Orchestrator encodes the missing discipline:

- **Parallel dispatch** — multiple `Agent` tool calls in a single message (the only real concurrency mechanism)
- **Context isolation** — subagents consume raw noise (full files, web pages); the host only receives ≤300-word conclusions, so orchestration capacity never degrades
- **Specialization** — Explore / general-purpose / Plan / browser_use each run what they're best at
- **Cross-validation** — independent agents answer the same question; agreement raises confidence, disagreement *is* the finding
- **Aggregation** — the host synthesizes cross-block patterns invisible from any single block

## What's inside

```
swarm-orchestrator/
├── SKILL.md                    # the protocol: 5-step orchestration, guardrails, gate
├── scripts/swarm.sh            # blackboard task board (POSIX sh, zero deps)
├── references/patterns.md      # 6 battle-tested swarm patterns
├── templates/swarm-plan.md     # orchestration plan template
├── README.zh-CN.md             # 中文文档
└── LICENSE                     # MIT
```

## Quick start

Install as a skill (e.g. Claude Code / TraeWork / any agent harness that reads `SKILL.md`):

```
# copy the folder into your skills directory, e.g.
cp -r swarm-orchestrator ~/.claude/skills/
```

Then just ask your agent: *"用蜂群并行处理这个任务"* / *"run this as a swarm"* — triggers include: parallel, swarm, 蜂群, 大范围调研, 全库扫描, 批量处理.

### The task board

```bash
export SWARM_DIR=/workspace/.wip/mytask/swarm
sh scripts/swarm.sh init                  # board.tsv + findings.md
sh scripts/swarm.sh add n1 Explore "scan src/ auth flow"
sh scripts/swarm.sh claim n1              # hard cap: refuses when ≥6 running (exit 3)
sh scripts/swarm.sh done n1 "conclusion… artifact:path"
sh scripts/swarm.sh lock src/auth.py n2   # file-conflict lock (exit 4 on clash)
sh scripts/swarm.sh board / summary       # inspect / stats — crash-recovery view
```

The board is the orchestration state: if the session dies, `board` shows exactly which nodes were dispatched and never reported back — redispatch those, skip the rest.

## The 6 patterns

| Dependency shape | Pattern |
|---|---|
| Unknown territory | Scout → Strike (Explore recon, then targeted strike) |
| N homogeneous units | Fan-out / Fan-in (map-reduce) |
| Process chain | Pipeline (verify between stages) |
| High-stakes conclusions | Cross-validation vote |
| Quality convergence | Builder ↔ Critic loop (≤3 rounds) |
| Naturally multi-domain | Portfolio split (contract first!) |

Details with pitfalls: [references/patterns.md](swarm-orchestrator/references/patterns.md).

## Hard guardrails

1. Total concurrency ≤6; each subagent replies ≤300 words, artifacts go to disk
2. Self-contained prompts (subagents can't see host context): background / goal / constraints / reply format / length cap
3. Failure: retry once with reworded prompt → then degrade (host does it serially, board marks degraded)
4. No secrets in subagent prompts
5. File locks before writes — two nodes never write the same file
6. Recon findings go into `findings.md` and get pasted into downstream prompts — the single biggest token saver

## Aggregation gate (nothing ships without it)

- [ ] Every node's result independently verified (ran/read it — not "the subagent said so")
- [ ] Contradictions adjudicated with reasons
- [ ] Deliverable is a **synthesis**, not a listing of node reports
- [ ] `summary` shows zero orphans (all done/degraded)
- [ ] At least one gain (speed/depth/confidence) that serial solo work couldn't reach

## Pairs well with

- [autopilot-skill](https://github.com/Lemu777/autopilot-skill) — keepalive + crash-resume for long swarm sessions
- [darwin-skill](https://github.com/alchaincyf/darwin-skill) — ratchet-iterate the aggregated output

## License

MIT
