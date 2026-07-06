"""Per-agent conversation start experience (chat UX Phase 4).

Whether a fresh conversation opens straight into the text composer (``text``)
or into a capability launchpad of big modality tiles (``launchpad``). Stored on
``agent.settings["start_experience"]`` (JSONB — no migration), resolved with the
precedence agent → ecosystem default → platform default, mirroring how
operating-mode defaults resolve (``default_mode_for_agent`` +
``get_operating_modes_config``).

The pure ``resolve_start_experience`` holds the precedence logic and is unit
tested without the ORM; ``get_agent_start_experience`` is the thin DB-bound
wrapper that gathers the agent + ecosystem settings.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)

START_EXPERIENCE_TEXT = "text"
START_EXPERIENCE_LAUNCHPAD = "launchpad"
VALID_START_EXPERIENCES = (START_EXPERIENCE_TEXT, START_EXPERIENCE_LAUNCHPAD)
# The launchpad is the default chat-start. Multi-modality agents open into the
# capability tiles; the launchpad itself falls through to the plain composer for
# single-modality (text-only) agents, so this is never a one-tile screen.
# Operators can pin "text" explicitly per agent or per ecosystem.
DEFAULT_START_EXPERIENCE = START_EXPERIENCE_LAUNCHPAD


def normalize_start_experience(value: Any) -> Optional[str]:
    """Return a valid start-experience string, or ``None`` if ``value`` isn't one."""
    if isinstance(value, str):
        v = value.strip().lower()
        if v in VALID_START_EXPERIENCES:
            return v
    return None


def resolve_start_experience(
    agent_setting: Any,
    ecosystem_default: Any = None,
    *,
    default: str = DEFAULT_START_EXPERIENCE,
) -> str:
    """Pure precedence: agent setting → ecosystem default → platform default.

    Unrecognized values at any level are skipped (not errors), so a typo never
    breaks the start screen — it just falls through to the next level.
    """
    return (
        normalize_start_experience(agent_setting)
        or normalize_start_experience(ecosystem_default)
        or default
    )


def _agent_setting(agent: Any) -> Any:
    settings = getattr(agent, "settings", None) or {}
    if isinstance(settings, dict):
        return settings.get("start_experience")
    return None


def get_agent_start_experience(db: Any, agent: Any) -> str:
    """Resolve the effective start experience for ``agent``.

    Reads the agent's own ``settings["start_experience"]`` first, then an
    optional ecosystem-level ``settings["start_experience"]`` default; the
    platform default (``launchpad``) applies if neither is set. Fail-soft: any
    ecosystem lookup error falls through to the agent/platform default.
    """
    ecosystem_default = None
    try:
        eco_id = getattr(agent, "ecosystem_id", None)
        if db is not None and eco_id is not None:
            from modules.models import Ecosystem

            ecosystem = db.get(Ecosystem, int(eco_id))
            eco_settings = (getattr(ecosystem, "settings", None) or {}) if ecosystem else {}
            if isinstance(eco_settings, dict):
                ecosystem_default = eco_settings.get("start_experience")
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("[START_EXPERIENCE] ecosystem default lookup failed: %s", exc)
        ecosystem_default = None
    return resolve_start_experience(_agent_setting(agent), ecosystem_default)


__all__ = [
    "START_EXPERIENCE_TEXT",
    "START_EXPERIENCE_LAUNCHPAD",
    "VALID_START_EXPERIENCES",
    "DEFAULT_START_EXPERIENCE",
    "normalize_start_experience",
    "resolve_start_experience",
    "get_agent_start_experience",
]
