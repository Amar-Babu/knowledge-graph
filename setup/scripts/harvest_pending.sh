#!/usr/bin/env bash
# harvest_pending.sh — ingest closed-but-not-yet-harvested Claude Code sessions.
#
# Why: SessionEnd hook ingests on session close, but a session that was
# left open and abandoned without a clean close stays as a JSONL on disk
# forever. The daily/weekly digests then see "No notable session activity"
# even though you actually did work.
#
# Strategy: walk ~/.claude/projects/, find JSONLs from the last
# DAYS_BACK days that are NOT yet in processed.txt AND have been quiet
# for INACTIVE_MIN minutes (avoid disrupting an actively-being-written
# session). Harvest each via harvest_session.py.
#
# Env knobs (override via env or inline):
#   DAYS_BACK       look-back window for JSONL mtime (default 30, Claude Code's transcript retention)
#   INACTIVE_MIN    skip JSONLs touched within last N minutes (default 60)
#   DRY_RUN         if "1", just list candidates and exit
#   HARVEST_LIMIT   cap on how many to ingest per invocation (default 20)
#                   protects against accidental backfill behaviour
#
# Usage:
#   harvest_pending.sh                # default knobs
#   DRY_RUN=1 harvest_pending.sh      # show what WOULD be harvested
#   DAYS_BACK=14 INACTIVE_MIN=30 harvest_pending.sh
#
# Idempotent: each session is bookmarked in processed.txt so re-running is
# a no-op for already-harvested IDs.

set -u

DAYS_BACK="${DAYS_BACK:-30}"
INACTIVE_MIN="${INACTIVE_MIN:-60}"
DRY_RUN="${DRY_RUN:-0}"
HARVEST_LIMIT="${HARVEST_LIMIT:-20}"

PROJECTS_DIR="$HOME/.claude/projects"
PROCESSED="$HOME/.claude/graphiti/state/processed.txt"
LOG="$HOME/.claude/graphiti/state/harvest_pending.log"
MCP_DIR="$HOME/.claude/graphiti/graphiti/mcp_server"
HARVESTER="$HOME/.claude/graphiti/bin/harvest_session.py"

mkdir -p "$(dirname "$LOG")"
touch "$PROCESSED"

now() { date -u +%FT%TZ; }
log() { echo "$(now) $*" | tee -a "$LOG" >&2; }

[ -d "$PROJECTS_DIR" ] || { log "no $PROJECTS_DIR — nothing to do"; exit 0; }
[ -x "$HARVESTER"   ] || { log "missing harvester at $HARVESTER"; exit 4; }

# shellcheck disable=SC1091
source "$HOME/.claude/graphiti/env.sh"

# Index before anything can fail, so text survives Claude Code's transcript cleanup.
(cd "$MCP_DIR" && uv run python "$HOME/.claude/graphiti/bin/transcript_index.py" sync >> "$LOG" 2>&1) || log "transcript index sync failed"

log "── harvest_pending start ── DAYS_BACK=$DAYS_BACK INACTIVE_MIN=$INACTIVE_MIN DRY_RUN=$DRY_RUN LIMIT=$HARVEST_LIMIT"

# Find candidate JSONLs:
#   modified within DAYS_BACK days  (-mtime -DAYS_BACK)
#   AND quiet for INACTIVE_MIN min  (-mmin +INACTIVE_MIN)
#   AND at depth 2 ONLY (top-level project session) — excludes
#     subagents/ at depth 4 which aren't real user sessions
#   sorted by mtime ascending so older sessions go first
CANDIDATES=$(find "$PROJECTS_DIR" -mindepth 2 -maxdepth 2 \
    -type f -name '*.jsonl' \
    -mtime "-${DAYS_BACK}" \
    -mmin "+${INACTIVE_MIN}" \
    -print0 2>/dev/null \
    | xargs -0 stat -f '%m %N' 2>/dev/null \
    | sort -n \
    | awk '{$1=""; sub(/^ /,""); print}')

if [ -z "$CANDIDATES" ]; then
    log "no candidates in window"
    exit 0
fi

TOTAL=0
PROCESSED_NOW=0
SKIPPED_BOOKMARK=0
SKIPPED_SHORT=0

while IFS= read -r jsonl; do
    [ -z "$jsonl" ] && continue
    TOTAL=$((TOTAL+1))
    sid=$(basename "$jsonl" .jsonl)

    # Skip if already in processed bookmark
    if grep -qx "$sid" "$PROCESSED"; then
        SKIPPED_BOOKMARK=$((SKIPPED_BOOKMARK+1))
        continue
    fi

    # Skip very small files (< 2 turns won't produce useful facts anyway)
    SIZE=$(stat -f%z "$jsonl" 2>/dev/null || echo 0)
    if [ "$SIZE" -lt 1024 ]; then
        SKIPPED_SHORT=$((SKIPPED_SHORT+1))
        continue
    fi

    if [ "$PROCESSED_NOW" -ge "$HARVEST_LIMIT" ]; then
        log "  hit HARVEST_LIMIT=$HARVEST_LIMIT — stopping (re-run to continue)"
        break
    fi

    if [ "$DRY_RUN" = "1" ]; then
        log "  WOULD harvest $sid (size=${SIZE}B  $(basename "$(dirname "$jsonl")"))"
        PROCESSED_NOW=$((PROCESSED_NOW+1))
        continue
    fi

    log "  harvesting $sid (size=${SIZE}B  $(basename "$(dirname "$jsonl")"))"
    (
        cd "$MCP_DIR" || exit 1
        uv run python "$HARVESTER" "$jsonl" >> "$LOG" 2>&1
    )
    rc=$?
    if [ $rc -ne 0 ]; then
        log "    ✗ harvest_session.py exit=$rc for $sid"
    else
        PROCESSED_NOW=$((PROCESSED_NOW+1))
    fi
done <<< "$CANDIDATES"

log "── harvest_pending done ── total=$TOTAL processed_now=$PROCESSED_NOW skipped_bookmark=$SKIPPED_BOOKMARK skipped_short=$SKIPPED_SHORT"
