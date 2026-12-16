# anything2rust

**Anything→Rust 转译管线：行为等价可证，而非语法直译。跑通≠等价。**

由 `py2rust` 升级：支持 Python / C / C++ / JS·TS / Go / Java / 反编译产物 / 原生二进制 → Rust。

## 核心链路

```
计划(域声明) → 行为基线(黄金快照) → 逐块转译(clippy零告警) → 蜂群红蓝校对 → 对拍收敛 → 交付门禁
```

- **阶段 1 无基线不动手**：Python 用 `baseline.py`；任意 CLI/二进制用 `baseline_cli.py`；库函数级参考侧写行协议 harness + `to_results.py`。基线即裁判。
- **语义清单**：Python 见 `references/semantics.md`；C/C++/JS/TS/Go/Java/二进制 见 `references/semantics-multi.md`。
- **蜂群校对**：每块 ≥3 独立校对者，只看源+目标+语义清单（`references/swarm-redblue.md`）。
- **红蓝对拍**：红队扩用例 → 更新基线 → `diffcheck.py` 对拍 → 连续 2 轮零新差异才算收敛。

## 脚本

| 脚本 | 用途 |
|---|---|
| `scripts/baseline.py` | Python 源捕获黄金快照 |
| `scripts/baseline_cli.py` | 任意可执行文件/二进制 CLI 基线 |
| `scripts/to_results.py` | harness 行协议 → results.json |
| `scripts/diffcheck.py` | 递归对拍裁判（0 全同 / 1 有差异 / 2 用法错） |

## 样例

`examples/demo/` —— Python 9 函数 36 用例，含负数 floor 除模、Unicode、异常映射、max 平局、空白整数解析五类陷阱；`DIFFCHECK: PASS (36 cases identical)`。

## License

MIT（基于 github.com/Lemu777/py2rust，Copyright (c) 2026 Lemu777）
