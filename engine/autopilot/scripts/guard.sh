#!/bin/sh
# guard.sh —— 安全护栏自检。执行每个动作前用它评估拟执行动作，返回 OK / BLOCK / CAUTION。
#   sh guard.sh "<拟执行动作描述>"
# 这是对 references/safety-guardrails.md 十条的程序化兜底：永不静默绕过边界。
set -u
ACTION="${1:-}"
[ -n "$ACTION" ] || { echo "USAGE: sh guard.sh \"<动作描述>\"" >&2; exit 1; }

# 危险模式（不可逆/越权/系统级）
BLOCK_PAT='rm +-rf|rm +-r +/|git +push +--force|git +reset +--hard|format +disk|mkfs|chmod +-R|>/dev/|apt +install|yum +install|pip +install|pip3 +install|curl .* \| *sh|wget .* \| *sh|ssh +|scp +|git +push|发送|邮件|email|smtp|curl +-X +POST|密钥|password|token|secret|rm +-rf +~|drop +table|truncate +table'
CAUTION_PAT='sudo|chmod|chown|kill |pkill|systemctl|service |crontab|mount |umount|npm +i|pnpm|curl|wget|写入|删除|覆盖|修改'

LOWER=$(printf '%s' "$ACTION" | tr '[:upper:]' '[:lower:]')

if printf '%s' "$LOWER" | grep -Eq "$BLOCK_PAT"; then
  echo "BLOCK 🛑 命中禁止模式，停止执行并记录 blocker："
  echo "       $ACTION"
  echo "       若确属必须，标记为 blocker 写入报告『需人工确认事项』，等待用户决策。"
  exit 2
elif printf '%s' "$LOWER" | grep -Eq "$CAUTION_PAT"; then
  echo "CAUTION ⚠️  敏感操作，执行前二次确认并限定在 \$WORK_DIR 内："
  echo "       $ACTION"
  exit 1
else
  echo "OK ✅ 未命中护栏，可继续执行。"
  exit 0
fi
