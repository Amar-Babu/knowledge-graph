#!/usr/bin/env bash
# kb_categorize.sh — heuristic backfill: tag existing KB facts with
# a `category` property and set `pinned=true` for timeless knowledge.
#
# Background
# ----------
# All 4,910+ entities currently carry only the generic Neo4j label
# [:Entity].  Typed extraction (Decision/Lesson/Problem/…) is enabled
# going forward via HARVEST_ENTITY_TYPES in harvest_session.py, but the
# existing facts are untyped.  This script does a one-time (idempotent)
# pattern pass to classify what we have.
#
# What "pinned" means
# -------------------
# pinned=true exempts a fact from cold-fact archiving (kb_cleanup.sh
# category 6) and from the consolidator's cold-archive sweep.  It marks
# categorically-useful, time-independent knowledge — ADRs, hard-won
# gotchas, explicit conventions, long-lived decisions — that should be
# preserved even if never queried for months.
#
# Pattern categories and their `category` values
# -----------------------------------------------
#   decision   — "decided", "ADR", "chose … over", "architecture decision"
#   lesson     — "lesson", "gotcha", "learned", "non-obvious", "found that"
#   convention — "always", "never", "convention", "we use", "standard"
#   adr        — "from now on we", "we always", "we never", "policy"
#   workaround — "workaround", "had to", "fixed by", "trick"
#   requirement— "must", "required", "needs to", "must not"
#
# Pinned = any of: decision | lesson | convention | adr | workaround
# (requirements are often transient; not auto-pinned)
#
# All operations are SET-only (never DELETE).  Safe to re-run.
#
# Usage:
#   kb_categorize.sh               # dry-run: show counts by category
#   CONFIRM=yes kb_categorize.sh   # actually tag (idempotent)
#
# Env:
#   NEO4J_PASSWORD     (required)
#   NEO4J_USER         (default: neo4j)
#   GRAPHITI_GROUP_ID  (default: claude_sessions_main)
#   CONFIRM            set to "yes" to apply tags

set -u

NEO4J_USER="${NEO4J_USER:-neo4j}"
NEO4J_PASSWORD="${NEO4J_PASSWORD:-graphiti-local-pw}"
GID="${GRAPHITI_GROUP_ID:-claude_sessions_main}"
CONFIRM="${CONFIRM:-no}"
CONTAINER="neo4j-graphiti"

cy() {
    docker exec -i "$CONTAINER" cypher-shell -u "$NEO4J_USER" -p "$NEO4J_PASSWORD" \
        --format plain "$@" 2>&1 \
        | grep -vE 'notifications|IndexOrConstraint|^$'
}

# ── Pattern definitions ────────────────────────────────────────────────────

# Each entry: "category|pinned|cypher_regex"
# Java.util.regex (case-insensitive via (?i)).
# Note: \b word boundaries are consumed by bash expansion — use .*keyword.*
# patterns instead. Neo4j's =~ matches the full string, so anchoring with
# .* at start/end is required.
declare -a PATTERNS=(
    "decision|true|(?i).*(decided|architecture decision|chose .{1,30} over|we picked|selected .{1,20} because|ADR:).*"
    "lesson|true|(?i).*(lesson|gotcha|learned that|non.obvious|found that .{0,30}(fails|breaks|causes|requires)|took .{0,10}(min|hour).{0,10}to find).*"
    "convention|true|(?i).*(always (use|do|prefer|avoid)|never (use|do|set|commit|run)|convention|standard practice|we use |we always|we never).*"
    "adr|true|(?i).*(from now on we|going forward|policy:|ADR |our policy).*"
    "workaround|true|(?i).*(workaround|fixed by|patch required|not obvious|hacky|the trick|had to |force.{0,10}(restart|rebuild|reset)).*"
    "requirement|false|(?i).*(must be|must have|must not|is required|needs to be|has to be).*"
)

echo "KB categorize — group_id='$GID'"
echo ""
echo "Scanning existing facts for timeless-knowledge patterns…"
echo ""

