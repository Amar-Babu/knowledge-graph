#!/usr/bin/env bash
# launchd-spawned wrapper for the weekly consolidator + synthesis pass.
set -e
# shellcheck source=/dev/null
source "$HOME/.claude/graphiti/env.sh"
cd "$HOME/.claude/graphiti/graphiti/mcp_server"
status=0
uv run python "$HOME/.claude/graphiti/bin/consolidator.py" \
  >> "$HOME/.claude/graphiti/state/consolidator.log" 2>&1 || status=$?
# Synthesis runs AFTER cleanup so dossiers + communities are built from the
# deduped, noise-swept graph. Failure here must not mark the launchd run failed.
uv run python "$HOME/.claude/graphiti/bin/kb_synthesize.py" \
  >> "$HOME/.claude/graphiti/state/synthesizer.log" 2>&1 || true
# Refresh all briefings so the new dossiers reach the next SessionStart.
uv run python "$HOME/.claude/graphiti/bin/briefing_generator.py" --all \
  >> "$HOME/.claude/graphiti/state/briefings.log" 2>&1 || true
exit "$status"
