# Claude Code Cumulative-Intelligence KB

A local, durable, bi-temporal knowledge graph of every Claude Code session,
so decisions, preferences, ADRs, lessons, and file-level activity compound
across sessions instead of being re-discovered every time.

## 🔗 Quick links

| What | Where |
|---|---|
| **Graph explorer (Cypher + visual)** | http://localhost:7474 — user `neo4j`, password `graphiti-local-pw` |
| **Graph dashboards (NeoDash)** | http://localhost:5005 — **use `bolt` protocol, host `localhost`**, port 7687 |
| **Live progress bar** | `make -C ~/Repositories/knowledge-graph/setup progress-watch` (run from another terminal) |
| **Sticky config (single source of truth)** | `~/.claude/graphiti/env.sh` |
| **Project status and ideas** | [PLAN.md](./PLAN.md) |
| **All `make` targets** | `make -C ~/Repositories/knowledge-graph/setup help` |

## Stack

| Layer | Tool | Notes |
|---|---|---|
| Memory graph engine | **Graphiti** (Zep) | MCP tools + direct Python API |
| Graph DB | **Neo4j 5 Community** (Docker) | container `neo4j-graphiti`, volume `neo4j_data` |
| Graph explorer | **Neo4j Browser** | built-in at :7474 |
| Graph dashboards | **NeoDash** (Docker, amd64 emulated) | :5005 |
| Hooks | Scripts in `~/.claude/graphiti/bin/` | SessionStart, SessionEnd, UserPromptSubmit, Stop, PostToolUse |
| Vault (ground truth) | Markdown under `KB_VAULT_PATH` | the graph is a rebuildable index over it |
| Transcript index | SQLite FTS5, `state/transcripts.db` | behind the `search_transcripts` tool |
| Codebase semantic tools | **Serena** (separate setup) | complementary, not a replacement |
| LLM provider | **Claude subscription** via the `claude` CLI | no API key |
| Embedder | `fastembed`, local | no API key |

## 🧠 Models (edit `env.sh` to change any of them)

| Role | Variable | Model |
|---|---|---|
| Graphiti extraction | `MODEL_NAME` | `haiku` |
| Graphiti sub-calls | `SMALL_MODEL_NAME` | `haiku` |
| Our scripts (intent, topics, vault librarian/merge, consolidation, synthesis) | `TASK_MODEL_NAME` | `haiku` |
| Embedder (local) | `EMBEDDING_MODEL` | `mixedbread-ai/mxbai-embed-large-v1` (1024-d; changing it needs a full rebuild) |
| Scheduled digests (`claude -p`) | `DIGEST_MODEL` | `haiku` |

`make verify` smoke-tests the configured models. Compare alternatives with
`setup/tests/bench_models.py` (uses subscription quota, never writes to Neo4j).

## 🎯 How a session becomes memory

1. **SessionEnd hook** syncs the transcript index, then runs `harvest_session.py`.
2. Secrets are redacted (`redact.py`). System reminders and knowledge-graph tool
   traffic (except `add_memory`) are dropped.
3. A "librarian" LLM pass reads turns sampled across the whole session (about
   48k characters) and writes or merges markdown pages in the vault
   (`repo/`, `wiki/`, `tool/`, `person/`, `decision/`, `architecture/`,
   `_needs-review/`).
4. Each changed page is indexed as one `vault:<path>@<hash>` episode in the
   single group `claude_sessions_main`. Entity types: Preference, Requirement,
   Procedure, Project, Technology, Problem, Solution, Decision, Lesson.

A failed LLM call or write exits 1 and leaves the session unprocessed for retry;
"nothing worth saving" marks it processed. Failures are shown as a warning at
the next SessionStart.

## 🔄 How stale facts are handled

- **Vault pages** are merged in place (add / update / delete). Re-indexing adds
  the new episode before removing the old one; facts are invalidated
  (`source-removed`) only when a page is deleted.
- **Graphiti fact resolution** stamps `invalid_at` on facts a new episode
  contradicts. `search_memory_facts` returns only valid facts; pass
  `invalid_at_after` / `invalid_at_before` for history.
