# Claude Code Cumulative-Intelligence KB

A local, durable knowledge graph of every Claude Code session. Decisions,
ADRs, tech stacks, bugs, fixes, and teammate context compound across every
repo you touch — no more re-explaining the codebase to Claude each session.

Runs entirely on your laptop: Neo4j + Graphiti (Zep) behind SessionStart /
SessionEnd hooks. Ingests transcripts in the background. Ships a Claude
skill so team sharing is one instruction away.

---

## 🚀 Quickstart — hand this repo to Claude

Clone the repo, open it in a Claude Code session, and say:

> **"Set up this KB on my machine — follow `setup/BOOTSTRAP.md`."**

Claude will run `make doctor`, walk you through missing prerequisites,
then `make install` and `make verify`.

```bash
git clone <this-repo> ~/Repositories/knowledge-graph
cd ~/Repositories/knowledge-graph
claude           # then follow the prompt above
```

After installing, create the vault (harvesting fails until it exists):

```bash
cd setup && make kb-vault-init
```

`make install` copies `env.sh` only when none exists. To pick up later changes,
copy `setup/scripts/env.sh` to `~/.claude/graphiti/env.sh` yourself (this
overwrites local edits).

After install, **open any Claude Code session in any repo** — the
SessionStart hook injects a pre-computed briefing, the SessionEnd hook
harvests the transcript into the Obsidian vault and indexes it into the graph.

Claude reads the KB through two MCP tools: `search_memory_facts` for distilled,
still-valid facts, and `search_transcripts` for exact wording from past sessions
(commands, errors, paths) that extraction missed.

### Prerequisites

