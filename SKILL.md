---
name: "react-decompile"
version: "1.2.0"
description: "ReAct × REA × LLM4Decompile 五层逆向引擎，交付优先 Rust 实现；内置 Unlimited-SVG 子模块与 UI 逆向胶水层（截图→可编辑 SVG→UI 规格/对拍基线）。Invoke for reverse engineering binaries/apps/websites, decompile, understand control flow, port/recreate features in Rust, reverse-engineer UIs, or trace images/screenshots into editable SVG."
---

# ReAct × REA × LLM4Decompile — 五层逆向引擎（Rust 优先交付）

> **Autopilot 保活 → ReAct 驱动 → Swarm 并行 → REA/LLM4Decompile 反编译 → Rust 交付**
> 覆盖 Decompile → Understand → Recreate 全链路，**最终交付默认 Rust**。

---

## §0 五层架构

```
┌──────────────────────────────────────────────────────────────┐
│ L0  Autopilot 保活层  (engine/autopilot)                       │
│     目标 → 检查点 → 断点续跑；每步落盘、反空闲、长程不丢进度       │
├──────────────────────────────────────────────────────────────┤
│ L1  ReAct 驱动层  (react_decompile.py)                        │
│     Thought → Action → Observation → ... → finish             │
│     显式推理 · 死循环检测 · 编译/对拍硬门禁                      │
├──────────────────────────────────────────────────────────────┤
│ L2  Swarm 编排层  (engine/swarm)                              │
│     DAG 分解 → 黑板登记 → 并发 ≤6 → 聚合门禁                    │
├──────────────────────────────────────────────────────────────┤
│ L3  反编译引擎层                                               │
│   ┌───────────────────────┐   ┌───────────────────────────┐  │
│   │ REA (42工具·Hopper MCP)│   │ LLM4Decompile (End/Ref)    │  │
│   │ macOS + Hopper 时启用   │   │ 其他平台/纯汇编/伪代码润色    │  │
│   └───────────────────────┘   └───────────────────────────┘  │
│   └ Unlimited-SVG 子模块：图像 → 可编辑 SVG (engine/unlimited_svg)│
├──────────────────────────────────────────────────────────────┤
│ L4  Rust 交付层  (engine/anything2rust)  ★ 默认交付物              │
│     行为基线 → 逐块转译 → clippy 零告警 → 红蓝对拍 → cargo test │
└──────────────────────────────────────────────────────────────┘
```

| 层 | 回答什么问题 | 路径 | 依赖 |
|----|-------------|------|------|
| **Autopilot** | "中断了怎么续？进度在哪？" | `engine/autopilot/` | python3 + flock |
| **ReAct** | "下一步做什么？" | `react_decompile.py` | 无 |
| **Swarm** | "哪些活能并行、谁干什么？" | `engine/swarm/` | 宿主 Agent 工具 |
| **REA / LLM4Decompile** | "这个函数是什么？汇编怎么变 C？" | 外部 CLI/模型 | Hopper 或 GPU/Ollama |
| **Unlimited-SVG** | "把这张图/界面/图表变成可编辑 SVG？" | `engine/unlimited_svg/` | CUDA GPU 或 vLLM |
| **anything2rust / Rust** | "如何交付**行为等价**的 Rust 实现？" | `engine/anything2rust/` | cargo |

---

## §1 L0 Autopilot 保活协议（长程任务必用）

**任何可能跨多轮、可能被中断的任务，开工先走 Phase 0**（详见 `engine/autopilot/SKILL.md`）：

```bash
APX="/绝对路径/skill/engine/autopilot/scripts"
sh "$APX/checkpoint.sh" detect      # 续跑优先：先查有没有 running 任务
# RESUMABLE → eval "$(sh "$APX/checkpoint.sh" resume)" 接着干
# NEW       → sh "$APX/state.sh" init "<目标>"
```

