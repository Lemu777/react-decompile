#!/usr/bin/env python3
"""捕获任意可执行文件/二进制（C/C++/Go/JS/原生二进制…）的 CLI 行为基线。

用法:
  python3 baseline_cli.py --bin ./target [--args-prefix "--flag"] \
      --cases cases.json --out baseline.json [--timeout 5]

cases.json 格式:
  [
    {"name": "case-name", "args": ["--x", "1"], "stdin": ""},
    ...
  ]

输出 baseline.json 与 baseline.py 同 schema：
  {"module": "<bin名>", "cases": [
      {"name":..., "ok":true, "value":{"stdout":"...", "exit":0}},
      {"name":..., "ok":false, "err":"Exit: <code>: <stderr截断>"}
  ]}

说明:
- 结果按 cases 顺序一一对应；stdout/stderr 统一转 str（UTF-8，errors=replace），便于 diffcheck 递归比较。
- 非零退出码视为错误路径（ok=false），与"异常即被捕获的行为"对齐。
- 用例需要在沙箱内运行，禁止联网执行目标。
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path


def run_case(binary, case, timeout, args_prefix):
    args = [binary, *args_prefix, *[str(a) for a in case.get("args", [])]]
    stdin = case.get("stdin", "")
    try:
        proc = subprocess.run(
            args,
            input=stdin.encode() if isinstance(stdin, str) else stdin,
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "err": f"Timeout: exceeded {timeout}s"}
    except OSError as e:
        return {"ok": False, "err": f"OSError: {e}"}

    stdout = proc.stdout.decode("utf-8", errors="replace")
    stderr = proc.stderr.decode("utf-8", errors="replace")
    if proc.returncode != 0:
        return {
            "ok": False,
            "err": f"Exit: {proc.returncode}: {stderr.strip()[:200]}",
        }
    return {"ok": True, "value": {"stdout": stdout, "exit": proc.returncode}}


def main():
    ap = argparse.ArgumentParser(description="CLI 行为基线捕获")
    ap.add_argument("--bin", required=True, help="目标可执行文件路径")
    ap.add_argument("--cases", required=True, help="cases.json")
    ap.add_argument("--out", required=True, help="输出的 baseline.json")
    ap.add_argument("--timeout", type=float, default=5.0)
    ap.add_argument("--args-prefix", nargs="*", default=[], help="固定前置参数")
    args = ap.parse_args()

    binary = Path(args.bin)
    if not binary.is_file():
        print(f"baseline_cli: binary not found: {binary}", file=sys.stderr)
        return 2
    cases_path = Path(args.cases)
    if not cases_path.is_file():
        print(f"baseline_cli: cases not found: {cases_path}", file=sys.stderr)
        return 2
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    if not isinstance(cases, list) or not cases:
        print("baseline_cli: cases.json must be a non-empty list", file=sys.stderr)
        return 2
    for i, c in enumerate(cases):
        if not isinstance(c, dict) or "name" not in c:
            print(f"baseline_cli: bad case at index {i}: need name", file=sys.stderr)
            return 2

    binary_abs = str(binary.resolve())
    results = [{"name": c["name"], **run_case(binary_abs, c, args.timeout, args.args_prefix)}
               for c in cases]
    out = {"module": binary.stem, "cases": results}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    ok_n = sum(1 for r in results if r["ok"])
    print(f"baseline_cli: {len(results)} cases -> {args.out} ({ok_n} ok, {len(results)-ok_n} error)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
