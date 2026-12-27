---
name: kb-weekly-digest
description: Weekly cross-project Graphiti KB digest — Decisions, Problems/Solutions, Lessons, cross-project Topics, graph health. Writes a markdown report into the Obsidian vault at ~/Documents/Obsidian Vault/kb-weekly/ and appends a status line to the scheduled-tasks rollup log.
---

You are running as a weekly scheduled task (headless `claude -p`, launched by launchd). Produce a
cross-project digest of the past 7 days of Claude Code work, based on
the local Graphiti knowledge base. Read-only — do not modify the KB.

## Step 0 — start the run log

```bash
DATED_LOG=$(bash ~/.claude/graphiti/bin/scheduled_task_log.sh start kb-weekly-digest)
```

## Step 1 — date window + output path

```bash
WEEK_END=$(date -u +%F)
WEEK_START=$(date -u -v-7d +%F)
# Write into the Obsidian vault so the digest becomes a first-class note.
# Path has spaces — ALWAYS quote "$REPORT_DIR" / "$REPORT".
REPORT_DIR="$HOME/Documents/Obsidian Vault/kb-weekly"
REPORT="$REPORT_DIR/$WEEK_END.md"
mkdir -p "$REPORT_DIR"
bash ~/.claude/graphiti/bin/scheduled_task_log.sh log kb-weekly-digest \
  "window=$WEEK_START..$WEEK_END report=$REPORT"
```

## Step 2 — query the KB broadly

Use BOTH MCP tools AND direct Cypher for the stats sections.

### 2a — cross-project Decisions / Problems / Solutions / Lessons

Use `mcp__graphiti-kb__search_memory_facts` with these queries, filtering each
result set client-side by `created_at` in `[$WEEK_START, $WEEK_END]`:

- `"decided"`, `"ADR"`, `"architecture decision"` (→ Decisions)
- `"problem"`, `"bug"`, `"regression"`, `"timeout"` (→ Problems still open)
- `"solved"`, `"fixed"`, `"resolved"` (→ Solutions)
- `"learned"`, `"lesson"`, `"gotcha"`, `"surprise"` (→ Lessons)

For each, select the 5–8 highest-signal facts (prefer ones with
distinct `group_id` / project references).

### 2b — projects touched this week

**Use `valid_at` (real session time), not `created_at` (ingest time)**.
A session that happened Monday but was ingested Wednesday has
`valid_at = Monday`, `created_at = Wednesday`. We want sessions that
*happened* this week regardless of when ingest landed.

```bash
docker exec -i neo4j-graphiti cypher-shell -u neo4j -p graphiti-local-pw --format plain <<EOF
// Find Episodics whose session occurred this week (valid_at)
MATCH (e:Episodic {group_id:'claude_sessions_main'})
WHERE e.valid_at >= datetime('${WEEK_START}T00:00:00Z')
  AND e.valid_at <  datetime('${WEEK_END}T23:59:59Z')
WITH e.source_description AS source, count(*) AS chunks
RETURN source, chunks ORDER BY chunks DESC LIMIT 40;
EOF
```

Harvested pages have a `source_description` of the form
`vault:<type>/<slug>.md@<sha256>`; `vault:repo/<slug>.md` names a project.
Other episodes (repo introspection, PR reviews, direct `add_memory`) have their
own descriptions. Group by project.

### 2c — cross-project Topic bridges

```bash
docker exec -i neo4j-graphiti cypher-shell -u neo4j -p graphiti-local-pw --format plain <<EOF
MATCH (topic:Entity {group_id: 'claude_sessions_main'})
WHERE topic.name IN [
  'auth','observability','ci-cd','testing','performance','security',
  'database','api-design','kubernetes','networking','error-handling',
  'deployment','logging','configuration','migration','refactoring'
]
WITH topic, count { (topic)-[:RELATES_TO]-() } AS deg
WHERE deg > 0
RETURN topic.name AS topic, deg ORDER BY deg DESC LIMIT 10;
EOF
```

### 2d — graph health + usage metrics

The metrics script bundles both — call it once and use the output:

```bash
DAYS=7 bash ~/.claude/graphiti/bin/kb_metrics.sh > "$DATED_LOG.metrics"
cat "$DATED_LOG.metrics"
```

### 2e — query misses (demand signal)

Zero-result searches are the strongest signal of what the KB *should*
know but doesn't. Pull the top misses for the window:

```bash
DAYS=7 TOP=10 bash ~/.claude/graphiti/bin/kb_query_misses.sh 2>/dev/null || \
  tail -50 ~/.claude/graphiti/state/query_misses.log
```

### 2f — synthesis & pruning activity (from maintenance reports)

```bash
tail -3 ~/.claude/graphiti/state/consolidator_report.log 2>/dev/null
tail -3 ~/.claude/graphiti/state/synthesizer_report.log 2>/dev/null
ls -t ~/.claude/graphiti/state/dossiers/*.md 2>/dev/null | head -5
```

Capture: entities deduped/merged, facts invalidated, noise archived
(`noise_archived_deterministic` + `noise_archived_llm`), dossiers written,
communities built.

### 2g — follow-up ledger (close the loop)

Past digests kept suggesting the same follow-ups without anyone tracking
them. The ledger lives at
`"$HOME/Documents/Obsidian Vault/kb-weekly/followups.md"`.

