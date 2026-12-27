#!/usr/bin/env python3
"""
Weekly consolidator — merges near-duplicate entities + invalidates stale facts.

By design the weekly auto-run does NOT garbage-collect invalidated facts.
Invalidated facts still have historical / time-travel value ("what was true
on Jan 1?") and are retained forever by default. To purge, run
`make kb-gc GC_DAYS=N` or `consolidator.py --gc` — both manual.

Scalable design:
  Pass 0 (exact-name dedup): deterministic, no LLM. Merges entities that share
    the exact same name+group_id — collapses trivial duplicates like
    'my-service' ×6 without cosine/LLM overhead. Runs every week.
  Pass 1 (entity merge): uses Neo4j VECTOR INDEX `entity_name_embedding`
    to do kNN per-entity instead of O(N²) all-pairs. Threshold 0.92 cosine.
    The task model confirms yes/no before merge.
  Pass 2 (staleness sweep, opt-in with --stale): samples facts proportional to active-fact count
    (min 50, max 500, default = total_active / 20). Higher-priority = older
    + never-used. Stale facts get `invalid_at` stamped but are NEVER deleted.
  Pass 2.5 (noise sweep): archives low-value facts — deterministic ephemera
    patterns (session narration like "Session X executed Y"), plus, only with
    --noise-only, an LLM value-judge over the coldest unpinned facts. ARCHIVE only
    (invalid_at + reason), never delete — reversible by clearing invalid_at.
  Pass 3 (GC, opt-in): hard-deletes invalidated facts older than
    GC_KEEP_DAYS. Skipped unless --gc is passed.

Runs weekly via launchd (without --gc). Manual: `consolidator.py [--gc | --noise-only]`.
"""

from __future__ import annotations

# Must import BEFORE graphiti_core: patches json.dumps to handle neo4j.time types
import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).parent))
import _neo4j_json_patch  # noqa: F401
import kb_common


import argparse
import asyncio
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from graphiti_core import Graphiti  # type: ignore

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
log = logging.getLogger("consolidate")

STATE_DIR = Path.home() / ".claude" / "graphiti" / "state"
REPORT_FILE = STATE_DIR / "consolidator_report.log"

# Merge knobs
SIM_THRESHOLD = 0.92
KNN_K = 5                  # top-k neighbors per entity
MERGE_LIMIT = 100          # hard cap per run

# Stale sweep knobs
STALE_SAMPLE_MIN = 50
STALE_SAMPLE_MAX = 500
STALE_SAMPLE_DIVISOR = 20   # total_active_facts / 20 = sample size
STALE_MIN_AGE_DAYS = 30

# GC knobs
GC_KEEP_DAYS = 90           # keep invalidated facts for this long, then purge

# Noise-sweep knobs
NOISE_JUDGE_MAX = int(os.environ.get("NOISE_JUDGE_MAX", "150"))   # LLM-judged facts per run
NOISE_MIN_AGE_DAYS = 30     # only judge facts old enough to have proven cold

VECTOR_INDEX_NAME = "entity_name_embedding"


def _task_model() -> str:
    return os.environ.get("TASK_MODEL_NAME", "haiku")


llm_failures = 0


def _chat(prompt: str) -> str:
    """Returns "" on failure, which every caller treats as "leave the data alone"."""
    global llm_failures
    try:
        return kb_common.chat(_task_model(), prompt)
    except kb_common.LLMError as e:
        llm_failures += 1
        log.warning("task LLM call failed: %s", e)
        return ""


# ── Pass 1: entity merge via vector-index kNN ─────────────────────────────


