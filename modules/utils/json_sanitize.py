"""Shared recursive JSON sanitizer.

Single implementation of the sanitize-before-JSONB pattern that was
previously copy-pasted across the conversations package. Converts
non-serializable objects (LiteLLM/LangChain Usage objects, datetimes,
nested containers) into JSON-serializable shapes.

Note: services/platform_integrity_service and snapshots/agent_snapshot
keep their own ``_json_safe`` variants deliberately — they need enum
unwrapping and deterministic string fallbacks (fingerprinting) that
differ from this function's ``__dict__``-recursion semantics.
"""

import json
from datetime import date, datetime
from typing import Any


def sanitize_for_json(obj: Any) -> Any:
    """Recursively sanitize ``obj`` for JSON serialization.

    Prevents "Object of type X is not JSON serializable" errors when
    storing data in JSONB columns or emitting event payloads.
    """
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj

    if isinstance(obj, (datetime, date)):
        return obj.isoformat()

    if isinstance(obj, dict):
        return {k: sanitize_for_json(v) for k, v in obj.items()}

    if isinstance(obj, (list, tuple)):
        return [sanitize_for_json(item) for item in obj]

    # Objects with __dict__ (like Usage objects from LiteLLM/LangChain)
    if hasattr(obj, '__dict__'):
        try:
            return sanitize_for_json(obj.__dict__)
        except Exception:
            return str(obj)

    try:
        json.dumps(obj)
        return obj
    except (TypeError, ValueError):
        return str(obj)
