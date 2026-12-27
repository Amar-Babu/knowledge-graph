#!/usr/bin/env python3
"""
Keyword index (SQLite FTS5) over Claude Code transcripts, redacted.

Rows outlive the transcript files, which Claude Code deletes after 30 days.

    transcript_index.py sync
    transcript_index.py search "query" [project]
"""

from __future__ import annotations

import os
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import harvest_session  # noqa: E402

HOME = Path.home()
DB = HOME / ".claude/graphiti/state/transcripts.db"
ROOTS = (HOME / ".claude/projects", HOME / ".claude/graphiti/state/transcript-archive")
TURN_CHARS = 4000
SNIPPET_TOKENS = 64

STOPWORDS = set("the and for are was were what which why how does did with that this from when "
                "should can has have into used use its our not".split())


def connect(db: Path = DB) -> sqlite3.Connection:
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db, timeout=30)
    os.chmod(db, 0o600)
    conn.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, size INTEGER)")
    conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS turns USING fts5("
                 "text, session UNINDEXED, project UNINDEXED, ts UNINDEXED, role UNINDEXED, "
                 "tokenize='porter unicode61')")
    return conn


def sync(conn: sqlite3.Connection, roots=ROOTS) -> int:
    """Index sessions that are new or have grown. A smaller copy never replaces a larger one."""
    largest: dict[str, tuple[int, Path]] = {}
    for root in roots:
        for path in root.glob("*/*.jsonl"):
            size = path.stat().st_size
            if size > largest.get(path.stem, (0, path))[0]:
                largest[path.stem] = (size, path)
    indexed = dict(conn.execute("SELECT id, size FROM sessions"))
    changed = 0
    for sid, (size, path) in largest.items():
        if size <= indexed.get(sid, 0):
            continue
        _, cwd, turns, _, _ = harvest_session.parse_jsonl(path)
        project = Path(cwd).name if cwd else path.parent.name
        with conn:
            conn.execute("DELETE FROM turns WHERE session = ?", (sid,))
            conn.executemany("INSERT INTO turns VALUES (?, ?, ?, ?, ?)",
                             [(text[:TURN_CHARS], sid, project, ts or "", role) for role, text, ts in turns])
            conn.execute("INSERT OR REPLACE INTO sessions VALUES (?, ?)", (sid, size))
        changed += 1
    return changed


def search(conn: sqlite3.Connection, query: str, limit: int = 8, project: str | None = None) -> list[dict]:
    words = [w for w in re.findall(r"\w{3,}", query.lower()) if w not in STOPWORDS]
    if not words:
        return []
    sql = (f"SELECT snippet(turns, 0, '', '', ' … ', {SNIPPET_TOKENS}), session, project, ts, role "
           "FROM turns WHERE turns MATCH ?")
    args: list = [" OR ".join(f'"{w}"' for w in words)]
    if project:
        sql += " AND project = ?"
        args.append(project)
    args.append(max(1, min(limit, 30)))
    rows = conn.execute(sql + " ORDER BY bm25(turns) LIMIT ?", args)
    return [{"text": t, "session": s[:8], "project": p, "date": d[:10], "role": r} for t, s, p, d, r in rows]


def sync_and_search(query: str, limit: int = 8, project: str | None = None) -> list[dict]:
    conn = connect()
    try:
        sync(conn)
        return search(conn, query, limit, project)
    finally:
        conn.close()


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "sync"
    if command == "search":
        for hit in sync_and_search(sys.argv[2], project=sys.argv[3] if len(sys.argv) > 3 else None):
            print(f"{hit['date']} {hit['project']} {hit['session']} {hit['role']}: {hit['text']}")
    else:
        c = connect()
        print(f"indexed {sync(c)} session(s); {c.execute('SELECT count(*) FROM turns').fetchone()[0]} turns in total")
