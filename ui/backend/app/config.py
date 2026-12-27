"""Load/save ~/.claude/graphiti/ui-config.yaml — the KB Query UI's own settings.

Separate from env.sh: env.sh is the KB runtime's source of truth (Neo4j
creds, extraction models). This file holds UI-only choices
(answering model, retrieval knobs, pre-prompt override) that a developer
tweaks from the web UI itself.
"""

from __future__ import annotations

import copy
import os
import threading
from typing import Any

import yaml

from .paths import UI_CONFIG_PATH

_lock = threading.Lock()

DEFAULT_CONFIG: dict[str, Any] = {
    "model": "sonnet",
    "retrieval": {
        "top_k_facts": 12,
        "top_k_nodes": 8,
        "group_ids": ["claude_sessions_main"],
    },
    # Obsidian's REGISTERED vault name (shown in its own UI / vault switcher)
    # does not have to match the vault directory's basename. Default to null
    # so vault_links.py falls back to a basename guess; set this via the
    # /config UI (or PUT /api/config) if your vault's registered name
    # differs from KB_VAULT_PATH's directory name.
    "vault_name": None,
    "system_pre_prompt": None,
}

_REDACT_KEYS = {"api_key", "password", "token", "secret"}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _load_config_unlocked() -> dict[str, Any]:
    if not UI_CONFIG_PATH.exists():
        UI_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        _write(DEFAULT_CONFIG)
        return copy.deepcopy(DEFAULT_CONFIG)

    with open(UI_CONFIG_PATH) as f:
        on_disk = yaml.safe_load(f) or {}
    return _deep_merge(DEFAULT_CONFIG, on_disk)


def load_config() -> dict[str, Any]:
    with _lock:
        return _load_config_unlocked()


def _write(cfg: dict[str, Any]) -> None:
    UI_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(UI_CONFIG_PATH, "w") as f:
        yaml.safe_dump(cfg, f, default_flow_style=False, sort_keys=False)
    os.chmod(UI_CONFIG_PATH, 0o600)


def update_config(partial: dict[str, Any]) -> dict[str, Any]:
    # NOTE: _lock is a plain threading.Lock (non-reentrant) — must call the
    # unlocked loader here, not load_config(), or this deadlocks the event
    # loop thread on every config write (hit this exact bug during testing).
    with _lock:
        current = _load_config_unlocked()
        merged = _deep_merge(current, partial)
        _write(merged)
        return merged


def _redact(cfg: dict[str, Any]) -> dict[str, Any]:
    redacted = copy.deepcopy(cfg)

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            for k, v in node.items():
                if isinstance(v, dict):
                    walk(v)
                elif k.lower().endswith("_env"):
                    # e.g. api_key_env just names an env var, not a secret itself.
                    continue
                elif k.lower() in _REDACT_KEYS or any(
                    k.lower().endswith(f"_{marker}") for marker in _REDACT_KEYS
                ):
                    # suffix match, not substring — "max_tokens" must not match "token".
                    node[k] = "***"
        return node

    walk(redacted)
    return redacted


def get_public_config() -> dict[str, Any]:
    """Config for API responses, with secrets redacted."""
    return _redact(load_config())


def get_pre_prompt() -> tuple[str, bool]:
    from .prompts import DEFAULT_SYSTEM_PROMPT

    cfg = load_config()
    value = cfg.get("system_pre_prompt")
    if value:
        return value, False
    return DEFAULT_SYSTEM_PROMPT, True


def set_pre_prompt(value: str) -> tuple[str, bool]:
    update_config({"system_pre_prompt": value})
    return value, False


def reset_pre_prompt() -> tuple[str, bool]:
    from .prompts import DEFAULT_SYSTEM_PROMPT

    update_config({"system_pre_prompt": None})
    return DEFAULT_SYSTEM_PROMPT, True
