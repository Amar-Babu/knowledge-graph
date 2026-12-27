#!/usr/bin/env bash
# kb_cleanup.sh — find and remove or archive bloatware from the Graphiti KB.
#
# Bloatware categories scanned (all scoped to the configured group_id):
#   1. Orphan entities      — Entity nodes with no RELATES_TO edges and no
#                              MENTIONS edges from any Episodic. Usually
#                              LLM-hallucinated one-offs the extraction
#                              pipeline created and then abandoned.
#   2. Duplicate sessions   — Entity nodes named 'session-<id>' that appear
#                              more than once (same short id, different uuid).
#                              Keeps the one with the most edges; DETACH DELETEs
#                              the rest.
#   3. Old invalidated      — RELATES_TO edges with invalid_at older than
#                              GC_DAYS (default 180). Complements `make kb-gc`.
#   4. Empty communities    — Community nodes with zero HAS_MEMBER edges.
#   5. Orphan episodes      — Episodic nodes with no HAS_EPISODE or MENTIONS
#                              edges (nothing references them).
#   6. Cold facts (opt-in)  — RELATES_TO edges with usage_count = 0 (never
#                              retrieved by Claude) AND created > COLD_AGE_DAYS
#                              AND NOT pinned.
#                              ARCHIVED (not deleted): sets invalid_at + reason
#                              'cold-archived'. The fact text and episodes[]
#                              provenance survive as a relearn pointer — nothing
#                              is ever lost. Pinned facts (pinned=true, set by
#                              make kb-categorize) are NEVER archived.
#                              OFF by default — pass COLD_FACTS=yes to scan,
#                              also CONFIRM=yes to archive.
#
# Dry-run by default. To actually mutate, pass CONFIRM=yes.
#
# Usage:
#   kb_cleanup.sh                     # dry-run: show counts + samples
#   CONFIRM=yes kb_cleanup.sh         # actually clean (categories 1-5)
#   GC_DAYS=90 CONFIRM=yes kb_cleanup.sh
#   COLD_FACTS=yes kb_cleanup.sh                 # ALSO scan cold facts (dry-run)
#   COLD_FACTS=yes CONFIRM=yes kb_cleanup.sh     # ALSO archive cold facts
#   COLD_FACTS=yes COLD_AGE_DAYS=30 kb_cleanup.sh
#
# Env:
#   NEO4J_PASSWORD     (required)
#   NEO4J_USER         (default: neo4j)
#   GRAPHITI_GROUP_ID  (default: claude_sessions_main)
#   GC_DAYS            (default: 180)
#   COLD_FACTS         set to "yes" to enable cold-fact category (default: off)
#   COLD_AGE_DAYS      (default: 60) — age threshold for cold-fact archive
#   CONFIRM            set to "yes" to actually mutate data

set -u

NEO4J_USER="${NEO4J_USER:-neo4j}"
NEO4J_PASSWORD="${NEO4J_PASSWORD:-graphiti-local-pw}"
GID="${GRAPHITI_GROUP_ID:-claude_sessions_main}"
GC_DAYS="${GC_DAYS:-180}"
COLD_FACTS="${COLD_FACTS:-no}"
COLD_AGE_DAYS="${COLD_AGE_DAYS:-60}"
CONFIRM="${CONFIRM:-no}"
CONTAINER="neo4j-graphiti"

cy() {
    docker exec -i "$CONTAINER" cypher-shell -u "$NEO4J_USER" -p "$NEO4J_PASSWORD" --format plain "$@" 2>&1 \
        | grep -vE 'notifications|IndexOrConstraint|^$'
}

# ── category-specific scans (dry-run or delete) ──────────────────────────

# Orphan entities
scan_orphan_entities() {
    echo "────────────────────────────────────────"
    echo "1. Orphan entities (no edges, group=$GID)"
    echo "────────────────────────────────────────"
    cy "MATCH (n:Entity {group_id:'$GID'}) WHERE NOT (n)-[:RELATES_TO]-() AND NOT (n)<-[:MENTIONS]-() RETURN count(n) AS orphan_entity_count;"
    echo ""
    echo "sample up to 10:"
    cy "MATCH (n:Entity {group_id:'$GID'}) WHERE NOT (n)-[:RELATES_TO]-() AND NOT (n)<-[:MENTIONS]-() RETURN n.name AS name, n.created_at AS created ORDER BY created DESC LIMIT 10;"
}

delete_orphan_entities() {
    cy "MATCH (n:Entity {group_id:'$GID'}) WHERE NOT (n)-[:RELATES_TO]-() AND NOT (n)<-[:MENTIONS]-() WITH n LIMIT 5000 DETACH DELETE n RETURN count(n) AS deleted;"
}

