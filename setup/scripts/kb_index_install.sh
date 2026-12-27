#!/usr/bin/env bash
# Create Neo4j vector indexes for the KB + stamp baseline timestamps.
# Idempotent — safe to run many times.
set -e
docker exec -i neo4j-graphiti cypher-shell -u neo4j -p graphiti-local-pw <<'CYPHER'
CREATE VECTOR INDEX entity_name_embedding IF NOT EXISTS
FOR (n:Entity) ON (n.name_embedding)
OPTIONS {indexConfig: {`vector.dimensions`: 1024, `vector.similarity_function`: 'cosine'}};

CREATE VECTOR INDEX edge_fact_embedding IF NOT EXISTS
FOR ()-[r:RELATES_TO]-() ON (r.fact_embedding)
OPTIONS {indexConfig: {`vector.dimensions`: 1024, `vector.similarity_function`: 'cosine'}};

MATCH (n:Entity) WHERE n.last_updated_at IS NULL
SET n.last_updated_at = coalesce(n.created_at, datetime()),
    n.usage_count = coalesce(n.usage_count, 0);

MATCH ()-[r:RELATES_TO]->() WHERE r.last_updated_at IS NULL
SET r.last_updated_at = coalesce(r.created_at, datetime()),
    r.usage_count = coalesce(r.usage_count, 0);
CYPHER
echo "✓ vector indexes + baseline timestamps"
