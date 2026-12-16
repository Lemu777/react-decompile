#!/usr/bin/env python3
"""把 Rust harness 的行输出转成 results.json（harness 契约的 Python 端）。

用法: python3 to_results.py <module_name> < results.txt > results.json

行协议（tab 分隔，与 SKILL.md harness 模板一致）:
  <name>\tok\t<json-value>          成功：value 须为合法 JSON 字面量
  <name>\terr\t<Type>: <message>    异常：类型名+消息
顺序即结果顺序；重复 case 名视为 harness 缺陷（报错退出）。
"""
import json
import sys


def main():
    if len(sys.argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    module = sys.argv[1]
    cases = []
    seen = set()
    for lineno, line in enumerate(sys.stdin, 1):
        line = line.rstrip("\n")
        if not line:
            continue
        parts = line.split("\t", 2)
        if len(parts) != 3 or parts[1] not in ("ok", "err"):
            print(f"to_results: line {lineno} malformed (need name\\tok|err\\tpayload)", file=sys.stderr)
            return 2
        name, kind, payload = parts
        if name in seen:
            print(f"to_results: duplicate case name {name!r}", file=sys.stderr)
            return 2
        seen.add(name)
        if kind == "err":
            cases.append({"name": name, "ok": False, "err": payload})
            continue
        try:
            value = json.loads(payload)
        except json.JSONDecodeError as e:
            print(f"to_results: line {lineno} ({name!r}) bad json value: {e}", file=sys.stderr)
            return 2
        cases.append({"name": name, "ok": True, "value": value})
    json.dump({"module": module, "cases": cases}, sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
