"""Effort ("brain ladder") resolver.

Maps a per-reply effort level to the turn's depth / thinking / instinct policy.
This is the single source of truth for the ladder — the exact numbers live here
and nowhere else, so tuning is one edit.

Phase 1 (single-agent depth dial): iterations + thinking + instinct-stripping.
Transport: ``message_metadata['effort']`` (rides the same channel as attachments
and slash-commands). Absent/unknown ⇒ ``mid`` (today's behavior; nothing changes
for existing users or API callers).

Design: docs/plans/EFFORT_TOGGLE_BRAIN_LADDER.md
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, Optional


class EffortLevel(str, Enum):
    """The brain ladder, cool → hot."""

    SMOOTH = "smooth"  # 🫠 just answer
    MID = "mid"        # 🙂 today's behavior (default)
    BIG = "big"        # 🤯 think harder (+ a critic in Phase 2)
    GALAXY = "galaxy"  # 🧠 convene the ecosystem (Phase 2)


DEFAULT_EFFORT: EffortLevel = EffortLevel.MID


@dataclass(frozen=True)
class EffortProfile:
    """What one rung of the ladder does to a single-agent turn.

    ``max_iterations`` is None for ``mid`` — meaning "use the configured default"
    so a tenant's custom ``max_agent_iterations`` is respected at the baseline.
    For the other rungs it's an explicit REQUEST that the caller must clamp into
    the tenant floor/ceiling (see :func:`effective_max_iterations`).

    ``thinking`` is tri-state: None ⇒ leave the model default alone (mid);
    True/False ⇒ force the thinking/reasoning channel on/off this turn.
    """

    level: EffortLevel
    max_iterations: Optional[int]
    thinking: Optional[bool]
    strip_optional_instincts: bool


# The confirmed starting ladder (6 / 25 / 50 / 100). Tunable from telemetry.
_PROFILES: Dict[EffortLevel, EffortProfile] = {
    EffortLevel.SMOOTH: EffortProfile(EffortLevel.SMOOTH, 6, False, True),
    EffortLevel.MID: EffortProfile(EffortLevel.MID, None, None, False),
    EffortLevel.BIG: EffortProfile(EffortLevel.BIG, 50, True, False),
    EffortLevel.GALAXY: EffortProfile(EffortLevel.GALAXY, 100, True, False),
}


def coerce_effort(raw: Any) -> EffortLevel:
    """Parse a client-supplied effort value, defaulting to mid on anything odd."""
    if isinstance(raw, EffortLevel):
        return raw
    if not raw:
        return DEFAULT_EFFORT
    try:
        return EffortLevel(str(raw).strip().lower())
    except ValueError:
        return DEFAULT_EFFORT


def resolve_effort(raw: Any) -> EffortProfile:
    """Resolve a raw effort value (e.g. ``metadata.get('effort')``) to its profile."""
    return _PROFILES[coerce_effort(raw)]


def effort_from_metadata(metadata: Optional[Dict[str, Any]]) -> EffortProfile:
    """Convenience: pull ``effort`` out of a message-metadata dict and resolve it."""
    raw = metadata.get("effort") if isinstance(metadata, dict) else None
    return resolve_effort(raw)


def reasoning_effort_param(profile: EffortProfile) -> Optional[str]:
    """The ``reasoning_effort`` value (LiteLLM / OpenAI-compat style) this profile
    asks for, or None to leave the model default.

    Only big/galaxy request thinking; galaxy asks for more. Providers with a
    different knob read this downstream — e.g. the ollama overlay flips its
    ``think`` flag on when a reasoning_effort is present
    (modules/local_models_overlay.py), and Anthropic maps it to a thinking budget.
    Keeping the model itself unchanged (§3.3 of the design) — we only add thinking.
    """
    if profile.thinking is not True:
        return None
    return "high" if profile.level is EffortLevel.GALAXY else "medium"


def effective_max_iterations(
    profile: EffortProfile,
    config_default: int,
    *,
    floor: int = 1,
    ceiling: Optional[int] = None,
) -> int:
    """Merge the ladder's request with cascading config + the tenant ceiling.

    - ``mid`` (profile.max_iterations is None) ⇒ the configured default, untouched.
    - other rungs ⇒ the ladder value, clamped to ``[floor, ceiling]`` so effort
      scales WITHIN the tenant limits, never past them.
    """
    requested = profile.max_iterations if profile.max_iterations is not None else config_default
    requested = max(floor, requested)
    if ceiling is not None:
        requested = min(requested, ceiling)
    return requested
