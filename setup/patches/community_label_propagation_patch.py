"""
Patcher for graphiti_core/utils/maintenance/community_operations.py —
bounds the label-propagation loop.

Upstream's label_propagation() updates all node labels SYNCHRONOUSLY and
loops `while True` until no label changes. Synchronous label propagation
is known to oscillate (two connected nodes can swap labels every round,
so `no_change` never becomes true) — observed 2026-07-02 on our 5.2k-entity
graph: build_communities() spun at 100% CPU for 19+ hours.

IMPORTANT: graphiti_core is a PyPI dependency of mcp_server (installed by
`uv sync` into mcp_server/.venv/lib/python3.*/site-packages/), NOT a
path-dependency on the git clone at ~/.claude/graphiti/graphiti/graphiti_core.
Patching the git clone (as the first version of this file did) patches a
copy nothing ever imports — every script actually runs the site-packages
copy. We resolve the real import location at apply-time via the venv's own
interpreter so this survives Python version bumps and graphiti-core version
bumps alike. Re-run this patch after every `uv sync` (it's already wired
into `make _install-patches`, which always re-syncs first).

Fix: cap the loop at 50 iterations. Real convergence on graphs this size
takes < 20 rounds; hitting the cap means oscillation, and the labels at
round 50 are a perfectly good community assignment.

SECOND FIX (2026-07-03, same file): weak convergence at the iteration cap
leaves many singleton/pair clusters — observed 943 communities from 5245
entities (552 singletons + 104 pairs = 70% of all communities), each still
costing an embedding call + an LLM summary call in build_communities().
That's pure noise (a "community" of 1-2 members isn't a theme) and wasted
spend (~3,500 API calls for one run). Filter clusters below
MIN_COMMUNITY_SIZE before build_communities() spends any LLM/embedding
calls on them.

Idempotent. Run via `make _install-patches`.
"""

import subprocess
import sys
from pathlib import Path

MCP_DIR = Path.home() / ".claude/graphiti/graphiti/mcp_server"
VENV_PY = MCP_DIR / ".venv/bin/python3"

if not VENV_PY.exists():
    print(f"venv python not found: {VENV_PY}", file=sys.stderr)
    sys.exit(1)

try:
    site_pkg_init = subprocess.run(
        [str(VENV_PY), "-c", "import graphiti_core; print(graphiti_core.__file__)"],
        capture_output=True, text=True, check=True, cwd=str(MCP_DIR),
    ).stdout.strip()
except subprocess.CalledProcessError as e:
    print(f"could not import graphiti_core via venv: {e.stderr}", file=sys.stderr)
    sys.exit(1)

TARGET = Path(site_pkg_init).parent / "utils" / "maintenance" / "community_operations.py"

if not TARGET.exists():
    print(f"target not found: {TARGET}", file=sys.stderr)
    sys.exit(1)

code = TARGET.read_text()

ORIG = """    community_map = {uuid: i for i, uuid in enumerate(projection.keys())}

    while True:
        no_change = True"""

PATCHED = """    community_map = {uuid: i for i, uuid in enumerate(projection.keys())}

    _iterations = 0  # patched: synchronous LP can oscillate forever
    while True:
        _iterations += 1
        if _iterations > 50:
            break  # patched: cap — oscillation, current labels are good enough
        no_change = True"""

if "_iterations > 50" in code:
    print("  ○ label_propagation iteration cap already present")
elif ORIG in code:
    code = code.replace(ORIG, PATCHED, 1)
    print("  ✓ capped label_propagation at 50 iterations")
else:
    print("  ✗ label_propagation loop head not found — upstream changed?",
          file=sys.stderr)
    sys.exit(2)

# Second fix: skip trivial clusters (< MIN_COMMUNITY_SIZE members) before
# they reach the expensive per-cluster embedding + LLM-summary calls.
MIN_SIZE_ORIG = """    community_clusters = await get_community_clusters(driver, group_ids)

    semaphore = asyncio.Semaphore(MAX_COMMUNITY_BUILD_CONCURRENCY)"""

MIN_SIZE_PATCHED = """    community_clusters = await get_community_clusters(driver, group_ids)

    # patched: drop singleton/pair clusters — not a "theme", pure noise+cost
    _MIN_COMMUNITY_SIZE = 3
    _dropped = sum(1 for c in community_clusters if len(c) < _MIN_COMMUNITY_SIZE)
    community_clusters = [c for c in community_clusters if len(c) >= _MIN_COMMUNITY_SIZE]
    if _dropped:
        logger.info(f'community build: skipped {_dropped} clusters below size {_MIN_COMMUNITY_SIZE}')

    semaphore = asyncio.Semaphore(MAX_COMMUNITY_BUILD_CONCURRENCY)"""

if "_MIN_COMMUNITY_SIZE" in code:
    print("  ○ min-cluster-size filter already present")
elif MIN_SIZE_ORIG in code:
    code = code.replace(MIN_SIZE_ORIG, MIN_SIZE_PATCHED, 1)
    print("  ✓ added min-cluster-size filter (drops clusters < 3 members)")
else:
    print("  ✗ build_communities cluster-fetch line not found — upstream changed?",
          file=sys.stderr)
    sys.exit(3)

TARGET.write_text(code)
print(f"  wrote {TARGET}")
