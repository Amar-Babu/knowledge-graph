"""
Runtime monkey-patch: make json.dumps gracefully handle neo4j.time types.

Graphiti passes dicts to json.dumps that can contain neo4j.time.DateTime
values when it loads existing edges for context during fact extraction.
Those types don't serialize by default. This patch intercepts json.dumps
to inject a default= handler that falls back to isoformat/str.

Import this module BEFORE any graphiti_core call.
"""

from __future__ import annotations

import json
from typing import Any

try:
    from neo4j.time import DateTime as _N4JDateTime
    from neo4j.time import Date as _N4JDate
    from neo4j.time import Time as _N4JTime
    from neo4j.time import Duration as _N4JDuration
except Exception:  # pragma: no cover — neo4j package absent
    _N4JDateTime = _N4JDate = _N4JTime = _N4JDuration = ()  # type: ignore

_orig_dumps = json.dumps


def _default(o: Any) -> Any:
    if _N4JDateTime and isinstance(o, _N4JDateTime):
        return o.iso_format() if hasattr(o, "iso_format") else str(o)
    if _N4JDate and isinstance(o, _N4JDate):
        return o.iso_format() if hasattr(o, "iso_format") else str(o)
    if _N4JTime and isinstance(o, _N4JTime):
        return o.iso_format() if hasattr(o, "iso_format") else str(o)
    if _N4JDuration and isinstance(o, _N4JDuration):
        return str(o)
    raise TypeError(f"Object of type {type(o).__name__} is not JSON serializable")


def _patched_dumps(obj, *args, **kwargs):  # type: ignore[no-untyped-def]
    if "default" not in kwargs or kwargs["default"] is None:
        kwargs["default"] = _default
    return _orig_dumps(obj, *args, **kwargs)


json.dumps = _patched_dumps  # type: ignore[assignment]
