"""Builds Obsidian deep-links for vault-backed entities/facts.

`file_ref` (vault-relative path) lives on graphiti-core node/edge
`attributes` dicts once vault_reindex.py starts populating it — see
setup/scripts/harvest_session.py's `_FILE_REF_FIELD`. Most existing data
still has `file_ref = None` until the vault migration completes, so callers
must treat the return value here as optional.
"""

from __future__ import annotations

import os
from urllib.parse import quote

from . import config as config_module


def vault_name() -> str | None:
    """Display name for the configured Obsidian vault.

    Obsidian's REGISTERED vault name (set in its own UI) need not match the
    vault directory's basename, so prefer the explicit `vault_name` config
    field (settable via GET/PUT /api/config) and only fall back to guessing
    from KB_VAULT_PATH's basename when it's unset.
    """
    configured = config_module.load_config().get("vault_name")
    if configured:
        return str(configured)
    raw = os.environ.get("KB_VAULT_PATH", "").strip()
    if not raw:
        return None
    return os.path.basename(raw.rstrip("/"))


def vault_file_url(file_ref: str | None) -> str | None:
    """Build an `obsidian://open` deep-link for a vault-relative file path."""
    if not file_ref:
        return None
    vault = vault_name()
    if not vault:
        return None
    return f"obsidian://open?vault={quote(vault)}&file={quote(file_ref)}"
