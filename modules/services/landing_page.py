"""Landing-page composition resolver — page-as-data, server side.

A landing page is an ordered list of section descriptors (see
``docs/architecture/DYNAMIC_PAGES.md``). The composition lives in
``ecosystems.settings["landing"]`` (same JSONB home, and editable through the
same settings write spine, as ``settings["guidance"]``). The frontend renders
whatever composition this resolver hands it.

Which ecosystem's landing serves the **apex** (``laborforge.io``) is an
operator choice: ``admin.settings["active_landing_ecosystem"]`` (a platform
ecosystem slug, default ``brand``). Subdomains/tenants self-resolve to their own
landing; only the apex consults the pointer.

Validation here is intentionally shallow — the schema is owned by the frontend
section registry, which fails soft on unknown section types. This module only
guarantees the envelope (a versioned object with a ``sections`` list) so a
malformed seed yields ``None`` (→ frontend code default) rather than a broken
render.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

# Default apex landing when no pointer is set. The canonical install points the
# apex at the brand ecosystem's marketing landing.
DEFAULT_ACTIVE_LANDING_SLUG = "brand"

# What an ecosystem's in-app view page (/ecosystem/<slug>) serves:
#   - "standard" → the GameTheme tabbed ecosystem view (agents/content/jobs/…)
#   - "landing"  → the ecosystem's own settings.landing composition
ECOSYSTEM_VIEW_MODES = ("standard", "landing")
DEFAULT_VIEW_MODE = "standard"


def extract_landing(settings: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Pull a well-formed landing composition out of an ecosystem's settings.

    Returns the composition dict (``{"version", "sections": [...]}``) or ``None``
    when absent/malformed. Shallow by design — section-level shape is the
    frontend registry's concern.
    """
    if not isinstance(settings, dict):
        return None
    raw = settings.get("landing")
    if not isinstance(raw, dict):
        return None
    sections = raw.get("sections")
    if not isinstance(sections, list):
        return None
    return raw


def resolve_active_landing_slug(
    admin_settings: Optional[Dict[str, Any]],
    *,
    default: str = DEFAULT_ACTIVE_LANDING_SLUG,
) -> str:
    """The platform ecosystem slug whose landing serves the apex.

    Reads ``admin.settings["active_landing_ecosystem"]``, falling back to the
    default (``brand``) when unset or malformed.
    """
    if isinstance(admin_settings, dict):
        slug = admin_settings.get("active_landing_ecosystem")
        if isinstance(slug, str) and slug.strip():
            return slug.strip()
    return default


def resolve_view_mode(
    settings: Optional[Dict[str, Any]],
    *,
    default: str = DEFAULT_VIEW_MODE,
) -> str:
    """What an ecosystem's view page serves: ``standard`` or ``landing``.

    Reads ``ecosystem.settings["view_mode"]``, falling back to ``standard`` when
    unset or invalid. The caller should further fall back to ``standard`` if
    ``landing`` is selected but no composition is seeded.
    """
    if isinstance(settings, dict):
        mode = settings.get("view_mode")
        if mode in ECOSYSTEM_VIEW_MODES:
            return mode
    return default


def known_section_types(composition: Optional[Dict[str, Any]]) -> List[str]:
    """The section ``type`` values present in a composition (for diagnostics)."""
    if not isinstance(composition, dict):
        return []
    out: List[str] = []
    for section in composition.get("sections", []):
        if isinstance(section, dict) and isinstance(section.get("type"), str):
            out.append(section["type"])
    return out
