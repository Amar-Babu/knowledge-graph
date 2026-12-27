"""
Patch for graphiti_mcp_server.py — fixes Neo4j DateTime serialization in
search_nodes.

The upstream search_nodes builds NodeResult directly from `node.attributes`
without going through format_node_result(), so the existing coercion in
utils/formatting.py never runs for this path. Pydantic / FastMCP then
raises "Unable to serialize unknown type: <class 'neo4j.time.DateTime'>"
because attributes set via Cypher (last_used_at, last_updated_at) come
back as neo4j.time types.

Sitecustomize.py patches json.dumps but FastMCP's Pydantic serializer
doesn't go through it, so the sitecustomize fallback doesn't help here.

Fix: coerce attrs through _coerce_neo4j_types right where embeddings are
already filtered out, just before NodeResult is constructed.

Idempotent — re-applying is a no-op.
"""

import sys
from pathlib import Path

TARGET = Path.home() / ".claude/graphiti/graphiti/mcp_server/src/graphiti_mcp_server.py"

if not TARGET.exists():
    print(f"target not found: {TARGET}", file=sys.stderr)
    sys.exit(1)

code = TARGET.read_text()

# New upstream layout (Jul 2026): search_nodes builds results via
# utils/formatting.to_node_result(), and mcp_server_formatting.py patches the
# coercion directly into that helper. Nothing to do server-side in that case.
FORMATTING = TARGET.parent / "utils" / "formatting.py"
if "to_node_result" in code and FORMATTING.exists() \
        and "_coerce_neo4j_types(attrs)" in FORMATTING.read_text():
    print("  ○ new to_node_result layout — coercion lives in formatting.py; no-op")
    sys.exit(0)

# Add import (only once)
IMPORT_LINE = "from utils.formatting import _coerce_neo4j_types as _coerce_n4j  # patched"
if IMPORT_LINE not in code:
    # Insert after the existing utils.formatting import or at top of imports.
    if "from utils.formatting import" in code:
        code = code.replace(
            "from utils.formatting import",
            f"{IMPORT_LINE}\nfrom utils.formatting import",
            1,
        )
    else:
        # Fall back: insert before the first @mcp.tool() decorator
        marker = "@mcp.tool()"
        idx = code.index(marker)
        code = code[:idx] + IMPORT_LINE + "\n\n" + code[idx:]
    print("  ✓ inserted _coerce_n4j import")
else:
    print("  ○ _coerce_n4j import already present")

# Replace the embedding-filter line in search_nodes with one that ALSO
# coerces neo4j.time.* values. The original line is:
#   attrs = {k: v for k, v in attrs.items() if 'embedding' not in k.lower()}
ORIG = "attrs = {k: v for k, v in attrs.items() if 'embedding' not in k.lower()}"
PATCHED = (
    "attrs = {k: v for k, v in attrs.items() if 'embedding' not in k.lower()}\n"
    "            attrs = _coerce_n4j(attrs)  # patched: stringify neo4j.time.*"
)

if "_coerce_n4j(attrs)" in code:
    print("  ○ search_nodes attrs coercion already present")
elif ORIG in code:
    code = code.replace(ORIG, PATCHED, 1)
    print("  ✓ patched search_nodes attrs coercion")
else:
    print("  ✗ search_nodes attrs filter line not found — graphiti upstream changed?", file=sys.stderr)
    sys.exit(2)

TARGET.write_text(code)
print(f"  wrote {TARGET}")
