# Data model

Graphiti's underlying graph is Neo4j 5. This doc describes the schema
actually in use — labels, properties, edges, and indexes.

## Node labels

| Label | Purpose |
|---|---|
| `Entity` | Projects, technologies, people, problems, decisions and so on |
| `Episodic` | One per ingested item: vault file, `add_memory` call, PR review batch, repo skeleton |
| `Community` | Clusters with model summaries, rebuilt by `kb_synthesize.py` |
| `Saga` | Graphiti feature, not used by these scripts |

Typed entities (`Decision`, `Lesson`, …) are passed as `entity_types` by vault
indexing and by the MCP server (`config-local.yaml`); they appear as secondary
labels such as `:Decision:Entity`. Many entities stay plain `:Entity`.

## Core node properties

### `Entity`

| Property | Type | Stamped by | Purpose |
|---|---|---|---|
| `uuid` | string | Graphiti | Stable identifier |
| `name` | string | LLM | Human-readable canonical name |
| `summary` | string | LLM | 1-3 sentence description |
| `group_id` | string | harvester | `claude_sessions_main` by default (`GRAPHITI_GROUP_ID`) |
| `created_at` | datetime | Graphiti | When first extracted |
| `name_embedding` | 1024-d float[] | Graphiti | local `mxbai-embed-large-v1` via fastembed |
| `labels` | string[] | Graphiti | Custom entity types (Preference, Procedure, Project, Technology, Problem, Solution, Decision, Lesson, Requirement) — also written as secondary Neo4j labels (`:Decision:Entity`) so Cypher can filter with `MATCH (n:Decision)` |
| `last_updated_at` | datetime | consolidator merge, `kb-index-install` baseline, `kb_track_usage.py --update-entities` | Last change |
| `last_used_at` | datetime | MCP server patch (`usage_tracking_patch.py`) | When the entity was last returned by a `search_nodes`/`search_memory_facts` call |
| `usage_count` | int | MCP server patch (`usage_tracking_patch.py`) | Monotonic counter incremented each time the entity appears in a search result. **Not** incremented by the SessionStart hook, briefings, or digest reads. |
| `pinned` | bool | `make kb-categorize` / manual | If true, the fact/entity is exempt from cold-archiving and cold-entity metrics. Use for timeless knowledge (ADRs, gotchas, conventions). |
| `category` | string | `make kb-categorize` / harvester | Heuristic category: decision, lesson, convention, adr, workaround, requirement. |
| `contributor_id` | string | `kb_team_merge.py` | Intended contributor email; not currently stamped ([known issues](./FOLLOWUPS.md#known-issues)) |
| `shared_at` | datetime | `kb_team_merge.py` | Same caveat |
| `file_ref` | string? | `vault_harvester.py` / `vault_reindex.py` | Optional, vault-**relative** path (e.g. `repo/my-service.md`) to the markdown file this entity is backed by. Resolved against the configurable `KB_VAULT_PATH` base at read time, so it stays portable across machines with a different vault location. Stamped on entities touched by a vault episode that do not have one yet. |

#### Vault entity types (`kb_common.VAULT_ENTITY_TYPES`)

Vault pages carry a frontmatter `type:`:

| Type | Folder | Created by | Purpose |
|---|---|---|---|
| `repo` | `repo/` | seed script + live harvester | A real code repository — classified via the curated `repo-registry.yaml` (see below), **not** free-text keyword matching. Frontmatter includes an optional `product:` field linking it to a product page. |
| `product` | `product/` | **seed script only** | A top-level product grouping (e.g. Shop, Billing) with an overview + a linked list of its repos. Never created by the live harvester — product membership is a deliberate, curated decision made in `repo-registry.yaml`, not an LLM guess mid-session. |
| `architecture` | `architecture/` | seed script + live harvester | A cross-cutting system/pipeline spanning **multiple** repos (as opposed to a single repo's own internals, which lives in that repo's own Architecture section). `systems:` frontmatter records which registry repo slugs it concerns. The seed script auto-promotes a generic entity to this type when its facts strongly reference 2+ distinct registry repos together (`promote_to_architecture()`); the live harvester's librarian pass can also create these going forward. |
| `wiki` | `wiki/` | seed script + live harvester | A concept, term, or single-system topic — the catch-all for durable knowledge that isn't a repo/tool/person/decision/architecture. |
| `tool` | `tool/` | seed script + live harvester | Third-party software, a library, or vendor product. |
| `person` | `person/` | seed script + live harvester | A teammate: role, ownership areas, notes. |
| `decision` | `decision/` | seed script + live harvester | An ADR-style record: context, decision, why alternatives were rejected. |
| `fallback` | `_needs-review/` | seed script + live harvester | Couldn't be confidently classified — flagged for human triage rather than misfiled. |

**`repo-registry.yaml`** (`setup/templates/vault/repo-registry.yaml`,
installed copy-if-missing to `~/.claude/graphiti/graphiti/mcp_server/config/repo-registry.yaml` so manual
edits persist across `make install` re-runs) is the human-maintained
source of truth for repo→product mapping.

### `Episodic`

Harvesting creates one Episodic node per vault markdown file, with
`source_description = vault:<relative-path>@<content-sha256>` so
`vault_reindex.py` can detect changes. Raw transcript chunks are not ingested.
The table shows vault episodes; other sources use their own names.

| Property | Type | Purpose |
|---|---|---|
| `uuid` | string | Stable identifier |
| `name` | string | `vault:<relative-path>` for vault-backed episodes |
| `content` | string | The vault file's markdown content (frontmatter + body) |
| `source` | string | `text` for vault files |
| `source_description` | string | `vault:<relative-path>@<content-sha256>` — the hash is what `vault_reindex.sweep()` diffs against to detect a changed file |
| `valid_at` | datetime | The file's modification time |
| `group_id` | string | Same namespaces as Entity |
| `created_at` | datetime | Ingest time |

### `Community` (optional, populated by community-detection pass)

| Property | Type | Purpose |
|---|---|---|
| `uuid`, `name`, `group_id` | standard | |
| `summary` | string | LLM-generated description of the community's theme |

## Edges

| Edge | From → To | Purpose |
|---|---|---|
| `RELATES_TO` | `Entity` → `Entity` | The facts. Every fact has a natural-language `r.fact` property plus structured `r.name` (predicate) |
| `HAS_EPISODE` | `Entity` → `Episodic` | Links an entity back to the episodes that created it (provenance) |
| `MENTIONS` | `Episodic` → `Entity` | Same provenance, opposite direction |
| `NEXT_EPISODE` | `Episodic` → `Episodic` | Session-order chain within a single harvest |
| `HAS_MEMBER` | `Community` → `Entity` | Only present if community detection has run |

### `RELATES_TO` properties

| Property | Type | Purpose |
|---|---|---|
| `uuid` | string | Stable identifier |
| `name` | string | Predicate label (e.g., `USES`, `SOLVES`, `DECIDED`) |
| `fact` | string | Full natural-language fact statement |
| `fact_embedding` | 1024-d float[] | For hybrid/vector retrieval |
| `source_node_uuid`, `target_node_uuid` | string | Redundant edge metadata |
| `episodes` | string[] | List of Episodic UUIDs that support this fact |
| `group_id` | string | Namespace |
| `created_at`, `valid_at` | datetime | When the fact entered / became true |
| `invalid_at` | datetime? | When superseded (null = still active) |
| `invalid_reason` | string? | Set by these scripts: `ephemeral-narration`, `noise-archived: …`, `cold-archived`, `source-removed`, `consolidator stale sweep`. Empty when Graphiti supersedes a fact |
| `expired_at` | datetime? | Set by Graphiti |
| `category`, `pinned` | string?, bool? | Categorization; pinned facts are not noise- or cold-archived |
| `last_updated_at`, `last_used_at`, `usage_count` | | Same semantics as Entity |
| `contributor_id`, `shared_at` | | Teammate-import provenance |

## Indexes

`make kb-index-install` creates the two vector indexes; Graphiti
(`build_indices_and_constraints`) creates the rest:

| Name | Type | Target | Purpose |
|---|---|---|---|
| `entity_uuid` | RANGE | `Entity.uuid` | Fast lookup by id |
| `entity_group_id` | RANGE | `Entity.group_id` | Scope queries to a group |
| `entity_name_embedding` | **VECTOR** (1024d, cosine) | `Entity.name_embedding` | kNN entity search — the consolidator uses this |
| `node_name_and_summary` | **FULLTEXT** | `Entity.name, summary, group_id` | BM25-style text search |
| `name_entity_index` | RANGE | `Entity.name` | Exact name lookups |
| `created_at_entity_index` | RANGE | `Entity.created_at` | Temporal ordering |
| `relation_uuid`, `relation_group_id` | RANGE | `RELATES_TO.uuid/group_id` | Fact lookups |
| `edge_fact_embedding` | **VECTOR** (1024d, cosine) | `RELATES_TO.fact_embedding` | Semantic fact retrieval |
| `edge_name_and_fact` | **FULLTEXT** | `RELATES_TO.name, fact, group_id` | Keyword fact search |
| `name_edge_index`, `valid_at_edge_index`, `invalid_at_edge_index`, `expired_at_edge_index`, `created_at_edge_index` | RANGE | Various `RELATES_TO` properties | Time-travel queries |
| `episode_uuid`, `episode_group_id`, `valid_at_episodic_index`, `created_at_episodic_index` | RANGE | Episodic | Standard temporal + lookup |
| `episode_content` | FULLTEXT | `Episodic.content, source, source_description, group_id` | Raw-episode search |
| `has_episode_*`, `mention_*`, `next_episode_*` | RANGE | Provenance edges | Provenance traversal |

## Group-id namespacing

All nodes and edges carry `group_id`; the harvester uses
`claude_sessions_main`. See [TEAM-SHARING.md](./TEAM-SHARING.md) for how
imports behave.

```cypher
// Only personal
MATCH (n:Entity {group_id: 'claude_sessions_main'}) ...

// Several groups
MATCH (n:Entity) WHERE n.group_id IN ['claude_sessions_main', '<other_group>']
```

The MCP `search_nodes` / `search_memory_facts` tools accept an optional
`group_ids` param to scope.

## Transcript index (not in Neo4j)

`~/.claude/graphiti/state/transcripts.db` is a SQLite FTS5 table `turns(text,
session, project, ts, role)` of redacted transcript turns (first 4000 characters
of each), searched by `search_transcripts`.

## What's NOT in the schema

- No `type` column on RELATES_TO — the predicate is stored in `name` and
  `fact`. Queries filter by `fact CONTAINS 'decided'` or `name = 'DECIDED'`.
- No explicit `Session` sub-label — session entities are `:Entity` with
  `name STARTS WITH 'session-'`.
- No enforced typing: a `Ticket` or `Project` may be a plain `:Entity`.
- No hard FK integrity — stale `target_node_uuid` pointers can exist if
  entities were manually deleted. `make kb-cleanup` surfaces orphans.
