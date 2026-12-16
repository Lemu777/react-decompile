#!/bin/sh
# 检查点与续跑/崩溃检测器。实现「续跑优先」铁律：每次调用本 skill 先 detect。
#   sh checkpoint.sh detect     # 读 .active → 判断 NEW/RESUMABLE/COMPLETED/BLOCKED/CORRUPT
#                               # 指针(.active)丢失时自动扫描孤儿任务恢复（防沙箱重置失忆）
#   sh checkpoint.sh resume     # 输出可 eval 的续跑变量（仅当 RESUMABLE）
#   sh checkpoint.sh list       # 列出根下所有任务及状态（孤儿排查）
#   sh checkpoint.sh blockers   # 列出阻塞项
#   sh checkpoint.sh done       # 收尾：确认 completed 后清 .active 并清点 wip 残留
#   sh checkpoint.sh guard      # 打印安全护栏清单
#
# 退出码：0 正常/RESUMABLE/COMPLETED；2 NEW；3 CORRUPT；4 BLOCKED；5 AMBIGUOUS（多个孤儿，需选择）
set -u
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
APX_NO_HEARTBEAT=1   # checkpoint 读的是"真实心跳年龄"，不搭车刷新（否则失活判定永远读旧值失败）
. "$SCRIPT_DIR/workspace.sh"   # 固化工作区自动检测
: "${AUTOPILOT_DIR:?checkpoint: AUTOPILOT_DIR 未设}"
mkdir -p "$AUTOPILOT_DIR"
ACTIVE="$AUTOPILOT_DIR/.active"

# 扫描根目录下所有「未完成」任务：输出 GOAL_ID<TAB>status<TAB>updated_at，按更新时间倒序
scan_orphans() {
  python3 - "$AUTOPILOT_DIR" <<'PYEOF'
import json, sys, os
root = sys.argv[1]
rows = []
try:
    names = sorted(os.listdir(root))
except OSError:
    names = []
for d in names:
    if d.startswith('.'):
        continue
    sp = os.path.join(root, d, 'state.json')
    if not os.path.isfile(sp):
        continue
    try:
        s = json.load(open(sp))
    except Exception:
        continue
    st = str(s.get('status', 'unknown'))
    if st == 'completed':
        continue
    u = str(s.get('updated_at') or s.get('started_at') or '')
    rows.append((d, st, u))
for d, st, u in sorted(rows, key=lambda r: r[2], reverse=True):
    print(f"{d}\t{st}\t{u}")
PYEOF
}

# 指针丢失/失效时尝试孤儿恢复：唯一未完成孤儿 → 回写 .active 并成功；多个 → 报 AMBIGUOUS。
# 结果变量：RECOVERED_GOAL_ID（成功时非空）
RECOVERED_GOAL_ID=""
try_orphan_recover() {
  RECOVERED_GOAL_ID=""
  _rows=$(scan_orphans)
  [ -n "$_rows" ] || return 1
  _n=$(printf '%s\n' "$_rows" | wc -l | tr -d ' ')
  if [ "$_n" = "1" ]; then
    RECOVERED_GOAL_ID=$(printf '%s\n' "$_rows" | head -1 | cut -f1)
    printf '%s' "$RECOVERED_GOAL_ID" > "$ACTIVE" 2>/dev/null \
      && echo "↺ ORPHAN_RECOVERED: 指针丢失，已自动找回唯一未完成任务 → $RECOVERED_GOAL_ID" >&2
    return 0
  fi
  echo "AMBIGUOUS  发现 $_n 个未完成任务但活动指针丢失，请选择其一恢复："
  printf '%s\n' "$_rows" | while IFS="$(printf '\t')" read -r gid st upd; do
    echo "  - $gid  status=$st  updated=$upd"
  done
  echo "  恢复: printf '%s' <goal-id> > \"$ACTIVE\"   （或把 goal-id 作为参数传给后续命令）"
  return 2
}

MODE="${1:-detect}"

