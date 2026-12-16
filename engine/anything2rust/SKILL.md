---
name: anything2rust
description: Anything→Rust 转译管线（Python/C/C++/JS/TS/Go/Java/二进制产物 → 行为等价 Rust）。基线先行→逐块转译→蜂群校对→红蓝对拍→门禁全绿。触发：转译成 Rust、移植、port、rewrite in Rust、重写为 Rust、C 转 Rust、JS 转 Rust、二进制还原为 Rust。
version: 0.2.0
---

# anything2rust：行为等价的 Anything→Rust 转译管线

> 由 `py2rust` 升级而来：同一套「先证行为、再证等价」的管线，支持 **Python / C / C++ / JS·TS / Go / Java / 反编译产物 / 原生二进制** → **Rust**。
> **第一性原理**：转译的目标不是"编译通过"，而是**行为等价可证**。先跑出黄金快照当裁判，Rust 侧任何"看起来对"都无效，只有对拍 PASS 才算数。

## 支持矩阵

| 源语言 | 参考侧基线怎么来 | 语义清单 |
|--------|-----------------|---------|
| Python | `scripts/baseline.py <mod.py> <cases.json> <baseline.json>` | `references/semantics.md` |
| C / C++ | 编译原实现（或反编译出的 C + `gcc` 验证）→ CLI harness / 行协议 harness → `to_results.py` | `references/semantics-multi.md` |
| 原生二进制（无源码） | 直接跑原二进制（沙箱内、禁联网）→ `scripts/baseline_cli.py` 或行协议 harness | `references/semantics-multi.md` |
| JS / TS | Node 写薄 harness 输出行协议 → `to_results.py` | `references/semantics-multi.md` |
| Go / Java | 原程序写薄 harness 输出行协议 → `to_results.py` | `references/semantics-multi.md` |
| Rust（已存在） | 直接作为基线实现，做行为对拍升级 | — |

**统一契约：行协议（tab 分隔）**
```
<case-name>\tok\t<json-value>          成功：payload 为合法 JSON 字面量
<case-name>\terr\t<Type>: <message>    异常/错误：类型名 + 消息
```
任何语言只要能按此协议输出，就能被 `scripts/to_results.py` 转成 `results.json`，再由 `scripts/diffcheck.py` 对拍。

## 五阶段管线（顺序不可换）

### 阶段 0 · 体检与计划
1. 读全源项目/首选产物，列模块与依赖图，**叶子优先**（不被依赖的先转，接口模块最后合拢）。
2. 逐函数标注高风险语义（对照对应 language 的 semantics 清单）：整数除模与溢出、字符串编码/索引、异常→Result、空值→Option、容器迭代序、可变默认参数/全局状态、浮点格式、并发模型。
3. 每个函数做**域声明**：源侧无限/动态类型在 Rust 里定成什么（i64/i128/大数、String/&str、单线程/真并发）？输入域是约定还是校验？写进 `plan.md`（模板 `templates/translate-plan.md`）。
4. 无法直译的重构先声明（monkey-patching、动态类、反射、GC 依赖）——先把源侧改到可转译形态再走管线（反编译场景下改写 C 中间产物）。

### 阶段 1 · 行为基线（无基线，不动手）
- **Python 源**：`python3 scripts/baseline.py <module.py> <cases.json> <baseline.json>`
- **CLI/二进制**（任意语言）：`python3 scripts/baseline_cli.py --bin <exe> --cases cases.json --out baseline.json`
  - cases: `[{"name":"...","args":["..."],"stdin":""}]`
  - 记录 `{stdout, exit}` JSON 化结果；非零退出记 `err: "Exit: <code> ..."`
- **库函数级**：写 reference harness（源语言）输出行协议：
  `python3 scripts/to_results.py <module> < ref_results.txt > baseline.json`
- 用例要求：每个公开函数 ≥3 例——正常 / 边界（空、0、负、单元素、域极限）/ 错误路径（至少 1 例触发错误）。
- **契约**：返回值须 JSON 兼容；tuple→list；bytes→`{"__type__":"bytes","hex":...}`。
- 基线即裁判。任何人对"应该输出什么"有分歧 → 查基线，不查记忆。

### 阶段 2 · 逐块转译
- 按计划顺序每次转一个函数；签名显式化（`Option`/`Result`/所有权在签名上可见）。
- 每转完一块跑 `cargo clippy --release --all-targets`——**零告警**才进下一块。
- 对照 semantics 逐条自查高风险点；每处语义决策写行内注释（如"C 的 `%` 对负数向零截断，Rust `%` 同"）。
- 同步写 Rust 单测：每个陷阱类至少 1 条（单测防转译回归，对拍防语义漂移，两道防线不可互替）。
- 原生二进制/反编译 C 走本管线时：先完成上层 `react-decompile` 的 verify 门禁（gcc 编译通过），再开始 C→Rust 转译。

### 阶段 3 · 蜂群校对
协议全文见 `references/swarm-redblue.md`。要点：
- 每个转译块派 **N≥3 个独立校对者**，各自只拿到：源文件 + Rust 源 + 对应 semantics 清单。**不给彼此结论，不给作者解释**。
- 聚合去重后逐条判定：真差异 / 误报 / 域声明内。真差异全修，修复后**全量回归**（棘轮：已判定差异不得复发）。

### 阶段 4 · 红蓝对拍（收敛判据：红队连续 2 轮零新差异）
1. 红队基于基线**扩 cases**：负数、i64 边界、空容器、Unicode/emoji、空白输入、除零、重复调用（可变默认参数）、乱序键、大小端/对齐（C 场景）、NaN/Inf、浮点累加序。
2. 更新基线（baseline.py / baseline_cli.py / reference harness 任一）→ Rust harness 补调用表 → `to_results.py` 转 `results.json`。
3. `diffcheck.py` 对拍。有差异 → 修 → 全量重跑基线+对拍+单测 → 记入差异台账（ledger）。
4. 换红队角度再来一轮，直到连续 2 轮零新差异。

### 阶段 5 · 交付核验（全绿才算完）
```bash
cargo test --release                     # 单测全过
cargo clippy --release --all-targets     # 零告警
cargo fmt --check                        # 格式干净
python3 scripts/diffcheck.py <baseline.json> <results.json>   # 对拍 PASS
```
- README 必须披露**有意保留的行为差异**（如整数域约束、浮点求和顺序、并发模型），差异台账随仓库交付。
- Rust harness 行协议：`./target/release/harness > results.txt` → `python3 scripts/to_results.py <module> < results.txt > results.json`
- 值渲染：float 用 `{:?}`（最短往返，与 Python repr 一致）；手写 JSON 转义或 `serde_json` 均可，契约以 `to_results.py` 为准。

## 脚本索引
| 脚本 | 用途 | 退出码 |
|---|---|---|
| `scripts/baseline.py` | Python 源捕获黄金快照 | 0 ok / 2 用法错 |
| `scripts/baseline_cli.py` | 任意可执行文件/二进制的 CLI 基线 | 0 ok / 2 用法错 |
| `scripts/to_results.py` | harness 行协议 → results.json | 0 ok / 2 格式错 |
| `scripts/diffcheck.py` | 递归对拍裁判（int 严格、float 容差、异常比类型名） | 0 全同 / 1 有差异 / 2 用法错 |

完整可跑样例：`examples/demo/` —— 9 函数 36 用例，含负数 floor 除模、Unicode 码点/字节、异常映射、max 平局、空白整数解析五类陷阱，`DIFFCHECK: PASS (36 cases identical)`。
