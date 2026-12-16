//! harness 行协议的值渲染：手写 JSON（零依赖，离线可跑）。
//! 契约见仓库 scripts/to_results.py 头注释。

pub enum Jv {
    Null,
    Bool(bool),
    Int(i64),
    Float(f64),
    Str(String),
    Arr(Vec<Jv>),
    Obj(Vec<(String, Jv)>),
}

pub fn esc(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 2);
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

pub fn render(v: &Jv) -> String {
    match v {
        Jv::Null => "null".into(),
        Jv::Bool(b) => b.to_string(),
        Jv::Int(i) => i.to_string(),
        Jv::Float(f) => {
            if f.is_nan() {
                "NaN".into()
            } else if f.is_infinite() {
                if *f > 0.0 {
                    "Infinity".into()
                } else {
                    "-Infinity".into()
                }
            } else {
                format!("{f:?}") // Debug = 最短往返，与 Python repr 一致
            }
        }
        Jv::Str(s) => esc(s),
        Jv::Arr(a) => {
            let parts: Vec<String> = a.iter().map(render).collect();
            format!("[{}]", parts.join(", "))
        }
        Jv::Obj(o) => {
            let parts: Vec<String> = o
                .iter()
                .map(|(k, v)| format!("{}: {}", esc(k), render(v)))
                .collect();
            format!("{{{}}}", parts.join(", "))
        }
    }
}
