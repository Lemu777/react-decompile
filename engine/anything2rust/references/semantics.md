# Python→Rust 语义陷阱对照表

蜂群校对者的武器库。每条 = Python 惯用法 → 正确 Rust 映射 → 陷阱说明。校对时逐条过。

## 1. 整数

| Python | 正确 Rust | 陷阱 |
|---|---|---|
| `a // b`（floor 除） | 自写：`let q=a/b; if r!=0 && (a<0)!=(b<0) {q-1} else {q}` | Rust `/` 是截断除。异号时差 1：`-7//2=-4`，Rust `-7/2=-3`。`div_euclid` 也不等价（`7.div_euclid(-2)=-3`，floor 是 `-4`） |
| `a % b`（结果随除数符号） | 自写 floormod：`let r=a%b; if r!=0 && (a<0)!=(b<0) {r+b} else {r}` | 头号陷阱。Python `-7%2=1`、`7%-2=-1`；Rust rem 截断给 `-1`、`1` |
| 任意精度 int | i64/i128 + 域声明，或 u256/bigdecimal crate | `2**64` 静默不溢出（Python），i64 wrapping/panic。转译时必须域声明：输入能到多大？中间累加呢？ |
| `int(s)` | `s.trim().parse::<i64>()` | Python int() 吃两侧空白、`+42`、`042`；Rust parse 不吃空白。错误都是 ValueError↔Err，别用 unwrap |
| `10**100` | 域外 → 声明或换 BigDecimal | 阶段 0 域声明覆盖不到就是地雷 |

## 2. 字符串

| Python | 正确 Rust | 陷阱 |
|---|---|---|
| `len(s)` | `s.chars().count()` | Python 数码点，Rust `len()` 数 UTF-8 字节。`len("中")=1` vs `.len()=3` |
| `s[i]` / `s[a:b]` | 按 chars 收 Vec 或 `char_indices` | Rust 按字节索引，切在多字节中间直接 panic |
| `s.split()`（无参） | `s.split_whitespace()` | 等价（任意空白+丢空串）。`split(' ')` 才对应 `split(' ')`（会产生空段） |
| `max(words, key=len)` | 显式循环"严格大于才替换" | **平局语义**：Python max 取第一个最大者；Rust `max_by_key` 取最后一个。demo 有实测用例 |
| `s.strip()` / `lstrip` / `rstrip` | `trim()` / `trim_start` / `trim_end` | 注意 Python strip 默认剥空白，Rust 同；但剥的字符集默认一致 |
| 字典序 `<` | 同（按字节，UTF-8 保序） | 两边对 BMP 内一致；仅当涉及 normalization（`é` 单码点 vs `e+́`）时不同，通常域内无此问题 |

## 3. 浮点

| Python | 正确 Rust | 陷阱 |
|---|---|---|
| `sum(xs)/n` | 同序 f64 循环累加 | IEEE754 加法不结合：顺序不同结果位模式不同。保持同序即逐位一致 |
| `float('nan')` 比较 | `f64::is_nan` | NaN≠NaN 两边一致；diffcheck 用 isclose+NaN 互认 |
| `repr(1e-05)` | `format!("{:?}")` | Rust Debug 与 Python repr 都是最短往返；`1e-5` vs `1e-05` 文本差由 diffcheck 数值解析兜底 |
| `//` on float | floor 除自写同整数版（f64） | Python `7.5//2=3.0`（floor），Rust `7.5/2=3.75` |

## 4. 容器

| Python | 正确 Rust | 陷阱 |
|---|---|---|
| dict（3.7+ 保插入序） | IndexMap（插入序）/ BTreeMap（键序）——按用到的序性质选 | 若算法依赖插入序而用了 HashMap/BTreeMap，输出顺序漂移。只做键查找时 HashMap 足够 |
| `def f(x=[])` | 不存在对应物——重构为 `None` 默认 + 函数体内建新容器 | 可变默认参数跨调用共享，是最经典的隐藏状态 bug。转译时若原码有它，先记录（基线会暴露累积行为），再决定保语义还是修原码缺陷（披露） |
| 真值判断 `if xs:` | `xs.is_empty()` / `!s.is_empty()` | Python 万物可真值；Rust 无。漏转 `if d:` 为 `d.len()>0` 时注意 None 也 falsy |
| `sorted(k, key=lambda kv:(-v,k))` | `sort_by_key`（稳定）+ `(Reverse(v), k)` | Python sorted 与 Rust sort_by_key 都稳定；复合 key 用 tuple+Reverse。score 相同时 Python 靠稳定序，Rust 同序输入才同序输出——**输入容器顺序先对齐** |
| `list.pop(0)` | `VecDeque::pop_front` | Vec `remove(0)` 是 O(n) 但语义同；热循环里是性能雷 |
| set 迭代序 | BTreeSet 或排序后输出 | Python set 序不可依赖但可复现（同版本同哈希种子）；Rust HashSet 序不同。基线含 set 时用 baseline.py 的 `__type__: set` 标记按内容比对 |

## 5. 控制流与异常

| Python | 正确 Rust | 陷阱 |
|---|---|---|
| `return None` | `Option<T>` | 签名可见；调用侧 `.unwrap()` 满天飞 = 把 Python 的静默 None 变成 Rust panic |
| `raise ValueError(msg)` | `Err("ValueError: msg")` 或 error enum → harness 渲染 `Type: msg` | 对拍裁判只比异常类型名（冒号前首词），消息可比可不比。**误报常见源**：Rust panic 不算"异常路径一致"——panic 是转译缺陷 |
| `try/finally` | 显式清理或 guard 结构（`Drop` 做资源清理） | finally 在 return/raise 路径都执行；Rust 早退路径漏清理 |
| `for...else` | 无对应——`else` 体改为循环后标志位或 `!found` 判断 | 高频漏译：else 在循环**未 break** 时执行 |
| `except (A, B)` / `except A as e: raise B from e` | error enum + `source()` | 异常层次折叠时保住分类语义（对拍比类型名） |
| `while True: ... break` | `loop { ... break }` | 直接对应；小心 `while cond:` 侧的求值次数差异（无） |

## 6. 动态特性（无法直译，先重构 Python）

| Python | 处理 |
|---|---|
| monkey-patching / 运行时改类 | 转译前重构为参数注入；基线锁行为后再转 |
| `getattr(s, name)` 动态分发 | enum + match，或 trait object；分发表显式化 |
| `inspect`/`eval`/`exec` | 域外：声明不支持或单独设计（如内嵌解释器） |
| 全局可变状态 | 显式 struct 传参或 `Mutex`/`RwLock`；GIL 下"伪线程安全"的读改写在 Rust 真并发下可能暴露竞态——单线程域声明可先绕过 |

## 7. diffcheck 裁判语义（校对者须知）
- int 严格相等；float 相对容差（默认 1e-9）；bool/str/null 精确；list 比长度+逐元素；dict 比键集合+逐键——**键序不比**（JSON 对象无序语义），依赖 dict 序的算法请把序编码进 list 再返回。
- 一侧异常一侧成功 = 差异；两侧异常只比类型名首词。
- `__type__` 标记结构（set/bytes/repr 兜底）整包严格比对。
- 裁判本身已验证：改值必抓、异常类型必抓、float 容差放行（见仓库 README 验证段）。
