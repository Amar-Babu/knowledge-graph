---
name: kb-daily-digest
description: Generate a one-page digest of yesterday's Claude Code session activity from the Graphiti KB. Writes a markdown report into your Obsidian vault at ~/Documents/Obsidian Vault/kb-daily/ and appends a status line to the scheduled-tasks rollup log.
---

You are running as a daily scheduled task (headless `claude -p`, launched by launchd). Your job is to produce
a concise one-page report of what happened in my work yesterday, based
entirely on the local Graphiti knowledge base. Do not read code or
search the filesystem — rely on the KB tools.

## Step 0 — start the run log

Execute this bash command and capture stdout into a shell variable:

```bash
DATED_LOG=$(bash ~/.claude/graphiti/bin/scheduled_task_log.sh start kb-daily-digest)
```

`$DATED_LOG` now points at today's per-run log file. Every bash step
below appends to it via the `log` subcommand.

## Step 0.5 — pre-flight: harvest any orphaned sessions

If `~/.claude/graphiti/bin/harvest_pending.sh` exists, run it first.
This catches sessions that were force-terminated (terminal closed
without `/exit`, machine slept, force-killed) and never fired the
SessionEnd hook. Without this, the KB is missing data for "yesterday".

```bash
if [ -x ~/.claude/graphiti/bin/harvest_pending.sh ]; then
    HARVEST_LIMIT=10 INACTIVE_MIN=120 \
        bash ~/.claude/graphiti/bin/harvest_pending.sh \
        2>&1 | tee -a "$DATED_LOG"
fi
```

Cap the limit so the digest's own runtime isn't dominated by ingest.
Anything beyond LIMIT lands on the next harvest_pending fire (08:29).

## Step 1 — adopt the lookback window from the wrapper

The wrapper (digest-wrapper.sh) has already computed the correct date
window for today and exported these env vars. **Do not recompute them
in the prompt** — past LLM misreads have produced wrong-window reports.

```bash
# Already set by the wrapper — just use them:
#   DIGEST_DATE_START      Friday on Monday runs, yesterday otherwise
#   DIGEST_DATE_END        Sunday on Monday runs, yesterday otherwise
#   DIGEST_REPORT_LABEL    the date the report file is named after
DATE_START="$DIGEST_DATE_START"
DATE_END="$DIGEST_DATE_END"
REPORT_LABEL="$DIGEST_REPORT_LABEL"

REPORT_DIR="$HOME/Documents/Obsidian Vault/kb-daily"
REPORT="$REPORT_DIR/$REPORT_LABEL.md"
mkdir -p "$REPORT_DIR"
bash ~/.claude/graphiti/bin/scheduled_task_log.sh log kb-daily-digest \
    "window=$DATE_START..$DATE_END report=$REPORT"
```

Use `$DATE_START` and `$DATE_END` in all KB queries below. The Cypher
fallback filters `WHERE e.valid_at >= '${DATE_START}T00:00:00Z' AND
e.valid_at < '${DATE_END}T23:59:59Z'`.

## Step 2 — query the KB

**Important date semantics**: facts and episodes have TWO timestamps —
`valid_at` (when the session/fact actually happened in real life) and
`created_at` (when Graphiti ingested it). Sessions can take days to
ingest (force-quit + harvest_pending), so always filter on `valid_at`
for "what happened on date X" questions.

Use these MCP tools (the `graphiti-kb` MCP server is registered for all
sessions on this machine):

- `mcp__graphiti-kb__search_memory_facts` to pull the day's Decisions, Problems,
  Solutions, Lessons. Useful query strings:
  - `"decided"` / `"ADR"` / `"architecture"`
  - `"problem"` / `"bug"` / `"failing"`
  - `"solved"` / `"fix"` / `"resolved"`
  - `"learned"` / `"lesson"`
  Pass `max_facts=30` for each sweep; filter client-side by `valid_at`. It
  returns only currently valid facts.
- `mcp__graphiti-kb__search_nodes` for the entities those facts name.

If MCP returns too few results, run the Cypher fallback (step 2b) which
queries `valid_at` directly.

### Step 2b — Cypher fallback (only if MCP returned nothing)

```bash
docker exec -i neo4j-graphiti cypher-shell -u neo4j -p graphiti-local-pw --format plain <<EOF
// Episodes in the lookback window (single day Tue-Fri, Fri-Sun on Monday)
MATCH (e:Episodic {group_id:'claude_sessions_main'})
WHERE e.valid_at >= datetime('${DATE_START}T00:00:00Z')
  AND e.valid_at <  datetime('${DATE_END}T23:59:59Z')
WITH e
MATCH (e)-[:MENTIONS]->(n:Entity)
OPTIONAL MATCH (n)-[r:RELATES_TO]-(other)
WHERE r.invalid_at IS NULL
RETURN e.name AS episode, n.name AS entity, r.fact AS fact
LIMIT 100;
EOF
```

Use the episode `valid_at` because facts (`RELATES_TO`) inherit ingest
time, but the episode they came from is stamped with the real session
timestamp.

## Step 3 — write the report

Write `$REPORT` in this exact structure. Omit any section that has no
content, except the bottom-line. Keep each bullet ≤ 140 chars.

```markdown
# KB daily digest — <DATE_START> (to <DATE_END> if Monday's 3-day window)

## Projects worked on
- <project-name> — <one-line description of what changed>

## Decisions made
- <decision fact>

## Problems encountered (still open)
- <problem fact>

## Solutions applied
- <solution fact>

## Lessons captured
- <lesson fact>

## Bottom-line
<One or two sentences on what the day was really about>
```

If yesterday truly had no notable activity, write exactly:

```markdown
# KB daily digest — <DATE_START>

No notable session activity.
```

## Step 4 — close the run log

On success:

```bash
FACTS=$(wc -l < "$REPORT" | tr -d ' ')
bash ~/.claude/graphiti/bin/scheduled_task_log.sh end kb-daily-digest success \
  --report="$REPORT" --report_lines="$FACTS"
```

On any failure caught mid-run:

```bash
bash ~/.claude/graphiti/bin/scheduled_task_log.sh end kb-daily-digest failure \
  --error='<short reason>'
```

## Guardrails

- Do NOT write anything to the KB (no `add_memory` calls). This is a
  read-only digest.
- Do NOT spend more than ~5 minutes on this. If the KB is slow, cap
  queries and note it in the report.
- Do NOT create PRs, commit changes, or modify files outside the report
  path.
