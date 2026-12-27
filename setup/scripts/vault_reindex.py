#!/usr/bin/env python3
"""
Cache builder/invalidator for the vault-backed KB.

The Obsidian vault (setup/scripts/kb_common.vault_path()) is ground truth.
Graphiti/Neo4j is a REBUILDABLE INDEX over it: one Episodic node per vault
markdown file, keyed by `source_description = "vault:<rel-path>@<sha256>"`.
This module keeps that index in sync with the files on disk:

  index_file(path)  — (re)index a single file if its content hash changed.
  sweep()           — walk the whole vault, index_file() everything, and
                       drop episodes whose source file no longer exists.
  rebuild()         — wipe the group entirely and sweep() from scratch.
                       Backs `make kb-reindex-vault` and post-`git pull`
                       team sync (see setup/Makefile kb-vault-sync).

Usage:
    vault_reindex.py index <path-to-md>
    vault_reindex.py sweep
    vault_reindex.py rebuild
"""

from __future__ import annotations

# Must import BEFORE graphiti_core: patches json.dumps to handle neo4j.time types
import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).parent))
import _neo4j_json_patch  # noqa: F401

import argparse
import asyncio
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from graphiti_core import Graphiti  # type: ignore
from graphiti_core.nodes import EpisodeType  # type: ignore

import kb_common
from harvest_session import HARVEST_ENTITY_TYPES  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
log = logging.getLogger("vault_reindex")

NEO4J_DATABASE = os.environ.get("NEO4J_DATABASE", "neo4j")

build_client = kb_common.build_graphiti_client


async def _find_existing_episode(g: Graphiti, group_id: str, rel: str) -> dict | None:
    """Return {"uuid": ..., "source_description": ...} for the current vault
    episode at this relative path, if one exists (regardless of hash)."""
    async with g.driver.session(database=NEO4J_DATABASE) as s:
        res = await s.run(
            """
            MATCH (e:Episodic {group_id: $gid})
            WHERE e.source_description STARTS WITH $prefix
            RETURN e.uuid AS uuid, e.source_description AS source_description
            ORDER BY e.created_at DESC LIMIT 1
            """,
            {"gid": group_id, "prefix": f"vault:{rel}@"},
        )
        rec = await res.single()
        return dict(rec) if rec else None


async def _delete_episode(g: Graphiti, group_id: str, uuid: str, source_gone: bool = False) -> None:
    """Drop an episode, never its facts.

    A rewritten page is re-extracted by an LLM that rarely reproduces every
    earlier fact, so a missing source invalidates only when the page itself is gone.
    """
    async with g.driver.session(database=NEO4J_DATABASE) as s:
        await s.run(
            """
            MATCH ()-[r:RELATES_TO {group_id: $gid}]->()
            WHERE $uuid IN coalesce(r.episodes, [])
            SET r.episodes = [e IN r.episodes WHERE e <> $uuid]
            WITH r WHERE $gone AND size(r.episodes) = 0 AND r.invalid_at IS NULL
            SET r.invalid_at = datetime(), r.invalid_reason = 'source-removed'
            """,
            {"gid": group_id, "uuid": uuid, "gone": source_gone},
        )
        await s.run("MATCH (e:Episodic {uuid: $uuid}) DETACH DELETE e", {"uuid": uuid})


async def episode_uuid_for(g: Graphiti, group_id: str, rel: str) -> str | None:
    """Public lookup used by vault_harvester.py to collect the episode
    UUIDs it touched this session (for post-ingest fact scoping)."""
    existing = await _find_existing_episode(g, group_id, rel)
    return existing["uuid"] if existing else None


async def index_file(g: Graphiti, group_id: str, path: Path) -> str:
    """(Re)index a single vault file. Returns "indexed", "unchanged", or
    "failed" so callers (sweep()) can tally a summary."""
    rel = kb_common.rel_to_vault(path)
    current_hash = kb_common.content_hash(path)

    existing = await _find_existing_episode(g, group_id, rel)
    if existing and existing["source_description"] == f"vault:{rel}@{current_hash}":
        return "unchanged"

    try:
        body = path.read_text()
    except Exception as e:
        log.warning("failed to read %s: %s", path, e)
        return "failed"

    mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    try:
        result = await g.add_episode(
            name=f"vault:{rel}",
            episode_body=body,
            source=EpisodeType.text,
            source_description=f"vault:{rel}@{current_hash}",
            reference_time=mtime,
            group_id=group_id,
            entity_types=HARVEST_ENTITY_TYPES,
        )
    except Exception as e:
        log.warning("failed to index %s: %s", rel, e)
        return "failed"

    # Only after the replacement is in: a failed add must leave the old index intact.
    if existing:
        await _delete_episode(g, group_id, existing["uuid"])

    # Best-effort: stamp file_ref on entities this episode touched that
    # don't already carry one.
    node_uuids = [n.uuid for n in result.nodes]
    if node_uuids:
        async with g.driver.session(database=NEO4J_DATABASE) as s:
            await s.run(
                """
                MATCH (n:Entity {group_id: $gid})
                WHERE n.uuid IN $uuids AND (n.file_ref IS NULL OR n.file_ref = '')
                SET n.file_ref = $rel
                """,
                {"gid": group_id, "uuids": node_uuids, "rel": rel},
            )
    log.info("indexed %s (%d entities, %d facts)", rel, len(result.nodes), len(result.edges))
    return "indexed"


