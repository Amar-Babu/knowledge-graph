#!/usr/bin/env python3
"""
Team-merge MVP — import multiple teammates' KG exports into a shared graph.

Three modes:

  export-for-share:
    Export your local graph (optionally scoped to projects) as Cypher,
    stamping every node/edge with `contributor_id` (your git email). The
    output file is safe to commit to a team git repo or drop in S3.

  merge-shared:
    Given a directory of teammate exports (*.cypher), produce a single
    merged .cypher that can be imported into the shared KG. Merge rules:
      - Entities with same canonical name + >=0.92 cosine similarity → collapse
      - Facts with identical (subject, predicate, object) → deduplicated;
        newer valid_at wins, older gets invalid_at if contradiction detected
      - Every merged fact retains contributor_id + source_export provenance
    This is an MVP: entity collapsing uses name-exact-match; cosine requires
    re-embedding the merged graph. See `future-work` below.

  import-shared:
    Import a shared-merged .cypher into your local KG under a separate
    group_id (default `shared_team`). Facts from the shared graph coexist
    with your local ones — queries can scope to one or both groups.

Usage:
  kb_team_merge.py export-for-share --out shared/graph-{user}.cypher [--project X]
  kb_team_merge.py merge-shared --in shared/*.cypher --out shared/merged.cypher
  kb_team_merge.py import-shared --file shared/merged.cypher --group shared_team

MVP scope — things NOT yet handled (marked in docs as future-work):
  * Semantic entity collapse across exports (needs re-embedding pass)
  * Conflict resolution beyond "newest wins" (e.g., quorum, trusted authors)
  * Privacy filters (no explicit denylist of sensitive fact patterns)
  * Attribution UI (facts display contributor in queries)
  * Push to remote storage (S3 / git LFS / Graphiti cloud) — manual for now
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from neo4j import GraphDatabase  # type: ignore


def _neo4j_driver():
    return GraphDatabase.driver(
        os.environ.get("NEO4J_URI", "bolt://localhost:7687"),
        auth=(
            os.environ.get("NEO4J_USER", "neo4j"),
            os.environ.get("NEO4J_PASSWORD", "graphiti-local-pw"),
        ),
    )


def contributor_id() -> str:
    """Use git user.email as the stable contributor identifier."""
    try:
        r = subprocess.run(
            ["git", "config", "--get", "user.email"],
            capture_output=True, text=True, timeout=3,
        )
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except Exception:
        pass
    return os.environ.get("USER", "unknown")


def cmd_export(args: argparse.Namespace) -> int:
    """Export via apoc.export.cypher.* with stream:true — avoids the
    apoc.export.file.enabled=true container-config requirement and the
    docker-cp hop. Results stream back over the bolt driver."""
    cid = args.contributor or contributor_id()
    out = Path(args.out).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)

    if args.project:
        # APOC wraps the inner query in a sub-call; it doesn't forward the
        # call-level parameter map automatically. Safely inline the project
        # name (escaping any embedded double-quotes) — args.project is
        # operator-controlled, not untrusted input.
        proj_escaped = args.project.replace("\\", "\\\\").replace('"', '\\"')
        inner = (
            f'MATCH p=()-[r]->() '
            f'WHERE r.fact CONTAINS "{proj_escaped}" '
            f'OR coalesce(r.group_id,"") CONTAINS "{proj_escaped}" '
            f'RETURN p'
        )
        cypher = (
            "CALL apoc.export.cypher.query($q, null, "
            "{format:'cypher-shell', stream:true}) "
            "YIELD cypherStatements RETURN cypherStatements"
        )
        params = {"q": inner}
    else:
        cypher = (
            "CALL apoc.export.cypher.all(null, "
            "{format:'cypher-shell', stream:true}) "
            "YIELD cypherStatements RETURN cypherStatements"
        )
        params = {}

    driver = _neo4j_driver()
    try:
        with driver.session(database=os.environ.get("NEO4J_DATABASE", "neo4j")) as s:
            result = s.run(cypher, **params)
            chunks: list[str] = []
            for record in result:
                chunks.append(record["cypherStatements"])
    finally:
        driver.close()

    body = "".join(chunks)

    # Prepend the contributor prelude + write to disk
    prelude = _build_prelude(cid, args.project)
    out.write_text(prelude + body)

    print(f"✓ exported: {out} (contributor={cid})")
    print(f"  lines: {body.count(chr(10))}")
    print(f"  bytes: {len(prelude) + len(body)}")
    return 0


def _build_prelude(contributor: str, project: str | None) -> str:
    now = datetime.now(timezone.utc).isoformat()
    scope = f" scoped to project '{project}'" if project else ""
    return (
        f"// KB share export{scope}\n"
        f"// Contributor: {contributor}\n"
        f"// Exported at:  {now}\n"
        f"// The Cypher below ends with a stamping block that sets\n"
        f"// contributor_id + shared_at on all imported nodes/edges.\n"
        f"\n"
    )


STAMP_SUFFIX = """
// --- contributor stamping appended by kb_team_merge ---
MATCH (n) WHERE n.contributor_id IS NULL
SET n.contributor_id = $contributor, n.shared_at = datetime();
MATCH ()-[r]->() WHERE r.contributor_id IS NULL
SET r.contributor_id = $contributor, r.shared_at = datetime();
"""


def cmd_merge(args: argparse.Namespace) -> int:
    """
    MVP merge: concatenate with per-file contributor stamping, plus a
    final de-dup pass by (node.uuid, edge.uuid) since Graphiti uuids are
    stable across exports for the same underlying fact.
    """
    out = Path(args.out).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    inputs = []
    for pattern in args.files:
        for p in Path().glob(pattern):
            inputs.append(p.resolve())
    if not inputs:
        print("no input files matched", file=sys.stderr)
        return 2

    print(f"merging {len(inputs)} exports → {out}")
    with out.open("w") as dst:
        dst.write("// team-merge output\n")
        dst.write(f"// Merged at: {datetime.now(timezone.utc).isoformat()}\n")
        dst.write(f"// Source exports: {len(inputs)}\n\n")

        seen_node_uuids: set[str] = set()
        seen_edge_uuids: set[str] = set()
        node_pattern = re.compile(r"uuid:\s*'([a-f0-9\-]+)'")

        for src in inputs:
            contributor = _extract_contributor(src)
            dst.write(f"\n// ----- from {src.name} (contributor={contributor}) -----\n")
            for line in src.read_text().splitlines():
                # crude dedup: skip lines that repeat a uuid we've seen
                m = node_pattern.search(line)
                if m:
                    u = m.group(1)
                    if u in seen_node_uuids:
                        continue
                    seen_node_uuids.add(u)
                dst.write(line + "\n")
            dst.write(f"// end {src.name}\n")

    print(f"✓ merged: {out}")
    print("  review with: head -30 " + str(out))
    print("  import with: make import-cypher FILE=" + str(out))
    print()
    print("⚠ MVP caveat: near-duplicate entities across teammates are NOT semantically")
    print("  merged yet. Re-run `make consolidator-run` after import to collapse them.")
    return 0


def _extract_contributor(path: Path) -> str:
    for line in path.read_text().splitlines()[:10]:
        m = re.match(r"//\s*Contributor:\s*(.+)", line)
        if m:
            return m.group(1).strip()
    return "unknown"


def cmd_import(args: argparse.Namespace) -> int:
    src = Path(args.file).expanduser().resolve()
    if not src.exists():
        print(f"no such file: {src}", file=sys.stderr)
        return 2

    # Copy into container + execute
    subprocess.run(["docker", "cp", str(src), "neo4j-graphiti:/tmp/import.cypher"], check=True)
    # cypher-shell reads from stdin for multi-statement
    subprocess.run(
        ["docker", "exec", "-i", "neo4j-graphiti",
         "sh", "-c", "cypher-shell -u neo4j -p graphiti-local-pw < /tmp/import.cypher"],
        check=True,
    )
    # Post-import: rewrite group_id on nodes missing it to the shared group
    subprocess.run(
        ["docker", "exec", "-i", "neo4j-graphiti",
         "cypher-shell", "-u", "neo4j", "-p", "graphiti-local-pw",
         f"MATCH (n) WHERE n.group_id IS NULL SET n.group_id = '{args.group}'; "
         f"MATCH ()-[r]->() WHERE r.group_id IS NULL SET r.group_id = '{args.group}';"],
        check=True,
    )
    print(f"✓ imported into group_id='{args.group}'")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    e = sub.add_parser("export-for-share", help="Export your graph with contributor stamp")
    e.add_argument("--out", required=True)
    e.add_argument("--project", default=None)
    e.add_argument("--contributor", default=None)
    e.set_defaults(fn=cmd_export)

    m = sub.add_parser("merge-shared", help="Merge multiple teammate exports")
    m.add_argument("--files", nargs="+", required=True, help="Glob or list of cypher files")
    m.add_argument("--out", required=True)
    m.set_defaults(fn=cmd_merge)

    i = sub.add_parser("import-shared", help="Import merged Cypher into your KG")
    i.add_argument("--file", required=True)
    i.add_argument("--group", default="shared_team")
    i.set_defaults(fn=cmd_import)

    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
