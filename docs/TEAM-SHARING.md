# Team sharing — exchange KBs with teammates

## Vault-based sync (default, recommended)

The KB is built on an **Obsidian vault of markdown files as ground
truth**; Graphiti is a rebuildable index/cache over those files (see
[DATA-MODEL.md](./DATA-MODEL.md) and [DATA-LIFECYCLE.md](./DATA-LIFECYCLE.md)).
That inversion makes team sync trivial: the vault is the shared
artifact, and git handles merge/conflict resolution the same way it
does for any other text files. Each machine indexes the merged vault into
its own Neo4j graph, so there's no cross-machine graph merge to get right.

Commit your vault changes first; neither the harvester nor the target commits
for you.

```bash
cd ~/Repositories/knowledge-graph/setup
make kb-vault-sync
```

This runs, in order:

1. `git -C $KB_VAULT_PATH pull --rebase` — pull teammates' changes.
2. `git -C $KB_VAULT_PATH push` — push your own vault edits.
3. `make kb-vault-sweep` — reconcile the local graph with the (now-merged)
   vault files.

The sweep does not wipe the graph, so facts that did not come from a vault page
(`add_memory` writes, PR reviews, repo seeds) stay. Only
`make kb-reindex-vault CONFIRM=yes` drops them.

**Markdown merge conflicts are normal git conflicts.** If you and a
teammate both edited `repo/my-service.md`, `git pull --rebase`
will stop with a standard conflict marker in that file — resolve it by
hand exactly as you would any merge conflict in code, `git rebase
--continue`, then re-run `make kb-vault-sync`. There is no LLM-judged
consolidation step in this path; the file is the single source of
truth and humans arbitrate disagreements directly in it.

### First-time setup

```bash
make kb-vault-init             # scaffold $KB_VAULT_PATH + git init (idempotent)
make kb-vault-seed              # GROUP=<name> one-time: populate vault from the existing graph
make kb-reindex-vault CONFIRM=yes  # build the graph from the curated vault
```

### Other vault targets

| Target | What it does |
|---|---|
| `make kb-vault-sweep` | Reconcile the graph against the vault (content-hash diff) without a full wipe — additive/reconciling only, no confirmation needed. Also runs on a schedule (`make vault-sweep-install`, Mon-Fri 12:15 local). |
| `make kb-reindex-vault CONFIRM=yes` | Wipe the local group and rebuild fully from vault files. Destructive to the *graph* (never to the vault files) — requires `CONFIRM=yes`. |
| `make doctor` | Now also checks `$KB_VAULT_PATH` exists and is a git repo. |

## Legacy: Cypher-based sharing

The workflows below (`kb-share-export` / `kb-share-import` /
`kb-share-merge` / `kb-push` / `kb-pull`) predate the vault-based flow
above and are kept functional but **superseded** — prefer
`make kb-vault-sync` for anything new. They remain useful if you need a
one-off scoped export (e.g. `PROJECT=`) outside the vault.

Each teammate runs their own local KB. Sharing is done by exporting a Cypher
file, transporting it to a target (local path, S3), and importing it.

> **The import does not currently isolate or attribute teammate data.** Exports
> keep their original `group_id`, the contributor stamp is never appended, and
> `group_id` / `GROUP=` is applied only to items that have none. Teammate data
> therefore lands in `claude_sessions_main` next to yours. Run `make backup`
> before importing.

Every operation has a `make` target. If a Claude Code session is open in
this repo, the `kb-team-merge` skill automates the full flow.

## Prerequisites

- Both teammates have the KB installed (`make install` completed).
- Transport target accessible to both.
- Both teammates agree on the embedding model (default is already
  consistent: `mixedbread-ai/mxbai-embed-large-v1` @ 1024-d).
## Workflow A — whole-graph share

### Sender

```bash
cd ~/Repositories/knowledge-graph/setup

# 1. Export + push in one shot
make kb-share-push \
  FILE=../shared/$(whoami)-$(date +%Y%m%d).cypher \
  TARGET=s3://team-kb/$(whoami)-$(date +%Y%m%d).cypher

# or, step by step:
make kb-share-export FILE=../shared/my.cypher
make kb-push FILE=../shared/my.cypher TARGET=s3://team-kb/my.cypher
```

