"""
Patch for graphiti_mcp_server.py — wrap search_memory_facts results with
actionable framing so the model is more likely to ACT on hits, not just
acknowledge them.

The shipped response is a flat `facts: [dict, ...]` with no guidance on
how to use them. Models routinely retrieve a high-quality fact ("we
went with X over Y because Z") and then proceed with Y anyway because
nothing in the response tells them to apply it.

This patch adds:

  1. A per-fact `recall_hint` string with the fact's recorded date,
     invalidation status (if any), and a brief usage prompt. e.g.:
       "Recorded 12d ago, usage_count=3. If still relevant, follow it."

  2. A response-level `message` upgrade to:
       "Found N facts from prior sessions. Treat these as authoritative
        unless the current code contradicts them. If a fact is wrong,
        write a corrected fact via add_memory; do not silently ignore."

The patch is idempotent and works at module-load time. It re-runs the
existing search handler then enriches the result; it does NOT bypass
the existing usage-tracking patch.

Apply via setup/Makefile (_install-patches).
"""

import sys
from pathlib import Path

TARGET = Path.home() / ".claude/graphiti/graphiti/mcp_server/src/graphiti_mcp_server.py"

if not TARGET.exists():
    print(f"target not found: {TARGET}", file=sys.stderr)
    sys.exit(1)

code = TARGET.read_text()

HELPER = '''
# ── Fact response framing (patched by knowledge-graph/setup/patches) ──────
from datetime import datetime as _dt_for_framing, timezone as _tz_for_framing

def _recall_hint(fact_dict: dict) -> str:
    """Build a one-line usage prompt for a fact. Tells the model:
    age, retrieval frequency, validity, and whether it should ACT on it.
    Models follow explicit guidance more reliably than implicit cues."""
    parts = []
    created = fact_dict.get("created_at") or fact_dict.get("valid_at")
    if isinstance(created, str):
        try:
            ts = _dt_for_framing.fromisoformat(created.replace("Z", "+00:00"))
            age_days = (_dt_for_framing.now(_tz_for_framing.utc) - ts).days
            parts.append(f"recorded {age_days}d ago")
        except Exception:
            pass
    attrs = fact_dict.get("attributes") or {}
    uc = attrs.get("usage_count") if isinstance(attrs, dict) else None
    if isinstance(uc, (int, float)) and uc > 0:
        parts.append(f"retrieved {int(uc)}x previously")
    if fact_dict.get("invalid_at"):
        parts.append("INVALIDATED — superseded; verify against current code")
    if not parts:
        return "If still relevant, follow this fact; otherwise correct via add_memory."
    return ", ".join(parts) + ". If still relevant, follow it; otherwise correct via add_memory."


def _frame_facts(facts: list[dict]) -> list[dict]:
    """Enrich each fact with a recall_hint field. Pure function, idempotent."""
    out = []
    for f in facts:
        if not isinstance(f, dict):
            out.append(f)
            continue
        if "recall_hint" not in f:
            f = dict(f)
            f["recall_hint"] = _recall_hint(f)
        out.append(f)
    return out


_FRAMED_MESSAGE = (
    "Found %d facts from prior sessions. Treat these as authoritative unless "
    "the current code clearly contradicts them. If a fact is wrong, write a "
    "corrected fact via add_memory rather than silently ignoring it."
)
# ── End fact response framing patch ───────────────────────────────────────
'''

if "_recall_hint" not in code:
    marker = "@mcp.tool()"
    idx = code.index(marker)
    code = code[:idx] + HELPER + "\n" + code[idx:]
    print("  ✓ inserted _recall_hint + _frame_facts helpers")
else:
    print("  ○ recall_hint helpers already present")

# Wrap the search_memory_facts return path. The existing line is:
#   return FactSearchResponse(message='Facts retrieved successfully', facts=facts)
# We want to swap the message + frame the facts.
ORIG_RETURN = "return FactSearchResponse(message='Facts retrieved successfully', facts=facts)"
WRAPPED_RETURN = (
    "facts = _frame_facts(facts)\n        "
    "return FactSearchResponse(message=_FRAMED_MESSAGE % len(facts), facts=facts)"
)

if "_frame_facts(facts)" in code:
    print("  ○ search_memory_facts already wrapped")
elif ORIG_RETURN in code:
    code = code.replace(ORIG_RETURN, WRAPPED_RETURN, 1)
    print("  ✓ wrapped search_memory_facts return")
else:
    print("  ✗ search_memory_facts return line not found — graphiti upstream changed?",
          file=sys.stderr)
    sys.exit(2)

TARGET.write_text(code)
print(f"  wrote {TARGET}")
