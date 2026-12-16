# 蜂群编排 Swarm Orchestrator

> 一个把单个宿主 agent 变成蜂群指挥官的 agent skill：任务拆成 DAG，一条消息并行调度全部可用 subagent，黑板共享发现防重复劳动，聚合门禁强制收口——让总体真正大于部分之和（1+1>2）。

## 为什么做这个

多 agent 协作通常死于两种方式：全串行（没有提速），或全并行但结果从不合拢（一堆零件，不是整机）。本 skill 把缺失的纪律固化下来：

- **并行派发**——同一条消息里发多个 Agent 调用（这是唯一的真并发机制）
- **上下文隔离**——子agent 吃原始噪音（整文件/全网页），宿主只收 ≤300 字结论，编排能力不衰减
- **专业化**——Explore / general-purpose / Plan / browser_use 各跑各的强项
- **交叉验证**——独立子agent 同题分头答：一致则置信升级，不一致本身就是发现
- **聚合增值**——宿主合成跨块模式与全局判断，任何单块视角都看不见

## 目录

```
swarm-orchestrator/
├── SKILL.md                    # 协议本体：编排五步/护栏/聚合门禁
├── scripts/swarm.sh            # 蜂群任务板（POSIX sh，零依赖）
├── references/patterns.md      # 六种实战协作模式与坑
├── templates/swarm-plan.md     # 编排计划模板
├── README.md                   # English
└── LICENSE                     # MIT
```

## 快速开始

装入任意读 `SKILL.md` 的 agent harness（Claude Code / TraeWork 等）：

```bash
cp -r swarm-orchestrator ~/.claude/skills/
```

然后直接说：「用蜂群并行处理这个任务」——触发词：并行、蜂群、swarm、大范围调研、全库扫描、批量处理。

### 任务板

```bash
export SWARM_DIR=/workspace/.wip/mytask/swarm
sh scripts/swarm.sh init                  # 建板 board.tsv + findings.md
sh scripts/swarm.sh add n1 Explore "扫 src/ 鉴权链路"
sh scripts/swarm.sh claim n1              # 硬护栏：running≥6 拒绝 (exit 3)
sh scripts/swarm.sh done n1 "结论… 产物:path"
sh scripts/swarm.sh lock src/auth.py n2   # 文件冲突锁 (exit 4)
sh scripts/swarm.sh board / summary       # 全板 / 统计——断线恢复视图
```

任务板就是编排状态：会话中断后 `board` 一眼看出哪些节点派了没回报——重派即可，不必从头再来。

## 六种模式

| 依赖形状 | 模式 |
|---|---|
| 目标不明 | 侦察-攻坚（Explore 摸底→精准攻坚） |
| N 个同构单元 | Fan-out / Fan-in（map-reduce） |
| 工序链 | 流水线（工序间宿主验证） |
| 高置信要求 | 对撞投票（独立同题，分歧即发现） |
| 质量收敛 | 红蓝评审（builder↔critic，≤3 轮） |
| 天然多域 | 分域并行（契约先行） |

细节与坑见 [references/patterns.md](swarm-orchestrator/references/patterns.md)。

## 硬护栏

1. 总并发 ≤6；子agent 回报 ≤300 字，产物落盘只传路径
2. prompt 自包含五要素：背景/目标/约束/回报格式/长度上限（子agent 看不见宿主对话）
3. 失败处置：换措辞重试 1 次→降级串行，board 标 degraded
4. 密钥不进子agent prompt
5. 写文件先锁，禁止两节点写同一文件
6. 侦察发现进 `findings.md` 并贴进下游 prompt——蜂群省 token 的最大杠杆

## 聚合门禁（不过不交付）

- [ ] 每节点结果独立验证（跑了/读了，不是「子agent 说没问题」）
- [ ] 矛盾已裁决并写明理由
- [ ] 交付物是合成结论，不是节点报告罗列
- [ ] `summary` 无 orphan（全部 done/degraded）
- [ ] 至少一项串行单干拿不到的增益（速度/深度/置信度）

## 配套

- [autopilot-skill](https://github.com/Lemu777/autopilot-skill)——长蜂群会话的保活+断线续跑
- [darwin-skill](https://github.com/alchaincyf/darwin-skill)——聚合产物进棘轮继续迭代

## 许可

MIT
