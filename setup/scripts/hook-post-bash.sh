#!/usr/bin/env bash
# PostToolUse hook for Bash — error search nudge only.
#
#   ERROR path  (exit_code != 0, real stderr):
#     Inject a search nudge before the model debugs from scratch.
#     Pattern: search-then-debug, not debug-then-search.
#
# The recovery write-nudge (fires after error→success) has been removed.
# The stop-hook (hook-stop-kb-nudge.sh) handles the single quality-write
# nudge per session; the recovery path was pure write amplification with
# no corresponding search benefit (kb-weekly/2026-06-29.md diagnosis).
#
# Input (stdin JSON, fields per Claude Code hooks spec):
#   { "tool_name": "Bash",
#     "tool_input":  { "command": "...", "description": "..." },
#     "tool_response": { "stdout": "...", "stderr": "...",
#                        "interrupted": false, "isImage": false,
#                        "exitCode": <int> }
#   }
#
# Output: a single line written to stdout when (and only when) we want the
# model to see a nudge. Stdout from PostToolUse hooks is appended to the
# tool result the model reads next.
#
# Designed to be FAST: pure bash + jq, no network, no LLM. Average <30ms.
# Silent on the common case (no error) so it adds zero noise.

set -u

# Pull the input once. If jq isn't available or stdin isn't valid JSON,
# bail silently — the hook must never block real work.
input="$(cat 2>/dev/null || true)"
[ -z "$input" ] && exit 0

if ! command -v jq >/dev/null 2>&1; then
    exit 0
fi

tool_name=$(printf '%s' "$input" | jq -r '.tool_name // empty' 2>/dev/null || true)
[ "$tool_name" = "Bash" ] || exit 0

exit_code=$(printf '%s' "$input" | jq -r '.tool_response.exitCode // .tool_response.exit_code // 0' 2>/dev/null)

[ "$exit_code" = "0" ] && exit 0
[ -z "$exit_code" ] && exit 0

stderr=$(printf '%s' "$input" | jq -r '.tool_response.stderr // ""' 2>/dev/null)
stdout=$(printf '%s' "$input" | jq -r '.tool_response.stdout // ""' 2>/dev/null)

# Skip trivial / known-benign non-zero exits — these aren't real failures
# from the model's perspective and would just generate noise.
#
# 1. Empty stderr AND empty stdout → almost always grep/test/[/jq with
#    "no match"; the user knows from exit code alone.
# 2. Very short stderr → not a real error message.
# 3. grep "no match" pattern.
# 4. test/[: bare conditional, not an error.
combined="$stderr"$'\n'"$stdout"
if [ -z "$(printf '%s' "$stderr" | tr -d '[:space:]')" ] && \
   [ -z "$(printf '%s' "$stdout" | tr -d '[:space:]')" ]; then
    exit 0
fi
if [ ${#stderr} -lt 20 ]; then
    exit 0
fi
# Skip diff exit=1 (means "files differ") and grep exit=1 (no matches).
command_text=$(printf '%s' "$input" | jq -r '.tool_input.command // ""' 2>/dev/null)
case "$command_text" in
    *grep*|*"diff "*|*"diff -"*|*"git diff"*|*test\ *|*\[\ *|*ls\ *)
        # These commonly exit 1 with empty/short stderr — already filtered
        # above, but be extra-safe by skipping low-value error text.
        if ! printf '%s' "$stderr" | grep -qiE 'fail|error|cannot|denied|refused|timeout|panic|fatal|undefined|not found|missing'; then
            exit 0
        fi
        ;;
esac

# Extract the first meaningful keyword chunk for the suggested query.
# Take the first line of stderr (or first line of stdout if stderr was
# empty), strip ANSI / colors, take the first 8 words.
err_line=$(printf '%s' "$combined" \
    | sed -E 's/\x1b\[[0-9;]*[a-zA-Z]//g' \
    | grep -E . \
    | head -1 \
    | tr -s '[:space:]' ' ' \
    | sed 's/^[[:space:]]*//;s/[[:space:]]*$//' \
    | cut -d' ' -f1-8)

[ -z "$err_line" ] && exit 0
[ ${#err_line} -lt 12 ] && exit 0

# Emit the search nudge. Single short line — goal is a soft prompt.
# The model sees this appended to the failed tool result.
cat <<EOF

[KB nudge] This Bash call exited $exit_code. Before guessing, consider:
  mcp__graphiti-kb__search_memory_facts("$err_line")
to see if a previous session has already solved this.
EOF
