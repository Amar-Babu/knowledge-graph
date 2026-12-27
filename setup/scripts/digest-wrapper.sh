#!/usr/bin/env bash
# digest-wrapper.sh — launchd entrypoint for kb-daily-digest / kb-weekly-digest.
#
# Runs Claude in headless print mode against the SKILL.md prompt. Guardrails:
#   1. Hard dollar cap via `claude -p --max-budget-usd` ($DIGEST_MAX_USD, default 0.50)
#   2. Wall-clock timeout ($DIGEST_MAX_SECONDS, default 900) — wrapper kills claude
#   3. Single-instance lockfile (mkdir atomic) — concurrent fires exit quietly
#   4. Cost logging — parses --output-format=json and records total_cost_usd to rollup
#
# Output artifacts (under ~/.claude/graphiti/state/scheduled-tasks/<task>/):
#   <YYYY-MM-DD>.run.log    full run: wrapper diagnostics + claude text output
#   last-status             SUCCESS | FAILURE | BUDGET | TIMEOUT | CONCURRENT
#   .lock/                  directory (atomic) created at start, removed on exit
#
# Rollup line format (appended to .../scheduled-tasks/rollup.log):
#   ISO8601 | task | status | --cost=0.0234 --tokens_in=N --tokens_out=N --seconds=N
#
# Usage:
#   digest-wrapper.sh daily
#   digest-wrapper.sh weekly

set -u

MODE="${1:-}"

case "$MODE" in
    daily)  TASK=kb-daily-digest  ;;
    weekly) TASK=kb-weekly-digest ;;
    *) echo "usage: $(basename "$0") daily|weekly" >&2; exit 2 ;;
esac

# ── guardrail knobs (override in env.sh or plist if you want) ───────────
# total_cost_usd is the API-equivalent figure the CLI reports; runs are billed
# to the subscription. The cap still bounds runaway runs.
DIGEST_MAX_USD="${DIGEST_MAX_USD:-0.75}"          # dollars per run (Haiku cold + cache variance headroom)
DIGEST_MAX_SECONDS="${DIGEST_MAX_SECONDS:-900}"   # 15 minutes
DIGEST_MODEL="${DIGEST_MODEL:-haiku}"

STATE_ROOT="$HOME/.claude/graphiti/state/scheduled-tasks"
STATE_DIR="$STATE_ROOT/$TASK"
ROLLUP="$STATE_ROOT/rollup.log"
LOCK_DIR="$STATE_DIR/.lock"
mkdir -p "$STATE_DIR"
RUN_LOG="$STATE_DIR/$(date -u +%F).run.log"

now() { date -u +%FT%TZ; }

emit_rollup() {
    echo "$(now) | $TASK | $*" >> "$ROLLUP"
}

# ── guard 1: single-instance (atomic mkdir) ───────────────────────────────
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
    emit_rollup "skipped | reason='concurrent run in progress'"
    echo "another $TASK run is already in progress. exiting." >&2
    exit 0
fi
cleanup() {
    rmdir "$LOCK_DIR" 2>/dev/null || true
    [ -n "${WATCHDOG_PID:-}" ] && kill "$WATCHDOG_PID" 2>/dev/null || true
}
trap cleanup EXIT

# ── sticky config (models, Neo4j creds, group_id) ─────────────────────────
# shellcheck disable=SC1091
source "$HOME/.claude/graphiti/env.sh"

SKILL="$HOME/.claude/scheduled-tasks/$TASK/SKILL.md"
[ -f "$SKILL" ] || SKILL="$HOME/Repositories/knowledge-graph/setup/scheduled-tasks/$TASK/SKILL.md"

if [ ! -f "$SKILL" ]; then
    emit_rollup "failure | error='no SKILL.md found'"
    echo "FAILURE" > "$STATE_DIR/last-status"
    exit 4
fi

# Strip YAML frontmatter — claude wants the prompt body only.
PROMPT_BODY=$(awk '/^---$/ { count++; next } count >= 2 { print }' "$SKILL")

# PATH for claude, docker, jq, etc. launchd's default is too narrow.
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"

# Pin cwd so the SessionStart briefing hook and CLAUDE.md auto-discovery
# don't pull in random per-project context and inflate the cache floor.
# ~/.claude/graphiti is neutral and contains no CLAUDE.md.
cd "$HOME/.claude/graphiti" 2>/dev/null || cd "$HOME"

# Compute lookback window deterministically here (wrapper) instead of
# letting the LLM reason about it from inside the prompt. Past LLM
# misreads of the conditional produced wrong-window reports.
#   Mon-Fri runs   →   single day = yesterday
#   Mon (DOW=1)    →   3 day window: Friday → Sunday
# Override by pre-setting DIGEST_DATE_START + DIGEST_DATE_END in the
# environment before invoking this script (useful for catch-up runs).
if [ -z "${DIGEST_DATE_START:-}" ]; then
    DOW=$(date +%u)   # 1=Mon ... 7=Sun
    if [ "$DOW" = "1" ]; then
        export DIGEST_DATE_START=$(date -u -v-3d +%F)
        export DIGEST_DATE_END=$(date -u -v-1d +%F)
        export DIGEST_REPORT_LABEL="$DIGEST_DATE_START"
    else
        export DIGEST_DATE_START=$(date -u -v-1d +%F)
        export DIGEST_DATE_END="$DIGEST_DATE_START"
        export DIGEST_REPORT_LABEL="$DIGEST_DATE_START"
    fi
fi
export DIGEST_REPORT_LABEL="${DIGEST_REPORT_LABEL:-$DIGEST_DATE_START}"

# Skip non-essential model calls (hints, etc.) for headless runs.
export DISABLE_NON_ESSENTIAL_MODEL_CALLS=1
# API keys and endpoint overrides take precedence over the subscription login.
unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_BASE_URL

