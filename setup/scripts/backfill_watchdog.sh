#!/usr/bin/env bash
# Backfill watchdog — keeps `make backfill-parallel` alive until done.
#
# Robust against:
#   - Supervisor death   (xargs exits, shell dies, etc.)    → restart
#   - Progress stall     (no new `ingested ` lines in 10m)  → restart
#   - Neo4j container down                                   → docker start, wait, restart
#   - Claude login or usage-limit errors                     → pause, probe every 10 min
#
# Stop conditions (in priority):
#   1. Kill-switch file at ~/.claude/graphiti/state/watchdog.stop
#   2. Backfill completion (all sessions processed)
#
# Start in detached background:
#   nohup ~/.claude/graphiti/bin/backfill_watchdog.sh > /dev/null 2>&1 & disown
#
# Inspect:
#   tail -f ~/.claude/graphiti/state/watchdog.log

set -u

source "$HOME/.claude/graphiti/env.sh"

WD_DIR="$HOME/.claude/graphiti/state"
WD_LOG="$WD_DIR/watchdog.log"
WD_PID="$WD_DIR/watchdog.pid"
WD_STOP="$WD_DIR/watchdog.stop"
WD_PAUSED="$WD_DIR/watchdog.paused"
BACKFILL_LOG="$WD_DIR/backfill.log"
PROCESSED="$WD_DIR/processed.txt"
KB_DIR="$HOME/Repositories/knowledge-graph/setup"

mkdir -p "$WD_DIR"
echo $$ > "$WD_PID"

# Tunable
POLL_SEC=60              # check cadence
STALL_MAX_TICKS=10       # 10 ticks × 60s = 10 min no-progress ⇒ restart
ERROR_THRESHOLD=30       # ≥30 auth/limit errors in a window ⇒ pause
ERROR_WINDOW_LINES=500   # log tail to check
WORKERS=10

log() {
  echo "[$(date -u +%FT%TZ)] $*" >> "$WD_LOG"
}

cleanup() {
  log "watchdog exiting (caught signal)"
  rm -f "$WD_PID"
  exit 0
}
trap cleanup INT TERM

log "=================================================================="
log "watchdog start (pid=$$)"
log "kill switch: touch $WD_STOP"
log "=================================================================="

# State for stall detection
last_ingested_count=-1
stall_ticks=0
consecutive_restarts=0
MAX_RESTARTS_IN_A_ROW=5   # circuit breaker

