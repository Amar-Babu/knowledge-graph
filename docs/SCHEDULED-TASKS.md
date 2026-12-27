# Scheduled KB digests — launchd-driven, local, hardened

Two scheduled jobs that run on your machine, read the Graphiti KB via the
`graphiti-kb` MCP, and write human-readable digest notes into your
Obsidian vault. They run under **macOS launchd** (not Desktop scheduled
tasks — see note below) and include multi-layered cost guardrails so
they can't loop forever or drain your usage limit.

## Why launchd, not Desktop scheduled tasks

Earlier we tried Claude Code Desktop scheduled tasks. They turned out
to be forced-remote on this machine's build (Cowork) — remote tasks run
in an Anthropic-managed sandbox with no access to `localhost:7687`,
`~/.claude/graphiti/bin/`, or the Obsidian vault. Every run failed.

launchd is the right primitive:

- Runs on your machine with full local access (Neo4j, MCPs, vault)
- No Desktop app needed; fires whenever the machine is awake
- Same pattern as the other launchd agents (see
  [LAUNCHD-AGENTS.md](./LAUNCHD-AGENTS.md))
- Invokes headless `claude -p` → gets the same MCP registrations you use
  interactively, no duplication

## What each digest does

### `com.graphiti.kb-daily-digest` — Mon–Fri 09:03 local

Asks Claude Haiku to:

1. Query the KB for yesterday's Session / Decision / Problem / Solution /
   Lesson facts (on Mondays the window is Friday to Sunday)
2. Summarise into a one-page markdown report
3. Write to `~/Documents/Obsidian Vault/kb-daily/<YYYY-MM-DD>.md`
4. Append a success/failure line to the rollup log

If yesterday had zero session activity, the report is a one-liner
"No notable session activity." rather than an empty file.

### `com.graphiti.kb-weekly-digest` — Mon 09:07 local

Broader 7-day scan: projects touched, cross-project Topic bridges,
open Problems, Decisions, graph health stats, suggested follow-ups.

Output: `~/Documents/Obsidian Vault/kb-weekly/<YYYY-MM-DD>.md`

## Install

```bash
cd ~/Repositories/knowledge-graph/setup
make digests-install
```

This:

1. Renders `setup/templates/launchd/com.graphiti.kb-*-digest.plist` with
   your `$HOME` and copies them to `~/Library/LaunchAgents/`.
2. Calls `launchctl load -w` for both so they start firing at the next
   schedule and survive reboots.
3. Confirms via `launchctl list | grep graphiti.kb-`.

SKILL.md prompts must also be on disk:

```bash
make digests-sync      # copies setup/scheduled-tasks/*/SKILL.md → ~/.claude/scheduled-tasks/
```

## Guardrails — defense in depth

| # | Guardrail | Mechanism | Default | What it bounds |
|---|---|---|---|---|
| 1 | **API-equivalent cap per run** | `claude -p --max-budget-usd` | `$0.75` | Claude aborts mid-run when the total exceeds the cap |
| 2 | **Wall-clock timeout** | Watchdog process kills claude after N sec | `900 s` (15 min) | Stops a stuck/looping run even if the API call doesn't return |
| 3 | **Single-instance lock** | `mkdir`-based atomic lockfile | n/a | A second launchd fire exits quietly if the first is still running |
| 4 | **Neutral cwd** | `cd ~/.claude/graphiti` before claude -p | n/a | Keeps project CLAUDE.md and briefings out of the run |
| 5 | **Cost logging** | `--output-format json` → parse `total_cost_usd` | n/a | Every run's usage is recorded in rollup.log |
| 6 | **Weekly-spend alert** | `make kb-cost-report` | `$5/wk` | Highlights when the past-7-day total crosses the threshold |

The wrapper runs `claude -p` with `--dangerously-skip-permissions`, so the
SKILL.md prompt runs without approval prompts.

All knobs live in `~/.claude/graphiti/env.sh` and can be overridden ad
hoc at invocation:

```bash
DIGEST_MAX_USD=1.00 make kb-daily-run       # one-off higher cap
DIGEST_MODEL=sonnet make kb-daily-run   # override model
```

## Configuration — budget and runtime knobs

Every digest-related control is a single env var. Set it in
`~/.claude/graphiti/env.sh` for a permanent change, or export inline for
a one-off invocation.

| Env var | Default | What it does | When to change |
|---|---|---|---|
| `DIGEST_MODEL` | `haiku` | Model used for digest runs | Set to `sonnet` or `opus` for deeper cross-project synthesis at higher usage |
| `DIGEST_MAX_USD` | `0.75` | Hard dollar cap per run — passed to `claude -p --max-budget-usd`. Claude aborts mid-run when exceeded | Raise to 1.00-1.50 if you switched to Opus and runs budget-abort. Lower to 0.40 with Haiku + `--exclude-dynamic-system-prompt-sections` working well |
| `DIGEST_MAX_SECONDS` | `900` (15 min) | Wall-clock kill timer. Wrapper SIGKILLs claude + subprocesses past this | Increase if the weekly digest covers lots of projects and times out. Decrease to 600 if you want faster failure mode |
| `DIGEST_WEEKLY_ALERT_USD` | `5.00` | Threshold at which `make kb-cost-report` flags a warning for the past 7 days | Raise if you routinely run digests on demand. Lower for tighter cost vigilance |

