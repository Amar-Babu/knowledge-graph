#!/usr/bin/env python3
"""
Turn a Claude Code session transcript into vault markdown updates.

This is the "librarian" that replaces harvest_session.py's old
transcript-chunk-dump-into-Neo4j path. Instead of extracting facts directly
into the graph, it:

  1. asks the LLM which vault-worthy entities (repo/wiki/tool/person/
     decision/architecture/fallback) this session's work is relevant to,
  2. for each one, diffs new facts against the existing markdown file (or
     generates a fresh one from a template skeleton) using Mem0-style
     ADD/UPDATE/DELETE/NOOP semantics,
  3. writes the result directly to disk (headless-safe — no MCP), and
  4. reindexes each written file into Graphiti via vault_reindex.index_file,
     so the graph stays a rebuildable cache over the vault files.

harvest_session.py calls harvest() after its own transcript parsing + intent/
topic aux passes; it owns the Graphiti client lifecycle and passes it in here.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from graphiti_core import Graphiti  # type: ignore

import kb_common
import vault_reindex
from harvest_session import HarvestError  # noqa: E402

log = logging.getLogger("vault_harvester")

# Types the live LLM librarian pass is allowed to create. Deliberately a
# subset of kb_common.VAULT_ENTITY_TYPES: "product" is excluded — product
# membership is a curated decision made in
# setup/templates/vault/repo-registry.yaml, not something a session-time
# LLM pass should invent (see the routing note in _librarian_pass below).
LIBRARIAN_ALLOWED_TYPES = tuple(t for t in kb_common.VAULT_ENTITY_TYPES if t != "product")

# ── Template skeletons ───────────────────────────────────────────────────
# Self-contained string constants (mirror setup/templates/vault/*.md)
# rather than reading the templates dir at runtime — a headless harvest
# job must not fail just because someone edited/moved the templates.

TEMPLATE_SKELETONS: dict[str, str] = {
    "repo": """---
type: repo
path: TODO
team: TODO
application: TODO
tech_stack: []
status: active
---

## Overview

{overview}

## What it does

## Architecture

## Known Features

## Recent Branches

<!-- prune_after: 30d -->
""",
    "wiki": """---
type: wiki
tags: []
---

## Definition

{overview}

## Related Systems

## Gotchas
""",
    "tool": """---
type: tool
vendor: TODO
version: TODO
---

## Purpose

{overview}

## Config Location

## Known Issues
""",
    "person": """---
type: person
role: TODO
owns: []
---

## Notes

{overview}
""",
    "decision": """---
type: decision
date: {date}
supersedes: null
---

## Context

## Decision

{overview}

## Why not alternatives
""",
    "architecture": """---
type: architecture
systems: []
---

## Overview

{overview}

## Data Flow

## Key Components
""",
    "fallback": """<!--
  This file lives under the vault's `_needs-review/` folder. The harvester's
  librarian pass could not confidently route this entity to repo/wiki/tool/
  person/decision, so it landed here instead of being misfiled.
-->
---
type: fallback
original_type_guess: {original_type_guess}
---

## Notes

{overview}
""",
}


def _render_fresh_file(vtype: str, facts: list[str], now: datetime) -> str:
    skeleton = TEMPLATE_SKELETONS.get(vtype, TEMPLATE_SKELETONS["fallback"])
    overview = "\n".join(f"- {f}" for f in facts) if facts else "*(no facts yet)*"
    return skeleton.format(
        overview=overview,
        date=now.date().isoformat(),
        original_type_guess=vtype,
    )


LIBRARIAN_PROMPT = """You are the librarian for a developer's personal knowledge vault. \
Given a coding session's intent, a sample of the conversation, and the files touched, \
decide which durable vault entries this session's work is relevant to.

Litmus test for EVERY fact you propose: would a developer starting a fresh session \
act differently because of this fact? If no, omit it. Skip ephemeral status/progress \
narration ("ran the tests", "pushed the branch") — only extract facts with reuse value \
(architecture, gotchas, decisions + rationale, tool quirks, conventions).