硬规则（全文见 `engine/autopilot/references/keepalive-protocol.md`）：
1. **续跑优先**：每次开工先 `detect`，有未完成任务就恢复，不新建、不问。
2. **反空闲**：任务未完成时每轮最后一个动作必须是工具调用（真实动作或 `pulse`）。
3. **每步落盘**：每个动作后原子写 `state.json` + 事件日志；崩溃可 `rebuild`。
4. **长活微回合**：>2 分钟的工具调用一律后台跑，每隔 ≤60s 查一次进度。
5. **输出预算**：单次回复 ≤120 行 / ~2500 字，大内容先落盘再分片写。
6. 状态/半成品落 `$AUTOPILOT_DIR`（默认 `/workspace/.autopilot`），半成品进 `wip/`，定稿进 `work/`。

---

## §2 L1 ReAct 循环协议（驱动层）

每轮迭代**必须显式输出 Thought**：

```
Thought: <我现在知道什么、还缺什么、下一步为什么选这个动作>
Action: <tool_name>        # REA 42工具 / LLM4Decompile / verify / swarm / finish
Action Input: { ... }
--- (执行) ---
Observation: <工具返回>
```

### 终止条件（满足任一即 finish）
1. **verify 通过**：`compile_ok=true` 且 `exec_ok=true`（C 侧硬门禁）
2. **Rust 交付通过**：`cargo test` + `clippy` 零告警 + `diffcheck PASS`（最终门禁，见 §6）
3. `max_steps=20` 硬停
4. 连续 3 轮 Observation 签名无变化（死循环检测）

### 状态追踪
```json
{
  "target": "路径或URL",
  "stage": "decompile | understand | recreate",
  "engine": "rea | llm4decompile | fallback",
  "candidate_c": "",
  "rust_crate": "",
  "compile_ok": false,
  "exec_ok": false,
  "diffcheck": "pending | PASS | FAIL",
  "iteration": 0,
  "history": []
}
```

---

## §3 L2 Swarm 编排层（`engine/swarm/`）

**何时开蜂群**：≥3 个独立可并行单元（多函数反编译、多二进制对比、大范围字符串x光）、跨领域调研、多方案对撞。单点小任务不开。

五步：`①分解DAG → ②分配选型 → ③黑板登记 → ④并行执行 → ⑤聚合门禁`

```bash
export SWARM_DIR=/workspace/.wip/<task>/swarm
sh engine/swarm/scripts/swarm.sh init
sh engine/swarm/scripts/swarm.sh add n1 Explore "扫 src/ 鉴权链路"
sh engine/swarm/scripts/swarm.sh claim n1          # 并发 ≥6 拒绝 (exit 3)
sh engine/swarm/scripts/swarm.sh done n1 "结论 ≤300字…产物:path"
sh engine/swarm/scripts/swarm.sh finding n1 "发现正文"
sh engine/swarm/scripts/swarm.sh board / summary
```

硬护栏：总并发 ≤6；单节点回报 ≤300 字，长内容落盘只传路径；prompt 自包含五要素；写文件先 `lock`；失败先重试 1 次再降级；**聚合门禁逐项过**（独立验证 / 矛盾裁决 / 合成结论非罗列 / 无 orphan / 有并行增益）。
编排模式库见 `engine/swarm/references/patterns.md`；计划模板 `engine/swarm/templates/swarm-plan.md`。

---

## §4 L3 反编译引擎层

### 4.1 REA（42 工具 · Hopper MCP）

```bash
npx -y @morluto/rea setup --yes
npx -y @morluto/rea doctor --target /path/to/binary
npx -y @morluto/rea analyze /path/to/binary
npx -y @morluto/rea decompile /path/to/binary 0x100003f20
npx -y @morluto/rea mcp        # stdio MCP，供 Agent 调用
```

MCP 注册 `.trae/mcp.json`：
```json
{"mcpServers": {"rea": {"command": "npx", "args": ["-y", "@morluto/rea", "mcp"]}}}
```

**42 工具速查**：
- **Session (3)**：`open_binary` / `binary_session` / `close_binary`
- **Inspection (31 常用)**：`procedure_pseudo_code`、`procedure_assembly`、`search_procedures`、`search_strings`、`list_names`、`xrefs`、`procedure_callers`、`procedure_callees`、`procedure_info`、`segments`
- **Composed (8)**：`binary_overview`、`batch_decompile`、`get_call_graph`、`find_xrefs_to_name`

### 4.2 LLM4Decompile（专用反编译 LLM，全部 MIT）