1. Read the ledger (create it if missing). Each line:
   `- [ ] YYYY-MM-DD <follow-up>` (open) or `- [x] YYYY-MM-DD … (closed YYYY-MM-DD: <how>)`.
2. Read LAST week's digest "Suggested follow-ups" section and add any item
   not already in the ledger, dated with last week's date.
3. For each OPEN item, check whether this week's evidence shows it was done
   (metrics changed, make target ran, code landed). Mark done items closed
   with a one-line "how". Leave the rest open.
4. Items open ≥14 days get escalated: list them in the report under
   "Overdue follow-ups" with their age.
5. Write the updated ledger back.

Capture the numbers you care about for the report:

- READ activity: `total_kb_calls`, `sessions_using_kb`, `sessions_total`
- WRITE activity: `new_episodes`, `new_facts`, `invalidated_facts`,
  `distinct_projects`
- LIFETIME: `total_entities`, `active_facts`, `hot_entities`,
  `cold_entities`
- EFFECTIVENESS: `utilization_pct`, `queries_per_session`,
  `hot_entity_pct`
- SPEND: `digest_total_usd`

## Step 3 — write the report

Exact structure:

```markdown
# KB weekly digest — <WEEK_START> to <WEEK_END>

## Projects worked on
- <project> — <n> sessions, <brief summary of areas>

## Cross-project themes (Topic bridges)
- <topic> — appears in <n> facts across <k> projects

## Decisions made
- <project>: <decision>

## Problems + Solutions
- <project>: PROBLEM <x> → SOLUTION <y>

## Lessons captured
- <lesson>

## Cross-project decision index
- <project>: <pinned decision/ADR fact, one line each — category IN ['decision','adr'], created this week; makes trade-off history discoverable across repos>

## What the KB synthesized this week
- Dossiers updated: <n> (<project list>) — the evolving "project understanding" injected into SessionStart briefings
- Communities: <n> thematic clusters across the graph
- Noise pruned: <deterministic + LLM-judged archived counts> facts archived (reversible)

## KB demand signal (query misses)
- "<missed query>" (<n>×) — <one-line: what should be captured so this hits next time>

## Overdue follow-ups (open ≥14 days — from followups.md ledger)
- <YYYY-MM-DD> (<age>d): <item> — escalate or explicitly drop with a reason

## Graph health
- entities: <n>
- active facts: <n>
- invalidated (history): <n>
- cold entities (0 uses, >30d, not pinned, not recently mentioned): <n>
- pinned facts (timeless, archive-exempt): <n>
- archivable cold facts (eligible for cold-archive): <n>

## KB usage this week
- KB tool calls: <total_kb_calls> (search_nodes <n>, search_memory_facts <n>, get_episodes <n>, add_memory <n>)
- Utilization: <utilization_pct>% — <sessions_using_kb> of <sessions_total> sessions used the KB at least once
- Queries per session: <queries_per_session>
- Distinct projects touched: <distinct_projects>
- Hot entities (ever retrieved): <hot_entities> / <total_entities> (<hot_entity_pct>%)
- Digest spend: $<digest_total_usd> across <digest_runs> runs

If utilization < 20% or queries/session < 0.5, flag it in
"Suggested follow-ups" — Claude isn't pulling cumulative context, the
KB's mostly write-only, and the CLAUDE.md guidance probably needs
strengthening.

## Suggested follow-ups
- Anything concrete that should land as an ADR, a doc update, or a cleanup task.
  Keep to ≤3 items. Every item here MUST also be appended to the followups.md
  ledger (step 2g) — a follow-up that isn't in the ledger doesn't exist.
- Do NOT re-suggest an item that is already open in the ledger; it belongs in
  "Overdue follow-ups" instead.
- If cold entities is high: recommend `make kb-categorize CONFIRM=yes` to protect
  timeless knowledge, then `make consolidator-run` to dedup exact-name duplicates
  (NOT blanket deletion — 95% of "cold" entities are real domain knowledge).
- If lessons_captured is empty 2+ weeks in a row: the librarian prompt or
  the Stop-hook nudge may need tuning; link to docs/DATA-LIFECYCLE.md.

## Bottom-line
<Two-sentence summary of the week's work posture: what advanced, what
blocked, what needs attention next week.>
```

If the week had <5 sessions, shorten sections proportionally but keep
the "Graph health" + "Bottom-line" sections so the user can still
spot-check the KB was consulted.

## Step 4 — close the run log

```bash
FACTS=$(wc -l < "$REPORT" | tr -d ' ')
bash ~/.claude/graphiti/bin/scheduled_task_log.sh end kb-weekly-digest success \
  --report="$REPORT" --report_lines="$FACTS" --window="${WEEK_START}..${WEEK_END}"
```

On mid-run failure:

```bash
bash ~/.claude/graphiti/bin/scheduled_task_log.sh end kb-weekly-digest failure \
  --error='<short reason>'
```

## Guardrails

- Read-only. No KB mutations.
- Cap total runtime to ~10 minutes.
- If Neo4j or the MCP is unreachable, log the failure and exit cleanly
  — do NOT try to repair the KB.
- Don't open PRs or edit any tracked source file. Only write to
  `$REPORT`, the followups.md ledger, and the rollup/dated logs.
