//! harness：按 cases.json 逐条调用 lib，按行协议输出结果。
//! 行格式: <name>\tok\t<json> | <name>\terr\t<Type>: <msg>
//! 新增/修改用例时同步改这里的调用表 —— 以 cases.json 为准。

mod jv;
use jv::Jv;
use std::io::Write;

fn emit(out: &mut String, name: &str, r: Result<Jv, String>) {
    match r {
        Ok(v) => out.push_str(&format!("{name}\tok\t{}\n", jv::render(&v))),
        Err(e) => out.push_str(&format!("{name}\terr\t{e}\n")),
    }
}

fn dict(pairs: Vec<(&str, Jv)>) -> Jv {
    Jv::Obj(pairs.into_iter().map(|(k, v)| (k.to_string(), v)).collect())
}

fn str_arr(v: Vec<String>) -> Jv {
    Jv::Arr(v.into_iter().map(Jv::Str).collect())
}

fn i64_arr(v: Vec<i64>) -> Jv {
    Jv::Arr(v.into_iter().map(Jv::Int).collect())
}

fn main() {
    let mut out = String::new();

    // floor_div_mod
    for (name, a, b) in [
        ("fdm/pos", 7, 2),
        ("fdm/neg-dividend", -7, 2),
        ("fdm/neg-divisor", 7, -2),
        ("fdm/both-neg", -7, -2),
        ("fdm/exact", -8, 2),
        ("fdm/zero", 5, 0),
    ] {
        let r = demo_translated::floor_div_mod(a, b)
            .map(|(q, r)| Jv::Obj(vec![("q".into(), Jv::Int(q)), ("r".into(), Jv::Int(r))]));
        emit(&mut out, name, r);
    }

    // mean
    for (name, xs) in [
        ("mean/basic", vec![1.0, 2.0, 3.0, 4.0]),
        ("mean/floats", vec![0.1, 0.2, 0.3]),
        ("mean/empty", vec![]),
        ("mean/negs", vec![-3.0, -4.0]),
    ] {
        emit(&mut out, name, demo_translated::mean(&xs).map(Jv::Float));
    }

    // classify
    for (name, n) in [
        ("cls/zero", 0),
        ("cls/neg", -5),
        ("cls/even", 42),
        ("cls/odd", 7),
    ] {
        emit(
            &mut out,
            name,
            Ok(demo_translated::classify(n).map_or(Jv::Null, |s| Jv::Str(s.into()))),
        );
    }

    // word_stats
    for (name, text) in [
        ("ws/ascii", "hello rust world"),
        ("ws/unicode", "中文 测试 data 🚀🚀"),
        ("ws/empty", "   "),
        ("ws/one", "singleton"),
    ] {
        let r = demo_translated::word_stats(text);
        let v = dict(vec![
            ("n_words", Jv::Int(r.n_words as i64)),
            ("n_chars", Jv::Int(r.n_chars as i64)),
            ("n_bytes", Jv::Int(r.n_bytes as i64)),
            ("longest", Jv::Str(r.longest)),
        ]);
        emit(&mut out, name, Ok(v));
    }

    // ranked
    let rk_basic = vec![("alice", 90), ("bob", 85), ("carol", 90)];
    let rk_tie = vec![("x", 1), ("a", 1), ("m", 1)];
    for (name, s) in [
        ("rk/basic", &rk_basic),
        ("rk/empty", &vec![]),
        ("rk/tie", &rk_tie),
    ] {
        emit(&mut out, name, Ok(str_arr(demo_translated::ranked(s))));
    }

    // running_sum
    for (name, xs) in [
        ("rs/basic", vec![1, 2, 3, 4]),
        ("rs/negs", vec![5, -5, 10, -10]),
        ("rs/empty", vec![]),
    ] {
        emit(
            &mut out,
            name,
            Ok(i64_arr(demo_translated::running_sum(&xs))),
        );
    }

    // parse_port
    for (name, s) in [
        ("pp/ok", "8080"),
        ("pp/zero", "0"),
        ("pp/notnum", "abc"),
        ("pp/range", "99999"),
        ("pp/space", " 42 "),
        ("pp/floatstr", "80.5"),
    ] {
        emit(&mut out, name, demo_translated::parse_port(s).map(Jv::Int));
    }

    // has_negative
    for (name, xs) in [
        ("hn/yes", vec![1.0, -2.0, 3.0]),
        ("hn/no", vec![1.0, 2.0, 3.0]),
        ("hn/empty", vec![]),
    ] {
        emit(
            &mut out,
            name,
            Ok(Jv::Bool(demo_translated::has_negative(&xs))),
        );
    }

    // average_default
    emit(
        &mut out,
        "avgd/basic",
        Ok(Jv::Float(demo_translated::average_default(
            &[1.0, 2.0, 3.0],
            0.0,
        ))),
    );
    emit(
        &mut out,
        "avgd/empty",
        Ok(Jv::Float(demo_translated::average_default(&[], 0.0))),
    );
    emit(
        &mut out,
        "avgd/seeded",
        Ok(Jv::Float(demo_translated::average_default(
            &[4.0, 4.0],
            4.0,
        ))),
    );

    let stdout = std::io::stdout();
    let mut lock = stdout.lock();
    lock.write_all(out.as_bytes()).expect("write stdout");
}
