# react-decompile

> ReAct × REA × LLM4Decompile 五层逆向引擎 —— 逆向、理解、并用 **Rust** 重建任意软件的行为。

## 五层架构

| 层 | 模块 | 作用 |
|---|---|---|
| L0 | `engine/autopilot/` | 长程任务保活：检查点、续跑、每步落盘 |
| L1 | `react_decompile.py` | ReAct 驱动循环（Thought → Action → Observation） |
| L2 | `engine/swarm/` | 多 Agent 并行编排（DAG 分解 + 黑板 + 聚合门禁） |
| L3 | REA (`@morluto/rea`) / LLM4Decompile | 反编译引擎：42 工具调度 / 专用反编译 LLM |
| L4 | `engine/anything2rust/` | Rust 交付层：行为基线 → 转译 → 红蓝对拍（Anything→Rust） |

## 快速开始

```bash
# 反编译一个函数（tokens: 汇编 → C）
python3 react_decompile.py --asm func.asm --mode end --model-size 1.3b-v2

# 从二进制出发 + 三阶段
python3 react_decompile.py --binary ./target --stage decompile
python3 react_decompile.py --binary ./target --stage understand --keyword auth
# 最终由 anything2rust 管线交付行为等价的 Rust crate
```

模型权重（MIT）按 ≤1.9GB 分卷镜像在 Releases：`models-<模型名>`。
下载/续传/上传：`scripts/mirror_models.py`。

## 目录

```
SKILL.md              完整协议（五层、路由、硬门禁、Prompt 模板）
react_decompile.py    ReAct 驱动 + 工具层实现
scripts/              mirror_models.py（权重镜像）
engine/autopilot/     L0 保活引擎
engine/swarm/         L2 蜂群编排
engine/anything2rust/ L4 Anything→Rust 管线
```

## License

MIT. 详见 [LICENSE](LICENSE)。`engine/*` 来自 Lemu777 的 MIT 项目，`anything2rust` 由 `py2rust` 升级。
