# Explore — view existing KB data

Two places to look: **Neo4j Browser** at http://localhost:7474 for raw
Cypher + visual graph, and **NeoDash** at http://localhost:5005 for
dashboards. A dashboard template you can import is in
`templates/neodash-dashboard.json`.

Login (both): `neo4j` / `graphiti-local-pw`.

## Contents

1. [Shape of the graph](#1-shape-of-the-graph) — overview counts + labels
2. [Visual canvas queries](#2-visual-canvas-queries) — see the graph
3. [Entities](#3-entities-the-nouns) — all nouns
4. [Facts](#4-facts-the-verbs) — all verbs
5. [Vault pages](#5-vault-pages) — provenance
6. [Project-centric views](#6-project-centric-views)
7. [Cross-project bridges](#7-cross-project-bridges)
8. [Temporal](#8-temporal-queries-bi-temporal-bit)
9. [Usage & hot/cold entities](#9-usage--hotcold-entities)
10. [Staleness / invalidated facts](#10-staleness--invalidated-facts)
11. [Search (full-text + vector)](#11-search-full-text--vector)
12. [NeoDash dashboard](#12-neodash-dashboard-prebuilt)

---

## 1. Shape of the graph

```cypher
// Counts by label
MATCH (n) RETURN labels(n)[0] AS kind, count(*) AS count ORDER BY count DESC;
```

```cypher
// Relationship counts by type
MATCH ()-[r]->() RETURN type(r) AS rel, count(*) AS count ORDER BY count DESC;
```

```cypher
// Schema viz
CALL db.schema.visualization();
```

---

## 2. Visual canvas queries

```cypher
// Mixed sample
MATCH (n)-[r]->(m) RETURN n, r, m LIMIT 150;
```

```cypher
// Just Entity↔Entity (skip Episodic)
MATCH (a:Entity)-[r:RELATES_TO]->(b:Entity) RETURN a, r, b LIMIT 200;
```

```cypher
// Densest subgraph — 20 most-connected entities
MATCH (n:Entity)
WITH n, count { (n)--() } AS degree
ORDER BY degree DESC LIMIT 20
MATCH (n)-[r]-(m) RETURN n, r, m;
```

---

## 3. Entities (the nouns)

```cypher
// Recent entities
MATCH (n:Entity)
RETURN n.name, n.summary, n.group_id, n.created_at
ORDER BY n.created_at DESC LIMIT 50;
```

```cypher
// Entities by type (custom labels from Graphiti)
MATCH (n:Entity) RETURN labels(n) AS labels, count(*) AS c ORDER BY c DESC;
```

```cypher
// Find by name substring
MATCH (n:Entity)
WHERE toLower(n.name) CONTAINS 'scan'
RETURN n.name, n.summary LIMIT 25;
```

---

## 4. Facts (the verbs)

```cypher
// Recent facts, still active
MATCH ()-[r:RELATES_TO]->()
WHERE r.fact IS NOT NULL AND r.invalid_at IS NULL
RETURN r.fact, r.valid_at ORDER BY r.created_at DESC LIMIT 50;
```

```cypher
// Facts mentioning X
MATCH ()-[r:RELATES_TO]->()
WHERE r.fact CONTAINS 'my-service' AND r.invalid_at IS NULL
RETURN r.fact LIMIT 25;
```

---

## 5. Vault pages

Each indexed page is one episode named `vault:<path>`.

```cypher
// Indexed pages, newest first
MATCH (e:Episodic) WHERE e.name STARTS WITH 'vault:'
RETURN e.name, e.valid_at ORDER BY e.valid_at DESC LIMIT 30;
```

```cypher
// Entities mentioned by one page
MATCH (e:Episodic {name: 'vault:repo/knowledge-graph.md'})-[:MENTIONS]->(n)
RETURN e, n;
```

---

## 6. Project-centric views

```cypher
// Everything about one project (visual)
MATCH (p:Entity) WHERE toLower(p.name) = 'my-service'
MATCH (p)-[r:RELATES_TO]-(m)
RETURN p, r, m LIMIT 100;
```

---

## 7. Cross-project bridges

```cypher
// Technologies most-referenced across projects
MATCH (t:Entity)-[r:RELATES_TO]-()
WHERE r.fact =~ '(?i).*(uses|written in|imports|depends on).*'
RETURN t.name, count(*) AS mentions
ORDER BY mentions DESC LIMIT 15;
```

---

## 8. Temporal queries (bi-temporal bit)

```cypher
// Time-travel: what was known on Apr 1?
MATCH ()-[r:RELATES_TO]->()
WHERE r.valid_at <= datetime('2026-04-01T00:00:00Z')
  AND (r.invalid_at IS NULL OR r.invalid_at > datetime('2026-04-01T00:00:00Z'))
RETURN r.fact LIMIT 30;
```

```cypher
// Facts older than 30 days (staleness candidates)
MATCH ()-[r:RELATES_TO]->()
WHERE r.invalid_at IS NULL AND r.created_at < datetime() - duration({days: 30})
RETURN r.fact, r.created_at ORDER BY r.created_at ASC LIMIT 25;
```

---

## 9. Usage & hot/cold entities

Requires `last_used_at` / `usage_count` properties. These are incremented
**only** by the MCP server usage-tracking patch (`setup/patches/usage_tracking_patch.py`)
when `search_nodes` or `search_memory_facts` returns an entity/fact — NOT by the
SessionStart hook (which is a pure file read, no Neo4j calls) and NOT by
briefing/digest reads.

```cypher
// Hot entities — most retrieved
MATCH (n:Entity) WHERE n.usage_count > 0
RETURN n.name, n.usage_count AS uses, n.last_used_at AS last_used
ORDER BY uses DESC LIMIT 20;
```

```cypher
// Cold entities — never retrieved + >30d old
MATCH (n:Entity)
WHERE (n.usage_count IS NULL OR n.usage_count = 0)
  AND n.created_at < datetime() - duration({days: 30})
RETURN n.name, n.created_at ORDER BY n.created_at ASC LIMIT 50;
```

```cypher
// Most-retrieved facts
MATCH ()-[r:RELATES_TO]->()
WHERE r.usage_count > 0 AND r.fact IS NOT NULL
RETURN r.fact, r.usage_count AS uses
ORDER BY uses DESC LIMIT 20;
```

Or one command: `make kb-stats`

---

## 10. Staleness / invalidated facts

```cypher
// Facts that have been superseded
MATCH ()-[r:RELATES_TO]->()
WHERE r.invalid_at IS NOT NULL
RETURN r.fact, r.invalid_at, r.invalid_reason
ORDER BY r.invalid_at DESC LIMIT 30;
```

```cypher
// Invalidated-fact ratio (health metric)
MATCH ()-[r:RELATES_TO]->()
WITH count(r) AS total,
     sum(CASE WHEN r.invalid_at IS NOT NULL THEN 1 ELSE 0 END) AS invalidated
RETURN total, invalidated, (100.0 * invalidated / total) AS pct_stale;
```

Or: `make kb-stale-report`

---

## 11. Search (full-text + vector)

```cypher
// Full-text over entity names + summaries
CALL db.index.fulltext.queryNodes("node_name_and_summary", "caching DynamoDB")
YIELD node, score
RETURN node.name, node.summary, score
ORDER BY score DESC LIMIT 15;
```

```cypher
// Full-text over facts
CALL db.index.fulltext.queryRelationships("edge_name_and_fact", "authentication error")
YIELD relationship, score
RETURN relationship.fact, score ORDER BY score DESC LIMIT 20;
```

Vector (semantic) search is the Graphiti built-in — easier to use via the
MCP tool `mcp__graphiti-kb__search_nodes` in a Claude session than by
hand-writing Cypher.

---

## 12. NeoDash dashboard (prebuilt)

A starter dashboard is shipped at
`templates/neodash-dashboard.json`. To use:

1. Open http://localhost:5005
2. "New Dashboard"
3. Connection: `bolt` / `localhost` / `7687` / `neo4j` / `graphiti-local-pw`
4. Top-right menu → "Load Dashboard from file" → pick
   `templates/neodash-dashboard.json`

It includes panels for:

- Graph overview counts (nodes/edges by label)
- Hot entities (most-used)
- Cold entities (candidates for archival)
- Recent sessions and sessions per project (query `session-*` entities, which
  the harvester no longer creates)
- Invalidated-fact ratio (staleness health)
- Top topics (cross-project bridges)

Each panel is a Cypher query you can edit in-place.

## CLI one-liners (no browser)

```bash
# Run any cypher from your shell
docker exec -i neo4j-graphiti cypher-shell -u neo4j -p graphiti-local-pw \
  "MATCH (n:Entity) RETURN n.name LIMIT 10"

# Or via make
make kb-audit-project PROJECT=my-service
make kb-audit-recent
make kb-stats
make kb-hot N=30
make kb-cold
make kb-stale-report
```