async def sweep(g: Graphiti, group_id: str) -> dict:
    """Walk the vault, index everything changed/new, and delete graph
    episodes whose backing file no longer exists on disk."""
    base = kb_common.vault_path()
    summary = {"indexed": 0, "unchanged": 0, "failed": 0, "deleted": 0}

    if base.exists():
        # Files are independent (keyed by their own path/hash) — index them
        # concurrently, bounded by SEMAPHORE_LIMIT (same convention
        # graphiti-core itself uses), rather than one at a time. This backs
        # the recurring vault-sweep launchd job, so wall-clock scales with
        # vault size if left sequential.
        sem = asyncio.Semaphore(int(os.environ.get("SEMAPHORE_LIMIT", "5")))

        async def _index(md: Path) -> str:
            async with sem:
                return await index_file(g, group_id, md)

        outcomes = await asyncio.gather(*(_index(md) for md in sorted(base.rglob("*.md"))))
        for outcome in outcomes:
            summary[outcome] = summary.get(outcome, 0) + 1

    async with g.driver.session(database=NEO4J_DATABASE) as s:
        res = await s.run(
            """
            MATCH (e:Episodic {group_id: $gid})
            WHERE e.source_description STARTS WITH 'vault:'
            RETURN e.uuid AS uuid, e.source_description AS source_description
            """,
            {"gid": group_id},
        )
        episodes = [dict(r) async for r in res]

    for ep in episodes:
        # source_description = "vault:<rel>@<hash>" — strip both markers.
        rel = ep["source_description"][len("vault:"):].rsplit("@", 1)[0]
        abs_path = kb_common.abs_from_vault(rel, base)
        if not abs_path.is_file():
            await _delete_episode(g, group_id, ep["uuid"], source_gone=True)
            summary["deleted"] += 1
            log.info("deleted orphaned episode for missing file %s", rel)

    log.info("sweep complete: %s", summary)
    return summary


async def prune_noise(g: Graphiti, group_id: str) -> dict:
    """Drop transcript-residue noise the vault model shouldn't carry:

      - `session-*` entities — extracted by the LLM from vault-file prose
        that happens to name a session id ("session-0f207a52 reviewed X").
        They're provenance artifacts of the retired transcript pipeline, not
        durable knowledge; the substantive entity on the other end of each
        "session did X" fact survives, only the session node + its provenance
        edges are removed.
      - orphan entities — left with no facts AND no episode mention (incl.
        any newly orphaned by the session removal above, hence the ordering).

    Deletes nodes, so it runs only via the `prune` subcommand. Idempotent.
    NOTE: entities are pruned, not on usage_count (the graph is a freshly
    rebuildable cache — usage_count is ~always 0 right after a rebuild, so it
    is NOT a safe prune signal here).
    """
    summary = {"session_entities": 0, "orphan_entities": 0}
    async with g.driver.session(database=NEO4J_DATABASE) as s:
        res = await s.run(
            """
            MATCH (n:Entity {group_id: $gid})
            WHERE n.name STARTS WITH 'session-'
            WITH n LIMIT 10000
            DETACH DELETE n
            RETURN count(n) AS n
            """,
            {"gid": group_id},
        )
        summary["session_entities"] = int((await res.single())["n"])
        res2 = await s.run(
            """
            MATCH (n:Entity {group_id: $gid})
            WHERE NOT (n)-[:RELATES_TO]-() AND NOT (n)<-[:MENTIONS]-()
            WITH n LIMIT 10000
            DETACH DELETE n
            RETURN count(n) AS n
            """,
            {"gid": group_id},
        )
        summary["orphan_entities"] = int((await res2.single())["n"])
    log.info("prune_noise: %s", summary)
    return summary


async def rebuild(g: Graphiti, group_id: str) -> dict:
    """Wipe the entire group and re-sweep from the vault files."""
    async with g.driver.session(database=NEO4J_DATABASE) as s:
        await s.run("MATCH (n {group_id: $gid}) DETACH DELETE n", {"gid": group_id})
    log.info("wiped group %s", group_id)
    await g.build_indices_and_constraints()
    return await sweep(g, group_id)


async def _run(args: argparse.Namespace) -> int:
    group_id = os.environ.get("GRAPHITI_GROUP_ID", "claude_sessions_main")
    g = build_client()
    try:
        await g.build_indices_and_constraints()
        if args.cmd == "index":
            outcome = await index_file(g, group_id, Path(args.path))
            log.info("index %s: %s", args.path, outcome)
        elif args.cmd == "sweep":
            await sweep(g, group_id)
        elif args.cmd == "rebuild":
            await rebuild(g, group_id)
        elif args.cmd == "prune":
            await prune_noise(g, group_id)
    finally:
        await g.close()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_index = sub.add_parser("index", help="(Re)index a single vault file")
    p_index.add_argument("path")

    sub.add_parser("sweep", help="Reconcile the graph against the vault (additive, no wipe)")
    sub.add_parser("rebuild", help="Wipe the group and rebuild the graph from the vault")
    sub.add_parser("prune", help="Drop session-* + orphan entities (transcript-residue noise)")

    args = ap.parse_args()
    return asyncio.run(_run(args))


if __name__ == "__main__":
    _sys.exit(main())