# Duplicate session entities (same name-prefix, multiple uuids)
scan_dup_sessions() {
    echo "────────────────────────────────────────"
    echo "2. Duplicate session entities (same name, >1 uuid)"
    echo "────────────────────────────────────────"
    cy "MATCH (n:Entity {group_id:'$GID'}) WHERE n.name STARTS WITH 'session-' WITH n.name AS nm, count(*) AS c WHERE c > 1 RETURN sum(c-1) AS extra_session_dups;"
    echo ""
    echo "sample up to 10 duplicated session names:"
    cy "MATCH (n:Entity {group_id:'$GID'}) WHERE n.name STARTS WITH 'session-' WITH n.name AS nm, count(*) AS c WHERE c > 1 RETURN nm, c ORDER BY c DESC LIMIT 10;"
}

delete_dup_sessions() {
    # For each duplicated session name, keep the highest-degree uuid, delete the rest.
    cy "
MATCH (n:Entity {group_id:'$GID'}) WHERE n.name STARTS WITH 'session-'
WITH n.name AS nm, collect({uuid: n.uuid, deg: count {(n)--()}}) AS dups
WHERE size(dups) > 1
WITH nm, dups,
     reduce(best = dups[0], d IN dups | CASE WHEN d.deg > best.deg THEN d ELSE best END) AS keep
UNWIND dups AS d
WITH d, keep
WHERE d.uuid <> keep.uuid
MATCH (x:Entity {uuid: d.uuid})
DETACH DELETE x
RETURN count(x) AS deleted;"
}

# Old invalidated facts
scan_old_invalidated() {
    echo "────────────────────────────────────────"
    echo "3. Invalidated facts older than $GC_DAYS days"
    echo "────────────────────────────────────────"
    cy "MATCH ()-[r:RELATES_TO {group_id:'$GID'}]->() WHERE r.invalid_at IS NOT NULL AND r.invalid_at < datetime() - duration({days:$GC_DAYS}) RETURN count(r) AS old_invalidated_fact_count;"
}

delete_old_invalidated() {
    cy "MATCH ()-[r:RELATES_TO {group_id:'$GID'}]->() WHERE r.invalid_at IS NOT NULL AND r.invalid_at < datetime() - duration({days:$GC_DAYS}) WITH r LIMIT 5000 DELETE r RETURN count(r) AS deleted;"
}

# Empty communities
scan_empty_communities() {
    echo "────────────────────────────────────────"
    echo "4. Empty community nodes"
    echo "────────────────────────────────────────"
    cy "MATCH (c:Community) WHERE NOT (c)-[:HAS_MEMBER]->() RETURN count(c) AS empty_community_count;"
}

delete_empty_communities() {
    cy "MATCH (c:Community) WHERE NOT (c)-[:HAS_MEMBER]->() DETACH DELETE c RETURN count(c) AS deleted;"
}

# Cold facts — opt-in. Facts that have been in the KB > COLD_AGE_DAYS and
# have NEVER been retrieved by Claude (usage_count = 0 OR null) and are not
# pinned (pinned = true, set by make kb-categorize for timeless knowledge).
# ARCHIVED (not deleted): sets invalid_at + invalid_reason='cold-archived'.
# The fact text and episodes[] provenance survive as a relearn pointer.
scan_cold_facts() {
    echo "────────────────────────────────────────"
    echo "6. Cold facts (archivable: not pinned, usage_count=0, age > $COLD_AGE_DAYS days)"
    echo "────────────────────────────────────────"
    cy "MATCH ()-[r:RELATES_TO {group_id:'$GID'}]->() WHERE r.invalid_at IS NULL AND coalesce(r.usage_count, 0) = 0 AND r.created_at < datetime() - duration({days:$COLD_AGE_DAYS}) AND coalesce(r.pinned, false) = false RETURN count(r) AS archivable_cold_fact_count;"
    echo ""
    echo "  (pinned timeless facts excluded from above — will never be archived)"
    cy "MATCH ()-[r:RELATES_TO {group_id:'$GID'}]->() WHERE r.invalid_at IS NULL AND coalesce(r.pinned, false) = true RETURN count(r) AS pinned_fact_count;"
    echo ""
    echo "sample up to 10 oldest archivable cold facts:"
    cy "MATCH ()-[r:RELATES_TO {group_id:'$GID'}]->() WHERE r.invalid_at IS NULL AND coalesce(r.usage_count, 0) = 0 AND r.created_at < datetime() - duration({days:$COLD_AGE_DAYS}) AND coalesce(r.pinned, false) = false RETURN substring(r.fact, 0, 100) AS fact_preview, r.created_at AS created ORDER BY created ASC LIMIT 10;"
    echo ""
    echo "Distribution by age bucket (helps tune COLD_AGE_DAYS):"
    cy "MATCH ()-[r:RELATES_TO {group_id:'$GID'}]->() WHERE r.invalid_at IS NULL AND coalesce(r.usage_count, 0) = 0 AND coalesce(r.pinned, false) = false WITH duration.between(r.created_at, datetime()).days AS age_days RETURN CASE WHEN age_days < 7 THEN '0-7d' WHEN age_days < 30 THEN '7-30d' WHEN age_days < 60 THEN '30-60d' WHEN age_days < 180 THEN '60-180d' ELSE '180d+' END AS bucket, count(*) AS facts ORDER BY bucket;"
}

