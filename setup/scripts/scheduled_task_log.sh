#!/usr/bin/env bash
# scheduled_task_log.sh — uniform logging for Desktop scheduled tasks that
# consume the Graphiti KB.
#
# Produces three artifacts under ~/.claude/graphiti/state/scheduled-tasks/:
#   rollup.log            one line per run (machine-grep-able)
#   <task>/<ISO-date>.log full per-run log (for deep inspection)
#   <task>/last-status    SUCCESS or FAILURE (quick check)
#
# Intended call sites inside a task prompt:
#
#   # start of run
#   bash scheduled_task_log.sh start <task-name>
#
#   # append a free-text progress line to the dated log
#   bash scheduled_task_log.sh log   <task-name> "pulled 42 facts from the KB"
#
#   # end of run (success)
#   bash scheduled_task_log.sh end   <task-name> success --report=<path> --facts=<n>
#
#   # end of run (failure)
#   bash scheduled_task_log.sh end   <task-name> failure --error='reason string'
#
# The rollup line format is pipe-separated:
#   ISO8601 | task-name | status | kv pairs...
#
# Make it easy for the user to ask "when did this last run and did it work?"
# via `make scheduled-status` (added in the Makefile).

set -u

LOG_ROOT="${HOME}/.claude/graphiti/state/scheduled-tasks"
ROLLUP="${LOG_ROOT}/rollup.log"
mkdir -p "$LOG_ROOT"

now() { date -u +%FT%TZ; }
today_iso() { date -u +%F; }

die() { echo "scheduled_task_log: $*" >&2; exit 2; }

MODE="${1:-}"; shift || die "missing MODE"

# `status` is read-only and task-less; everything else requires TASK.
if [ "$MODE" != "status" ]; then
    TASK="${1:-}"; shift || die "missing TASK"
    TASK_DIR="${LOG_ROOT}/${TASK}"
    mkdir -p "$TASK_DIR"
    DATED_LOG="${TASK_DIR}/$(today_iso).log"
fi

case "$MODE" in
    start)
        {
            echo ""
            echo "==== $(now) | ${TASK} | START ===="
        } >> "$DATED_LOG"
        echo "$(now) | ${TASK} | start" >> "$ROLLUP"
        echo "RUNNING" > "${TASK_DIR}/last-status"
        echo "$DATED_LOG"   # emit path so caller can capture
        ;;

    log)
        MSG="${*:-(empty)}"
        echo "$(now) | $MSG" >> "$DATED_LOG"
        ;;

    end)
        STATUS="${1:-failure}"; shift 2>/dev/null || true
        KV=""
        for arg in "$@"; do
            KV="${KV} | ${arg}"
        done
        LINE="$(now) | ${TASK} | ${STATUS}${KV}"
        {
            echo "---- ${LINE}"
            echo "==== END ===="
        } >> "$DATED_LOG"
        echo "$LINE" >> "$ROLLUP"
        case "$STATUS" in
            success) echo "SUCCESS" > "${TASK_DIR}/last-status" ;;
            *)       echo "FAILURE" > "${TASK_DIR}/last-status" ;;
        esac
        # Echo the rollup line to stdout so the task session's transcript
        # shows the outcome inline.
        echo "$LINE"
        ;;

    status)
        # Read-only: print rollup summary
        if [ ! -f "$ROLLUP" ]; then
            echo "(no runs recorded yet — $ROLLUP not found)"
            exit 0
        fi
        echo "── scheduled-task runs ──────────────────────────"
        # last 20 runs grouped by task
        tail -60 "$ROLLUP" | awk -F' \\| ' '
            { task=$2; status=$3; ts=$1; kv="";
              for (i=4; i<=NF; i++) kv = kv " | " $i;
              printf "%-30s  %-7s  %s%s\n", ts, status, task, kv }
        ' | tail -30
        echo ""
        echo "── last-status per task ──────────────────────────"
        for dir in "$LOG_ROOT"/*/; do
            t=$(basename "$dir")
            [ "$t" = "*" ] && continue
            s=$(cat "$dir/last-status" 2>/dev/null || echo "(never run)")
            printf "%-30s  %s\n" "$t" "$s"
        done
        ;;

    *)
        die "unknown mode '$MODE' — expect start|log|end|status"
        ;;
esac
