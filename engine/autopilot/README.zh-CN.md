# autopilot-skill

**给 agent 一个目标，去睡觉，醒来有结果——而且是真正能活过整夜的会话保活。**

面向 agentic 编码 harness（Trae / WorkBuddy / Claude Code / 任意工具调用循环）的无人值守自主任务执行引擎。agent 自主完成目标拆解、多源调研、OODA-R 执行循环、验证自迭代与最终报告交付——每一步落盘检查点，崩溃、沙箱重置、上下文压缩之后都能从精确断点续跑。

```
任意消息 → checkpoint detect（自动找回孤儿任务）
  ├─ 命中 running 任务 → 从断点续跑（续跑优先，不问不重建）
  └─ 无任务 → 接收目标 → 初始化状态 → Phase 1–4 → 最终报告交付
停止：目标达成 / 达到最大迭代 / 收敛 / 不可逾越阻塞 / 安全边界 / 用户终止
```

## 为什么有这个项目：杀死长任务的两个真实死法

大多数"自主 agent"提示词对下面两种死法毫无办法：

1. **会话半途断气。** agent 用一大段文本收尾（"……总之我接下来会继续！"），harness 释放控制权，沙箱空闲超时，任务永远悬在半空。或者一条跑 10 分钟的 shell 命令超时，回合死在命令内部。
2. **雷霆大思考打挂 harness。** agent 试图在单轮内想清楚*整个*问题、生成一份巨型规划/文档，超大输出直接把 harness 压垮——任务死在输出中途，常常连会话一起带走。

v2 用**结构性机制**（而非口头劝告）对付这两条。

## 六条保活铁律

| # | 铁律 | 机制 |
|---|------|------|
| 1 | **续跑优先** | 每次调用先跑 `checkpoint.sh detect`。命中 running 任务立即续跑——不重建、不重问。`.active` 指针丢了？孤儿扫描自动找回唯一未完成任务。 |
| 2 | **反空闲回合** | `status ∈ {running, paused}` 时每轮必须以工具调用收尾（真实推进或心跳）。文本可出现在回合中部，但文本后必须再跟工具调用。纯文本收尾只允许出现在 `completed`。 |
| 3 | **每步落盘** | 每个动作之后原子写 `state.json` + `events.log`（flock + 写后校验）。随时杀进程，`detect` 恢复到精确断点。 |
| 4 | **崩溃即重放** | `events.log` 是不可变追加流。`state.json` 损坏时 `state.sh rebuild` 从日志重建控制状态。 |
| 5 | **长活微回合** | 预计超过 2 分钟的工具调用一律**后台运行**，每 ≤60 秒用一次短工具调用轮询——每次轮询本身就是心跳。绝不把整个任务赌在一条前台巨命令上。 |
| 6 | **输出预算（防雷霆大思考）** | 单次回复 ≤120 行左右；更大内容**先落盘**（`$WIP_DIR`/`$WORK_DIR`），对话只留 ≤3 句结论＋验证结果＋路径。长文档/大代码**分片生成**（多次小 Write/Edit）——每落盘一段就是一次心跳。深度推理按步分轮，全景规划写进 plan 文件，后续轮只引用不重想。 |

## 结构化心跳（v2 的核心差异）

铁律 2 通常的写法是"记得调 pulse"——靠模型自律，而这恰恰是凌晨三点失效的东西。v2 把心跳变成**工作的可观测副作用**：

- **搭车刷新**：所有脚本都 source `workspace.sh`，只要有活动任务就把 `$GOAL_DIR/.heartbeat` 刷成当前时间戳。调用*任何*脚本（eventlog、state、checkpoint、pulse……）都等于心跳。保活是干活的副产品，不是额外的家务。
- **失活判定**：`checkpoint.sh detect` 报告 `heartbeat=<age>s`。缺失或 >600 秒 ⇒ 前次会话**已死**，本轮必须 `resume` 并干到完成。保活从祈祷变成可测量信号：任何接手的会话一眼看出上一个死在哪、死了多久。
- `pulse.sh` 保留为显式兜底心跳，用于"本轮确实没有任何其他工具调用"的场合（如等待外部结果）。

## 工作流程

- **Phase 0**：detect / 续跑或初始化；工作区自动供给（`workspace.sh` 按显式 env → 指针文件 → 已建根探测 → 可写探测解析持久根，落到 /tmp 时明确警告）。
- **Phase 1**：目标拆解（每个子任务有 DoD）＋ 多源交叉验证调研。
- **Phase 2**：OODA-R 执行循环（Observe → Orient → Decide → Act → Reflect），每轮质量打分、连败收敛、`wip/` 半成品文件夹、长程上下文压缩。
- **Phase 3**：对照原始目标自检（≤3 轮修复）；产物存在性审计。
- **Phase 4**：最终报告＋交付。

状态四层：`state.json`（控制状态）、`events.log`（事件溯源账本）、`wip/`（半成品，重启不丢）、`work/`（定稿产物），外加 `.active` 指针（持久化 thread-id）。

## 快速开始

1. 把本目录拷进 agent 的 skills 目录（如 `~/.agent/skills/autopilot-skill/`）。
2. 自然语言触发："跑一晚上"、"你去搞定明早给我"、"autopilot: …"、"任务没做完别停"。
3. 常用命令（路径自动解析，唯一要手填的只有 skill 安装路径）：

```bash
sh scripts/checkpoint.sh detect   # 续跑优先：NEW / RESUMABLE / COMPLETED / BLOCKED / CORRUPT / AMBIGUOUS
eval "$(sh scripts/checkpoint.sh resume)"   # 恢复 GOAL_ID / phase / iteration / wip 路径
sh scripts/pulse.sh               # 显式心跳＋进度行＋下一动作提示
sh scripts/workspace.sh probe     # 持久根在哪、怎么选的、有几个任务
```

依赖：POSIX sh、`python3`、`flock`。无其他依赖；不用 cron、不用 daemon。

## 脚本速查

| 脚本 | 用途 |
|---|---|
| `workspace.sh` | 持久根检测（唯一真源，被所有脚本 source；心跳搭车在这里） |
| `state.sh` | 控制状态：`init` / `patch` / `append` / `rebuild` / `show` |
| `eventlog.sh` | 不可变 JSONL 事件账本：`append` / `recent` / `timeline` / `artifacts` / `wip` / `audit` |
| `checkpoint.sh` | `detect`（含心跳年龄判定＋孤儿恢复）/ `resume` / `blockers` / `list` / `done` |
| `pulse.sh` | 显式心跳＋进度行＋下一动作提示 |
| `condense.sh` | 长程上下文压缩（OpenHands condenser 思路） |
| `progress.sh` | 进度报告：`summary` / `full` / `markdown` / `stats` |
| `guard.sh` | 拟执行动作的安全自检 |

`references/` 是各协议详解：保活、循环、目标拆解、调研、安全护栏、交付规范。

## 设计谱系

- **AutoGPT** —— ReAct 自主循环
- **BabyAGI** —— 任务驱动推进
- **LangGraph** —— 检查点＋续跑（`.active` 即持久化 thread-id）
- **OpenHands SDK** —— 事件溯源单一真相源＋上下文压缩

## 许可

MIT —— 见 [LICENSE](LICENSE)。
