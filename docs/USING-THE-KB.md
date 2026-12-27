# Using the KB — ingestion in, value out

Storage is the easy half. The KB only delivers value when **Claude
actively queries it before each task** and **adds new facts back during
work**. This doc covers the full data lifecycle:

1. How data flows IN (ingestion)
2. How Claude USES it during a session (the part that matters)
3. How new facts flow back IN (write-back)
4. How to verify the loop is actually closing

If you skip section 2-3, you have an expensive write-only database.

---

## 1. How data is ingested

These paths feed the KB.

| Path | Trigger | What happens |
|---|---|---|
| SessionEnd hook | session closes | Syncs the transcript index; `harvest_session.py` + `vault_harvester.py` write vault pages and index the changed ones |
| `harvest_pending` | Mon-Fri 08:29 | Same, for unprocessed sessions from the last 30 days, quiet ≥60 min |
| Repo introspection | `make seed-repo REPO=path` | Project, technology, ADR and person skeleton, straight into the graph |
| PR watcher | Mon-Fri 10:07 | Review comments as episodes ([known issues](./FOLLOWUPS.md#known-issues)) |
| `add_memory` | during a session | Straight into the graph, **not** the vault |
| Vault sweep | Mon-Fri 12:15, `make kb-vault-sweep` | Re-indexes pages changed by hand |

**What ends up in the graph**: Entities (Project, Technology, Person,
Topic, Problem, Solution, Decision, Lesson, Session, Ticket, …) plus
RELATES_TO edges with natural-language facts on them. Every fact is
bi-temporal: `valid_at` / `invalid_at` (when it was true) and `created_at`
(when Graphiti ingested it).

**Vault as ground truth**: vault pages under `$KB_VAULT_PATH` are durable and
human-editable, and `make kb-reindex-vault CONFIRM=yes` rebuilds the graph from
them. The rebuild drops anything that never reached the vault (`add_memory`, PR
reviews, repo seeds).

See [DATA-MODEL.md](./DATA-MODEL.md) and
[DATA-LIFECYCLE.md](./DATA-LIFECYCLE.md).

### Ingestion limitations

- A vault page's facts are dated by the file's modification time, not by when
  the work happened.
- A failed harvest leaves the session unprocessed; the next `harvest_pending`
  run retries it, and SessionStart shows a warning.
- Abandoned sessions wait for `harvest_pending` (weekday mornings).

---

## 2. How Claude USES the KB during a session

This is where most of the value comes from — and where the system most
often fails silently. Claude can't help you if it doesn't *look*.

### 2a. Automatic context at session start

Every session begins with a SessionStart hook injecting a pre-computed
**briefing** for the current repo:

```
~/.claude/graphiti/state/briefings/<project>.md
```

Contains: project dossier or summary, themes, tech stack, recent decisions, open
problems, recent sessions, hot entities, suggested queries. Refreshed by:
- Mon-Fri 08:53 launchd (regenerates ALL briefings from latest graph)
- After every SessionEnd harvest (the just-touched project)
- The weekly consolidator run and `make briefings-refresh`

Claude reads this as part of the system prompt. Side effect: the very
first user prompt has full project context loaded — without you saying
a word.

### 2b. Proactive querying during work

Anytime the user asks something whose answer depends on past sessions
or team-wide knowledge, Claude should query the KB **before** answering.

The trigger phrases (also in `~/.claude/CLAUDE.md`):

> "What do we know about X?" / "tell me about X" / "how does X work?"
> "Have we seen this problem before?" / "is there prior art?"
> "Why was X decided?" / "who owns X?" / "what was the ADR for X?"

Tools Claude calls:

- `mcp__graphiti-kb__search_nodes(query, max_nodes)` — find entities
  (Project, Technology, Person, Topic, Problem, Decision, Session…).
  Use this first to find canonical names, then go deeper with facts.
- `mcp__graphiti-kb__search_memory_facts(query, max_facts)` — find
  relationships (`X USES Y`, `X SOLVED by Y`, `X DECIDED because Z`).
  This is where the real cumulative knowledge lives.
- `mcp__graphiti-kb__get_episodes` — list recent source episodes.
- `mcp__graphiti-kb__search_transcripts(query, max_results, project)` —
  word-for-word keyword search over past transcripts; use it when facts search
  finds nothing or you need an exact command, error or path.

**Cross-project queries work** because everything shares one `group_id`.

### 2c. Concrete query patterns

These are the patterns Claude should follow without being asked:

| User says | Claude's first move |
|---|---|
| "Why is the auth flow set up this way?" | `search_memory_facts("auth flow")` then `search_nodes("auth")` for ADR/Decision entities |
| "Has anyone hit this Excalidraw bug before?" | `search_memory_facts("excalidraw")` filtered for Problem/Solution entities |
| "How do we usually structure CloudWatch alarms?" | `search_memory_facts("cloudwatch alarm")` to find Patterns / Procedures |
| "Who knows about my-service?" | `search_nodes("my-service")` then look at Person edges |
| "What was wrong with the last deploy?" | `search_memory_facts("deploy")` filtered to recent Problems |
| "Pick up where I left off on X" | `get_episodes` for the most recent session entity matching X |

### 2d. When NOT to query

- Things in the current code (read the file).
- Generic programming concepts (use built-in knowledge).
- Things that change minute-to-minute (use `git log` / `make status`).

**Recall is cheap. Re-deriving is expensive.** Default toward querying.

---

## 3. How Claude WRITES new facts back during a session

The SessionEnd harvester catches most things. Use `add_memory` for facts too
important to wait or to risk being filtered out. These go to the graph only and
do not survive a vault rebuild.

### 3a. When Claude should call `add_memory` directly

Use `mcp__graphiti-kb__add_memory(name, episode_body, source, source_description)`
when:

| Situation | Example |
|---|---|
| User says "remember X" / "save this" / "add to KB" | "Remember that we always use snake_case in Python" |
| A debugging session resolved a non-obvious bug | "Excalidraw create_view fails inside the terminal — must export to .excalidraw file" |
| A non-obvious decision was made + reasoning | "Decided to use Haiku not Opus for digests because cache-creation tokens dominate" |
| User expresses a preference that should hold across projects | "We default to launchd over Desktop scheduled tasks for digest jobs" |
| An ADR-worthy architectural choice (and the user agrees) | "Always query KB before answering 'why was X decided' questions" |

### 3b. When Claude should NOT call `add_memory`

Most session work — file edits, build runs, exploratory reads — does
not warrant explicit `add_memory`. The SessionEnd harvester picks up
the salient bits. Pre-empting it produces noise.

Specifically skip:

- Routine code changes (the harvester catches what's worth catching).
- Things already obvious from `git log` or the codebase.
- Half-finished investigations with no conclusion.
- Anything with secrets, tokens, or proprietary code.

### 3c. The shape of a good `add_memory` call

```python
mcp__graphiti-kb__add_memory(
    name="excalidraw-create-view-bug",
    episode_body=(
        "Excalidraw MCP's create_view tool produces a viewer URL the "
        "Claude Code terminal can't render. Workaround: always export "
        "to a local .excalidraw file via the export tool, then tell "
        "the user the file path. This applies to ALL diagram creation "
        "via Excalidraw MCP."
    ),
    source="text",
    source_description="finding from session debugging excalidraw integration",
)
```

What makes it good:

- **Self-contained**: future-Claude reading this in a query result can
  understand it without context.
- **Scoped**: names a specific problem + workaround.
- **Cross-project relevance**: doesn't hard-code a single repo.

---

## 4. Measuring effectiveness — `make kb-metrics`

The whole loop boils down to one question: **is Claude actually using
the KB, and is the KB getting better as a result?** A single command
answers it:

```bash
make kb-metrics              # text (default) — last 7 days
make kb-metrics DAYS=30      # widen the window
make kb-metrics FORMAT=json  # pipe-friendly
```

Sample output:

```
══════════════════════════════════════════════════════════════════════
KB metrics — last 7 days  (group_id=claude_sessions_main)
══════════════════════════════════════════════════════════════════════

READ activity (Claude querying the KB)
  search_nodes calls    107
  search_facts calls    157
  get_episodes calls    35
  add_memory calls      111
  ─────────────────────
  total KB tool calls   410
  sessions in window    66
  sessions using KB     38

WRITE activity (KB grew by)
  new episodes          1042
  new entities          2753
  new facts             10532
  invalidated facts     1413
  distinct projects     24

LIFETIME totals
  entities              2753
  active facts          7752
  invalidated facts     2789  (history)
  hot entities          0  (usage_count > 0)
  cold entities         0  (0 uses, >30d)

DIGEST SPEND (last 7 days)
  runs                  11
  total cost            $5.5067

EFFECTIVENESS
  utilization rate      57.6%   (38 / 66 sessions used the KB)
  queries per session   6.21
  hot entity %          0.0%
══════════════════════════════════════════════════════════════════════
```

### How to read each metric

| Metric | Where it comes from | Healthy band | Red flag |
|---|---|---|---|
| **utilization_pct** — sessions touching the KB at all | grep `mcp__graphiti-kb__` across session JSONLs | ≥ 40% | < 20% means CLAUDE.md guidance isn't landing |
| **queries_per_session** | total tool calls / sessions | ≥ 2 | < 0.5 means most sessions never look up |
| **hot_entity_pct** | `usage_count > 0` / total entities | grows over time | 0% means the MCP usage-tracking patch is not applied |
| **new_episodes** / **new_facts** | Neo4j `created_at` window | should match session activity | flat = ingestion broken |
| **invalidated_facts** | `invalid_at` window | small fraction of new_facts | invalidated > new = over-eager supersession |
| **distinct_projects** | unique projects in episode source_description | matches what you worked on | 1 = repos not bridging |
| **digest_total_usd** | sum from rollup.log | < `DIGEST_WEEKLY_ALERT_USD` | over threshold = check kb-cost-report |

The `search_facts calls` line counts `search_memory_facts` calls.

### Where the metrics come from

- **Read activity**: grep `mcp__graphiti-kb__*` in session JSONL transcripts
  (`~/.claude/projects/*/*.jsonl`). No special telemetry — every tool
  call is captured by Claude Code itself.
- **Write activity**: direct Neo4j queries scoped by `created_at` /
  `invalid_at`.
- **Spend**: parsed from `rollup.log` (the digest wrappers append a
  cost line per run).

### Auto-included in the weekly digest

`kb-weekly-digest` runs `kb_metrics.sh` as part of its data-gathering
step (Step 2d) and includes a "KB usage this week" section in the
generated markdown report. The report goes into your Obsidian vault
at `~/Documents/Obsidian Vault/kb-weekly/<date>.md` — so every Monday
morning you get a one-pager that includes utilization + cost + growth
numbers without running anything manually.

If utilization is dropping or cost is climbing, the digest's
"Suggested follow-ups" section flags it explicitly — designed so you
don't have to hunt for the warning signs.

### Three checks to do periodically

```bash
# 1. Briefing freshness — should mtime within ~24h on weekdays
ls -lt ~/.claude/graphiti/state/briefings/*.md | head -5

# 2. Are sessions actually firing the SessionEnd harvest?
tail -20 ~/.claude/graphiti/state/hook-session-end.log

# 3. Are force-terminated sessions being caught by harvest_pending?
tail -10 ~/.claude/graphiti/state/harvest_pending.log
```

---

## 5. The complete data flow, end-to-end

```
                  ┌──────────────────────────────────────────┐
                  │          A new Claude session            │
                  └──────────────────────────────────────────┘
                                       │
                                       ▼
              ╔═══════════════════════════════════════════════╗
              ║  SessionStart hook                            ║
              ║   → cat ~/.claude/graphiti/state/briefings/   ║
              ║     <project>.md                              ║
              ║   → injected as additional context            ║
              ╚═══════════════════════════════════════════════╝
                                       │
                                       ▼
              ╔═══════════════════════════════════════════════╗
              ║  User asks a question                         ║
              ║                                               ║
              ║  Claude: should I check the KB? (CLAUDE.md    ║
              ║          guidance + the briefing tells me     ║
              ║          when YES)                            ║
              ║                                               ║
              ║  IF yes: search_nodes / search_memory_facts          ║
              ║          → integrate result into answer       ║
              ║                                               ║
              ║  Claude: did the user ask me to remember      ║
              ║          something? Did I uncover a non-      ║
              ║          obvious finding?                     ║
              ║                                               ║
              ║  IF yes: add_memory(name, body, ...)          ║
              ║                                               ║
              ║  ... loops for the duration of the session    ║
              ╚═══════════════════════════════════════════════╝
                                       │
                            user closes the session
                                       │
                                       ▼
              ╔═══════════════════════════════════════════════╗
              ║  SessionEnd hook                              ║
              ║   → harvest_session.py <transcript.jsonl>     ║
              ║   → librarian pass writes/updates .md files   ║
              ║     under $KB_VAULT_PATH                       ║
              ║   → changed files reindexed into Graphiti     ║
              ║   → bookmark in processed.txt                 ║
              ║   → briefing for this project regenerates     ║
              ╚═══════════════════════════════════════════════╝
                                       │
                                       ▼
                  ┌──────────────────────────────────────────┐
                  │  KB has +N entities, +M facts            │
                  │  Next session sees them via briefing +   │
                  │  via search_*                            │
                  └──────────────────────────────────────────┘
```

Background safety nets running on launchd:

- `harvest-pending` (Mon-Fri 08:29) — catches force-terminated sessions
- `briefings-refresh` (Mon-Fri 08:53) — keeps briefings fresh
- `vault-sweep` (Mon-Fri 12:15) — content-hash reconciliation between vault files and the graph, catches manual Obsidian edits
- `pr-watcher` (Mon-Fri 10:07) — pulls PR review comments
- `consolidator` (Fri 13:07) — entity dedup, noise archive, synthesis
- `backup` (Wed 11:23) — Neo4j volume snapshot
- `kb-daily-digest` (Mon-Fri 09:03) — human-readable digest of yesterday
- `kb-weekly-digest` (Mon 09:07) — 7-day cross-project digest
- `kb-metrics-snapshot` (Sun 23:42) — metrics history

See [LAUNCHD-AGENTS.md](./LAUNCHD-AGENTS.md) for everything launchd-related.

---

## 6. The minimum viable usage discipline

Three habits that compound:

1. **At the start of any non-trivial task**, ask Claude to "check the
   KB for prior context on X" — even if Claude should do this on its
   own per CLAUDE.md, an explicit nudge during the system's early days
   reinforces the pattern.
2. **When you discover something non-obvious**, say "remember this:
   …". Don't rely solely on the harvester.
3. **Read your weekly digest** in the Obsidian vault. It's the highest
   leverage 5-minute review of the system's actual coverage. If a week
   produces a thin digest, the KB isn't capturing what you're doing.

Without those, the KB is just a database that happened to grow.

---

## Related

- [FEATURES.md](./FEATURES.md) — what the KB captures (mechanism overview)
- [DATA-MODEL.md](./DATA-MODEL.md) — graph schema, indexes, properties
- [DATA-LIFECYCLE.md](./DATA-LIFECYCLE.md) — freshness, supersession, GC
- [LAUNCHD-AGENTS.md](./LAUNCHD-AGENTS.md) — the 9 background agents
- [SCHEDULED-TASKS.md](./SCHEDULED-TASKS.md) — daily/weekly digests + cost guardrails
- [TEAM-SHARING.md](./TEAM-SHARING.md) — exporting/merging/importing across teammates
