# Data lifecycle — when and how facts change

The KB is **bi-temporal** and **preservation-first**:

- A superseded fact gets `invalid_at` stamped; it is not rewritten.
- Invalidated facts are kept until you GC them.
- GC is always manual.

## How facts change

### 1. Harvest (every session)

The librarian pass keeps only facts a fresh session would act on, and merges
them into vault pages (add, update, delete or no-op per fact). Changed pages are
re-indexed. Then, scoped to the episodes just written:

1. **Tautology drop**: "session belongs to project"-style facts are deleted.
2. **Ephemera archive**: session narration is invalidated
   (`invalid_reason='ephemeral-narration'`).
3. **Auto-categorize**: decision, lesson, convention, adr and workaround facts
   get `category` and `pinned=true`; requirement facts get the category only.

### 2. Supersession by Graphiti

When `add_episode` finds a new fact that contradicts an existing one, Graphiti
stamps `invalid_at` on the old one.

### 3. Vault reconciliation

`vault_reindex.py` compares each file's sha256 with the one in its episode's
`source_description` (`vault:<rel>@<sha256>`).

- Unchanged: nothing happens.
- Changed: the new episode is added first, then the old one removed. Facts are
  never deleted or invalidated by this.
- Page deleted: its episode is removed, and facts with no other source are
  invalidated (`source-removed`).

Runs Mon-Fri 12:15 (`make vault-sweep-install`) or on demand
(`make kb-vault-sweep`). `make kb-reindex-vault CONFIRM=yes` is different: it
wipes the whole group and rebuilds from the vault, so facts that came only from
`add_memory`, PR reviews or repo seeding are lost, along with history. Back up
first.

`staleness_checker.py` is still in `setup/scripts/` but nothing calls it.

### 4. Weekly consolidator (launchd, Friday 13:07)

- **Pass 0, exact-name dedup**: entities sharing `(name, group_id)` merge into
  the one with the highest `usage_count`, then oldest.
- **Pass 1, near-duplicate merge**: vector neighbours with cosine ≥ 0.92; the
  task model confirms; the longer summary survives. At most 100 per run.
- **Pass 2, staleness sweep**: off unless `consolidator.py --stale`. The model
  sees only the fact text, so it can only guess.
- **Pass 2.5, noise sweep**: regex archive of session narration, with a guard
  for decision/lesson/fix language. Invalidates, never deletes. The model judge
  (`NOISE_JUDGE_MAX`, default 150) runs only with `--noise-only`
  (`make kb-noise-sweep`).
- **Pass 3, GC**: only with `--gc`; deletes facts invalidated more than 90 days
  ago.

It exits 1 if any model call failed. Counts are appended to
`~/.claude/graphiti/state/consolidator_report.log` (JSONL). The wrapper then
runs synthesis and regenerates briefings.

### 5. Synthesis

`kb_synthesize.py` writes project dossiers to
`~/.claude/graphiti/state/dossiers/<slug>.md`, refreshes the Project entity
summary, and rebuilds communities. On demand: `make kb-synthesize`.

### 6. PR review comments (Mon-Fri 10:07)

`pr_watcher.py` is meant to ingest new review comments as episodes so that
contradicted facts are superseded. See
[known issues](./FOLLOWUPS.md#known-issues).

## Manual cleanup commands

### `make kb-cleanup`

Dry-run unless `CONFIRM=yes`. Covers orphan entities, duplicate `session-<id>`
entities, facts invalidated more than `GC_DAYS` (default 180) ago, empty
communities and orphan episodes. With `COLD_FACTS=yes` it also archives active,
unpinned facts never retrieved and older than `COLD_AGE_DAYS` (default 60),
with `invalid_reason='cold-archived'`.

### `make kb-categorize`

Dry-run unless `CONFIRM=yes`. Tags existing facts with `category` and `pinned`
by regex. Run it before cold-archiving.

### `make kb-gc GC_DAYS=N`

Deletes facts invalidated more than N days ago (default 90), in all groups.

### `make kb-vault-prune`

Deletes `session-*` and orphan entities.

## When to run what

| Situation | Command |
|---|---|
| Briefing is outdated | `make briefings-refresh` |
| Duplicate entities | `make consolidator-run` |
| KB feels cluttered | `make kb-noise-sweep`, or `make kb-cleanup` then `CONFIRM=yes` |
| Protect timeless knowledge | `make kb-categorize CONFIRM=yes` |
| Archive old unread facts | `make kb-categorize CONFIRM=yes`, then `make kb-cleanup COLD_FACTS=yes CONFIRM=yes` |
| Disk usage is climbing | `make kb-gc GC_DAYS=90`, then `make kb-cleanup CONFIRM=yes` |
| Graph is corrupted | `make restore FILE=backups/<latest>.tar.gz` |
| Start over | `make nuke` (destroys everything), then `make install` |

## What should NEVER be auto-deleted

The [SCALABILITY.md](../setup/SCALABILITY.md) doctrine is: **dormant repos may still hold
valuable history**. Concretely:

- Never auto-GC `invalid_at`-stamped facts — they carry time-travel
  context.
- Never auto-delete entities with `usage_count = 0` — a cold entity
  might be the exact one you need six months from now.
- Never auto-prune `Episodic` nodes — they're provenance for every
  fact downstream.

Scheduled jobs do not GC. `make kb-gc` has no confirmation prompt.
