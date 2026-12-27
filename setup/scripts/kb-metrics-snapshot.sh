#!/usr/bin/env bash
# kb-metrics-snapshot.sh — append a weekly snapshot of kb_metrics.sh
# output to a history log so we can chart hot-entity %, queries/session,
# and write volume over time.
#
# Run weekly via launchd (com.graphiti.kb-metrics-snapshot). Manual:
#   bash kb-metrics-snapshot.sh
#
# History format: one block per run, separated by a banner line. Both
# the rendered text (for humans) and a single-line JSON summary (for
# machine charting) are appended.

set -u

source "$HOME/.claude/graphiti/env.sh"

STATE_DIR="$HOME/.claude/graphiti/state"
HISTORY="$STATE_DIR/kb_metrics_history.log"
SUMMARY="$STATE_DIR/kb_metrics_history.jsonl"
mkdir -p "$STATE_DIR"

ts=$(date -u +%FT%TZ)
metrics_out=$(bash "$HOME/.claude/graphiti/bin/kb_metrics.sh" 2>&1)

{
    echo ""
    echo "════════════════════════════════════════════════════════════════════"
    echo "snapshot @ $ts"
    echo "════════════════════════════════════════════════════════════════════"
    printf '%s\n' "$metrics_out"
} >> "$HISTORY"

# Extract just the numbers we care about for chart-able JSON. The
# kb_metrics.sh format is stable; if it changes, this parser may need
# an update.
extract() {
    # $1 = label match, $2 = field index (1-based)
    printf '%s\n' "$metrics_out" \
        | awk -v lbl="$1" -v idx="$2" '
            $0 ~ lbl { for (i=1; i<=NF; i++) { gsub(/[^0-9.]/, "", $i); if ($i != "") nums[++c]=$i } print nums[idx]; exit }
          '
}

util_rate=$(extract "utilization rate" 1)
qps=$(extract "queries per session" 1)
hot_pct=$(extract "hot entity %" 1)
total_calls=$(extract "total KB tool calls" 1)
sessions=$(extract "sessions in window" 1)
new_facts=$(extract "new facts" 1)
new_entities=$(extract "new entities" 1)
active_facts=$(extract "active facts" 1)
hot_entities=$(extract "hot entities" 1)
cold_entities=$(extract "cold entities" 1)

cat >> "$SUMMARY" <<EOF
{"ts":"$ts","util_rate":${util_rate:-null},"queries_per_session":${qps:-null},"hot_entity_pct":${hot_pct:-null},"total_kb_calls":${total_calls:-null},"sessions":${sessions:-null},"new_facts":${new_facts:-null},"new_entities":${new_entities:-null},"active_facts":${active_facts:-null},"hot_entities":${hot_entities:-null},"cold_entities":${cold_entities:-null}}
EOF
