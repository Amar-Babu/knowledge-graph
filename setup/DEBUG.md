# Debug guide

## Quick triage

```bash
cd ~/Repositories/knowledge-graph/setup
make status       # one-shot summary of every component
make logs-tail    # tail harvester + backfill logs
```

## Symptom → check → fix

### `claude mcp list` shows `graphiti-kb` as ✗ (red)

| Check | Command | Fix |
|---|---|---|
| Wrapper present and executable? | `ls -la ~/.claude/graphiti/bin/graphiti-mcp-stdio` | `make _install-scripts` |
| `env.sh` present? | `ls ~/.claude/graphiti/env.sh` | `make _install-scripts` (creates it only when missing; an existing one is never updated) |
| Neo4j reachable? | `docker ps --filter name=neo4j-graphiti` | `docker start neo4j-graphiti` |
| Claude login valid? | `claude auth status` | Run `claude` and log in |
| `uv sync` worked? | `cd ~/.claude/graphiti/graphiti/mcp_server && uv run python -c "import graphiti_core; print('ok')"` | Re-run `uv sync` |
| Debug directly | `~/.claude/graphiti/bin/graphiti-mcp-stdio` (should print JSON-RPC initialize) | Inspect stderr |

### SessionStart hook does nothing

The hook only prints the pre-computed briefing,
`~/.claude/graphiti/state/briefings/<project>.md` (plus a warning if harvesting
failed or the token is expiring). No file and no warning means no output.

```bash
echo '{"cwd":"'$PWD'"}' | bash ~/.claude/graphiti/bin/hook-session-start.sh
make briefings-refresh
jq '.hooks.SessionStart' ~/.claude/settings.json
```

### SessionEnd hook doesn't ingest

The hook is `async: true` so it never blocks session close. Output goes to
`~/.claude/graphiti/state/hook-session-end.log`.

```bash
tail -50 ~/.claude/graphiti/state/hook-session-end.log
```

Common issues:

- **transcript not found** — the hook uses `transcript_path`, else searches
  `~/.claude/projects/` by session id. Harvest it directly:
  `make harvest-session PATH_=<jsonl>`

- **Login rejected or usage limit reached** — check `claude auth status`.
  The last failure is in `~/.claude/graphiti/state/health.txt`; the session stays
  unprocessed and `make harvest-pending-run` retries it.

- **vault path does not exist** — set `KB_VAULT_PATH` in `env.sh` and run
  `make kb-vault-init`.

### Backfill has stalled / stopped

```bash
tail -f ~/.claude/graphiti/state/backfill.stdout
tail -f ~/.claude/graphiti/state/backfill.log
```

Resume from where it stopped — the processed-sessions state file acts as a
bookmark:

```bash
cat ~/.claude/graphiti/state/processed.txt | wc -l   # how many are done
nohup bash ~/.claude/graphiti/bin/backfill_all.sh \
  > ~/.claude/graphiti/state/backfill.stdout 2>&1 &
disown
```

Use `--limit N` or `--recent DAYS` to bound the next run.

### Neo4j Browser can't log in

- URL: http://localhost:7474/
- Connect URL: `bolt://localhost:7687`
- Auth: `neo4j` / `graphiti-local-pw`

If the browser sees `neo4j://` instead of `bolt://`, change the protocol to
`bolt://` — Docker networking doesn't route the routing driver.

### NeoDash shows "Could not perform discovery. No routing servers available"

This is the most common NeoDash connection error. It happens because NeoDash
defaults to the `neo4j://` protocol, which performs cluster routing discovery.
Neo4j **Community** Edition doesn't support routing — use `bolt://` instead.

Correct connection settings:

| Field | Value |
|---|---|
| **Protocol** | **`bolt`** (NOT `neo4j`, NOT `neo4j+s`) |
| Host | `neo4j-graphiti` (if on shared Docker network) OR `host.docker.internal` |
| Port | `7687` |
| Username | `neo4j` |
| Password | `graphiti-local-pw` |
| Database | `neo4j` |

If your containers aren't on a shared network (`make install` should have set
this up, but verify):

```bash
docker network create graphiti-net 2>/dev/null
docker network connect graphiti-net neo4j-graphiti 2>/dev/null
docker network connect graphiti-net neodash 2>/dev/null
```

Then restart NeoDash (`docker restart neodash`) and use `neo4j-graphiti` as
the host.

### Prefer Neo4j Browser for exploration

For ad-hoc Cypher queries and graph exploration, open http://localhost:7474
(Neo4j Browser). It's built into Neo4j and has no container networking to
worry about. NeoDash's value is composing dashboards; for exploration,
Browser is faster and less fiddly.

### "No facts appear in SessionStart context"

1. **Project not ingested yet.** All sessions use the group
   `claude_sessions_main`. Search for the project with `search_nodes`.
