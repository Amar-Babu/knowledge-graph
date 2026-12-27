"""Auto-loaded by every Python interpreter in this venv.
Patches json.dumps to handle neo4j.time.DateTime / Date / Time / Duration."""
import json

try:
    from neo4j.time import DateTime, Date, Time, Duration
except Exception:
    DateTime = Date = Time = Duration = ()  # type: ignore

_orig_dumps = json.dumps

def _default(o):
    if DateTime and isinstance(o, DateTime):
        return o.iso_format() if hasattr(o, 'iso_format') else str(o)
    if Date and isinstance(o, Date):
        return o.iso_format() if hasattr(o, 'iso_format') else str(o)
    if Time and isinstance(o, Time):
        return o.iso_format() if hasattr(o, 'iso_format') else str(o)
    if Duration and isinstance(o, Duration):
        return str(o)
    raise TypeError(f"Object of type {type(o).__name__} is not JSON serializable")

def _patched_dumps(obj, *args, **kwargs):
    if kwargs.get('default') is None:
        kwargs['default'] = _default
    return _orig_dumps(obj, *args, **kwargs)

json.dumps = _patched_dumps
