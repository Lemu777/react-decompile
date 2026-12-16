"""转译样例：故意覆盖 Python→Rust 高频语义陷阱（供 examples/demo 对拍）。

每个函数对应一类陷阱：floor 除法/取模、异常路径、None 语义、
Unicode 计数、dict 排序稳定性、可变默认参数、浮点求和。
"""


def floor_div_mod(a: int, b: int) -> dict:
    """Python // 与 % 是 floor 语义：符号随除数，与 C 截断语义不同。"""
    return {"q": a // b, "r": a % b}


def mean(xs: list) -> float:
    if not xs:
        raise ValueError("mean of empty list")
    return sum(xs) / len(xs)


def classify(n: int) -> "str | None":
    if n <= 0:
        return None
    return "even" if n % 2 == 0 else "odd"


def word_stats(text: str) -> dict:
    """len(str) 按 Unicode 码点计数，不是 UTF-8 字节数。"""
    words = text.split()
    return {
        "n_words": len(words),
        "n_chars": len(text),
        "n_bytes": len(text.encode("utf-8")),
        "longest": max(words, key=len) if words else "",
    }


def ranked(scores: dict) -> list:
    """分数降序、同分按名字升序：依赖排序稳定性 + 字典序。"""
    return sorted(scores, key=lambda k: (-scores[k], k))


def running_sum(xs: list) -> list:
    out, acc = [], 0
    for x in xs:
        acc += x
        out.append(acc)
    return out


def parse_port(s: str) -> int:
    """int() 失败抛 ValueError —— Rust 侧须映射为 Err，不得 panic。"""
    n = int(s)
    if not 0 <= n <= 65535:
        raise ValueError(f"port out of range: {n}")
    return n


def has_negative(xs: list) -> bool:
    return any(x < 0 for x in xs)


def average_default(xs, acc=0.0) -> float:
    """acc 默认值是不可变 float（安全写法）；若写成 list 就会跨调用累积。"""
    acc += sum(xs)
    return acc / (len(xs) or 1)
