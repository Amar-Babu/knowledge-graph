# Performance — what scales, what doesn't, what to tune

Historical observations from one Apple Silicon laptop (16 GB, Docker),
measured with Opus-class extraction and the old transcript-chunk
pipeline. They have not been re-measured for the current vault pipeline, the
CLI-based model client or local embeddings.

## Ingestion

A harvest makes an intent call, a topic call, one librarian call, one merge call
per existing page it updates, then Graphiti `add_episode` per changed page.
Usage and time scale with the number of pages touched.

Each call starts a `claude -p` process. Use `setup/tests/bench_models.py` to
compare models.

## Neo4j query performance

| Query type | Latency | Index used |
|---|---|---|
| `search_memory_facts` (hybrid: vector + fulltext) | 50-150 ms | `edge_fact_embedding` + `edge_name_and_fact` |
| `search_nodes` (hybrid) | 50-150 ms | `entity_name_embedding` + `node_name_and_summary` |
| Briefing Cypher (CONTAINS-based) | 20-100 ms/query | Range index on group_id + created_at |
| Consolidator kNN pass (2000 entities) | ~30 s total | `entity_name_embedding` kNN per node |
| Staleness sweep (opt-in `--stale`) | model-bound | one call per sampled fact |

**Vector index note**: Neo4j's HNSW vector index handles 10k–100k
vectors without tuning. Above 1M you'll want to configure `m` and
`ef_construction` (not required at current scale).

## Memory and disk scaling

| Scale point | Behavior |
|---|---|
| ≤10k entities | 2 GB heap is plenty |
| 10k–100k entities | Bump heap to 4 GB (edit `_install-neo4j` in Makefile, restart) |
| ≥100k entities | Consider Neo4j Enterprise for multi-DB separation by group_id |
| ≥1M facts | Vector-index tuning (`indexConfig.m`, `ef_construction`), plus consolidator frequency up to daily |

## Tuning knobs (in `~/.claude/graphiti/env.sh`)

### Ingestion and consolidation

| Knob | Default | Effect |
|---|---|---|
| `MODEL_NAME` | `haiku` | Graphiti extraction |
| `SMALL_MODEL_NAME` | `haiku` | Graphiti resolve/dedup calls |
| `TASK_MODEL_NAME` | `haiku` | Intent, topics, librarian, merge, consolidation, synthesis |
| `SEMAPHORE_LIMIT` | 5 | Concurrent model work; lower on 429s |
| `EMBEDDING_MODEL` | `mixedbread-ai/mxbai-embed-large-v1` | **Do not change without full rebuild** |
| `EMBEDDING_DIMENSIONS` | 1024 | **Do not change without full rebuild** |

`MAX_EPISODES_PER_SESSION` and `CHUNK_SAMPLING` are still exported by `env.sh`
but no code reads them.

### Scheduled digest guardrails (launchd kb-daily / kb-weekly)

| Knob | Default | Effect |
|---|---|---|
| `DIGEST_MODEL` | `haiku` | Model for `claude -p` digest runs; `sonnet` or `opus` for deeper synthesis at higher usage |
| `DIGEST_MAX_USD` | `0.75` | Cap on the API-equivalent cost of a run via `claude -p --max-budget-usd`. Run aborts mid-conversation when exceeded (status `budget_exceeded` in rollup log) |
| `DIGEST_MAX_SECONDS` | `900` (15 min) | Wall-clock watchdog. Wrapper SIGKILLs claude past this (status `timeout`) |
| `DIGEST_WEEKLY_ALERT_USD` | `5.00` | `make kb-cost-report` flags if the past-7-day API-equivalent total crosses this. Not a hard cap, just a warning |

Digest runs draw on your subscription usage. The dollar figures in the rollup
log are the API-equivalent cost the CLI reports, not a charge.

See [SCHEDULED-TASKS.md](./SCHEDULED-TASKS.md#configuration--budget-and-runtime-knobs)
for per-run overrides and sanity-testing the cap.

Parallel backfill:
```bash
make backfill-parallel WORKERS=10    # default
make backfill-parallel WORKERS=5     # conservative for rate-limited endpoints
```

## What's slow and why

- **Model calls** dominate harvesting; `add_episode` makes several per page.
- **Vault rebuild** re-extracts every page (`SEMAPHORE_LIMIT` at a time).
- **Briefing CONTAINS queries** substring-match `fact` text.

## What's fast and why

- **SessionStart hook** — reads pre-computed briefings from disk.
- **Vector-index queries** — HNSW gives ~50 ms for top-k even at 10k
  entities.
- **Range-indexed time-travel** — `invalid_at`, `valid_at`, `created_at`
  all indexed; "facts as of date X" resolves in <100 ms.

## When to scale out

Today everything runs on one laptop + Docker. The hard ceiling is
Neo4j heap and your subscription rate limit, not graph size. Rough migration path
when you outgrow it:

1. **Dedicated Neo4j host** — move container to a remote VM, point
   `NEO4J_URI` at it. No schema change.
2. **Separate group_ids per project** — currently one global group;
   can shard later if retrieval gets slow.
3. **Neo4j Enterprise** — unlocks multi-DB per group_id, online backup,
   fabric queries.

None of these are needed at current scale.