The export header records your git email. Target can be:

- `/Volumes/shared-vol/path/kb.cypher` (any local-mounted filesystem — NFS, Dropbox, Google Drive, etc)
- `s3://bucket/key/kb.cypher` (needs `aws` CLI + configured creds)

### Receiver

```bash
cd ~/Repositories/knowledge-graph/setup

# One-shot: pull, import, consolidate
make kb-share-pull TARGET=s3://team-kb/alice-20260423.cypher

# or, step by step:
make kb-pull TARGET=s3://team-kb/alice-20260423.cypher OUT=../shared/alice.cypher
make kb-share-import FILE=../shared/alice.cypher
make consolidator-run                              # collapse near-duplicates
```

The consolidator merges same-named entities within your configured `group_id`,
so both sets of facts attach to one node.

## Workflow B — project-scoped share

When you only want to share one project's subgraph:

```bash
# Sender
make kb-share-push \
  FILE=../shared/proj-my-service.cypher \
  TARGET=s3://team-kb/proj-my-service.cypher \
  PROJECT=my-service

# Receiver (same as above)
make kb-share-pull TARGET=s3://team-kb/proj-my-service.cypher
```

## Workflow C — merging multiple teammates

When you collect exports from N teammates into one combined import:

```bash
# Pull each teammate's export into ../shared/
make kb-pull TARGET=s3://team-kb/alice.cypher OUT=../shared/alice.cypher
make kb-pull TARGET=s3://team-kb/bob.cypher   OUT=../shared/bob.cypher
make kb-pull TARGET=s3://team-kb/carol.cypher OUT=../shared/carol.cypher

# Merge: concatenate with per-file banners, skip repeated-UUID lines
make kb-share-merge GLOB='../shared/*.cypher' OUT=../shared/team-merged.cypher

# Import the merged file
make kb-share-import FILE=../shared/team-merged.cypher

# Collapse semantic duplicates across contributors
make consolidator-run
```

## Verification

After import, `make status` shows the new counts.

## Rolling back an import

There is no scoped undo, because imported data is not separated by group.
Restore the backup taken before the import:

```bash
make restore FILE=backups/neo4j-YYYYMMDD-HHMM.tar.gz
```

## Transport reference

`make kb-push` / `kb-pull` support two schemes today:

| Target prefix | Tool used | Requires |
|---|---|---|
| `s3://bucket/key` | `aws s3 cp` | `awscli` installed + `aws configure` or `AWS_PROFILE` set |
| Local path (`/...`, `~/...`, `./...`) | `cp` | No deps; auto-creates parent dirs |

Want SSH/rsync/generic HTTP? Add a case to
`setup/scripts/kb_transport.sh` — the detection switch is `scheme_of`
and new branches are ~5 lines each.

## Privacy and safety

Before pushing an export:

1. **Check for secrets.** `head -200 <file>.cypher` — scan for anything
   token-shaped or password-shaped. The exporter does not scrub these.
   (Harvested transcripts are redacted by pattern, which is not a guarantee.)
2. **Check the scope.** If you used `--project X`, confirm the export
   is actually scoped (the prelude comment names the project).
3. **Use `s3://` with bucket policy** restricting access to your team.
   Local `/Volumes/` only if the volume is team-private.

The `kb-team-merge` skill also prompts Claude to run these checks
interactively before transport.

## Common pitfalls

| Symptom | Cause | Fix |
|---|---|---|
| Import succeeded but briefings unchanged | Consolidator wasn't run | `make consolidator-run` |
| Vector queries return empty on shared facts | Embedding dimension mismatch between teammates | Confirm `EMBEDDING_DIMENSIONS=1024` on both ends |
| Duplicates not collapsing | Threshold too tight | Edit `SIM_THRESHOLD` in `consolidator.py` (default 0.92, try 0.88) |
| `aws s3 cp` fails with AccessDenied | Creds not configured | `aws configure` or set `AWS_PROFILE` |
| Exports >100 MB | Likely whole-graph export | Prefer `PROJECT=` scoping |
