#!/usr/bin/env bash
# launchd-spawned wrapper that loads env.sh and runs pr_watcher.py once.
set -e
# shellcheck source=/dev/null
source "$HOME/.claude/graphiti/env.sh"
cd "$HOME/.claude/graphiti/graphiti/mcp_server"
uv run python "$HOME/.claude/graphiti/bin/pr_watcher.py" --once \
  >> "$HOME/.claude/graphiti/state/pr_watcher.log" 2>&1