async def find_candidates_knn(g: Graphiti, group_id: str, limit: int) -> list[dict]:
    """For each entity, find its top-K nearest neighbor via the vector index.
    O(N × log N) vs the old O(N²) all-pairs."""
    pairs: list[dict] = []
    seen: set[tuple[str, str]] = set()
    async with g.driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        # Walk entities page-by-page; bail once we have MERGE_LIMIT candidates
        # above threshold. ORDER BY ensures determinism across runs.
        res = await s.run(
            """
            MATCH (a:Entity {group_id: $gid})
            WHERE a.name_embedding IS NOT NULL
            RETURN a.uuid AS uuid, a.name_embedding AS emb
            ORDER BY a.created_at DESC
            LIMIT 2000
            """,
            {"gid": group_id},
        )
        rows = [dict(rec) async for rec in res]

        for row in rows:
            if len(pairs) >= limit:
                break
            neighbors = await s.run(
                f"""
                CALL db.index.vector.queryNodes('{VECTOR_INDEX_NAME}', $k, $vec)
                YIELD node, score
                WHERE node.group_id = $gid AND node.uuid <> $self
                RETURN node.uuid AS uuid, node.name AS name,
                       node.summary AS summary, score
                """,
                {"k": KNN_K + 1, "vec": row["emb"], "gid": group_id, "self": row["uuid"]},
            )
            async for nrec in neighbors:
                score = float(nrec["score"])
                if score < SIM_THRESHOLD:
                    break  # kNN returns sorted by score desc
                key = tuple(sorted([row["uuid"], nrec["uuid"]]))
                if key in seen:
                    continue
                seen.add(key)
                # Lookup "a" side names — cheap by uuid
                info = await s.run(
                    "MATCH (a:Entity {uuid: $u}) RETURN a.name AS name, a.summary AS summary",
                    {"u": row["uuid"]},
                )
                a_rec = await info.single()
                pairs.append({
                    "a_uuid": row["uuid"],
                    "a_name": a_rec["name"] if a_rec else "",
                    "a_summary": a_rec["summary"] if a_rec else "",
                    "b_uuid": nrec["uuid"],
                    "b_name": nrec["name"],
                    "b_summary": nrec["summary"],
                    "sim": score,
                })
                if len(pairs) >= limit:
                    break
    return pairs


async def merge_entities(g: Graphiti, survivor: str, dup: str) -> None:
    """Re-point all RELATES_TO edges from dup → survivor, then delete dup.

    Rewritten to avoid the FOREACH MERGE {uuid: x.rel.uuid} pattern which
    Neo4j 5 rejects (property dot-access on collected map elements is not
    valid as a MERGE key in FOREACH). Instead we:
      1. Fetch outgoing/incoming edge properties in Python.
      2. DETACH DELETE dup (removes its original edges).
      3. CREATE new edges on the survivor with the original properties.
    """
    db = os.environ.get("NEO4J_DATABASE", "neo4j")
    async with g.driver.session(database=db) as s:
        # Collect outgoing edges: (properties dict, target uuid)
        res = await s.run(
            """
            MATCH (dup:Entity {uuid: $dup})-[r:RELATES_TO]->(tgt)
            WHERE tgt.uuid <> $surv
            RETURN properties(r) AS props, tgt.uuid AS tgt_uuid
            """,
            {"dup": dup, "surv": survivor},
        )
        out_edges = await res.values()

        # Collect incoming edges: (properties dict, source uuid)
        res = await s.run(
            """
            MATCH (src)-[r:RELATES_TO]->(dup:Entity {uuid: $dup})
            WHERE src.uuid <> $surv
            RETURN properties(r) AS props, src.uuid AS src_uuid
            """,
            {"dup": dup, "surv": survivor},
        )
        in_edges = await res.values()

        # Delete dup (and its original edges) before creating replacements.
        await s.run(
            "MATCH (dup:Entity {uuid: $dup}) DETACH DELETE dup",
            {"dup": dup},
        )

        # Re-create outgoing edges on survivor.
        for props, tgt_uuid in out_edges:
            if not props or not tgt_uuid:
                continue
            await s.run(
                """
                MATCH (surv:Entity {uuid: $surv}), (tgt:Entity {uuid: $tgt_uuid})
                CREATE (surv)-[newr:RELATES_TO]->(tgt)
                SET newr = $props
                """,
                {"surv": survivor, "tgt_uuid": tgt_uuid, "props": dict(props)},
            )

        # Re-create incoming edges to survivor.
        for props, src_uuid in in_edges:
            if not props or not src_uuid:
                continue
            await s.run(
                """
                MATCH (src:Entity {uuid: $src_uuid}), (surv:Entity {uuid: $surv})
                CREATE (src)-[newr:RELATES_TO]->(surv)
                SET newr = $props
                """,
                {"surv": survivor, "src_uuid": src_uuid, "props": dict(props)},
            )

        # Stamp survivor's last_updated_at.
        await s.run(
            "MATCH (surv:Entity {uuid: $surv}) SET surv.last_updated_at = datetime()",
            {"surv": survivor},
        )


