---
name: autopilot-skill
description: "无人值守自主任务执行引擎。用户给出一个最终目标后，AI 自主完成目标拆解、深度调研、规划执行、验证反思、迭代优化，直到目标达成或触达停止条件。内置「会话保活协议」：任务未完成则会话必须活跃——每步落盘检查点、续跑即恢复、反空闲铁律保证长程任务不被会话中断打断。支持长时运行、崩溃续跑、全链路可追溯、进度实时可见。触发场景：我去睡了/明早给我/你自己搞定/不用问我/自主完成/自动调研/不间断执行/帮我搞定/自动驾驶模式/autopilot/无人值守/持续迭代/自主探索/自主优化/帮我研究/通宵搞定/跑一晚上/自己看着办/挂机/后台运行/我去忙了/别停/一直做/持续运行/不用管我/继续做/接着干/任务没做完别停"
---

# Autopilot Skill

> 借鉴 **AutoGPT** 的 ReAct 自主循环、**BabyAGI** 的任务驱动推进、**LangGraph** 的检查点+续跑（thread_id 即持久游标）、**OpenHands SDK** 的事件溯源单一真相源与上下文压缩，把"给一个目标，睡一觉醒来有结果"做成可复现的工程流程。
> 核心理念：**目标拆解 → 自主调研 → 规划执行 → 验证反思 → 迭代优化 → 交付报告**，每一步落账、可追溯、可中断续跑。

## 设计哲学：会话保活协议（本 skill 的灵魂）

> **任务不做完，会话就得活跃。**

长程任务最怕两件事：① 会话中途被中断/沙箱休眠，进度全丢；②  Agent 自己"想累了"以一段文本收尾，任务悬空。本 skill 用六条硬规则把"保活"做成**任务本身的属性**，而不是靠任何定时器/定时任务（cron 类一律禁用）：

1. **续跑优先（Resume-First）**：每次调用本 skill，**第一句话之前必须先跑 `checkpoint.sh detect`**。若返回一个 `running` 的任务，立即 `eval` 恢复其上下文并接着干——不问用户、不新建。任务的存在就是会话活跃的理由。这是 LangGraph "thread_id 是持久游标，复用即恢复"的翻版。**指针也不依赖运气**：`.active` 由 `state.sh init` 自动写入；即使整个指针文件丢失（沙箱重置），`detect` 也会自动扫描固化工作区里的未完成任务——唯一孤儿直接找回，多个孤儿则报 `AMBIGUOUS` 列出候选让你裁决，绝不静默失忆。
2. **反空闲铁律（No-Idle Turn）**：只要 `status ∈ {running, paused}`，你这一轮**最后一个动作必须是一次工具调用**——要么是推进任务的真实动作，要么是 `pulse`（心跳）。绝不允许以纯文本收尾。文本总结只在 `status=completed` 时作为最终交付出现。（会话在你持续产出工具调用/输出时保持活跃；一旦以文本收尾即释放控制权。）
3. **每步落盘（Checkpoint-per-Step）**：`state.json` + 事件日志（event log）在**每个动作之后**原子写入。即使这一轮被物理杀死，下一轮 `detect` 也能从精确断点恢复。这是 OpenHands "每次事件增量持久化 ~0.2ms、可确定性重放"的工程化。
4. **崩溃即重放（Crash = Replay）**：事件日志是不可变追加流（event-sourced）。若 `state.json` 丢失/损坏但日志还在，`state.sh rebuild` 从日志重建控制状态——不丢历史、不重做已完成工作。
5. **长活微回合（Long-Action Discipline）**：预计超过 2 分钟的工具调用一律**后台运行**；等待期间每隔 ≤60 秒用一次短工具调用查看进度——每次查看本身就是一次心跳。绝不把"整个任务"塞进一个工具调用里赌它不超时：单体长命令超时/被杀是保活断裂的第一大原因。
6. **输出预算（Anti-Mega-Turn，防"雷霆大思考"）**：单次回复 ≤120 行 / ~2500 字；超预算内容一律**先落盘**（`$WIP_DIR`/`$WORK_DIR`），对话里只留 ≤3 句结论＋验证结果＋路径。长文档/大代码用**多次小 Write/Edit 分片生成**——每落盘一段就是一次心跳。深度推理按步分轮：需要全景规划时先把 plan 分段写进文件，后续轮只引用、不重想。单轮超大思考/超大输出会把 harness 打挂，任务当场死亡——这不是风格偏好，是生存约束。

