#!/usr/bin/env bash
# SINGLE SOURCE OF TRUTH for the Graphiti KB runtime configuration.
#
# Every wrapper (MCP stdio, SessionEnd hook, backfill, ctl) sources this file
# so changing a model here takes effect everywhere on the next run.
#
# The Graphiti `.env` file and `config-local.yaml` are also templated from
# these values — keep them in sync by running:
#    make sync-env
# ...which rewrites those files from this one.
#
# When you edit this file, restart the current backfill (if running) so it
# picks up the new values:
#    pkill -f backfill_all.sh
#    nohup bash ~/.claude/graphiti/bin/backfill_all.sh \
#      > ~/.claude/graphiti/state/backfill.stdout 2>&1 & disown

# ----- Models -----
# Every LLM call goes through the Claude Code CLI on your Claude subscription;
# run `claude` once and log in. Values are CLI model aliases or full model IDs.

# Main LLM: entity/relation extraction + summaries.
export MODEL_NAME="haiku"

# Small LLM inside Graphiti (entity resolution, dedup sub-calls).
export SMALL_MODEL_NAME="haiku"

# Aux-task LLM used by the scripts in this repo: intent and topic labels,
# staleness checks, weekly consolidation.
export TASK_MODEL_NAME="haiku"

# Embeddings are computed locally with fastembed; Claude has no embedding model.
# CHANGING THE MODEL OR DIMENSION REQUIRES A FULL KB REBUILD.
export EMBEDDING_MODEL="mixedbread-ai/mxbai-embed-large-v1"
export EMBEDDING_DIMENSIONS="1024"
export EMBEDDING_DIM="$EMBEDDING_DIMENSIONS"

# ----- Neo4j -----
export NEO4J_URI="bolt://localhost:7687"
export NEO4J_USER="neo4j"
export NEO4J_PASSWORD="graphiti-local-pw"
export NEO4J_DATABASE="neo4j"

# ----- Graphiti -----
export GRAPHITI_GROUP_ID="claude_sessions_main"

# ----- Vault (flat-file ground truth) -----
# Obsidian vault base path. Vault markdown files (repo/wiki/tool/person/
# decision/fallback templates) are the human-editable source of truth;
# Graphiti is a REBUILDABLE INDEX over them (see docs/DATA-MODEL.md).
# Entity `file_ref` attributes store a path RELATIVE to this base, so the
# graph stays portable across machines with a different KB_VAULT_PATH.
export KB_VAULT_PATH="${KB_VAULT_PATH:-$HOME/Documents/Obsidian Vault/Knowledge-Base}"
# Concurrency: each unit is one `claude -p` process. Lower it if you hit
# subscription rate limits.
export SEMAPHORE_LIMIT=5

# ----- Harvester knobs (chunking / sampling) -----
# Cap on episodes ingested per session. Default 6 keeps extraction
# usage bounded for a typical 1-2 hour session. Bump if you want better
# coverage of long multi-day sessions (each extra chunk ≈ 4 model calls).
export MAX_EPISODES_PER_SESSION="${MAX_EPISODES_PER_SESSION:-6}"

# Sampling strategy when total chunks > MAX_EPISODES_PER_SESSION:
#   spread (default)  pick chunks evenly across the session — keeps the
#                     start AND end represented, gives multi-day sessions
#                     correct per-day valid_at attribution
#   head              first N chunks only — cheaper but loses tail/multi-day
export CHUNK_SAMPLING="${CHUNK_SAMPLING:-spread}"

# ----- Scheduled digest guardrails -----
# Cost floor reality: every `claude -p` invocation burns ~130k cache-
# creation tokens loading the MCP tool surface + system prompt BEFORE the
# prompt runs. This is inherent to Claude Code.
#   Haiku 4.5  → ~$0.20 per cold run
#   Sonnet 4.6 → ~$0.50 per cold run
#   Opus 4.7   → ~$1.00 per cold run
# Budget cap is primarily to bound runaway behaviour mid-conversation.
export DIGEST_MAX_USD="${DIGEST_MAX_USD:-0.75}"

# Wall-clock timeout (seconds). The wrapper SIGKILLs claude + subprocesses
# past this. 900 s = 15 min covers the worst case.
export DIGEST_MAX_SECONDS="${DIGEST_MAX_SECONDS:-900}"

# Digest model. Haiku 4.5 is plenty for read + summarise work and keeps
# projected spend under $70/year. Bump to sonnet/opus if quality drops.
export DIGEST_MODEL="${DIGEST_MODEL:-haiku}"

# Weekly spend alert threshold (used by `make kb-cost-report`).
# Not a hard cap — just surfaces a warning if exceeded.
export DIGEST_WEEKLY_ALERT_USD="${DIGEST_WEEKLY_ALERT_USD:-5.00}"