async def dedup_exact_name(g: Graphiti, group_id: str) -> int:
    """Pass 0: deterministic exact-name dedup (no LLM, no cosine).

    For entities sharing the exact same (name, group_id), keep the one with the
    highest usage_count (fall back to most edges, then oldest created_at), and
    re-point all RELATES_TO edges from the duplicates to the survivor.
    Returns count of duplicate entities removed.
    """
    async with g.driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        # Find all names that have more than one entity.
        res = await s.run(
            """
            MATCH (n:Entity {group_id: $gid})
            WITH n.name AS nm, collect(n) AS nodes
            WHERE size(nodes) > 1
            RETURN nm, nodes
            ORDER BY nm
            LIMIT 500
            """,
            {"gid": group_id},
        )
        records = await res.values()

    removed = 0
    for row in records:
        nm, nodes = row[0], row[1]
        if not nodes or len(nodes) < 2:
            continue

        # Pick survivor: highest usage_count, then degree, then oldest
        def sort_key(node: dict) -> tuple:
            uc = node.get("usage_count") or 0
            ca = str(node.get("created_at") or "")
            return (-uc, ca)   # negative uc so higher is preferred

        sorted_nodes = sorted(nodes, key=sort_key)
        survivor = sorted_nodes[0]
        dups = sorted_nodes[1:]

        for dup in dups:
            try:
                await merge_entities(g, survivor["uuid"], dup["uuid"])
                removed += 1
                log.info("exact-name dedup: kept '%s' (uuid=%s), removed (uuid=%s)",
                         nm, survivor["uuid"][:8], dup["uuid"][:8])
            except Exception as e:
                log.warning("exact-name dedup merge failed for '%s': %s", nm, e)

    return removed


async def consolidate_entities(g: Graphiti, group_id: str) -> int:
    pairs = await find_candidates_knn(g, group_id, MERGE_LIMIT)
    log.info("pass 1: %d near-dup candidates above threshold %.2f", len(pairs), SIM_THRESHOLD)
    merged = 0
    for p in pairs:
        if merged >= MERGE_LIMIT:
            break
        prompt = (
            f"Are these two knowledge-graph entities the same?\n"
            f"  A: '{p['a_name']}' — {(p['a_summary'] or '')[:200]}\n"
            f"  B: '{p['b_name']}' — {(p['b_summary'] or '')[:200]}\n"
            f"Cosine similarity: {p['sim']:.3f}.\n"
            f"Respond with exactly 'YES', 'NO', or 'UNCERTAIN'."
        )
        verdict = _chat(prompt).upper().strip()
        if verdict.startswith("YES"):
            survivor = p["a_uuid"] if len(p.get("a_summary") or "") >= len(p.get("b_summary") or "") else p["b_uuid"]
            dup = p["b_uuid"] if survivor == p["a_uuid"] else p["a_uuid"]
            try:
                await merge_entities(g, survivor, dup)
                merged += 1
                kept = p["a_name"] if survivor == p["a_uuid"] else p["b_name"]
                dropped = p["b_name"] if survivor == p["a_uuid"] else p["a_name"]
                log.info("merged '%s' ← '%s' (sim=%.3f)", kept, dropped, p["sim"])
            except Exception as e:
                log.warning("merge failed: %s", e)
    return merged


# ── Pass 2: staleness sweep, sample scaled to graph size ──────────────────


async def count_active_facts(g: Graphiti, group_id: str) -> int:
    async with g.driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        res = await s.run(
            "MATCH ()-[r:RELATES_TO {group_id: $gid}]->() WHERE r.invalid_at IS NULL RETURN count(r) AS c",
            {"gid": group_id},
        )
        rec = await res.single()
        return int(rec["c"]) if rec else 0


async def sample_stale(g: Graphiti, group_id: str, n: int) -> list[dict]:
    """Priority-ordered: old + never-used first."""
    out: list[dict] = []
    async with g.driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        res = await s.run(
            """
            MATCH ()-[r:RELATES_TO {group_id: $gid}]->()
            WHERE r.fact IS NOT NULL
              AND r.invalid_at IS NULL
              AND r.created_at < datetime() - duration({days: $age})
            WITH r,
                 coalesce(r.usage_count, 0) AS uses,
                 r.created_at AS cts
            ORDER BY uses ASC, cts ASC    // unused + oldest first
            LIMIT $n
            RETURN r.uuid AS uuid, r.fact AS fact, r.created_at AS created_at
            """,
            {"gid": group_id, "age": STALE_MIN_AGE_DAYS, "n": n},
        )
        async for rec in res:
            out.append(dict(rec))
    return out


async def invalidate_fact(g: Graphiti, uuid: str, reason: str) -> None:
    async with g.driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        await s.run(
            """
            MATCH ()-[r:RELATES_TO {uuid: $uuid}]->()
            SET r.invalid_at = datetime(),
                r.invalid_reason = $reason,
                r.last_updated_at = datetime()
            """,
            {"uuid": uuid, "reason": reason[:500]},
        )


