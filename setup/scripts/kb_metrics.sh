#!/usr/bin/env bash
# kb_metrics.sh — usage + effectiveness metrics for the Graphiti KB.
#
# Three sections: READ activity (from session JSONLs), WRITE activity
# (from Neo4j), and EFFECTIVENESS ratios derived from both.
#
# Used by:
#   - `make kb-metrics`            — operator on demand
#   - kb-weekly-digest SKILL.md    — embedded into the weekly digest
#
# Env knobs:
#   DAYS=7                window in days (default 7)
#   GROUP_ID=...          graphiti group_id (default claude_sessions_main)
#   FORMAT=text|json      output format (default text). json is one
#                         object suitable for downstream tooling.

set -u

DAYS="${DAYS:-7}"
GROUP_ID="${GROUP_ID:-claude_sessions_main}"
FORMAT="${FORMAT:-text}"
# Cold-age threshold: must match kb_cleanup.sh COLD_AGE_DAYS default (60d)
# so the "archivable" count in metrics matches what cleanup would actually touch.
# Override with COLD_AGE_DAYS=30 to see the broader 30d set.
COLD_AGE_DAYS="${COLD_AGE_DAYS:-60}"
PROJECTS_DIR="$HOME/.claude/projects"
ROLLUP="$HOME/.claude/graphiti/state/scheduled-tasks/rollup.log"
NEO4J_PASS="${NEO4J_PASSWORD:-graphiti-local-pw}"

cy() {
    docker exec -i neo4j-graphiti cypher-shell \
        -u "${NEO4J_USER:-neo4j}" -p "$NEO4J_PASS" --format plain "$@" 2>/dev/null \
        | tail -n +2 | grep -vE '^$|notifications|IndexOrConstraint'
}

# ── READ metrics: count tool calls in session JSONLs from last DAYS days ─
count_calls() {
    local pattern="$1"
    find "$PROJECTS_DIR" -mindepth 2 -maxdepth 2 -name '*.jsonl' \
        -mtime "-${DAYS}" 2>/dev/null \
        | xargs grep -ho "$pattern" 2>/dev/null \
        | wc -l | tr -d ' '
}

count_sessions_in_window() {
    find "$PROJECTS_DIR" -mindepth 2 -maxdepth 2 -name '*.jsonl' \
        -mtime "-${DAYS}" 2>/dev/null | wc -l | tr -d ' '
}

count_sessions_using_kb() {
    # session JSONLs that contain at least one mcp__graphiti-kb__ call
    find "$PROJECTS_DIR" -mindepth 2 -maxdepth 2 -name '*.jsonl' \
        -mtime "-${DAYS}" 2>/dev/null \
        | xargs grep -l 'mcp__graphiti-kb__' 2>/dev/null \
        | wc -l | tr -d ' '
}

NODES_CALLS=$(count_calls 'mcp__graphiti-kb__search_nodes')
FACTS_CALLS=$(count_calls 'mcp__graphiti-kb__search_memory_facts')
EPISODES_CALLS=$(count_calls 'mcp__graphiti-kb__get_episodes')
ADD_MEMORY_CALLS=$(count_calls 'mcp__graphiti-kb__add_memory')
TOTAL_KB_CALLS=$((NODES_CALLS + FACTS_CALLS + EPISODES_CALLS + ADD_MEMORY_CALLS))
SESSIONS_TOTAL=$(count_sessions_in_window)
SESSIONS_USING_KB=$(count_sessions_using_kb)

# ── WRITE metrics: from Neo4j ────────────────────────────────────────────
NEW_EPISODES=$(cy "MATCH (e:Episodic {group_id:'$GROUP_ID'}) WHERE e.created_at >= datetime() - duration({days:$DAYS}) RETURN count(e);")
NEW_ENTITIES=$(cy "MATCH (n:Entity {group_id:'$GROUP_ID'}) WHERE n.created_at >= datetime() - duration({days:$DAYS}) RETURN count(n);")
NEW_FACTS=$(cy "MATCH ()-[r:RELATES_TO {group_id:'$GROUP_ID'}]->() WHERE r.created_at >= datetime() - duration({days:$DAYS}) RETURN count(r);")
INVAL_FACTS=$(cy "MATCH ()-[r:RELATES_TO {group_id:'$GROUP_ID'}]->() WHERE r.invalid_at >= datetime() - duration({days:$DAYS}) RETURN count(r);")
DISTINCT_PROJECTS=$(cy "MATCH (e:Episodic {group_id:'$GROUP_ID'}) WHERE e.created_at >= datetime() - duration({days:$DAYS}) AND e.source_description CONTAINS ' in /' RETURN count(DISTINCT split(split(e.source_description,' in /')[1], ' on branch ')[0]);")

