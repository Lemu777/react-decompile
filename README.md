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

## 模型权重（MIT）

原始权重来自 HuggingFace `LLM4Binary/*` 与 `arise-sustech/llm4decompile-33b`，按 ≤1.9GB 分卷镜像到
本仓库 Releases，tag 为 `models-<模型名>`，防止上游链接失效。

| 别名 | 上游 repo | 大小 | Release |
|---|---|---|---|
| `1.3b-v2` | `LLM4Binary/llm4decompile-1.3b-v2` | 2.69 GB | [models-1.3b-v2](https://github.com/Lemu777/react-decompile/releases/tag/models-1.3b-v2) |
| `6.7b-v2` | `LLM4Binary/llm4decompile-6.7b-v2` | 13.48 GB | [models-6.7b-v2](https://github.com/Lemu777/react-decompile/releases/tag/models-6.7b-v2) |
| `9b-v2` | `LLM4Binary/llm4decompile-9b-v2` | 17.66 GB | [models-9b-v2](https://github.com/Lemu777/react-decompile/releases/tag/models-9b-v2) |
| `22b-v2` | `LLM4Binary/llm4decompile-22b-v2` | 44.50 GB | [models-22b-v2](https://github.com/Lemu777/react-decompile/releases/tag/models-22b-v2) |
| `1.3b-v1.5` | `LLM4Binary/llm4decompile-1.3b-v1.5` | 2.69 GB | [models-1.3b-v1.5](https://github.com/Lemu777/react-decompile/releases/tag/models-1.3b-v1.5) |
| `6.7b-v1.5` | `LLM4Binary/llm4decompile-6.7b-v1.5` | 13.48 GB | [models-6.7b-v1.5](https://github.com/Lemu777/react-decompile/releases/tag/models-6.7b-v1.5) |
| `33b` | `arise-sustech/llm4decompile-33b` | 66.69 GB（仅 safetensors） | [models-33b](https://github.com/Lemu777/react-decompile/releases/tag/models-33b) |

> `33b` 上游同时提供 `model-*.safetensors` 与 `pytorch_model-*.bin` 两份同权重文件（各 66.7GB）。
> 镜像只含 safetensors（transformers 默认加载格式）；`.bin` 旧格式可从上游获取。
> 全部 7 个模型合计 202.7 GB，分 7 个 Release，每个含 `<模型名>.manifest.json`（原始文件/分卷的 sha256 与大小）。

还原分卷（以 `models-1.3b-v2` 为例）：

```bash
gh release download models-1.3b-v2 -R Lemu777/react-decompile -D ./model
cd model
# 其余小文件直接保留；主权重按 part000/part001... 顺序拼接
cat 1.3b-v2__model.safetensors.part* > model.safetensors
# 大小与 sha256 见 release 内 1.3b-v2.manifest.json
```

下载/续传/上传：`python3 scripts/mirror_models.py --model <别名> --repo Lemu777/react-decompile`。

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
