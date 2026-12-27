# Maintain: import / export / refresh / rebuild / model switch

## Change models (sticky)

All models live in **one file**:

```bash
$EDITOR ~/.claude/graphiti/env.sh
```

- `MODEL_NAME` — Graphiti extraction (`haiku`)
- `SMALL_MODEL_NAME` — Graphiti sub-calls (`haiku`)
- `TASK_MODEL_NAME` — our scripts (`haiku`)
- `EMBEDDING_MODEL` — local embedding model (`mixedbread-ai/mxbai-embed-large-v1`)
- `EMBEDDING_DIMENSIONS` — `1024`

`setup/scripts/env.sh` is the repo copy. `make _install-scripts` copies it to
`~/.claude/graphiti/env.sh` only when that file is missing, so carry later repo
changes over by hand.

Hooks, wrappers and the MCP server re-source `env.sh` on each run. A running
backfill does not: `make backfill-stop` and start it again.

### ⚠ Changing the embedding model requires a full rebuild

Existing vectors are tied to the embedder's dimensionality:

```bash
make nuke                            # destroys Neo4j volumes + processed state
$EDITOR ~/.claude/graphiti/env.sh    # change EMBEDDING_MODEL and DIMENSIONS
make install
make kb-reindex-vault CONFIRM=yes    # rebuild from the vault
```

`config-local.yaml` and `kb_index_install.sh` state 1024 as well; update them too
if the dimension changes. LLM model changes need no rebuild.

## Progress monitoring during backfill

```bash
make progress        # one-shot: ASCII bar, %, elapsed, ETA, graph counts
make progress-watch  # auto-refresh every 15s
make logs-tail       # raw backfill log (filtered)
```



## Scheduled digests

After editing `scheduled-tasks/*/SKILL.md`, run `make digests-sync`; the
installed copy takes precedence over the repo file.

## Where the data is

1. **Vault** (`KB_VAULT_PATH`) — the ground truth, markdown pages.
2. **Neo4j DB** — Docker volume `neo4j_data`, a rebuildable index over the vault
   plus facts written directly (`add_memory`, repo introspection, PR reviews),
   which a vault rebuild does not restore.
3. **State** — `~/.claude/graphiti/state/` (processed list, logs, briefings).
   `transcripts.db` there is the only copy of transcripts Claude Code has
   already deleted.

Vault-derived episodes are named `vault:<path>` with source
`vault:<path>@<sha256>`.

## Refresh / re-ingest

### Re-ingest one session

```bash
# Forces reprocessing even if it's in processed.txt
source ~/.claude/graphiti/env.sh
cd ~/.claude/graphiti/graphiti/mcp_server
uv run python ~/.claude/graphiti/bin/harvest_session.py \
  <path-to-session.jsonl> --force
```

### Re-ingest recent days only

```bash
make backfill-recent DAYS=7
# or:
~/.claude/graphiti/bin/backfill_all.sh --recent 7
```

### Re-ingest everything from scratch (after a `make nuke`)

```bash
# Single worker:
make backfill

# Parallel (recommended for full rebuild, 10× faster):
make backfill-parallel WORKERS=10
```

### Retry failed sessions

A session is marked processed only when harvesting succeeds or finds nothing
worth saving. Failed ones are retried by `make harvest-pending-run` (last 30
days by default, 20 per run) or the next backfill. `make backfill-reset`
re-evaluates everything.

### Stop an in-flight backfill

```bash
make backfill-stop
```

Kills the supervisor, the xargs dispatcher, and all harvester workers.
Safe to run — processed.txt is append-only with flock, so partially-done
work is preserved.

## Freshness / anti-staleness

### 1. Vault merge (every harvest)

The librarian pass merges new facts into the page: add, update or remove a
bullet. Only the changed page is re-indexed, and Graphiti's fact resolution
stamps `invalid_at` on facts the new episode contradicts.

### 2. Vault sweep (Mon-Fri 12:15, or `make kb-vault-sweep`)

Re-indexes files whose content hash changed and removes episodes whose file was
deleted. The new episode is added before the old one is removed. Facts are
invalidated (`source-removed`) only when a page is deleted, and never
hard-deleted. `make kb-vault-prune` (manual) deletes `session-*` and orphan
entities. `make vault-sweep-install` loads the schedule.

`make kb-reindex-vault CONFIRM=yes` wipes the whole group and rebuilds it from
the vault. `make kb-vault-sync` pulls and pushes the vault repo, then runs
the sweep; it does not wipe.

### 3. PR-review corrections (Mon-Fri 10:07)

`pr_watcher.py` looks for PR URLs in entity summaries and ingests new review
comments as episodes, so that fact resolution can supersede contradicted facts.

```bash
make pr-watcher-install
make pr-watcher-uninstall
make pr-watcher-status
```

### 4. Weekly consolidation (Friday 13:07)

