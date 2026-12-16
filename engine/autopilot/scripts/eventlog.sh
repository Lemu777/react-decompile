#!/bin/sh
# events.log 唯一写口/读口。不可变追加流（event-sourced，OpenHands 思路）：每动作一行 JSON。
# 落成真脚本：flock 防并发串味、写后校验、原子追加。崩溃恢复时 state.sh rebuild 读它。
#
#   sh eventlog.sh append <type> <json_payload>     # 追加一条事件
#   sh eventlog.sh recent [N]                       # 最近 N 条（默认 10）
#   sh eventlog.sh timeline                        # 完整时间线（适合报告）
#   sh eventlog.sh count                           # 事件总数
#   sh eventlog.sh artifacts                       # 所有产物路径（去重）
#   sh eventlog.sh findings                        # 关键发现（action_done/reflect 含 summary）
#   sh eventlog.sh wip                             # 半成品清点：$GOAL_DIR/wip 下文件清单（续跑恢复用）
#   sh eventlog.sh audit                           # 一致性断言：JSON 均合法、无空 type
#
# 退出码：0 正常；1 用法/环境错；2 日志不存在/损坏；3 写失败
set -u
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
. "$SCRIPT_DIR/workspace.sh"   # 固化工作区自动检测
: "${AUTOPILOT_DIR:?eventlog: AUTOPILOT_DIR 未设}"
[ -n "${GOAL_ID:-}" ] || { echo "✗ eventlog: GOAL_ID 空" >&2; exit 1; }

GOAL_DIR="$AUTOPILOT_DIR/$GOAL_ID"
L="$GOAL_DIR/events.log"
LOCK="$GOAL_DIR/.events.lock"
mkdir -p "$GOAL_DIR"

valid_json() { python3 -c "import json,sys;json.loads(sys.argv[1])" "$1" 2>/dev/null; }

case "${1:-recent}" in
  append)
    TYPE="${2:-event}"
    PAYLOAD="$3"
    [ -z "$PAYLOAD" ] && PAYLOAD='{}'   # 注意：不能用 ${3:-{}}，dash 中 {} 的 } 会提前闭合参数展开
    valid_json "$PAYLOAD" || { echo "✗ eventlog append: payload 非合法 JSON: $PAYLOAD" >&2; exit 1; }
    TS=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
    LINE=$(python3 -c "import json,sys;print(json.dumps({'ts':sys.argv[1],'type':sys.argv[2],'payload':json.loads(sys.argv[3])},ensure_ascii=False))" "$TS" "$TYPE" "$PAYLOAD")
    (
      flock -x 9
      printf '%s\n' "$LINE" >> "$L"
    ) 9>"$LOCK"
    # 写后校验：末行可解析且 type 匹配
    LAST=$(tail -1 "$L")
    echo "$LAST" | python3 -c "import json,sys;e=json.loads(sys.stdin.read());sys.exit(0 if e.get('type')=='$TYPE' else 3)" 2>/dev/null \
      || { echo "✗ eventlog: 写后校验失败" >&2; exit 3; }
    echo "eventlog: +$TYPE ($L 共 $(wc -l < "$L") 行)"
    exit 0 ;;

  recent)
    N="${2:-10}"
    [ -s "$L" ] || { echo "✗ eventlog: 日志不存在或为空" >&2; exit 2; }
    tail -n "$N" "$L" | while IFS= read -r line; do
      python3 -c "import json,sys;e=json.loads(sys.argv[1]);p=e.get('payload',{});print(f\"{e['ts'][11:19]} [{e['type']}] {p.get('what',p.get('summary',''))}\")" "$line" 2>/dev/null \
        || echo "(损坏行: $line)"
    done
    exit 0 ;;

  timeline)
    [ -s "$L" ] || { echo "✗ eventlog: 日志不存在或为空" >&2; exit 2; }
    while IFS= read -r line; do
      python3 -c "import json,sys;e=json.loads(sys.argv[1]);p=e.get('payload',{});print(f\"{e['ts']}  [{e['type']}] {p.get('what',p.get('summary',''))}\");a=p.get('artifact');print(f'    📦 {a}') if a else None" "$line" 2>/dev/null \
        || echo "(损坏行: $line)"
    done < "$L"
    exit 0 ;;

  count)
    [ -s "$L" ] || { echo 0; exit 0; }
    wc -l < "$L"; exit 0 ;;

  artifacts)
    [ -s "$L" ] || { echo "✗ eventlog: 日志不存在或为空" >&2; exit 2; }
    python3 - "$L" <<'PYEOF'
import json,sys
arts=set()
for line in open(sys.argv[1]):
    line=line.strip()
    if not line: continue
    try: e=json.loads(line)
    except: continue
    p=e.get("payload",{})
    a=p.get("artifact")
    if a: arts.add(a)
for a in sorted(arts): print(a)
PYEOF
    exit 0 ;;

  findings)
    [ -s "$L" ] || { echo "✗ eventlog: 日志不存在或为空" >&2; exit 2; }
    python3 - "$L" <<'PYEOF'
import json,sys
seen=set()
for line in open(sys.argv[1]):
    line=line.strip()
    if not line: continue
    try: e=json.loads(line)
    except: continue
    t=e.get("type"); p=e.get("payload",{})
    if t in ("action_done","reflect") and p.get("summary"):
        s=p["summary"]
        if s not in seen:
            seen.add(s); print(f"- {s}")
PYEOF
    exit 0 ;;

  wip)
    WIPD="$GOAL_DIR/wip"
    if [ ! -d "$WIPD" ]; then echo "（半成品文件夹不存在: $WIPD）"; exit 0; fi
    python3 - "$WIPD" <<'PYEOF'
import os, sys, datetime
root = sys.argv[1]
n = 0
for dirpath, _, files in os.walk(root):
    for fn in sorted(files):
        p = os.path.join(dirpath, fn)
        try:
            st = os.stat(p)
        except OSError:
            continue
        n += 1
        mt = datetime.datetime.fromtimestamp(st.st_mtime, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        print(f"{mt}Z  {st.st_size:>10}B  {os.path.relpath(p, root)}")
print(f"共 {n} 个半成品文件于 {root}")
PYEOF
    exit 0 ;;

  audit)
    [ -s "$L" ] || { echo "✗ eventlog: 日志不存在或为空" >&2; exit 2; }
    BAD=$(python3 - "$L" <<'PYEOF'
import json,sys
bad=0; n=0
for line in open(sys.argv[1]):
    line=line.strip()
    if not line: continue
    n+=1
    try:
        e=json.loads(line)
        if not e.get("type"): bad+=1
    except: bad+=1
print(bad)
PYEOF
)
    [ "$BAD" = "0" ] && echo "AUDIT_OK events=$(wc -l < "$L")" || { echo "✗ eventlog audit: 有 $BAD 行损坏/空 type" >&2; exit 3; }
    exit 0 ;;

  *) echo "✗ eventlog: 用法 sh eventlog.sh append <type> <json>|recent [N]|timeline|count|artifacts|findings|wip|audit" >&2; exit 1 ;;
esac
