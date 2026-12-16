# 多语言 → Rust 语义陷阱对照表（C / C++ / JS·TS / Go / Java / 二进制产物）

蜂群校对者的武器库（Python 见 `semantics.md`）。每条 = 源侧惯用法 → 正确 Rust 映射 → 陷阱说明。

## 1. 整数与位运算（C/C++ 重点）

| 源侧 | 正确 Rust | 陷阱 |
|---|---|---|
| `int` 溢出回绕（UB，实际 wrap） | `wrapping_add/mul` 或域声明 + `checked_*` | 直接 `+` 在 debug 下 panic；用 `release` 也要显式选语义并写注释 |
| `%` / `/` 负数 | Rust 同为向零截断 | 与 C 一致；但除以 0 / `i32::MIN / -1` 在 Rust panic，C 是 UB → 域声明或 `checked_div` |
| 右移 `>>` 负数（实现定义） | `wrapping_shr` / 算术移位 | 需与目标编译器实测对齐后固定 |
| 有符号↔无符号混用 | 显式 `as` + 边界校验 | C 隐式转换规则会"静默变号"，逐处显式化 |
| `size_t` | `usize` | 32/64 位宽度差异纳入域声明 |
| 位域/字节序 | `#[repr(C)]` + `to_le_bytes`/`from_le_bytes` | 反编译二进制场景必须核对端序与对齐 |
| 未定义行为（对齐/别名/越界） | 安全 Rust 禁止；用 `unsafe` 包裹并注释依据 | 反编译 C 先确认 UB 是否存在，再决定等价复刻还是修复并披露 |

## 2. 内存与字符串

| 源侧 | 正确 Rust | 陷阱 |
|---|---|---|
| C `char*` / 字节数组 | `Vec<u8>` / `&[u8]` | 字符串语义是字节还是编码需域声明 |
| C 字符串 `\0` 结尾 | `CString`/`CStr` 或显式截断 | `strlen` 遇 `\0` 截断的边界用例必加 |
| C 字符串索引/长度 | `.len()` 字节长度（与 C 一致） | 不要用 `.chars().count()`，那是 Python 语义 |
| `malloc/free` | RAII + `Vec`/`Box` | 释放顺序/悬垂指针是语义差异高发区 |
| JS 字符串 `.length` | `.encode_utf16().count()`（UTF-16 码元） | JS 用 UTF-16 码元，`"😀".length == 2`；Rust `.chars().count() == 1` |
| JS 字符串索引/切片 | 按 UTF-16 码元索引 | 逐用例对拍 emoji/代理对 |
| Go `len(s)` | 字节长度 | 与 Rust `len()` 一致；`range` 按 rune 则对应 `chars()` |
| Java `String.length` | UTF-16 码元数 | 同 JS |

## 3. 数值与 JSON 表达

| 源侧 | 正确 Rust | 陷阱 |
|---|---|---|
| JS number 全是 f64 | 按域声明选 `f64`/`i64` | `2^53+1` 精度丢与整数值的栈差异要披露 |
| JS `undefined` vs `null` | `Option<T>` 区分不清时需显式建模 | 反编译 JS 时两者常混用；先测出实际语义 |
| Go `nil` map/slice | `Option`/空容器 | 读 nil map 返回零值不 panic；Rust `Index` panic → 用 `get` |
| Java 整数溢出回绕 | `wrapping_*` | Java 语义就是回绕，直接用 `+` 会 panic |
| `NaN`/`-0.0`/`Infinity` | 原样保留 f64 语义，比较用 `total_cmp`/`is_nan` | diffcheck 对 NaN 互认；`-0.0 == 0.0` 但打印不同，用例覆盖 |
| JSON 数字 64 位 | `serde_json::Number` / `i64` | JS 侧超过 2^53 易失真，先定域 |

## 4. 容器与迭代序

| 源侧 | 正确 Rust | 陷阱 |
|---|---|---|
| JS Object 键序（整数键升序+插入序） | 若依赖序用 `IndexMap` 并按源规则排序 | 遍历顺序差异直接导致输出漂移 |
| Go map 遍历随机序 | `BTreeMap` 或 `HashMap` + 排序 | 源侧本身无序 → 输出需先规范化再对拍 |
| C++ `std::map`（键升序） | `BTreeMap` | — |
| C 数组越界（UB） | `Vec` + `get` | 越界用例走 `err` 路径 |

## 5. 错误与并发

| 源侧 | 正确 Rust | 陷阱 |
|---|---|---|
| C 返回错误码 / `errno` | `Result<T, E>`（错误码→枚举） | 保留错误文案与错误码映射，用例覆盖 |
| C `abort()/assert` | `panic!` 或 `Err`（按要复刻的行为选） | 与基线对拍决定 |
| JS `throw` / Promise reject | `Result` / `panic!` | 错误类型名映射表写进差异台账 |
| Go `panic` / `error` | `Result`/`panic!` | panic 恢复语义需披露 |
| Java checked exception | `Result` | 异常层级→枚举 |
| 回调/事件循环（JS） | 单线程域声明或 `tokio` | 并发模型差异必须在计划里声明 |
| 线程/锁（C++/Java/Go） | `std::sync`/`parking_lot`/`tokio` | 并发顺序不可测 → 对拍用确定性用例 |

## 6. 反编译二进制专属

| 事项 | 做法 |
|---|---|
| 函数签名重建 | 从调用约定（x86_64 SysV：rdi/rsi/rdx/rcx/r8/r9 + 栈）+ xrefs 推导；不确定处用 `Option` 并记录 |
| 优化级别影响 | O0–O3 会内联/重排/消除分支；基线必须**直接跑原二进制**，不要跑重编译版本 |
| 全局状态 | `.data`/`.bss` 访问 → `static`/`OnceLock`/`Mutex`，按函数序复刻 |
| 结构体布局 | 字段偏移从汇编推导，用 `#[repr(C)]` + 显式偏移断言测试 |
| 边界 | 基线用例覆盖空/极值/错误路径；沙箱内运行、禁联网 |