Each candidate entry must have:
  - "type": one of repo, wiki, tool, person, decision, architecture, fallback
      repo = a specific code repository/project
      wiki = a concept, term, or system that ISN'T itself a repo/tool/person and
             does NOT span multiple repos (use "architecture" for that instead)
      tool = third-party software, a library, or vendor product
      person = a specific teammate
      decision = an ADR-style architecture/implementation decision with rationale
      architecture = a cross-cutting system or pipeline that spans MULTIPLE repos
             (e.g. "the order ingest pipeline" touching 3 different services) —
             NOT a single repo's own internals, that's the repo's own Architecture
             section instead
      fallback = doesn't confidently fit any of the above
  - "title": human-readable name of the entity
  - "slug": lowercase, hyphenated, filesystem-safe identifier for this entity
  - "facts": list of short, self-contained fact strings extracted from this session

Session project: {project}
Session intent: {intent}
Topics: {topics}

Files touched:
{files_touched}

Conversation sample:
{turn_sample}

Respond with ONLY a JSON array (no markdown fences, no preamble), e.g.:
[{{"type": "repo", "title": "knowledge-graph", "slug": "knowledge-graph", "facts": ["..."]}}]
If there is nothing vault-worthy, respond with an empty JSON array: []
"""

DIFF_PROMPT = """You maintain a single markdown page in a developer's knowledge vault. \
You are given the EXISTING page content and a list of NEW facts learned in a later \
session. Apply Mem0-style ADD / UPDATE / DELETE / NOOP semantics, one instruction per \
fact:
  - ADD: the fact is new information — add a bullet in the most appropriate section.
  - UPDATE: the fact revises something already stated (e.g. a version bump, a changed \
    convention) — edit the existing bullet in place rather than duplicating it.
  - DELETE: the fact indicates something previously true is now false — remove that \
    bullet.
  - NOOP: the fact is already fully captured — change nothing for it.

Rules:
  - Preserve frontmatter fields the new facts don't mention.
  - Preserve human-written prose the facts don't touch.
  - For a "## Recent Branches" section specifically: each bullet carries an inline \
    `<!-- entry-date: YYYY-MM-DD -->` HTML comment. Drop any bullet whose entry-date is \
    more than 30 days before {today}. Add new branch facts as bullets with today's date \
    ({today}) in that same comment format.
  - Output the FULL updated markdown file content — nothing else, no explanation, no \
    markdown code fences.

EXISTING PAGE:
---
{existing}
---

NEW FACTS (today is {today}):
{facts}