# Totals (lifetime)
TOTAL_ENTITIES=$(cy "MATCH (n:Entity {group_id:'$GROUP_ID'}) RETURN count(n);")
TOTAL_FACTS_ACTIVE=$(cy "MATCH ()-[r:RELATES_TO {group_id:'$GROUP_ID'}]->() WHERE r.invalid_at IS NULL RETURN count(r);")
TOTAL_FACTS_INVALID=$(cy "MATCH ()-[r:RELATES_TO {group_id:'$GROUP_ID'}]->() WHERE r.invalid_at IS NOT NULL RETURN count(r);")
HOT_ENTITIES=$(cy "MATCH (n:Entity {group_id:'$GROUP_ID'}) WHERE n.usage_count > 0 RETURN count(n);")
# Cold = never search-returned AND created >COLD_AGE_DAYS ago AND not pinned AND not recently
# mentioned in a session episode (mentioned in last 30d of transcripts counts as "in use"
# even if never directly searched). Pinned entities are excluded because they represent
# timeless knowledge that is cold-ineligible by policy.
# COLD_AGE_DAYS must match kb_cleanup.sh COLD_AGE_DAYS (default 60) to avoid overstating
# the archivable count in the digest.
COLD_ENTITIES=$(cy "MATCH (n:Entity {group_id:'$GROUP_ID'}) WHERE (n.usage_count IS NULL OR n.usage_count = 0) AND n.created_at < datetime() - duration({days:${COLD_AGE_DAYS}}) AND coalesce(n.pinned, false) = false AND NOT EXISTS { MATCH (e:Episodic {group_id:'$GROUP_ID'})-[:MENTIONS]->(n) WHERE e.created_at > datetime() - duration({days:30}) } RETURN count(n);")
# Archivable cold: subset of COLD that could be archived if kb-cleanup COLD_FACTS=yes runs.
# Does not include pinned facts — reported separately for clarity.
ARCHIVABLE_COLD_FACTS=$(cy "MATCH ()-[r:RELATES_TO {group_id:'$GROUP_ID'}]->() WHERE r.invalid_at IS NULL AND coalesce(r.usage_count,0)=0 AND r.created_at < datetime()-duration({days:${COLD_AGE_DAYS}}) AND coalesce(r.pinned,false)=false RETURN count(r);")
PINNED_FACTS=$(cy "MATCH ()-[r:RELATES_TO {group_id:'$GROUP_ID'}]->() WHERE coalesce(r.pinned,false)=true RETURN count(r);")

