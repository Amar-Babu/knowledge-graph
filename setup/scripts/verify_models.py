#!/usr/bin/env python3
"""
Smoke-test every configured model through the Claude CLI with a JSON schema,
the same path Graphiti extraction uses.

Exit codes:
  0 — all configured models passed
  1 — at least one model failed (stdout shows which + why)

Used by `make verify` during install and on demand.
"""

from __future__ import annotations

import os
import sys

import claude_cli

SCHEMA = {
    "type": "object",
    "properties": {"greeting": {"type": "string"}, "number": {"type": "integer"}},
    "required": ["greeting", "number"],
}

ROLE_TO_ENV = [
    ("MODEL_NAME       (main extractor)", "MODEL_NAME"),
    ("SMALL_MODEL_NAME (dedup/resolve) ", "SMALL_MODEL_NAME"),
    ("TASK_MODEL_NAME  (intent/topics) ", "TASK_MODEL_NAME"),
]


def probe(model: str) -> tuple[bool, str]:
    try:
        out = claude_cli.run("Reply with greeting 'hello' and number 42", model, schema=SCHEMA, timeout=60)
    except claude_cli.LLMError as e:
        return False, str(e).replace("\n", " ")[:220]
    return True, f"parsed={out.get('greeting')!r}/{out.get('number')}"


def main() -> int:
    results: dict[str, bool] = {}
    for role, var in ROLE_TO_ENV:
        model = os.environ.get(var)
        if not model:
            print(f"  {role} → (unset, skipped)")
            continue
        if model in results:
            print(f"  {role} → {model}  (already checked above)")
            continue
        results[model], detail = probe(model)
        print(f"  {role} → {model}  {'✓' if results[model] else '✗'}  {detail}")
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
