#!/usr/bin/env bash
# Walk ~/Repositories/* and run the introspector on each git repo.
# Idempotent: repos already seeded (tracked in state/seeded_repos.txt) are skipped.
#
# Usage:
#   seed_repos.sh                      # ~/Repositories/*
#   seed_repos.sh ~/some/other/dir     # a different parent directory
#   FORCE=1 seed_repos.sh              # re-seed everything
#   PARALLEL=4 seed_repos.sh           # 4 concurrent introspectors

set -u

source "$HOME/.claude/graphiti/env.sh"

ROOT="${1:-$HOME/Repositories}"
FORCE="${FORCE:-}"
PARALLEL="${PARALLEL:-4}"
SCRIPT="$HOME/.claude/graphiti/bin/repo_introspector.py"
GRAPHITI_DIR="$HOME/.claude/graphiti/graphiti/mcp_server"
LOG="$HOME/.claude/graphiti/state/seed.log"

force_flag=""
[ -n "$FORCE" ] && force_flag="--force"

: > "$LOG"
echo "[seed] walking $ROOT (parallel=$PARALLEL)" | tee -a "$LOG"

# Collect git repos (one level + top-level worktrees)
tmp=$(mktemp)
find "$ROOT" -maxdepth 2 -type d -name ".git" 2>/dev/null \
  | while read -r g; do dirname "$g"; done \
  | sort -u > "$tmp"

total=$(wc -l < "$tmp" | tr -d ' ')
echo "[seed] $total candidate repos" | tee -a "$LOG"

cd "$GRAPHITI_DIR"
cat "$tmp" | xargs -n 1 -P "$PARALLEL" -I{} bash -c '
  repo="$1"
  uv run python "'"$SCRIPT"'" "$repo" '"$force_flag"' >> "'"$LOG"'" 2>&1 \
    && printf "✓" || printf "✗"
' _ {}
echo ""
echo "[seed] done. see $LOG for details." | tee -a "$LOG"
rm -f "$tmp"