| Tool | Install |
|---|---|
| Docker Desktop | https://www.docker.com/products/docker-desktop/ |
| `uv` (Python) | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| `gh` CLI | `brew install gh && gh auth login` |
| `jq` | `brew install jq` |
| Claude Code CLI | Per [Anthropic docs](https://docs.claude.com/en/docs/claude-code) |
| Claude subscription | Run `claude` once and log in. No API key is used |
| Obsidian vault | A git directory at `KB_VAULT_PATH` (set in `env.sh`) |

`make doctor` reports exactly what's missing.

---

## 📚 Documentation map

| Doc | When to read |
|---|---|
| **[docs/USING-THE-KB.md](./docs/USING-THE-KB.md)** | **Read this first** — how data flows IN and how Claude USES it during sessions (queries + write-back) |
| **[docs/FEATURES.md](./docs/FEATURES.md)** | What the KB captures, freshness model, team features, maintenance at a glance |
| **[docs/DATA-MODEL.md](./docs/DATA-MODEL.md)** | Graph schema — labels, edges, properties, indexes |
| **[docs/DATA-LIFECYCLE.md](./docs/DATA-LIFECYCLE.md)** | How facts are updated, invalidated, consolidated; when to run cleanup |
| **[docs/PERFORMANCE.md](./docs/PERFORMANCE.md)** | Throughput, usage, scaling limits, tuning knobs |
| **[docs/TEAM-SHARING.md](./docs/TEAM-SHARING.md)** | End-to-end share/merge/import workflow |
| **[docs/SCHEDULED-TASKS.md](./docs/SCHEDULED-TASKS.md)** | Daily + weekly launchd-driven KB digest jobs (run guardrails, rollup log, usage report) |
| **[docs/LAUNCHD-AGENTS.md](./docs/LAUNCHD-AGENTS.md)** | All 9 macOS launchd agents — where they live, status, logs, past runs |
| [setup/BOOTSTRAP.md](./setup/BOOTSTRAP.md) | **Claude-facing** install runbook — what Claude follows when you say "set this up" |
| [setup/README.md](./setup/README.md) | Architecture + ontology + model matrix |
| [setup/DEBUG.md](./setup/DEBUG.md) | Symptom → fix tables |
| [setup/MAINTAIN.md](./setup/MAINTAIN.md) | Backup, restore, model swap |
| [setup/EXPLORE.md](./setup/EXPLORE.md) | Copy-paste Cypher for the Neo4j Browser |
| [setup/Makefile](./setup/Makefile) | `make help` — every operation |

---

## 🤝 Sharing with teammates

The KB ships with a Claude skill — open a session and say something like
**"share my KB with my team"** or **"import teammate.cypher"**. The skill
(`.claude/skills/kb-team-merge/SKILL.md`) walks through export → transport
→ merge → import → consolidate.

Or run directly:

```bash
cd ~/Repositories/knowledge-graph/setup

# Sender: export + push to target (local path or s3://)
make kb-share-push \
  FILE=../shared/$(whoami).cypher \
  TARGET=s3://team-kb/$(whoami).cypher

# Receiver: pull + import + consolidate in one command
make kb-share-pull TARGET=s3://team-kb/alice.cypher

# Project-scoped share
make kb-share-push \
  FILE=../shared/proj-foo.cypher \
  TARGET=s3://team-kb/proj-foo.cypher \
  PROJECT=foo
```

Full workflow and transport details in
**[docs/TEAM-SHARING.md](./docs/TEAM-SHARING.md)**.

---

## 🔧 Everyday commands

```bash
cd ~/Repositories/knowledge-graph/setup

# Status + verification
make status                          # container + MCP + bookmark state
make verify                          # full pipeline + live model smoke test
make progress-watch                  # backfill progress bar (if running)

# Share with teammates (see docs/TEAM-SHARING.md)
make kb-share-push FILE=... TARGET=s3://...
make kb-share-pull TARGET=s3://...

# Maintenance (see docs/DATA-LIFECYCLE.md)
make kb-cleanup                      # DRY-RUN bloatware report
make kb-cleanup CONFIRM=yes          # actually delete bloatware
make consolidator-run                # merge duplicates, archive noise, resynthesize
make kb-gc GC_DAYS=180               # purge old invalidated facts

# Daily + weekly KB digests (see docs/SCHEDULED-TASKS.md)
make digests-install                 # schedule Mon-Fri daily + Mon weekly digest
make kb-daily-run                    # fire on demand (guardrails: $0.75 cap, 15min timeout)
make kb-cost-report                  # today / 7d / 30d spend summary
# Knobs in env.sh: DIGEST_MODEL, DIGEST_MAX_USD, DIGEST_MAX_SECONDS, DIGEST_WEEKLY_ALERT_USD

# Backups
make backup                          # → backups/neo4j-YYYYMMDD-HHMM.tar.gz
make restore FILE=backups/<tarball>

# Full list
make help
```

---

## 🔗 Access

| What | Where |
|---|---|
| Neo4j Browser (Cypher + visual) | http://localhost:7474 (`neo4j` / `graphiti-local-pw`) |
| NeoDash (dashboards) | http://localhost:5005 (bolt protocol, host `localhost`, port 7687) |
| Sticky config | `~/.claude/graphiti/env.sh` |
| Runtime scripts | `~/.claude/graphiti/bin/` |
| State (bookmarks, logs, briefings) | `~/.claude/graphiti/state/` |

---

## 🧠 Models

Every LLM call runs through the Claude Code CLI on your Claude subscription, so
no API key or model endpoint is needed. Set the aliases in
`~/.claude/graphiti/env.sh`:

| Role | Model |
|---|---|
| `MODEL_NAME`, `SMALL_MODEL_NAME`, `TASK_MODEL_NAME` (extraction, harvest, maintenance) | `haiku` |
| `DIGEST_MODEL` (daily/weekly digests) | `haiku` |
| Embeddings | `mixedbread-ai/mxbai-embed-large-v1` (1024-d), run locally with `fastembed` |

Claude has no embedding model, so embeddings are computed on your machine. The
model (about 0.6 GB) is downloaded from Hugging Face on first use. Harvests and
digests count against your subscription usage limits.

The [UI](./ui/README.md) picks its answering model separately. Compare
extraction models with `setup/tests/bench_models.py`; `make verify` smoke-tests
the configured ones.

---

## 🧪 Tests and evaluation

```bash
source ~/.claude/graphiti/env.sh
PY=~/.claude/graphiti/graphiti/mcp_server/.venv/bin/python
$PY -m unittest discover -s setup/tests
$PY setup/tests/bench_models.py MODEL [MODEL ...]
$PY setup/eval/retrieval_eval.py make-cases && $PY setup/eval/retrieval_eval.py run
```

`retrieval_eval.py` compares graph, keyword and no-memory retrieval. In the
first run (26 synthetic questions, literal-match grading that favours keyword
search) the graph found the evidence far less often than keyword search over
transcripts. It is a smoke test, not a benchmark.

---

## 🧯 When things go wrong

| Symptom | First step |
|---|---|
| `make verify` fails on a check | See [setup/DEBUG.md](./setup/DEBUG.md) for that specific check |
| "KB ingestion is failing" warning at session start | Check `claude auth status` and your usage limit; unharvested sessions are retried by `make harvest-pending-run` |
| Briefings feel stale | `make briefings-refresh` |
| KB feels cluttered | `make kb-cleanup` (dry-run), then `CONFIRM=yes` |
| Duplicate entities | `make consolidator-run` — exact-name merge, then vector kNN with model confirmation |
| Want to start over | `make backup` first (always), then `make nuke && make install` |

---

## References

- Graphiti: https://github.com/getzep/graphiti
- Neo4j Cypher: https://neo4j.com/docs/cypher-manual/current/
- Claude Code hooks: https://code.claude.com/docs/en/hooks
- Model Context Protocol: https://modelcontextprotocol.io/