Respond with ONLY the full updated markdown file content.
"""


def _task_model() -> str:
    return os.environ.get("TASK_MODEL_NAME", "haiku")


def _strip_json_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"```$", "", text)
    return text.strip()


def _librarian_pass(
    intent: str,
    topics: list[str],
    session_ctx: dict[str, Any],
    turns: list[tuple[str, str, str | None]],
    files_touched: list[str],
) -> list[dict[str, Any]]:
    prompt = LIBRARIAN_PROMPT.format(
        project=session_ctx.get("project") or "unknown",
        intent=intent or "(unknown)",
        topics=", ".join(topics) or "(none)",
        files_touched="\n".join(files_touched[:30]) or "(none)",
        turn_sample=kb_common.sample_turns(turns),
    )
    raw = kb_common.chat(_task_model(), prompt)
    try:
        candidates = json.loads(_strip_json_fences(raw))
    except json.JSONDecodeError as e:
        raise kb_common.LLMError(f"librarian returned unparseable JSON: {raw[:300]!r}") from e
    if not isinstance(candidates, list):
        raise kb_common.LLMError(f"librarian returned non-list JSON: {raw[:300]!r}")
    out = []
    for c in candidates:
        if not isinstance(c, dict):
            continue
        vtype = c.get("type")
        title = c.get("title")
        facts = c.get("facts")
        if not (isinstance(vtype, str) and isinstance(title, str) and isinstance(facts, list)):
            continue
        slug = c.get("slug") or kb_common.slugify(title)
        # "product" is deliberately excluded even though it's a valid
        # VAULT_ENTITY_TYPES member — product pages are seed-script/registry
        # -only (setup/templates/vault/repo-registry.yaml is the curated
        # source of truth), never something the live harvester's LLM pass
        # should invent mid-session. Route any hallucinated "product" to
        # fallback for human triage instead of silently creating one.
        out.append({
            "type": vtype if vtype in LIBRARIAN_ALLOWED_TYPES else "fallback",
            "title": title,
            "slug": kb_common.slugify(str(slug)),
            "facts": [str(f) for f in facts if str(f).strip()],
        })
    return out


def _target_path(base: Path, entry: dict[str, Any]) -> Path:
    vtype = entry["type"]
    if vtype == "fallback":
        return kb_common.needs_review_dir(base) / f"{entry['slug']}.md"
    return kb_common.vault_type_dir(base, vtype) / f"{entry['slug']}.md"


def _merge_pass(existing_md: str, facts: list[str], now: datetime) -> str:
    today = now.date().isoformat()
    prompt = DIFF_PROMPT.format(
        existing=existing_md,
        facts="\n".join(f"- {f}" for f in facts),
        today=today,
    )
    raw = kb_common.chat(_task_model(), prompt)
    return _strip_json_fences(raw)


def _write_entry(base: Path, entry: dict[str, Any], now: datetime) -> Path | None:
    path = _target_path(base, entry)
    facts = entry["facts"]
    if not facts:
        return None

    if path.exists():
        existing_md = path.read_text()
        updated_md = _merge_pass(existing_md, facts, now)
    else:
        updated_md = _render_fresh_file(entry["type"], facts, now)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(updated_md)
    return path


async def harvest(
    path: Path,
    g: Graphiti,
    group_id: str,
    session_ctx: dict[str, Any],
    intent: str,
    topics: list[str],
    turns: list[tuple[str, str, str | None]],
    files_touched: list[str],
    first_ts: str | None,
) -> tuple[bool, list[str]]:
    """Run the librarian + diff/merge + write + reindex pipeline for one
    session transcript.

    Returns (wrote_anything, episode_names_touched) — the episode names are
    threaded back into harvest_session.py's post-ingest passes so they scope
    tautology/ephemera/categorize cleanup to what THIS session actually
    touched, instead of a session-episode-name prefix that no longer exists.
    """
    base = kb_common.vault_path()
    if not base.exists():
        raise HarvestError(f"vault path does not exist: {base} (run `make kb-vault-init`)")

    now = kb_common.parse_ts(first_ts)
    candidates = _librarian_pass(intent, topics, session_ctx, turns, files_touched)
    if not candidates:
        log.info("librarian pass found nothing vault-worthy for this session")
        return False, []

    # Candidates are independent (different target files, no shared state
    # until each is written) — run them concurrently rather than one after
    # another. _write_entry's merge pass is a blocking subprocess call
    # (kb_common.chat), so it goes through asyncio.to_thread
    # to avoid blocking the event loop; the semaphore matches the
    # SEMAPHORE_LIMIT convention graphiti-core itself uses for the same
    # concern (see env.sh).
    sem = asyncio.Semaphore(int(os.environ.get("SEMAPHORE_LIMIT", "5")))
    failures: list[str] = []

    async def _process(entry: dict[str, Any]) -> str | None:
        async with sem:
            try:
                written_path = await asyncio.to_thread(_write_entry, base, entry, now)
                if written_path is None:
                    return None
                rel = kb_common.rel_to_vault(written_path, base)
                outcome = await vault_reindex.index_file(g, group_id, written_path)
                if outcome == "failed":
                    failures.append(f"reindex failed for {written_path}")
                    return None
                log.info("wrote+indexed %s (%s, %d facts, outcome=%s)",
                          written_path, entry["type"], len(entry["facts"]), outcome)
                # Only "indexed" means new facts actually landed this run —
                # "unchanged" means the merge pass produced byte-identical
                # content (a true Mem0 NOOP), so there's nothing fresh for
                # the post-ingest passes to scope to.
                return f"vault:{rel}" if outcome == "indexed" else None
            except Exception as e:
                failures.append(f"{entry.get('title')!r}: {e}")
                return None

    results = await asyncio.gather(*(_process(entry) for entry in candidates))
    if failures:
        raise HarvestError("; ".join(failures))
    episode_names = [name for name in results if name]
    return bool(episode_names), episode_names
