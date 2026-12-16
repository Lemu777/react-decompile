#!/usr/bin/env python3
"""对拍裁判：比较 Python 基线与 Rust harness 的 results.json，报告行为差异。

用法: python3 diffcheck.py <baseline.json> <rust.json> [--tol 1e-9]

退出码: 0 全部一致 / 1 存在差异 / 2 用法或文件错误。
比较规则（递归）:
- 一侧成功一侧异常 → 差异；两侧异常 → 异常类型名（冒号前首词）须一致。
- int 严格相等；float 用相对容差 --tol；str/bool/None/null 精确相等；
  list 长度与逐元素一致；dict 键集合一致且逐键一致。
- "__type__" 标记结构按整包 JSON 严格比较。
"""
import json
import math
import sys
from pathlib import Path

TOL = 1e-9


def fail(msg):
    print(f"diffcheck: {msg}", file=sys.stderr)
    return 2


def compare_case(base, rust, tol):
    """返回差异描述列表（空 = 一致）。"""
    ds = []
    bok, rok = base["ok"], rust["ok"]
    if bok != rok:
        tag = "py raised but rust returned" if bok else "rust raised but py returned"
        other = rust.get("value") if bok else base.get("value")
        ds.append(f"{tag}: {other!r}")
        return ds
    if not bok:
        pe, re_ = base["err"], rust["err"]
        ptype = pe.split(":", 1)[0].strip()
        rtype = re_.split(":", 1)[0].strip()
        if ptype != rtype:
            ds.append(f"exception type {ptype} != {rtype} (py={pe!r} rust={re_!r})")
        return ds
    walk_pub(base["value"], rust["value"], "$", ds, tol)
    return ds


def walk_pub(pa, pb, path, ds, tol):
    """结构化递归比较（独立实现，便于测试）。"""
    if isinstance(pa, dict) and isinstance(pb, dict):
        if "__type__" in pa or "__type__" in pb:
            if pa != pb:
                ds.append(f"{path}: tagged value {pa!r} != {pb!r}")
            return
        ka, kb = set(pa), set(pb)
        if ka != kb:
            ds.append(f"{path}: keys differ py-only={sorted(ka-kb)} rust-only={sorted(kb-ka)}")
            return
        for k in sorted(ka):
            walk_pub(pa[k], pb[k], f"{path}.{k}", ds, tol)
    elif isinstance(pa, list) and isinstance(pb, list):
        if len(pa) != len(pb):
            ds.append(f"{path}: len {len(pa)} != {len(pb)}")
            return
        for i, (x, y) in enumerate(zip(pa, pb)):
            walk_pub(x, y, f"{path}[{i}]", ds, tol)
    elif isinstance(pa, bool) or isinstance(pb, bool):
        if pa is not pb:
            ds.append(f"{path}: bool {pa!r} != {pb!r}")
    elif isinstance(pa, (int, float)) and isinstance(pb, (int, float)):
        if isinstance(pa, int) and isinstance(pb, int):
            if pa != pb:
                ds.append(f"{path}: int {pa} != {pb}")
        elif isinstance(pa, float) and isinstance(pb, float) and math.isnan(pa) and math.isnan(pb):
            pass
        elif not math.isclose(float(pa), float(pb), rel_tol=tol, abs_tol=tol):
            ds.append(f"{path}: float {pa!r} != {pb!r} (tol {tol})")
    elif pa != pb:
        ds.append(f"{path}: {pa!r} != {pb!r}")


def main():
    args = sys.argv[1:]
    tol = TOL
    if "--tol" in args:
        i = args.index("--tol")
        if i + 1 >= len(args):
            return fail("--tol needs a value")
        try:
            tol = float(args[i + 1])
            args = args[:i] + args[i + 2:]
        except ValueError:
            return fail("--tol must be a float")
    if len(args) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    paths = [Path(p) for p in args]
    for p in paths:
        if not p.is_file():
            return fail(f"not found: {p}")
    try:
        base = json.loads(paths[0].read_text(encoding="utf-8"))
        rust = json.loads(paths[1].read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return fail(f"bad json: {e}")
    bcases = {c["name"]: c for c in base.get("cases", [])}
    rcases = {c["name"]: c for c in rust.get("cases", [])}
    if not bcases:
        return fail("baseline has no cases")
    only_b = sorted(set(bcases) - set(rcases))
    only_r = sorted(set(rcases) - set(bcases))
    if only_b or only_r:
        return fail(f"case names differ: py-only={only_b} rust-only={only_r}")

    diffs = []
    for name in bcases:
        for d in compare_case(bcases[name], rcases[name], tol):
            diffs.append(f"[{name}] {d}")
    if diffs:
        print(f"DIFFCHECK: FAIL ({len(diffs)} difference(s))")
        for d in diffs:
            print(f"  - {d}")
        return 1
    print(f"DIFFCHECK: PASS ({len(bcases)} cases identical)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
