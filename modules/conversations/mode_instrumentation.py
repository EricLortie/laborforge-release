"""Operating-mode runtime instrumentation (Capability A / A7b).

When an agent turn runs in an OperatingMode (resolved from ``conversation_metadata``
and gated by the agent's ``mode_policy``), ``build_mode_cost_tags`` produces the
``extra_metadata`` tags that attribute the turn's cost record
(``UnifiedCostRecord.request_metadata``) to the mode — so per-mode spend is visible
in cost analytics instead of a phantom zero. See
``docs/architecture/AGENT_MODES_AND_RESUMPTION_KEYSTONE.md`` (Part V).

This is the per-turn *attribution* half that pairs with the runtime application
(A7: tool scoping + prompt posture). Mode *transition* events (enter/exit, audit,
approval) live with the ``enter_mode`` tool (A6) — they fire once on the
transition, not every turn, so they are deliberately not here.

Pure + fail-safe: returns ``None`` when no mode is active and never raises. Mirrors
``resume_instrumentation.build_resume_cost_tags``.
"""

from __future__ import annotations

from typing import Any, Dict, Optional


def build_mode_cost_tags(mode: Any) -> Optional[Dict[str, Any]]:
    """Cost-attribution tags for a turn running in an operating mode, or ``None``.

    Args:
        mode: the resolved ``OperatingMode`` (duck-typed; ``None`` when no mode is
            active — the common case, in which the turn is tagged with nothing).
    """
    if mode is None:
        return None
    slug = getattr(mode, "slug", None)
    if not slug:
        return None
    tags: Dict[str, Any] = {"operating_mode": slug}
    enforcement = getattr(mode, "enforcement", None)
    if enforcement:
        tags["mode_enforcement"] = enforcement
    return tags
