#!/usr/bin/env bash
# kb_cost_report.sh — summarise digest spend from rollup.log.
#
# Parses lines of the form:
#   ISO8601 | task | success | --cost_usd=X --tokens_in=N --tokens_out=N --seconds=N --exit=N
#
# Prints: per-task totals, 7-day total, 30-day total, biggest run,
#         and a warning if weekly spend exceeds $DIGEST_WEEKLY_ALERT_USD.

set -u

ROLLUP="$HOME/.claude/graphiti/state/scheduled-tasks/rollup.log"
ALERT_USD="${DIGEST_WEEKLY_ALERT_USD:-5.00}"

[ -f "$ROLLUP" ] || { echo "(no rollup.log yet at $ROLLUP)"; exit 0; }

# Date thresholds (UTC, ISO prefix match)
today_iso=$(date -u +%F)
week_ago=$(date -u -v-7d +%F 2>/dev/null || date -u -d '7 days ago' +%F)
month_ago=$(date -u -v-30d +%F 2>/dev/null || date -u -d '30 days ago' +%F)

awk -v alert="$ALERT_USD" -v today="$today_iso" -v wk="$week_ago" -v mo="$month_ago" '
BEGIN {
    FS = " \\| "
}
$3 ~ /success|budget_exceeded|timeout|failure/ {
    date = substr($1, 1, 10)
    task = $2
    status = $3

    # Pull cost_usd from the kv blob (4th field onward)
    cost = 0
    for (i = 4; i <= NF; i++) {
        n = split($i, parts, /--/)
        for (j = 1; j <= n; j++) {
            if (parts[j] ~ /^cost_usd=/) {
                split(parts[j], c, "=")
                gsub(/ /, "", c[2])
                gsub(/[|]/, "", c[2])
                if (c[2] + 0 > 0) cost = c[2] + 0
            }
        }
    }

    total_all += cost
    runs_all += 1
    task_total[task] += cost
    task_runs[task] += 1

    if (date >= mo) { total_30 += cost; runs_30 += 1 }
    if (date >= wk) { total_7  += cost; runs_7  += 1 }
    if (date == today) { total_today += cost; runs_today += 1 }

    if (cost > worst_cost) {
        worst_cost = cost
        worst_task = task
        worst_date = date
    }
}
END {
    printf "── Digest spend summary ────────────────────────────────\n"
    printf "  today:     $%7.4f  (%d runs)\n", total_today + 0, runs_today + 0
    printf "  last 7d:   $%7.4f  (%d runs)\n", total_7 + 0, runs_7 + 0
    printf "  last 30d:  $%7.4f  (%d runs)\n", total_30 + 0, runs_30 + 0
    printf "  all-time:  $%7.4f  (%d runs)\n", total_all + 0, runs_all + 0
    printf "\n── per task ───────────────────────────────────────────\n"
    for (t in task_total) {
        printf "  %-25s  $%7.4f  (%d runs)\n", t, task_total[t], task_runs[t]
    }
    if (worst_cost > 0) {
        printf "\n  worst run: $%7.4f  %s on %s\n", worst_cost, worst_task, worst_date
    }
    printf "\n── weekly alert threshold: $%s ─────────────\n", alert
    if (total_7 + 0 > alert + 0) {
        printf "  ⚠  7-day spend ($%.2f) EXCEEDS alert threshold\n", total_7
        printf "     raise DIGEST_WEEKLY_ALERT_USD or investigate\n"
    } else {
        printf "  ✓  7-day spend within threshold\n"
    }
}
' "$ROLLUP"
