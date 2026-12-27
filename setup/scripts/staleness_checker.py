#!/usr/bin/env python3
"""
Staleness checker — runs per-session post-ingest OR ad-hoc.

For the files a session just modified, find KB facts referencing those file
paths and (using Sonnet) judge whether each fact is still true given the
current file content. Stamp invalid_at on stale facts.

Usage:
    staleness_checker.py --session-id <uuid>         # after a session ingest
    staleness_checker.py --files f1 f2 ...           # ad-hoc
    staleness_checker.py --repo ~/Repositories/X     # all files in a repo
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
log = logging.getLogger("staleness")


def _task_model() -> str:
    return os.environ.get("TASK_MODEL_NAME", "haiku")


def _chat(prompt: str) -> str:
    try:
        return kb_common.chat(_task_model(), prompt)
    except kb_common.LLMError as e:
        log.warning("task LLM call failed: %s", e)
        return ""


async def facts_referencing(g: Graphiti, group_id: str, needle: str) -> list[dict]:
    """Find RELATES_TO edges whose fact text contains `needle` (a file path)."""
    out: list[dict] = []
    async with g.driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        res = await s.run(
            """
            MATCH ()-[r:RELATES_TO {group_id: $gid}]->()
            WHERE r.fact IS NOT NULL
              AND r.invalid_at IS NULL
              AND r.fact CONTAINS $needle
            RETURN r.uuid AS uuid, r.fact AS fact, r.created_at AS created_at
            LIMIT 50
            """,
            {"gid": group_id, "needle": needle},
        )
        async for rec in res:
            out.append(dict(rec))
    return out


async def invalidate(g: Graphiti, uuid: str, reason: str) -> None:
    async with g.driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        await s.run(
            """
            MATCH ()-[r:RELATES_TO {uuid: $uuid}]->()
            SET r.invalid_at = datetime(),
                r.invalid_reason = $reason
            """,
            {"uuid": uuid, "reason": reason[:500]},
        )


def read_head(path: Path, n_lines: int = 120) -> str:
    try:
        with path.open() as f:
            return "".join(f.readlines()[:n_lines])
    except Exception:
        return ""


async def check_file(g: Graphiti, group_id: str, file_path: Path) -> int:
    # Match on basename (common case); use exact absolute path where possible.
    candidates = await facts_referencing(g, group_id, file_path.name)
    if not candidates:
        return 0
    head = read_head(file_path)
    invalidated = 0
    for c in candidates:
        prompt = (
            "A knowledge-base fact references a file that has been updated. "
            "Given the current content of the file (head 120 lines) and the "
            "fact, decide whether the fact is STILL_TRUE, STALE, or UNCERTAIN.\n\n"
            f"File: {file_path}\n"
            "Current content (truncated):\n---\n" + head[:3000] + "\n---\n\n"
            f"Fact: {c['fact'][:500]}\n\n"
            "Respond with exactly 'STALE', 'STILL_TRUE', or 'UNCERTAIN'."
        )
        verdict = _chat(prompt).upper().strip()
        if verdict.startswith("STALE"):
            await invalidate(g, c["uuid"], reason=f"staleness_checker: file {file_path.name} changed")
            invalidated += 1
            log.info("invalidated: %s", c["fact"][:120])
    return invalidated


async def run(files: list[Path]) -> int:
    g = kb_common.build_graphiti_client()
    group_id = os.environ.get("GRAPHITI_GROUP_ID", "claude_sessions_main")
    try:
        total = 0
        for f in files:
            if f.is_file():
                total += await check_file(g, group_id, f)
        return total
    finally:
        await g.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--files", nargs="+", help="Files to check")
    ap.add_argument("--repo", help="Check all source files in a repo")
    args = ap.parse_args()
    files: list[Path] = []
    if args.files:
        files = [Path(f) for f in args.files]
    elif args.repo:
        root = Path(args.repo).expanduser()
        for ext in ("*.go", "*.py", "*.ts", "*.tsx", "*.js", "*.rs", "*.java"):
            files.extend(root.rglob(ext))
        files = files[:200]   # cap for safety
    else:
        ap.error("must pass --files or --repo")
    log.info("checking %d files", len(files))
    inv = asyncio.run(run(files))
    log.info("invalidated %d facts", inv)
    return 0


if __name__ == "__main__":
    sys.exit(main())