emit_rollup "start | model=$DIGEST_MODEL budget=\$$DIGEST_MAX_USD timeout=${DIGEST_MAX_SECONDS}s"
{
    echo "==== $(now) | $TASK | launchd fire ===="
    echo "skill: $SKILL"
    echo "prompt bytes: ${#PROMPT_BODY}"
    echo "guardrails: budget=\$$DIGEST_MAX_USD timeout=${DIGEST_MAX_SECONDS}s model=$DIGEST_MODEL"
    echo ""
} >> "$RUN_LOG"

START_EPOCH=$(date +%s)
RESULT_JSON=$(mktemp "${TMPDIR:-/tmp}/digest-${TASK}-XXXXXX.json")

# ── guard 2: wall-clock timeout via backgrounded watchdog ────────────────
# macOS doesn't ship GNU timeout. Use backgrounded sleep+kill as a watchdog.
run_claude() {
    # --exclude-dynamic-system-prompt-sections moves per-machine context
    # (cwd, env, memory paths, git status) out of the system prompt so
    # cache hits rate improves across runs → meaningful cost reduction.
    echo "$PROMPT_BODY" | claude -p \
        --dangerously-skip-permissions \
        --no-session-persistence \
        --exclude-dynamic-system-prompt-sections \
        --max-budget-usd "$DIGEST_MAX_USD" \
        --model "$DIGEST_MODEL" \
        --output-format json \
        > "$RESULT_JSON" 2>>"$RUN_LOG"
}

run_claude &
CLAUDE_PID=$!

(
    sleep "$DIGEST_MAX_SECONDS"
    if kill -0 "$CLAUDE_PID" 2>/dev/null; then
        echo "$(now) WATCHDOG: killing pid $CLAUDE_PID after ${DIGEST_MAX_SECONDS}s" >> "$RUN_LOG"
        # Kill the whole process tree under claude (it may spawn sub-processes).
        pkill -9 -P "$CLAUDE_PID" 2>/dev/null || true
        kill -9 "$CLAUDE_PID" 2>/dev/null || true
    fi
) &
WATCHDOG_PID=$!

wait "$CLAUDE_PID"
EC=$?
ELAPSED=$(( $(date +%s) - START_EPOCH ))

# Watchdog cleanup handled in trap.

# ── parse cost + tokens from JSON result ─────────────────────────────────
# claude -p JSON shape (Claude Code 2.x):
#   .total_cost_usd                             → true spend (root-level)
#   .modelUsage.<model>.inputTokens/outputTokens→ real tokens (usage.* is 0 when cached)
#   .modelUsage.<model>.cacheCreationInputTokens→ first-turn cache load (this is the cost floor)
#   .errors[]                                   → "Reached maximum budget ($X)" if cap tripped
#   .subtype                                    → "error_max_budget_usd" on budget trip
#   .result                                     → final assistant text (for text runs)
COST=""; TOK_IN=""; TOK_OUT=""; CACHE=""; RESULT_TEXT=""; BUDGET_TRIPPED=0
if [ -s "$RESULT_JSON" ]; then
    COST=$(jq -r '.total_cost_usd // 0' "$RESULT_JSON" 2>/dev/null)
    TOK_IN=$(jq -r '[.modelUsage[]?.inputTokens]  | add // 0' "$RESULT_JSON" 2>/dev/null)
    TOK_OUT=$(jq -r '[.modelUsage[]?.outputTokens] | add // 0' "$RESULT_JSON" 2>/dev/null)
    CACHE=$(jq -r '[.modelUsage[]?.cacheCreationInputTokens] | add // 0' "$RESULT_JSON" 2>/dev/null)
    RESULT_TEXT=$(jq -r '.result // .content // ""' "$RESULT_JSON" 2>/dev/null)
    if jq -e '.subtype == "error_max_budget_usd"' "$RESULT_JSON" >/dev/null 2>&1; then
        BUDGET_TRIPPED=1
    fi
    echo "" >> "$RUN_LOG"
    echo "── claude result (text) ──" >> "$RUN_LOG"
    echo "$RESULT_TEXT" | head -200 >> "$RUN_LOG"
    echo "" >> "$RUN_LOG"
    echo "── usage ──" >> "$RUN_LOG"
    echo "cost_usd=$COST input_tokens=$TOK_IN output_tokens=$TOK_OUT cache_create_tokens=$CACHE elapsed=${ELAPSED}s" >> "$RUN_LOG"
fi
rm -f "$RESULT_JSON"

# ── final status dispatch ────────────────────────────────────────────────
KV="--cost_usd=${COST:-?} --tokens_in=${TOK_IN:-?} --tokens_out=${TOK_OUT:-?} --cache_tokens=${CACHE:-?} --seconds=$ELAPSED --exit=$EC"

if [ "$BUDGET_TRIPPED" = "1" ]; then
    echo "BUDGET" > "$STATE_DIR/last-status"
    emit_rollup "budget_exceeded | $KV"
    exit 1
elif [ $EC -eq 137 ] || [ $EC -eq 143 ]; then
    echo "TIMEOUT" > "$STATE_DIR/last-status"
    emit_rollup "timeout | $KV"
    exit $EC
elif [ $EC -eq 0 ]; then
    echo "SUCCESS" > "$STATE_DIR/last-status"
    # The SKILL.md prompt also writes its own `success` line via
    # scheduled_task_log.sh — we append a second line with cost for
    # audit. Both survive and can be grepped.
    emit_rollup "success | $KV"
else
    echo "FAILURE" > "$STATE_DIR/last-status"
    emit_rollup "failure | $KV"
    exit $EC
fi