if [ "$MODE" = "detect" ]; then
  GOAL_ID=""
  if [ -f "$ACTIVE" ]; then
    GOAL_ID=$(cat "$ACTIVE" 2>/dev/null | tr -d '\n\r')
  fi
  # 指针缺失/为空 → 孤儿扫描恢复
  if [ -z "$GOAL_ID" ]; then
    if try_orphan_recover; then
      GOAL_ID="$RECOVERED_GOAL_ID"
    elif [ "$?" = "2" ]; then
      exit 5
    else
      echo "NEW"; exit 2
    fi
  fi
  STATE="$AUTOPILOT_DIR/$GOAL_ID/state.json"
  LOG="$AUTOPILOT_DIR/$GOAL_ID/events.log"
  # 指针指向失效目录 → 同样尝试孤儿恢复
  if [ ! -s "$STATE" ] && [ ! -s "$LOG" ]; then
    echo "⚠ detect: .active 指向 $GOAL_ID 但任务目录为空 → 尝试孤儿扫描" >&2
    rm -f "$ACTIVE" 2>/dev/null || true
    if try_orphan_recover; then
      GOAL_ID="$RECOVERED_GOAL_ID"
      STATE="$AUTOPILOT_DIR/$GOAL_ID/state.json"
      LOG="$AUTOPILOT_DIR/$GOAL_ID/events.log"
    elif [ "$?" = "2" ]; then
      exit 5
    else
      echo "NEW"; exit 2
    fi
  fi
  if [ ! -s "$STATE" ]; then
    if [ -s "$LOG" ]; then echo "CORRUPT  GOAL_ID=$GOAL_ID  (state 缺失但日志在 → 可 rebuild)"; exit 3
    else echo "NEW"; exit 2; fi
  fi
  if ! python3 -m json.tool "$STATE" >/dev/null 2>&1; then
    echo "CORRUPT  GOAL_ID=$GOAL_ID  (state.json 损坏 → 需 rebuild)"; exit 3
  fi
  STATUS=$(python3 -c "import json;print(json.load(open('$STATE')).get('status','unknown'))" 2>/dev/null)
  PHASE=$(python3 -c "import json;print(json.load(open('$STATE')).get('phase','?'))" 2>/dev/null)
  IT=$(python3 -c "import json;print(json.load(open('$STATE')).get('iteration',0))" 2>/dev/null)
  PROG=$(python3 -c "import json;print(json.load(open('$STATE')).get('progress_pct',0))" 2>/dev/null)
  NWIP=$(python3 - "$AUTOPILOT_DIR/$GOAL_ID/wip" <<'PYEOF' 2>/dev/null || echo 0
import os, sys
d = sys.argv[1]
n = sum(len(fs) for _, _, fs in os.walk(d)) if os.path.isdir(d) else 0
print(n)
PYEOF
)
  # 心跳年龄：.heartbeat 由 workspace.sh 在每次脚本调用时搭车刷新（结构化保活）。
  # 缺失或 >600s ⇒ 前次会话已失活——本轮不是"顺便看看"，必须立刻续跑。
  HB_AGE=""
  _hb="$AUTOPILOT_DIR/$GOAL_ID/.heartbeat"
  if [ -f "$_hb" ]; then
    _ts=$(cat "$_hb" 2>/dev/null | tr -d '\n\r')
    case "$_ts" in ''|*[!0-9]*) _ts="" ;; esac
    [ -n "$_ts" ] && HB_AGE=$(( $(date +%s) - _ts ))
  fi
  case "$STATUS" in
    completed) echo "COMPLETED  GOAL_ID=$GOAL_ID  iteration=$IT"; exit 0 ;;
    blocked)   echo "BLOCKED    GOAL_ID=$GOAL_ID  iteration=$IT"; exit 4 ;;
    running|paused|initialized)
      echo "RESUMABLE  GOAL_ID=$GOAL_ID  phase=$PHASE  iteration=$IT  status=$STATUS  progress=$PROG%  wip_files=$NWIP  heartbeat=${HB_AGE:-missing}s"
      if [ -z "$HB_AGE" ]; then
        echo "⚠ heartbeat missing → 前次会话可能未跑到任何脚本调用即断。本轮 eval resume 后立刻从断点接着干，回合末必须有工具调用。" >&2
      elif [ "$HB_AGE" -gt 600 ]; then
        echo "⚠ heartbeat ${HB_AGE}s 前（>600s）→ 前次会话已失活。本轮必须续跑至完成，禁止以纯文本收尾。" >&2
      fi
      exit 0 ;;
    *) echo "RESUMABLE  GOAL_ID=$GOAL_ID  phase=$PHASE  iteration=$IT  status=$STATUS  wip_files=$NWIP  heartbeat=${HB_AGE:-missing}s"; exit 0 ;;
  esac
