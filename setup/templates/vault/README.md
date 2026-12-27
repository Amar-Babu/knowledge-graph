# Vault templates

Templates for the Obsidian vault that serves as ground truth for the KB. When
the librarian pass meets a new entity, `vault_harvester.py` creates its page
from a built-in skeleton (`TEMPLATE_SKELETONS`) that mirrors these files; edit
both together.

## Types

- **repo.md** — a code repository: what it does, its architecture, and a
  rolling window of recently active branches.
- **product.md** — a top-level product grouping (e.g. Shop, Billing) with an
  overview + linked repos. **Registry/seed-script-only** (`make kb-vault-seed`) — the live
  harvester never creates one on its own; product membership is a
  deliberate, curated decision made in `repo-registry.yaml`, not an LLM
  guess mid-session.
- **architecture.md** — a cross-cutting system or pipeline that spans
  multiple repos (as opposed to a single repo's own internals, which
  belongs in that repo's own Architecture section). The seed script promotes
  generic entities that reference 2+ registry repos; the live harvester can
  also create one.
- **wiki.md** — a concept, term, or system that isn't itself a repo, tool,
  or person (e.g. "mTLS", "the ledger reconciliation flow").
- **tool.md** — third-party software or a vendor product the team uses.
- **person.md** — a teammate: role, ownership areas, working-style notes.
- **decision.md** — an ADR-style record of a decision, its context, and
  why alternatives were rejected.
- **fallback.md** — generic entry for entities the librarian pass couldn't
  confidently classify. Lives under `_needs-review/` until a human resolves
  it.

## Repo → product registry

`repo-registry.yaml` (this directory) is the curated, human-maintained
mapping from repo name → product (or `product: null` for real repos that
just aren't tied to a product, e.g. internal tooling/vendored forks). Only the
seed script (`vault_seed_from_graph.py`) reads it; the live harvester's LLM pass
does not. Installed copy-if-missing (see
`setup/Makefile`'s `_install-scripts`), so your edits persist across
`make install` re-runs.

## Adding a new type

If the librarian pass keeps routing a recognizable category of entity to
`fallback`, that's a signal to add a real template here rather than let
`_needs-review/` accumulate. Propose the new type + frontmatter schema in
this README first, then add the corresponding `<type>.md` template file.
Don't silently force new categories into `fallback` as a permanent home.