### Per-run overrides

Every knob can also be overridden for a single invocation without
editing env.sh:

```bash
# one-off: use Opus this once
DIGEST_MODEL=opus DIGEST_MAX_USD=1.50 make kb-daily-run

# one-off: force a shorter timeout to test behaviour
DIGEST_MAX_SECONDS=120 make kb-weekly-run
```

### Reading the current configuration

```bash
source ~/.claude/graphiti/env.sh && env | grep ^DIGEST
```

```
DIGEST_MAX_USD=0.75
DIGEST_MAX_SECONDS=900
DIGEST_MODEL=haiku
DIGEST_WEEKLY_ALERT_USD=5.00
```

### Sanity-test the budget cap

If you want to prove the cap actually fires, set a ridiculously low
value and run once:

```bash
DIGEST_MAX_USD=0.05 make kb-daily-run
# rollup should show:
#   … | kb-daily-digest | budget_exceeded | --cost_usd=0.0527 …
```

This confirms the `claude -p --max-budget-usd` guardrail and the
wrapper's status classification logic are both live.

## Usage

Runs draw on your Claude subscription. `total_cost_usd` in the rollup log is the
API-equivalent figure the CLI reports, not a charge; the cap and the weekly
alert act on that figure. Each cold run loads the MCP tool surface and system
prompt, so keep the default `haiku` unless the digests lack quality.

## Inspecting runs

```bash
# Loaded launchd agents
launchctl list | grep graphiti.kb-

# Per-task last-status + today's run log tail
make kb-daily-status
make kb-weekly-status

# Aggregate usage — today / 7d / 30d / all-time
make kb-cost-report

# Full rollup log
tail -20 ~/.claude/graphiti/state/scheduled-tasks/rollup.log
```

Rollup-line format (machine-grep-able):

```
ISO8601 | task | status | --cost_usd=X --tokens_in=N --tokens_out=N --cache_tokens=N --seconds=N --exit=N
```

`status` values:

- `start` — agent fired
- `success` — run completed, report written
- `budget_exceeded` — dollar cap tripped; Claude returned `error_max_budget_usd`
- `timeout` — wall-clock watchdog SIGKILL'd claude
- `failure` — other non-zero exit
- `skipped` — concurrent run already in progress; this one exited quietly

## Running on demand

```bash
make kb-daily-run           # invoke wrapper once now (ignores schedule)
make kb-weekly-run
```

Both go through the same wrapper with the same guardrails, so
usage is logged and caps apply identically.

## Editing the prompts

Edit in the repo, then sync:

```bash
$EDITOR setup/scheduled-tasks/kb-daily-digest/SKILL.md
make digests-sync
```

Next scheduled fire picks up the new prompt. No restart needed.

The YAML frontmatter (`name`, `description`) is ignored by the wrapper —
the wrapper strips it and feeds only the body to `claude -p`.

## Uninstall

```bash
make kb-daily-uninstall
make kb-weekly-uninstall
```

Unloads the launchd agents; `~/Library/LaunchAgents/` plists remain on
disk so you can re-install later without repeating `digests-install`.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `budget_exceeded` every run | Cache floor + model combo exceeds cap | Raise `DIGEST_MAX_USD` in env.sh OR switch to lighter `DIGEST_MODEL=haiku` |
| `timeout` after 15 min | KB unreachable or MCP hung | `make status` — Neo4j running? `claude mcp list | grep graphiti-kb` — MCP Connected? |
| `skipped | reason='concurrent run'` | Previous run still going | Expected if a weekday cron fire overlaps a manual `make kb-daily-run` — safe |
| No rollup entry at all | launchd didn't fire | `launchctl list | grep graphiti.kb-` — loaded? Machine asleep at schedule time? |
| `failure | --exit=1` with no detail | Check the dated run log | `less ~/.claude/graphiti/state/scheduled-tasks/<task>/<date>.run.log` |
| Weekly spend alert | Past 7 days > `$DIGEST_WEEKLY_ALERT_USD` | Either expected (lots of manual runs) or runaway; investigate with `make kb-cost-report` |

## Related

- [LAUNCHD-AGENTS.md](./LAUNCHD-AGENTS.md) — all nine agents
- [FEATURES.md](./FEATURES.md#team-features) — what else the KB does
- [DATA-LIFECYCLE.md](./DATA-LIFECYCLE.md) — how facts are updated and
  when the background consolidator touches them
