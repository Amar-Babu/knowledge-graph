#!/usr/bin/env python3
"""
Pre-compute a curated briefing for a project and write it to disk.

The SessionStart hook is now a zero-subprocess `cat` of the file this
script produces. All expensive Neo4j queries / Sonnet calls / formatting
happen here, asynchronously (launchd every 15m OR after SessionEnd OR
manual via `make briefings-refresh`).

Usage:
    briefing_generator.py <project-name>      # write one
    briefing_generator.py --all                # walk all known projects
    briefing_generator.py --project-for-cwd <path>  # derive project from cwd

Output:
    ~/.claude/graphiti/state/briefings/<slug>.md
    (slug = project name, lowercased, safe chars only)
"""

from __future__ import annotations

# Must import BEFORE graphiti_core / neo4j to patch json.dumps for neo4j.time
import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).parent))
import _neo4j_json_patch  # noqa: F401

import argparse
import logging
import os
import sys
from pathlib import Path

import kb_common

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
log = logging.getLogger("briefing")

BRIEFINGS_DIR = Path.home() / ".claude" / "graphiti" / "state" / "briefings"
BRIEFINGS_DIR.mkdir(parents=True, exist_ok=True)
DOSSIER_DIR = Path.home() / ".claude" / "graphiti" / "state" / "dossiers"

# Max chars of the synthesized dossier to inline in the briefing. The full
# dossier stays on disk; the briefing carries the head (overview + decisions).
DOSSIER_INLINE_CHARS = 1800
MAX_COMMUNITIES = 3

# Max facts per section — keeps the briefing tight so SessionStart injection
# doesn't dominate the model's context.
MAX_TECH = 6
MAX_DECISIONS = 5
MAX_PROBLEMS = 4
MAX_SESSIONS = 3
MAX_HOT_ENTITIES = 6
# Noise-filtering (_is_noise/_filter_facts), slugify, and the plain Neo4j
# driver/query helpers are shared with vault_seed_from_graph.py via
# kb_common.py — see that module for the actual definitions.
_is_noise = kb_common.is_noise
_filter_facts = kb_common.filter_facts
slugify = kb_common.slugify
driver = kb_common.plain_neo4j_driver
q = kb_common.run_query


def project_summary(session, project: str) -> str | None:
    rows = q(session, """
        MATCH (n:Entity {group_id: $gid})
        WHERE toLower(n.name) = toLower($project)
        RETURN n.summary AS summary LIMIT 1
    """, gid="claude_sessions_main", project=project)
    if rows and rows[0].get("summary"):
        return rows[0]["summary"][:800]
    return None


def project_dossier(project: str) -> str | None:
    """Synthesized 'project understanding' written by kb_synthesize.py."""
    path = DOSSIER_DIR / f"{slugify(project)}.md"
    if not path.exists():
        return None
    text = path.read_text().split("\n<!-- generated", 1)[0].strip()
    if not text:
        return None
    if len(text) > DOSSIER_INLINE_CHARS:
        text = text[:DOSSIER_INLINE_CHARS].rsplit("\n", 1)[0] + "\n…(full dossier: " \
            + str(path) + ")"
    return text


def communities_for(session, project: str) -> list[dict]:
    """Cross-project theme communities this project's entities belong to."""
    return q(session, """
        MATCH (c:Community)-[:HAS_MEMBER]->(n:Entity {group_id: $gid})
        WHERE toLower(n.name) = toLower($project)
           OR toLower(coalesce(n.summary,'')) CONTAINS toLower($project)
        WITH c, count(*) AS overlap
        RETURN c.name AS name, c.summary AS summary
        ORDER BY overlap DESC LIMIT $n
    """, gid="claude_sessions_main", project=project, n=MAX_COMMUNITIES)


def tech_stack(session, project: str) -> list[str]:
    # Over-fetch then filter: crude regex picks up too much glue, so we
    # apply Python-side filtering (length + noise patterns) before trimming.
    rows = q(session, """
        MATCH ()-[r:RELATES_TO {group_id: $gid}]->()
        WHERE r.invalid_at IS NULL
          AND toLower(r.fact) CONTAINS toLower($project)
          AND (toLower(r.fact) CONTAINS 'uses' OR
               toLower(r.fact) CONTAINS 'written in' OR
               toLower(r.fact) CONTAINS 'built with' OR
               toLower(r.fact) CONTAINS 'imports' OR
               toLower(r.fact) CONTAINS 'depends on')
        RETURN r.fact AS fact, coalesce(r.usage_count, 0) AS uc, r.created_at AS t
        ORDER BY uc DESC, t DESC
        LIMIT $n
    """, gid="claude_sessions_main", project=project, n=MAX_TECH * 4)
    return _filter_facts([r["fact"] for r in rows])[:MAX_TECH]