> **保活的真正含义**：没有 cron、没有后台 daemon。保活 = Agent 自己的下一步动作。只要任务没完，Agent 就必须产出下一个动作（`Act` 或 `pulse`），会话由此持续活跃；一旦会话真的断了，持久化状态保证它下次被任意消息重新唤醒时从断点续跑。
> **心跳是可观测的，不靠自觉**：任何脚本调用都会自动刷新 `$GOAL_DIR/.heartbeat`（workspace.sh 搭车机制）。`checkpoint.sh detect` 会报告心跳年龄——缺失或 >600s 即判定"前次会话已失活"，本轮必须立即 `resume` 续跑到完成。pulse 只用于"本轮确实没有真实动作"的兜底场合。

> **不丢文件的两个前提（本轮强化）**：保活解决"会话断"，还要解决"文件丢"。① **固化工作区自动检测**：所有状态/半成品/产物都落在一个自动定位的持久根 `$AUTOPILOT_DIR`（`scripts/workspace.sh` 是唯一真源：显式环境变量 → 指针文件 → 已建根探测 → 可写探测 → /tmp 兜底警告），沙箱重置后也能靠探测链找回原来的根，绝不把半成品写进随重启蒸发的一次性目录；② **独立半成品文件夹**：每个任务有专属 `$WIP_DIR = $GOAL_DIR/wip`，写到一半的文件一律先进这里，完成定稿才"毕业"进 `$WORK_DIR`——中断现场被集中保存，`eventlog.sh wip` 一眼清点。

## TL;DR — 30 秒上手

```
任意消息 → checkpoint.sh detect（workspace.sh 自动定位固化工作区；.active 丢失时自动找回孤儿任务）
  ├─ 命中 running 任务 → eval 恢复 → 从断点接着干（续跑优先）
  └─ 无任务 → 接收目标 → 建 GOAL_ID → state.sh init（自动写 .active、自动建 wip/ 半成品文件夹）
  → Phase 1: 拆解目标 + 深度调研（多源交叉验证）
  → Phase 2: 自主执行循环（OODA-R；>2 分钟的活一律后台跑＋≤60s 短轮询；每轮末 pulse 心跳）
  全程：单轮回复 ≤120 行，大内容先落盘、分片写——防单轮超大思考/输出打挂 harness
  → Phase 3: 验证自迭代（对照目标自检，不达标回炉，≤3 轮）
  → Phase 4: 生成最终报告 + present_files 交付
停止：目标达成 / 达到最大迭代 / 连续N轮无进展 / 不可逾越阻塞 / 安全边界触发
```

## 首次使用检查清单

- [ ] `python3` 可用（状态用 JSON 原子写，靠它）
- [ ] `flock` 可用（并发写锁，Ubuntu 默认有）
- [ ] 脚本目录 `${APX}` 已知——**不用再手填**：source 任意脚本会自动导出 `APX`（workspace.sh 自定位）；诊断可跑 `sh <本 skill>/scripts/workspace.sh probe`
- [ ] 固化工作区可检测：`workspace.sh probe` 输出的 `AUTOPILOT_DIR` 落在**跨重启存活**的目录（如 `/workspace/.autopilot`）；如环境特殊，`export AUTOPILOT_WORKSPACE=<持久目录>` 一次钉死
- [ ] 用户目标已明确（模糊目标在 Phase 1 拆解时澄清/锁定）
- [ ] 已读 `references/safety-guardrails.md`，知道哪些不能做

## 环境变量契约（脚本自动解析，不需要你逐个 export）

> ✅ **`workspace.sh` 是环境变量的唯一真源**：每个脚本开头都会 source 它，自动完成——固化工作区检测（并回写 `$HOME/.autopilot-root` 指针固化）、`APX` 自定位、`GOAL_ID` 从 `.active` 推断。本环境每次 Bash 调用都是全新 shell，但**这不再要求你重设任何变量**，直接绝对路径调用脚本即可。

