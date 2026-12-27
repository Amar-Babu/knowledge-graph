# Scalability — design, limits, guardrails

## Growth model

A harvest writes or merges a few vault pages and re-indexes the changed ones,
so the graph grows with new knowledge rather than with transcript length.

## Guardrails in place

### 1. Bounded per-session ingest

The librarian reads at most about 48k characters of turns, sampled across the
whole session (`kb_common.sample_turns`).

### 2. Freshness

Vault page merge, Graphiti fact invalidation, vault sweep, PR-review ingest and
the weekly consolidator. See [MAINTAIN.md](./MAINTAIN.md).

### 3. Entity dedup

`consolidator.py` first merges exact-name duplicates, then uses Neo4j **VECTOR
INDEX** kNN over the 2000 newest entities. Cosine similarity ≥ 0.92 plus a
YES/NO verdict from `TASK_MODEL_NAME` decides a merge, capped at
`MERGE_LIMIT = 100` per run.

### 4. Garbage collection — MANUAL ONLY by default

Invalidated facts (`invalid_at IS NOT NULL`) are **never** auto-deleted.
They retain historical / time-travel value:

- Dormant repos with no recent changes still have accumulated knowledge
- "What was true on Jan 1?" queries need the superseded facts
- Some invalidations are mistakes; they can be reversed

Users can manually GC if they have a specific disk-pressure reason:

```bash
# Purge invalidated facts older than 60 days (default: 90)
make kb-gc GC_DAYS=60
```

The weekly consolidator only **marks** facts via `invalid_at`.

### 5. Usage tracking

The MCP `search_nodes` and `search_memory_facts` handlers increment
`usage_count` and stamp `last_used_at` on what they return (the SessionStart
hook does not). Unused and old facts are the cold-archive candidates
(`make kb-cold-facts`, `make kb-cleanup COLD_FACTS=yes CONFIRM=yes`; pinned
facts are exempt, see `make kb-categorize`). Hot entities: `make kb-hot`.

## Neo4j vector indexes

Created by `make kb-index-install` (idempotent):

```
entity_name_embedding    (1024-d, cosine, Entity.name_embedding)
edge_fact_embedding      (1024-d, cosine, RELATES_TO.fact_embedding)
```

These turn similarity queries from O(N²) Cypher into native ANN lookups.
Critical as entity count grows past ~1,000.

## Staleness sweep (opt-in)

`consolidator.py --stale` asks the model about a sample of old, unused facts:

```
sample_n = clamp(total_active_facts / 20, min=50, max=500)
```

It sees only the fact text, so it is off by default.

## Weekly backups

```bash
make backup              # manual
make backup-install      # launchd: Wednesday 11:23
make backup-status
```

Backups go to `~/Repositories/knowledge-graph/backups/`; all are kept unless
`KB_BACKUP_KEEP=N` is set. The scheduled job tars the live Neo4j volume through a
read-only mount; stop Neo4j first if you need a guaranteed-consistent copy.

## Usage / popularity queries

```bash
make kb-hot N=30         # top 30 most-retrieved entities
make kb-cold             # never-retrieved + >30d old (archive candidates)
make kb-stats            # summary: hot, cold, recently-updated counts
```

## When to worry

| Signal | What it means | Fix |
|---|---|---|
| Backfill rate collapses | Subscription rate limit | Check your usage; fewer `WORKERS` |
| Neo4j volume grows too large | Invalidated facts accumulating | `make kb-gc GC_DAYS=N` |
| `SHOW INDEXES` missing vector indexes | Indexes dropped/not created | `make kb-index-install` |
| Consolidator report shows merged=0 over multiple weeks | Entity names too varied | Review the vault page slugs |
| `kb-cold` count > 50% of total entities | Extraction too granular | Tighten the librarian prompt in `vault_harvester.py` |

## Tuning knobs

| Variable | Default | In | Effect |
|---|---|---|---|
| `SEMAPHORE_LIMIT` | 5 | `env.sh` | Concurrency (parallel backfill forces 1) |
| `WORKERS` | 10 | `make backfill-parallel WORKERS=N` | Parallel harvesters |
| `SIM_THRESHOLD` | 0.92 | `consolidator.py` | Lower → more aggressive merges |
| `MERGE_LIMIT` | 100 | `consolidator.py` | Max merges per run |
| `STALE_SAMPLE_MAX` | 500 | `consolidator.py` | Max facts checked per `--stale` run |
| `GC_KEEP_DAYS` | 90 | `consolidator.py` | Age cutoff for `--gc` |

All safe to edit in-place; take effect on next run.
