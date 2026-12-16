#!/usr/bin/env python3
"""捕获 Python 模块的行为基线（golden snapshot），供转译后对拍。

用法: python3 baseline.py <module.py> <cases.json> <out.json>

cases.json 格式:
[
  {"name": "case-name",
   "call": {"func": "func_name", "args": [1, 2], "kwargs": {"x": 3}}}
]

输出 out.json: {"module": "<stem>", "cases": [{"name":..., "ok":true, "value":<json>}
                                              | {"name":..., "ok":false, "err":"ExcType: msg"}]}
约定: 用例返回值须为 JSON 兼容类型（str/int/float/bool/None/list/dict[str,·]）；
tuple 一律转 list；dict key 须为 str。结果按 cases 顺序一一对应。
"""
import importlib.util
import json
import sys
from pathlib import Path


def to_jsonable(value):
    """把返回值转成 JSON 兼容结构；不兼容则回退 repr 字符串并打标记。"""
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        pass
    if isinstance(value, tuple):
        return [to_jsonable(v) for v in value]
    if isinstance(value, set):
        return {"__type__": "set", "items": sorted(repr(v) for v in value)}
    if isinstance(value, bytes):
        return {"__type__": "bytes", "hex": value.hex()}
    return {"__type__": "repr", "text": repr(value)}


def load_module(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_case(mod, call):
    func = getattr(mod, call["func"], None)
    if func is None or not callable(func):
        return {"ok": False, "err": f"BaselineError: no callable {call['func']!r} in module"}
    args = call.get("args", [])
    kwargs = call.get("kwargs", {})
    try:
        value = func(*args, **kwargs)
    except Exception as e:  # 异常本身就是被捕获的行为
        return {"ok": False, "err": f"{type(e).__name__}: {e}"}
    try:
        return {"ok": True, "value": to_jsonable(value)}
    except Exception as e:
        return {"ok": False, "err": f"BaselineError: serializing result failed: {e}"}


def main():
    if len(sys.argv) != 4:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    module_path, cases_path, out_path = (Path(p) for p in sys.argv[1:4])
    for p in (module_path, cases_path):
        if not p.is_file():
            print(f"baseline: not found: {p}", file=sys.stderr)
            return 2
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    if not isinstance(cases, list) or not cases:
        print("baseline: cases.json must be a non-empty list", file=sys.stderr)
        return 2
    for i, c in enumerate(cases):
        if not isinstance(c, dict) or "name" not in c or not isinstance(c.get("call"), dict) \
                or "func" not in c["call"]:
            print(f"baseline: bad case at index {i}: need name+call.func", file=sys.stderr)
            return 2

    mod = load_module(module_path)
    results = [{"name": c["name"], **run_case(mod, c["call"])} for c in cases]
    out = {"module": module_path.stem, "cases": results}
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    ok_n = sum(1 for r in results if r["ok"])
    print(f"baseline: {len(results)} cases -> {out_path} ({ok_n} ok, {len(results)-ok_n} raised)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