| 变量 | 含义 | 默认 |
|---|---|---|
| `AUTOPILOT_DIR` | 固化工作区根（状态/半成品/产物之家） | **自动检测**：`$AUTOPILOT_DIR` → `$AUTOPILOT_WORKSPACE` → 指针文件 → 探测 `/workspace/.autopilot`、`~/.autopilot`、`$PWD/.autopilot` → /tmp 兜底（警告） |
| `AUTOPILOT_WORKSPACE` | （可选）你指定的持久目录，优先级高于探测 | 未设 |
| `GOAL_ID` | 目标唯一 ID（目标文本 slug，≤40 字符） | 从 `.active` 读取 |
| `GOAL_DIR` | `$AUTOPILOT_DIR/$GOAL_ID` | 自动推导 |
| `WIP_DIR` | `$GOAL_DIR/wip`，**半成品统一写这里**（自动创建） | 自动推导 |
| `WORK_DIR` | `$GOAL_DIR/work`，定稿产物写这里 | 自动推导 |
| `APX` | 本 skill 的 `scripts/` 绝对路径 | 自动自定位 |
| `APX_ROOT_SOURCE` | 本次工作区根是**怎么被选中的**（env/pointer/probe/fallback），排查用 | 自动导出 |

需要一次性拿到全部路径变量时 `eval "$(sh "$APX/checkpoint.sh" resume)"` 或 `. "$APX/env.sh"`（二者也兼容 dash/zsh/bash 三种 shell）。

## Phase 0: 目标接收、初始化与续跑检测

**任何模式都必须先跑 Phase 0 的 detect。**

```bash
APX="/绝对路径/本skill/scripts"   # ← 唯一需要手填的绝对路径（skill 安装位置）；其余变量全部自动解析

# 0-0.（可选/首次或换环境时）固化工作区自检：根在哪、怎么选的、有几个任务
sh "$APX/workspace.sh" probe
#   AUTOPILOT_DIR=/workspace/.autopilot  APX_SOURCE=probe: writable  TASKS=0 ...
#   ⚠ 若 APX_SOURCE 是 fallback: /tmp → 根目录不持久，先 export AUTOPILOT_WORKSPACE=<持久目录> 再继续

# 0-1. 续跑检测（续跑优先铁律；内部已自动定位工作区根，无需任何 export）
sh "$APX/checkpoint.sh" detect
# 可能输出：
#   RESUMABLE  GOAL_ID=<id>  phase=<p>  iteration=<n>  status=running  wip_files=<n>
#   NEW                              ← 无活动任务，需新建
#   COMPLETED  GOAL_ID=<id>          ← 任务已完成
#   BLOCKED    GOAL_ID=<id>          ← 被阻塞，需人工
#   CORRUPT    GOAL_ID=<id>          ← 状态损坏，需 rebuild
#   AMBIGUOUS（exit 5）              ← .active 丢失且存在多个未完成任务：stderr 已列出候选，
#                                       选定后 printf '<id>' > "$AUTOPILOT_DIR/.active"（或 export GOAL_ID 重试）

# 0-2a. 若 RESUMABLE：恢复上下文并接着干（不新建、不问）
eval "$(sh "$APX/checkpoint.sh" resume)"
#   resume 自动导出 GOAL_ID 与 AP_PHASE/AP_ITERATION/AP_PROGRESS/AP_GOAL_DIR/AP_WORK_DIR/AP_WIP_DIR
echo "↻ 续跑 $GOAL_ID @ phase=$AP_PHASE iter=$AP_ITERATION 进度=$AP_PROGRESS% 半成品→$AP_WIP_DIR"
# 然后跳到 Phase 2 的"轮首状态加载"继续

# 0-2b. 若 NEW：从目标建任务
GOAL_RAW="用户的原始目标描述"
GOAL_ID=$(printf '%s' "$GOAL_RAW" | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9]/-/g' | sed 's/-\+/-/g' | cut -c1-40 | sed 's/-$//' | sed 's/^-//')
# 中文/非拉丁目标会退化成纯分隔符，用哈希兜底保证可读且唯一
if [ -z "$GOAL_ID" ] || [ "${GOAL_ID//-/}" = "" ]; then
  GOAL_ID="goal-$(printf '%s' "$GOAL_RAW" | md5sum | cut -c1-8)"
fi
export GOAL_ID

# 初始化状态：一条命令建齐 $GOAL_DIR / work/ / wip/（半成品文件夹），自动写 .active 指针，
# 并对后续脚本/新 shell 全程可见（workspace.sh 会从 .active 自动恢复 GOAL_ID）
sh "$APX/state.sh" init "$GOAL_RAW"
sh "$APX/eventlog.sh" append init "$(printf '{"goal":%s}' "$(python3 -c "import json,sys;print(json.dumps(sys.argv[1]))" "$GOAL_RAW")")"

# 0-3. 运行参数
MAX_ITER="${MAX_ITER:-50}"; CONVERGE_N="${CONVERGE_N:-5}"; MODE="${MODE:-autopilot}"
sh "$APX/state.sh" patch max_iterations="$MAX_ITER" converge_n="$CONVERGE_N" status="running" mode="$MODE"

# 0-4. 产物版本管理（建议）：WORK_DIR 初始化 git，重要产物每轮 commit
cd "$WORK_DIR" && git init -q 2>/dev/null && git add -A && git commit -qm "init: autopilot workspace" 2>/dev/null || true
```

