# Claude Code Cumulative-Intelligence KB — operator controls
#
# All targets are idempotent unless noted. Run `make help` for the index.

SHELL := /usr/bin/env bash
HOME_DIR := $(shell echo $$HOME)
REPO_ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))..)
GRAPHITI_DIR := $(HOME_DIR)/.claude/graphiti
GRAPHITI_REPO := $(GRAPHITI_DIR)/graphiti
MCP_DIR := $(GRAPHITI_REPO)/mcp_server
BIN_DIR := $(GRAPHITI_DIR)/bin
STATE_DIR := $(GRAPHITI_DIR)/state
EXPORT_DIR := $(REPO_ROOT)/exports
BACKUP_DIR := $(REPO_ROOT)/backups
NEO4J_CONTAINER := neo4j-graphiti
NEO4J_PASS := graphiti-local-pw
UI_ROOT := $(REPO_ROOT)/ui
UI_BACKEND_DIR := $(UI_ROOT)/backend
UI_FRONTEND_DIR := $(UI_ROOT)/frontend
UI_PID_FILE := $(STATE_DIR)/ui-backend.pid
UI_LOG_FILE := $(STATE_DIR)/ui-backend.log

.PHONY: help install up down restart status verify logs logs-tail \
        backfill backfill-recent export-cypher export-project export-json \
        import-cypher backup restore nuke mcp-register mcp-unregister \
        kb-vault-init kb-vault-seed kb-reindex-vault kb-vault-sweep kb-vault-sync \
        vault-sweep-install vault-sweep-uninstall vault-sweep-status

## Help
help:
	@awk 'BEGIN{FS=":.*?## "; printf "\nTargets:\n"} /^[a-zA-Z_-]+:.*?## / {printf "  %-20s %s\n", $$1, $$2}' $(MAKEFILE_LIST)
	@echo

## Install everything from scratch (assumes Docker, uv, Node already installed)
install: ## First-time install of the whole stack (one command)
	@mkdir -p $(BIN_DIR) $(STATE_DIR) $(EXPORT_DIR) $(BACKUP_DIR)
	@$(MAKE) _install-neo4j
	@$(MAKE) _install-neodash
	@$(MAKE) _install-graphiti
	@$(MAKE) _install-scripts
	@$(MAKE) _install-deps
	@$(MAKE) _install-patches
	@$(MAKE) _install-launchd
	@$(MAKE) _install-hooks
	@$(MAKE) mcp-register
	@$(MAKE) kb-index-install
	@echo ""
	@echo "✓ KB installed. Recommended next steps:"
	@echo "  1. make seed-all                     # seed all ~/Repositories skeletons"
	@echo "  2. make pr-watcher-install           # start PR review watcher"
	@echo "  3. make consolidator-install         # start weekly consolidator"
	@echo "  4. make backup-install               # start weekly backup"
	@echo "  5. make backfill-parallel WORKERS=10 # backfill historical sessions"
	@echo ""
	@$(MAKE) verify

## Verify every prerequisite + component
doctor: ## Check prereqs and report missing tools / creds
	@printf "%-28s " "docker:";      command -v docker >/dev/null && echo "✓ $$(docker --version | awk '{print $$3}' | tr -d ',')" || echo "✗ MISSING (install Docker Desktop)"
	@printf "%-28s " "uv:";          command -v uv >/dev/null && echo "✓ $$(uv --version | awk '{print $$2}')" || echo "✗ MISSING (curl -LsSf https://astral.sh/uv/install.sh | sh)"
	@printf "%-28s " "python3:";     command -v python3 >/dev/null && echo "✓ $$(python3 --version | awk '{print $$2}')" || echo "✗ MISSING"
	@printf "%-28s " "node:";        command -v node >/dev/null && echo "✓ $$(node --version)" || echo "✗ MISSING"
	@printf "%-28s " "gh:";          command -v gh >/dev/null && echo "✓ $$(gh --version | head -1 | awk '{print $$3}')" || echo "✗ MISSING (brew install gh; gh auth login)"
	@printf "%-28s " "jq:";          command -v jq >/dev/null && echo "✓" || echo "✗ MISSING (brew install jq)"
	@printf "%-28s " "claude CLI:";  command -v claude >/dev/null && echo "✓" || echo "✗ MISSING (Claude Code CLI)"
	@printf "%-28s " "Docker daemon:"; docker ps >/dev/null 2>&1 && echo "✓ running" || echo "✗ not running (start Docker Desktop)"
	@printf "%-28s " "Claude login:";  claude auth status >/dev/null 2>&1 && echo "✓" || echo "✗ MISSING (run claude and log in with your subscription)"
	@printf "%-28s " "~/.claude/:";   [ -d "$(HOME_DIR)/.claude" ] && echo "✓" || echo "✗ MISSING (run Claude Code once to create)"
	@printf "%-28s " "KB vault:"; \
		vault="$(KB_VAULT_PATH_SH)"; \
		if [ -z "$$vault" ]; then echo "✗ KB_VAULT_PATH not set (check ~/.claude/graphiti/env.sh)"; \
		elif git -C "$$vault" rev-parse --is-inside-work-tree >/dev/null 2>&1; then echo "✓ $$vault (git repo)"; \
		else echo "✗ MISSING or not a git repo: $$vault (run 'make kb-vault-init')"; fi
	@echo ""
	@echo "If everything is ✓, you can run: make install"

_install-network:
	@docker network create graphiti-net >/dev/null 2>&1 || true

_install-neo4j: _install-network
	@docker volume create neo4j_data >/dev/null 2>&1 || true
	@docker volume create neo4j_logs >/dev/null 2>&1 || true
	@docker pull neo4j:5-community >/dev/null
	@docker rm -f $(NEO4J_CONTAINER) >/dev/null 2>&1 || true
	@docker run -d --name $(NEO4J_CONTAINER) --restart unless-stopped \
		--network graphiti-net \
		-p 7474:7474 -p 7687:7687 \
		-v neo4j_data:/data -v neo4j_logs:/logs \
		-e NEO4J_AUTH=neo4j/$(NEO4J_PASS) \
		-e NEO4J_PLUGINS='["apoc"]' \
		-e NEO4J_server_memory_heap_initial__size=512m \
		-e NEO4J_server_memory_heap_max__size=2G \
		neo4j:5-community >/dev/null
	@for i in 1 2 3 4 5 6; do \
		curl -s http://localhost:7474 >/dev/null 2>&1 && break; sleep 5; \
	done

_install-neodash: _install-network
	@docker rm -f neodash >/dev/null 2>&1 || true
	@docker run -d --platform linux/amd64 --name neodash --restart unless-stopped \
		--network graphiti-net \
		-p 5005:5005 -e ssoEnabled=false -e standalone=false \
		neo4jlabs/neodash >/dev/null

_install-graphiti:
	@if [ ! -d $(GRAPHITI_REPO) ]; then \
		git clone --depth 1 https://github.com/getzep/graphiti.git $(GRAPHITI_REPO); \
	else \
		cd $(GRAPHITI_REPO) && git pull --ff-only || true; \
	fi

