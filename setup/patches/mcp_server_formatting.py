"""
Patcher for mcp_server/src/utils/formatting.py — neo4j.time serialization.

Custom properties we stamp via Cypher (last_updated_at, last_used_at, …)
come back from the driver as neo4j.time.* types. Pydantic's
model_dump(mode='json') refuses to serialize them, and TypedDict results
(NodeResult.attributes) pass them straight to FastMCP which then raises
"Unable to serialize unknown type: neo4j.time.DateTime".

Historically this file was a FULL REPLACEMENT of upstream formatting.py.
That broke in Jul 2026 when upstream added to_node_result/to_edge_result —
the replacement deleted them and the server failed to import. It is now a
surgical, idempotent patcher (same style as the other patches):

  1. Inserts a _coerce_neo4j_types() helper after the imports.
  2. to_node_result: coerces `attrs` right after the embedding filter.
  3. format_node_result / format_fact_result: excludes `attributes` from
     model_dump(mode='json') (which would raise before we could fix it)
     and hand-serializes them through the coercion helper.

Run via `make _install-patches`. Re-applying is a no-op.
"""

import sys
from pathlib import Path

TARGET = Path.home() / ".claude/graphiti/graphiti/mcp_server/src/utils/formatting.py"

if not TARGET.exists():
    print(f"target not found: {TARGET}", file=sys.stderr)
    sys.exit(1)

code = TARGET.read_text()

HELPER = '''

# ── neo4j.time coercion (patched by knowledge-graph/setup/patches) ────────
try:
    from neo4j.time import DateTime as _N4JDateTime
    from neo4j.time import Date as _N4JDate
    from neo4j.time import Time as _N4JTime
    from neo4j.time import Duration as _N4JDuration
except Exception:  # pragma: no cover
    _N4JDateTime = _N4JDate = _N4JTime = _N4JDuration = ()  # type: ignore


def _coerce_neo4j_types(obj: Any) -> Any:
    """Recursively convert neo4j.time.* values to JSON-safe ISO strings."""
    if _N4JDateTime and isinstance(obj, (_N4JDateTime, _N4JDate, _N4JTime)):
        return obj.iso_format() if hasattr(obj, 'iso_format') else str(obj)
    if _N4JDuration and isinstance(obj, _N4JDuration):
        return str(obj)
    if isinstance(obj, dict):
        return {k: _coerce_neo4j_types(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_coerce_neo4j_types(v) for v in obj]
    return obj
# ── end neo4j.time coercion patch ──────────────────────────────────────────

'''

# 1. Insert helper after the import block (before the first `def `).
if "_coerce_neo4j_types" in code:
    print("  ○ _coerce_neo4j_types helper already present")
else:
    idx = code.index("\ndef ")
    code = code[:idx] + HELPER + code[idx:]
    print("  ✓ inserted _coerce_neo4j_types helper")

# 2. to_node_result — coerce attrs after the embedding filter.
NODE_ORIG = "attrs = {k: v for k, v in attrs.items() if 'embedding' not in k.lower()}"
NODE_PATCHED = (
    NODE_ORIG
    + "\n    attrs = _coerce_neo4j_types(attrs)  # patched: stringify neo4j.time.*"
)
if "_coerce_neo4j_types(attrs)" in code:
    print("  ○ to_node_result already coerces attrs")
elif NODE_ORIG in code:
    code = code.replace(NODE_ORIG, NODE_PATCHED, 1)
    print("  ✓ patched to_node_result attrs coercion")
else:
    print("  ✗ to_node_result attrs filter line not found — upstream changed?",
          file=sys.stderr)
    sys.exit(2)

# 3. format_node_result — model_dump would raise on neo4j.time in attributes;
#    exclude and hand-serialize.
FNR_ORIG = """    result = node.model_dump(
        mode='json',
        exclude={
            'name_embedding',
        },
    )
    # Remove any embedding that might be in attributes
    result.get('attributes', {}).pop('name_embedding', None)
    return result"""
FNR_PATCHED = """    result = node.model_dump(
        mode='json',
        exclude={
            'name_embedding',
            'attributes',   # patched: dump separately, neo4j.time chokes json mode
        },
    )
    raw_attrs = dict(getattr(node, 'attributes', {}) or {})
    raw_attrs.pop('name_embedding', None)
    result['attributes'] = _coerce_neo4j_types(raw_attrs)
    return result"""
if "raw_attrs.pop('name_embedding', None)" in code:
    print("  ○ format_node_result already patched")
elif FNR_ORIG in code:
    code = code.replace(FNR_ORIG, FNR_PATCHED, 1)
    print("  ✓ patched format_node_result attributes handling")
else:
    print("  ⚠ format_node_result dump block not found — skipping (non-fatal)")

# 4. format_fact_result — same treatment.
FFR_ORIG = """    result = edge.model_dump(
        mode='json',
        exclude={
            'fact_embedding',
        },
    )
    result.get('attributes', {}).pop('fact_embedding', None)
    return result"""
FFR_PATCHED = """    result = edge.model_dump(
        mode='json',
        exclude={
            'fact_embedding',
            'attributes',   # patched: dump separately, neo4j.time chokes json mode
        },
    )
    raw_attrs = dict(getattr(edge, 'attributes', {}) or {})
    raw_attrs.pop('fact_embedding', None)
    result['attributes'] = _coerce_neo4j_types(raw_attrs)
    return result"""
if "raw_attrs.pop('fact_embedding', None)" in code:
    print("  ○ format_fact_result already patched")
elif FFR_ORIG in code:
    code = code.replace(FFR_ORIG, FFR_PATCHED, 1)
    print("  ✓ patched format_fact_result attributes handling")
else:
    print("  ✗ format_fact_result dump block not found — upstream changed?",
          file=sys.stderr)
    sys.exit(3)

TARGET.write_text(code)
print(f"  wrote {TARGET}")
