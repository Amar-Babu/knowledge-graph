"""State files the SessionStart hook reads to warn that ingestion is broken."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

STATE_DIR = Path.home() / ".claude" / "graphiti" / "state"


def record_failure(error: str, state_dir: Path = STATE_DIR) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    reason = " ".join(error.split())[:200]
    if "login" in reason.lower() or "401" in reason or "403" in reason:
        reason = "Claude login rejected, run `claude` and log in again. " + reason
    (state_dir / "health.txt").write_text(f"{datetime.now():%Y-%m-%d %H:%M} {reason}\n")


def record_ok(state_dir: Path = STATE_DIR) -> None:
    (state_dir / "health.txt").unlink(missing_ok=True)
