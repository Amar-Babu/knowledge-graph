#!/usr/bin/env python3
"""
Compare extraction models on a synthetic session with known facts.
Uses your subscription quota; never writes to Neo4j.

    source ~/.claude/graphiti/env.sh
    <graphiti venv>/bin/python setup/tests/bench_models.py MODEL [MODEL ...]
"""

import asyncio
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from graphiti_core.nodes import EpisodeType, EpisodicNode  # type: ignore
from graphiti_core.utils.maintenance.edge_operations import extract_edges  # type: ignore
from graphiti_core.utils.maintenance.node_operations import extract_nodes  # type: ignore

import harvest_session
import kb_common
import vault_harvester

# Every group must match (any spelling within it) for the fact to count as recalled.
FACTS = {
    "idempotency-ttl": [["idempoten"], ["24"]],
    "sqlite-decision": [["sqlite"], ["offline"]],
    "race-needs-cgo": [["cgo"], ["race"]],
    "timeout-root-cause": [["timeout"], ["8s", "8 s", "8-second", "8 second"]],
    "migration-convention": [["backward", "backwards"], ["migration"]],
    "localstack-path-style": [["path-style", "path style"], ["localstack"]],
}
PLANTED = [
    "payments-api stores idempotency keys in Redis with a 24 hour TTL.",
    "Decision: we use SQLite in WAL mode for the local cache instead of Postgres, because the CLI must work offline.",
    "Gotcha: go test -race fails on this repo unless CGO_ENABLED=1 is set.",
    "Root cause of the duplicate charges: the client timeout was 2s but gateway p99 is 3.1s, so retries re-charged. Raised the timeout to 8s.",
    "Team convention: every database migration must stay backwards compatible for one release.",
    "Workaround: the S3 client needs path-style addressing against LocalStack, virtual-host style fails DNS.",
]
FILLER = "Let me look at the handler and run the tests again. Output shows 42 passed. " * 6


def turns() -> list[tuple[str, str, None]]:
    out = [("user", "Help me debug duplicate charges in payments-api.", None)]
    for fact in PLANTED:
        out += [("assistant", FILLER, None), ("user", "ok, continue", None)] * 5
        out.append(("assistant", fact, None))
    return out


def recalled(text: str) -> list[str]:
    t = text.lower()
    return [name for name, groups in FACTS.items() if all(any(w in t for w in g) for g in groups)]


def librarian(model: str) -> str:
    os.environ["TASK_MODEL_NAME"] = model
    got = vault_harvester._librarian_pass("Debug duplicate charges", ["testing"],
                                          {"project": "payments-api"}, turns(), [])
    return " ".join(f for c in got for f in c["facts"])


async def graphiti(model: str) -> str:
    os.environ["MODEL_NAME"] = os.environ["SMALL_MODEL_NAME"] = model
    g = kb_common.build_graphiti_client()
    try:
        now = datetime.now(timezone.utc)
        episode = EpisodicNode(name="bench", group_id="bench", source=EpisodeType.text,
                               source_description="bench", content="\n".join(PLANTED), valid_at=now)
        nodes, _ = await extract_nodes(g.clients, episode, [], harvest_session.HARVEST_ENTITY_TYPES)
        edges = await extract_edges(g.clients, episode, nodes, [], {}, "bench")
        return " ".join(e.fact for e in edges)
    finally:
        await g.close()


def run(name: str, fn) -> str:
    start = time.time()
    try:
        got = recalled(fn())
        missed = sorted(set(FACTS) - set(got))
        return f"{name} {len(got)}/{len(FACTS)} {time.time() - start:.0f}s missed={missed}"
    except Exception as e:
        return f"{name} FAILED {type(e).__name__}: {str(e)[:160]}"


if __name__ == "__main__":
    for m in sys.argv[1:]:
        print(m, "|", run("librarian", lambda: librarian(m)), "|",
              run("graphiti", lambda: asyncio.run(graphiti(m))), flush=True)
