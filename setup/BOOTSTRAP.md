# BOOTSTRAP — Claude-facing install runbook

You (Claude) are being asked to set up this KB on a teammate's machine.
Follow this runbook exactly. All commands are macOS / zsh.

## Step 0 — confirm machine readiness

Run from this `setup/` directory:

```bash
make doctor
```

If anything shows ✗, help the user install that prerequisite before
proceeding. **Do not continue until `make doctor` is all ✓.**

Typical fixes:

| Missing | Install command |
|---|---|
| `docker` | Guide user to https://www.docker.com/products/docker-desktop/ — Docker Desktop for Mac |
| `uv` | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| `gh` | `brew install gh && gh auth login` |
| `jq` | `brew install jq` |
| Claude login missing | User runs `claude` and logs in with their subscription; verify with `claude auth status` |
| `~/.claude/` missing | User must run Claude Code CLI at least once to create config dir |
| `claude` CLI not found | User installs Claude Code per Anthropic docs; verify with `claude --version` |

Once all green, proceed to Step 1.

## Step 1 — install the whole stack

The clone should be at `~/Repositories/knowledge-graph` (some wrapper scripts
hardcode that path).

`make install` creates `~/.claude/graphiti/env.sh` from `scripts/env.sh` only when
it is missing; an existing one is never updated.

```bash
make install
```

Set `KB_VAULT_PATH` in `~/.claude/graphiti/env.sh` (the default is
`~/Documents/Obsidian Vault/Knowledge-Base`), then create the vault. Harvesting fails without it:

```bash
make kb-vault-init
```

`make install` runs, in order:

1. `_install-neo4j` — `neo4j:5-community` on Docker network `graphiti-net`,
   ports 7474 + 7687, volume `neo4j_data`, APOC.
2. `_install-neodash` — `neo4jlabs/neodash` on 5005.
3. `_install-graphiti` — clone or `git pull` of `getzep/graphiti`.
4. `_install-scripts` — copies the scripts to `~/.claude/graphiti/bin/`, config
   templates into the MCP server, and `env.sh` if missing.
5. `_install-deps` — `uv sync`.
6. `_install-patches` — patches the MCP server and graphiti-core (see
   `patches/README.md`).
7. `_install-launchd` — renders the plists into `~/Library/LaunchAgents/`
   (not loaded until Step 3).
8. `_install-hooks` — merges `templates/settings.hooks.json` into
   `~/.claude/settings.json` (SessionStart, SessionEnd, UserPromptSubmit, Stop,
   PostToolUse); existing hooks are preserved.
9. `mcp-register` — registers `graphiti-kb` at user scope.
10. `kb-index-install` — vector indexes.

It ends by running `make verify`.

## Step 2 — verify install

```bash
make verify
```

Expected:

```
→ Neo4j reachable       ✓ http://localhost:7474
→ NeoDash reachable     ✓ http://localhost:5005
→ graphiti-kb MCP       ✓ Connected
→ Hooks                 ✓ SessionStart + SessionEnd configured
→ Graphiti schema       ✓ indices present (N)
→ Models reachable      (verify-models output)
```

All checks must pass. If any ✗, see `DEBUG.md`.

## Step 3 — enable the scheduled jobs

Confirm with the user before loading each launchd agent; most of them consume
LLM tokens on their own schedule.

```bash
# Weekly backup of Neo4j volume (Wednesday 11:23 local)
make backup-install

# Weekly entity merge + noise archive, then synthesis (Friday 13:07 local)
make consolidator-install

# Mon-Fri 08:29 — harvest sessions that never fired SessionEnd
make harvest-pending-install

# Mon-Fri 12:15 — reconcile the graph with the vault
make vault-sweep-install

# Sunday 23:42 — metrics snapshot
make kb-metrics-snapshot-install

# Mon-Fri 08:53 — refresh per-project briefings used by SessionStart
make briefings-install

# Mon-Fri 10:07 — PR-review watcher (requires gh auth)
make pr-watcher-install

# Daily + weekly KB digests written into ~/Documents/Obsidian Vault/
# (Mon-Fri 09:03 + Mon 09:07; Haiku; $0.75 API-equivalent cap per run)
make digests-install
```