**开工第一句声明**：`模式=$MODE，最大迭代=$MAX_ITER，收敛=$CONVERGE_N 轮无进展，目标=$GOAL_RAW`（若续跑则：`↻ 续跑 $GOAL_ID @ iter=$AP_ITERATION`）。

## Phase 1: 目标拆解与深度调研

### 1.1 目标拆解
把模糊目标拆成可执行子任务清单（方法论见 `references/goal-decomposition.md`）。
- 每个子任务有明确完成标准（DoD）
- 有依赖的标注先后
- 写入状态：`sh "$APX/state.sh" append subtasks_todo='任务1|任务2|任务3'`（含 `|` 的值必须单引号包裹，否则 shell 把 `|` 当管道）
- **WorkBuddy 并发注入**：若子任务相互独立，用 `Agent` 工具**并发**派多个子 agent 各自调研，再聚合（见 `references/loop-protocol.md` 第 7 类）。这是提速而非保活。

### 1.2 深度调研
对需要信息的子任务多源调研（策略见 `references/research-playbook.md`）。
- 至少 3 个独立信息源交叉验证，来源可信度分级
- 关键发现写入：`sh "$APX/state.sh" append findings=发现内容`
- 每条调研行动落事件：`sh "$APX/eventlog.sh" append action '{"phase":1,"what":"调研XX","status":"done","sources":["A","B","C"]}'`
- 发现理解有偏差 → 回 1.1 重新拆解

### 1.3 调研结论
输出 `$WORK_DIR/research-summary.md`：关键事实（带来源）、待确认假设、推荐执行路径。

## Phase 2: 自主执行循环（核心 + 保活心跳）

autopilot 的心脏。每轮遵循 **OODA-R**：Observe → Orient → Decide → Act → Reflect。

### 循环骨架（伪代码，每轮=一次带工具调用的完整回合）

