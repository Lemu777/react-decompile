#!/bin/sh
# state.json 唯一写口/重建口。外壳 sh，JSON 操作交 python3（原子写 + json.tool 复验）。
# 落到真实脚本：无锁不行、无原子写不行、无写后校验不行。
#
#   sh state.sh init "目标"          # 不存在则初始化；存在且合法则跳过
#   sh state.sh patch k=v [k=v ...]  # 读-改-原子写-校验（每轮收工调；自动盖 updated_at）
#   sh state.sh append key=val [...] # 向数组字段追加（subtasks_done/findings/blockers/artifacts）
#   sh state.sh rebuild              # 从 events.log 尾部重建（损坏/续跑缺失时）
#   sh state.sh show                 # 友好打印当前状态摘要
#
# 退出码：0 正常；1 用法/环境错；2 事件日志不可用(rebuild 时)；3 state.json 损坏且非 rebuild
set -u
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
. "$SCRIPT_DIR/workspace.sh"   # 固化工作区自动检测（AUTOPILOT_DIR/GOAL_ID 唯一真源）
: "${AUTOPILOT_DIR:?state: AUTOPILOT_DIR 未设}"
[ -n "${GOAL_ID:-}" ] || { echo "✗ state: GOAL_ID 空（且无 .active）→ 会写错 state" >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "✗ state: 缺 python3" >&2; exit 1; }

GOAL_DIR="$AUTOPILOT_DIR/$GOAL_ID"
F="$GOAL_DIR/state.json"
LOG="$GOAL_DIR/events.log"
mkdir -p "$GOAL_DIR" "$GOAL_DIR/wip"

valid() { [ -s "$F" ] && python3 -m json.tool "$F" >/dev/null 2>&1; }