def recent_decisions(session, project: str) -> list[str]:
    # Tightened: 'should' / 'must' match too much (instructional prose). We
    # require strong decision verbs OR an ADR marker.
    rows = q(session, """
        MATCH ()-[r:RELATES_TO {group_id: $gid}]->()
        WHERE r.invalid_at IS NULL
          AND toLower(r.fact) CONTAINS toLower($project)
          AND (toLower(r.fact) CONTAINS 'decided'
               OR toLower(r.fact) CONTAINS 'chose'
               OR toLower(r.fact) CONTAINS 'chosen over'
               OR toLower(r.fact) CONTAINS 'picked'
               OR toLower(r.fact) CONTAINS 'rejected'
               OR toLower(r.fact) CONTAINS 'adr'
               OR toLower(r.fact) CONTAINS 'from now on'
               OR toLower(r.fact) CONTAINS 'we always'
               OR toLower(r.fact) CONTAINS 'we never')
        RETURN r.fact AS fact, r.created_at AS t
        ORDER BY t DESC LIMIT $n
    """, gid="claude_sessions_main", project=project, n=MAX_DECISIONS * 4)
    return _filter_facts([r["fact"] for r in rows])[:MAX_DECISIONS]


def open_problems(session, project: str) -> list[str]:
    # Tightened: 'error' alone matches too much. Require a verb that
    # implies an unresolved active issue. The exclusion list stays.
    rows = q(session, """
        MATCH ()-[r:RELATES_TO {group_id: $gid}]->()
        WHERE r.invalid_at IS NULL
          AND toLower(r.fact) CONTAINS toLower($project)
          AND (toLower(r.fact) CONTAINS 'fails'
               OR toLower(r.fact) CONTAINS 'failing'
               OR toLower(r.fact) CONTAINS 'broken'
               OR toLower(r.fact) CONTAINS 'returns error'
               OR toLower(r.fact) CONTAINS 'throws'
               OR toLower(r.fact) CONTAINS 'crashes'
               OR toLower(r.fact) CONTAINS 'times out'
               OR toLower(r.fact) CONTAINS 'regression in'
               OR toLower(r.fact) CONTAINS 'open problem'
               OR toLower(r.fact) CONTAINS 'unable to'
               OR toLower(r.fact) CONTAINS 'cannot ')
          AND NOT (toLower(r.fact) CONTAINS 'solved'
                   OR toLower(r.fact) CONTAINS 'fixed'
                   OR toLower(r.fact) CONTAINS 'resolved'
                   OR toLower(r.fact) CONTAINS 'no longer')
        RETURN r.fact AS fact, r.created_at AS t
        ORDER BY t DESC LIMIT $n
    """, gid="claude_sessions_main", project=project, n=MAX_PROBLEMS * 4)
    return _filter_facts([r["fact"] for r in rows])[:MAX_PROBLEMS]


def recent_sessions(session, project: str) -> list[dict]:
    # Filter out sessions whose summary is pure structural restatement.
    # If a session has no substantive summary, surface the name only — the
    # user can still drill in via get_episodes.
    rows = q(session, """
        MATCH (n:Entity {group_id: $gid})
        WHERE n.name STARTS WITH 'session-'
          AND toLower(coalesce(n.summary, '')) CONTAINS toLower($project)
        RETURN n.name AS name, n.summary AS summary, n.created_at AS t
        ORDER BY t DESC LIMIT $n
    """, gid="claude_sessions_main", project=project, n=MAX_SESSIONS * 3)
    out: list[dict] = []
    for r in rows:
        sm = (r.get("summary") or "").strip()
        if sm and _is_noise(sm.split(".")[0] + "."):
            # First sentence is structural noise — likely the whole summary
            # is the old-format tautology stack. Replace with placeholder so
            # the briefing still surfaces the session name (useful for
            # 'pick up where I left off') but doesn't show garbage.
            sm = "(no substantive summary — drill in with get_episodes)"
        r = dict(r)
        r["summary"] = sm
        out.append(r)
        if len(out) >= MAX_SESSIONS:
            break
    return out


def suggested_queries(project: str) -> list[str]:
    """Concrete search_facts / search_nodes calls Claude can fire. The goal
    is to lower activation energy: when a session opens, give the model
    pre-formed queries it can run for any of the most common KB lookups."""
    return [
        f"`search_nodes(\"{project}\")` — overview entity for the project",
        f"`search_memory_facts(\"{project} decided\")` — recent decisions in this repo",
        f"`search_memory_facts(\"{project} bug\")` — known bugs / failures",
        f"`search_memory_facts(\"{project} lesson\")` — non-obvious gotchas",
        "`search_memory_facts(<symptom keywords>)` — \"have we seen this before?\"",
        "`search_transcripts(<exact words>)` — commands, errors and details the graph missed",
    ]