| 别名（`--model-size`） | HF repo | 上下文 | 体积 | 场景 |
|------|---------|--------|------|------|
| `1.3b-v2` | `LLM4Binary/llm4decompile-1.3b-v2` | 4096 | 2.7 GB | 轻量快速 |
| `6.7b-v2` | `LLM4Binary/llm4decompile-6.7b-v2` | 4096 | 13.5 GB | 日常主力 |
| `9b-v2` | `LLM4Binary/llm4decompile-9b-v2` | 4096 | 17.7 GB | 高精度 |
| `22b-v2` | `LLM4Binary/llm4decompile-22b-v2` | 4096 | 44.5 GB | 最高精度 |
| `1.3b-v1.5` / `6.7b-v1.5` | `LLM4Binary/llm4decompile-*-v1.5` | 2048 | 2.7/13.5 GB | 旧版 |
| `33b` | `arise-sustech/llm4decompile-33b` | 2048 | 66.7 GB（仅 safetensors） | v1 归档 |

- **End**：x86_64 汇编 → C；**Ref**：Ghidra/REA/IDA 伪代码 → 润色 C
- 接入：`react_decompile.py` 的 `LLM4DecompileBackend`（transformers / Ollama）
- **离线权重镜像**：7 个反编译模型 + `unlimited-svg` 均已镜像到本仓库 Releases `models-<模型名>`（各含 `<模型名>.manifest.json` 校验 sha256），按 ≤1.9GB 分卷；用 `scripts/mirror_models.py` 生成/续传。还原：
```bash
gh release download models-1.3b-v2 -R Lemu777/react-decompile -D ./parts
cd parts && for f in *.part000; do b=${f%.part000}; cat ${b}.part* > ../${b}; done
```

### 4.3 路由策略

```
binary → REA 可用? ─是→ REA 主引擎（overview→定位→伪代码）+ LLM4Decompile Ref 润色
                    └否→ objdump 抽汇编 → LLM4Decompile End
纯汇编 → LLM4Decompile End
伪代码 → LLM4Decompile Ref
多函数/批量 → Swarm 并行分域，每节点独立 ReAct
迭代中：REA 伪代码差 → 喂 LLM4Decompile Ref；End 编译反复失败 → 重抽汇编/升模型
```

### 4.4 Unlimited-SVG（图像 → 可编辑 SVG，内置子模块 `engine/unlimited_svg/`）

