"""
Patch for graphiti_mcp_server.py — log zero-result queries AND close the
query-miss→capture loop with an inline write nudge.

When Claude fires `search_facts("X")` or `search_nodes("X")` and the KB
returns nothing, that's a signal: either (a) we should write the missing fact,
or (b) the harvester needs to extract that pattern in future sessions.

The patch does two things:
  1. LOGS: appends a one-line JSON entry to query_misses.log for offline analysis.
  2. NUDGES inline: enriches the empty-result message so Claude sees a write
     prompt right then — "if you find the answer, capture it with add_memory."
     Closes the loop that was previously offline-only.

Both steps are idempotent.

Companion `make kb-query-misses` aggregates the log into a top-N report.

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
# ── Query-miss tracking (patched by knowledge-graph/setup/patches) ────────
import json as _json_for_misses
from datetime import datetime as _dt_for_misses, timezone as _tz_for_misses
from pathlib import Path as _Path_for_misses

_MISS_LOG = _Path_for_misses.home() / ".claude/graphiti/state/query_misses.log"

def _log_query_miss(tool: str, query: str, group_ids):
    """Append-only log of zero-result queries. Failure is silent — this
    must never affect the live search response."""
    try:
        _MISS_LOG.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": _dt_for_misses.now(_tz_for_misses.utc).isoformat(),
            "tool": tool,
            "query": (query or "")[:300],
            "group_ids": list(group_ids) if group_ids else [],
        }
        with _MISS_LOG.open("a") as f:
            f.write(_json_for_misses.dumps(entry) + "\\n")
    except Exception:
        pass
# ── End query-miss tracking patch ─────────────────────────────────────────
'''

if "_log_query_miss" not in code:
    marker = "@mcp.tool()"
    idx = code.index(marker)
    code = code[:idx] + HELPER + "\n" + code[idx:]
    print("  ✓ inserted _log_query_miss helper")
else:
    print("  ○ _log_query_miss already present")

# Hook into search_nodes "no relevant nodes" branch.
NODES_EMPTY = "return NodeSearchResponse(message='No relevant nodes found', nodes=[])"
NODES_EMPTY_LOGGED = (
    "_log_query_miss('nodes', query, effective_group_ids)\n            "
    + NODES_EMPTY
)
if "_log_query_miss('nodes'" in code:
    print("  ○ search_nodes miss tracker already present")
elif NODES_EMPTY in code:
    code = code.replace(NODES_EMPTY, NODES_EMPTY_LOGGED, 1)
    print("  ✓ wired search_nodes miss tracker")
else:
    print("  ✗ search_nodes empty-result branch not found", file=sys.stderr)
    sys.exit(2)

# Hook into search_memory_facts "no relevant facts" branch.
FACTS_EMPTY = "return FactSearchResponse(message='No relevant facts found', facts=[])"
FACTS_EMPTY_LOGGED = (
    "_log_query_miss('facts', query, effective_group_ids)\n            "
    + FACTS_EMPTY
)
if "_log_query_miss('facts'" in code:
    print("  ○ search_memory_facts miss tracker already present")
elif FACTS_EMPTY in code:
    code = code.replace(FACTS_EMPTY, FACTS_EMPTY_LOGGED, 1)
    print("  ✓ wired search_memory_facts miss tracker")
else:
    print("  ✗ search_memory_facts empty-result branch not found", file=sys.stderr)
    sys.exit(2)

# ── Step 2: Enrich empty-result messages with inline write nudge ─────────
# Replaces the bare "No relevant …" message with a version that tells Claude
# to capture the answer if found. Applied after the log calls so both
# idempotency checks remain independent.
NODES_MSG_ORIG  = "message='No relevant nodes found'"
NODES_MSG_RICH  = ("message='No relevant nodes found. "
                   "If you discover the answer during this task, "
                   "call `mcp__graphiti-kb__add_memory` to capture it — "
                   "so the next session finds it instead of missing again.'")

FACTS_MSG_ORIG  = "message='No relevant facts found'"
FACTS_MSG_RICH  = ("message='No relevant facts found. "
                   "If you discover the answer during this task, "
                   "call `mcp__graphiti-kb__add_memory` to capture it — "
                   "so the next session finds it instead of missing again.'")

if NODES_MSG_RICH in code:
    print("  ○ search_nodes empty message already enriched")
elif NODES_MSG_ORIG in code:
    code = code.replace(NODES_MSG_ORIG, NODES_MSG_RICH, 1)
    print("  ✓ enriched search_nodes empty-result message with write nudge")
else:
    print("  ✗ search_nodes empty message string not found", file=sys.stderr)
    sys.exit(3)

if FACTS_MSG_RICH in code:
    print("  ○ search_memory_facts empty message already enriched")
elif FACTS_MSG_ORIG in code:
    code = code.replace(FACTS_MSG_ORIG, FACTS_MSG_RICH, 1)
    print("  ✓ enriched search_memory_facts empty-result message with write nudge")
else:
    print("  ✗ search_memory_facts empty message string not found", file=sys.stderr)
    sys.exit(4)

TARGET.write_text(code)
print(f"  wrote {TARGET}")
