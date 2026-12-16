//! 转译实现：sample.py 的 Rust 版。每处语义决策见行内注释，
//! 完整陷阱对照见仓库 references/semantics.md。

/// Python `//`：floor 语义（结果向负无穷取整）。C 截断语义在异号时会错 1。
/// 除零映射为 ZeroDivisionError，不 panic。
pub fn floor_div_mod(a: i64, b: i64) -> Result<(i64, i64), String> {
    if b == 0 {
        return Err("ZeroDivisionError: division by zero".into());
    }
    let q = a / b;
    let r = a % b;
    let q = if r != 0 && (a < 0) != (b < 0) {
        q - 1
    } else {
        q
    };
    let r = a - q * b;
    Ok((q, r))
}

/// 空列表 → ValueError（与 Python raise 对应），求和/除法按 IEEE754 f64。
pub fn mean(xs: &[f64]) -> Result<f64, String> {
    if xs.is_empty() {
        return Err("ValueError: mean of empty list".into());
    }
    let mut acc = 0.0_f64;
    for x in xs {
        acc += x;
    }
    Ok(acc / xs.len() as f64)
}

/// None → Option；负数与非正数同路。
pub fn classify(n: i64) -> Option<&'static str> {
    if n <= 0 {
        return None;
    }
    Some(if n % 2 == 0 { "even" } else { "odd" })
}

pub struct WordStats {
    pub n_words: usize,
    pub n_chars: usize,
    pub n_bytes: usize,
    pub longest: String,
}

/// len(str) 是码点数（chars().count()），len() 是 UTF-8 字节数。
/// longest 平局取先出现者：Python max 保留第一个最大值，
/// Rust max_by_key 平局返回最后一个 —— 必须用"严格大于才替换"的循环。
pub fn word_stats(text: &str) -> WordStats {
    let words: Vec<&str> = text.split_whitespace().collect();
    let mut longest = "";
    let mut best = 0;
    for w in &words {
        let n = w.chars().count();
        if n > best {
            best = n;
            longest = w;
        }
    }
    WordStats {
        n_words: words.len(),
        n_chars: text.chars().count(),
        n_bytes: text.len(),
        longest: longest.to_string(),
    }
}

/// 传入 (name, score) 对。key=(-score, name) 已全序；
/// sort_by_key 与 Python sorted 一样是稳定排序。
pub fn ranked(scores: &[(&str, i64)]) -> Vec<String> {
    let mut names: Vec<&str> = scores.iter().map(|(k, _)| *k).collect();
    let get = |n: &str| scores.iter().find(|(k, _)| *k == n).unwrap().1;
    names.sort_by_key(|n| (std::cmp::Reverse(get(n)), *n));
    names.into_iter().map(str::to_string).collect()
}

/// 前缀和。域约束：累加和不超出 i64（Python 任意精度，超域须改 i128/BigInt）。
pub fn running_sum(xs: &[i64]) -> Vec<i64> {
    let mut out = Vec::with_capacity(xs.len());
    let mut acc = 0_i64;
    for &x in xs {
        acc += x;
        out.push(acc);
    }
    out
}

/// int() 接受两侧空白与前导符号；Rust parse 不吃空白 → 先 trim。
/// 解析失败与越界都映射 ValueError，不 panic。
pub fn parse_port(s: &str) -> Result<i64, String> {
    let n: i64 = s
        .trim()
        .parse()
        .map_err(|_| format!("ValueError: invalid literal for int() with base 10: '{s}'"))?;
    if !(0..=65535).contains(&n) {
        return Err(format!("ValueError: port out of range: {n}"));
    }
    Ok(n)
}

/// any() 短路语义 → iterator.any()。
pub fn has_negative(xs: &[f64]) -> bool {
    xs.iter().any(|&x| x < 0.0)
}

/// 默认参数 acc=0.0 是不可变值，直接转默认实参；
/// 若 Python 侧默认是 list/dict 则为跨调用共享陷阱，见 semantics.md。
/// `len(xs) or 1`：len 为 0 时用 1。
pub fn average_default(xs: &[f64], acc: f64) -> f64 {
    let mut acc = acc;
    for &x in xs {
        acc += x;
    }
    let n = xs.len();
    acc / (if n == 0 { 1 } else { n }) as f64
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn floordiv_matches_python_floor_semantics() {
        // 与 C 截断语义差 1 的四个象限
        assert_eq!(floor_div_mod(7, 2).unwrap(), (3, 1));
        assert_eq!(floor_div_mod(-7, 2).unwrap(), (-4, 1));
        assert_eq!(floor_div_mod(7, -2).unwrap(), (-4, -1));
        assert_eq!(floor_div_mod(-7, -2).unwrap(), (3, -1));
        assert_eq!(floor_div_mod(-8, 2).unwrap(), (-4, 0));
        assert_eq!(
            floor_div_mod(5, 0).unwrap_err(),
            "ZeroDivisionError: division by zero"
        );
    }

    #[test]
    fn longest_tie_keeps_first_occurrence() {
        // Rust max_by_key 平局取最后一个，Python max 取第一个
        let s = word_stats("hello rust world");
        assert_eq!(s.longest, "hello");
    }

    #[test]
    fn unicode_len_is_codepoints_not_bytes() {
        let s = word_stats("中文🚀");
        assert_eq!(s.n_chars, 3); // 码点：中/文/🚀
        assert_eq!(s.n_bytes, 10); // UTF-8 字节：3+3+4
    }

    #[test]
    fn parse_int_accepts_surrounding_whitespace_like_python() {
        assert_eq!(parse_port(" 42 ").unwrap(), 42);
        assert!(parse_port("80.5").unwrap_err().starts_with("ValueError:"));
    }

    #[test]
    fn ranked_tie_breaks_by_name_ascending() {
        let v = vec![("x", 1), ("a", 1), ("m", 1)];
        assert_eq!(ranked(&v), vec!["a", "m", "x"]);
    }
}
