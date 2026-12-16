# 转译计划：<项目名>

- 源语言：<Python / C / C++ / JS·TS / Go / Java / 反编译 C / 原生二进制>
- 基线来源：<baseline.py / baseline_cli.py / 行协议 reference harness>
- 语义清单：<references/semantics.md / references/semantics-multi.md>

## 域声明（阶段 0 产出，蜂群判定"域声明内"的唯一依据）
| 事项 | 源侧行为 | Rust 侧选择 | 理由 |
|---|---|---|---|
| int 范围 | <任意精度 / i32 回绕 / f64 / 域声明> | i64/… | … |
| 字符串语义 | <码点 / 字节 / UTF-16 码元 / C string> | String/Vec<u8> | … |
| 容器序 | <插入序 / 键序 / 随机序> | IndexMap / BTreeMap / HashMap | … |
| 错误模型 | <异常 / 错误码 / panic> | Result / panic! | … |
| 并发 | <GIL / 线程 / 事件循环> | 单线程域声明 / tokio / std::sync | … |

## 模块转译顺序（叶子优先）
| 序 | 模块/函数 | 高风险语义标记 | 状态 |
|---|---|---|---|
| 1 | <src/utils.c> | 整数截断/溢出、除零、指针别名 | ☐ |
| 2 | <src/parse.c> | 边界解析、错误码映射 | ☐ |

## 不可直译重构清单
| 源位置 | 问题 | 重构方案 | 是否先改源侧锁基线 |
|---|---|---|---|
| <file:L42> | <monkey-patch / 反射 / UB / 依赖 GC> | <参数注入 / 显式建模> | 是 |

## 蜂群/红蓝进度
- 校对轮：N=__，命中差异 __ 条（真 __ / 误报 __ / 域内 __）
- 红蓝轮：R__ 起新差异 __ 条；连续零新差异计数：__
- 台账：见 ledger.md