# Cost from rollup.log (digest spend across the window)
DIGEST_SPEND=0
DIGEST_RUNS=0
if [ -f "$ROLLUP" ]; then
    today=$(date -u +%F)
    cutoff=$(date -u -v-${DAYS}d +%F 2>/dev/null || date -u -d "${DAYS} days ago" +%F)
    DIGEST_SPEND=$(awk -F' \\| ' -v cutoff="$cutoff" '
        substr($1,1,10) >= cutoff && /cost_usd/ {
            for (i=4; i<=NF; i++) {
                n = split($i, p, /--/)
                for (j=1; j<=n; j++) {
                    if (p[j] ~ /^cost_usd=/) {
                        split(p[j], c, "=")
                        gsub(/ |[|]/, "", c[2])
                        if (c[2]+0 > 0) total += c[2]+0
                    }
                }
            }
        }
        END { printf "%.4f", total+0 }
    ' "$ROLLUP")
    DIGEST_RUNS=$(awk -F' \\| ' -v cutoff="$cutoff" '
        substr($1,1,10) >= cutoff && ($3 ~ /success|budget_exceeded|timeout|failure/) && /cost_usd/ { c++ }
        END { print c+0 }
    ' "$ROLLUP")
fi

# ── EFFECTIVENESS ratios ─────────────────────────────────────────────────
UTIL_PCT="0"
QUERIES_PER_SESSION="0"
if [ "$SESSIONS_TOTAL" != "0" ]; then
    UTIL_PCT=$(awk "BEGIN{printf \"%.1f\", ($SESSIONS_USING_KB/$SESSIONS_TOTAL)*100}")
    QUERIES_PER_SESSION=$(awk "BEGIN{printf \"%.2f\", $TOTAL_KB_CALLS/$SESSIONS_TOTAL}")
fi
HOT_PCT="0"
if [ "$TOTAL_ENTITIES" != "0" ]; then
    HOT_PCT=$(awk "BEGIN{printf \"%.1f\", ($HOT_ENTITIES/$TOTAL_ENTITIES)*100}")
fi

# ── output ────────────────────────────────────────────────────────────────
if [ "$FORMAT" = "json" ]; then
    cat <<EOF
{
  "window_days": $DAYS,
  "group_id": "$GROUP_ID",
  "read": {
    "search_nodes_calls":  $NODES_CALLS,
    "search_facts_calls":  $FACTS_CALLS,
    "get_episodes_calls":  $EPISODES_CALLS,
    "add_memory_calls":    $ADD_MEMORY_CALLS,
    "total_kb_calls":      $TOTAL_KB_CALLS,
    "sessions_total":      $SESSIONS_TOTAL,
    "sessions_using_kb":   $SESSIONS_USING_KB
  },
  "write": {
    "new_episodes":        ${NEW_EPISODES:-0},
    "new_entities":        ${NEW_ENTITIES:-0},
    "new_facts":           ${NEW_FACTS:-0},
    "invalidated_facts":   ${INVAL_FACTS:-0},
    "distinct_projects":   ${DISTINCT_PROJECTS:-0}
  },
  "lifetime": {
    "total_entities":      ${TOTAL_ENTITIES:-0},
    "active_facts":        ${TOTAL_FACTS_ACTIVE:-0},
    "invalidated_facts":   ${TOTAL_FACTS_INVALID:-0},
    "hot_entities":        ${HOT_ENTITIES:-0},
    "cold_entities":       ${COLD_ENTITIES:-0},
    "archivable_cold_facts": ${ARCHIVABLE_COLD_FACTS:-0},
    "pinned_facts":        ${PINNED_FACTS:-0}
  },
  "spend": {
    "digest_runs":         $DIGEST_RUNS,
    "digest_total_usd":    $DIGEST_SPEND
  },
  "effectiveness": {
    "utilization_pct":      $UTIL_PCT,
    "queries_per_session":  $QUERIES_PER_SESSION,
    "hot_entity_pct":       $HOT_PCT
  }
}
EOF
    exit 0
fi

# Human-readable text format
cat <<EOF
══════════════════════════════════════════════════════════════════════
KB metrics — last $DAYS days  (group_id=$GROUP_ID)
══════════════════════════════════════════════════════════════════════

READ activity (Claude querying the KB)
  search_nodes calls    $NODES_CALLS
  search_facts calls    $FACTS_CALLS
  get_episodes calls    $EPISODES_CALLS
  add_memory calls      $ADD_MEMORY_CALLS
  ─────────────────────
  total KB tool calls   $TOTAL_KB_CALLS
  sessions in window    $SESSIONS_TOTAL
  sessions using KB     $SESSIONS_USING_KB

WRITE activity (KB grew by)
  new episodes          ${NEW_EPISODES:-0}
  new entities          ${NEW_ENTITIES:-0}
  new facts             ${NEW_FACTS:-0}
  invalidated facts     ${INVAL_FACTS:-0}
  distinct projects     ${DISTINCT_PROJECTS:-0}

LIFETIME totals
  entities              ${TOTAL_ENTITIES:-0}
  active facts          ${TOTAL_FACTS_ACTIVE:-0}
  invalidated facts     ${TOTAL_FACTS_INVALID:-0}  (history)
  hot entities          ${HOT_ENTITIES:-0}  (usage_count > 0)
  cold entities         ${COLD_ENTITIES:-0}  (0 uses, >30d, not pinned, not recently mentioned)
  pinned facts          ${PINNED_FACTS:-0}   (timeless, cold-archive exempt)
  archivable cold facts ${ARCHIVABLE_COLD_FACTS:-0}  (eligible for kb-cleanup COLD_FACTS=yes)

DIGEST SPEND (last $DAYS days)
  runs                  $DIGEST_RUNS
  total cost            \$$DIGEST_SPEND

EFFECTIVENESS
  utilization rate      ${UTIL_PCT}%   ($SESSIONS_USING_KB / $SESSIONS_TOTAL sessions used the KB)
  queries per session   $QUERIES_PER_SESSION
  hot entity %          ${HOT_PCT}%    (entities ever retrieved / total)

──────────────────────────────────────────────────────────────────────
INTERPRETATION HINTS

  Utilization rate < 20%      Claude isn't querying — strengthen CLAUDE.md
                              guidance with concrete trigger phrases.

  queries/session < 0.5       Most sessions skip the KB. The MCP is
                              connected but guidance is too vague.

  hot entity % < 5%           Few entities ever retrieved — the KB may be
                              write-heavy / read-light, or the MCP usage-tracking
                              patch is not applied. Note: SessionStart hook does NOT
                              stamp usage_count; only interactive search_*/search_nodes
                              calls do (via the MCP server patch).

  invalidated > new_facts     Aggressive supersession. Sample stale facts
                              to verify they're really stale.

  distinct projects = 0/1     Single-repo activity — cross-project bridges
                              aren't yet being exercised.
══════════════════════════════════════════════════════════════════════
EOF