`consolidator-wrapper.sh` runs `consolidator.py`, then `kb_synthesize.py` and a
briefing refresh; the last two run even if the consolidator fails, and the
wrapper exits with the consolidator's status. The consolidator:

- merges exact-name duplicate entities
- merges near-duplicates (cosine ≥ 0.92, confirmed by `TASK_MODEL_NAME`)
- archives ephemeral-narration facts by regex (sets `invalid_at`)

The LLM staleness sweep runs only with `--stale`. The LLM noise judge runs only
with `--noise-only` (`make kb-noise-sweep`). It exits 1 if any LLM call failed.
Garbage collection is manual (`make kb-gc`).

```bash
make consolidator-run     # one-off manual run
make consolidator-status
```

## Audit the KB

```bash
make kb-audit-project PROJECT=my-service
make kb-audit-recent               # facts touched by last 7 days' sessions
make kb-stale-report               # facts >90 days with no recent confirmation
```

## Repo introspection (skeleton seed)

Before full session backfill, run the introspector on each repo to create
the Project/Technology/RelatedRepo/ADR skeleton nodes. Session facts then
layer on top of them (instant linking).

```bash
make seed-repo REPO=~/Repositories/my-service
make seed-all                       # walk ~/Repositories/* and seed each
```

What it extracts:

| From | Creates |
|---|---|
| `go.mod` / `package.json` / `requirements.txt` / `pyproject.toml` | Technology + RelatedRepo |
| `docs/adr/*.md` / `docs/decisions/*.md` | ADR entities |
| `CODEOWNERS` | Person-ownership edges |
| `README.md` (first 500 lines) | Project summary |
| `git log --format=%an` top 10 | People entities |
| `Chart.yaml` / `values.yaml` (if Helm) | Deployment topology hints |

### Keep running automatically

You don't need to — the SessionEnd hook ingests every new session
automatically, and `harvest_pending.sh` catches missed ones. Backfill is only for (a) first install and (b) catching up
if the hook was disabled for a while.

## Export

### Export the entire graph to Cypher (portable across Neo4j instances)

```bash
make export-cypher                      # writes ~/Repositories/knowledge-graph/exports/graph-YYYYMMDD-HHMM.cypher
```

### Export a single project's subgraph

Use `make kb-share-export FILE=shared/x.cypher PROJECT=my-service`
(matches facts whose text mentions the name). `make export-project` filters on a
`proj-<name>` group that the harvester no longer writes.

### Export as JSON (for further processing)

```bash
make export-json                        # apoc.export.json.all
```

### Export a schema diagram (Arrows.app format)

```bash
# 1. Open http://localhost:7474 in browser
# 2. Run: CALL db.schema.visualization()
# 3. Click the diagram → "Arrows.app format"
# 4. Paste into https://arrows.app to share
```

## Import

### Import from a Cypher dump

```bash
make import-cypher FILE=~/Repositories/knowledge-graph/exports/graph-20260420.cypher
```

### Import from a teammate's export

The dump keeps UUIDs and `group_id`, so it lands in the same group as your own
data. Back up first (`make backup`), and do not import the same file twice.

## Share a project's learnings with the team

The default flow is the vault: it is a git repo, so teammates share it with
`make kb-vault-sync`. For Cypher exchange see the `kb-team-merge` skill.

## Forget something

### Delete a single fact (edge)

```cypher
MATCH ()-[r:RELATES_TO]->()
WHERE r.fact CONTAINS 'sensitive thing'
DELETE r;
```

### Remove a page

Delete or edit the vault file, then `make kb-vault-sweep`. Otherwise a rebuild
brings the content back.

### Nuke everything (start over)

```bash
make nuke
```

## Backup

Because Neo4j data is a Docker volume:

```bash
make backup       # tars the volume to ~/Repositories/knowledge-graph/backups/neo4j-YYYYMMDD-HHMM.tar.gz
make restore FILE=backups/neo4j-YYYYMMDD-HHMM.tar.gz
make backup-install   # weekly, Wednesday 11:23
```

Weekly backups are all kept unless `KB_BACKUP_KEEP=N` is set (for example in
`env.sh`). Manually:

```bash
docker run --rm \
  -v neo4j_data:/data \
  -v ~/Repositories/knowledge-graph/backups:/backup \
  alpine tar -czf /backup/neo4j-$(date +%Y%m%d).tar.gz -C /data .
```

## Upgrade Graphiti

```bash
cd ~/.claude/graphiti/graphiti
git checkout -- mcp_server/src   # discard applied patches
git pull --ff-only
cd mcp_server && uv sync
cd ~/Repositories/knowledge-graph/setup
make _install-scripts _install-patches verify
```

## Upgrade Neo4j

```bash
make _install-neo4j   # pulls the image and recreates the container on the same volume
# (make restart only stops and starts the existing container)
```