write_state() {
  # $1=mode; 其余 argv 透传 python
  python3 - "$F" "$GOAL_ID" "$@" <<'PYEOF'
import json,sys,os,tempfile,datetime
path,goal_id,mode=sys.argv[1],sys.argv[2],sys.argv[3]
rest=sys.argv[4:]
try:
    with open(path) as f: s=json.load(f)
    if not isinstance(s,dict): raise ValueError("root not object")
except Exception:
    s={}
s.setdefault("goal_id",goal_id)
NOW=datetime.datetime.now(getattr(datetime,"UTC",datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")

ARRAY_FIELDS={"subtasks_done","subtasks_todo","findings","blockers","artifacts","strategies_tried"}
NUM_FIELDS={"iteration","quality_score","fail_streak","max_iterations","converge_n","progress_pct","event_count","condense_at"}

if mode=="init":
    goal_text=rest[0] if rest else ""
    defaults={
        "goal": goal_text, "phase":"0", "iteration":0, "status":"initialized",
        "subtasks_done":[], "subtasks_todo":[], "findings":[], "blockers":[],
        "artifacts":[], "strategies_tried":[], "quality_score":0, "fail_streak":0,
        "progress_pct":0, "max_iterations":50, "converge_n":5, "best_artifact":"",
        "mode":"autopilot", "event_count":0, "condense_at":60, "condensed_summary":"",
        "started_at":NOW, "last_pulse":NOW,
    }
    for k,v in defaults.items(): s.setdefault(k,v)
elif mode=="patch":
    for kv in rest:
        if "=" not in kv: continue
        k,v=kv.split("=",1)
        if k in NUM_FIELDS and v not in ("","-"):
            try: s[k]=float(v) if ("." in v) else int(v)
            except ValueError: s[k]=v
        elif k in ARRAY_FIELDS:
            s[k]=[x for x in v.split("|") if x]
        else:
            s[k]=v
elif mode=="append":
    for kv in rest:
        if "=" not in kv: continue
        k,v=kv.split("=",1)
        if k in ARRAY_FIELDS:
            if k not in s or not isinstance(s[k],list): s[k]=[]
            for item in v.split("|"):
                if item and item not in s[k]: s[k].append(item)
            if len(s[k])>200: s[k]=s[k][-200:]
        else:
            if k in NUM_FIELDS and v not in ("","-"):
                try: s[k]=float(v) if ("." in v) else int(v)
                except ValueError: s[k]=v
            else: s[k]=v
elif mode=="rebuild":
    # 从 events.log 重建控制状态
    log=os.path.join(os.path.dirname(path),"events.log")
    it,qs,fs,st,phase="0","0","0","running","2"
    done_tasks=[]; todo=[]; findings=[]; blockers=[]; arts=[]; best=""; goal=""
    if os.path.exists(log):
        with open(log) as f:
            for line in f:
                line=line.strip()
                if not line: continue
                try: e=json.loads(line)
                except Exception: continue
                t=e.get("type"); p=e.get("payload") or {}
                if t=="init":
                    phase="1"
                    if p.get("goal"): goal=p["goal"]
                elif t=="decision": phase="2"
                elif t in ("action_started","action_done","action_failed"):
                    phase="2"
                    if t=="action_done":
                        if p.get("artifact"): arts.append(p["artifact"])
                        if p.get("summary"): best=p.get("artifact") or best
                elif t=="reflect":
                    if "quality" in p: qs=str(p["quality"])
                    if "fail_streak" in p: fs=str(p["fail_streak"])
                elif t=="complete":
                    st="completed"; phase="4"
                elif t=="blocker":
                    blockers.append(p.get("what","?"))
        # 估计迭代轮数：统计 reflect 事件数
        n_reflect=sum(1 for line in open(log) if '"reflect"' in line)
        it=str(max(0,n_reflect))
    s["phase"]=phase; s["iteration"]=int(it or 0)
    s["quality_score"]=float(qs) if "." in qs else int(qs or 0)
    s["fail_streak"]=int(fs or 0); s["status"]=st
    if goal: s["goal"]=goal
    if arts: s["artifacts"]=arts
    if blockers: s["blockers"]=blockers
    if best: s["best_artifact"]=best

s["updated_at"]=NOW
d=os.path.dirname(path)
fd,tmp=tempfile.mkstemp(dir=d,prefix=".state-",suffix=".tmp")
with os.fdopen(fd,"w") as f: json.dump(s,f,ensure_ascii=False,indent=2); f.write("\n")
os.replace(tmp,path)
PYEOF
  python3 -m json.tool "$F" >/dev/null 2>&1 || { echo "✗ state: 写后 json 校验失败 → $F 不可信" >&2; exit 3; }
}

case "${1:-}" in
  init)
    shift; GOAL_TEXT="${1:-}"
    [ -n "$GOAL_TEXT" ] || { echo "✗ state init: 缺目标描述" >&2; exit 1; }
    if [ -e "$F" ]; then
      valid || { echo "✗ state: 已存在但损坏 → 改调 'sh state.sh rebuild'" >&2; exit 3; }
      echo "state: $F 已存在且合法，跳过初始化"
    else
      write_state init "$GOAL_TEXT"
      printf '%s' "$GOAL_ID" > "$AUTOPILOT_DIR/.active" 2>/dev/null || true  # 自动钉住活动指针，杜绝忘写 .active 导致失忆
      echo "state: 已初始化 $F（.active 已指向 $GOAL_ID）"
    fi
    exit 0 ;;
  patch)
    shift; [ "$#" -ge 1 ] || { echo "✗ state patch: 用法 patch k=v ..." >&2; exit 1; }
    valid || { echo "✗ state: 写入前发现损坏 → 先 'sh state.sh rebuild'" >&2; exit 3; }
    write_state patch "$@"; echo "state: 已补丁 $F（$*)"; exit 0 ;;
  append)
    shift; [ "$#" -ge 1 ] || { echo "✗ state append: 用法 append key=val ..." >&2; exit 1; }
    valid || { echo "✗ state: 写入前发现损坏 → 先 'sh state.sh rebuild'" >&2; exit 3; }
    write_state append "$@"; echo "state: 已追加 $F（$*)"; exit 0 ;;
  rebuild)
    [ -s "$LOG" ] || { echo "✗ state rebuild: 事件日志缺失/为空，无重建源" >&2; exit 2; }
    [ -e "$F" ] && cp -f "$F" "$F.bak" 2>/dev/null || true
    write_state rebuild
    echo "state: 已从事件日志重建 $F（iteration=$(python3 -c "import json;print(json.load(open('$F')).get('iteration',0))") status=$(python3 -c "import json;print(json.load(open('$F')).get('status','?'))")）"
    exit 0 ;;
  show)
    valid || { echo "✗ state: 文件损坏 → $F" >&2; exit 3; }
    python3 - "$F" <<'PYEOF'
import json,sys
s=json.load(open(sys.argv[1]))
print("="*60)
print(f"目标: {s.get('goal','(未设置)')[:80]}")
print(f"阶段: {s.get('phase','?')}  迭代: {s.get('iteration',0)}  状态: {s.get('status','?')}")
print(f"质量分: {s.get('quality_score',0)}  连败: {s.get('fail_streak',0)}  进度: {s.get('progress_pct',0)}%")
print(f"已完成子任务: {len(s.get('subtasks_done',[]))}  待办: {len(s.get('subtasks_todo',[]))}")
print(f"关键发现: {len(s.get('findings',[]))}  阻塞: {len(s.get('blockers',[]))}  产物: {len(s.get('artifacts',[]))}")
if s.get('best_artifact'): print(f"最佳产物: {s['best_artifact']}")
print(f"开始: {s.get('started_at','?')}  更新: {s.get('updated_at','?')}")
print("="*60)
PYEOF
    exit 0 ;;
  *) echo "✗ state: 用法 sh state.sh init|patch k=v..|append k=v..|rebuild|show" >&2; exit 1 ;;
esac
