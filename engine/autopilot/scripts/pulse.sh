#!/bin/sh
# pulse.sh —— 会话保活心跳。实现「反空闲铁律」的最后一环：
# 只要 status=running，每轮末调用本脚本，输出一行进度 + 下一动作提示，并追加一条 pulse 事件。
# 这次调用本身就是一次工具调用 → 会话保持活跃；紧接着执行下一轮（其 Observe 也是工具调用）。
# 绝不在 status=running 时以纯文本收尾。
set -u
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
. "$SCRIPT_DIR/workspace.sh"   # 固化工作区自动检测
: "${AUTOPILOT_DIR:?pulse: AUTOPILOT_DIR 未设}"
[ -n "${GOAL_ID:-}" ] || { echo "✗ pulse: GOAL_ID 空" >&2; exit 1; }
GOAL_DIR="$AUTOPILOT_DIR/$GOAL_ID"
STATE="$GOAL_DIR/state.json"
[ -s "$STATE" ] || { echo "✗ pulse: 无状态文件" >&2; exit 2; }
python3 -m json.tool "$STATE" >/dev/null 2>&1 || { echo "✗ pulse: state.json 损坏" >&2; exit 2; }

TS=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
# 更新 last_pulse
python3 - "$STATE" "$TS" <<'PYEOF'
import json,sys
path,ts=sys.argv[1],sys.argv[2]
s=json.load(open(path))
s["last_pulse"]=ts
tmp=path+".tmp"
json.dump(s,open(tmp,"w"),ensure_ascii=False,indent=2); open(tmp,"a").write("\n")
import os; os.replace(tmp,path)
PYEOF

# 追加 pulse 事件（保活日志）
sh "$SCRIPT_DIR/eventlog.sh" append pulse "{\"ts\":\"$TS\"}" >/dev/null 2>&1 || true

# 输出心跳行
python3 - "$STATE" <<'PYEOF'
import json,sys
s=json.load(open(sys.argv[1]))
goal=s.get("goal","?")[:48]
it=s.get("iteration",0); prog=s.get("progress_pct",0); q=s.get("quality_score",0)
fs=s.get("fail_streak",0); st=s.get("status","?")
todo=s.get("subtasks_todo",[]); done=s.get("subtasks_done",[])
bar="#"*int(prog/10)+"."*(10-int(prog/10))
next_hint=""
if st!="running" and st!="paused":
    next_hint="→ 状态=$st，应进入收尾/停止流程（不要再 pulse）"
elif todo:
    next_hint=f"→ 下一动作：执行待办「{todo[0][:40]}」"
else:
    next_hint="→ 下一动作：对照目标自检 / 收尾交付"
print(f"💓 PULSE  [{bar}] {prog}%  iter={it}  quality={q}  fail_streak={fs}  status={st}")
print(f"     目标: {goal}")
print(f"     已完成 {len(done)} / 待办 {len(todo)}")
print(f"     {next_hint}")
PYEOF
exit 0
