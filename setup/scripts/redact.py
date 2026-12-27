"""Strip credentials from transcript text before it reaches a model or the graph."""

from __future__ import annotations

import re

_PATTERNS = [
    ("private-key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"),
    ("aws-access-key", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("jwt", r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}"),
    ("github-token", r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})"),
    ("api-key", r"\bsk-[A-Za-z0-9_-]{20,}"),
    ("slack-token", r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    ("bearer-token", r"(?i)(?<=bearer )[A-Za-z0-9._~+/-]{20,}={0,2}"),
    ("url-password", r"(?<=://)([^/\s:@]+):[^/\s@$<{]{3,}(?=@)"),
]
_COMPILED = [(name, re.compile(p)) for name, p in _PATTERNS]

# The value needs a letter and a digit so that code such as `token = load_token()`
# and placeholders such as `password=$PASSWORD` are left alone.
_ASSIGNMENT = re.compile(
    r"""(?ix)
    ((?:password|passwd|secret|token|api[_-]?key|access[_-]?key)[\w-]*["']?\s*[=:]\s*["']?)
    (?=[A-Za-z0-9+/_.=-]*[A-Za-z])(?=[A-Za-z0-9+/_.=-]*\d)
    ([A-Za-z0-9+/_.=-]{12,})
    (?![\w(\[])
    """)


def redact(text: str) -> str:
    for name, pattern in _COMPILED:
        if name == "url-password":
            text = pattern.sub(r"\1:[REDACTED]", text)
        else:
            text = pattern.sub(f"[REDACTED {name}]", text)
    return _ASSIGNMENT.sub(r"\1[REDACTED]", text)
