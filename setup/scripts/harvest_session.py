#!/usr/bin/env python3
"""
Parse a Claude Code session transcript (JSONL) and delegate extraction to
the vault-backed KB pipeline.

The vault (an Obsidian-compatible tree of markdown files, see kb_common.
vault_path()) is ground truth: human-readable, human-editable, git-shareable.
Graphiti/Neo4j is a REBUILDABLE INDEX over those files, not the source of
data itself. This script is a thin orchestrator:

  1. parse the transcript (parse_jsonl) + derive git-aware session context
     (session_context) and touched files (_collect_touched_files).
  2. run cheap aux passes: one-sentence intent, 1-3 topic labels.
  3. build the Graphiti client and delegate the actual extraction to
     vault_harvester.harvest() — it runs a "librarian" LLM pass to find
     vault-worthy entities, diffs/merges them into markdown files on disk,
     and reindexes each written file into the graph.
  4. run post-ingest cleanup (tautology drop, ephemera archive, category
     tagging) scoped to the episodes vault_harvester touched this run.

Usage:
    harvest_session.py <path-to-session.jsonl> [--force]

State:
    ~/.claude/graphiti/state/processed.txt   # append-only, flock-guarded

Env required (from ~/.claude/graphiti/env.sh):
    MODEL_NAME, SMALL_MODEL_NAME,
    TASK_MODEL_NAME, EMBEDDING_MODEL, NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD,
    KB_VAULT_PATH
"""

from __future__ import annotations

# Must import BEFORE graphiti_core: patches json.dumps to handle neo4j.time types
import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).parent))
import _neo4j_json_patch  # noqa: F401


import argparse
import asyncio
import fcntl
import json
import logging
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from pydantic import BaseModel, Field  # type: ignore

import kb_common
import kb_health
from redact import redact

if TYPE_CHECKING:
    from graphiti_core import Graphiti  # type: ignore

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
log = logging.getLogger("harvest")

STATE_DIR = Path.home() / ".claude" / "graphiti" / "state"
STATE_FILE = STATE_DIR / "processed.txt"

# ── Typed entity extraction ────────────────────────────────────────────────
# Mirrors the entity_types defined in setup/templates/config-local.yaml so
# that add_episode can extract typed nodes (Decision, Lesson, Problem, …).
# Each entry is a pydantic BaseModel — its __doc__ is the description passed
# to the extraction LLM as a hint. `file_ref` is an OPTIONAL field (default
# None) so extraction never fails when the fact isn't tied to a vault file —
# vault_reindex.py is what actually populates it when indexing vault pages.
_FILE_REF_FIELD = Field(
    default=None,
    description=(
        "If this entity is documented in a vault file, its path relative to "
        "the vault base (e.g. 'repo/knowledge-graph.md'); otherwise null."
    ),
)


def _make_entity_type(name: str, description: str) -> type:
    return type(name, (BaseModel,), {
        "__doc__": description,
        "__annotations__": {"file_ref": Optional[str]},
        "file_ref": _FILE_REF_FIELD,
    })

HARVEST_ENTITY_TYPES: dict[str, type] = {
    "Preference":  _make_entity_type("Preference",  "User preferences, conventions, coding style choices"),
    "Requirement": _make_entity_type("Requirement", "Specific needs, features, functionality to fulfill"),
    "Procedure":   _make_entity_type("Procedure",   "Standard operating procedures, sequential instructions, build/deploy steps"),
    "Project":     _make_entity_type("Project",     "A software project or repository"),
    "Technology":  _make_entity_type("Technology",  "Language, framework, library, tool, service"),
    "Problem":     _make_entity_type("Problem",     "A bug, error, failure mode, or issue encountered"),
    "Solution":    _make_entity_type("Solution",    "A fix, workaround, or approach that solved a Problem"),
    "Decision":    _make_entity_type("Decision",    "An architecture or implementation decision with rationale"),
    "Lesson":      _make_entity_type("Lesson",      "A general learning or insight derived from a session"),
}

