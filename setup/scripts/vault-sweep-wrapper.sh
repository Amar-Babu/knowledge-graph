#!/usr/bin/env bash
# launchd-spawned wrapper for the periodic vault reconciliation sweep.
set -e
# shellcheck source=/dev/null
source "$HOME/.claude/graphiti/env.sh"
cd "$HOME/.claude/graphiti/graphiti/mcp_server"
uv run python "$HOME/.claude/graphiti/bin/vault_reindex.py" sweep \
  >> "$HOME/.claude/graphiti/state/vault_sweep.log" 2>&1
