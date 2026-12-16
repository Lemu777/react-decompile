#!/bin/sh
# swarm.sh — 蜂群任务板：登记/认领/完成/失败/文件锁/统计
# 纯 POSIX sh + awk，无外部依赖。
# 状态文件：$SWARM_DIR/board.tsv (id/type/status/desc/note) + findings.md + locks.txt
set -u
SD="${SWARM_DIR:-./.swarm}"
BOARD="$SD/board.tsv"
FINDINGS="$SD/findings.md"
LOCKS="$SD/locks.txt"
MAX="${SWARM_MAX:-6}"

cmd="${1:-}"; [ $# -gt 0 ] && shift

count() { awk -F'\t' -v s="$1" '$3==s{c++} END{print c+0}' "$BOARD" 2>/dev/null; }
row() { awk -F'\t' -v id="$1" '$1==id{print; exit}' "$BOARD" 2>/dev/null; }
rewritestatus() { # id old new
  awk -F'\t' -v OFS='\t' -v id="$1" -v old="$2" -v new="$3" \
    '{ if ($1==id && $3==old) $3=new; print }' "$BOARD" > "$BOARD.t" && mv "$BOARD.t" "$BOARD"
}

case "$cmd" in
  init)
    mkdir -p "$SD"
    printf 'id\ttype\tstatus\tdesc\tnote\n' > "$BOARD"
    printf '# Findings — 跨节点共享发现（派下游节点时贴相关条目进 prompt）\n' > "$FINDINGS"
    : > "$LOCKS"
    echo "board ready: $SD" ;;
  add) # add <id> <type> <desc>
    [ -f "$BOARD" ] || { echo "✗ 先 init"; exit 1; }
    id="${1:-}"; type="${2:-}"; desc="${3:-}"
    [ -n "$id" ] && [ -n "$type" ] && [ -n "$desc" ] || { echo "✗ 用法: add <id> <type> <desc>"; exit 1; }
    [ -n "$(row "$id")" ] && { echo "✗ 节点已存在: $id"; exit 2; }
    printf '%s\t%s\t%s\t%s\t%s\n' "$id" "$type" "queued" "$desc" "-" >> "$BOARD"
    echo "added $id ($type) queued" ;;
  claim) # claim <id> — 并发护栏：running≥MAX 拒绝
    id="${1:-}"; r=$(count running)
    [ "$(count running)" -ge "$MAX" ] && { echo "✗ 并发护栏: running=$r ≥ $MAX，先收结果再派"; exit 3; }
    line=$(row "$id")
    [ -n "$line" ] || { echo "✗ 无此节点: $id"; exit 5; }
    echo "$line" | awk -F'\t' '$3=="queued"{ok=1} END{exit ok?0:1}' || { echo "✗ $id 非 queued: $(echo "$line" | cut -f3)"; exit 5; }
    rewritestatus "$id" queued running
    echo "claimed $id (running=$r+1)" ;;
  done) # done <id> [note]
    id="${1:-}"; note="${2:-done}"
    line=$(row "$id"); [ -n "$line" ] || { echo "✗ 无此节点: $id"; exit 5; }
    echo "$line" | awk -F'\t' '$3=="running"{ok=1} END{exit ok?0:1}' || { echo "✗ $id 非 running"; exit 5; }
    awk -F'\t' -v OFS='\t' -v id="$id" -v n="$note" '{ if ($1==id) $5=n; print }' "$BOARD" > "$BOARD.t" && mv "$BOARD.t" "$BOARD"
    rewritestatus "$id" running done
    echo "done $id" ;;
  fail) # fail <id> <reason>
    id="${1:-}"; reason="${2:-unknown}"
    line=$(row "$id"); [ -n "$line" ] || { echo "✗ 无此节点: $id"; exit 5; }
    awk -F'\t' -v OFS='\t' -v id="$id" -v n="FAILED: $reason" '{ if ($1==id) $5=n; print }' "$BOARD" > "$BOARD.t" && mv "$BOARD.t" "$BOARD"
    rewritestatus "$id" running failed; rewritestatus "$id" queued failed
    echo "failed $id (retry: $0 retry $id)" ;;
  retry)
    rewritestatus "${1:-}" failed queued && echo "requeued ${1:-}" || { echo "✗ 无此节点或非 failed"; exit 5; } ;;
  finding) # finding <node> <text>
    printf '## [%s] %s\n' "${1:-?}" "${2:-}" >> "$FINDINGS"
    echo "finding appended" ;;
  lock) # lock <path> <node> — 冲突 exit 4
    p="${1:-}"; n="${2:-}"
    [ -n "$p" ] && [ -n "$n" ] || { echo "✗ 用法: lock <path> <node>"; exit 1; }
    holder=$(awk -v p="$p" '$1==p{print $2; exit}' "$LOCKS" 2>/dev/null)
    [ -n "$holder" ] && { echo "✗ 文件冲突: $p 已被 $holder 持有"; exit 4; }
    printf '%s\t%s\n' "$p" "$n" >> "$LOCKS"
    echo "locked $p -> $n" ;;
  board)
    [ -f "$BOARD" ] && cat "$BOARD" || echo "✗ 先 init" ;;
  summary)
    [ -f "$BOARD" ] || { echo "✗ 先 init"; exit 1; }
    printf 'total=%s queued=%s running=%s done=%s failed=%s\n' \
      "$(awk 'NR>1' "$BOARD" | wc -l)" "$(count queued)" "$(count running)" "$(count done)" "$(count failed)" ;;
  *)
    echo "用法: swarm.sh init|add <id> <type> <desc>|claim <id>|done <id> [note]|fail <id> <reason>|retry <id>|finding <node> <text>|lock <path> <node>|board|summary"
    [ -n "$cmd" ] && exit 1 ;;
esac
