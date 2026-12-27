# Features

The KB is a local, bi-temporal knowledge graph of everything your Claude
Code sessions produce. It's installed once per developer, survives laptop
reboots, and compounds knowledge across every repo you touch.

## What gets captured

| Source | When | How |
|---|---|---|
| Session transcripts (`~/.claude/projects/*.jsonl`) | SessionEnd hook | `harvest_session.py` → `vault_harvester.py` writes vault pages, then indexes them |
| Force-terminated sessions | launchd Mon-Fri 08:29 | `harvest_pending.sh`: unprocessed, quiet ≥60 min, last 30 days, at most 20 per run |
| Transcript keyword index | SessionEnd, `harvest_pending.sh`, on each search | `transcript_index.py` (SQLite FTS5) |
| Repo skeletons (tech stack, ADRs, CODEOWNERS, README) | `make seed-repo REPO=...` | `repo_introspector.py`, straight into the graph |
| PR review comments | launchd Mon-Fri 10:07 | `pr_watcher.py` (see [known issues](./FOLLOWUPS.md#known-issues)) |
| Manual write | `add_memory` MCP tool | straight into the graph, not the vault |
| Historical sessions | `make backfill-parallel` | 10 workers by default |
| Teammate changes | `make kb-vault-sync` | git on the vault |

## Data quality features

### Harvest

- One model pass picks vault-worthy entries (repo, wiki, tool, person,
  decision, architecture, fallback) from turns sampled across the whole session
  (about 48k characters); a second merges new facts into existing pages.
- A failed model call or write leaves the session unprocessed for retry.
  "Nothing worth saving" marks it processed.
- Secrets are redacted (`redact.py`, pattern-based) before text reaches a model
  or the index. Knowledge-graph tool traffic (except `add_memory`) and system
  reminders are excluded.
- The SessionStart hook warns when a harvest failed.

### Freshness model (bi-temporal)

Facts carry `valid_at` and `invalid_at`. `search_memory_facts` returns only
valid facts; pass `invalid_at_after` or `invalid_at_before` to reach history.
See [DATA-LIFECYCLE.md](./DATA-LIFECYCLE.md).

### Synthesis

`kb_synthesize.py` (weekly after the consolidator, or `make kb-synthesize`)
builds:

- **Project dossiers** for recently active projects, refined from the previous
  dossier. The head is included in the SessionStart briefing.
- **Communities**: Graphiti community detection with a summary per cluster.

### Retrieval

- **SessionStart hook** prints the pre-computed briefing for the current repo.
  Briefings regenerate weekdays at 08:53, after SessionEnd, after the weekly
  consolidator, and on `make briefings-refresh`.
- **MCP tools**: `search_nodes`, `search_memory_facts`, `search_transcripts`,
  `add_memory`, `get_episodes`.
- `search_transcripts` is word-for-word keyword search over redacted
  transcripts in `~/.claude/graphiti/state/transcripts.db`. Rows are kept after
  Claude Code deletes the transcript.

### Usage tracking

An MCP server patch increments `usage_count` and `last_used_at` on results of
`search_nodes` and `search_memory_facts`. `make kb-hot` lists the most used.

## Team features

- **Vault sync** (default): `make kb-vault-sync` pulls and pushes the vault repo,
  then reconciles the local graph with it (additive sweep, no wipe).
- **Cypher export/import** (legacy): `make kb-share-push` / `kb-share-pull`.

See [TEAM-SHARING.md](./TEAM-SHARING.md).

## Maintenance

| Target | What it does |
|---|---|
| `make doctor` | Prereq check |
| `make verify` | Pipeline check including live model calls |
| `make progress` / `progress-watch` | Backfill progress |
| `make kb-cleanup` | Dry-run report of orphan entities, duplicate sessions, empty communities, orphan episodes, old invalidated facts |
| `make kb-cleanup CONFIRM=yes` | Delete them |
| `make consolidator-run` | Entity dedup, noise archive, synthesis, briefings |
| `make kb-noise-sweep` | Regex and model-judged noise archive only |
| `make kb-gc GC_DAYS=N` | Delete facts invalidated more than N days ago |
| `make backup` / `make restore FILE=...` | Neo4j volume tarball |
| `make harvest-pending-run` | `DRY_RUN=1` previews, `HARVEST_LIMIT=N` caps, `DAYS_BACK=N` widens |
| `make digests-install` | Schedule daily and weekly digests |
| `make kb-cost-report` | Digest spend |
| `make kb-metrics` | Read, write and utilization metrics; `FORMAT=json` |

Performance and tuning: [PERFORMANCE.md](./PERFORMANCE.md).
