# Launchd agents — where they are, how to check status, past runs

The KB's background maintenance runs under macOS **launchd** — not
Claude Code Desktop's scheduled tasks. Nine agents. This page is the one-stop reference for finding, inspecting,
reloading, and debugging them.

> These are not visible in the Claude Desktop "Scheduled" page —
> that's a different system. See
> [SCHEDULED-TASKS.md](./SCHEDULED-TASKS.md) for the Desktop ones.

## The nine agents

`make install` renders all nine plists into `~/Library/LaunchAgents/`.

### Write-path (ingestion + maintenance) — 6 agents

| Agent | Schedule | What it does | Target to install / status |
|---|---|---|---|
| `com.graphiti.harvest-pending` | **Mon–Fri 08:29 local** | Walks `~/.claude/projects/` for unprocessed JSONLs, harvests force-terminated / orphaned sessions before the daily digest reads "yesterday" | `make harvest-pending-install` / `harvest-pending-status` |
| `com.graphiti.briefings` | **Mon–Fri 08:53 local** | Regenerates per-project briefing markdown used by the SessionStart hook | `make briefings-install` / `briefings-status` |
| `com.graphiti.pr-watcher` | **Mon–Fri 10:07 local** | Polls open PRs via `gh` and ingests new review comments into the KB | `make pr-watcher-install` / `pr-watcher-status` |
| `com.graphiti.backup` | **Wed 11:23 local** | Tars the Neo4j volume into `~/Repositories/knowledge-graph/backups/` | `make backup-install` / `backup-status` |
| `com.graphiti.consolidator` | **Fri 13:07 local** | Entity dedup, regex noise archive, then dossiers, communities and briefings. No staleness sweep or GC | `make consolidator-install` / `consolidator-status` |
| `com.graphiti.vault-sweep` | **Mon–Fri 12:15 local** | Content-hash reconciliation between `$KB_VAULT_PATH` and the graph (`vault_reindex.py sweep`) — catches manual Obsidian edits made outside the harvester pipeline | `make vault-sweep-install` / `vault-sweep-status` |

### Read-path (reporting) — 3 agents

| Agent | Schedule | What it does | Target to install / status |
|---|---|---|---|
| `com.graphiti.kb-daily-digest` | **Mon–Fri 09:03 local** | Headless `claude -p` on Haiku reads yesterday's KB facts, writes digest to `~/Documents/Obsidian Vault/kb-daily/<date>.md`. Multi-layer cost guardrails (see [SCHEDULED-TASKS.md](./SCHEDULED-TASKS.md)) | `make kb-daily-install` / `kb-daily-status` |
| `com.graphiti.kb-weekly-digest` | **Mon 09:07 local** | 7-day cross-project digest → `~/Documents/Obsidian Vault/kb-weekly/<date>.md`. Same guardrails | `make kb-weekly-install` / `kb-weekly-status` |
| `com.graphiti.kb-metrics-snapshot` | **Sun 23:42 local** | Appends `kb_metrics.sh` output to `kb_metrics_history.log` | `make kb-metrics-snapshot-install` / `kb-metrics-history` |

Install both digest agents in one go: `make digests-install`.

Apart from the metrics snapshot, all run on weekdays in business hours so the
laptop is likely awake.

The backup keeps every tarball unless `KB_BACKUP_KEEP=N` is set.

## On-disk locations

```
setup/templates/launchd/com.graphiti.*.plist   ← source of truth (in this repo)
                    │
                    │  `make _install-launchd` renders %HOME% → $HOME and copies to:
                    ▼
~/Library/LaunchAgents/com.graphiti.*.plist    ← what launchd actually reads

~/.claude/graphiti/bin/<script>                ← script the agent runs

~/.claude/graphiti/state/                      ← logs + reports (see below)
```

## Inspecting status

### Quick status — is it loaded and when did it last run?

```bash
cd ~/Repositories/knowledge-graph/setup
make pr-watcher-status
make consolidator-status
make backup-status
make briefings-status
```

Each target runs two things: `launchctl list | grep graphiti.<name>`
(shows loaded + exit code from last run) and a tail of the agent's
log file.

### All in one go

```bash
launchctl list | grep graphiti
```

Expected output when all nine are loaded:

```
-   0   com.graphiti.harvest-pending
-   0   com.graphiti.backup
-   0   com.graphiti.consolidator
-   0   com.graphiti.briefings
-   0   com.graphiti.pr-watcher
-   0   com.graphiti.vault-sweep
-   0   com.graphiti.kb-daily-digest
-   0   com.graphiti.kb-weekly-digest
-   0   com.graphiti.kb-metrics-snapshot
```

The middle column is the **last exit code** (`0` = success, `-` = not
yet run this session, anything else = failure). First column is PID
(blank when idle).

### Full descriptor — confirm the schedule is what you think

```bash
launchctl print gui/$(id -u)/com.graphiti.briefings
```

Look for a `calendar = { ... descriptor = { ... } }` block. The
`descriptor`s are the scheduled times. Example from a Mon-Fri agent:

```
descriptor = { "Minute" => 53, "Hour" => 8, "Weekday" => 1 }   ← Mon
descriptor = { "Minute" => 53, "Hour" => 8, "Weekday" => 2 }   ← Tue
... (Wed, Thu, Fri each produce one line)
```

## Log and run-history locations

Logs go to `~/.claude/graphiti/state/`. Each agent also has a `.stdout` /
`.stderr` pair there; the scripts write their real output to the files below.

