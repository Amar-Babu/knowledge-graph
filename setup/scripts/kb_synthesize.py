#!/usr/bin/env python3
"""
Synthesis pass — turns accumulated atomic facts into a bigger picture.

Two passes, both weekly (after the consolidator) and on-demand via
`make kb-synthesize`:

  Pass A (project dossiers): for each project active in the last
    WINDOW_DAYS, gather its highest-value facts (pinned first, then
    most-used, then newest), merge them with the PREVIOUS dossier, and
    have the task model write an evolving "project understanding" —
    system overview, key decisions, gotchas, active threads. The dossier
    is the KB's cumulative mental model of the system: each run refines
    it rather than starting over.

    Output: ~/.claude/graphiti/state/dossiers/<slug>.md
    Side-effect: the Project entity's `summary` is refreshed with the
    dossier's condensed overview, so search_nodes returns the synthesis.

  Pass B (communities): runs Graphiti's build_communities() over the
    group — label-propagation clustering + one LLM summary per community.
    Communities are the cross-project thematic layer ("everything the KB
    knows about v6 transformers" as one summarised node). Rebuilt from
    scratch each run (Graphiti clears old communities first).

Usage:
    kb_synthesize.py                      # both passes
    kb_synthesize.py --dossiers-only
    kb_synthesize.py --communities-only
    kb_synthesize.py --window-days 30

Env: same as consolidator.py (env.sh).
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
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from graphiti_core import Graphiti  # type: ignore

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
log = logging.getLogger("synthesize")

STATE_DIR = Path.home() / ".claude" / "graphiti" / "state"
DOSSIER_DIR = STATE_DIR / "dossiers"
REPORT_FILE = STATE_DIR / "synthesizer_report.log"

WINDOW_DAYS = int(os.environ.get("SYNTH_WINDOW_DAYS", "14"))
MAX_FACTS_PER_PROJECT = 80
MAX_PROJECTS_PER_RUN = int(os.environ.get("SYNTH_MAX_PROJECTS", "12"))
DOSSIER_MAX_WORDS = 500

SLUG_SAFE = re.compile(r"[^a-z0-9._-]+")


def slugify(name: str) -> str:
    return SLUG_SAFE.sub("-", name.lower()).strip("-")


def _chat(prompt: str) -> str:
    try:
        return kb_common.chat(os.environ.get("TASK_MODEL_NAME", "haiku"), prompt)
    except kb_common.LLMError as e:
        log.warning("synthesis LLM call failed: %s", e)
        return ""


def _client() -> Graphiti:
    return kb_common.build_graphiti_client()


# ── Pass A: project dossiers ───────────────────────────────────────────────


async def active_projects(g: Graphiti, group_id: str, window_days: int) -> list[str]:
    """Projects with harvested episodes in the window, derived from the
    episode source_description ('claude_code session <id> in <cwd> on branch …')."""
    async with g.driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        res = await s.run(
            """
            MATCH (e:Episodic {group_id: $gid})
            WHERE e.created_at > datetime() - duration({days: $days})
              AND e.source_description CONTAINS ' in /'
            RETURN e.source_description AS sd, count(*) AS chunks
            """,
            {"gid": group_id, "days": window_days},
        )
        counts: dict[str, int] = {}
        async for rec in res:
            sd = rec["sd"] or ""
            try:
                cwd = sd.split(" in ", 1)[1].split(" on branch ", 1)[0].strip()
            except IndexError:
                continue
            name = Path(cwd).name
            if "--" in name:  # worktree dirs like repo--branch
                name = name.split("--", 1)[0]
            if name:
                counts[name] = counts.get(name, 0) + int(rec["chunks"])
    ranked = sorted(counts, key=lambda k: -counts[k])
    return ranked[:MAX_PROJECTS_PER_RUN]


async def project_facts(g: Graphiti, group_id: str, project: str) -> list[str]:
    """Highest-value active facts for a project: pinned first, then
    most-retrieved, then newest."""
    async with g.driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        res = await s.run(
            """
            MATCH ()-[r:RELATES_TO {group_id: $gid}]->()
            WHERE r.invalid_at IS NULL
              AND r.fact IS NOT NULL
              AND size(r.fact) >= 50
              AND toLower(r.fact) CONTAINS toLower($project)
            RETURN r.fact AS fact
            ORDER BY coalesce(r.pinned, false) DESC,
                     coalesce(r.usage_count, 0) DESC,
                     r.created_at DESC
            LIMIT $n
            """,
            {"gid": group_id, "project": project, "n": MAX_FACTS_PER_PROJECT},
        )
        return [rec["fact"] async for rec in res]


DOSSIER_PROMPT = """You maintain the evolving engineering dossier for the project `{project}`.
It is the cumulative mental model a coding assistant loads before working on this system.

Below are (1) the PREVIOUS dossier (may be empty) and (2) the current highest-value
facts from the knowledge base. Merge them: keep everything from the previous dossier
that is still supported, integrate what the new facts add, drop what they contradict.
Synthesise — connect facts into an understanding of how the system fits together;
do not just list facts back.

