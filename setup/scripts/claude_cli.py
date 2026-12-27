#!/usr/bin/env python3
"""Call Claude models through the Claude Code CLI, billed to the logged-in subscription."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile

DEFAULT_MODEL = "haiku"


class LLMError(RuntimeError):
    """The model call failed or returned unusable output; the caller must not treat it as an empty answer."""


def command(model: str, system: str, schema: dict | None = None) -> list[str]:
    # --safe-mode keeps hooks, CLAUDE.md and MCP servers out, so a harvest cannot trigger itself.
    cmd = [
        os.environ.get("CLAUDE_BIN", "claude"), "-p",
        "--safe-mode", "--setting-sources", "", "--tools", "",
        "--no-session-persistence", "--output-format", "json",
        "--model", model, "--system-prompt", system,
    ]
    if schema is not None:
        cmd += ["--json-schema", json.dumps(schema)]
    return cmd


def subscription_env() -> dict[str, str]:
    """The environment minus API keys and endpoint overrides, which take precedence over the subscription login."""
    dropped = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
               "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX")
    return {k: v for k, v in os.environ.items() if k not in dropped}


def parse(model: str, stdout: str, schema: dict | None = None):
    try:
        reply = json.loads(stdout)
    except ValueError as e:
        raise LLMError(f"{model}: unreadable CLI output: {stdout[:200]!r}") from e
    if reply.get("is_error"):
        raise LLMError(f"{model}: {reply.get('result') or reply.get('subtype')}")
    out = reply.get("structured_output") if schema is not None else (reply.get("result") or "").strip()
    if out is None or out == "":
        raise LLMError(f"{model}: empty response")
    return out


def run(prompt: str, model: str = DEFAULT_MODEL, system: str = "Follow the instructions exactly.",
        schema: dict | None = None, timeout: int = 300):
    """Return the reply text, or the parsed object when a JSON schema is given."""
    try:
        r = subprocess.run(
            command(model, system, schema), input=prompt, capture_output=True, text=True,
            timeout=timeout, env=subscription_env(), cwd=tempfile.gettempdir(),
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise LLMError(f"{model}: {e}") from e
    if not r.stdout.strip():
        raise LLMError(f"{model}: claude exited {r.returncode}: {r.stderr.strip()[:300]}")
    return parse(model, r.stdout, schema)