2. **Name mismatch.** The hook derives the project from the git remote name,
   then the repo root, then the directory, and reads the briefing with that slug.
   Check `ls ~/.claude/graphiti/state/briefings/`.

## Useful Cypher (paste into Neo4j Browser)

```cypher
// Total sizing
MATCH (n) RETURN labels(n)[0] AS kind, count(*) AS count ORDER BY count DESC;

// Top entities
MATCH (n:Entity) RETURN n.name, n.summary ORDER BY n.created_at DESC LIMIT 20;

// Facts for a specific project
MATCH ()-[r:RELATES_TO {group_id:'claude_sessions_main'}]->()
WHERE r.fact CONTAINS 'my-service' AND r.invalid_at IS NULL
RETURN r.fact, r.valid_at ORDER BY r.valid_at DESC LIMIT 25;

// Lessons learned (entity type)
MATCH (n:Entity)
WHERE 'Lesson' IN labels(n)
RETURN n.name, n.summary LIMIT 50;

// Episode for one vault page
MATCH (e:Episodic)
WHERE e.name = 'vault:repo/knowledge-graph.md'
RETURN e;

// Find facts that were later invalidated
MATCH ()-[r:RELATES_TO]->()
WHERE r.invalid_at IS NOT NULL
RETURN r.fact, r.valid_at, r.invalid_at LIMIT 25;

// Entities referenced in the most facts
MATCH (n:Entity)-[r:RELATES_TO]-()
RETURN n.name, count(r) AS fact_count
ORDER BY fact_count DESC LIMIT 20;
```

### Intent / topics missing from ingested sessions

The intent and topic calls are best-effort: if one fails, the session is still
harvested without them. Check:

```bash
grep "aux LLM call failed" ~/.claude/graphiti/state/hook-session-end.log | tail
```

Common cause: `TASK_MODEL_NAME` set to a model your subscription can't use.

### Facts not being superseded

If you expect a new session's facts to invalidate older contradictory
ones, but the old ones remain active:

1. Check that both facts are in the same `group_id` 
2. Check that the vault page was re-indexed (`indexed <path>` in the log)
3. Entity name mismatch: if old fact says "Redis cache" and new says
   "Redis caching" — they link to different Entity nodes, so no
   supersession. The consolidator job catches this weekly; trigger
   manually via `make consolidator-run`.

### PR watcher not ingesting reviews

```bash
# Is launchd happy?
launchctl list | grep graphiti.pr-watcher

# Manual run to debug
make pr-watcher-run
```

Common issues: `gh` CLI auth expired (`gh auth status`), PR list empty
(no PR URLs in entity summaries), rate-limited by GitHub API.

## Rate-limit / usage limits

Lower `SEMAPHORE_LIMIT` in `~/.claude/graphiti/env.sh`, or use fewer backfill
`WORKERS` (each parallel worker already runs with `SEMAPHORE_LIMIT=1`).

## Full reset

If the graph is in a bad state:

```bash
make nuke           # destroys containers, Neo4j volumes, processed state
make install        # recreates them (make up only starts existing containers)
make kb-reindex-vault CONFIRM=yes   # rebuild from the vault
```

## Claude Code crashes with `panic: Segmentation fault` on session start

Symptom: starting `claude --resume <id>` crashes with a Bun stack trace,
often pointing to `bun.report/1.3.x/...`.

Root cause: Bun's subprocess spawn + stdout capture has known edge cases.
Our original `hook-session-start.sh` ran 5 sequential `docker exec
cypher-shell` calls synchronously before returning. With Docker busy
(backfill in flight, MCP server active) or Neo4j slow, the hook's
subprocess chain hit a path that crashes Bun.

**The fix**: the SessionStart hook does no Docker or Neo4j work, only short
`git`/shell calls and a file read.
Expensive Neo4j queries happen asynchronously in
`briefing_generator.py`, pre-computed to
`~/.claude/graphiti/state/briefings/<project>.md`.
Refresh cadence:
- Mon-Fri 08:53 via launchd (`make briefings-install`)
- After every session close (SessionEnd hook refreshes the current project)
- After the weekly consolidator
- Manual: `make briefings-refresh`

**If the Bun crash recurs**:

1. `cp ~/.claude/settings.json.bak.<TS> ~/.claude/settings.json` to
   restore the known-good config, OR
2. Temporarily disable the hooks:
   ```bash
   python3 -c "import json, pathlib; p=pathlib.Path.home()/'.claude/settings.json'; s=json.loads(p.read_text()); s['hooks'].pop('SessionStart', None); s['hooks'].pop('SessionEnd', None); p.write_text(json.dumps(s, indent=2))"
   ```
3. File a Bun issue at https://bun.report/ with the crash URL — they are
   active on macOS subprocess-related crashes.

The MCP tools (`mcp__graphiti-kb__*`) still work independently of hooks.