Structure (markdown, max {max_words} words total):

## System overview
2-3 sentences: what this project is and how its main parts fit together.

## Architecture & key decisions
The load-bearing decisions and their rationale.

## Gotchas & lessons
Non-obvious constraints a fresh session must know before touching the code.

## Active threads
Open problems / in-flight work, each with its current state.

After the dossier, output a line starting with `CONDENSED: ` followed by a
2-3 sentence plain-text summary of the system for search-result display.

### Previous dossier
{previous}

### Current facts
{facts}
"""


async def write_dossier(g: Graphiti, group_id: str, project: str) -> bool:
    facts = await project_facts(g, group_id, project)
    if len(facts) < 5:
        log.info("dossier %s: only %d facts — skip", project, len(facts))
        return False
    slug = slugify(project)
    path = DOSSIER_DIR / f"{slug}.md"
    previous = path.read_text() if path.exists() else "(none yet)"
    # Strip the metadata footer from the previous dossier before feeding back.
    previous = previous.split("\n<!-- generated", 1)[0]
    prompt = DOSSIER_PROMPT.format(
        project=project,
        max_words=DOSSIER_MAX_WORDS,
        previous=previous[:6000],
        facts="\n".join(f"- {f[:300]}" for f in facts),
    )
    out = _chat(prompt)
    if not out or "## System overview" not in out:
        log.warning("dossier %s: LLM output unusable — skip", project)
        return False

    condensed = ""
    if "CONDENSED:" in out:
        out, _, tail = out.rpartition("CONDENSED:")
        condensed = tail.strip()[:600]
        out = out.strip()

    DOSSIER_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    path.write_text(out + f"\n\n<!-- generated {stamp} from {len(facts)} facts -->\n")
    log.info("dossier %s: wrote %d bytes (%d source facts)", project, len(out), len(facts))

    # Refresh the Project entity summary so search_nodes surfaces the synthesis.
    if condensed:
        async with g.driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
            await s.run(
                """
                MATCH (n:Entity {group_id: $gid})
                WHERE toLower(n.name) = toLower($project)
                SET n.summary = $summary, n.last_updated_at = datetime()
                """,
                {"gid": group_id, "project": project, "summary": condensed},
            )
    return True


# ── Pass B: communities ────────────────────────────────────────────────────


COMMUNITY_TIMEOUT_S = int(os.environ.get("SYNTH_COMMUNITY_TIMEOUT", "2700"))  # 45 min


async def rebuild_communities(g: Graphiti, group_id: str) -> int:
    # wait_for guard: graphiti's synchronous label propagation oscillated
    # for 19h on 2026-07-02 (patched with an iteration cap in
    # community_label_propagation_patch.py, but never trust a weekly
    # pipeline to an unbounded call again).
    try:
        nodes, edges = await asyncio.wait_for(
            g.build_communities(group_ids=[group_id]),
            timeout=COMMUNITY_TIMEOUT_S,
        )
    except asyncio.TimeoutError:
        log.error("communities: timed out after %ds — skipping this run", COMMUNITY_TIMEOUT_S)
        return 0
    log.info("communities: built %d communities (%d member edges)", len(nodes), len(edges))
    for n in nodes[:20]:
        log.info("  community: %s", (n.name or "")[:90])
    return len(nodes)


# ── Main ───────────────────────────────────────────────────────────────────


async def main_async(dossiers: bool, communities: bool, window_days: int) -> None:
    g = _client()
    started = datetime.now(timezone.utc)
    dossiers_written = 0
    community_count = 0
    projects: list[str] = []
    try:
        if dossiers:
            group_id = os.environ.get("GRAPHITI_GROUP_ID", "claude_sessions_main")
            projects = await active_projects(g, group_id, window_days)
            log.info("PASS A — dossiers for %d active projects: %s", len(projects), projects)
            for p in projects:
                try:
                    if await write_dossier(g, group_id, p):
                        dossiers_written += 1
                except Exception as e:
                    log.warning("dossier %s failed: %s", p, e)
        if communities:
            group_id = os.environ.get("GRAPHITI_GROUP_ID", "claude_sessions_main")
            log.info("PASS B — rebuilding communities")
            community_count = await rebuild_communities(g, group_id)
    finally:
        await g.close()

    report = {
        "started_at": started.isoformat(),
        "ended_at": datetime.now(timezone.utc).isoformat(),
        "window_days": window_days,
        "active_projects": projects,
        "dossiers_written": dossiers_written,
        "communities_built": community_count,
    }
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with REPORT_FILE.open("a") as f:
        f.write(json.dumps(report) + "\n")
    log.info("done: dossiers=%d communities=%d", dossiers_written, community_count)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dossiers-only", action="store_true")
    ap.add_argument("--communities-only", action="store_true")
    ap.add_argument("--window-days", type=int, default=WINDOW_DAYS)
    args = ap.parse_args()
    do_dossiers = not args.communities_only
    do_communities = not args.dossiers_only
    asyncio.run(main_async(do_dossiers, do_communities, args.window_days))
    sys.exit(0)