_install-scripts:
	@cp scripts/*.sh scripts/*.py scripts/graphiti-mcp-stdio scripts/graphiti-ctl $(BIN_DIR)/
	@# env.sh holds local settings, so an existing one is never overwritten.
	@[ -f $(HOME_DIR)/.claude/graphiti/env.sh ] || cp scripts/env.sh $(HOME_DIR)/.claude/graphiti/env.sh
	@chmod +x $(BIN_DIR)/*
	@cp templates/config-local.yaml $(MCP_DIR)/config/config-local.yaml
	@cp templates/graphiti.env $(MCP_DIR)/.env
	@mkdir -p $(MCP_DIR)/config
	@if [ ! -f $(MCP_DIR)/config/repo-registry.yaml ]; then \
		cp templates/vault/repo-registry.yaml $(MCP_DIR)/config/repo-registry.yaml; \
		echo "installed repo-registry.yaml (first time)"; \
	else \
		echo "repo-registry.yaml already exists — leaving your edits in place"; \
	fi

_install-launchd:
	@# Render plists from templates, substituting %HOME% → actual $HOME
	@mkdir -p $(HOME_DIR)/Library/LaunchAgents
	@for t in templates/launchd/*.plist; do \
		out="$(HOME_DIR)/Library/LaunchAgents/$$(basename $$t)"; \
		sed "s|%HOME%|$(HOME_DIR)|g" "$$t" > "$$out"; \
	done
	@echo "rendered launchd plists into ~/Library/LaunchAgents/"

_install-hooks:
	@# Deep-merge SessionStart/SessionEnd/PostToolUse hooks into
	@# ~/.claude/settings.json. The merge is idempotent and PRESERVES
	@# any existing hooks (e.g., another plugin's PostToolUse:Edit
	@# entries) instead of overwriting at the top-level hook event.
	@python3 $(BIN_DIR)/merge_hooks.py templates/settings.hooks.json

_install-deps:
	@cd $(MCP_DIR) && uv sync && uv pip install fastembed

## Start Neo4j + NeoDash (idempotent)
up: ## Start Neo4j + NeoDash containers
	@docker start $(NEO4J_CONTAINER) >/dev/null 2>&1 || true
	@docker start neodash >/dev/null 2>&1 || true
	@$(MAKE) status

## Stop containers (keeps data)
down: ## Stop Neo4j + NeoDash (data preserved)
	@docker stop neodash >/dev/null 2>&1 || true
	@docker stop $(NEO4J_CONTAINER) >/dev/null 2>&1 || true

## Restart containers
restart: down up ## Stop and start containers

## Show component status
status: ## One-shot summary of every component
	@printf "%-18s " "Neo4j:";      docker ps --filter name=$(NEO4J_CONTAINER) --format '{{.Status}} {{.Ports}}' 2>/dev/null | head -1 || echo "stopped"
	@printf "%-18s " "NeoDash:";    docker ps --filter name=neodash --format '{{.Status}} {{.Ports}}' 2>/dev/null | head -1 || echo "stopped"
	@printf "%-18s " "MCP registered:"; claude mcp list 2>/dev/null | grep -E "graphiti-kb" || echo "NOT registered"
	@printf "%-18s " "Processed sessions:"; wc -l < $(STATE_DIR)/processed.txt 2>/dev/null || echo "0"
	@printf "%-18s " "Neo4j episodes:"; docker exec -i $(NEO4J_CONTAINER) cypher-shell -u neo4j -p $(NEO4J_PASS) --format plain "MATCH (n:Episodic) RETURN count(n)" 2>/dev/null | tail -1 || echo "?"
	@printf "%-18s " "Neo4j entities:"; docker exec -i $(NEO4J_CONTAINER) cypher-shell -u neo4j -p $(NEO4J_PASS) --format plain "MATCH (n:Entity) RETURN count(n)" 2>/dev/null | tail -1 || echo "?"
	@printf "%-18s " "Neo4j facts:"; docker exec -i $(NEO4J_CONTAINER) cypher-shell -u neo4j -p $(NEO4J_PASS) --format plain "MATCH ()-[r:RELATES_TO]->() RETURN count(r)" 2>/dev/null | tail -1 || echo "?"

## Full verification
verify: ## Sanity check the whole pipeline
	@echo "→ Neo4j reachable"
	@curl -sf http://localhost:7474 >/dev/null && echo "  ✓ http://localhost:7474" || echo "  ✗ Neo4j HTTP down"
	@echo "→ NeoDash reachable"
	@curl -sf http://localhost:5005 >/dev/null && echo "  ✓ http://localhost:5005" || echo "  ✗ NeoDash down"
	@echo "→ graphiti-kb MCP"
	@claude mcp list 2>/dev/null | grep -E "graphiti-kb.*Connected" >/dev/null && echo "  ✓ Connected" || echo "  ✗ Not connected"
	@echo "→ Hooks"
	@jq -e '.hooks.SessionStart and .hooks.SessionEnd' $(HOME_DIR)/.claude/settings.json >/dev/null && echo "  ✓ SessionStart + SessionEnd configured" || echo "  ✗ Hooks missing"
	@echo "→ Graphiti schema"
	@count=$$(docker exec -i $(NEO4J_CONTAINER) cypher-shell -u neo4j -p $(NEO4J_PASS) --format plain "SHOW INDEXES YIELD name WHERE name CONTAINS 'entity' OR name CONTAINS 'episode' RETURN count(*) AS c" 2>/dev/null | tail -1 | tr -d ' '); \
		if [ -n "$$count" ] && [ "$$count" -gt 0 ]; then echo "  ✓ indices present ($$count)"; else echo "  ✗ indices missing"; fi
	@echo "→ Models reachable (Graphiti extraction path)"
	@$(MAKE) -s verify-models

## Smoke-test every configured model with a JSON-schema request
verify-models: ## Probe MODEL_NAME / SMALL_MODEL_NAME / TASK_MODEL_NAME through the Claude CLI
	@source $(HOME_DIR)/.claude/graphiti/env.sh && \
		cd $(MCP_DIR) && \
		uv run python $(BIN_DIR)/verify_models.py

## Show backfill progress with ASCII bar, % complete, elapsed, ETA
progress: ## Visual progress bar, % complete, elapsed, rate, ETA, graph counts
	@bash $(HOME_DIR)/.claude/graphiti/bin/progress.sh

progress-watch: ## Auto-refreshing progress bar every 15s (Ctrl-C to stop)
	@bash $(HOME_DIR)/.claude/graphiti/bin/progress.sh --watch

## Tail backfill + hook logs
logs: ## Show recent harvester + backfill logs
	@echo "=== backfill.log (last 30) ==="; tail -30 $(STATE_DIR)/backfill.log 2>/dev/null | grep -vE "notifications|IndexOrConstraint" || true
	@echo "=== hook-session-end.log (last 30) ==="; tail -30 $(STATE_DIR)/hook-session-end.log 2>/dev/null || true

logs-tail: ## Follow the live backfill log
	@tail -f $(STATE_DIR)/backfill.log | grep -vE "notifications|IndexOrConstraint"

## Run backfill on all historical sessions (single-worker, resumable)
backfill: ## Single-worker re-ingest of every Claude session transcript
	@nohup bash $(BIN_DIR)/backfill_all.sh > $(STATE_DIR)/backfill.stdout 2>&1 & disown; \
		echo "backfill started; tail -f $(STATE_DIR)/backfill.log"

## Parallel backfill — N workers, WORKERS=10 default
backfill-parallel: ## WORKERS=N run N parallel harvesters
	@WORKERS=$${WORKERS:-10}; \
		echo "Starting parallel backfill with $$WORKERS workers..."; \
		WORKERS=$$WORKERS nohup bash $(BIN_DIR)/backfill_parallel.sh \
			> $(STATE_DIR)/backfill.stdout 2>&1 & disown; \
		echo "Started. Monitor with: make progress-watch"

## Stop any running backfill (single or parallel)
backfill-stop: ## Kill the backfill supervisor and all worker harvesters
	@# Kill xargs FIRST so it stops respawning slots, then everything else
	@xpid=$$(pgrep -f 'xargs.*harvest' | head -1); [ -n "$$xpid" ] && kill -9 "$$xpid" 2>/dev/null || true
	@pkill -9 -f backfill_parallel.sh 2>/dev/null || true
	@pkill -9 -f backfill_all.sh 2>/dev/null || true
	@pkill -9 -f 'uv run.*harvest_session' 2>/dev/null || true
	@pkill -9 -f harvest_session.py 2>/dev/null || true
	@sleep 2
	@# Second pass for anything still spawning
	@pkill -9 -f 'xargs|backfill|harvest_session' 2>/dev/null || true
	@sleep 1
	@if pgrep -f 'backfill|harvest_session|xargs.*harvest' >/dev/null 2>&1; then \
		echo "⚠ stragglers still alive — manual kill needed:"; \
		pgrep -fl 'backfill|harvest_session|xargs.*harvest'; \
	else \
		echo "✓ all backfill processes stopped"; \
	fi

## Seed a single repo's skeleton (Tech, Deps, ADRs, CODEOWNERS)
seed-repo: ## REPO=<path> introspect one repo into the KB
	@test -n "$(REPO)" || (echo "Usage: make seed-repo REPO=~/Repositories/foo" && exit 1)
	@source $(HOME_DIR)/.claude/graphiti/env.sh && \
		cd $(MCP_DIR) && \
		uv run python $(BIN_DIR)/repo_introspector.py $(REPO)

## Seed every git repo under ~/Repositories
seed-all: ## Run introspector on every repo in ~/Repositories
	@bash $(BIN_DIR)/seed_repos.sh

## Seed a specific parent directory
seed-dir: ## DIR=<path> seed every repo under DIR
	@test -n "$(DIR)" || (echo "Usage: make seed-dir DIR=~/work" && exit 1)
	@bash $(BIN_DIR)/seed_repos.sh $(DIR)

## Run harvest_pending once: ingest force-terminated / orphaned sessions
harvest-pending-run: ## DRY_RUN=1 to preview, HARVEST_LIMIT=N to cap, DAYS_BACK=N to widen window
	@bash $(BIN_DIR)/harvest_pending.sh

harvest-pending-install: ## Load weekday 08:29 launchd agent for harvest_pending
	@launchctl unload -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.harvest-pending.plist 2>/dev/null || true
	@launchctl load -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.harvest-pending.plist
	@echo "✓ harvest-pending loaded. Fires Mon-Fri at 08:29 local."

harvest-pending-uninstall: ## Unload harvest-pending launchd agent
	@launchctl unload -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.harvest-pending.plist 2>/dev/null || true
	@echo "✓ harvest-pending unloaded"

harvest-pending-status: ## Show launchd state + last-run log tail
	@launchctl list | grep graphiti.harvest-pending || echo "○ not loaded"
	@echo ""
	@tail -20 $(HOME_DIR)/.claude/graphiti/state/harvest_pending.log 2>/dev/null || echo "(no log yet)"

## Run the PR watcher once
pr-watcher-run: ## One-off PR-review harvest
	@bash $(BIN_DIR)/pr-watcher-wrapper.sh

## Install + load the PR watcher launchd plist (30-min poll)
pr-watcher-install: ## Start the launchd agent that polls PRs weekdays at 10:07 local
	@launchctl unload -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.pr-watcher.plist 2>/dev/null || true
	@launchctl load -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.pr-watcher.plist
	@echo "pr-watcher loaded. logs: ~/.claude/graphiti/state/pr_watcher.log"

pr-watcher-uninstall: ## Remove the PR-watcher launchd agent
	@launchctl unload -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.pr-watcher.plist 2>/dev/null || true

pr-watcher-status: ## Show PR watcher state
	@launchctl list | grep graphiti.pr-watcher || echo "not loaded"
	@tail -10 $(HOME_DIR)/.claude/graphiti/state/pr_watcher.log 2>/dev/null || true

## Run the consolidator once (normally weekly via launchd)
consolidator-run: ## One-off entity merge + staleness sweep
	@bash $(BIN_DIR)/consolidator-wrapper.sh

## Install + load the consolidator launchd plist (weekly, Friday 13:07 local)
consolidator-install: ## Start the weekly consolidator launchd agent
	@launchctl unload -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.consolidator.plist 2>/dev/null || true
	@launchctl load -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.consolidator.plist
	@echo "consolidator loaded. runs Friday 13:07 local."

consolidator-uninstall: ## Remove the consolidator launchd agent
	@launchctl unload -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.consolidator.plist 2>/dev/null || true

consolidator-status: ## Show consolidator state
	@launchctl list | grep graphiti.consolidator || echo "not loaded"
	@tail -5 $(HOME_DIR)/.claude/graphiti/state/consolidator_report.log 2>/dev/null || echo "no reports yet"

## Synthesis pass — project dossiers + cross-project communities
kb-synthesize: ## [SYNTH_WINDOW_DAYS=14] build project dossiers + rebuild communities
	@source $(HOME_DIR)/.claude/graphiti/env.sh && \
		cd $(MCP_DIR) && uv run python $(BIN_DIR)/kb_synthesize.py

kb-synthesize-dossiers: ## Dossiers only (no community rebuild)
	@source $(HOME_DIR)/.claude/graphiti/env.sh && \
		cd $(MCP_DIR) && uv run python $(BIN_DIR)/kb_synthesize.py --dossiers-only

## On-demand noise sweep — archive ephemeral/low-value facts (reversible)
kb-noise-sweep: ## [NOISE_JUDGE_MAX=150] archive session-narration + LLM-judged noise facts
	@source $(HOME_DIR)/.claude/graphiti/env.sh && \
		cd $(MCP_DIR) && uv run python $(BIN_DIR)/consolidator.py --noise-only

## Audit KB facts for a specific project
kb-audit-project: ## PROJECT=<name> sample facts for a project
	@test -n "$(PROJECT)" || (echo "Usage: make kb-audit-project PROJECT=my-service" && exit 1)
	@docker exec -i $(NEO4J_CONTAINER) cypher-shell -u neo4j -p $(NEO4J_PASS) --format plain \
	  "MATCH ()-[r:RELATES_TO]->() WHERE r.fact CONTAINS '$(PROJECT)' AND r.invalid_at IS NULL RETURN r.fact, r.valid_at ORDER BY r.valid_at DESC LIMIT 30"

## List facts touched by recent sessions
kb-audit-recent: ## Facts from last 7 days
	@docker exec -i $(NEO4J_CONTAINER) cypher-shell -u neo4j -p $(NEO4J_PASS) --format plain \
	  "MATCH ()-[r:RELATES_TO]->() WHERE r.invalid_at IS NULL AND r.created_at > datetime() - duration({days:7}) RETURN r.fact ORDER BY r.created_at DESC LIMIT 30"

## Report old facts that may be stale
kb-stale-report: ## Facts >90 days with no recent confirmation
	@docker exec -i $(NEO4J_CONTAINER) cypher-shell -u neo4j -p $(NEO4J_PASS) --format plain \
	  "MATCH ()-[r:RELATES_TO]->() WHERE r.invalid_at IS NULL AND r.created_at < datetime() - duration({days:90}) RETURN r.fact, r.created_at ORDER BY r.created_at ASC LIMIT 50"

## Top-N most-used entities (popularity)
kb-hot: ## N=<int, default 20> show most-retrieved entities
	@n=$${N:-20}; docker exec -i $(NEO4J_CONTAINER) cypher-shell -u neo4j -p $(NEO4J_PASS) --format plain \
	  "MATCH (n:Entity) WHERE n.usage_count > 0 RETURN n.name AS name, n.usage_count AS uses, n.last_used_at AS last_used ORDER BY uses DESC LIMIT $$n"

## Entities never used and >30 days old (archive candidates)
kb-cold: ## List cold entities: zero retrievals + >30d old
	@docker exec -i $(NEO4J_CONTAINER) cypher-shell -u neo4j -p $(NEO4J_PASS) --format plain \
	  "MATCH (n:Entity) WHERE (n.usage_count IS NULL OR n.usage_count = 0) AND n.created_at < datetime() - duration({days:30}) RETURN n.name, n.created_at ORDER BY n.created_at ASC LIMIT 50"

## Usage stats summary
kb-stats: ## Hot/cold summary + recently-updated counts
	@source $(HOME_DIR)/.claude/graphiti/env.sh && \
		cd $(MCP_DIR) && uv run python $(BIN_DIR)/kb_track_usage.py --stats

## GC facts invalidated more than GC_DAYS (default 90) ago
kb-gc: ## Purge invalidated facts older than GC_DAYS (default 90)
	@days=$${GC_DAYS:-90}; \
		docker exec -i $(NEO4J_CONTAINER) cypher-shell -u neo4j -p $(NEO4J_PASS) --format plain \
		  "MATCH ()-[r:RELATES_TO]->() WHERE r.invalid_at IS NOT NULL AND r.invalid_at < datetime() - duration({days:$$days}) WITH r, count(r) AS n DELETE r RETURN count(r) AS deleted"

## Dry-run bloatware cleanup (orphans, dup sessions, old invalidated, empty communities, orphan episodes)
kb-cleanup: ## [CONFIRM=yes] [GC_DAYS=180] [COLD_FACTS=yes COLD_AGE_DAYS=60] report and optionally archive cold facts
	@source $(HOME_DIR)/.claude/graphiti/env.sh && \
		GC_DAYS=$${GC_DAYS:-180} \
		COLD_FACTS=$${COLD_FACTS:-no} \
		COLD_AGE_DAYS=$${COLD_AGE_DAYS:-60} \
		CONFIRM=$${CONFIRM:-no} \
		bash $(BIN_DIR)/kb_cleanup.sh

## Tag timeless knowledge with category + pinned=true to protect from cold-archiving
kb-categorize: ## [CONFIRM=yes] dry-run or apply heuristic category/pinned tags to existing facts
	@source $(HOME_DIR)/.claude/graphiti/env.sh && \
		CONFIRM=$${CONFIRM:-no} \
		bash $(BIN_DIR)/kb_categorize.sh

## Cold-fact report — facts the KB has NEVER returned in a search
kb-cold-facts: ## [COLD_AGE_DAYS=60] dry-run report of unread facts older than threshold
	@source $(HOME_DIR)/.claude/graphiti/env.sh && \
		COLD_FACTS=yes COLD_AGE_DAYS=$${COLD_AGE_DAYS:-60} CONFIRM=no \
		bash $(BIN_DIR)/kb_cleanup.sh 2>&1 | sed -n '/^6\. Cold facts/,/^─\{20,\}$$/p'

## Zero-result query report — what's Claude searching for that we don't have?
kb-query-misses: ## [DAYS=30] [TOP=20] [TOOL=facts|nodes] top-N missed queries
	@DAYS=$${DAYS:-30} TOP=$${TOP:-20} TOOL=$${TOOL:-} \
		bash $(BIN_DIR)/kb_query_misses.sh

## Take a metrics snapshot now (also runs weekly via launchd)
kb-metrics-snapshot: ## Append a kb_metrics.sh snapshot to the history log
	@bash $(BIN_DIR)/kb-metrics-snapshot.sh
	@echo "snapshot appended to $(HOME_DIR)/.claude/graphiti/state/kb_metrics_history.log"

## Show metrics history
kb-metrics-history: ## Print the metrics-history log (rendered, human-readable)
	@cat $(HOME_DIR)/.claude/graphiti/state/kb_metrics_history.log 2>/dev/null \
		|| echo "no history yet — run 'make kb-metrics-snapshot' or wait for the weekly launchd job"

## Install weekly metrics-snapshot launchd
kb-metrics-snapshot-install: ## Start weekly metrics snapshot (Sunday 23:42 local)
	@launchctl unload -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.kb-metrics-snapshot.plist 2>/dev/null || true
	@launchctl load -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.kb-metrics-snapshot.plist
	@echo "kb-metrics-snapshot loaded. runs Sunday 23:42 local."

kb-metrics-snapshot-uninstall: ## Remove weekly metrics-snapshot launchd
	@launchctl unload -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.kb-metrics-snapshot.plist 2>/dev/null || true

## Create Neo4j VECTOR INDEXes (idempotent; also stamps baseline last_updated)
kb-index-install: ## Create vector indexes on Entity.name_embedding + RELATES_TO.fact_embedding
	@bash $(BIN_DIR)/kb_index_install.sh 2>&1 | grep -vE 'notifications|IndexOrConstraint' | tail -10

## Install weekly backup launchd
backup-install: ## Install weekly backup launchd plist (Wednesday 11:23 local)
	@launchctl unload -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.backup.plist 2>/dev/null || true
	@launchctl load -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.backup.plist
	@echo "weekly backup scheduled Wednesday 11:23 local"

backup-uninstall: ## Remove backup launchd agent
	@launchctl unload -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.backup.plist 2>/dev/null || true

backup-status: ## Show backup agent state + most recent backup
	@launchctl list | grep graphiti.backup || echo "not loaded"
	@ls -lh $(REPO_ROOT)/backups 2>/dev/null | tail -5 || echo "no backups yet"

## Vault sync (default team-sharing path) — Obsidian vault as ground truth,
## Graphiti as a disposable rebuildable index. See docs/TEAM-SHARING.md.
KB_VAULT_PATH_SH := $(shell source $(HOME_DIR)/.claude/graphiti/env.sh && echo "$$KB_VAULT_PATH")

kb-vault-init: ## Scaffold $$KB_VAULT_PATH with template folders + git init (idempotent)
	@vault="$(KB_VAULT_PATH_SH)"; \
		test -n "$$vault" || (echo "KB_VAULT_PATH not set — check ~/.claude/graphiti/env.sh" && exit 1); \
		mkdir -p "$$vault"/{repo,wiki,tool,person,decision,product,architecture,fallback,_needs-review}; \
		if [ ! -f "$$vault/.gitignore" ]; then printf '.DS_Store\n*.tmp\n' > "$$vault/.gitignore"; fi; \
		if [ ! -f "$$vault/README.md" ]; then \
			printf '# Knowledge Base vault\n\nGround-truth markdown for the Graphiti KB. See setup/templates/vault/README.md in knowledge-graph for the type schema.\n' > "$$vault/README.md"; \
		fi; \
		if [ ! -d "$$vault/.git" ]; then (cd "$$vault" && git init); else echo "already a git repo — skipping git init"; fi; \
		echo "✓ vault scaffolded at $$vault"

kb-vault-seed: ## GROUP=<name, default claude_sessions_main> seed vault files from the existing graph
	@source $(HOME_DIR)/.claude/graphiti/env.sh && \
		cd $(MCP_DIR) && \
		uv run python $(BIN_DIR)/vault_seed_from_graph.py --group $${GROUP:-claude_sessions_main}

kb-reindex-vault: ## CONFIRM=yes — WIPES the group, rebuilds the graph from vault files
	@if [ "$(CONFIRM)" != "yes" ]; then \
		echo "This WIPES the Graphiti group and rebuilds it from $(KB_VAULT_PATH_SH)."; \
		echo "Re-run with CONFIRM=yes to proceed:"; \
		echo "    make kb-reindex-vault CONFIRM=yes"; \
		exit 1; \
	fi
	@source $(HOME_DIR)/.claude/graphiti/env.sh && \
		cd $(MCP_DIR) && \
		uv run python $(BIN_DIR)/vault_reindex.py rebuild

kb-vault-sweep: ## Reconcile graph against vault files (content-hash diff; additive, no wipe)
	@source $(HOME_DIR)/.claude/graphiti/env.sh && \
		cd $(MCP_DIR) && \
		uv run python $(BIN_DIR)/vault_reindex.py sweep

kb-vault-prune: ## Drop session-* + orphan entities (transcript-residue noise; deletes nodes, manual only)
	@source $(HOME_DIR)/.claude/graphiti/env.sh && \
		cd $(MCP_DIR) && \
		uv run python $(BIN_DIR)/vault_reindex.py prune

kb-vault-sync: ## Pull/push the vault repo, then reconcile the local graph with it
	@vault="$(KB_VAULT_PATH_SH)"; \
		test -n "$$vault" || (echo "KB_VAULT_PATH not set" && exit 1); \
		git -C "$$vault" pull --rebase && \
		git -C "$$vault" push
	@# The sweep is additive: a rebuild would drop add_memory, PR-review and
	@# repo-introspection facts that no vault file can restore.
	@# Markdown merge conflicts here are normal git conflicts — resolve them
	@# by hand in the vault repo like any other text-file conflict, then
	@# re-run `make kb-vault-sync`. This replaces the old Cypher-export
	@# team-sharing flow (kb-share-*) as the default going forward: the
	@# vault is the shared artifact, git handles merge, and each machine's
	@# graph is a disposable rebuild rather than something merged directly.
	@$(MAKE) kb-vault-sweep

vault-sweep-install: ## Start the launchd agent that sweeps the vault Mon-Fri 12:15 local
	@launchctl unload -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.vault-sweep.plist 2>/dev/null || true
	@launchctl load -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.vault-sweep.plist
	@echo "✓ vault-sweep loaded. Fires Mon-Fri at 12:15 local."

vault-sweep-uninstall: ## Remove the vault-sweep launchd agent
	@launchctl unload -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.vault-sweep.plist 2>/dev/null || true
	@echo "✓ vault-sweep unloaded"

vault-sweep-status: ## Show vault-sweep launchd state + last-run log tail
	@launchctl list | grep graphiti.vault-sweep || echo "○ not loaded"
	@echo ""
	@tail -20 $(HOME_DIR)/.claude/graphiti/state/vault_sweep.log 2>/dev/null || echo "(no log yet)"

## Legacy: Cypher-based team-merge (superseded by kb-vault-sync — see docs/TEAM-SHARING.md)
kb-share-export: ## FILE=<path> [PROJECT=<name>] export your KG for sharing
	@test -n "$(FILE)" || (echo "Usage: make kb-share-export FILE=shared/myexport.cypher [PROJECT=foo]" && exit 1)
	@arg=""; test -n "$(PROJECT)" && arg="--project $(PROJECT)"; \
		source $(HOME_DIR)/.claude/graphiti/env.sh && \
		uv run --project $(MCP_DIR) python $(BIN_DIR)/kb_team_merge.py \
		  export-for-share --out $(FILE) $$arg

kb-share-merge: ## GLOB="shared/*.cypher" OUT=path merge multiple teammate exports
	@test -n "$(GLOB)" || (echo "Usage: make kb-share-merge GLOB='shared/*.cypher' OUT=shared/merged.cypher" && exit 1)
	@test -n "$(OUT)" || (echo "Missing OUT=" && exit 1)
	@source $(HOME_DIR)/.claude/graphiti/env.sh && \
		uv run --project $(MCP_DIR) python $(BIN_DIR)/kb_team_merge.py \
		  merge-shared --files $(GLOB) --out $(OUT)

kb-share-import: ## FILE=<path> [GROUP=shared_team] import a merged team cypher
	@test -n "$(FILE)" || (echo "Usage: make kb-share-import FILE=shared/merged.cypher [GROUP=shared_team]" && exit 1)
	@gid=$${GROUP:-shared_team}; \
		source $(HOME_DIR)/.claude/graphiti/env.sh && \
		uv run --project $(MCP_DIR) python $(BIN_DIR)/kb_team_merge.py \
		  import-shared --file $(FILE) --group $$gid
	@echo ""
	@echo "Tip: run 'make consolidator-run' to semantically merge near-duplicate entities"
	@echo "     imported from different teammates."

## Push a local export to a target (local path or s3://)
kb-push: ## FILE=<local> TARGET=<dest> upload a .cypher to a target (local path or s3://)
	@test -n "$(FILE)" || (echo "Usage: make kb-push FILE=shared/my.cypher TARGET=s3://team-kb/my.cypher" && exit 1)
	@test -n "$(TARGET)" || (echo "Missing TARGET= (e.g. s3://bucket/key.cypher or /Volumes/shared/my.cypher)" && exit 1)
	@bash $(BIN_DIR)/kb_transport.sh push $(FILE) $(TARGET)

## Pull an export from a target into a local path
kb-pull: ## TARGET=<src> [OUT=shared/pulled.cypher] download a .cypher from a target
	@test -n "$(TARGET)" || (echo "Usage: make kb-pull TARGET=s3://team-kb/jane.cypher [OUT=shared/jane.cypher]" && exit 1)
	@out="$${OUT:-$(REPO_ROOT)/shared/$$(basename $(TARGET))}"; \
		bash $(BIN_DIR)/kb_transport.sh pull $(TARGET) $$out

## End-to-end: export → push to target (one command)
kb-share-push: ## FILE=<local> TARGET=<dest> [PROJECT=<name>] export then push
	@test -n "$(FILE)" || (echo "Usage: make kb-share-push FILE=shared/my.cypher TARGET=s3://team-kb/my.cypher [PROJECT=X]" && exit 1)
	@test -n "$(TARGET)" || (echo "Missing TARGET=" && exit 1)
	@$(MAKE) kb-share-export FILE=$(FILE) $(if $(PROJECT),PROJECT=$(PROJECT))
	@$(MAKE) kb-push FILE=$(FILE) TARGET=$(TARGET)

## End-to-end: pull from target → import → consolidate (one command)
kb-share-pull: ## TARGET=<src> [GROUP=shared_team] pull, import, and consolidate
	@test -n "$(TARGET)" || (echo "Usage: make kb-share-pull TARGET=s3://team-kb/jane.cypher [GROUP=shared_team]" && exit 1)
	@out="$(REPO_ROOT)/shared/$$(basename $(TARGET))"; \
		bash $(BIN_DIR)/kb_transport.sh pull $(TARGET) $$out && \
		$(MAKE) kb-share-import FILE=$$out $(if $(GROUP),GROUP=$(GROUP))
	@echo "→ running consolidator to collapse near-duplicate entities"
	@$(MAKE) consolidator-run

## Clear processed-session bookmarks (forces full re-ingest next backfill)
backfill-reset: ## Empty state/processed.txt so next backfill re-evaluates everything
	@test -f $(STATE_DIR)/processed.txt && mv $(STATE_DIR)/processed.txt $(STATE_DIR)/processed.txt.$$$$.bak || true
	@: > $(STATE_DIR)/processed.txt
	@echo "processed.txt cleared (backup saved if it existed)"

## Backfill recent N days only
backfill-recent: ## DAYS=N ingest only last N days
	@test -n "$(DAYS)" || (echo "Usage: make backfill-recent DAYS=7" && exit 1)
	@bash $(BIN_DIR)/backfill_all.sh --recent $(DAYS)

## Harvest the currently in-progress Claude Code session into the KG
harvest-now: ## Ingest current session right now (no need to close it)
	@bash $(BIN_DIR)/harvest-current.sh

## Harvest a specific session by ID or path
harvest-session: ## SESSION_ID=<uuid> or PATH=<jsonl> harvest one specific session
	@if [ -n "$(PATH_)" ]; then bash $(BIN_DIR)/harvest-current.sh --path "$(PATH_)"; \
	 elif [ -n "$(SESSION_ID)" ]; then bash $(BIN_DIR)/harvest-current.sh --session-id "$(SESSION_ID)"; \
	 else echo "Usage: make harvest-session SESSION_ID=<uuid> | PATH_=<jsonl>"; exit 1; fi

## Register Graphiti MCP stdio with Claude Code
mcp-register: ## Add graphiti-kb as a user-scope MCP
	@claude mcp remove graphiti-kb -s user >/dev/null 2>&1 || true
	@claude mcp add --scope user graphiti-kb $(BIN_DIR)/graphiti-mcp-stdio

mcp-unregister: ## Remove graphiti-kb MCP
	@claude mcp remove graphiti-kb -s user

## KB Query UI (local-only web UI: ask questions over the KB, manage the DB)
ui-install: ## Install backend (+ frontend, if present) deps
	@cd $(UI_BACKEND_DIR) && uv sync
	@if [ -d "$(UI_FRONTEND_DIR)" ]; then cd $(UI_FRONTEND_DIR) && npm install; fi

ui-build: ## Build the frontend (if present) into ui/frontend/dist
	@if [ -d "$(UI_FRONTEND_DIR)" ]; then cd $(UI_FRONTEND_DIR) && npm run build; \
	 else echo "ui/frontend not present yet — skipping build"; fi

# `uv run uvicorn ...` forks uvicorn as a CHILD process rather than exec'ing into
# it, so `$!` after backgrounding only captures uv's own (short-lived wrapper) PID
# — killing it leaves the actual server running as an orphan. macOS has no
# `setsid` to put it in its own killable process group, so ui-stop matches by
# command-line pattern (`pkill -f`) instead of trusting a single recorded PID.
UI_PROC_PATTERN := uvicorn app\.main:app.*--port 8787

ui-start: ## Start the UI backend in the background (PID file + log under state/)
	@if pgrep -f "$(UI_PROC_PATTERN)" >/dev/null 2>&1; then \
		echo "already running"; exit 0; \
	fi
	@mkdir -p $(STATE_DIR)
	@cd $(UI_BACKEND_DIR) && source $(GRAPHITI_DIR)/env.sh && \
		nohup uv run uvicorn app.main:app --host 127.0.0.1 --port 8787 \
		>> $(UI_LOG_FILE) 2>&1 & \
		echo $$! > $(UI_PID_FILE)
	@sleep 1
	@$(MAKE) ui-status

ui-stop: ## Stop the UI backend
	@if pgrep -f "$(UI_PROC_PATTERN)" >/dev/null 2>&1; then \
		pkill -f "$(UI_PROC_PATTERN)"; rm -f $(UI_PID_FILE); echo "stopped"; \
	else \
		echo "not running"; rm -f $(UI_PID_FILE); \
	fi

ui-status: ## Show PID liveness + health endpoint
	@if pgrep -f "$(UI_PROC_PATTERN)" >/dev/null 2>&1; then \
		echo "running (pid(s): $$(pgrep -f "$(UI_PROC_PATTERN)" | tr '\n' ' '))"; \
	else \
		echo "not running"; \
	fi
	@curl -s http://127.0.0.1:8787/api/health || echo "(health endpoint unreachable)"
	@echo

ui-logs: ## Tail the UI backend log
	@tail -f $(UI_LOG_FILE)

ui-dev: ## Run the UI backend in the foreground with autoreload
	@cd $(UI_BACKEND_DIR) && \
		source $(GRAPHITI_DIR)/env.sh && \
		uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8787

## Export entire graph as Cypher
export-cypher: ## Dump the whole graph to exports/graph-YYYYMMDD.cypher
	@mkdir -p $(EXPORT_DIR)
	@out=$(EXPORT_DIR)/graph-$$(date +%Y%m%d-%H%M).cypher; \
		docker exec $(NEO4J_CONTAINER) cypher-shell -u neo4j -p $(NEO4J_PASS) \
		"CALL apoc.export.cypher.all('/var/lib/neo4j/import/graph.cypher', {format: 'cypher-shell'})" >/dev/null && \
		docker cp $(NEO4J_CONTAINER):/var/lib/neo4j/import/graph.cypher $$out && \
		echo "Exported: $$out"

## Export single project subgraph
export-project: ## PROJECT=<name> dump one project's subgraph
	@test -n "$(PROJECT)" || (echo "Usage: make export-project PROJECT=my-service" && exit 1)
	@mkdir -p $(EXPORT_DIR)
	@out=$(EXPORT_DIR)/project-$(PROJECT)-$$(date +%Y%m%d).cypher; \
		docker exec $(NEO4J_CONTAINER) cypher-shell -u neo4j -p $(NEO4J_PASS) \
		"CALL apoc.export.cypher.query('MATCH p=()-[r {group_id:\"proj-$(PROJECT)\"}]-() RETURN p', '/var/lib/neo4j/import/proj.cypher', {format:\"cypher-shell\"})" >/dev/null && \
		docker cp $(NEO4J_CONTAINER):/var/lib/neo4j/import/proj.cypher $$out && \
		echo "Exported: $$out"

## Export graph as JSON
export-json: ## Dump whole graph as JSON
	@mkdir -p $(EXPORT_DIR)
	@out=$(EXPORT_DIR)/graph-$$(date +%Y%m%d-%H%M).json; \
		docker exec $(NEO4J_CONTAINER) cypher-shell -u neo4j -p $(NEO4J_PASS) \
		"CALL apoc.export.json.all('/var/lib/neo4j/import/graph.json', {})" >/dev/null && \
		docker cp $(NEO4J_CONTAINER):/var/lib/neo4j/import/graph.json $$out && \
		echo "Exported: $$out"

## Import Cypher dump
import-cypher: ## FILE=<path> import a Cypher dump
	@test -n "$(FILE)" || (echo "Usage: make import-cypher FILE=exports/graph.cypher" && exit 1)
	@docker cp $(FILE) $(NEO4J_CONTAINER):/tmp/import.cypher
	@docker exec -i $(NEO4J_CONTAINER) cypher-shell -u neo4j -p $(NEO4J_PASS) < $(FILE)

## Backup Neo4j volume
backup: ## Tar the Neo4j volume into backups/YYYYMMDD.tar.gz
	@mkdir -p $(BACKUP_DIR)
	@docker run --rm -v neo4j_data:/data -v $(BACKUP_DIR):/backup alpine \
		tar -czf /backup/neo4j-$$(date +%Y%m%d-%H%M).tar.gz -C /data . && \
		ls -la $(BACKUP_DIR) | tail -3

## Restore from a backup tarball
restore: ## FILE=<tarball> restore Neo4j volume (stops container first)
	@test -n "$(FILE)" || (echo "Usage: make restore FILE=backups/neo4j-YYYYMMDD.tar.gz" && exit 1)
	@docker stop $(NEO4J_CONTAINER)
	@docker run --rm -v neo4j_data:/data -v $(BACKUP_DIR):/backup alpine \
		sh -c "rm -rf /data/* && tar -xzf /backup/$$(basename $(FILE)) -C /data"
	@docker start $(NEO4J_CONTAINER)

## NUKE everything (destructive)
nuke: ## WARNING: deletes all graph data + processed-session bookmarks
	@read -p "This will destroy the Neo4j volume and all processed state. Continue? (y/N) " ans; \
		[ "$$ans" = "y" ] || exit 1
	@docker stop $(NEO4J_CONTAINER) neodash >/dev/null 2>&1 || true
	@docker rm   $(NEO4J_CONTAINER) neodash >/dev/null 2>&1 || true
	@docker volume rm neo4j_data neo4j_logs >/dev/null 2>&1 || true
	@rm -f $(STATE_DIR)/processed.txt
	@echo "Nuked. Run 'make install' to rebuild."

## Watchdog — keeps backfill alive
watchdog-start: ## Launch background watchdog that auto-restarts on failure/stall
	@if [ -f $(STATE_DIR)/watchdog.pid ] && kill -0 $$(cat $(STATE_DIR)/watchdog.pid) 2>/dev/null; then \
		echo "watchdog already running (pid $$(cat $(STATE_DIR)/watchdog.pid))"; \
	else \
		nohup bash $(BIN_DIR)/backfill_watchdog.sh > /dev/null 2>&1 & disown; \
		sleep 1; \
		echo "watchdog started (pid $$(cat $(STATE_DIR)/watchdog.pid 2>/dev/null || echo '?'))"; \
		echo "logs: $(STATE_DIR)/watchdog.log"; \
	fi

watchdog-stop: ## Gracefully stop the watchdog (kill-switch file)
	@touch $(STATE_DIR)/watchdog.stop
	@echo "stop requested — watchdog will exit within 60s"

watchdog-status: ## Show watchdog PID + recent log
	@if [ -f $(STATE_DIR)/watchdog.pid ] && kill -0 $$(cat $(STATE_DIR)/watchdog.pid) 2>/dev/null; then \
		echo "✓ watchdog running (pid $$(cat $(STATE_DIR)/watchdog.pid))"; \
	else \
		echo "○ watchdog not running"; \
	fi
	@echo ""
	@echo "--- watchdog.log tail ---"
	@tail -20 $(STATE_DIR)/watchdog.log 2>/dev/null || echo "no log yet"

watchdog-logs: ## Follow watchdog log
	@tail -f $(STATE_DIR)/watchdog.log

_install-patches:
	@# claude_subscription_patch.py — Claude CLI LLM client + local embedder
	@cd $(MCP_DIR) && uv run python $(CURDIR)/patches/claude_subscription_patch.py
	@# formatting.py — fixes neo4j.time.DateTime serialization in MCP responses
	@# (surgical patcher, NOT a full-file copy — upstream owns the base file)
	@cd $(MCP_DIR) && uv run python $(CURDIR)/patches/mcp_server_formatting.py
	@# sitecustomize.py — auto-loaded json.dumps fallback in the venv
	@SP=$$($(MCP_DIR)/.venv/bin/python3 -c 'import site; print(site.getsitepackages()[0])' 2>/dev/null); \
		if [ -n "$$SP" ] && [ -d "$$SP" ]; then \
			cp patches/venv_sitecustomize.py "$$SP/sitecustomize.py"; \
		else \
			echo "WARN: venv not found, skipping sitecustomize"; \
		fi
	@# usage_tracking_patch.py — inline usage_count stamping in MCP search handlers
	@cd $(MCP_DIR) && uv run python $(CURDIR)/patches/usage_tracking_patch.py
	@# search_nodes_datetime_patch.py — coerces neo4j.time.* in search_nodes attrs
	@cd $(MCP_DIR) && uv run python $(CURDIR)/patches/search_nodes_datetime_patch.py
	@# fact_response_framing_patch.py — adds recall_hint + actionable message
	@cd $(MCP_DIR) && uv run python $(CURDIR)/patches/fact_response_framing_patch.py
	@# query_miss_tracking_patch.py — log zero-result searches for review
	@cd $(MCP_DIR) && uv run python $(CURDIR)/patches/query_miss_tracking_patch.py
	@# active_facts_patch.py — hides invalidated facts from search_memory_facts
	@cd $(MCP_DIR) && uv run python $(CURDIR)/patches/active_facts_patch.py
	@# transcript_search_patch.py — adds the search_transcripts tool
	@cd $(MCP_DIR) && uv run python $(CURDIR)/patches/transcript_search_patch.py
	@# community_label_propagation_patch.py — caps graphiti's LP loop (oscillates forever otherwise)
	@cd $(MCP_DIR) && uv run python $(CURDIR)/patches/community_label_propagation_patch.py
	@echo "applied patches (formatting + sitecustomize + usage_tracking + search_nodes_datetime + fact_response_framing + query_miss_tracking)"
	@# bust .pyc caches so next spawn picks up new code
	@find $(MCP_DIR)/src -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true

## Briefings — pre-computed per-project context injected by SessionStart hook
briefings-refresh: ## Regenerate all project briefings now (otherwise launchd runs every 15m)
	@bash $(BIN_DIR)/briefings-refresh.sh

briefings-install: ## Start launchd agent that refreshes briefings weekdays at 08:53 local
	@launchctl unload -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.briefings.plist 2>/dev/null || true
	@launchctl load -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.briefings.plist
	@echo "briefings refresh scheduled weekdays (Mon-Fri) at 08:53 local"

briefings-uninstall: ## Remove briefings launchd agent
	@launchctl unload -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.briefings.plist 2>/dev/null || true

briefings-status: ## Show generated briefings
	@launchctl list | grep graphiti.briefings || echo "launchd: not loaded"
	@echo ""
	@ls -la $(HOME_DIR)/.claude/graphiti/state/briefings/ 2>/dev/null | tail -20 || echo "no briefings yet"

## KB digests — launchd-managed, headless `claude -p` runs
##
## Two launchd agents invoke digest-wrapper.sh which spawns Claude in
## print mode against the SKILL.md prompt. MCP tools (graphiti-kb) are
## inherited from ~/.claude.json; hooks are bypassed via
## --no-session-persistence to avoid re-harvesting the digest into the KB.
##
## Reports land in your Obsidian vault:
##   ~/Documents/Obsidian Vault/kb-daily/<date>.md
##   ~/Documents/Obsidian Vault/kb-weekly/<date>.md
##
## Inspect past runs with `make scheduled-status` (rollup + dated logs).

kb-daily-install: ## Load launchd plist for kb-daily-digest (Mon-Fri 09:03 local)
	@launchctl unload -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.kb-daily-digest.plist 2>/dev/null || true
	@launchctl load -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.kb-daily-digest.plist
	@echo "✓ kb-daily-digest loaded. Fires Mon-Fri at 09:03 local."

kb-daily-uninstall: ## Unload kb-daily-digest launchd agent
	@launchctl unload -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.kb-daily-digest.plist 2>/dev/null || true
	@echo "✓ kb-daily-digest unloaded"

kb-daily-run: ## Run the daily digest now (ignores schedule, uses launchd wrapper)
	@bash $(BIN_DIR)/digest-wrapper.sh daily

kb-daily-status: ## Show last-status + tail of today's run log for kb-daily-digest
	@launchctl list | grep graphiti.kb-daily-digest || echo "○ not loaded"
	@echo ""
	@echo "── last-status ──"
	@cat $(HOME_DIR)/.claude/graphiti/state/scheduled-tasks/kb-daily-digest/last-status 2>/dev/null || echo "(never run)"
	@echo ""
	@echo "── today's run log (tail 30) ──"
	@tail -30 $(HOME_DIR)/.claude/graphiti/state/scheduled-tasks/kb-daily-digest/$$(date -u +%F).run.log 2>/dev/null || echo "(no run log for today yet)"

kb-weekly-install: ## Load launchd plist for kb-weekly-digest (Mon 09:07 local)
	@launchctl unload -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.kb-weekly-digest.plist 2>/dev/null || true
	@launchctl load -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.kb-weekly-digest.plist
	@echo "✓ kb-weekly-digest loaded. Fires Monday at 09:07 local."

kb-weekly-uninstall: ## Unload kb-weekly-digest launchd agent
	@launchctl unload -w $(HOME_DIR)/Library/LaunchAgents/com.graphiti.kb-weekly-digest.plist 2>/dev/null || true
	@echo "✓ kb-weekly-digest unloaded"

kb-weekly-run: ## Run the weekly digest now (ignores schedule)
	@bash $(BIN_DIR)/digest-wrapper.sh weekly

kb-weekly-status: ## Show last-status + tail of today's run log for kb-weekly-digest
	@launchctl list | grep graphiti.kb-weekly-digest || echo "○ not loaded"
	@echo ""
	@echo "── last-status ──"
	@cat $(HOME_DIR)/.claude/graphiti/state/scheduled-tasks/kb-weekly-digest/last-status 2>/dev/null || echo "(never run)"
	@echo ""
	@echo "── today's run log (tail 30) ──"
	@tail -30 $(HOME_DIR)/.claude/graphiti/state/scheduled-tasks/kb-weekly-digest/$$(date -u +%F).run.log 2>/dev/null || echo "(no run log for today yet)"

digests-install: kb-daily-install kb-weekly-install ## Install both daily + weekly digest launchd agents
	@echo ""
	@echo "Both digests installed. Run once now to smoke-test:"
	@echo "  make kb-daily-run"
	@echo "  make kb-weekly-run"

digests-sync: ## Sync in-repo SKILL.md prompts → ~/.claude/scheduled-tasks/
	@mkdir -p $(HOME_DIR)/.claude/scheduled-tasks/kb-daily-digest
	@mkdir -p $(HOME_DIR)/.claude/scheduled-tasks/kb-weekly-digest
	@cp scheduled-tasks/kb-daily-digest/SKILL.md  $(HOME_DIR)/.claude/scheduled-tasks/kb-daily-digest/SKILL.md
	@cp scheduled-tasks/kb-weekly-digest/SKILL.md $(HOME_DIR)/.claude/scheduled-tasks/kb-weekly-digest/SKILL.md
	@echo "✓ digest SKILL prompts synced. Next scheduled run uses the new prompts."

scheduled-status: ## Show scheduled-task rollup log + per-task last-status
	@bash $(BIN_DIR)/scheduled_task_log.sh status

kb-cost-report: ## Summarise digest spend (today / 7d / 30d) and flag over-threshold weeks
	@source $(HOME_DIR)/.claude/graphiti/env.sh 2>/dev/null; \
		bash $(BIN_DIR)/kb_cost_report.sh

kb-metrics: ## DAYS=7 [FORMAT=text|json] read+write+effectiveness metrics for the KB
	@source $(HOME_DIR)/.claude/graphiti/env.sh 2>/dev/null; \
		DAYS=$${DAYS:-7} FORMAT=$${FORMAT:-text} \
		bash $(BIN_DIR)/kb_metrics.sh