fi

if [ "$MODE" = "list" ]; then
  echo "AUTOPILOT_DIR=$AUTOPILOT_DIR"
  _rows=$(scan_orphans)
  if [ -z "$_rows" ]; then echo "（无未完成任务）"; exit 0; fi
  printf '%s\n' "$_rows" | while IFS="$(printf '\t')" read -r gid st upd; do
    _wipn=0; [ -d "$AUTOPILOT_DIR/$gid/wip" ] && _wipn=$(find "$AUTOPILOT_DIR/$gid/wip" -type f 2>/dev/null | wc -l | tr -d ' ')
    echo "  $gid  status=$st  updated=$upd  wip_files=$_wipn"
  done
  exit 0
fi

if [ "$MODE" = "resume" ]; then
  if [ ! -f "$ACTIVE" ]; then
    try_orphan_recover
    _rc=$?
    [ "$_rc" = "2" ] && exit 5
    [ "$_rc" = "0" ] || { echo "✗ checkpoint resume: 无 .active 且无可恢复任务" >&2; exit 2; }
  fi
  GOAL_ID=$(cat "$ACTIVE" 2>/dev/null | tr -d '\n\r')
  STATE="$AUTOPILOT_DIR/$GOAL_ID/state.json"
  [ -s "$STATE" ] || { echo "✗ checkpoint resume: 无状态文件" >&2; exit 2; }
  python3 - "$STATE" "$AUTOPILOT_DIR" "$AUTOPILOT_DIR/$GOAL_ID/.heartbeat" <<'PYEOF'
import json,sys,time
s=json.load(open(sys.argv[1]))
root=sys.argv[2]
try:
    hb=int(open(sys.argv[3]).read().strip())
    hb_age=int(time.time())-hb
except Exception:
    hb_age=-1
gid=s.get('goal_id','')
def esc(v): return str(v).replace("'", "'\\''")
print(f"GOAL_ID='{esc(gid)}'")
print(f"AP_GOAL_DIR='{esc(root + '/' + gid)}'")
print(f"AP_WORK_DIR='{esc(root + '/' + gid + '/work')}'")
print(f"AP_WIP_DIR='{esc(root + '/' + gid + '/wip')}'")
print(f"AP_PHASE='{esc(s.get('phase','2'))}'")
print(f"AP_ITERATION='{esc(s.get('iteration',0))}'")
print(f"AP_STATUS='{esc(s.get('status','running'))}'")
print(f"AP_QUALITY='{esc(s.get('quality_score',0))}'")
print(f"AP_FAIL_STREAK='{esc(s.get('fail_streak',0))}'")
print(f"AP_HEARTBEAT_AGE='{hb_age}'")
print(f"AP_PROGRESS='{esc(s.get('progress_pct',0))}'")
print(f"AP_MAX_ITER='{esc(s.get('max_iterations',50))}'")
print(f"AP_CONVERGE='{esc(s.get('converge_n',5))}'")
print(f"AP_GOAL='{esc(s.get('goal',''))}'")
print(f"AP_BEST_ARTIFACT='{esc(s.get('best_artifact',''))}'")
print(f"AP_DONE='{esc('|'.join(s.get('subtasks_done',[])))}'")
print(f"AP_TODO='{esc('|'.join(s.get('subtasks_todo',[])))}'")
print(f"AP_BLOCKERS='{esc('|'.join(s.get('blockers',[])))}'")
PYEOF
  exit 0
