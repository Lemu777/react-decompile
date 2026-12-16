# 交付规范与产物清单

## 最终交付物（Phase 4）

| 产物 | 路径 | 说明 |
|---|---|---|
| 最终报告 | `$WORK_DIR/final-report.md` | 必交付，见模板 `assets/final-report-template.md` |
| 进度报告 | `$WORK_DIR/progress-report.md` | 由 `progress.sh markdown` 生成 |
| 工作产物 | `$WORK_DIR/*` | 报告/代码/数据/图表等 |
| 状态快照 | `$GOAL_DIR/state.json` | 控制状态，可续跑 |
| 事件日志 | `$GOAL_DIR/events.log` | 完整事实账本，可审计/重放 |

## 报告必须包含

1. 目标回顾（原始目标 + 假设）
2. 执行摘要（一句话结论 + 关键数字）
3. 最终成果（产物清单 + 每个文件怎么用）
4. 关键发现与决策（带来源）
5. 已知局限与待办
6. 完整行动时间线（`eventlog.sh timeline`）

## 交付通道（WorkBuddy）

```bash
# 必须做：通过 present_files 交付
present_files(["$WORK_DIR/final-report.md", ...其他产物])
# 长报告可先 show_widget 给概览，再 present_files 开全文
# 也可 open_result_view(target_file=".../final-report.md")
```

## 收尾状态机

```
所有停止条件 →
  Phase 3 验证（不达标回 Phase 2，≤3 轮）→
  Phase 4 生成报告 + progress.sh markdown →
  state.sh patch status=completed →
  eventlog append complete →
  checkpoint.sh done             # 清 .active 并清点 wip 半成品残留（根目录自动定位）
  present_files 交付
```

> 不允许半途而废直接结束：即使因 blocker 停止，也要生成"部分成果 + 待人工事项"报告。
