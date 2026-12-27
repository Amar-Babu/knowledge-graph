#!/usr/bin/env bash
# Parallel backfill — spawn N workers, each processing a shard of unprocessed JSONL files.
#
# Usage:
#   backfill_parallel.sh                   # default: WORKERS=10
#   WORKERS=5 backfill_parallel.sh         # override concurrency
#   backfill_parallel.sh --recent 30       # last 30 days only
#   backfill_parallel.sh --limit 50        # stop after this many total successes
#
# Why parallel?
#   Each harvester call is an independent LLM+embedding job. The bottleneck is
#   per-call latency (~15-30s), not local CPU. Running N in parallel multiplies
#   throughput up to the subscription rate limit. Each worker holds SEMAPHORE_LIMIT=1
#   internal concurrency so aggregate = WORKERS.
#
# Atomic processed-list:
#   Workers append to state/processed.txt via flock(1) to avoid write races.

set -euo pipefail

# shellcheck source=/dev/null
source "$HOME/.claude/graphiti/env.sh"
# Each worker uses 1 internal concurrent add_episode so aggregate = WORKERS
export SEMAPHORE_LIMIT=1

WORKERS="${WORKERS:-10}"
GRAPHITI_DIR="$HOME/.claude/graphiti/graphiti/mcp_server"
HARVESTER="$HOME/.claude/graphiti/bin/harvest_session.py"
PROJECTS_DIR="$HOME/.claude/projects"
STATE_DIR="$HOME/.claude/graphiti/state"
PROCESSED="$STATE_DIR/processed.txt"
LOG="$STATE_DIR/backfill.log"
PID_FILE="$STATE_DIR/backfill.pids"
mkdir -p "$STATE_DIR"
touch "$PROCESSED"
: > "$PID_FILE"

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

# Ensure Neo4j is up
if ! docker ps --filter name=neo4j-graphiti --format '{{.Status}}' | grep -q '^Up'; then
  docker start neo4j-graphiti >/dev/null
  sleep 5
fi

# Build candidate list (oldest first), strip already-processed.
find_args=("-name" "*.jsonl")
# Exclude subagent transcripts — they share sessionId with the parent session
# and should not be backfilled separately (double-counting, wasted LLM calls).
find_args+=("-not" "-path" "*/subagents/*")
[ -n "$recent_days" ] && find_args+=("-mtime" "-${recent_days}")

tmp_all=$(mktemp)
tmp_pending=$(mktemp)
find "$PROJECTS_DIR" "${find_args[@]}" -print0 2>/dev/null \
  | xargs -0 -I{} stat -f "%m %N" {} 2>/dev/null \
  | sort -n \
  | awk '{ $1=""; sub(/^ /, ""); print }' > "$tmp_all"

# Filter out already-processed session IDs.
# Processed file stores full UUIDs; session filenames are <uuid>.jsonl
# Note: NR==FNR trick fails when first file is empty, so we branch explicitly.
if [ -s "$PROCESSED" ]; then
  awk 'NR==FNR { seen[$1]=1; next } {
    split($0, parts, "/"); f = parts[length(parts)]; sub(/\.jsonl$/, "", f);
    if (!seen[f]) print;
  }' "$PROCESSED" "$tmp_all" > "$tmp_pending"
else
  cp "$tmp_all" "$tmp_pending"
fi

total_all=$(wc -l < "$tmp_all" | tr -d ' ')
total_pending=$(wc -l < "$tmp_pending" | tr -d ' ')
already=$(( total_all - total_pending ))

echo "[backfill-parallel] $(date -u +%FT%TZ) starting: WORKERS=${WORKERS}, candidates=${total_all}, already=${already}, pending=${total_pending}, limit=${limit:-∞}" | tee -a "$LOG"

if [ "$total_pending" -eq 0 ]; then
  echo "[backfill-parallel] nothing to do" | tee -a "$LOG"
  rm -f "$tmp_all" "$tmp_pending"
  exit 0
fi

# Dispatch: xargs -P runs up to WORKERS in parallel.
# Each invocation harvests one JSONL.
export GRAPHITI_DIR HARVESTER

cd "$GRAPHITI_DIR"
# Trap: kill children on INT/TERM
trap 'echo "[backfill-parallel] interrupted" | tee -a "$LOG"; pkill -P $$ 2>/dev/null; exit 130' INT TERM

# Use process substitution + a monitor script.
applied=0
{
  cat "$tmp_pending" | xargs -n 1 -P "$WORKERS" -I{} bash -c '
    f="$1"
    uv run --project "$GRAPHITI_DIR" python "$HARVESTER" "$f" >> "'"$LOG"'" 2>&1 \
      && printf "✓"  || printf "✗"
  ' _ {}
} &
main_pid=$!
echo "$main_pid" > "$PID_FILE"
wait "$main_pid" || true

echo "" >> "$LOG"
echo "[backfill-parallel] $(date -u +%FT%TZ) done." | tee -a "$LOG"
rm -f "$tmp_all" "$tmp_pending"