vendored from [baidu/Unlimited-SVG](https://github.com/baidu/Unlimited-SVG) @ `0ec023b0`（MIT）；
权重 `baidu/Unlimited-SVG` 6.69GB 已镜像为 Release [`models-unlimited-svg`](https://github.com/Lemu777/react-decompile/releases/tag/models-unlimited-svg)。

```bash
# 离线权重还原见 engine/unlimited_svg/README.md；推理：
python3 engine/unlimited_svg/svg_trace.py input.png --model ./unlimited-svg --out output.svg
python3 engine/unlimited_svg/svg_trace.py photo.jpg --model ./unlimited-svg --temperature 0.6 --out photo.svg
python3 engine/unlimited_svg/svg_trace.py ui.png --backend vllm --server http://127.0.0.1:10000/v1 --out ui.svg
```

- 路由：图像/截图/图表/UI 稿 → SVG、或逆向中需要重建视觉资产时调用；默认 `--backend hf`（BF16 CUDA），无 GPU 用 vLLM 服务。
- 温度：CAD/图表/文字密集 `0–0.3`（贪心确定性）；自然照片 `0.5–0.8`。
- 门禁：输出必须抽出完整 `<svg>...</svg>` 且 XML 良构，否则非零退出并保留 `<out>.raw/output.txt` 供检查。

**UI 逆向胶水层（`ui_reverse.py`，逆向他人 UI 的标准入口）**：

```bash
# 截图/多状态界面 → SVG + UI规格 + anything2rust基线 + gallery.html（经 react_decompile 透传）
python3 react_decompile.py --ui ui_home.png ui_detail.png --ui-model ./unlimited-svg --output-dir ./ui_out
# 或直接调用胶水层
python3 engine/unlimited_svg/ui_reverse.py trace ui.png --model ./unlimited-svg --out ./ui_out
python3 engine/unlimited_svg/ui_reverse.py trace ui.png --from-svg-dir ./existing_svg --out ./ui_out  # 跳过推理
python3 engine/unlimited_svg/ui_reverse.py inspect ui.svg --out ui_spec.json                      # 纯离线抽规格
```

- 产物：`svg/<name>.svg`（清洗 `<script>`/`on*`）、`spec/<name>.json`（画布/文本/色板≤16/元素bbox/统计）、
  `baseline.json`（每图 `canvas/stats/texts/palette/elements` 用例，可直接喂 L4 `scripts/diffcheck.py` 对拍重建实现）、
  `gallery.html`（内联 SVG 预览画册）、`manifest.json`（输入 sha256/参数/逐图状态，增量落盘）。
- UI 场景默认温度 `0`（文字/几何密集需确定性）；多屏/多状态用 Swarm 并行按图拆分。
- 门禁：根元素为 `svg` 且 XML 良构；单图失败不拖垮整批，但退出码非 0 且 manifest 标 `status=error`。

---

## §5 verify 硬门禁（C 层）

**未经 gcc 编译通过的结果一律标注「未验证」，不得交付。** `react_decompile.py` 的 `tool_verify()` 自动编译+运行并归类错误：`type_mismatch | stack_frame | branch_logic | missing_symbol | syntax`。ReAct 读错误类 → 针对性修复 → 重试。

---

## §6 L4 Rust 交付层（`engine/anything2rust/`）★ 默认实现语言

### 6.1 交付优先级（硬规则）
**Recreate 阶段默认交付 Rust crate**（`Cargo.toml` + `src/` + 测试 + 差异台账）。
仅当用户明确指定其他语言，才交付 C / TypeScript / Python。C 反编译产物只是**中间证据**，不是最终交付物。
源侧可以是任意语言/产物：Python、C/C++、JS·TS、Go、Java、反编译 C、原生二进制 → 统一走 **anything2rust** 管线（`engine/anything2rust/SKILL.md`）。

### 6.2 核心原则
> 转译目标不是"编译通过"，而是**行为等价可证**。先跑出黄金快照当裁判，任何"看起来对"都无效，对拍 PASS 才算数。

### 6.3 五阶段管线（顺序不可换）
1. **体检与计划**：列模块/函数清单与依赖图，叶子优先；标注高风险语义（整数溢除/截断、字符串索引/编码、空值→Option、异常→Result、容器迭代序、可变默认参数/全局状态、浮点格式、并发模型）。每函数写**域声明**（如源 int → i64/i128、JS string → UTF-16 码元）。计划落 `plan.md`（模板 `engine/anything2rust/templates/translate-plan.md`）。
2. **行为基线（无基线不动手）**：
   - Python 源码：`engine/anything2rust/scripts/baseline.py`
   - 任意 CLI/原生二进制/反编译 C 产物：`engine/anything2rust/scripts/baseline_cli.py --bin <exe> --cases cases.json --out baseline.json`（直接跑**原二进制**当裁判）
   - 库函数级（JS/Go/Java…）：参考侧写行协议 harness → `to_results.py` → `baseline.json`
3. **逐块转译**：一次一函数，签名显式（`Option`/`Result`/所有权可见）；每块后 `cargo clippy --release --all-targets` **零告警**才继续；语义决策写行内注释；同步写 Rust 单测。反编译 C 进入本管线前须先过 §5 的 gcc verify 门禁。
4. **蜂群红蓝校对**：每块派 ≥3 独立校对者（只看源+对应语义清单，不给彼此结论）；真差异全修 + 全量回归（见 `engine/anything2rust/references/swarm-redblue.md`）。
5. **红蓝对拍收敛**：红队扩用例（负数、i64 边界、空容器、Unicode/emoji、除零、乱序键、NaN…），更新基线 → Rust harness 行协议 → `to_results.py` → `diffcheck.py`；有差异就修并全量重跑，直到**连续 2 轮零新差异**。

### 6.4 交付门禁（全绿才算完）
```bash
cargo test --release
cargo clippy --release --all-targets   # 零告警
cargo fmt --check
python3 engine/anything2rust/scripts/diffcheck.py baseline.json results.json   # PASS
```
- harness 行协议：`<case>\tok\t<json-value>` 或 `<case>\terr\t<Type>: <msg>`；`to_results.py <module> < results.txt > results.json`
- 交付必须附**差异台账**并在 README 披露有意保留的行为差异（如整数域约束、浮点求和顺序）
- 脚本索引：`baseline.py` / `baseline_cli.py` / `to_results.py` / `diffcheck.py`；语义清单 `references/semantics.md`（Python）+ `references/semantics-multi.md`（C/C++/JS/Go/Java/二进制）；可跑样例 `examples/demo/`

---

## §7 标准总流程

```
0. 若长程/可中断 → Autopilot Phase0 detect/init，落盘状态
1. 识别输入 → 定引擎（§4.3），启动 ReAct
2. Decompile：提取汇编/伪代码 → LLM4Decompile 出 C 候选 → verify 编译运行
3. Understand：调用图 / xrefs / strings → 多函数时开 Swarm 并行分域
4. Recreate：C/pseudocode → Rust crate（§6 管线：计划→基线→转译→校对→对拍）
5. 门禁：cargo test/clippy/fmt + diffcheck PASS + 差异台账 → 交付
6. 收尾：写最终报告，更新 autopilot 状态为 completed
```

---

## §8 Prompt 模板

```
你是 ReAct × REA × LLM4Decompile 五层逆向 Agent，最终交付优先 Rust。

每轮必须：Thought（显式）→ Action（REA工具/LLM4Decompile/verify/swarm/finish）→ Observation
长程任务：先走 Autopilot 保活协议，每步落盘、续跑优先、反空闲。
引擎路由：macOS+Hopper → REA 主引擎 + LLM4Decompile Ref；其他 → LLM4Decompile End；纯汇编 → End。
并行：≥3 独立单元 → 开 Swarm（并发≤6，黑板登记，聚合门禁）。
Rust 交付：计划→行为基线→逐块转译→clippy零告警→红蓝对拍→cargo test+diffcheck PASS。
硬约束：未经 verify/对拍通过的结果必须标注"未验证"；不编造源码结构，结论须有二进制证据；
        连续3轮无新 Observation 或到 max_steps → 终止并报告阻塞。
```

---

## §9 硬约束与假设

| # | 约束 | 来源 |
|---|------|------|
| 1 | REA 需 **macOS 12+ + Hopper Disassembler（商业授权）** | REA README |
| 2 | LLM4Decompile 支持 **Linux x86_64**（GCC O0-O3） | 论文 |
| 3 | v1.5 模型 2048 token，v2 模型 4096 token | HF model card |
| 4 | 沙箱内 verify 运行二进制禁联网 | 安全硬约束 |
| 5 | **不承诺恢复原始源码**，只交付行为等价实现（默认 Rust） | REA + LLM4Decompile |
| 6 | sub-skill 原仓库均 MIT（`engine/*/LICENSE`），本仓库整体 MIT | 版权合规 |
| 7 | Unlimited-SVG 推理需 CUDA GPU（BF16）或 vLLM 服务；模型 6.69GB | HF model card |

---

## §10 触发场景

- "反编译这个二进制" / "decompile this binary"
- "用 REA / Reverse Engineer Anything 分析"
- "这个功能是怎么实现的" / "逆向工程" / "reverse engineering"
- "x86汇编转C" / "帮我复现这个 app 的某个功能"
- "分析 ELF / Mach-O / PE / APK / Electron"
- "变成 Rust / port to Rust / 重写为 Rust / 移植到 Rust" → 直接走 §6 Rust 交付管线
- "通宵搞定 / 不用问我 / 自己搞定 / 持续迭代" → 启用 L0 Autopilot 保活
- "并行 / 多个子agent / 蜂群 / 批量处理" → 启用 L2 Swarm 编排
- "逆向UI / 复刻界面 / 截图还原UI / UI reverse / 图片转 SVG / 矢量化 / trace this image to SVG / 截图转SVG" → UI 逆向走 `ui_reverse.py`（或 `react_decompile.py --ui`），纯矢量化走 `svg_trace.py`
