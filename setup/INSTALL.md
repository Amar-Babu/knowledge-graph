# Installation — from a clean machine

Assumes macOS with Docker, `uv`, Python 3.10+, Node, `jq`, `gh`, and the `claude` CLI logged in to a Claude subscription. `make doctor` checks these.

## 1. Clone this repo

```bash
git clone <this-repo> ~/Repositories/knowledge-graph
cd ~/Repositories/knowledge-graph/setup
```

## 2. Bootstrap

The clone must be at `~/Repositories/knowledge-graph`. `make install` creates
`~/.claude/graphiti/env.sh` only when it is missing; an existing one is never
updated.

```bash
make install                   # Neo4j, NeoDash, Graphiti, scripts, patches, hooks, MCP
$EDITOR ~/.claude/graphiti/env.sh   # set KB_VAULT_PATH
make kb-vault-init             # harvesting needs the vault
make verify
```

[BOOTSTRAP.md](./BOOTSTRAP.md) lists what each install step does.

## 3. Seed the repo skeletons (optional, recommended before backfill)

```bash
# One-time introspection per repo → creates Project/Technology/RelatedRepo/ADR
# skeleton nodes BEFORE session facts layer on top.
make seed-all                          # walk ~/Repositories/* and seed each
# or one at a time:
make seed-repo REPO=~/Repositories/my-service
```

## 4. Register the launchd agents (background ingestion + maintenance)

```bash
make harvest-pending-install           # Mon-Fri 08:29 — catch force-terminated sessions
make briefings-install                 # Mon-Fri 08:53 — refresh per-project briefings
make pr-watcher-install                # Mon-Fri 10:07 — PR review comments via gh
make backup-install                    # Wed 11:23 — Neo4j volume tarball
make consolidator-install              # Fri 13:07 — entity merge + noise archive + synthesis
make vault-sweep-install               # Mon-Fri 12:15 — reconcile graph with vault
make kb-metrics-snapshot-install       # Sun 23:42 — metrics snapshot
make digests-install                   # Mon-Fri 09:03 daily + Mon 09:07 weekly digests
```

### Verifying the install

```bash
make verify
```

All checks should show ✓: Neo4j, NeoDash, the MCP connection, the SessionStart/SessionEnd hooks, the schema indexes and the model smoke test.

## Start / restart on boot (macOS)

Both Docker containers use `--restart unless-stopped`, so as long as Docker
Desktop starts at login, Neo4j and NeoDash come back automatically.

To make Docker Desktop start on login, open it → Settings → General →
"Start Docker Desktop when you sign in to your computer".

The Graphiti MCP server is **stdio**, so Claude Code spawns it as a child
process every session. No daemon to start or supervise.

### Manual start after a restart (if needed)

```bash
make up          # starts Neo4j + NeoDash if stopped
make status      # confirms everything is healthy
```

## Uninstall

```bash
make down        # stops containers (keeps data)
# run the matching *-uninstall target for each launchd agent you loaded
make nuke        # removes containers + Neo4j volumes + processed state
claude mcp remove graphiti-kb -s user
# then strip the ~/.claude/graphiti hook entries from ~/.claude/settings.json
```
