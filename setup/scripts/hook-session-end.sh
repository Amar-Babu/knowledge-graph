#!/usr/bin/env bash
# Claude Code SessionEnd hook — TWO jobs, both async/backgrounded so the hook
# itself returns in milliseconds (Bun-safe):
#
#   1. harvest the JSONL transcript via harvest_session.py
#   2. refresh the pre-computed briefing for this project so the next
#      SessionStart hook surfaces today's learnings
#
# Neither blocks the hook — both are (...) & disown.

set -u

LOG="${HOME}/.claude/graphiti/state/hook-session-end.log"
mkdir -p "$(dirname "$LOG")"

stdin_json="$(cat || true)"
session_id=$(printf '%s' "$stdin_json" | jq -r '.session_id // .sessionId // empty' 2>/dev/null || true)
transcript=$(printf '%s' "$stdin_json" | jq -r '.transcript_path // .transcriptPath // empty' 2>/dev/null || true)
cwd=$(printf '%s' "$stdin_json" | jq -r '.cwd // empty' 2>/dev/null || true)

{
  echo "---- $(date -u +%FT%TZ) session-end ----"
  echo "session_id=$session_id"
  echo "transcript=$transcript"
  echo "cwd=$cwd"
} >> "$LOG"

# Locate the JSONL for the session
jsonl=""
if [ -n "$transcript" ] && [ -f "$transcript" ]; then
  jsonl="$transcript"
elif [ -n "$session_id" ]; then
  jsonl=$(find "$HOME/.claude/projects" -maxdepth 3 -name "${session_id}*.jsonl" 2>/dev/null | head -1)
fi

# Job 1: harvest (background)
if [ -n "$jsonl" ] && [ -f "$jsonl" ]; then
  (
    # shellcheck source=/dev/null
    source "$HOME/.claude/graphiti/env.sh"
    cd "$HOME/.claude/graphiti/graphiti/mcp_server"
    uv run python "$HOME/.claude/graphiti/bin/transcript_index.py" sync >> "$LOG" 2>&1
    uv run python "$HOME/.claude/graphiti/bin/harvest_session.py" "$jsonl" >> "$LOG" 2>&1

    # Job 2: refresh briefing for this project post-harvest so the next
    # SessionStart sees fresh content. Runs after job 1 so the briefing
    # includes the facts we just extracted.
    if [ -n "$cwd" ]; then
      uv run python "$HOME/.claude/graphiti/bin/briefing_generator.py" \
        --project-for-cwd "$cwd" >> "$LOG" 2>&1 || true
    fi
  ) &
  disown
else
  echo "no jsonl found; skipping harvest" >> "$LOG"
  # Still refresh briefing if cwd is present (session may have used MCP tools
  # that wrote directly to the graph even without producing a transcript file)
  if [ -n "$cwd" ]; then
    (
      source "$HOME/.claude/graphiti/env.sh"
      cd "$HOME/.claude/graphiti/graphiti/mcp_server"
      uv run python "$HOME/.claude/graphiti/bin/briefing_generator.py" \
        --project-for-cwd "$cwd" >> "$LOG" 2>&1 || true
    ) &
    disown
  fi
fi

exit 0
