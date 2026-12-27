#!/usr/bin/env bash
# Rich progress report for the Claude-session KB backfill.
# Usage:
#   progress.sh            one-shot snapshot
#   progress.sh --watch    refresh every 15s until Ctrl-C

set -u

STATE_DIR="$HOME/.claude/graphiti/state"
PROCESSED_FILE="$STATE_DIR/processed.txt"
LOG_FILE="$STATE_DIR/backfill.log"
NEO4J_C="neo4j-graphiti"
NEO4J_P="graphiti-local-pw"
BAR_WIDTH=40

render() {
  # Use tput for colors if available, fall back gracefully.
  if [ -t 1 ] && command -v tput >/dev/null 2>&1; then
    C_RESET=$(tput sgr0); C_BOLD=$(tput bold); C_DIM=$(tput dim)
    C_GREEN=$(tput setaf 2); C_YELLOW=$(tput setaf 3); C_BLUE=$(tput setaf 4); C_RED=$(tput setaf 1)
  else
    C_RESET=""; C_BOLD=""; C_DIM=""; C_GREEN=""; C_YELLOW=""; C_BLUE=""; C_RED=""
  fi

  # Count only real session files, NOT subagent transcripts (which share
  # sessionId with their parent and aren't backfilled separately).
  total=$(find "$HOME/.claude/projects" -name "*.jsonl" -not -path '*/subagents/*' 2>/dev/null | wc -l | tr -d ' ')
  done=$( [ -f "$PROCESSED_FILE" ] && wc -l < "$PROCESSED_FILE" 2>/dev/null | tr -d ' ' || echo 0 )
  done=${done:-0}
  total=${total:-0}

  if [ "$total" -gt 0 ]; then
    pct=$(( done * 100 / total ))
    filled=$(( done * BAR_WIDTH / total ))
    # Clamp at 100% — processed.txt may contain orphan sessionIds whose
    # JSONL files no longer exist (worktrees moved, etc.).
    [ "$pct" -gt 100 ] && pct=100
    [ "$filled" -gt "$BAR_WIDTH" ] && filled=$BAR_WIDTH
  else
    pct=0; filled=0
  fi
  empty=$(( BAR_WIDTH - filled ))
  [ "$empty" -lt 0 ] && empty=0

  # Start time from first log line; fall back to 0 when no backfill has
  # logged a "starting" yet (e.g. only smoke tests ran).
  started_ts=$(grep -m1 "starting" "$LOG_FILE" 2>/dev/null | grep -oE '[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z' | head -1)
  now_epoch=$(date -u +%s)
  if [ -n "$started_ts" ]; then
    started_epoch=$(date -j -u -f '%Y-%m-%dT%H:%M:%SZ' "$started_ts" +%s 2>/dev/null || echo "$now_epoch")
    elapsed=$(( now_epoch - started_epoch ))
    [ "$elapsed" -lt 0 ] && elapsed=0
  else
    # No backfill log yet — don't pretend we've been running since epoch.
    elapsed=0
  fi

  if [ "$done" -gt 0 ] && [ "$elapsed" -gt 0 ]; then
    rate_s=$(( elapsed / done ))
    remaining=$(( total - done ))
    eta_s=$(( elapsed * remaining / done ))
  else
    rate_s=0; remaining=$total; eta_s=0
  fi

  # Formatters
  fmt_hms() {
    local s=$1
    printf "%02dh%02dm%02ds" $((s/3600)) $(((s%3600)/60)) $((s%60))
  }

  pid=$(pgrep -f 'backfill_parallel\.sh|backfill_all\.sh' | head -1 || true)
  # Count the actual Python harvest processes, not the `uv run` wrappers.
  workers=$(pgrep -f 'python.*harvest_session\.py' | wc -l | tr -d ' ')
  if [ -n "$pid" ]; then
    parallel_mode=$(pgrep -fl backfill_parallel.sh >/dev/null 2>&1 && echo " (parallel, ${workers} workers active)" || echo "")
    status_line="${C_GREEN}● running${C_RESET} (pid $pid)${parallel_mode}"
  else
    if [ "$workers" -gt 0 ]; then
      status_line="${C_YELLOW}● workers active${C_RESET} (${workers} harvesters, supervisor exited)"
    else
      status_line="${C_RED}○ NOT running${C_RESET}  (start with 'make backfill-parallel')"
    fi
  fi

  latest=$(grep -oE "ingested [0-9a-f]{8}" "$LOG_FILE" 2>/dev/null | tail -1 | awk '{print $2}')
  [ -z "$latest" ] && latest="—"

  # Graph counts (single cypher round-trip per metric)
  eps=$(docker exec -i "$NEO4J_C" cypher-shell -u neo4j -p "$NEO4J_P" --format plain "MATCH (n:Episodic) RETURN count(n)" 2>/dev/null | tail -1)
  ents=$(docker exec -i "$NEO4J_C" cypher-shell -u neo4j -p "$NEO4J_P" --format plain "MATCH (n:Entity) RETURN count(n)" 2>/dev/null | tail -1)
  facts=$(docker exec -i "$NEO4J_C" cypher-shell -u neo4j -p "$NEO4J_P" --format plain "MATCH ()-[r:RELATES_TO]->() RETURN count(r)" 2>/dev/null | tail -1)

  # Bar (solid block + light block)
  bar=""
  for ((i=0; i<filled; i++)); do bar+="█"; done
  for ((i=0; i<empty;  i++)); do bar+="░"; done

  # Color the bar green if running, yellow if paused
  if [ -n "$pid" ]; then barcolor="$C_GREEN"; else barcolor="$C_YELLOW"; fi

  printf "\n"
  printf "${C_BOLD}Claude-session KB backfill${C_RESET}  —  %s\n" "$status_line"
  printf "\n"
  printf "  ${barcolor}%s${C_RESET}  ${C_BOLD}%3d%%${C_RESET}\n" "$bar" "$pct"
  printf "  ${C_DIM}sessions${C_RESET}   %s / %s     (%s remaining)\n" "$done" "$total" "$remaining"
  printf "  ${C_DIM}elapsed${C_RESET}    %s\n" "$(fmt_hms "$elapsed")"
  printf "  ${C_DIM}rate${C_RESET}       %ss/session    (%s sessions/hour)\n" \
         "$rate_s" "$( [ "$rate_s" -gt 0 ] && echo $((3600 / rate_s)) || echo 0 )"
  printf "  ${C_DIM}ETA${C_RESET}        %s\n" "$(fmt_hms "$eta_s")"
  printf "  ${C_DIM}latest${C_RESET}     %s\n" "$latest"
  printf "\n"
  printf "  ${C_BLUE}Graph state${C_RESET}  episodes=%s  entities=%s  facts=%s\n" "$eps" "$ents" "$facts"
  printf "\n"
}

if [ "${1:-}" = "--watch" ]; then
  trap 'printf "\n[stopped]\n"; exit 0' INT
  while true; do
    clear
    render
    printf "  ${C_DIM}refreshes every 15s — Ctrl-C to exit${C_RESET}\n"
    sleep 15
  done
else
  render
fi