Check with `make backup-status`, `make consolidator-status`,
`make pr-watcher-status`, `make harvest-pending-status`,
`make briefings-status`, `make kb-daily-status`, `make kb-weekly-status`.

## Step 4 — seed repo skeletons (RECOMMENDED before heavy use)

```bash
# Introspects all repos under ~/Repositories/ and creates Project /
# Technology / RelatedRepo / ADR / Person skeleton entities in the graph.
make seed-all
```

You (Claude) can also seed individual repos:

```bash
make seed-repo REPO=~/Repositories/somerepo
```

Skip this if the user hasn't got repositories under `~/Repositories/`;
sessions will still work but lose the skeleton-level linking.

## Step 5 — backfill historical sessions (OPTIONAL, long-running)

This ingests every transcript under `~/.claude/projects/`. It makes several
model calls per session against your usage limit and can run for hours.

```bash
# Parallel 10-worker backfill. Survives laptop sleep (resumes on wake).
# Bookmark: ~/.claude/graphiti/state/processed.txt (flock-guarded).
make backfill-parallel WORKERS=10
```

Monitor in another terminal:

```bash
make progress-watch
```

To stop:

```bash
make backfill-stop
```

To retry previously-failed sessions (e.g. after a usage limit resets):

```bash
make backfill-reset
make backfill-parallel WORKERS=10
```

**Don't start the backfill without the user's explicit confirmation** —
it can use up your usage limit.

## Step 6 — smoke-test in this Claude session

After `make verify` is ✓, test that the MCP is actually retrieving:

1. Ensure you have access to `mcp__graphiti-kb__search_nodes`,
   `mcp__graphiti-kb__search_memory_facts` and
   `mcp__graphiti-kb__search_transcripts` in this session.
2. Call `search_nodes` with query = the user's canonical project name
   (e.g. the name of the repo they're standing in).
3. If it returns nodes, the pipeline is live. Tell the user.
4. If it returns empty (graph is fresh, nothing backfilled yet), that's
   expected — the graph needs session data to search.

## Step 7 — how they use it day-to-day

Tell the user:

- **Start any new Claude Code session in any repo** → the SessionStart hook
  injects a curated KB briefing automatically.
- **Finish a session** → the SessionEnd hook harvests the transcript into
  the graph in the background (non-blocking).
- **Ask me anything** like *"tell me everything you know about X"* or
  *"what do we know about the auth service"* — I'll route through the
  `mcp__graphiti-kb__*` tools.
- **Monitor**: `make -C ~/Repositories/knowledge-graph/setup progress-watch`
- **Explore**: http://localhost:7474 (Neo4j Browser, `neo4j` / `graphiti-local-pw`)
- **Dashboards**: http://localhost:5005 (NeoDash — use `bolt` protocol,
  host `localhost`, port `7687`)

## Troubleshooting during install

| Symptom | Fix |
|---|---|
| Neo4j container exits with OOM | Increase `NEO4J_server_memory_heap_max__size` in the Neo4j `docker run` (see `Makefile` → `_install-neo4j`) |
| First harvest is slow | The embedding model (about 0.6 GB) downloads on first use |
| `uv sync` fails with SSL errors | `uv python pin 3.10 && uv sync --reinstall` |
| `claude mcp add` fails with "not authenticated" | Ensure Claude Code itself is logged in (`claude /login`) |
| NeoDash WebSocket connect fails | Browser-side connection — use `bolt` protocol, host `localhost` (NOT the container name), port 7687 |
| Login rejected or usage limit reached | `claude auth status`; log in again or wait for the limit to reset, then restart a running backfill |

## What NOT to do

- Don't edit files directly in `~/.claude/graphiti/bin/` — edit in
  `setup/scripts/` and re-run `make _install-scripts` so the repo stays
  the source of truth.
- Don't commit `backups/`, `exports/` or vault content; they hold session data.
- Don't run `make nuke` unless explicitly asked — it destroys all KB data.
- Don't spawn parallel backfills while another is running — they'll race
  on the shared `processed.txt`. Use `make backfill-stop` first.

## When done

Tell the user:

> ✓ KB installed. (List the launchd agents you actually loaded.)
> Open a new Claude Code session in any repo to see the SessionStart briefing.
> Monitor with `make -C ~/Repositories/knowledge-graph/setup progress-watch`.
> Full docs in `setup/README.md`.
