#!/usr/bin/env python3
"""
Usage tracker — stamps last_used_at + usage_count on entities/facts that
were retrieved. Called from SessionStart hook, search wrappers, manual
queries.

Usage:
    # Stamp a list of entity UUIDs (from a Graphiti search result)
    kb_track_usage.py --entity-uuids u1 u2 u3

    # Stamp edge UUIDs (from search_facts)
    kb_track_usage.py --edge-uuids e1 e2 e3

    # Stamp by free-text match (e.g., SessionStart hook stamps by fact-contains)
    kb_track_usage.py --match-entities "my-service"
    kb_track_usage.py --match-facts "my-service"

    # Stamp last_updated_at on a list of entity uuids (called by harvester post-ingest)
    kb_track_usage.py --update-entities u1 u2

    # Read-only: print usage stats
    kb_track_usage.py --stats
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone

from neo4j import GraphDatabase  # type: ignore
import os


def driver():
    return GraphDatabase.driver(
        os.environ.get("NEO4J_URI", "bolt://localhost:7687"),
        auth=(os.environ.get("NEO4J_USER", "neo4j"),
              os.environ["NEO4J_PASSWORD"]),
    )


def stamp_used_by_uuids(d, label_or_rel: str, uuids: list[str]) -> int:
    """label_or_rel = 'Entity' or 'RELATES_TO'."""
    if not uuids:
        return 0
    if label_or_rel == "Entity":
        q = """
        MATCH (n:Entity)
        WHERE n.uuid IN $uuids
        SET n.last_used_at = datetime(),
            n.usage_count  = coalesce(n.usage_count, 0) + 1
        RETURN count(n) AS c
        """
    else:
        q = """
        MATCH ()-[r:RELATES_TO]->()
        WHERE r.uuid IN $uuids
        SET r.last_used_at = datetime(),
            r.usage_count  = coalesce(r.usage_count, 0) + 1
        RETURN count(r) AS c
        """
    with d.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        rec = s.run(q, uuids=uuids).single()
        return int(rec["c"]) if rec else 0


def stamp_used_by_match(d, what: str, needle: str, group_id: str) -> int:
    """Cheap full-text-ish stamp by substring match. `what` = 'entities' or 'facts'."""
    if what == "entities":
        q = """
        MATCH (n:Entity {group_id: $gid})
        WHERE toLower(n.name) CONTAINS toLower($needle)
           OR toLower(coalesce(n.summary, '')) CONTAINS toLower($needle)
        SET n.last_used_at = datetime(),
            n.usage_count  = coalesce(n.usage_count, 0) + 1
        RETURN count(n) AS c
        """
    else:
        q = """
        MATCH ()-[r:RELATES_TO {group_id: $gid}]->()
        WHERE r.fact IS NOT NULL
          AND toLower(r.fact) CONTAINS toLower($needle)
        SET r.last_used_at = datetime(),
            r.usage_count  = coalesce(r.usage_count, 0) + 1
        RETURN count(r) AS c
        """
    with d.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        rec = s.run(q, gid=group_id, needle=needle).single()
        return int(rec["c"]) if rec else 0


def stamp_updated_by_uuids(d, uuids: list[str]) -> int:
    if not uuids:
        return 0
    q = """
    MATCH (n:Entity)
    WHERE n.uuid IN $uuids
    SET n.last_updated_at = datetime()
    RETURN count(n) AS c
    """
    with d.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        rec = s.run(q, uuids=uuids).single()
        return int(rec["c"]) if rec else 0


def print_stats(d, group_id: str) -> None:
    with d.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        print("\n=== TOP 15 MOST-USED ENTITIES ===")
        res = s.run(
            """
            MATCH (n:Entity {group_id: $gid})
            WHERE n.usage_count IS NOT NULL
            RETURN n.name AS name, n.usage_count AS uses,
                   n.last_used_at AS last_used
            ORDER BY uses DESC LIMIT 15
            """,
            gid=group_id,
        )
        for r in res:
            print(f"  [{r['uses']:>3}]  {r['name']:<60s}  last_used={r['last_used']}")

        print("\n=== TOP 15 MOST-USED FACTS ===")
        res = s.run(
            """
            MATCH ()-[r:RELATES_TO {group_id: $gid}]->()
            WHERE r.usage_count IS NOT NULL AND r.fact IS NOT NULL
            RETURN r.fact AS fact, r.usage_count AS uses
            ORDER BY uses DESC LIMIT 15
            """,
            gid=group_id,
        )
        for r in res:
            print(f"  [{r['uses']:>3}]  {r['fact'][:100]}")

        print("\n=== COLD ENTITIES (never retrieved, older than 30d) ===")
        res = s.run(
            """
            MATCH (n:Entity {group_id: $gid})
            WHERE (n.usage_count IS NULL OR n.usage_count = 0)
              AND n.created_at < datetime() - duration({days: 30})
            RETURN count(n) AS c
            """,
            gid=group_id,
        )
        rec = res.single()
        print(f"  {rec['c']} entities" if rec else "  0 entities")

        print("\n=== RECENTLY UPDATED ENTITIES (last 24h) ===")
        res = s.run(
            """
            MATCH (n:Entity {group_id: $gid})
            WHERE n.last_updated_at > datetime() - duration({hours: 24})
            RETURN count(n) AS c
            """,
            gid=group_id,
        )
        rec = res.single()
        print(f"  {rec['c']} entities" if rec else "  0 entities")
        print()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--entity-uuids", nargs="*", help="Stamp last_used on these entity UUIDs")
    ap.add_argument("--edge-uuids", nargs="*", help="Stamp last_used on these RELATES_TO UUIDs")
    ap.add_argument("--match-entities", help="Stamp last_used on entities whose name/summary contains X")
    ap.add_argument("--match-facts", help="Stamp last_used on facts containing X")
    ap.add_argument("--update-entities", nargs="*", help="Stamp last_updated_at on these UUIDs")
    ap.add_argument("--stats", action="store_true", help="Print usage stats and exit")
    ap.add_argument("--group", default=None, help="Graphiti group_id")
    args = ap.parse_args()

    group_id = args.group or os.environ.get("GRAPHITI_GROUP_ID", "claude_sessions_main")
    d = driver()
    try:
        if args.stats:
            print_stats(d, group_id)
            return 0

        total = 0
        if args.entity_uuids:
            total += stamp_used_by_uuids(d, "Entity", args.entity_uuids)
        if args.edge_uuids:
            total += stamp_used_by_uuids(d, "RELATES_TO", args.edge_uuids)
        if args.match_entities:
            total += stamp_used_by_match(d, "entities", args.match_entities, group_id)
        if args.match_facts:
            total += stamp_used_by_match(d, "facts", args.match_facts, group_id)
        if args.update_entities:
            stamp_updated_by_uuids(d, args.update_entities)
        print(f"stamped {total} rows")
        return 0
    finally:
        d.close()


if __name__ == "__main__":
    sys.exit(main())
