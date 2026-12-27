#!/usr/bin/env python3
"""
PR watcher — polls open PRs produced by recent Claude sessions, harvests any
new review comments, and ingests them as PR_Review episodes linked to the
original Session.

When reviewers disagree with something the session did, the LLM emits a fact
that CORRECTS the session's earlier claim — Graphiti's fact resolution
stamps invalid_at on the stale one. This is the core "freshness" mechanism.

Runs via launchd every 30 min. Also usable as `--once` for manual runs.

Uses `gh` CLI for github.com and any host in KB_GITHUB_HOSTS; auth must already be set up (`gh auth login`).

Usage:
    pr_watcher.py --once          # run once, log, exit
    pr_watcher.py                  # daemon-ish loop (not used; launchd schedules)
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
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from graphiti_core import Graphiti  # type: ignore
from graphiti_core.nodes import EpisodeType  # type: ignore

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
log = logging.getLogger("pr_watcher")

STATE_DIR = Path.home() / ".claude" / "graphiti" / "state"
STATE_FILE = STATE_DIR / "pr_watch_state.json"

# Hosts we can poll via `gh`
# Add GitHub Enterprise hosts as a comma-separated KB_GITHUB_HOSTS.
KNOWN_HOSTS = ["github.com"] + [h.strip() for h in os.environ.get("KB_GITHUB_HOSTS", "").split(",") if h.strip()]


def load_state() -> dict[str, Any]:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except Exception:
            pass
    return {"prs": {}, "last_run": None}


def save_state(s: dict[str, Any]) -> None:
    STATE_FILE.write_text(json.dumps(s, indent=2))


def gh(host: str, *args: str, json_out: bool = True) -> Any:
    env = os.environ.copy()
    env["GH_HOST"] = host
    cmd = ["gh", *args]
    if json_out:
        cmd += ["--json", "*"] if args and args[0] in ("pr", "issue") else []
    try:
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            log.debug("gh %s exit=%d stderr=%s", " ".join(args), r.returncode, r.stderr.strip())
            return None
        if json_out:
            try:
                return json.loads(r.stdout)
            except Exception:
                return r.stdout
        return r.stdout
    except Exception as e:
        log.warning("gh call failed: %s", e)
        return None


async def list_open_prs_from_kg(g: Graphiti, group_id: str) -> list[dict[str, Any]]:
    """Query Neo4j for PR entities in open state (or not yet marked merged)."""
    out: list[dict[str, Any]] = []
    try:
        async with g.driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
            res = await s.run(
                """
                MATCH (n:Entity {group_id: $gid})
                WHERE toLower(n.summary) CONTAINS 'pull request'
                   OR toLower(n.summary) CONTAINS 'pr #'
                RETURN n.name AS name, n.summary AS summary LIMIT 500
                """,
                {"gid": group_id},
            )
            async for rec in res:
                out.append({"name": rec["name"], "summary": rec["summary"]})
    except Exception as e:
        log.warning("KG query failed: %s", e)
    return out


def extract_pr_refs_from_text(text: str) -> list[tuple[str, str, int]]:
    """Find (host, owner/repo, number) triples in free text."""
    out: list[tuple[str, str, int]] = []
    # URL-style
    pattern = r"https?://([\w\.\-]+)/([\w\-/]+)/pull/(\d+)"
    for m in re.finditer(pattern, text):
        host, repo, num = m.group(1), m.group(2), int(m.group(3))
        if any(h in host for h in KNOWN_HOSTS):
            out.append((host, repo, num))
    return list(set(out))


async def process_pr(g: Graphiti, group_id: str, host: str, repo: str, number: int,
                     state: dict[str, Any]) -> bool:
    pr_key = f"{host}/{repo}#{number}"
    last_seen = state["prs"].get(pr_key, {}).get("last_comment_id", 0)

    # Pull PR metadata + comments
    pr = gh(host, "pr", "view", str(number), "-R", repo, json_out=False)
    if not pr:
        log.info("  PR %s unreachable, skip", pr_key)
        return False
    reviews = gh(host, "pr", "view", str(number), "-R", repo, "--json", "reviews,comments,state,title,url")
    if not reviews:
        return False

    new_comments: list[dict[str, Any]] = []
    for c in reviews.get("comments", []):
        cid = c.get("id", 0)
        if isinstance(cid, int) and cid > last_seen:
            new_comments.append({
                "kind": "comment",
                "author": c.get("author", {}).get("login"),
                "body": c.get("body", ""),
                "at": c.get("createdAt"),
            })
    for r in reviews.get("reviews", []):
        rid = r.get("id", 0)
        if isinstance(rid, int) and rid > last_seen:
            new_comments.append({
                "kind": "review",
                "author": r.get("author", {}).get("login"),
                "state": r.get("state"),
                "body": r.get("body", ""),
                "at": r.get("submittedAt"),
            })

    if not new_comments:
        return False

    # Build episode
    body_lines = [
        f"# PR review activity: {pr_key}",
        f"- **PR URL**: {reviews.get('url')}",
        f"- **Title**: {reviews.get('title')}",
        f"- **State**: {reviews.get('state')}",
        "",
        "## Extraction directives",
        "1. Each review comment below may CORRECT or CONFIRM earlier facts about this PR.",
        "2. Where a reviewer disagrees with the approach, emit a fact that contradicts the prior —",
        "   Graphiti will stamp invalid_at on the stale fact automatically.",
        "3. Reviewer praise/approvals should be captured as CONFIRMING facts with higher weight.",
        "",
        "## New activity",
    ]
    for c in new_comments:
        body_lines.append("")
        body_lines.append(f"### {c['kind'].upper()} by @{c.get('author')} at {c.get('at')}")
        if c.get("state"):
            body_lines.append(f"- State: **{c['state']}**")
        body_lines.append(c.get("body", "").strip()[:2000])

    try:
        await g.add_episode(
            name=f"pr-review-{pr_key.replace('/', '-').replace('#', '-')}-{datetime.now().isoformat()[:19]}",
            episode_body="\n".join(body_lines),
            source=EpisodeType.text,
            source_description=f"PR review activity on {pr_key}",
            reference_time=datetime.now(timezone.utc),
            group_id=group_id,
        )
        log.info("  ingested %d new comments/reviews for %s", len(new_comments), pr_key)
    except Exception as e:
        log.warning("  ingest failed for %s: %s", pr_key, e)
        return False

    # Update state
    max_id = max(
        (c.get("id", 0) for c in reviews.get("comments", []) if isinstance(c.get("id"), int)),
        default=last_seen,
    )
    max_id = max(max_id, max(
        (r.get("id", 0) for r in reviews.get("reviews", []) if isinstance(r.get("id"), int)),
        default=last_seen,
    ))
    state["prs"][pr_key] = {
        "last_comment_id": max_id,
        "last_checked": datetime.now(timezone.utc).isoformat(),
        "state": reviews.get("state"),
    }
    return True


async def run_once() -> None:
    state = load_state()

    g = kb_common.build_graphiti_client()
    group_id = os.environ.get("GRAPHITI_GROUP_ID", "claude_sessions_main")

    try:
        prs = await list_open_prs_from_kg(g, group_id)
        candidate_refs: set[tuple[str, str, int]] = set()
        for p in prs:
            text = " ".join(filter(None, [p.get("name"), p.get("summary")]))
            for ref in extract_pr_refs_from_text(text):
                candidate_refs.add(ref)
        log.info("found %d candidate PR refs in KG", len(candidate_refs))
        for host, repo, number in candidate_refs:
            await process_pr(g, group_id, host, repo, number, state)
        state["last_run"] = datetime.now(timezone.utc).isoformat()
        save_state(state)
    finally:
        await g.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="Run once and exit (for launchd)")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)
    asyncio.run(run_once())
    return 0


if __name__ == "__main__":
    sys.exit(main())
