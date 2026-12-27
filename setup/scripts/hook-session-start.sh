#!/bin/sh
# SessionStart hook — MUST stay bulletproof.
#
# Pure file read, no subprocess spawns, no docker/neo4j/cypher, no heredocs.
# Runs in ~1 ms worst case. If we ever add work here, we risk triggering the
# Bun 1.3.x segfault we hit in Apr 2026 (see setup/DEBUG.md).
#
# The expensive per-project briefing is pre-computed ASYNCHRONOUSLY by
# briefing_generator.py (launchd + SessionEnd hook + `make briefings-refresh`).

set -u

# Read cwd from stdin JSON — use a single sed extraction, no jq (jq is a
# subprocess that could also trip Bun/spawn bugs in rare conditions).
CWD=$(sed -n 's/.*"cwd"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' 2>/dev/null | head -1)
[ -z "$CWD" ] && CWD="$PWD"

# Derive canonical project slug from cwd. Use git-aware path when possible,
# but git calls are acceptable here: each is a single forked binary that
# returns fast; risk only materializes with 5+ sequential spawns (our old hook).
PROJECT=""
if GIT_OUT=$(git -C "$CWD" config --get remote.origin.url 2>/dev/null); then
  # strip trailing .git, take last path component
  PROJECT=$(echo "$GIT_OUT" | sed -E 's|/$||; s|.*[/:]||; s|\.git$||')
fi
if [ -z "$PROJECT" ]; then
  if TOPLEVEL=$(git -C "$CWD" rev-parse --show-toplevel 2>/dev/null); then
    PROJECT=$(basename "$TOPLEVEL" | sed 's/--.*//')
  fi
fi
[ -z "$PROJECT" ] && PROJECT=$(basename "$CWD")

# slugify: lowercase + safe chars
SLUG=$(echo "$PROJECT" | tr '[:upper:]' '[:lower:]' | tr -c 'a-z0-9._-' '-' | sed 's/^-*//; s/-*$//')

STATE="$HOME/.claude/graphiti/state"
WARN=""
[ -f "$STATE/health.txt" ] && WARN="KB ingestion is failing: $(cat "$STATE/health.txt")"

BRIEFING="$STATE/briefings/${SLUG}.md"
if [ -z "$WARN" ]; then
  [ -f "$BRIEFING" ] && cat "$BRIEFING"
  exit 0
fi

# JSON is needed for systemMessage, the only hook output shown to the user.
json_escape() {
  awk '{gsub(/\\/, "\\\\"); gsub(/"/, "\\\""); gsub(/\t/, "\\t"); gsub(/[[:cntrl:]]/, ""); printf "%s\\n", $0}'
}
MSG=$(printf '%s' "$WARN" | json_escape)
CTX=$({ printf 'WARNING, tell the user: %s\n\n' "$WARN"; [ -f "$BRIEFING" ] && cat "$BRIEFING"; } | json_escape)
printf '{"systemMessage":"%s","hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":"%s"}}\n' "$MSG" "$CTX"

exit 0
