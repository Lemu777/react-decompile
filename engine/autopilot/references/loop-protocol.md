# 循环协议（OODA-R + 并发注入 + 脱困）

## OODA-R 五阶段（每轮）

```
轮首：cat state.json（Σ）+ eventlog recent 5（最新观察 o）
  ↓
Observe: 盘点已完成什么、产物状态、有什么阻塞
  ↓
Orient: 对照最终目标，判断当前差距、最高优先级下一步
  ↓
Decide: 选定本轮 1–3 个动作（写进本轮计划）
  ↓
Act: 执行动作（写文件/跑脚本/调工具/生成内容），每个动作落事件
  ↓
Reflect: 本轮效果？质量分？偏离目标没？下轮怎么调？
  ↓
轮末：state.sh patch + eventlog append reflect + pulse.sh（心跳保活）
```

## 质量评分卡（0–100，每轮 Reflect 自评）

| 维度 | 权重 | 打分问自己 |
|---|---|---|
| 目标契合度 | 30 | 产物是否直接推进了原始目标？ |
| 事实准确度 | 25 | 关键论断有来源吗？有矛盾/幻觉吗？ |
| 完整度 | 20 | 该做的都做了吗？有无明显遗漏？ |
| 可用性 | 15 | 产物能打开/运行/直接使用吗？格式对吗？ |
| 自洽性 | 10 | 各部分逻辑一致吗？无前后矛盾？ |

> 评分要落到具体证据，不要凭感觉。Reflect 事件里写清 `quality` 与 `delta`。

## 脱困策略（连败时主动换打法）

1. **换信息源**：同一结论找不同角度的 3 个来源交叉验证。
2. **换方法**：调研不成试动手做（原型/脚本）；动手卡住试调研找先例。
3. **换拆解角度**：把卡住的子任务再拆细，或并到别的任务。
4. **降维交付**：先给 60 分的可用版，再迭代到 90 分，而非卡在完美。
5. **记 blocker**：连续 3 轮同类失败 → `state.sh append blockers=...`，换方向或停下等人工。

## WorkBuddy 并发注入（第 7 类：并发派子 agent + 聚合）

当子任务**相互独立**时，用 `Agent` 工具**并发**派多个子 agent 各自执行，主 agent 聚合结果。这是**提速手段**，不影响保活契约（主 agent 仍每轮末 pulse）。

适用场景：
- Phase 1 多主题并行调研（"调研 A/B/C 三个竞品"）
- Phase 2 多个可独立产出的子模块（"分别写第 2/3/4 章"）

用法骨架（主 agent 视角）：
```
# 并发派 3 个子 agent
Agent(subagent_type="general-purpose", prompt="调研 X，返回结构化要点（≤300字）")  # 并行发起
Agent(subagent_type="general-purpose", prompt="调研 Y，返回结构化要点（≤300字）")
Agent(subagent_type="general-purpose", prompt="调研 Z，返回结构化要点（≤300字）")
# 聚合：等三者返回 → 主 agent 合并写入 WORK_DIR/research-summary.md
```
注意：子 agent 各自独立，避免共享可变状态；主 agent 负责落盘与续跑一致性。

## 长程上下文压缩（Condenser）

当 `eventlog count > condense_at`（默认 60）且你觉得上下文膨胀：
```bash
sh "$APX/condense.sh"
```
它把早期事件摘要进 `state.condensed_summary`，只保留最近约 45 条原始事件用于续跑。续跑时先读 `condensed_summary` 补回早期上下文。
