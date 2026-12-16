#!/bin/sh
# workspace.sh —— 固化工作区自动检测（AUTOPILOT_DIR 的唯一真源）。
# 解决两类中断丢件事故：
#   ① 沙箱重置后 $HOME/.autopilot 消失 → 半成品/状态全丢；
#   ② 环境迁移后不知道根目录到底在哪。
# 解析链（命中即停，选中后回写指针固化）：
#   1. $AUTOPILOT_DIR            显式环境变量（最高优先，向后兼容）
#   2. $AUTOPILOT_WORKSPACE      指定的持久工作区 → 其下 .autopilot/（或直接指向根）
#   3. 指针文件 $HOME/.autopilot-root   上次成功检测的固化记录
#   4. 探测候选：已建根（有标记或任务）优先 → /workspace/.autopilot、$HOME/.autopilot、$PWD/.autopilot
#   5. 候选中第一个可创建/可写目录
#   6. 兜底 /tmp/.autopilot-fallback（打印 ⚠ 非持久警告）
# 用法：
#   · 被 source：所有脚本/env.sh 开头 `. "$SCRIPT_DIR/workspace.sh"`（静默，仅必要时 stderr 提示）
#   · 直接执行：`sh workspace.sh` → 打印检测详情（probe 模式）
# 导出：AUTOPILOT_DIR、APX（scripts 目录绝对路径）、APX_ROOT_SOURCE、GOAL_ID（若有 .active）
# POSIX sh，set -u 下可安全 source（不改动位置参数 $@）。

# ---- 定位本文件所在目录（执行 / bash source / zsh source 均可用）----
# 注意：zsh 的 ${(%):-%x} 必须放进单引号交给 eval，否则 dash 解析期直接报 Bad substitution
if [ -n "${ZSH_VERSION:-}" ]; then
  APX_SELF_DIR=$(cd "$(dirname "$(eval 'printf %s "${(%):-%x}"' 2>/dev/null)")" 2>/dev/null && pwd)
elif [ -n "${BASH_SOURCE:-}" ]; then
  APX_SELF_DIR=$(cd "$(dirname "$BASH_SOURCE")" 2>/dev/null && pwd)
else
  APX_SELF_DIR=$(cd "$(dirname "$0")" 2>/dev/null && pwd)
fi
[ -n "${APX_SELF_DIR:-}" ] || APX_SELF_DIR="."
: "${APX:=}"
[ -n "$APX" ] || APX="$APX_SELF_DIR"

APX_PROBE=0
if [ "$(basename -- "${0:-}" 2>/dev/null)" = "workspace.sh" ] && [ "${1:-}" = "probe" ]; then
  APX_PROBE=1
fi

APX_POINTER="$HOME/.autopilot-root"

_apx_note() { printf '%s\n' "$*" >&2; }

_apx_creatable() {
  # 目录不存在则创建；存在则测试可写。成功=0
  if [ ! -d "$1" ]; then
    mkdir -p "$1" 2>/dev/null || return 1
  fi
  _t=$(mktemp "$1/.wtest.XXXXXX" 2>/dev/null) || return 1
  rm -f "$_t" 2>/dev/null
  return 0
}

