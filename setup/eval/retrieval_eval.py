#!/usr/bin/env python3
"""
Does the knowledge graph surface a fact better than raw search, or than nothing?

    retrieval_eval.py make-cases [--sessions N]   draft cases from harvested transcripts
    retrieval_eval.py run [-k 10]                 score graph, keyword and no-memory arms

Cases live outside the repo because they quote private transcripts. Each line is
{"question", "answer_terms": [...], "quote", "session"}; edit or add your own.

Run with the graphiti venv python after `source ~/.claude/graphiti/env.sh`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import re
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

GRAPHITI_HOME = Path.home() / ".claude/graphiti"
sys.path[:0] = [str(Path(__file__).resolve().parent.parent / "scripts")]

import harvest_session  # noqa: E402
import kb_common  # noqa: E402
import transcript_index  # noqa: E402

CASES = GRAPHITI_HOME / "state/eval/cases.jsonl"
TRANSCRIPTS = GRAPHITI_HOME / "state/transcript-archive"
ANSWER_CHARS = 6000

MAKE_PROMPT = """Below is part of a coding session. Write up to 2 questions that a developer \
might ask weeks later, in a new session, whose answer is a durable fact stated here \
(a decision, root cause, gotcha, convention or how a system behaves). Skip one-off status.

For each give: "question"; "quote", copied character for character from the session \
and containing the answer; "answer_terms", 1-3 short distinctive strings taken from \
the quote that a correct answer must contain and that do NOT appear in the question.

Reply with only a JSON array, [] if nothing qualifies.

SESSION:
"""


def transcripts() -> dict[str, Path]:
    return {p.stem: p for p in TRANSCRIPTS.glob("*/*.jsonl")}


def session_text(path: Path) -> str:
    return kb_common.sample_turns(harvest_session.parse_jsonl(path)[2])


def valid_case(case: dict, source: str) -> bool:
    question, quote = str(case.get("question", "")).lower(), str(case.get("quote", ""))
    terms = [str(t).lower() for t in case.get("answer_terms") or []]
    return bool(question and terms and quote in source
                and all(t and t in quote.lower() and t not in question for t in terms))


def make_cases(n: int) -> None:
    done = harvest_session.load_processed()
    pool = sorted(s for s, p in transcripts().items() if s in done and p.stat().st_size > 50_000)
    random.seed(0)
    cases = []
    for sid in random.sample(pool, min(n, len(pool))):
        source = session_text(transcripts()[sid])
        try:
            reply = kb_common.chat(os.environ["TASK_MODEL_NAME"], MAKE_PROMPT + source)
            drafted = json.loads(re.sub(r"^```\w*\n?|```$", "", reply.strip()))
        except (kb_common.LLMError, ValueError) as e:
            print(f"  skip {sid[:8]}: {e}", file=sys.stderr)
            continue
        cases += [{**c, "session": sid} for c in drafted if isinstance(c, dict) and valid_case(c, source)]
    CASES.parent.mkdir(parents=True, exist_ok=True)
    CASES.write_text("".join(json.dumps(c) + "\n" for c in cases))
    print(f"{len(cases)} cases from {len(pool)} harvested sessions -> {CASES}")


def keyword_index() -> sqlite3.Connection:
    db = transcript_index.connect(Path(tempfile.mkdtemp()) / "eval.db")
    transcript_index.sync(db, (TRANSCRIPTS,))
    return db


def contains_all(text: str, terms: list[str]) -> bool:
    low = text.lower()
    return all(t.lower() in low for t in terms)


def answered(question: str, context: list[str], terms: list[str]) -> bool:
    prompt = ("Answer in one or two sentences. Use the context if it helps; if you do not know, say so.\n\n"
              f"CONTEXT:\n{chr(10).join(context)[:ANSWER_CHARS] or '(none)'}\n\nQUESTION: {question}")
    return contains_all(kb_common.chat(os.environ["TASK_MODEL_NAME"], prompt), terms)


def active_filter():
    from graphiti_core.search.search_filters import ComparisonOperator, DateFilter, SearchFilters
    return SearchFilters(invalid_at=[
        [DateFilter(comparison_operator=ComparisonOperator.is_null)],
        [DateFilter(date=datetime.now(timezone.utc), comparison_operator=ComparisonOperator.greater_than)],
    ])


async def run(k: int) -> None:
    cases = [json.loads(l) for l in CASES.read_text().splitlines() if l.strip()]
    db = keyword_index()
    g = kb_common.build_graphiti_client()
    group = os.environ.get("GRAPHITI_GROUP_ID", "claude_sessions_main")
    tally = {arm: {"found": 0, "answered": 0, "chars": 0} for arm in ("graph", "keyword", "none")}
    try:
        for case in cases:
            edges = await g.search(case["question"], group_ids=[group], num_results=k,
                                   search_filter=active_filter())
            contexts = {"graph": [e.fact for e in edges],
                        "keyword": [h["text"] for h in transcript_index.search(db, case["question"], k)],
                        "none": []}
            for arm, context in contexts.items():
                joined = "\n".join(context)
                tally[arm]["chars"] += len(joined)
                tally[arm]["found"] += contains_all(joined, case["answer_terms"])
                tally[arm]["answered"] += answered(case["question"], context, case["answer_terms"])
    finally:
        await g.close()
    n = len(cases)
    print(f"{n} cases, top {k}\n{'arm':8} {'evidence found':>15} {'answered':>9} {'avg chars':>10}")
    for arm, t in tally.items():
        print(f"{arm:8} {t['found']:>9}/{n:<5} {t['answered']:>5}/{n:<3} {t['chars'] // max(n, 1):>10}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("make-cases").add_argument("--sessions", type=int, default=30)
    sub.add_parser("run").add_argument("-k", type=int, default=10)
    args = ap.parse_args()
    if args.cmd == "make-cases":
        make_cases(args.sessions)
    else:
        asyncio.run(run(args.k))
