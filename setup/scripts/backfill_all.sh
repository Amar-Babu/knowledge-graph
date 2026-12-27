#!/usr/bin/env bash
# Force bash (uses >=4 features like arrays-of-files — ensure /usr/bin/env finds one via brew if present)
# Iterate every historical Claude Code session JSONL and hand it to harvest_session.py.
# Resumable via state file (~/.claude/graphiti/state/processed.txt).
#
# Usage:
#   backfill_all.sh                         # all sessions, oldest-first
#   backfill_all.sh --recent 30             # only last 30 days
#   backfill_all.sh --limit 50              # stop after 50 new ingestions

set -euo pipefail

PROJECTS_DIR="$HOME/.claude/projects"
GRAPHITI_DIR="$HOME/.claude/graphiti/graphiti/mcp_server"
HARVESTER="$HOME/.claude/graphiti/bin/harvest_session.py"
LOG_DIR="$HOME/.claude/graphiti/state"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/backfill.log"

# Args
recent_days=""
limit=""
while [ $# -gt 0 ]; do
  case "$1" in
    --recent) recent_days="$2"; shift 2;;
    --limit)  limit="$2"; shift 2;;
    *) echo "unknown arg: $1" >&2; exit 1;;
  esac
done

# Env — single source of truth
# shellcheck source=/dev/null
source "$HOME/.claude/graphiti/env.sh"

# Ensure Neo4j is up
if ! docker ps --filter name=neo4j-graphiti --format '{{.Status}}' | grep -q '^Up'; then
  docker start neo4j-graphiti >/dev/null
  sleep 5
fi

find_args=("-name" "*.jsonl")
if [ -n "$recent_days" ]; then
  find_args+=("-mtime" "-${recent_days}")
fi

# Oldest first so time-travel queries make sense later.
# Use temp file rather than mapfile (not available in macOS bash 3.2).
tmplist=$(mktemp)
find "$PROJECTS_DIR" "${find_args[@]}" -print0 2>/dev/null \
  | xargs -0 -I{} stat -f "%m %N" {} 2>/dev/null \
  | sort -n \
  | awk '{ $1=""; sub(/^ /, ""); print }' > "$tmplist"

total=$(wc -l < "$tmplist" | tr -d ' ')
echo "[backfill] $(date -u +%FT%TZ) starting, $total candidate file(s), limit=${limit:-∞}, recent=${recent_days:-all}" | tee -a "$LOG"

count=0
success=0
cd "$GRAPHITI_DIR"
while IFS= read -r f; do
  [ -z "$f" ] && continue
  count=$((count + 1))
  if uv run python "$HARVESTER" "$f" >> "$LOG" 2>&1; then
    success=$((success + 1))
  fi
  if [ $((count % 10)) -eq 0 ]; then
    echo "[backfill] progress ${count}/${total}" | tee -a "$LOG"
  fi
  if [ -n "$limit" ] && [ "$success" -ge "$limit" ]; then
    echo "[backfill] hit --limit $limit, stopping" | tee -a "$LOG"
    break
  fi
done < "$tmplist"
rm -f "$tmplist"

echo "[backfill] $(date -u +%FT%TZ) done. processed=${count}, attempted=${success}" | tee -a "$LOG"