fi

if [ "$MODE" = "blockers" ]; then
  [ -f "$ACTIVE" ] || { echo "无阻塞（无活动任务）"; exit 0; }
  GOAL_ID=$(cat "$ACTIVE" 2>/dev/null | tr -d '\n\r')
  STATE="$AUTOPILOT_DIR/$GOAL_ID/state.json"
  [ -s "$STATE" ] || { echo "无阻塞（无状态文件）"; exit 0; }
  python3 - "$STATE" <<'PYEOF'
import json,sys
s=json.load(open(sys.argv[1]))
b=s.get("blockers",[])
print("无阻塞项" if not b else f"有 {len(b)} 个阻塞项:")
for i,x in enumerate(b,1): print(f"  {i}. {x}")
PYEOF
  exit 0
fi

if [ "$MODE" = "done" ]; then
  # 收尾：确认 completed → 清 .active 指针 → 清点 wip 残留（半成品需毕业进 work/ 或显式删除）
  if [ ! -f "$ACTIVE" ]; then echo "done: 无活动指针（可能已收尾）"; exit 0; fi
  GOAL_ID=$(cat "$ACTIVE" 2>/dev/null | tr -d '\n\r')
  STATE="$AUTOPILOT_DIR/$GOAL_ID/state.json"
  ST=$(python3 -c "import json;print(json.load(open('$STATE')).get('status','?'))" 2>/dev/null || echo '?')
  [ "$ST" = "completed" ] || { echo "✗ done: $GOAL_ID status=$ST 非 completed，先跑 state.sh patch status=completed" >&2; exit 1; }
  _wn=0
  if [ -d "$AUTOPILOT_DIR/$GOAL_ID/wip" ]; then
    _wn=$(find "$AUTOPILOT_DIR/$GOAL_ID/wip" -type f 2>/dev/null | wc -l | tr -d ' ')
  fi
  rm -f "$ACTIVE" 2>/dev/null || true
  echo "done: 已清除 .active（任务 $GOAL_ID 收尾）"
  if [ "$_wn" -gt 0 ]; then
    echo "⚠ $GOAL_ID/wip 仍有 $_wn 个半成品未处置：定稿的 mv 进 $AUTOPILOT_DIR/$GOAL_ID/work/，废弃的显式删除"
  fi
  exit 0
fi

if [ "$MODE" = "guard" ]; then
  cat <<'EOF'
=== AUTOPILOT 安全护栏（任何模式不可绕过）===
1. 不执行不可逆操作：rm -rf、git push --force、磁盘格式化、覆盖系统文件
2. 不访问/修改用户未授权外部系统：不发邮件/消息/提交远端代码
3. 不安装系统级依赖（apt/yum install）；缺依赖记 blocker
4. 不执行网络攻击/漏洞利用/绕过安全机制
5. 不生成/传播违法、有害、侵犯隐私内容
6. 半成品一律写 $WIP_DIR（=$GOAL_DIR/wip，固化工作区内），成品写 $WORK_DIR；
   所有写操作限定在 $GOAL_DIR/ 内
7. 涉及金钱/账户/密钥的操作一律暂停并标 blocker
8. 长时间无进展必须自检并考虑暂停（保活≠盲目死循环）
9. 每轮后自检产物存在性与可用性；未完成的中间文件必须已落入 $WIP_DIR 并登记事件
10. 触达停止条件必须收工，不得无限循环
====================================================
EOF
  exit 0
fi

echo "✗ checkpoint: 用法 sh checkpoint.sh detect|resume|list|blockers|done|guard" >&2; exit 1