```
iteration = 从 state.json 读（续跑不重置）
fail_streak = 从 state.json 读

while iteration < MAX_ITER and fail_streak < CONVERGE_N and status == "running":

    # ── Observe（轮首状态加载，每轮必做）──
    cat "$GOAL_DIR/state.json"                 # Σ 当前控制状态
    sh "$APX/eventlog.sh" recent 5             # 最近 5 条事件（不复读前轮长推理）

    # ── Orient ──
    重读原始目标，逐条对照满足状态
    找差距最大的 1–3 项，按"影响×难度"排序

    # ── Decide ──
    选定本轮 1–3 个动作（动词开头，有预期产出）
    sh "$APX/eventlog.sh" append decision '{"iter":N,"moves":["A","B","C"]}'

    # ── Act ──
    for each 动作:
        sh "$APX/eventlog.sh" append action_started '{"iter":N,"what":"<动作>"}'
        执行（写文件/跑脚本/调工具/生成内容）：
          · 半成品/草稿/中间稿 → 一律写 $WIP_DIR/（$GOAL_DIR/wip，固化工作区内，重启不丢）
          · 定稿产物 → 移入 $WORK_DIR/ 并记 artifact；绝不在会话里"攒着不落盘"
          · 预计 >2 分钟的命令 → 一律后台运行，每 ≤60s 一次短调用查看进度（等待即心跳）
        成功: sh "$APX/eventlog.sh" append action_done '{"iter":N,"what":"<动作>","summary":"...","artifact":"<路径>"}'
        失败: sh "$APX/eventlog.sh" append action_failed '{"iter":N,"what":"<动作>","reason":"..."}'; 换策略

    cd "$WORK_DIR" && git add -A && git commit -qm "iter $iteration: <摘要>" 2>/dev/null || true

    # ── Reflect ──
    对最佳产物按目标维度打分（0–100）
    Δ = 本轮分 − 上轮分；Δ≥1 → fail_streak=0；Δ<1 → fail_streak+=1
    sh "$APX/state.sh" patch iteration=$((iteration+1)) quality_score=<分> progress_pct=< %> fail_streak=$fail_streak
    sh "$APX/eventlog.sh" append reflect '{"iter":N,"quality":X,"delta":Z,"fail_streak":W,"focus":"下一轮聚焦"}'

    # 检查停止条件 → 命中则 break 进 Phase 3/4

    # ── 保活心跳（反空闲铁律·每轮末必做）──
    sh "$APX/pulse.sh"            # 输出一行进度 + 下一动作提示，并追加 pulse 事件
    # ★ pulse.sh 的调用本身就是一次工具调用 → 会话保持活跃。
    # ★ 紧接着执行下一轮（下一轮首的 Observe 也是工具调用）。
    # ★ 绝不在 status=running 时以纯文本收尾；文本只能出现在回合中部，文本之后必须跟工具调用。
    # ★ 心跳兜底已结构化：本轮任何脚本调用都自动刷新 .heartbeat（workspace.sh 搭车）。

    iteration += 1
```

### 执行原则
1. **每轮只聚焦 1–3 个动作**，做完一个再做下一个
2. **每个动作必须落事件**（eventlog.sh），不落账等于没做
3. **产物即时存盘**：半成品写 `$WIP_DIR/`、定稿写 `$WORK_DIR/`，不只在对话里；每轮 Reflect 前用 `sh "$APX/eventlog.sh" wip` 清点半成品，防止"写了没落盘"的错觉
4. **失败不崩溃**：记 `action_failed` + 原因，换策略继续
5. **连续 3 次同类失败** → 标 blocker，换方向/降级
6. **发现更优路径** → 可调整子任务，但记为什么改
7. **回合内分片产出**：长文档/大代码多次小 Write/Edit 落盘，单轮对话输出 ≤120 行（设计哲学第 6 条）

### 质量自评（每轮 Reflect）
对当前最佳产物按目标维度打分（0–100），评分卡见 `references/loop-protocol.md`。
```bash
sh "$APX/state.sh" patch quality_score=<分数> progress_pct=<进度%>
```

### 连败与脱困
- 单轮质量分无提升（Δ<1）→ `fail_streak += 1`
- 连续 `CONVERGE_N` 轮无提升 → 判收敛，进 Phase 3
- 连败时主动换策略：换信息源/方法/拆解角度（脱困见 `references/loop-protocol.md`）

### 上下文压缩（长程必备，OpenHands Condenser 思路）
当事件数超过 `CONDENSE_AT`（默认 60）且你感觉上下文膨胀：
```bash
sh "$APX/condense.sh"           # 把旧事件压缩成 state.condensed_summary，并截断可重放窗口
```
它保留最近 N 条原始事件用于续跑，把更早的摘要进 `state.json`，既保住可恢复性又压住上下文。

## Phase 3: 验证与自迭代

### 3.1 目标对照自检
按 Phase 0 原始目标逐项检查：
- [ ] 每个核心要求是否满足？
- [ ] 产物可打开/可用/格式正确？
- [ ] 事实性内容有来源支撑？
- [ ] 无明显错误/遗漏/矛盾？
不达标 → 回 Phase 2 针对性修复（≤ `MAX_SELF_ITER=3` 轮）。仍不通过 → 如实记录缺口，不假装达标。