_apx_taskcount() {
  _tc=0
  for _d in "$1"/*/; do
    [ -d "$_d" ] || continue
    if [ -f "$_d/state.json" ] || [ -f "$_d/events.log" ]; then _tc=$((_tc + 1)); fi
  done
  printf '%s' "$_tc"
}

_apx_established() {
  # 已被 autopilot 使用过的根：有自描述标记，或至少一个含 state.json/events.log 的任务目录
  [ -d "$1" ] || return 1
  if [ -f "$1/.autopilot-marker" ]; then return 0; fi
  _n=$(_apx_taskcount "$1")
  [ "$_n" -gt 0 ]
}

# ---- 候选清单（换行分隔，按持久性优先级）----
APX_CANDS=""
_apx_add() {
  [ -n "$1" ] || return 0
  case "
$APX_CANDS
" in
    *"
$1
"*) return 0 ;;
  esac
  if [ -z "$APX_CANDS" ]; then APX_CANDS="$1"; else APX_CANDS="$APX_CANDS
$1"; fi
}
_apx_add "${AUTOPILOT_DIR:-}"
if [ -n "${AUTOPILOT_WORKSPACE:-}" ]; then
  _apx_add "$AUTOPILOT_WORKSPACE/.autopilot"
  _apx_add "$AUTOPILOT_WORKSPACE"
fi
_apx_add "/workspace/.autopilot"
_apx_add "$HOME/.autopilot"
_apx_add "$PWD/.autopilot"

APX_ROOT=""
APX_SRC=""
# 说明：候选遍历一律用 here-doc + while read（zsh 默认不对无引号变量做分词，
# 且部分脚本在 set -u 下运行，故不采用改 IFS + for 的写法）。

# 第 0 步：显式 $AUTOPILOT_DIR 环境变量最高优先（向后兼容旧用法）
if [ -n "${AUTOPILOT_DIR:-}" ]; then
  if _apx_established "$AUTOPILOT_DIR" || _apx_creatable "$AUTOPILOT_DIR"; then
    APX_ROOT="$AUTOPILOT_DIR"; APX_SRC="env: AUTOPILOT_DIR"
  else
    _apx_note "⚠ workspace: \$AUTOPILOT_DIR=$AUTOPILOT_DIR 不可写，转入自动检测"
  fi
fi

# 第 1 步：$AUTOPILOT_WORKSPACE 指定的持久工作区
if [ -z "$APX_ROOT" ] && [ -n "${AUTOPILOT_WORKSPACE:-}" ]; then
  for _c in "$AUTOPILOT_WORKSPACE/.autopilot" "$AUTOPILOT_WORKSPACE"; do
    if _apx_established "$_c" || _apx_creatable "$_c"; then
      APX_ROOT="$_c"; APX_SRC="env: AUTOPILOT_WORKSPACE"; break
    fi
  done
  [ -n "$APX_ROOT" ] || _apx_note "⚠ workspace: AUTOPILOT_WORKSPACE=$AUTOPILOT_WORKSPACE 不可用，转入指针/探测"
fi

# 第 2 步：指针文件（上次检测固化记录；沙箱重置会丢，丢了就走探测）
if [ -z "$APX_ROOT" ] && [ -f "$APX_POINTER" ]; then
  _p=$(cat "$APX_POINTER" 2>/dev/null | tr -d '\n\r')
  if [ -n "$_p" ] && [ -d "$_p" ] && _apx_creatable "$_p"; then
    APX_ROOT="$_p"; APX_SRC="pointer: $APX_POINTER"
  fi
fi

# 第 3 步：探测 —— 已建根优先（半成品就藏在这里，绝不弃之于不顾）
if [ -z "$APX_ROOT" ]; then
  while IFS= read -r _c; do
    [ -n "$_c" ] || continue
    case "$_c" in /tmp/*) continue ;; esac
    if _apx_established "$_c"; then
      APX_ROOT="$_c"; APX_SRC="probe: established"; break
    fi
  done <<APX_CAND_LIST
$APX_CANDS
APX_CAND_LIST
fi

# 第 4 步：探测 —— 第一个可创建/可写的候选
if [ -z "$APX_ROOT" ]; then
  while IFS= read -r _c; do
    [ -n "$_c" ] || continue
    case "$_c" in /tmp/*) continue ;; esac
    if _apx_creatable "$_c"; then
      APX_ROOT="$_c"; APX_SRC="probe: writable"; break
    fi
  done <<APX_CAND_LIST
$APX_CANDS
APX_CAND_LIST
fi

# 第 5 步：兜底（非持久，明确警告）
if [ -z "$APX_ROOT" ]; then
  APX_ROOT="/tmp/.autopilot-fallback"
  mkdir -p "$APX_ROOT" 2>/dev/null || { _apx_note "✗ workspace: 所有候选目录均不可写"; }
  APX_SRC="fallback: /tmp（⚠ 非持久，沙箱/重启即失）"
  _apx_note "⚠ workspace: 未找到固化工作区，临时落 /tmp。建议 export AUTOPILOT_WORKSPACE=<持久目录>"
fi

# ---- 初始化选中根：自描述标记 + 指针回写固化 ----
mkdir -p "$APX_ROOT" 2>/dev/null || true
if [ ! -f "$APX_ROOT/.autopilot-marker" ]; then
  printf 'autopilot-root=%s\ncreated=%s\n' "$APX_ROOT" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    > "$APX_ROOT/.autopilot-marker" 2>/dev/null || true
fi
if [ -n "${APX_ROOT:-}" ]; then
  printf '%s' "$APX_ROOT" > "$APX_POINTER" 2>/dev/null || true
fi

# ---- 孤儿根提醒：其他候选里还有任务但没被选中 → 提示迁移，防止半成品失联 ----
while IFS= read -r _c; do
  [ -n "$_c" ] || continue
  [ "$_c" = "$APX_ROOT" ] && continue
  if _apx_established "$_c"; then
    _n=$(_apx_taskcount "$_c")
    [ "$_n" -gt 0 ] && _apx_note "⚠ workspace: 另发现任务根 $_c（$_n 个任务）。迁移: mv $_c/* \"$APX_ROOT/\" && rm -rf $_c"
  fi
done <<APX_CAND_LIST
$APX_CANDS
APX_CAND_LIST

# ---- 导出 + GOAL_ID 推断（有 .active 才填，绝不报错）----
AUTOPILOT_DIR="$APX_ROOT"; export AUTOPILOT_DIR
APX="$APX"; export APX
APX_ROOT_SOURCE="$APX_SRC"; export APX_ROOT_SOURCE
if [ -z "${GOAL_ID:-}" ] && [ -f "$AUTOPILOT_DIR/.active" ]; then
  _g=$(cat "$AUTOPILOT_DIR/.active" 2>/dev/null | tr -d '\n\r')
  [ -n "$_g" ] && GOAL_ID="$_g" && export GOAL_ID
fi

# ---- 心跳搭车（keepalive piggyback）----
# 保活不依赖"模型记得调 pulse"：任何脚本调用都会 source 本文件，
# 只要有活动任务，就把 $GOAL_DIR/.heartbeat 刷新为当前时间戳。
# checkpoint.sh detect 据此判定前次会话是否失活（缺失或 >600s = 已断，本轮必须续跑）。
if [ -z "${APX_NO_HEARTBEAT:-}" ] && [ -n "${GOAL_ID:-}" ] && [ -d "$AUTOPILOT_DIR/$GOAL_ID" ]; then
  printf '%s\n' "$(date +%s)" > "$AUTOPILOT_DIR/$GOAL_ID/.heartbeat" 2>/dev/null || true
fi

# ---- probe 模式（直接执行时）打印详情 ----
if [ "$APX_PROBE" = 1 ]; then
  echo "AUTOPILOT_DIR=$AUTOPILOT_DIR"
  echo "APX_SOURCE=$APX_SRC"
  echo "APX=$APX"
  echo "POINTER=$APX_POINTER$( [ -f "$APX_POINTER" ] && echo ' (已固化)' || echo ' (缺失)' )"
  echo "MARKER=$AUTOPILOT_DIR/.autopilot-marker$( [ -f "$AUTOPILOT_DIR/.autopilot-marker" ] && echo ' (存在)' || echo ' (缺失)' )"
  echo "GOAL_ID=${GOAL_ID:-（无活动任务）}"
  echo "TASKS=$(_apx_taskcount "$AUTOPILOT_DIR")"
fi
# 被 source 时静默退出；最后一行返回 0，避免 set -e 上下文误伤
:
