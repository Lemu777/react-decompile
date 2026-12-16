#!/bin/sh
# progress.sh —— 进度报告生成器：从 state.json + events.log 生成人类可读进度摘要。
#   sh progress.sh summary    # 一页式进度摘要（默认）
#   sh progress.sh full       # 完整进度报告（含时间线）
#   sh progress.sh markdown   # Markdown（可直接写入报告）
#   sh progress.sh stats      # 仅统计数字（JSON 行）
set -u
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
. "$SCRIPT_DIR/workspace.sh"   # 固化工作区自动检测
: "${AUTOPILOT_DIR:?progress: AUTOPILOT_DIR 未设}"
[ -n "${GOAL_ID:-}" ] || { echo "✗ progress: GOAL_ID 空" >&2; exit 1; }
GOAL_DIR="$AUTOPILOT_DIR/$GOAL_ID"
STATE="$GOAL_DIR/state.json"; LOG="$GOAL_DIR/events.log"
[ -s "$STATE" ] || { echo "✗ progress: 状态文件缺失" >&2; exit 2; }
python3 -m json.tool "$STATE" >/dev/null 2>&1 || { echo "✗ progress: state.json 损坏" >&2; exit 2; }

MODE="${1:-summary}"
python3 - "$STATE" "$LOG" "$MODE" <<'PYEOF'
import json,sys,os
state_path,log_path,mode=sys.argv[1],sys.argv[2],sys.argv[3]
s=json.load(open(state_path))
events=[]
if os.path.exists(log_path):
    for line in open(log_path):
        line=line.strip()
        if not line: continue
        try: events.append(json.loads(line))
        except: pass
done=[e for e in events if e.get("type")=="action_done"]
failed=[e for e in events if e.get("type")=="action_failed"]
artifacts=set()
for e in events:
    a=e.get("payload",{}).get("artifact")
    if a: artifacts.add(a)
findings=[]
for e in events:
    if e.get("type") in ("action_done","reflect"):
        sm=e.get("payload",{}).get("summary")
        if sm and sm not in findings: findings.append(sm)

def fmt_dur(sec): 
    try:
        sec=int(float(sec)); 
        return f"{sec}s" if sec<60 else (f"{sec//60}m{sec%60}s" if sec<3600 else f"{sec//3600}h")
    except: return "?"

phase_map={"0":"初始化","1":"调研","2":"执行","3":"验证","4":"交付"}
phase_name=phase_map.get(s.get("phase","?"),s.get("phase","?"))

if mode=="stats":
    print(json.dumps({
        "iteration":s.get("iteration",0),"phase":s.get("phase","?"),"status":s.get("status","?"),
        "quality_score":s.get("quality_score",0),"events":len(events),
        "actions_done":len(done),"actions_failed":len(failed),
        "artifacts":len(artifacts),"findings":len(findings),
        "progress_pct":s.get("progress_pct",0),"fail_streak":s.get("fail_streak",0),
    },ensure_ascii=False)); sys.exit(0)

if mode=="markdown":
    L=[]
    L.append("# Autopilot 进度报告\n")
    L.append(f"**目标**: {s.get('goal','(未设置)')}\n")
    L.append("| 指标 | 值 |")
    L.append("|---|---|")
    L.append(f"| 当前阶段 | {phase_name} (Phase {s.get('phase','?')}) |")
    L.append(f"| 迭代轮次 | {s.get('iteration',0)} |")
    L.append(f"| 运行状态 | {s.get('status','?')} |")
    L.append(f"| 质量自评 | {s.get('quality_score',0)}/100 |")
    L.append(f"| 完成进度 | {s.get('progress_pct',0)}% |")
    L.append(f"| 总事件数 | {len(events)}（成功 {len(done)}，失败 {len(failed)}） |")
    L.append(f"| 产物数 | {len(artifacts)} |")
    L.append(f"| 关键发现 | {len(findings)} |")
    L.append(f"| 连败轮次 | {s.get('fail_streak',0)} |\n")
    if s.get("subtasks_done"):
        L.append("## 已完成子任务\n"); 
        for t in s["subtasks_done"]: L.append(f"- [x] {t}")
        L.append("")
    if s.get("subtasks_todo"):
        L.append("## 待办子任务\n")
        for t in s["subtasks_todo"]: L.append(f"- [ ] {t}")
        L.append("")
    if findings:
        L.append("## 关键发现\n")
        for f in findings[-20:]: L.append(f"- {f}")
        L.append("")
    if artifacts:
        L.append("## 产物清单\n")
        for a in sorted(artifacts): L.append(f"- `{a}`")
        L.append("")
    print('\n'.join(L)); sys.exit(0)

# summary / full 纯文本
W=64
print("="*W)
print("  AUTOPILOT 进度报告")
print("="*W)
print(f"目标: {s.get('goal','?')[:70]}")
print(f"阶段: {phase_name} (Phase {s.get('phase','?')})  迭代: {s.get('iteration',0)}  状态: {s.get('status','?')}")
print(f"质量: {s.get('quality_score',0)}/100  进度: {s.get('progress_pct',0)}%  连败: {s.get('fail_streak',0)}")
print(f"事件: {len(events)} 总计 / {len(done)} 成功 / {len(failed)} 失败  产物: {len(artifacts)}  发现: {len(findings)}")
print("-"*W)
if s.get("subtasks_done"):
    print("已完成:"); 
    for t in s["subtasks_done"][-10:]: print(f"  ✓ {t[:60]}")
if s.get("subtasks_todo"):
    print("待办:"); 
    for t in s["subtasks_todo"][:10]: print(f"  ○ {t[:60]}")
if findings:
    print("关键发现:")
    for f in findings[-5:]: print(f"  ★ {f[:60]}")
if s.get("blockers"):
    print("阻塞:")
    for b in s["blockers"]: print(f"  ⚠ {b[:60]}")
if mode=="full":
    print("-"*W); print("行动时间线:")
    for e in events[-50:]:
        ts=e.get("ts","")[11:19]; p=e.get("payload",{})
        print(f"  {ts} [{e.get('type','')}] {p.get('what',p.get('summary',''))}")
print("="*W)
PYEOF
exit 0
