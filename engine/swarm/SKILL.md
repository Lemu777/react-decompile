---
name: swarm-orchestrator
description: 蜂群编排——把大任务拆成 DAG，一条消息并行调度全部可用 subagent（Explore/general-purpose/Plan/browser_use），用任务板登记防重复劳动，聚合门禁保证总体大于部分之和。触发：并行、多个子agent、蜂群、swarm、大范围调研、全库扫描、批量处理、任务太多干不完、多方案对比。
---

# 蜂群编排 Swarm Orchestrator

> 一句话：宿主只做编排（分解→分配→聚合），执行全部下放 subagent 并行跑；黑板共享防重复；交付前过聚合门禁，保证 1+1>2。

## 何时开蜂群（先判门槛，别为并行而并行）

| 开 ✅ | 不开 ❌ |
|---|---|
| ≥3 个独立可并行单元 | 单点小任务（拆分开销>收益） |
| 跨领域调研（代码+网页+方案） | 强顺序依赖链（每步吃上步结果） |
| 全库/全目录扫描、批量 ≥5 项 | 交互式调试中途（上下文在宿主手里） |
| 多方案对比、需要交叉验证 | 子agent 干不了的：需要真实工具凭据、连续多轮用户交互 |

## 编排五步

```
①分解DAG → ②分配选型 → ③黑板登记 → ④并行执行 → ⑤聚合门禁
```

**① 分解 DAG**：把目标拆成节点+依赖边。只有**无依赖的节点**才并行；有依赖的用黑板传产物路径串起来。节点粒度：单个子agent一次能独立交付的最小成果（一份侦察报告/一个模块/一次评审）。拆完落盘 `templates/swarm-plan.md`。

**② 分配选型**：按下表选 subagent 类型。派发 prompt 必须**自包含**——子agent 看不见宿主对话，背景/目标/约束/回报格式/长度上限五样写全。回报格式统一要求：`结论 ≤300 字 + 产物落盘路径`，超长内容让子agent写文件只回路径。

**③ 黑板登记**：`scripts/swarm.sh init` + `add` 登记全部节点再派发。作用：防重复劳动（谁领了什么一目了然）、断线可恢复（board 就是编排状态）、文件冲突锁。

**④ 并行执行**：**在同一条消息里发多个 Agent 调用**（这是并发的唯一机制，逐条发=串行）。长活用 `run_in_background`，短活前台等结果。派完宿主不空转：等结果期间更新 board、整理已有发现。

**⑤ 聚合门禁**（交付前必过，见文末 checklist）。没过门禁的蜂群产出只是「零件堆」，不是「整机」。

## subagent 选型表

| 类型 | 派什么 | 并发上限 |
|---|---|---|
| Explore | 只读侦察：代码搜索、架构摸底、依赖梳理 | 4 |
| general-purpose | 重活：写码、多步改造、批量生成 | 3 |
| Plan | 方案/架构评审、实施计划 | 2 |
| browser_use | 网页验证、抓取、UI 回归 | 2 |

同机总并发 ≤6（`swarm.sh claim` 超限直接拒绝，退出码 3）。子agent 不许再派子agent——蜂群只有一层。

## 1+1>2 的五个机制（总体为什么大于部分之和）

| 机制 | 增值来源 |
|---|---|
| **时间并行** | 墙钟 ≈ 最长节点，而非节点之和 |
| **上下文隔离** | 子agent 吃原始噪音（整文件/全网页），宿主只收 ≤300 字结论——主上下文不被淹没，编排能力不衰减 |
| **专业化** | 类型对口 + 单一职责，每个节点在自己最强的赛道跑 |
| **交叉验证** | ≥2 个子agent 独立做同一题→答案对撞：一致则置信升级，不一致则差异本身就是发现 |
| **聚合增值** | 分块结论在宿主处合成跨块模式/矛盾/全局判断——任何单块视角都看不见 |

前两条是省，后三条是赚。只做并行不聚合=只有 1+1=2。

## 硬护栏

1. 总并发 ≤6；单节点回报 ≤300 字，产物落盘只传路径
2. prompt 自包含五要素：背景/目标/约束/回报格式/长度上限
3. 失败处置：换措辞重试 1 次 → 再败 `swarm.sh fail` 降级（宿主串行自己干或砍节点），board 标 degraded，不带病交付
4. 密钥/敏感凭据不进子agent prompt
5. 写文件先锁：`swarm.sh lock <path> <node>`，冲突即换路径，禁两个节点写同一文件
6. 侦察发现写 `findings.md`，派下游节点时**贴相关发现进 prompt**——下游不重复侦察，这是蜂群省 token 的最大杠杆

## 黑板协议 · scripts/swarm.sh 速查

```bash
export SWARM_DIR=/workspace/.wip/<task>/swarm   # 缺省 ./.swarm
sh scripts/swarm.sh init                        # 建板：board.tsv + findings.md
sh scripts/swarm.sh add n1 Explore "扫src/鉴权链路"
sh scripts/swarm.sh claim n1                    # queued→running；并发≥6 拒绝(exit 3)
sh scripts/swarm.sh done n1 "结论…产物:path"    # running→done，note 存档
sh scripts/swarm.sh fail n1 "原因"              # →failed；retry n1 重新入队
sh scripts/swarm.sh finding n1 "发现正文"       # 追加到 findings.md 供下游复用
sh scripts/swarm.sh lock src/auth.py n2         # 文件锁，冲突 exit 4
sh scripts/swarm.sh board / summary             # 看全板 / 状态统计
```

断线恢复：重进后 `board` 一眼看清哪些节点 running 没回报——逐个重新派发，不必从头再来。

## 聚合门禁（交付前逐项自检，任一不过不交付）

- [ ] 每节点结果**独立验证过**（跑了/读了产物），不是「子agent 说没问题」
- [ ] 节点间矛盾已裁决：采信谁、为什么，写进交付物
- [ ] 交付物是**合成结论**（跨块模式/整体判断），不是节点报告的罗列
- [ ] `summary` 无 orphan：全部节点 done/degraded，failed 的已降级处理
- [ ] 对比基线：这批并行产出里至少有一项（速度/深度/置信度）是串行单干拿不到的

## 协作模式库

六种实战编排模式（侦察-攻坚 / fan-out-fan-in / 流水线 / 对撞投票 / 红蓝评审 / 分域并行）的派法与坑见 `references/patterns.md`。

## 与其他 skill 挂接

- **autopilot-skill**：蜂群跑长任务时，用它的状态落盘+续跑协议兜底整个编排会话
- **darwin-skill**：聚合后的成果可进 darwin 棘轮继续迭代评分
