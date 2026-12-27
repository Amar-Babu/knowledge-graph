#!/usr/bin/env bash
# kb_query_misses.sh — aggregate the query-miss log into a top-N report.
#
# A "miss" is a search_facts / search_nodes call that returned zero
# results. Each miss is one line of JSON in
# ~/.claude/graphiti/state/query_misses.log (written by the
# query_miss_tracking_patch in the MCP server).
#
# This script groups by query string + tool, counts, and prints the
# most-missed queries. Use it weekly to spot:
#   1. Knowledge gaps Claude is bumping into → write the fact via add_memory.
#   2. Topics the harvester systematically misses → tune the prompt.
#
# Usage:
#   kb_query_misses.sh                  # last 30 days, top 20
#   DAYS=7   kb_query_misses.sh         # last 7 days
#   TOP=50   kb_query_misses.sh         # top 50
#   TOOL=facts kb_query_misses.sh       # only search_memory_facts misses
#
# Env:
#   DAYS  (default: 30)
#   TOP   (default: 20)
#   TOOL  (default: any)

set -u

LOG="${HOME}/.claude/graphiti/state/query_misses.log"
DAYS="${DAYS:-30}"
TOP="${TOP:-20}"
TOOL="${TOOL:-}"

if [ ! -f "$LOG" ]; then
    echo "no query-miss log yet at $LOG"
    echo "(this means the MCP patch hasn't logged any misses, or it isn't applied)"
    exit 0
fi

if ! command -v python3 >/dev/null 2>&1; then
    echo "python3 required" >&2
    exit 1
fi

python3 - <<EOF
import json
import sys
from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path

log = Path("$LOG")
days = int("$DAYS")
top = int("$TOP")
tool_filter = "$TOOL" or None
cutoff = datetime.now(timezone.utc) - timedelta(days=days)

counts = Counter()
total = 0
parsed = 0
with log.open() as f:
    for line in f:
        line = line.strip()
        if not line:
            continue
        total += 1
        try:
            e = json.loads(line)
        except Exception:
            continue
        ts = e.get("ts")
        try:
            t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except Exception:
            continue
        if t < cutoff:
            continue
        if tool_filter and e.get("tool") != tool_filter:
            continue
        q = (e.get("query") or "").strip()
        tool = e.get("tool", "?")
        if not q:
            continue
        parsed += 1
        counts[(tool, q)] += 1

print("══════════════════════════════════════════════════════════════════════")
print(f"KB query misses — last {days}d, top {top}"
      + (f", tool={tool_filter}" if tool_filter else ""))
print("══════════════════════════════════════════════════════════════════════")
print(f"  total log lines     {total}")
print(f"  in window + parsed  {parsed}")
print(f"  unique queries      {len(counts)}")
print()
if not counts:
    print("(no misses in window)")
    sys.exit(0)

print(f"  {'count':>5}  tool   query")
print(f"  {'─' * 5}  ────   ─────")
for (tool, q), n in counts.most_common(top):
    qshort = q if len(q) <= 80 else q[:77] + "..."
    print(f"  {n:>5}  {tool:<6} {qshort}")

print()
print("INTERPRETATION")
print("  High-count miss → either (a) write the missing fact via add_memory,")
print("  or (b) tune harvester prompts to extract that pattern.")
EOF
