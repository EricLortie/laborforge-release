"""
Helpers for extracting retry/cooldown hints from LLM provider errors.

We keep this lightweight and provider-agnostic:
- Parse well-known patterns in error messages (e.g., "Please retry in 46.2s")
- Parse JSON fragments that include RetryInfo or retryDelay (common in Google error payloads)
"""

from __future__ import annotations

import json
import re
from typing import Optional


_RETRY_IN_SECONDS_RE = re.compile(r"Please retry in\s+([0-9]+(?:\.[0-9]+)?)s", re.IGNORECASE)
# OpenRouter / generic: "try again in 5.2s", "retry after: 8s"
_TRY_AGAIN_IN_RE = re.compile(
    r"(?:try again in|retry after)\s*[:\s]*([0-9]+(?:\.[0-9]+)?)\s*s",
    re.IGNORECASE,
)
_RETRY_DELAY_JSON_RE = re.compile(r'"retryDelay"\s*:\s*"([0-9]+)s"', re.IGNORECASE)


def parse_retry_after_seconds(error_message: str) -> Optional[float]:
    """
    Best-effort extraction of a suggested retry delay from an error message.
    Returns seconds (float) or None.
    """
    msg = (error_message or "").strip()
    if not msg:
        return None

    # Pattern 1: plain text "Please retry in 46.249s"
    m = _RETRY_IN_SECONDS_RE.search(msg)
    if m:
        try:
            return float(m.group(1))
        except Exception:
            return None

    m = _TRY_AGAIN_IN_RE.search(msg)
    if m:
        try:
            return float(m.group(1))
        except Exception:
            return None

    # Pattern 2: JSON fragment '"retryDelay": "46s"'
    m = _RETRY_DELAY_JSON_RE.search(msg)
    if m:
        try:
            return float(m.group(1))
        except Exception:
            return None

    # Pattern 3: sometimes the payload is a JSON bytes blob string; try to locate and decode
    # Keep safe: only attempt if it looks like JSON is present.
    if "{" in msg and "}" in msg and '"error"' in msg:
        try:
            # Some messages embed b'...json...'; strip common prefixes/suffixes.
            cleaned = msg
            cleaned = cleaned.replace("b'", "", 1).replace("b\"", "", 1)
            if cleaned.endswith("'") or cleaned.endswith('"'):
                cleaned = cleaned[:-1]
            cleaned = cleaned.strip()
            data = json.loads(cleaned)
            # Expected: {"error": {"details":[{"@type":"...RetryInfo","retryDelay":"46s"}]}}
            err = data.get("error") if isinstance(data, dict) else None
            details = err.get("details") if isinstance(err, dict) else None
            if isinstance(details, list):
                for d in details:
                    if isinstance(d, dict) and isinstance(d.get("retryDelay"), str) and d["retryDelay"].endswith("s"):
                        try:
                            return float(d["retryDelay"].replace("s", ""))
                        except Exception:
                            continue
        except Exception:
            return None

    return None
