- **Weekly consolidator**: exact-name and vector entity merge plus a regex noise
  archive. The LLM staleness sweep is opt-in (`--stale`).

Nothing is garbage-collected automatically (`make kb-gc` is manual).

## 🪝 How it ties into Claude Code

1. **SessionStart hook** prints the pre-computed per-project briefing (plus any
   health warning).
2. **SessionEnd hook** harvests the transcript in the background and refreshes
   the project's briefing.
3. **Graphiti MCP server** (stdio), spawned per session: `add_memory`,
   `search_nodes`, `search_memory_facts`, `get_episodes`, and
   `search_transcripts` (keyword search over redacted transcripts; rows are kept
   after Claude Code deletes the transcript files).
4. **Nudge hooks** (UserPromptSubmit, Stop, PostToolUse on failed Bash) prompt
   the model to search or write the KB.
5. **One-time seeding** with `repo_introspector.py` (tech stack, ADRs,
   CODEOWNERS, README summary).

## Tests and evaluation

```bash
# with the Graphiti MCP venv's python
python -m unittest discover -s setup/tests
```

`setup/eval/retrieval_eval.py` compares graph, keyword and no-memory retrieval
on cases drafted from your transcripts.

## ⚡ Parallel backfill

```bash
cd ~/Repositories/knowledge-graph/setup
make backfill-parallel                  # 10 workers (default)
make backfill-parallel WORKERS=5
make backfill-stop                      # hard kill supervisor + workers
make backfill-reset                     # empty the processed bookmark (keeps a .bak)
```

Uses `xargs -P N` to shard pending sessions across N concurrent harvesters.
Each worker runs with `SEMAPHORE_LIMIT=1` so aggregate concurrency = WORKERS.
The `processed.txt` bookmark is flock-guarded for safe parallel appending.

## 📊 Progress monitoring

```bash
make progress          # one-shot
make progress-watch    # auto-refresh every 15s
make logs-tail         # raw log (Neo4j info noise filtered)
```

Example:

```
Claude-session KB backfill  —  ● running (pid 89636) (parallel, 10 workers active)

  ████████░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░   20%
  sessions   94 / 472     (378 remaining)
  elapsed    00h32m15s
  rate       21s/session    (175 sessions/hour)
  ETA        02h12m30s
  latest     a6efbb6e

  Graph state  episodes=376  entities=2841  facts=4193
```

## Directories

| What | Path |
|---|---|
| Sticky config (single source of truth) | `~/.claude/graphiti/env.sh` |
| Runtime scripts | `~/.claude/graphiti/bin/` |
| Graphiti clone | `~/.claude/graphiti/graphiti/` |
| Transcript index / health | `~/.claude/graphiti/state/transcripts.db`, `health.txt` |
| Graphiti config (YAML) | `~/.claude/graphiti/graphiti/mcp_server/config/config-local.yaml` |
| Processed sessions (flock-guarded) | `~/.claude/graphiti/state/processed.txt` |
| Backfill log | `~/.claude/graphiti/state/backfill.log` |
| Hook log | `~/.claude/graphiti/state/hook-session-end.log` |
| Vault (ground truth) | `$KB_VAULT_PATH` |
| Claude Code transcripts | `~/.claude/projects/` |
| Neo4j data volume | Docker volume `neo4j_data` |
| Hook registration | `~/.claude/settings.json` |
| MCP registration | `~/.claude.json` |

## References

- Graphiti: https://github.com/getzep/graphiti
- Graphiti MCP: https://github.com/getzep/graphiti/blob/main/mcp_server/README.md
- Zep: https://www.getzep.com/
- Neo4j Cypher: https://neo4j.com/docs/cypher-manual/current/
- NeoDash: https://neo4j.com/labs/neodash/
- Claude Code hooks: https://code.claude.com/docs/en/hooks
- Model Context Protocol: https://modelcontextprotocol.io/

See [`PLAN.md`](./PLAN.md) for project status and open ideas.
See [`INSTALL.md`](./INSTALL.md) for first-time install.
See [`DEBUG.md`](./DEBUG.md) for symptom → fix tables.
See [`MAINTAIN.md`](./MAINTAIN.md) for import / export / backup / model switch / rebuild / consolidation.