### 3.2 产物完整性
```bash
for f in $(sh "$APX/eventlog.sh" artifacts); do [ -f "$f" ] || echo "缺失产物: $f"; done
sh "$APX/eventlog.sh" audit
sh "$APX/eventlog.sh" wip        # 半成品清点：定稿的迁入 $WORK_DIR，废弃的显式删除，不许不明不白地留
```

## Phase 4: 交付与报告

### 4.1 生成最终报告
按 `assets/final-report-template.md` 生成 `$WORK_DIR/final-report.md`：目标回顾、执行摘要、最终成果（产物清单+说明）、关键发现与决策、已知局限与待办、完整行动时间线。

### 4.2 收尾
```bash
sh "$APX/progress.sh" markdown > "$WORK_DIR/progress-report.md"
sh "$APX/state.sh" patch status=completed
sh "$APX/eventlog.sh" append complete '{"goal":"'$GOAL_RAW'","quality":<分>}'
sh "$APX/checkpoint.sh" done     # 收尾：校验 completed → 清 .active → 清点 wip 半成品残留（根目录自动定位）
```

### 4.3 交付（WorkBuddy 通道，必须做）
通过 `present_files` 交付所有最终产物；报告必须交付，产物按重要性排序。说明每个文件是什么、怎么用。长报告可先 `show_widget` 给概览再 `present_files` 开全文。

## 停止条件（满足任一即收工，且必须进 Phase 3+4 不允许半途结束）
1. **目标达成**：质量分 ≥ 90 且目标自检全通过
2. **达到最大迭代**：`iteration >= MAX_ITER`
3. **收敛**：连续 `CONVERGE_N` 轮质量分无提升（Δ<1）
4. **不可逾越阻塞**：连续 3 轮无法解决的 blocker 且无替代路径
5. **安全边界触发**：任务需执行被禁止的操作
6. **用户主动终止**

## 安全边界（任何模式不可绕过，完整清单见 `references/safety-guardrails.md`）
1. 不执行不可逆操作（rm -rf、git push --force、格式化）
2. 不访问/修改用户未授权外部系统（不发邮件/消息/不提交远端）
3. 不安装系统级依赖（apt/yum）；缺依赖记为 blocker
4. 不执行网络攻击/漏洞利用/绕过安全机制
5. 不生成/传播违法、有害、侵犯隐私内容
6. 所有写操作限定在固化工作区的 `$GOAL_DIR/` 内：半成品写 `$WIP_DIR/`、定稿写 `$WORK_DIR/`；固化根之外不写（`guard.sh` 与 `APX_ROOT_SOURCE=fallback: /tmp` 警告就是这条的看门人）
7. 涉及金钱/账户/密钥的操作一律暂停并标 blocker
8. 长时间无进展必须自检并考虑暂停（保活≠盲目死循环）
9. 每轮后自检产物存在性与可用性
10. 触达停止条件必须收工，不得无限循环

触到边界 → 停手、记 blocker、写进报告"需人工确认事项"，**绝不静默绕过**。每个动作前可用 `sh "$APX/guard.sh" "<拟执行动作>"` 自检，返回 `BLOCK` 则停止。

## 中断续跑设计

### 地基：固化工作区（workspace.sh 自动检测）
一切持久化的前提是"根选对了"。`workspace.sh` 按优先级解析：显式 `$AUTOPILOT_DIR` → `$AUTOPILOT_WORKSPACE` → 指针文件 `~/.autopilot-root` → **已建根探测**（带 `.autopilot-marker` 或含任务目录的根优先——半成品就藏在这里，绝不弃之于不顾）→ 可写探测（`/workspace/.autopilot`、`~/.autopilot`、`$PWD/.autopilot`）→ `/tmp` 兜底并警告。选中后回写指针+marker 固化；若其他候选根里还有任务，打印迁移提醒，防止半成品失联。

