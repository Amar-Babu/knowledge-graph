#!/usr/bin/env python3
"""
Shared helpers for the vault-backed KB pipeline.

Consolidates logic that harvest_session.py and briefing_generator.py each
re-implemented independently (project-derivation, slugify) and adds the
new vault-path / content-hash primitives the vault_harvester /
vault_reindex / vault_seed_from_graph scripts share.

Import this BEFORE graphiti_core / neo4j in any script that also imports
_neo4j_json_patch, to keep the "patch before graphiti" ordering intact —
kb_common itself does not touch neo4j or graphiti_core.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import claude_cli
from claude_cli import LLMError  # noqa: F401

SLUG_SAFE = re.compile(r"[^a-z0-9._-]+")

# ── Noise-fact filtering ────────────────────────────────────────────────────
# Shared by briefing_generator.py and vault_seed_from_graph.py so the
# "what counts as structural glue" threshold lives in exactly one place.
MIN_FACT_CHARS = 50
NOISE_FACT_PATTERNS = [
    re.compile(r"\bbelongs to\b.*\bproject\b", re.I),
    re.compile(r"\baddresses (the )?topic\b", re.I),
    re.compile(r"\b(was )?run on\b.*\bbranch\b", re.I),
    re.compile(r"\bis a session of\b", re.I),
]


def is_noise(fact: str) -> bool:
    if not fact or len(fact) < MIN_FACT_CHARS:
        return True
    return any(p.search(fact) for p in NOISE_FACT_PATTERNS)


def filter_facts(facts: list[str]) -> list[str]:
    return [f for f in facts if not is_noise(f)]

# Types recognized by the vault templates (setup/templates/vault/*.md).
# "fallback" is the catch-all for anything the librarian pass can't classify.
# "product" is seed-script/registry-only (see load_repo_registry below) — the
# live harvester never creates one on its own, product membership is a
# curated decision. "architecture" is a normal ongoing type both the seed
# script and the live harvester can create.
VAULT_ENTITY_TYPES = ("repo", "wiki", "tool", "person", "decision", "product", "architecture", "fallback")

DEFAULT_VAULT_PATH = "$HOME/Documents/Obsidian Vault/Knowledge-Base"

DEFAULT_REPO_REGISTRY_PATH = (
    "$HOME/.claude/graphiti/graphiti/mcp_server/config/repo-registry.yaml"
)


def slugify(name: str) -> str:
    """Lowercase, filesystem/URL-safe slug. Shared by briefings, vault
    filenames, and dossier lookups so the same project always maps to the
    same slug everywhere."""
    return SLUG_SAFE.sub("-", name.lower()).strip("-")


def vault_path() -> Path:
    """Resolve the configurable Obsidian vault base path.

    Reads KB_VAULT_PATH from the environment (set in setup/scripts/env.sh).
    Falls back to the default vault location.
    Callers should ensure env.sh has been sourced before calling this.
    """
    raw = os.environ.get("KB_VAULT_PATH", "").strip()
    if not raw:
        raw = DEFAULT_VAULT_PATH
    return Path(os.path.expandvars(os.path.expanduser(raw)))


def rel_to_vault(path: Path, base: Path | None = None) -> str:
    """Convert an absolute path under the vault into a vault-relative
    POSIX-style string (portable across machines/users).

    Raises ValueError if `path` is not inside the vault base.
    """
    base = base or vault_path()
    return path.resolve().relative_to(base.resolve()).as_posix()


def abs_from_vault(rel: str, base: Path | None = None) -> Path:
    """Inverse of rel_to_vault: resolve a vault-relative path against a
    (possibly different-machine) vault base."""
    base = base or vault_path()
    return (base / rel).resolve()


def content_hash(path: Path) -> str:
    """sha256 of a file's bytes — used by vault_reindex to detect changed
    files without relying on mtime (which doesn't survive git clone/copy
    reliably)."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _git(cwd: str, *args: str) -> str | None:
    try:
        r = subprocess.run(
            ["git", "-C", cwd, *args],
            capture_output=True, text=True, timeout=3,
        )
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


def project_name_from_git_info(
    remote_url: str | None, toplevel: str | None, cwd: str,
) -> str:
    """Pure derivation step: prefer the git remote basename, fall back to
    the toplevel dir name (stripping a `--worktree` suffix), fall back to
    the cwd's own basename.

    Split out from project_from_cwd() so callers that already shelled out
    for `remote`/`toplevel` for other reasons (harvest_session.session_context()
    needs repo_url/repo_root regardless) can reuse this algorithm without
    re-running the same git subprocess calls a second time.
    """
    if remote_url:
        tail = remote_url.rstrip("/").split("/")[-1]
        if tail.endswith(".git"):
            tail = tail[:-4]
        if tail:
            return tail

    if toplevel:
        name = Path(toplevel).name
        if "--" in name:
            name = name.split("--", 1)[0]
        if name:
            return name

    return Path(cwd).name