# Canonical topic taxonomy — stable labels that bridge projects.
TOPIC_TAXONOMY = [
    "auth",
    "observability",
    "ci-cd",
    "testing",
    "performance",
    "security",
    "database",
    "api-design",
    "kubernetes",
    "networking",
    "error-handling",
    "deployment",
    "logging",
    "configuration",
    "migration",
    "refactoring",
    "tooling",
    "documentation",
    "code-review",
    "dependency-management",
    "data-pipeline",
    "frontend",
    "cli",
    "mcp-tools",
    "graph-kb",
]

TICKET_KEY_RE = re.compile(r"[A-Z][A-Z0-9]{1,10}-\d{1,6}")


# Present in every search_memory_facts reply, including ones relayed by another tool.
MEMORY_RESULT_MARKER = "facts from prior sessions"
SYSTEM_REMINDER_RE = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)


class HarvestError(RuntimeError):
    pass


# ── State file: atomic append/read ─────────────────────────────────────────


def load_processed() -> set[str]:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    if not STATE_FILE.exists():
        return set()
    return {line.strip() for line in STATE_FILE.read_text().splitlines() if line.strip()}


def mark_processed(session_id: str) -> None:
    """Append-and-flock write; safe for 10+ parallel writers."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with STATE_FILE.open("a") as f:
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            f.write(session_id + "\n")
            f.flush()
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


# ── JSONL parsing + content extraction ─────────────────────────────────────


def parse_jsonl(path: Path):
    """Return (session_id, cwd, turns, first_ts, files_touched).

    `turns` is a list of (role, text, ts) tuples — the per-turn timestamp
    is preserved for the librarian pass's turn sampling in vault_harvester.py.
    """
    session_id: str | None = None
    cwd: str | None = None
    first_ts: str | None = None
    turns: list[tuple[str, str, str | None]] = []
    files_touched: set[str] = set()
    memory_calls: set[str] = set()

    with path.open() as f:
        for raw in f:
            raw = raw.strip()
            if not raw:
                continue
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if obj.get("type") not in ("user", "assistant"):
                continue
            session_id = session_id or obj.get("sessionId")
            cwd = cwd or obj.get("cwd")
            turn_ts = obj.get("timestamp")
            first_ts = first_ts or turn_ts
            msg = obj.get("message") or {}
            role = msg.get("role") or obj.get("type")
            content = msg.get("content")

            # Harvest file paths from tool_use blocks while we're walking.
            _collect_touched_files(content, files_touched)

            text = _flatten_content(_without_memory_traffic(content, memory_calls))
            text = SYSTEM_REMINDER_RE.sub("", text)
            if text.strip():
                turns.append((role, text, turn_ts))
    return session_id, cwd, turns, first_ts, sorted(files_touched)


def _without_memory_traffic(content: Any, memory_calls: set[str]) -> Any:
    """Drop knowledge-graph calls and their results, which would be re-learned as new facts."""
    if not isinstance(content, list):
        return content
    kept = []
    for item in content:
        if isinstance(item, dict):
            if item.get("type") == "tool_use" and item.get("name", "").startswith("mcp__graphiti") \
                    and not item.get("name", "").endswith("__add_memory"):
                memory_calls.add(item.get("id", ""))
                continue
            if item.get("type") == "tool_result" and (
                    item.get("tool_use_id") in memory_calls
                    or MEMORY_RESULT_MARKER in json.dumps(item.get("content"))):
                continue
        kept.append(item)
    return kept


def _collect_touched_files(content: Any, out: set[str]) -> None:
    """Scan a message content block for tool_use inputs that reference files.

    Covers: Read/Edit/MultiEdit/Write/Bash(git add/commit) file paths."""
    if isinstance(content, list):
        for item in content:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "tool_use":
                name = item.get("name", "")
                inp = item.get("input") or {}
                if not isinstance(inp, dict):
                    continue
                p = inp.get("file_path") or inp.get("path") or inp.get("notebook_path")
                if isinstance(p, str) and "/" in p:
                    out.add(p)
                # MultiEdit edits array
                for e in inp.get("edits", []) or []:
                    if isinstance(e, dict):
                        p2 = e.get("file_path")
                        if isinstance(p2, str) and "/" in p2:
                            out.add(p2)


def _flatten_content(content: Any) -> str:
    if isinstance(content, str):
        return redact(content)
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict):
                t = item.get("type")
                if t == "text":
                    parts.append(redact(item.get("text", "")))
                elif t == "tool_use":
                    name = item.get("name", "")
                    inp = item.get("input")
                    parts.append(f"[tool_use {name}: {redact(json.dumps(inp))[:300]}]")
                elif t == "tool_result":
                    r = item.get("content")
                    # Widened from 600 → 1200: errors/stack-traces are the
                    # highest-value lesson source and were being clipped.
                    r_text = _flatten_content(r)[:1200]
                    parts.append(f"[tool_result: {r_text}]")
                elif t == "thinking":
                    # Previously dropped entirely. Now we keep a compact
                    # summary so the extractor sees *why* a change was made
                    # (the reasoning often contains the non-obvious lesson).
                    thinking_text = redact(item.get("thinking", "").strip())
                    if thinking_text:
                        parts.append(f"[reasoning: {thinking_text[:400]}]")
            elif isinstance(item, str):
                parts.append(redact(item))
        return "\n".join(p for p in parts if p)
    if isinstance(content, dict):
        return _flatten_content(content.get("content"))
    return ""


# ── Git-aware session context ──────────────────────────────────────────────


def _git(cwd: str, *args: str) -> str | None:
    try:
        r = subprocess.run(
            ["git", "-C", cwd, *args],
            capture_output=True, text=True, timeout=3,
        )
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


def session_context(cwd: str | None, turns: list[tuple[str, str]]) -> dict[str, Any]:
    ctx: dict[str, Any] = {
        "project": "unknown",
        "repo_url": None,
        "cwd": cwd,
        "repo_root": None,
        "branch": None,
        "is_worktree": False,
        "ticket_id": None,
    }
    if not cwd or not Path(cwd).exists():
        return ctx

    remote = _git(cwd, "config", "--get", "remote.origin.url")
    toplevel = _git(cwd, "rev-parse", "--show-toplevel")
    common = _git(cwd, "rev-parse", "--git-common-dir")
    if remote:
        ctx["repo_url"] = remote
    if toplevel:
        ctx["repo_root"] = toplevel
        if common:
            ctx["is_worktree"] = Path(common).parent != Path(toplevel)
    if remote or toplevel:
        ctx["project"] = kb_common.project_name_from_git_info(remote, toplevel, cwd)

    branch = _git(cwd, "rev-parse", "--abbrev-ref", "HEAD")
    if branch and branch != "HEAD":
        ctx["branch"] = branch

    # Ticket: branch first, then first user turn
    if ctx["branch"]:
        m = TICKET_KEY_RE.search(ctx["branch"])
        if m:
            ctx["ticket_id"] = m.group(0)
    if not ctx["ticket_id"]:
        for tup in turns[:20]:
            role, text = tup[0], tup[1]
            if role.lower() == "user":
                m = TICKET_KEY_RE.search(text)
                if m:
                    ctx["ticket_id"] = m.group(0)
                    break
    return ctx


# ── aux passes: intent + topics ─────────────────────────────────────


def _chat(model: str, prompt: str) -> str:
    """Best-effort call for optional metadata; returns "" on failure."""
    try:
        return kb_common.chat(model, prompt)
    except kb_common.LLMError as e:
        log.warning("aux LLM call failed: %s", e)
        return ""


def extract_intent(turns: list[tuple[str, str]]) -> str:
    if not turns:
        return ""
    # Use the first few user+assistant turns — session goal is usually stated here
    head = []
    for tup in turns[:6]:
        role, text = tup[0], tup[1]
        head.append(f"{role.upper()}: {text[:800]}")
    prompt = (
        "A developer had a coding-assistant session. Below are the opening "
        "turns. In one short sentence (max 25 words), state the developer's "
        "INTENT for the session. Output only the sentence, no preamble.\n\n"
        "---\n" + "\n\n".join(head) + "\n---"
    )
    model = os.environ.get("TASK_MODEL_NAME", "haiku")
    txt = _chat(model, prompt)
    return txt.splitlines()[0].strip() if txt else ""


def classify_topics(turns: list[tuple[str, str, str | None]], intent: str) -> list[str]:
    # Send intent + a sample of content; the taxonomy is the fixed label set.
    sample = "\n".join(f"{tup[0]}: {tup[1][:300]}" for tup in turns[:15])
    prompt = (
        "Given a coding-session intent and content sample, pick 1 to 3 topic "
        "labels from THIS FIXED LIST (no others, no new labels):\n"
        + ", ".join(TOPIC_TAXONOMY)
        + "\n\nIntent: " + (intent or "(unknown)")
        + "\n\nContent sample:\n" + sample[:3000]
        + "\n\nRespond with ONLY comma-separated labels, nothing else."
    )
    model = os.environ.get("TASK_MODEL_NAME", "haiku")
    txt = _chat(model, prompt)
    out = []
    for raw in txt.replace("\n", ",").split(","):
        t = raw.strip().lower()
        if t in TOPIC_TAXONOMY:
            out.append(t)
    return out[:3]


# ── Main ingest ────────────────────────────────────────────────────────────


async def ingest(path: Path, force: bool = False, skip_short: int = 2) -> bool:
    processed = load_processed()
    session_id, cwd, turns, first_ts, files_touched = parse_jsonl(path)

    if not session_id:
        log.info("skip %s: no sessionId", path.name)
        return False
    if session_id in processed and not force:
        log.info("skip %s: already processed", session_id[:8])
        return False
    if len(turns) < skip_short:
        log.info("skip %s: only %d turns", session_id[:8], len(turns))
        mark_processed(session_id)
        return False

    # Aux passes — independent of Graphiti
    ctx = session_context(cwd, turns)
    intent = extract_intent(turns)
    topics = classify_topics(turns, intent)

    # Build Graphiti client (shared construction — see kb_common.build_graphiti_client)
    g = kb_common.build_graphiti_client()

    # SINGLE global group_id — cross-session / cross-project linking comes for free
    group_id = os.environ.get("GRAPHITI_GROUP_ID", "claude_sessions_main")

    try:
        await g.build_indices_and_constraints()

        # Delegated import (not module-level) to avoid a circular import:
        # vault_reindex imports HARVEST_ENTITY_TYPES from this module.
        import vault_harvester

        wrote_anything, episode_names = await vault_harvester.harvest(
            path,
            g=g,
            group_id=group_id,
            session_ctx=ctx,
            intent=intent,
            topics=topics,
            turns=turns,
            files_touched=files_touched,
            first_ts=first_ts,
        )

        mark_processed(session_id)
        if wrote_anything:
            log.info("session %s done: %d vault file(s) updated, intent=%r, topics=%s, files=%d",
                     session_id[:8], len(episode_names), intent, topics, len(files_touched))
            # Post-ingest passes below are scoped to the episodes
            # vault_harvester just touched (episode_names), not a
            # session-name prefix — episodes are now named "vault:<rel>",
            # one per vault file, not "session-<id>-p<i>".
            try:
                dropped = await _post_ingest_drop_tautologies(g, group_id, episode_names)
                if dropped:
                    log.info("  dropped %d tautological facts for session %s",
                             dropped, session_id[:8])
            except Exception as e:
                log.debug("tautology cleanup skipped: %s", e)
            try:
                ephemera = await _post_ingest_archive_ephemera(g, group_id, episode_names)
                if ephemera:
                    log.info("  archived %d ephemeral-narration facts for session %s",
                             ephemera, session_id[:8])
            except Exception as e:
                log.debug("ephemera archive skipped: %s", e)
            try:
                tagged = await _post_ingest_categorize(g, group_id, episode_names)
                if tagged:
                    log.info("  categorized %d facts for session %s",
                             tagged, session_id[:8])
            except Exception as e:
                log.debug("post-ingest categorize skipped: %s", e)
            return True
        log.info("session %s: nothing vault-worthy", session_id[:8])
        return False
    finally:
        await g.close()


async def _episode_uuids_by_name(g: Graphiti, group_id: str, episode_names: list[str]) -> list[str]:
    """Resolve vault episode names (e.g. 'vault:repo/foo.md') to their
    current Episodic UUIDs, so post-ingest passes can scope facts via
    `r.episodes` (which stores UUIDs, not names)."""
    if not episode_names:
        return []
    async with g.driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        res = await s.run(
            """
            MATCH (e:Episodic {group_id: $gid})
            WHERE e.name IN $names
            RETURN collect(e.uuid) AS uuids
            """,
            {"gid": group_id, "names": episode_names},
        )
        rec = await res.single()
        return list(rec["uuids"]) if rec else []


def _fact_scope() -> str:
    """WHERE fragment matching facts produced by the given episode UUIDs
    (param: $eps)."""
    return "any(e IN coalesce(r.episodes, []) WHERE e IN $eps)"


async def _post_ingest_drop_tautologies(g: Graphiti, group_id: str, episode_names: list[str]) -> int:
    """Delete tautological facts that the LLM occasionally emits despite the
    librarian prompt's "do not extract" guidance.

    Targets ONLY facts produced by the vault episodes touched THIS run.

    Returns the number of edges deleted. We DELETE rather than soft-invalidate
    because (1) these facts have no historical value — they were always
    tautologies — and (2) Neo4j's MATCH-DELETE keeps the graph cleaner for
    future summary regeneration.
    """
    eps = await _episode_uuids_by_name(g, group_id, episode_names)
    if not eps:
        return 0
    # Cypher regex (java.util.regex flavour) — case-insensitive via (?i).
    noise_regexes = [
        r"(?i).*\bsession\b.*\bbelongs to\b.*\bproject\b.*",
        r"(?i).*\bsession\b.*\baddresses\b.*\btopic\b.*",
        r"(?i).*\bsession\b.*\brun on\b.*\bbranch\b.*",
    ]
    or_clause = " OR ".join(f"r.fact =~ $pat{i}" for i in range(len(noise_regexes)))
    params: dict[str, Any] = {"gid": group_id, "eps": eps}
    for i, pat in enumerate(noise_regexes):
        params[f"pat{i}"] = pat
    scope = _fact_scope()
    async with g.driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        # Two-step: count first (for logging) then delete. Cypher does not
        # let us RETURN aggregates over a relationship that's been DELETEd.
        res = await s.run(
            f"""
            MATCH (src)-[r:RELATES_TO {{group_id: $gid}}]->(dst)
            WHERE {scope}
              AND r.fact IS NOT NULL
              AND ({or_clause})
            RETURN count(r) AS n
            """,
            params,
        )
        rec = await res.single()
        n = int(rec["n"]) if rec else 0
        if n == 0:
            return 0
        await s.run(
            f"""
            MATCH (src)-[r:RELATES_TO {{group_id: $gid}}]->(dst)
            WHERE {scope}
              AND r.fact IS NOT NULL
              AND ({or_clause})
            DELETE r
            """,
            params,
        )
        return n


# Ephemeral session-narration patterns — one-time actions/statuses that have
# no reuse value ("Session X executed /login and it succeeded"). Archived
# (invalid_at stamped, reason 'ephemeral-narration'), never deleted, so the
# preservation-first policy holds and anything misjudged is recoverable.
EPHEMERA_REGEXES = [
    r"(?i)^\s*(the\s+)?session[- ].{0,40}\b(executed|ran|launched|invoked|opened|logged in|performed|continued|resumed|proceeded|involved|focused on|worked on)\b.*",
    r"(?i)^\s*(the\s+)?session[- ].{0,40}\b(saved|generated|produced|exported|wrote)\b.*\b(file|files|json|csv|output|report)s?\b.*",
    r"(?i)^\s*(the\s+)?session[- ].{0,40}\b(searched|checked|verified|reviewed|examined|inspected|looked)\b.*",
    r"(?i).*\blogin was successful\b.*",
]
# A fact matching an ephemera pattern is still kept if it also matches a
# knowledge pattern (decision/lesson/fix language) — narration wrappers around
# real findings must survive.
EPHEMERA_KEEP_GUARD = (
    r"(?i).*(decided|chose|lesson|gotcha|because|root cause|workaround|"
    r"must |never |always |fails|breaks|requires|fixed by).*"
)


async def _post_ingest_archive_ephemera(g: Graphiti, group_id: str, episode_names: list[str]) -> int:
    """Archive (not delete) ephemeral narration facts from this run's vault episodes."""
    eps = await _episode_uuids_by_name(g, group_id, episode_names)
    if not eps:
        return 0
    or_clause = " OR ".join(f"r.fact =~ $eph{i}" for i in range(len(EPHEMERA_REGEXES)))
    params: dict[str, Any] = {
        "gid": group_id, "eps": eps,
        "guard": EPHEMERA_KEEP_GUARD,
    }
    for i, pat in enumerate(EPHEMERA_REGEXES):
        params[f"eph{i}"] = pat
    scope = _fact_scope()
    async with g.driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        res = await s.run(
            f"""
            MATCH (src)-[r:RELATES_TO {{group_id: $gid}}]->(dst)
            WHERE {scope}
              AND r.fact IS NOT NULL
              AND r.invalid_at IS NULL
              AND coalesce(r.pinned, false) = false
              AND ({or_clause})
              AND NOT r.fact =~ $guard
            SET r.invalid_at = datetime(),
                r.invalid_reason = 'ephemeral-narration'
            RETURN count(r) AS n
            """,
            params,
        )
        rec = await res.single()
        return int(rec["n"]) if rec else 0