# Archive cold facts — sets invalid_at + reason but KEEPS fact text + episodes[].
# Pinned facts (timeless knowledge) are never touched.
archive_cold_facts() {
    cy "MATCH ()-[r:RELATES_TO {group_id:'$GID'}]->()
        WHERE r.invalid_at IS NULL
          AND coalesce(r.usage_count, 0) = 0
          AND r.created_at < datetime() - duration({days:$COLD_AGE_DAYS})
          AND coalesce(r.pinned, false) = false
        WITH r LIMIT 5000
        SET r.invalid_at = datetime(),
            r.invalid_reason = 'cold-archived',
            r.archived_at = datetime()
        RETURN count(r) AS archived;"
}

# Orphan episodes
scan_orphan_episodes() {
    echo "────────────────────────────────────────"
    echo "5. Orphan episodes (no HAS_EPISODE / MENTIONS)"
    echo "────────────────────────────────────────"
    cy "MATCH (e:Episodic {group_id:'$GID'}) WHERE NOT (e)<-[:HAS_EPISODE]-() AND NOT (e)-[:MENTIONS]->() RETURN count(e) AS orphan_episode_count;"
}

delete_orphan_episodes() {
    cy "MATCH (e:Episodic {group_id:'$GID'}) WHERE NOT (e)<-[:HAS_EPISODE]-() AND NOT (e)-[:MENTIONS]->() WITH e LIMIT 5000 DETACH DELETE e RETURN count(e) AS deleted;"
}

# ── main ──────────────────────────────────────────────────────────────

echo "KB cleanup — group_id='$GID', GC_DAYS=$GC_DAYS, COLD_FACTS=$COLD_FACTS (archive-not-delete)"
echo ""

scan_orphan_entities
echo ""
scan_dup_sessions
echo ""
scan_old_invalidated
echo ""
scan_empty_communities
echo ""
scan_orphan_episodes
echo ""
if [ "$COLD_FACTS" = "yes" ]; then
    scan_cold_facts
    echo ""
fi

if [ "$CONFIRM" != "yes" ]; then
    echo "────────────────────────────────────────"
    echo "DRY-RUN — no data changed."
    echo ""
    echo "To actually mutate, re-run with CONFIRM=yes:"
    echo "    make kb-cleanup CONFIRM=yes"
    echo ""
    echo "Tuning knobs:"
    echo "    GC_DAYS=N         (days of invalidated facts to keep; default 180)"
    echo "    COLD_FACTS=yes    (also scan/archive unread facts; default off — opt-in)"
    echo "    COLD_AGE_DAYS=N   (cold-fact age threshold; default 60)"
    echo ""
    echo "Note: cold facts are ARCHIVED (invalid_at stamped), never hard-deleted."
    echo "      Pinned facts (make kb-categorize) are never cold-eligible."
    exit 0
fi

echo "════════════════════════════════════════"
echo "MUTATING — CONFIRM=yes received."
echo "════════════════════════════════════════"
echo ""
echo "1. orphan entities:";    delete_orphan_entities
echo "2. duplicate sessions:"; delete_dup_sessions
echo "3. old invalidated:";    delete_old_invalidated
echo "4. empty communities:";  delete_empty_communities
echo "5. orphan episodes:";    delete_orphan_episodes
if [ "$COLD_FACTS" = "yes" ]; then
    echo "6. cold facts (archive, not delete):"; archive_cold_facts
fi
echo ""
echo "✓ cleanup complete."
echo ""
echo "Note: archived cold facts retain their fact text + episodes[] provenance"
echo "      as relearn pointers. They are excluded from active search results."
echo ""
echo "Recommendation: run 'make consolidator-run' to also collapse"
echo "near-duplicate entities that survived (semantic-similarity merge)."
