# KB Query UI

A local-only web UI for asking natural-language questions over the
Graphiti+Neo4j knowledge graph (`../docs/DATA-MODEL.md`) that accumulates
engineering learnings across Claude Code sessions, and for managing the
underlying database (status, backup/restore, export/import) without
touching `cypher-shell` or `make` targets by hand.

This is a **test feature** — a working MVP, not a hardened production
service. See "Security notes" below.

## Layout

```
ui/
  backend/     FastAPI app (this is what actually talks to Neo4j / Graphiti / Claude)
  frontend/    Vite + React + shadcn UI (see ui/frontend/README.md)
```

## Running it

```bash
make -C setup ui-install   # uv sync (backend) + npm install (frontend, if present)
make -C setup ui-build     # builds the frontend into ui/frontend/dist (backend serves it)
make -C setup ui-dev       # foreground, autoreload — for active development
# or, for a persistent background instance:
make -C setup ui-start     # background, PID-tracked, logs to state/ui-backend.log
make -C setup ui-status    # liveness + /api/health
make -C setup ui-logs      # tail the log
make -C setup ui-stop      # stop it
```

Once running: http://127.0.0.1:8787 (serves the built frontend at `/`, API
under `/api/*`). If you only built the backend so far, it still starts fine
in API-only mode — hit the endpoints directly or run the frontend's own
`npm run dev` (proxies `/api` to this backend).

## Configuration

Runtime KB config (Neo4j creds, models, embedder) comes from
`~/.claude/graphiti/env.sh` — the same file every other tool in this repo
uses. This UI never edits that file. See the root [README](../README.md) for
installing `env.sh`.

The UI's own settings (which Claude model answers questions, retrieval knobs,
the system pre-prompt) live in `~/.claude/graphiti/ui-config.yaml`,
auto-created with defaults on first run and editable either by hand or via
`GET/PUT /api/config` from the running UI itself. It's written with `0600`
permissions.

## What it does

- Ask questions grounded in the KB: retrieves facts + entities via
  Graphiti's hybrid search (superseded facts are not filtered out; each citation
  carries `invalid_at`), cites them (`[F1]`, `[F2]`, ...), and — per the
  system pre-prompt — explicitly says when something isn't covered rather
  than guessing.
- Switch the answering model between `haiku`, `sonnet` and `opus` on your Claude
  subscription, with a connectivity test.
- Inspect a single fact's provenance (source/target entities, supporting
  episode snippets).
- Check DB status (container, volume size, entity/fact/episode counts) and
  drive backup / restore / export / import / start / stop — all of which
  shell out to the existing `setup/Makefile` targets rather than
  reimplementing that logic.

## Security notes

- Binds to `127.0.0.1:8787` only — **never** exposed on `0.0.0.0`. Do not
  put this behind a reverse proxy or tunnel without adding auth first.
- No authentication, no rate limiting, no multi-tenant isolation. Anyone
  who can reach localhost on this machine can query the KB and trigger
  backup/restore/export/import/start/stop.
- Mutating DB endpoints (`backup`, `restore`, `import`, `start`, `stop`)
  require an explicit `confirm` field in the request body and reject
  (422/400) otherwise — this is the only safety gate; there's no undo
  beyond restoring from a prior backup.
- `ui-config.yaml` is written `chmod 600`, but Neo4j
  secrets stay in `env.sh` (never duplicated into this file).
