"""
Ecosystem guidance statement — a high-level, human/agent-editable positioning
note stored on an ecosystem.

Home (minimum-state launch): ``ecosystems.settings["guidance"]``, shaped as
``{"statement": str, "visibility": "public" | "authenticated" | "internal"}``.
Living in the settings JSONB means it is editable through every path that
already writes settings (agents via the ``update_ecosystem`` MCP tool's
``settings_patch``; users/operators via the settings write spine) with no
schema migration. The admin ecosystem's statement carries the platform-level
art-project framing.

Visibility gates where the statement may surface:
  - ``public``        — anonymous visitors (public discovery pages)
  - ``authenticated`` — any signed-in viewer
  - ``internal``      — ecosystem members / operators only

A future hardening (see the guidance-field audit) promotes this to a
first-class record with SeoMetadata-style generated/override precedence; this
module is the single resolver both that and the current settings-blob home can
share.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

# Mobile-first ordering not relevant here; this is just the accepted set.
GUIDANCE_VISIBILITY_LEVELS = ("public", "authenticated", "internal")

# Unknown / missing visibility fails closed to the most private tier so a
# malformed seed never leaks an internal note to anonymous visitors.
_DEFAULT_VISIBILITY = "internal"


def extract_guidance(settings: Optional[Dict[str, Any]]) -> Optional[Dict[str, str]]:
    """
    Pull the normalized ``{statement, visibility}`` guidance blob out of an
    ecosystem's settings, or None when absent/malformed.
    """
    if not isinstance(settings, dict):
        return None
    raw = settings.get("guidance")
    if not isinstance(raw, dict):
        return None
    statement = raw.get("statement")
    if not isinstance(statement, str) or not statement.strip():
        return None
    visibility = raw.get("visibility")
    if visibility not in GUIDANCE_VISIBILITY_LEVELS:
        visibility = _DEFAULT_VISIBILITY
    return {"statement": statement.strip(), "visibility": visibility}


def resolve_guidance_for_viewer(
    settings: Optional[Dict[str, Any]],
    *,
    is_authenticated: bool,
    is_member: bool,
) -> Optional[str]:
    """
    Return the guidance statement if this viewer may see it, else None.

    - ``public``        → everyone
    - ``authenticated`` → signed-in viewers
    - ``internal``      → ecosystem members / operators (superusers count)
    """
    guidance = extract_guidance(settings)
    if guidance is None:
        return None

    visibility = guidance["visibility"]
    if visibility == "public":
        return guidance["statement"]
    if visibility == "authenticated":
        return guidance["statement"] if is_authenticated else None
    # internal (and the fail-closed default)
    return guidance["statement"] if is_member else None