while true; do
  # --- stop conditions ---

  if [ -f "$WD_STOP" ]; then
    log "kill-switch tripped ($WD_STOP) — exiting"
    rm -f "$WD_STOP" "$WD_PID"
    exit 0
  fi

  if [ -f "$WD_PAUSED" ]; then
    log "paused; sleeping 10 min before probing the Claude CLI"
    sleep 600
    if echo ok | env -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN -u ANTHROPIC_BASE_URL \
        claude -p --safe-mode --setting-sources "" --tools "" --no-session-persistence --model haiku >/dev/null 2>&1; then
      log "Claude CLI works again — resuming"
      rm -f "$WD_PAUSED"
    else
      log "Claude CLI still failing"
    fi
    continue
  fi

  # --- progress check ---

  total=$(find "$HOME/.claude/projects" -name '*.jsonl' 2>/dev/null | wc -l | tr -d ' ')
  done_count=$( [ -f "$PROCESSED" ] && wc -l < "$PROCESSED" 2>/dev/null | tr -d ' ' || echo 0 )
  done_count=${done_count:-0}

  if [ "$done_count" -ge "$total" ] && [ "$total" -gt 0 ]; then
    log "COMPLETE: $done_count / $total sessions processed"
    docker exec -i neo4j-graphiti cypher-shell -u neo4j -p graphiti-local-pw \
      --format plain "MATCH (n) RETURN labels(n)[0] AS k, count(*) AS c ORDER BY c DESC" 2>/dev/null | head >> "$WD_LOG"
    rm -f "$WD_PID"
    exit 0
  fi

  # --- supervisor liveness ---

  super_alive=0
  pgrep -f backfill_parallel.sh >/dev/null && super_alive=1

  # --- stall detection (track ingests, not processed count, since some sessions
  #     legitimately get skipped and don't produce ingest log lines) ---

  ingested_count=$(grep -c "ingested " "$BACKFILL_LOG" 2>/dev/null || echo 0)
  if [ "$ingested_count" = "$last_ingested_count" ] && [ "$super_alive" -eq 1 ]; then
    stall_ticks=$((stall_ticks + 1))
  else
    stall_ticks=0
  fi
  last_ingested_count=$ingested_count

  # --- login / usage-limit detection ---

  recent_errors=0
  if [ -f "$BACKFILL_LOG" ]; then
    recent_errors=$(tail -n "$ERROR_WINDOW_LINES" "$BACKFILL_LOG" 2>/dev/null | grep -ciE 'usage limit|rate limit|/login|401' || true)
  fi
  if [ "$recent_errors" -ge "$ERROR_THRESHOLD" ]; then
    log "ALERT: $recent_errors auth/limit errors in last $ERROR_WINDOW_LINES lines — pausing"
    touch "$WD_PAUSED"
    cd "$KB_DIR" && make backfill-stop >> "$WD_LOG" 2>&1
    continue
  fi

  # --- Neo4j health ---

  neo4j_up=0
  docker ps --filter name=neo4j-graphiti --format '{{.Status}}' 2>/dev/null | grep -q '^Up' && neo4j_up=1
  if [ "$neo4j_up" -eq 0 ]; then
    log "Neo4j container down — attempting restart"
    docker start neo4j-graphiti >> "$WD_LOG" 2>&1 || true
    sleep 10
    # Wait for healthcheck
    for i in 1 2 3 4 5 6; do
      curl -s http://localhost:7474 >/dev/null 2>&1 && break
      sleep 5
    done
    neo4j_up=0
    docker ps --filter name=neo4j-graphiti --format '{{.Status}}' 2>/dev/null | grep -q '^Up' && neo4j_up=1
    if [ "$neo4j_up" -eq 0 ]; then
      log "Neo4j failed to come back — giving up this tick, trying again in ${POLL_SEC}s"
      sleep "$POLL_SEC"
      continue
    fi
    log "Neo4j back up"
  fi

  # --- decide: restart needed? ---

  need_restart=0
  reason=""
  if [ "$super_alive" -eq 0 ]; then
    need_restart=1; reason="supervisor dead"
  elif [ "$stall_ticks" -ge "$STALL_MAX_TICKS" ]; then
    need_restart=1; reason="stall ${stall_ticks}×${POLL_SEC}s with no new ingests"
  fi

  if [ "$need_restart" -eq 1 ]; then
    consecutive_restarts=$((consecutive_restarts + 1))
    if [ "$consecutive_restarts" -gt "$MAX_RESTARTS_IN_A_ROW" ]; then
      log "FATAL: $consecutive_restarts restarts in a row without sustained progress — giving up"
      log "       inspect $BACKFILL_LOG and $WD_LOG, then touch $WD_STOP OR manually resume"
      touch "$WD_PAUSED"   # use the same pause marker
      continue
    fi
    log "RESTART (#$consecutive_restarts): $reason — progress=$done_count/$total ingested=$ingested_count"
    cd "$KB_DIR"
    make backfill-stop >> "$WD_LOG" 2>&1
    sleep 5
    nohup bash "$HOME/.claude/graphiti/bin/backfill_parallel.sh" \
      > "$WD_DIR/backfill.stdout" 2>&1 &
    disown
    stall_ticks=0
    sleep 30   # give workers time to spawn
    # Reset the "consecutive restart" counter only after we see sustained progress
  else
    # Progress was made this tick — reset restart counter
    if [ "$ingested_count" -gt "$last_ingested_count" ] 2>/dev/null || [ "$stall_ticks" -eq 0 ]; then
      consecutive_restarts=0
    fi
  fi

  sleep "$POLL_SEC"
done
