"""Loads ~/.claude/graphiti/env.sh (a bash script) into os.environ once per process.

env.sh is the single source of truth for Neo4j creds and
model names (see repo docs/DATA-MODEL.md and setup/Makefile). It's a bash
script, not a .env file, so we shell out once and parse the resulting
environment rather than re-implementing bash semantics in Python.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ENV_SH_PATH = Path(os.environ.get("GRAPHITI_ENV_SH", str(Path.home() / ".claude" / "graphiti" / "env.sh")))

_loaded = False


def ensure_env_loaded() -> None:
    global _loaded
    if _loaded:
        return
    if not ENV_SH_PATH.exists():
        raise RuntimeError(f"env.sh not found at {ENV_SH_PATH} — cannot start without KB runtime config")

    result = subprocess.run(
        ["bash", "-lc", f"source {ENV_SH_PATH} && env -0"],
        capture_output=True,
        check=True,
    )
    for pair in result.stdout.split(b"\0"):
        if not pair:
            continue
        key, _, value = pair.decode("utf-8", errors="replace").partition("=")
        if key:
            os.environ.setdefault(key, value)
    _loaded = True
