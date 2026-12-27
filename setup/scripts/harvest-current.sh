#!/usr/bin/env bash
# Harvest the CURRENT (in-progress) Claude Code session into the KG.
# Finds the most recently modified JSONL under ~/.claude/projects/<sanitized-cwd>/
# and re-ingests it with --force so partial sessions land in the graph.
#
# Usage:
#   harvest-current.sh                 # latest session in $PWD
#   harvest-current.sh /path/to/repo   # latest session for that cwd
#   harvest-current.sh --session-id <uuid>
#   harvest-current.sh --path <absolute-path-to-session.jsonl>

set -u

source "$HOME/.claude/graphiti/env.sh"

GRAPHITI_DIR="$HOME/.claude/graphiti/graphiti/mcp_server"
HARVESTER="$HOME/.claude/graphiti/bin/harvest_session.py"
PROJECTS_DIR="$HOME/.claude/projects"

jsonl=""
case "${1:-}" in
  --path)
    jsonl="$2"
    ;;
  --session-id)
    jsonl=$(find "$PROJECTS_DIR" -name "$2*.jsonl" 2>/dev/null | head -1)
    ;;
  "")
    # Most recent JSONL whose sanitized-path slug matches the current cwd
    cwd=$(pwd)
    slug="-${cwd//\//-}"     # /Users/foo → -Users-foo
    jsonl=$(ls -t "$PROJECTS_DIR/${slug}"/*.jsonl 2>/dev/null | head -1)
    # Fallback: absolute newest JSONL across all projects
    if [ -z "$jsonl" ]; then
      jsonl=$(find "$PROJECTS_DIR" -name "*.jsonl" -type f 2>/dev/null \
        | xargs stat -f "%m %N" 2>/dev/null | sort -rn | head -1 | cut -d' ' -f2-)
    fi
    ;;
  *)
    # Treat as a cwd path
    slug="-${1//\//-}"
    jsonl=$(ls -t "$PROJECTS_DIR/${slug}"/*.jsonl 2>/dev/null | head -1)
    ;;
esac

if [ -z "$jsonl" ] || [ ! -f "$jsonl" ]; then
  echo "✗ could not locate a session JSONL" >&2
  echo "  tried: $PROJECTS_DIR" >&2
  exit 2
fi

lines=$(wc -l < "$jsonl" | tr -d ' ')
echo "→ harvesting $jsonl ($lines lines) ..."
cd "$GRAPHITI_DIR"
uv run python "$HARVESTER" "$jsonl" --force
echo "✓ done. Inspect with: make -C ~/Repositories/knowledge-graph/setup progress"