async def sweep_stale(g: Graphiti, group_id: str) -> int:
    total = await count_active_facts(g, group_id)
    sample_n = max(STALE_SAMPLE_MIN, min(STALE_SAMPLE_MAX, total // STALE_SAMPLE_DIVISOR))
    log.info("pass 2: sampling %d of %d active facts (min=%d max=%d divisor=%d)",
             sample_n, total, STALE_SAMPLE_MIN, STALE_SAMPLE_MAX, STALE_SAMPLE_DIVISOR)
    candidates = await sample_stale(g, group_id, sample_n)
    invalidated = 0
    for c in candidates:
        prompt = (
            "Given this fact from a software-engineering KB recorded on "
            f"{c['created_at']}, is it likely STALE, STILL_TRUE, or UNCERTAIN? "
            "Software projects change quickly — version numbers, dependency "
            "lists, and deployment conventions especially.\n\n"
            f"Fact: {c['fact'][:500]}\n\n"
            "Respond with exactly 'STALE', 'STILL_TRUE', or 'UNCERTAIN'."
        )
        verdict = _chat(prompt).upper().strip()
        if verdict.startswith("STALE"):
            await invalidate_fact(g, c["uuid"], reason="consolidator stale sweep")
            invalidated += 1
            log.info("  invalidated: %s", c["fact"][:100])
    return invalidated


# ── Pass 2.5: noise sweep — archive low-value facts (never delete) ────────

# Ephemera patterns shared with harvest_session.py (single source of truth).
from harvest_session import EPHEMERA_REGEXES, EPHEMERA_KEEP_GUARD  # noqa: E402


async def noise_sweep_deterministic(g: Graphiti, group_id: str) -> int:
    """Archive active, unpinned facts matching ephemeral-narration patterns.

    Catches the backlog that pre-dates the harvester's own ephemera pass.
    Reversible: SET invalid_at + reason only."""
    or_clause = " OR ".join(f"r.fact =~ $eph{i}" for i in range(len(EPHEMERA_REGEXES)))
    params: dict = {"gid": group_id, "guard": EPHEMERA_KEEP_GUARD}
    for i, pat in enumerate(EPHEMERA_REGEXES):
        params[f"eph{i}"] = pat
    async with g.driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        res = await s.run(
            f"""
            MATCH ()-[r:RELATES_TO {{group_id: $gid}}]->()
            WHERE r.fact IS NOT NULL
              AND r.invalid_at IS NULL
              AND coalesce(r.pinned, false) = false
              AND ({or_clause})
              AND NOT r.fact =~ $guard
            WITH r LIMIT 1000
            SET r.invalid_at = datetime(),
                r.invalid_reason = 'noise-archived: ephemeral narration'
            RETURN count(r) AS n
            """,
            params,
        )
        rec = await res.single()
        return int(rec["n"]) if rec else 0


async def noise_sweep_llm(g: Graphiti, group_id: str) -> int:
    """LLM value-judge over the coldest unpinned, uncategorized facts.

    Question asked is FUTURE-UTILITY, not truth (that's Pass 2's job):
    would a developer in a fresh session ever retrieve this and act on it?
    ARCHIVE verdicts get invalid_at + reason; KEEP/UNCERTAIN are untouched.
    """
    async with g.driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        res = await s.run(
            """
            MATCH ()-[r:RELATES_TO {group_id: $gid}]->()
            WHERE r.fact IS NOT NULL
              AND r.invalid_at IS NULL
              AND coalesce(r.pinned, false) = false
              AND r.category IS NULL
              AND coalesce(r.usage_count, 0) = 0
              AND r.created_at < datetime() - duration({days: $age})
            WITH r ORDER BY r.created_at ASC
            LIMIT $n
            RETURN r.uuid AS uuid, r.fact AS fact
            """,
            {"gid": group_id, "age": NOISE_MIN_AGE_DAYS, "n": NOISE_JUDGE_MAX},
        )
        candidates = [dict(rec) async for rec in res]

    archived = 0
    for c in candidates:
        prompt = (
            "You are pruning a software-engineering knowledge base. Judge this "
            "fact's FUTURE UTILITY, not its truth.\n\n"
            f"Fact: {c['fact'][:500]}\n\n"
            "ARCHIVE if it is a one-time event/status, session narration, a "
            "restatement of code structure obvious from reading the repo, or "
            "otherwise something no future session would retrieve and act on.\n"
            "KEEP if it encodes reusable knowledge: a decision + rationale, a "
            "gotcha, a workaround, a convention, how a system behaves, a "
            "non-obvious constraint.\n"
            "When in doubt, KEEP.\n\n"
            "Respond with exactly 'ARCHIVE', 'KEEP', or 'UNCERTAIN'."
        )
        verdict = _chat(prompt).upper().strip()
        if verdict.startswith("ARCHIVE"):
            async with g.driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
                await s.run(
                    """
                    MATCH ()-[r:RELATES_TO {uuid: $uuid}]->()
                    SET r.invalid_at = datetime(),
                        r.invalid_reason = 'noise-archived: LLM-judged no future utility'
                    """,
                    {"uuid": c["uuid"]},
                )
            archived += 1
            log.info("  noise-archived: %s", c["fact"][:100])
    log.info("noise sweep LLM: judged %d, archived %d", len(candidates), archived)
    return archived


# ── Pass 3: GC long-invalidated facts ─────────────────────────────────────


async def gc_invalidated(g: Graphiti, group_id: str) -> int:
    async with g.driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        res = await s.run(
            """
            MATCH ()-[r:RELATES_TO {group_id: $gid}]->()
            WHERE r.invalid_at IS NOT NULL
              AND r.invalid_at < datetime() - duration({days: $keep})
            WITH r, count(r) AS n
            DELETE r
            RETURN count(r) AS deleted
            """,
            {"gid": group_id, "keep": GC_KEEP_DAYS},
        )
        rec = await res.single()
        return int(rec["deleted"]) if rec else 0


async def main_async(allow_gc: bool = False, noise_only: bool = False,
                     stale: bool = False) -> None:
    g = kb_common.build_graphiti_client()
    group_id = os.environ.get("GRAPHITI_GROUP_ID", "claude_sessions_main")
    started = datetime.now(timezone.utc)
    gced = 0
    deduped = 0
    merged = 0
    invalidated = 0
    noise_det = 0
    noise_llm = 0
    try:
        if not noise_only:
            log.info("PASS 0 — exact-name entity dedup (deterministic, no LLM)")
            deduped = await dedup_exact_name(g, group_id)
            log.info("PASS 1 — entity consolidation (vector-index kNN)")
            merged = await consolidate_entities(g, group_id)
            # The model sees only the fact text, so it cannot know whether it is
            # still true; age-based invalidation is therefore opt-in.
            if stale:
                log.info("PASS 2 — staleness sweep (--stale requested)")
                invalidated = await sweep_stale(g, group_id)
        log.info("PASS 2.5 — noise sweep (archive-not-delete)")
        noise_det = await noise_sweep_deterministic(g, group_id)
        if noise_only:
            noise_llm = await noise_sweep_llm(g, group_id)
        # PASS 3 (GC of invalidated facts) is INTENTIONALLY OFF for the
        # weekly auto-run — see project policy in docs/DATA-LIFECYCLE.md and
        # CLAUDE.md ("GC is MANUAL only"). Use `make kb-gc GC_DAYS=N` (or
        # `consolidator.py --gc`) when you have a specific reason to purge.
        if allow_gc:
            log.info("PASS 3 — GC invalidated facts older than %dd (--gc requested)", GC_KEEP_DAYS)
            gced = await gc_invalidated(g, group_id)
        else:
            log.info("PASS 3 — SKIPPED (manual GC only; use --gc or `make kb-gc`)")
    finally:
        await g.close()

    report = {
        "started_at": started.isoformat(),
        "ended_at": datetime.now(timezone.utc).isoformat(),
        "deduped_entities": deduped,
        "merged_entities": merged,
        "invalidated_facts": invalidated,
        "noise_archived_deterministic": noise_det,
        "noise_archived_llm": noise_llm,
        "gced_facts": gced,
        "gc_enabled": allow_gc,
        "noise_only": noise_only,
        "llm_failures": llm_failures,
    }
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with REPORT_FILE.open("a") as f:
        f.write(json.dumps(report) + "\n")
    log.info("done: deduped=%d merged=%d invalidated=%d noise=%d+%d gced=%d (gc_enabled=%s)",
             deduped, merged, invalidated, noise_det, noise_llm, gced, allow_gc)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--gc", action="store_true",
                    help="Also hard-delete invalidated facts older than "
                         f"{GC_KEEP_DAYS} days. Default OFF — opt-in only.")
    ap.add_argument("--noise-only", action="store_true",
                    help="Run only Pass 2.5 (noise sweep). Skips dedup/merge/"
                         "staleness. Useful for an on-demand pruning pass.")
    ap.add_argument("--stale", action="store_true",
                    help="Also invalidate facts an LLM guesses are outdated. Default OFF.")
    args = ap.parse_args()
    asyncio.run(main_async(allow_gc=args.gc, noise_only=args.noise_only, stale=args.stale))
    sys.exit(1 if llm_failures else 0)
