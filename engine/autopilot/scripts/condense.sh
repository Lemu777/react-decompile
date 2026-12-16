#!/bin/sh
# condense.sh —— 上下文压缩（OpenHands Condenser 思路）。长程任务事件数超过 condense_at 时，
# 把早期事件摘要进 state.condensed_summary，并只保留最近 KEEP 条原始事件用于续跑，
# 既保住可恢复性，又压住每轮加载的上下文体积。
set -u
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
. "$SCRIPT_DIR/workspace.sh"   # 固化工作区自动检测
: "${AUTOPILOT_DIR:?condense: AUTOPILOT_DIR 未设}"
[ -n "${GOAL_ID:-}" ] || { echo "✗ condense: GOAL_ID 空" >&2; exit 1; }
GOAL_DIR="$AUTOPILOT_DIR/$GOAL_ID"
STATE="$GOAL_DIR/state.json"; LOG="$GOAL_DIR/events.log"
[ -s "$STATE" ] || { echo "✗ condense: 无状态文件" >&2; exit 2; }
python3 -m json.tool "$STATE" >/dev/null 2>&1 || { echo "✗ condense: state.json 损坏" >&2; exit 2; }

python3 - "$STATE" "$LOG" "$SCRIPT_DIR" <<'PYEOF'
import json,sys,os,datetime
state_path,log_path,script_dir=sys.argv[1],sys.argv[2],sys.argv[3]
s=json.load(open(state_path))
KEEP=int(s.get("condense_at",60))//2 + 15   # 保留最近约 45 条原始事件
try:
    lines=[l for l in open(log_path) if l.strip()]
except FileNotFoundError:
    print("condense: 无事件日志，跳过"); sys.exit(0)
if len(lines) < KEEP+10:
    print(f"condense: 事件数 {len(lines)} < 阈值，暂不需压缩"); sys.exit(0)

early=lines[:-KEEP]; recent=lines[-KEEP:]
# 摘要早期事件
summary=[]
done_n=failed_n=0
for l in early:
    try: e=json.loads(l)
    except: continue
    t=e.get("type"); p=e.get("payload",{})
    if t=="action_done":
        done_n+=1
        if p.get("summary"): summary.append(p["summary"])
    elif t=="action_failed":
        failed_n+=1
    elif t=="reflect":
        if "quality" in p: summary.append(f"reflect: quality={p['quality']}")
if s.get("condensed_summary"):
    summary=[s["condensed_summary"]]+summary
condensed="\n".join(summary[-30:])  # 截断防止无限增长
# 回写：裁剪日志 + 更新 state
with open(log_path,"w") as f:
    f.writelines(recent)
s["condensed_summary"]=condensed
s["event_count"]=len(recent)
tmp=state_path+".tmp"
json.dump(s,open(tmp,"w"),ensure_ascii=False,indent=2); open(tmp,"a").write("\n")
os.replace(tmp,state_path)
print(f"condense: 早期 {len(early)} 条已摘要，保留最近 {len(recent)} 条原始事件。done={done_n} failed={failed_n}")
print(f"          摘要预览(末3行):")
for x in summary[-3:]: print(f"            - {x[:70]}")
PYEOF
exit 0
