# Project status and open ideas

The pipeline described in [README.md](./README.md) is built. The original
rebuild task list is in git history.

## Open ideas

- Semantic entity collapse and conflict resolution across teammates' Cypher
  imports (the vault + git flow is the default sharing path, see
  [MAINTAIN.md](./MAINTAIN.md))
- Secret / privacy filter on Cypher exports (harvest input is redacted by
  `redact.py`; exports are not re-scanned)
- Attribution of facts to contributors at query time
- ADR-specific extraction pass (context / decision / consequences as fields)
- Archival of old `Episodic.content` bodies if disk space becomes a concern

## Preservation policy

- Invalidated facts are never deleted automatically; `make kb-gc GC_DAYS=N` and
  `make kb-cleanup CONFIRM=yes` are manual.
- The weekly consolidator only sets `invalid_at` on facts (it does delete
  duplicate entity nodes after moving their facts to the survivor).