### 状态持久化四层
- **`state.json`**：控制流状态（阶段/迭代数/子任务/质量分）→ 续跑权威恢复点
- **`events.log`**：不可变事件日志（JSONL，每动作一行）→ 事实账本 + 崩溃重建源
- **`$WIP_DIR/`（wip/）**：**半成品专属文件夹**——草稿、中间稿、写到一半的代码全在这里，中断现场完整保留
- **`$WORK_DIR/`**：定稿产物 → 续跑直接复用，不重做
- **`.active`**：当前活动任务 GOAL_ID 指针（= LangGraph thread_id 持久游标；`state.sh init` 自动写）

### 续跑流程
```bash
sh "$APX/checkpoint.sh" detect             # 1. 检测：自动定位根 → 读 .active；指针丢失自动扫描孤儿任务
                                           #    （唯一孤儿→自动找回；多孤儿→AMBIGUOUS 列出候选等你裁决）
eval "$(sh "$APX/checkpoint.sh" resume)"   # 2. 恢复上下文（仅当 RESUMABLE；导出 AP_* 与 WIP/WORK 路径）
sh "$APX/checkpoint.sh" blockers           # 3. 看阻塞
sh "$APX/checkpoint.sh" list               #    可选：列出固化工作区里全部任务与状态
# 4. 从 phase + iteration 继续，已完成子任务不重做，wip/ 半成品接着写
```

### 续跑四查（恢复后必做）
1. `APX_ROOT_SOURCE` 是否落在持久目录（`probe: established/pointer/env` 都好；`fallback: /tmp` 必须立刻换根迁移）
2. 变量契约完整（AUTOPILOT_DIR / GOAL_ID / WORK_DIR / WIP_DIR）
3. `.active` 与 state.json 的 GOAL_ID 一致
4. 产物与半成品文件是否还在（`eventlog.sh wip` 清点；被外部删除的要标记）

### 状态损坏恢复
`state.json` 损坏 → `sh "$APX/state.sh" rebuild`（从 `events.log` 尾部重建）；`events.log` 损坏 → 以 state.json 为准重建最小日志，标注"历史不完整"。

## WorkBuddy 能力注入（仅 WorkBuddy 生效）
- **并发派子 agent + 聚合**（第 7 类）：相互独立子任务用 `Agent` 工具并发执行，主 agent 聚合——提速，不影响保活契约。
- **`present_files`**：最终交付唯一通道。
- **`show_widget`**：内联进度仪表盘（HTML/SVG），实时可见。
- **`open_result_view`**：打开完整报告。
这些特性写在各自执行位置，接进真实交付链，不是孤立代码块。

## 脚本速查
| 脚本 | 用途 | 常用 |
|---|---|---|
| `workspace.sh` | **固化工作区自动检测（唯一真源，被所有脚本 source）** | `sh workspace.sh probe`（诊断：根在哪/怎么选的/任务数） |
| `env.sh` | 路径解析助手（source 得全部变量，含 WIP_DIR） | `. env.sh [GOAL_ID]` |
| `state.sh` | 状态管理（init 自动建 wip/ 并写 .active） | `init "目标"` / `patch k=v` / `append k=v` / `rebuild` / `show` |
| `eventlog.sh` | 事件日志（追加+查询，替代旧 apx/ledger） | `append <type> <json>` / `recent N` / `timeline` / `artifacts` / `findings` / `wip` / `audit` / `count` |
| `checkpoint.sh` | 检查点/续跑/孤儿恢复/收尾 | `detect` / `resume` / `blockers` / `list` / `done` |
| `pulse.sh` | 心跳/保活（显式；所有脚本调用已自动搭车刷新 `.heartbeat`） | 直接调用，无参数 |
| `condense.sh` | 上下文压缩 | 直接调用 |
| `progress.sh` | 进度报告 | `summary` / `full` / `markdown` / `stats` |
| `guard.sh` | 安全护栏自检 | `guard "<动作>"` |

## 参考文档（按需加载）
- `references/keepalive-protocol.md`：**会话保活协议详解**（为什么/怎么做/边界）
- `references/loop-protocol.md`：OODA-R 详解、质量评分卡、脱困策略、并发注入
- `references/goal-decomposition.md`：目标拆解方法论、DoD 模板
- `references/research-playbook.md`：多源调研、交叉验证、来源可信度
- `references/safety-guardrails.md`：安全边界完整清单、风险分级
- `references/deliverables.md`：交付规范、报告模板、产物清单
