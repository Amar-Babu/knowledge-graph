"""
Patch for graphiti_mcp_server.py — adds inline usage_count stamping.

Applied by `make _install-patches`. Inserts a fire-and-forget async
call after search_nodes and search_memory_facts return results, so
hot_entity_pct in kb_metrics.sh actually reflects what Claude retrieves.

This file is the DIFF LOGIC — it's run as a script that patches the
installed graphiti_mcp_server.py in place.
"""

import re
import sys
from pathlib import Path

TARGET = Path.home() / ".claude/graphiti/graphiti/mcp_server/src/graphiti_mcp_server.py"

if not TARGET.exists():
    print(f"target not found: {TARGET}", file=sys.stderr)
    sys.exit(1)

code = TARGET.read_text()

# ── 1. Add the helper function (after imports, before first @mcp.tool) ────

HELPER = '''
# ── Usage tracking (patched by knowledge-graph/setup/patches) ─────────────
import asyncio as _asyncio

async def _stamp_usage(node_uuids: list[str] = None, edge_uuids: list[str] = None):
    """Fire-and-forget: increment usage_count + last_used_at on retrieved items."""
    try:
        client = await graphiti_service.get_client()
        async with client.driver.session(database="neo4j") as session:
            if node_uuids:
                await session.run(
                    """
                    UNWIND $uuids AS uuid
                    MATCH (n:Entity {uuid: uuid})
                    SET n.usage_count = coalesce(n.usage_count, 0) + 1,
                        n.last_used_at = datetime()
                    """,
                    {"uuids": node_uuids},
                )
            if edge_uuids:
                await session.run(
                    """
                    UNWIND $uuids AS uuid
                    MATCH ()-[r:RELATES_TO {uuid: uuid}]->()
                    SET r.usage_count = coalesce(r.usage_count, 0) + 1,
                        r.last_used_at = datetime()
                    """,
                    {"uuids": edge_uuids},
                )
    except Exception:
        pass  # never block a search result for a telemetry failure
# ── End usage tracking patch ──────────────────────────────────────────────
'''

# Insert before the first @mcp.tool() decorator
if '_stamp_usage' not in code:
    marker = '@mcp.tool()'
    idx = code.index(marker)
    code = code[:idx] + HELPER + '\n' + code[idx:]
    print("  ✓ inserted _stamp_usage helper")
else:
    print("  ○ _stamp_usage helper already present")

# ── 2. Add stamp call in search_nodes (after building node_results) ───────

SEARCH_NODES_STAMP = '''
        # Usage tracking — fire and forget. node_results may be either
        # NodeResult pydantic instances or already-serialised dicts
        # depending on the MCP framework path; tolerate both.
        _stamp_uuids_n = [
            (getattr(n, "uuid", None) or (n.get("uuid") if isinstance(n, dict) else None))
            for n in node_results
        ]
        _stamp_uuids_n = [u for u in _stamp_uuids_n if u]
        if _stamp_uuids_n:
            _asyncio.ensure_future(_stamp_usage(node_uuids=_stamp_uuids_n))
'''

# Find the return line in search_nodes
NODES_RETURN = "return NodeSearchResponse(message='Nodes retrieved successfully', nodes=node_results)"
if NODES_RETURN in code and '_stamp_usage(node_uuids=' not in code:
    code = code.replace(
        NODES_RETURN,
        SEARCH_NODES_STAMP.rstrip() + '\n        ' + NODES_RETURN,
    )
    print("  ✓ patched search_nodes with usage stamp")
else:
    print("  ○ search_nodes stamp already present (or return line changed)")

# ── 3. Add stamp call in search_memory_facts ──────────────────────────────

SEARCH_FACTS_STAMP = '''
        # Usage tracking — fire and forget. relevant_edges contains raw
        # graphiti EntityEdge objects which always have .uuid; defensive
        # in case MCP-side mutation changes that.
        _stamp_uuids_e = [
            (getattr(e, "uuid", None) or (e.get("uuid") if isinstance(e, dict) else None))
            for e in relevant_edges
        ]
        _stamp_uuids_e = [u for u in _stamp_uuids_e if u]
        if _stamp_uuids_e:
            _asyncio.ensure_future(_stamp_usage(edge_uuids=_stamp_uuids_e))
'''

FACTS_RETURN = "return FactSearchResponse(message='Facts retrieved successfully', facts=facts)"
if FACTS_RETURN in code and '_stamp_usage(edge_uuids=' not in code:
    code = code.replace(
        FACTS_RETURN,
        SEARCH_FACTS_STAMP.rstrip() + '\n        ' + FACTS_RETURN,
    )
    print("  ✓ patched search_memory_facts with usage stamp")
else:
    print("  ○ search_memory_facts stamp already present (or return line changed)")

TARGET.write_text(code)
print(f"  wrote {TARGET}")