async def _post_ingest_categorize(g: Graphiti, group_id: str, episode_names: list[str]) -> int:
    """Tag facts from this run's vault episodes with category + pinned flags.

    Mirrors the pattern set in kb_categorize.sh so that every session's facts
    are automatically classified without relying on the manual backfill script.
    Runs immediately after _post_ingest_drop_tautologies.

    Category/pinned pairs (Java regex, case-insensitive):
      decision  → pinned  — "decided", "chose X over", "ADR:", "architecture decision"
      lesson    → pinned  — "lesson", "gotcha", "learned that", "non-obvious", "found that ... fails"
      convention→ pinned  — "always use/do", "never use", "convention", "we always/never"
      adr       → pinned  — "from now on we", "going forward", "policy:"
      workaround→ pinned  — "workaround", "fixed by", "patch required", "the trick"
      requirement → not   — "must be", "must have", "is required", "needs to be"

    Uses coalesce() so manually-set values are never overwritten.
    SET-only, never deletes. Safe to re-run (idempotent).

    Returns the number of facts tagged.
    """
    eps = await _episode_uuids_by_name(g, group_id, episode_names)
    if not eps:
        return 0
    scope = _fact_scope()
    patterns: list[tuple[str, str, bool]] = [
        ("decision",   r"(?i).*(decided|architecture decision|chose .{1,30} over|we picked|selected .{1,20} because|ADR:).*", True),
        ("lesson",     r"(?i).*(lesson|gotcha|learned that|non.obvious|found that .{0,30}(fails|breaks|causes|requires)|took .{0,10}(min|hour).{0,10}to find).*", True),
        ("convention", r"(?i).*(always (use|do|prefer|avoid)|never (use|do|set|commit|run)|convention|standard practice|we use |we always|we never).*", True),
        ("adr",        r"(?i).*(from now on we|going forward|policy:|ADR |our policy).*", True),
        ("workaround", r"(?i).*(workaround|fixed by|patch required|not obvious|hacky|the trick|had to |force.{0,10}(restart|rebuild|reset)).*", True),
        ("requirement",r"(?i).*(must be|must have|must not|is required|needs to be|has to be).*", False),
    ]
    total_tagged = 0
    async with g.driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
        for category, regex, pinned in patterns:
            pin_clause = ", r.pinned = true" if pinned else ""
            result = await s.run(
                f"""
                MATCH (src)-[r:RELATES_TO {{group_id: $gid}}]->(dst)
                WHERE r.invalid_at IS NULL
                  AND r.fact IS NOT NULL
                  AND r.fact =~ $regex
                  AND {scope}
                SET r.category = coalesce(r.category, $cat){pin_clause}
                RETURN count(r) AS n
                """,
                {"gid": group_id, "regex": regex, "eps": eps, "cat": category},
            )
            rec = await result.single()
            n = int(rec["n"]) if rec else 0
            total_tagged += n
    return total_tagged


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", help="Path to Claude Code session JSONL")
    ap.add_argument("--force", action="store_true", help="Re-ingest even if marked processed")
    args = ap.parse_args()
    p = Path(args.path)
    if not p.is_file():
        log.error("not a file: %s", p)
        return 2
    try:
        ingested = asyncio.run(ingest(p, force=args.force))
    except Exception as e:
        log.error("harvest failed, session left unprocessed: %s", e)
        kb_health.record_failure(str(e))
        return 1
    # A skipped session made no model call, so it says nothing about health.
    if ingested:
        kb_health.record_ok()
    return 0


if __name__ == "__main__":
    sys.exit(main())
