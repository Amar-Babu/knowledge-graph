#!/usr/bin/env bash
# UserPromptSubmit hook — when the user's prompt contains an explicit
# "remember this" / "save this" / "TIL" / "lesson" trigger phrase,
# inject a strong reminder that the model should call
# `mcp__graphiti-kb__add_memory` immediately.
#
# Goal: zero false positives. The model already follows CLAUDE.md
# guidance reasonably well; this hook is the firm nudge for the cases
# where the user explicitly asked to capture something.
#
# Stdin JSON shape (per Claude Code hooks spec):
#   { "session_id": "...", "transcript_path": "...", "cwd": "...",
#     "prompt": "<user's prompt text>" }
#
# Output: a single block of context text written to stdout. Anything
# printed by a UserPromptSubmit hook is appended to the model's
# next-turn context (treated like an additional system reminder).

set -u

input="$(cat 2>/dev/null || true)"
[ -z "$input" ] && exit 0

if ! command -v jq >/dev/null 2>&1; then
    exit 0
fi

prompt=$(printf '%s' "$input" | jq -r '.prompt // empty' 2>/dev/null || true)
[ -z "$prompt" ] && exit 0

# Lowercase for matching. Use tr to avoid bash-version issues with ${var,,}.
lc=$(printf '%s' "$prompt" | tr '[:upper:]' '[:lower:]')

# Trigger patterns. Each must be a STRONG, explicit ask — vague matches
# would create noise. Whole-word matching where it matters.
matched=""
case " $lc " in
    *"remember this"*|*"remember that"*|*"please remember"*) matched="remember-this" ;;
    *"save this"*|*"save that"*|*"save it"*|*"save for"*)    matched="save-this" ;;
    *"note this"*|*"take note"*|*"note for"*|*"note for next"*) matched="note-this" ;;
    *" til "*|*"til:"*|*"today i learned"*)                  matched="til" ;;
    *"capture this"*|*"capture that"*|*"capture for"*)       matched="capture" ;;
    *"don't forget"*|*"dont forget"*|*"do not forget"*)      matched="dont-forget" ;;
    *"add to kb"*|*"add to memory"*|*"add to the kb"*)       matched="add-to-kb" ;;
    *"write to kb"*|*"write to memory"*|*"write to graph"*)  matched="write-to-kb" ;;
    *"file this"*|*"keep this"*|*"log this"*)                matched="file-this" ;;
esac

[ -z "$matched" ] && exit 0

cat <<EOF

[KB auto-write cue: matched "$matched"] The user has explicitly asked you to
preserve information across sessions. BEFORE answering the substantive question,
call \`mcp__graphiti-kb__add_memory\` with:

  - name:           a short title (5-10 words) describing the captured fact
  - episode_body:   the specific content to remember, in their own words where possible
  - source:         "text"
  - source_description: "captured at user request via UserPromptSubmit cue"

If the user's request is itself the question (no prior content yet to capture),
ask a one-line clarifying question about WHAT specifically to save. Then write.

Do not skip this step — the user expects the KB write to happen.
EOF
