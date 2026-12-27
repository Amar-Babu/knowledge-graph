"""Builds the Graphiti client used for retrieval (search) against the existing KB.

This UI never calls add_episode — it's read-only against the graph the
harvest pipeline already populated. The embedder comes from env.sh, not the
UI's model picker, because it must match the index the graph was built with.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "setup" / "scripts"))
# Must precede the graphiti_core import: patches json.dumps to handle neo4j.time types.
import _neo4j_json_patch  # noqa: E402,F401
import kb_common  # noqa: E402

from graphiti_core import Graphiti  # noqa: E402


def build_graphiti_client() -> Graphiti:
    return kb_common.build_graphiti_client()
