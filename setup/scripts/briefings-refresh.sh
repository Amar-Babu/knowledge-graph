#!/usr/bin/env bash
# Regenerate every project briefing. Called by launchd (periodic) + `make briefings-refresh`.
set -e
source "$HOME/.claude/graphiti/env.sh"
cd "$HOME/.claude/graphiti/graphiti/mcp_server"
uv run python "$HOME/.claude/graphiti/bin/briefing_generator.py" --all \
  >> "$HOME/.claude/graphiti/state/briefings.log" 2>&1
