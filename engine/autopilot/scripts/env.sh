#!/bin/sh
# env.sh —— 路径解析助手。在「同一次 Bash 调用」内 source 它即可一次性导好所有变量。
# 用法（放在多行命令开头）：
#   . "/path/to/autopilot-skill/scripts/env.sh" [GOAL_ID]
# 说明：本 harness 每次 Bash 调用是全新 shell，export 不跨调用。因此：
#   · AUTOPILOT_DIR 由 workspace.sh 自动检测（固化工作区，跨沙箱重置可找回），无需手工 export；
#     如需强制指定：export AUTOPILOT_DIR=<根> 或 AUTOPILOT_WORKSPACE=<持久工作区>；
#   · 若传 GOAL_ID，用它；否则读 $AUTOPILOT_DIR/.active；
#   · 半成品（未完成中间文件）一律写 $WIP_DIR，成品写 $WORK_DIR。
# 导出：AUTOPILOT_DIR / APX / GOAL_ID / GOAL_DIR / WORK_DIR / WIP_DIR
GIVEN="${1:-}"
if [ -n "$GIVEN" ]; then GOAL_ID="$GIVEN"; export GOAL_ID; fi
# —— source 场景下定位自身目录（bash/zsh/dash 全兼容）——
# zsh 扩展放进单引号交给 eval，避免 dash 解析期 Bad substitution
if [ -n "${ZSH_VERSION:-}" ]; then
  _ENV_SELF=$(cd "$(dirname "$(eval 'printf %s "${(%):-%x}"' 2>/dev/null)")" 2>/dev/null && pwd)
elif [ -n "${BASH_SOURCE:-}" ]; then
  _ENV_SELF=$(cd "$(dirname "$BASH_SOURCE")" 2>/dev/null && pwd)
else
  _ENV_SELF=$(cd "$(dirname "$0")" 2>/dev/null && pwd)
fi
. "$_ENV_SELF/workspace.sh"
: "${AUTOPILOT_DIR:?env: 无法解析 AUTOPILOT_DIR}"
: "${GOAL_ID:?env: 无法解析 GOAL_ID（请传参或先建任务写 .active）}"
export GOAL_DIR="$AUTOPILOT_DIR/$GOAL_ID"
export WORK_DIR="$GOAL_DIR/work"
export WIP_DIR="$GOAL_DIR/wip"
mkdir -p "$GOAL_DIR" "$WORK_DIR" "$WIP_DIR"
echo "env: AUTOPILOT_DIR=$AUTOPILOT_DIR ($APX_ROOT_SOURCE)"
echo "      GOAL_ID=$GOAL_ID  GOAL_DIR=$GOAL_DIR"
echo "      WORK_DIR=$WORK_DIR  WIP_DIR=$WIP_DIR  APX=$APX"