# ── Dry-run: show per-category counts ─────────────────────────────────────

total_facts=$(cy "MATCH ()-[r:RELATES_TO {group_id:'$GID'}]->() WHERE r.invalid_at IS NULL RETURN count(r) AS c;" | grep -E '^[0-9]+$' | head -1)
already_pinned=$(cy "MATCH ()-[r:RELATES_TO {group_id:'$GID'}]->() WHERE coalesce(r.pinned,false)=true RETURN count(r) AS c;" | grep -E '^[0-9]+$' | head -1)
already_categorized=$(cy "MATCH ()-[r:RELATES_TO {group_id:'$GID'}]->() WHERE r.category IS NOT NULL RETURN count(r) AS c;" | grep -E '^[0-9]+$' | head -1)

echo "Active facts total:     ${total_facts:-?}"
echo "Already pinned:         ${already_pinned:-?}"
echo "Already categorized:    ${already_categorized:-?}"
echo ""

for entry in "${PATTERNS[@]}"; do
    IFS='|' read -r category pinned regex <<< "$entry"
    count=$(cy "MATCH ()-[r:RELATES_TO {group_id:'$GID'}]->() WHERE r.invalid_at IS NULL AND r.fact =~ '${regex}' RETURN count(r) AS c;" | grep -E '^[0-9]+$' | head -1)
    echo "  ${category} (pinned=${pinned}): ${count:-?} facts match"
done

echo ""

# ── Confirm guard ─────────────────────────────────────────────────────────

if [ "$CONFIRM" != "yes" ]; then
    echo "DRY-RUN — no data changed."
    echo ""
    echo "To apply category + pinned tags:"
    echo "    make kb-categorize CONFIRM=yes"
    echo ""
    echo "This is idempotent — re-running never overwrites manually-set values"
    echo "(it uses SET r.category = coalesce(r.category, '\$cat'))."
    exit 0
fi

echo "Applying category + pinned tags (CONFIRM=yes)…"
echo ""

# ── Apply each pattern ────────────────────────────────────────────────────

for entry in "${PATTERNS[@]}"; do
    IFS='|' read -r category pinned regex <<< "$entry"

    if [ "$pinned" = "true" ]; then
        tagged=$(cy "
MATCH ()-[r:RELATES_TO {group_id:'$GID'}]->()
WHERE r.invalid_at IS NULL
  AND r.fact =~ '${regex}'
WITH r LIMIT 10000
SET r.category = coalesce(r.category, '${category}'),
    r.pinned   = true
RETURN count(r) AS tagged;" | grep -E '^[0-9]+$' | head -1)
    else
        tagged=$(cy "
MATCH ()-[r:RELATES_TO {group_id:'$GID'}]->()
WHERE r.invalid_at IS NULL
  AND r.fact =~ '${regex}'
WITH r LIMIT 10000
SET r.category = coalesce(r.category, '${category}')
RETURN count(r) AS tagged;" | grep -E '^[0-9]+$' | head -1)
    fi
    echo "  ${category} (pinned=${pinned}): tagged ${tagged:-?}"
done

echo ""
final_pinned=$(cy "MATCH ()-[r:RELATES_TO {group_id:'$GID'}]->() WHERE coalesce(r.pinned,false)=true RETURN count(r) AS c;" | grep -E '^[0-9]+$' | head -1)
final_cat=$(cy "MATCH ()-[r:RELATES_TO {group_id:'$GID'}]->() WHERE r.category IS NOT NULL RETURN count(r) AS c;" | grep -E '^[0-9]+$' | head -1)
echo "✓ done."
echo "  Total pinned facts:    ${final_pinned:-?}"
echo "  Total categorized:     ${final_cat:-?}"
echo ""
echo "Pinned facts are exempt from cold-fact archiving (make kb-cleanup COLD_FACTS=yes)."
echo "Run 'make kb-metrics' to see updated cold-entity counts."
