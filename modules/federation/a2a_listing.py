"""Normalize A2A listing payloads for federation discovery clients."""

from __future__ import annotations

from typing import Any, Dict, List


def extract_a2a_listings(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Return agent/skill entries from an A2A skills list response.

    Current A2A handlers return ``skills``; older federation clients expected
  ``agents``. Accept either key and normalize slug/id for downstream cache.
    """
    raw = data.get("agents") or data.get("skills") or []
    if not isinstance(raw, list):
        return []

    normalized: List[Dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        entry = dict(item)
        slug = entry.get("slug") or entry.get("agent_slug")
        entry_id = str(entry.get("id") or "")
        if not slug:
            if entry_id.startswith("agent:"):
                slug = entry_id.split("agent:", 1)[1]
            elif entry_id and ":" not in entry_id:
                # A bare skill id IS the agent slug (e.g. "summarizer"); the A2A
                # skills endpoint emits bare ids. Namespaced platform skills
                # (e.g. "platform:join_conversation") are not agents, so leave
                # their slug unset for callers to skip.
                slug = entry_id
        if slug:
            entry["slug"] = slug
        normalized.append(entry)
    return normalized