def project_from_cwd(cwd: str) -> str:
    """Derive a project name from a working directory, shelling out to git
    itself. Single shared implementation used by harvest_session.py (via
    session_context(), see project_name_from_git_info()) and
    briefing_generator.py's project_from_cwd()."""
    remote = _git(cwd, "config", "--get", "remote.origin.url")
    toplevel = _git(cwd, "rev-parse", "--show-toplevel")
    return project_name_from_git_info(remote, toplevel, cwd)


def vault_type_dir(base: Path, entity_type: str) -> Path:
    """Vault subdirectory for a given template type, e.g. <vault>/repo/."""
    t = entity_type if entity_type in VAULT_ENTITY_TYPES else "fallback"
    return base / t


def needs_review_dir(base: Path) -> Path:
    return base / "_needs-review"


def repo_registry_path() -> Path:
    """Resolve the curated repo→product registry path.

    Reads KB_REPO_REGISTRY_PATH from the environment; falls back to the
    install location `setup/Makefile`'s _install-scripts target copies
    setup/templates/vault/repo-registry.yaml to (copy-if-missing, so user
    edits accumulate across `make install` re-runs).
    """
    raw = os.environ.get("KB_REPO_REGISTRY_PATH", "").strip()
    if not raw:
        raw = DEFAULT_REPO_REGISTRY_PATH
    return Path(os.path.expandvars(os.path.expanduser(raw)))


@functools.lru_cache(maxsize=1)
def load_repo_registry() -> dict:
    """Load the curated repo→product registry.

    Returns {"products": {}, "repos": {}} gracefully if the file doesn't
    exist yet or fails to parse — this registry is an optional enrichment
    signal, never a hard dependency for the vault pipeline to function.
    Cached (process-lifetime) since callers may check it per-entity across
    thousands of entities in one seeding run.
    """
    empty: dict = {"products": {}, "repos": {}}
    path = repo_registry_path()
    if not path.exists():
        return empty
    try:
        import yaml  # type: ignore
        with path.open() as f:
            data = yaml.safe_load(f) or {}
    except Exception:
        return empty
    return {
        "products": data.get("products") or {},
        "repos": data.get("repos") or {},
    }


def chat(model: str, prompt: str) -> str:
    return claude_cli.run(prompt, model)


def sample_turns(turns: list[tuple], budget: int = 48000, per_turn: int = 1200) -> str:
    """Render turns within `budget` chars, spread across the whole session."""
    lines = [f"{t[0].upper()}: {t[1][:per_turn]}" for t in turns]
    total = sum(len(l) + 1 for l in lines)
    if total <= budget:
        return "\n".join(lines)
    keep = max(2, len(lines) * budget // total)
    step = (len(lines) - 1) / (keep - 1)
    return "\n".join(lines[round(i * step)] for i in range(keep))[:budget]


def build_graphiti_client():
    """Construct the Graphiti client shared by every script that reads or writes the graph.

    Imports graphiti_core lazily so this module stays safe to import before
    a caller's own `import _neo4j_json_patch` (see module docstring).
    """
    from graphiti_core import Graphiti  # type: ignore
    from claude_graphiti import ClaudeCodeClient, LocalEmbedder, PassthroughReranker

    return Graphiti(
        uri=os.environ.get("NEO4J_URI", "bolt://localhost:7687"),
        user=os.environ.get("NEO4J_USER", "neo4j"),
        password=os.environ["NEO4J_PASSWORD"],
        llm_client=ClaudeCodeClient(),
        embedder=LocalEmbedder(),
        cross_encoder=PassthroughReranker(),
    )


def plain_neo4j_driver():
    """Plain (non-graphiti-core) neo4j driver for read-only Cypher scripts
    that don't need LLM extraction — briefing_generator.py and
    vault_seed_from_graph.py both use this instead of building a Graphiti
    client just to run read queries."""
    from neo4j import GraphDatabase  # type: ignore

    return GraphDatabase.driver(
        os.environ.get("NEO4J_URI", "bolt://localhost:7687"),
        auth=(os.environ.get("NEO4J_USER", "neo4j"),
              os.environ["NEO4J_PASSWORD"]),
    )


def run_query(session, cypher: str, **params) -> list[dict]:
    res = session.run(cypher, **params)
    return [dict(r) for r in res]


def parse_ts(ts: str | None) -> datetime:
    """Parse an ISO-8601 transcript timestamp, defaulting to now (UTC) if
    missing/unparseable. Shared by harvest_session.py's caller and
    vault_harvester.py, which threads the result through as Graphiti
    `reference_time` / the diff-merge pass's `now` — never `datetime.now()`
    directly, so behavior stays deterministic given the same transcript."""
    if not ts:
        return datetime.now(timezone.utc)
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return datetime.now(timezone.utc)