def hot_entities(session, project: str) -> list[dict]:
    rows = q(session, """
        MATCH (n:Entity {group_id: $gid})
        WHERE n.usage_count > 0
          AND (toLower(n.name) CONTAINS toLower($project)
               OR toLower(coalesce(n.summary, '')) CONTAINS toLower($project))
        RETURN n.name AS name, n.usage_count AS uses
        ORDER BY uses DESC LIMIT $n
    """, gid="claude_sessions_main", project=project, n=MAX_HOT_ENTITIES)
    return rows


def known_projects(session) -> list[str]:
    rows = q(session, """
        MATCH (n:Entity {group_id: $gid})
        WHERE n.name =~ '^[a-z0-9][a-z0-9-]{2,}$'
          AND NOT n.name STARTS WITH 'session-'
        WITH n, count { (n)--() } AS degree
        WHERE degree >= 5
        RETURN n.name AS name
        ORDER BY degree DESC LIMIT 60
    """, gid="claude_sessions_main")
    return [r["name"] for r in rows]


def compile_briefing(project: str, data: dict) -> str:
    lines: list[str] = [f"## Graphiti KB briefing — `{project}`", ""]
    if data.get("dossier"):
        # The synthesized understanding replaces the raw entity summary —
        # it is the KB's cumulative mental model of this system.
        lines.append("### Project understanding (synthesized)")
        lines.append(data["dossier"])
        lines.append("")
    elif data.get("summary"):
        lines.append(f"**Summary:** {data['summary']}")
        lines.append("")
    if data.get("communities"):
        lines.append("### Cross-project themes this repo participates in")
        for c in data["communities"]:
            nm = c.get("name") or ""
            sm = (c.get("summary") or "").replace("\n", " ")[:180]
            lines.append(f"- **{nm}** — {sm}")
        lines.append("")
    if data.get("tech"):
        lines.append("### Tech & dependencies")
        for f in data["tech"]:
            lines.append(f"- {f}")
        lines.append("")
    if data.get("decisions"):
        lines.append("### Recent decisions")
        for f in data["decisions"]:
            lines.append(f"- {f}")
        lines.append("")
    if data.get("problems"):
        lines.append("### Open problems")
        for f in data["problems"]:
            lines.append(f"- {f}")
        lines.append("")
    if data.get("sessions"):
        lines.append("### Recent sessions in this project")
        for s in data["sessions"]:
            nm = s.get("name", "")
            sm = (s.get("summary") or "").replace("\n", " ")[:140]
            lines.append(f"- `{nm}` — {sm}")
        lines.append("")
    if data.get("hot"):
        lines.append("### Hot entities (most-retrieved)")
        for h in data["hot"]:
            lines.append(f"- `{h['name']}` (used {h['uses']}×)")
        lines.append("")
    if not any(data.get(k) for k in ("summary", "dossier", "tech", "decisions", "problems", "sessions", "hot")):
        return ""  # empty briefing — no content for this project
    if data.get("queries"):
        lines.append("### Suggested KB queries to fire when relevant")
        for q_ in data["queries"]:
            lines.append(f"- {q_}")
        lines.append("")
    lines.append("_KB tools: `mcp__graphiti-kb__search_memory_facts`, `search_transcripts`, `search_nodes`, `add_memory`_")
    return "\n".join(lines) + "\n"


def generate_for(project: str) -> Path | None:
    d = driver()
    try:
        with d.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
            data = {
                "summary": project_summary(s, project),
                "dossier": project_dossier(project),
                "communities": communities_for(s, project),
                "tech": tech_stack(s, project),
                "decisions": recent_decisions(s, project),
                "problems": open_problems(s, project),
                "sessions": recent_sessions(s, project),
                "hot": hot_entities(s, project),
                "queries": suggested_queries(project),
            }
    finally:
        d.close()

    md = compile_briefing(project, data)
    if not md:
        log.info("no briefing content for %s — skip", project)
        return None
    out = BRIEFINGS_DIR / f"{slugify(project)}.md"
    out.write_text(md)
    log.info("wrote %s (%d bytes)", out.name, len(md))
    return out


def walk_all() -> int:
    d = driver()
    try:
        with d.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
            projects = known_projects(s)
    finally:
        d.close()
    n = 0
    for p in projects:
        if generate_for(p):
            n += 1
    log.info("generated %d / %d briefings", n, len(projects))
    return n


project_from_cwd = kb_common.project_from_cwd


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("project", nargs="?")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--project-for-cwd", metavar="PATH")
    args = ap.parse_args()

    if args.all:
        walk_all()
        return 0
    if args.project_for_cwd:
        p = project_from_cwd(args.project_for_cwd)
        log.info("cwd=%s → project=%s", args.project_for_cwd, p)
        generate_for(p)
        return 0
    if args.project:
        generate_for(args.project)
        return 0
    ap.error("provide <project>, --all, or --project-for-cwd PATH")
    return 2


if __name__ == "__main__":
    sys.exit(main())