| File | Produced by | Purpose |
|---|---|---|
| `harvest_pending.log` | `harvest_pending.sh` | Sessions harvested or failed |
| `hook-session-end.log` | SessionEnd hook | Per-session harvest output |
| `health.txt` | harvester | Present while the last harvest failed |
| `briefings.log` | briefings wrapper | Briefing regeneration |
| `pr_watcher.log` | pr-watcher wrapper | PR polling |
| `backup.log` | backup wrapper | One line per backup |
| `consolidator.log`, `synthesizer.log` | consolidator wrapper | Full run output |
| `consolidator_report.log` | `consolidator.py` | JSONL, one line of counts per run |
| `vault_sweep.log` | vault-sweep wrapper | Files indexed, unchanged, failed, deleted |
| `kb_metrics_history.log` | metrics snapshot | Weekly metrics |
| `backfill.log` | backfill | Ingest activity |
| `scheduled-tasks/rollup.log` | digest wrappers | One line per digest run with cost and tokens |
| `scheduled-tasks/<task>/<date>.run.log` | digest wrappers | Per-run log including model output |
| `scheduled-tasks/<task>/last-status` | digest wrappers | SUCCESS / FAILURE / TIMEOUT / BUDGET |

### Inspecting a specific agent's last run

```bash
# briefings — was the most recent refresh successful?
tail -50 ~/.claude/graphiti/state/briefings.log
tail -50 ~/.claude/graphiti/state/briefings.stderr

# pr-watcher — what did it do last time?
tail -80 ~/.claude/graphiti/state/pr_watcher.log

# backup — was a tarball produced?
ls -lht ~/Repositories/knowledge-graph/backups/ | head -5

# consolidator — historical run summary (one JSON line per run)
tail -10 ~/.claude/graphiti/state/consolidator_report.log
jq . ~/.claude/graphiti/state/consolidator_report.log | tail -40
```

### Finding when an agent actually fired

Log mtimes show when an agent last wrote:

```bash
stat -f "%Sm  %N" ~/.claude/graphiti/state/*.log
```

Example:

```
Apr 23 08:53:03 2026  briefings.log
Apr 23 10:07:12 2026  pr_watcher.log
```

For a longer history, `consolidator_report.log` is JSONL with
`started_at` / `ended_at` fields — grep it:

```bash
jq -r '[.started_at, "merged=\(.merged_entities)", "llm_failures=\(.llm_failures)"] | @tsv' \
    ~/.claude/graphiti/state/consolidator_report.log
```

## Managing the agents

```bash
# Install (render plist + launchctl load)
make briefings-install
make pr-watcher-install
make backup-install
make consolidator-install
make vault-sweep-install

# Uninstall (launchctl unload, doesn't delete the plist file)
make briefings-uninstall
make pr-watcher-uninstall
make backup-uninstall
make consolidator-uninstall
make vault-sweep-uninstall

# Run once manually (ignores schedule, useful for testing)
make briefings-refresh
make pr-watcher-run
make backup                          # creates a one-shot tarball
make consolidator-run
make kb-vault-sweep
```

### Re-loading after editing a plist

After editing `setup/templates/launchd/*.plist`, re-render and
re-load:

```bash
cd ~/Repositories/knowledge-graph/setup
make _install-launchd                # render %HOME% → $HOME
launchctl unload -w ~/Library/LaunchAgents/com.graphiti.<name>.plist
launchctl load -w ~/Library/LaunchAgents/com.graphiti.<name>.plist
```

The `-w` flag persists the load/unload across reboots.

## Troubleshooting

| Symptom | Check | Fix |
|---|---|---|
| Agent not running | `launchctl list \| grep graphiti` shows empty | `make <name>-install` |
| Last exit code non-zero | `launchctl list \| grep graphiti.<name>` shows e.g. `- 78` | Read `.stderr`, fix the underlying script, reload |
| Schedule wrong | `launchctl print gui/$(id -u)/com.graphiti.<name>` shows wrong descriptor | Edit plist, re-render, reload |
| Ran but nothing happened | `.stdout` empty, `.stderr` empty, no KB change | Agent was invoked but the script bailed early — add echo statements to the wrapper in `~/.claude/graphiti/bin/` |
| "Path: /usr/bin not found" style errors | `PATH` too narrow | Plist sets `PATH=~/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin` — adjust if your brew prefix differs |
| Agent runs too often or too rarely | Confirm the actual schedule | `launchctl print gui/$(id -u)/com.graphiti.<name>` — descriptor is authoritative |

### Common failures

- **Docker not running** → Neo4j unreachable → `briefings-refresh` errors
  out. Start Docker Desktop.
- **Login rejected or usage limit reached** → the consolidator report shows
  `llm_failures` above 0 and the run exits 1. Check `claude auth status`; the
  next run retries.
- **gh not authenticated** → `pr-watcher` returns "no PRs" forever.
  `gh auth status` to verify, `gh auth login` to repair.

## Why launchd and not Desktop scheduled tasks?

Launchd:
- Runs regardless of whether Claude Desktop is open
- No permission prompts, no stall-on-approval
- Simple CLI scripts → predictable cost
- Survives reboots without touching the Desktop app

Desktop scheduled tasks:
- Runs a full Claude session → expensive, approval-prompt risk
- Only fires when Desktop is open
- Right for tasks that need reasoning (digests, summaries)

**Both the write-path and read-path agents run under launchd.** We
previously considered Desktop scheduled tasks for the digests, but the
Cowork Desktop build forced all tasks remote, and remote tasks can't
reach `localhost:7687` or the vault. launchd gives us one consistent
mechanism.

See [SCHEDULED-TASKS.md](./SCHEDULED-TASKS.md) for the digest specifics
(guardrails, cost model, troubleshooting).
