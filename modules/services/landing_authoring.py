"""Author an ecosystem's landing page composition (page-as-data write path).

The validated write half of agent/operator landing authoring: take a list of
section descriptors, validate it against the ``page_sections`` catalog, and
persist it to ``ecosystem.settings["landing"]`` (optionally flipping
``view_mode`` so the ecosystem serves the landing). See
``docs/architecture/DYNAMIC_PAGES.md``.

Validation runs in **authoring** mode, so gated section types (``rich``, which
needs the markdown sanitizer) are rejected — agents can compose pages from the
first-class section vocabulary today, and ``rich`` opens up once the sanitizer
lands. The catalog's ``catalog_summary`` is what an authoring agent reads to
learn that vocabulary.

The write goes through ``EcosystemService`` (the entity write spine), so it
inherits the tenant-scope guard — an agent caller may only author **its own**
ecosystem's landing — plus versioning, lifecycle hooks, and cache invalidation.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from modules.services.page_sections import validate_composition

VALID_VIEW_MODES = ("standard", "landing")


def author_ecosystem_landing(
    db,
    *,
    ecosystem_id: int,
    sections: List[Dict[str, Any]],
    view_mode: Optional[str] = None,
    caller: Optional[Any] = None,
    user_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Validate and persist a landing composition for one ecosystem.

    Returns ``{"success": bool, "errors": [...], ...}``. On success, the
    ecosystem's ``settings.landing`` holds the validated composition.
    """
    if not isinstance(sections, list):
        return {"success": False, "errors": ["sections must be a list of section descriptors"]}

    if view_mode is not None and view_mode not in VALID_VIEW_MODES:
        return {
            "success": False,
            "errors": [f"view_mode must be one of {VALID_VIEW_MODES}, got {view_mode!r}"],
        }

    composition: Dict[str, Any] = {"version": 1, "sections": sections}

    result = validate_composition(composition, authoring=True)
    if not result.ok:
        return {"success": False, "errors": result.errors}

    settings_patch: Dict[str, Any] = {"landing": composition}
    if view_mode is not None:
        settings_patch["view_mode"] = view_mode

    # Persist through the entity write spine (tenant-guarded + versioned).
    from modules.services.entity_management.ecosystem_service import EcosystemService

    service = EcosystemService(db, user_id=user_id, caller=caller)
    update_result = service.update(ecosystem_id, settings_patch=settings_patch)
    if not getattr(update_result, "success", False):
        return {
            "success": False,
            "errors": [getattr(update_result, "error", None) or "failed to persist landing"],
        }

    return {
        "success": True,
        "ecosystem_id": ecosystem_id,
        "section_count": len(sections),
        "section_types": [s.get("type") for s in sections if isinstance(s, dict)],
        "view_mode": view_mode,
    }
