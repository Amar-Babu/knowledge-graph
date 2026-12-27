#!/usr/bin/env python3
"""
Deep-merge our hook entries into ~/.claude/settings.json.

Why a real script and not an inline one-liner: existing logic used
`setdefault`, which silently SKIPPED our entries whenever the user
already had something registered for that hook event (e.g. PostToolUse
with Edit/Write matchers from another plugin). That meant our Bash
nudge hook would never get installed on machines with any pre-existing
PostToolUse config.

Merge contract:
  - Fully idempotent: re-running adds nothing if already present.
  - Never mutates entries the user owns. Same hook event + same matcher
    → append our command to the matcher's hooks list (deduped by command
    string).
  - Same hook event, different matcher → append our entry as-is.
  - New hook event → set as-is.

Usage:
    python3 merge_hooks.py <path-to-template.json> [<settings-path>]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def _matcher_of(entry: dict) -> str | None:
    """The 'matcher' field is what tells two PostToolUse entries apart.
    SessionStart/SessionEnd entries usually have no matcher — treat that
    as the empty string so they're still comparable."""
    return entry.get("matcher", "")


def _merge_hooks_list(existing: list[dict], incoming: list[dict]) -> int:
    """Append incoming hook commands to the existing list iff their
    `command` string isn't already present. Returns # added."""
    seen = {h.get("command") for h in existing if isinstance(h, dict)}
    added = 0
    for h in incoming:
        cmd = h.get("command") if isinstance(h, dict) else None
        if cmd and cmd not in seen:
            existing.append(h)
            seen.add(cmd)
            added += 1
    return added


def merge_event(user_entries: list[dict], template_entries: list[dict]) -> int:
    """Merge template entries into user entries for one hook event.

    Match incoming entries to existing entries by `matcher`. If found,
    deep-merge the hooks list. If not, append the incoming entry whole."""
    by_matcher: dict[str, dict] = {}
    for e in user_entries:
        if isinstance(e, dict):
            by_matcher.setdefault(_matcher_of(e), e)

    added = 0
    for incoming in template_entries:
        if not isinstance(incoming, dict):
            continue
        m = _matcher_of(incoming)
        existing = by_matcher.get(m)
        if existing is None:
            user_entries.append(incoming)
            added += 1
            by_matcher[m] = incoming
        else:
            existing_hooks = existing.setdefault("hooks", [])
            added += _merge_hooks_list(existing_hooks, incoming.get("hooks", []))
    return added


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: merge_hooks.py <template.json> [<settings.json>]", file=sys.stderr)
        return 2

    template_path = Path(sys.argv[1])
    settings_path = Path(sys.argv[2]) if len(sys.argv) >= 3 else Path.home() / ".claude/settings.json"

    template = json.loads(template_path.read_text())
    snip = template.get("hooks", {})

    settings = json.loads(settings_path.read_text()) if settings_path.exists() else {}
    user_hooks = settings.setdefault("hooks", {})

    total_added = 0
    for event, entries in snip.items():
        if not isinstance(entries, list):
            continue
        user_event = user_hooks.setdefault(event, [])
        if not isinstance(user_event, list):
            print(f"warn: user_hooks[{event!r}] is not a list — skipping", file=sys.stderr)
            continue
        total_added += merge_event(user_event, entries)

    settings_path.write_text(json.dumps(settings, indent=2) + "\n")
    print(f"hooks merged into {settings_path} (+{total_added} new entries)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
