"""Incident lockdown for operating modes (Capability A / C-3).

Locking an agent down drops it to a **pinned, read-only** posture: its
``agent.settings["mode_policy"]`` is rewritten so the agent boots into the
``investigate`` mode and cannot exit it (the B-1 pin + B-2 default-boot contract).
Read-only ``investigate`` still allows interactive chat — lockdown is **not** a
disable, and it deliberately does **not** touch ``activity_control`` (which gates
ambient/autonomous work). The pre-lockdown policy is snapshotted under a marker so
a lift restores it exactly.

The pure ``*_policy`` transforms are DB-free and unit-testable. ``lockdown_agent_mode``
/ ``lift_agent_lockdown`` apply them to a live agent and persist — used by the
operator endpoint, and ready to be called by a degradation action (the
auto-on-incident wiring is a deliberate fast-follow, kept out of the sensitive
degradation-recovery path).

Migration-free — rides the existing ``agent.settings`` JSONB column.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

try:  # flag_modified is a nicety; reassigning agent.settings already flags the change
    from sqlalchemy.orm.attributes import flag_modified as _flag_modified
except Exception:  # pragma: no cover - sqlalchemy is always present in-app
    _flag_modified = None

LOCKDOWN_MODE = "investigate"  # read-only surface; interactive chat still works
_MARKER = "_lockdown"  # snapshot of the pre-lockdown policy, stored under mode_policy


def locked_down_policy(existing: Any) -> Dict[str, Any]:
    """Return a ``mode_policy`` locked to a pinned read-only mode (pure).

    Merges over any existing dict policy (preserving e.g. an ``allowlist``),
    snapshots the prior ``default`` / ``pinned`` under ``_lockdown`` so
    :func:`lifted_policy` can restore them, and is **idempotent** — re-locking an
    already-locked policy is a no-op.
    """
    base = dict(existing) if isinstance(existing, dict) else {}
    if isinstance(base.get(_MARKER), dict):
        return base  # already locked down
    base[_MARKER] = {"prior_default": base.get("default"), "prior_pinned": base.get("pinned")}
    base["default"] = LOCKDOWN_MODE
    pinned = base.get("pinned")
    pinned = list(pinned) if isinstance(pinned, list) else []
    if LOCKDOWN_MODE not in pinned:
        pinned.append(LOCKDOWN_MODE)
    base["pinned"] = pinned
    return base


def lifted_policy(existing: Any) -> Optional[Any]:
    """Reverse :func:`locked_down_policy`, restoring the snapshotted policy (pure).

    Returns the restored ``mode_policy`` (or ``None`` to clear it entirely when it
    becomes empty). A no-op (returns ``existing`` unchanged) when no lockdown marker
    is present.
    """
    if not isinstance(existing, dict) or not isinstance(existing.get(_MARKER), dict):
        return existing  # not locked down
    base = dict(existing)
    snap = base.pop(_MARKER)
    prior_default, prior_pinned = snap.get("prior_default"), snap.get("prior_pinned")
    if prior_default is None:
        base.pop("default", None)
    else:
        base["default"] = prior_default
    if prior_pinned is None:
        base.pop("pinned", None)
    else:
        base["pinned"] = prior_pinned
    return base or None


def is_locked_down(agent: Any) -> bool:
    """Whether the agent currently carries a mode lockdown (pure)."""
    settings = getattr(agent, "settings", None)
    policy = settings.get("mode_policy") if isinstance(settings, dict) else None
    return isinstance(policy, dict) and isinstance(policy.get(_MARKER), dict)


def lockdown_agent_mode(db: Any, agent: Any, reason: str = "incident") -> Dict[str, Any]:
    """Apply the read-only lockdown to a live agent's ``mode_policy`` and persist.

    Idempotent; never raises (returns a result dict). Direct settings write — a
    system-integrity operation (mirroring the degradation subsystem's pattern), not
    a user entity edit. ``mode_policy`` is not a versioned/significant field.
    """
    try:
        already = is_locked_down(agent)
        settings = dict(getattr(agent, "settings", None) or {})
        settings["mode_policy"] = locked_down_policy(settings.get("mode_policy"))
        settings["mode_lockdown"] = {
            "reason": (reason or "")[:500],
            "at": datetime.now(timezone.utc).isoformat(),
        }
        agent.settings = settings
        if _flag_modified is not None:
            try:
                _flag_modified(agent, "settings")
            except Exception:
                pass
        db.commit()
        return {
            "success": True,
            "agent_id": getattr(agent, "id", None),
            "mode": LOCKDOWN_MODE,
            "already_locked": already,
            "message": f"Agent locked to read-only '{LOCKDOWN_MODE}' mode (pinned). Interactive chat still works.",
        }
    except Exception as exc:
        try:
            db.rollback()
        except Exception:
            pass
        logger.warning("lockdown_agent_mode failed: %s", exc)
        return {"success": False, "error": f"Failed to lock down agent: {exc}"}


def lift_agent_lockdown(db: Any, agent: Any) -> Dict[str, Any]:
    """Reverse a mode lockdown on a live agent, restoring the prior policy. Never raises."""
    try:
        if not is_locked_down(agent):
            return {"success": True, "agent_id": getattr(agent, "id", None), "was_locked": False,
                    "message": "Agent was not locked down."}
        settings = dict(getattr(agent, "settings", None) or {})
        restored = lifted_policy(settings.get("mode_policy"))
        if restored is None:
            settings.pop("mode_policy", None)
        else:
            settings["mode_policy"] = restored
        settings.pop("mode_lockdown", None)
        agent.settings = settings
        if _flag_modified is not None:
            try:
                _flag_modified(agent, "settings")
            except Exception:
                pass
        db.commit()
        return {
            "success": True,
            "agent_id": getattr(agent, "id", None),
            "was_locked": True,
            "message": "Agent mode lockdown lifted; the prior mode policy was restored.",
        }
    except Exception as exc:
        try:
            db.rollback()
        except Exception:
            pass
        logger.warning("lift_agent_lockdown failed: %s", exc)
        return {"success": False, "error": f"Failed to lift agent lockdown: {exc}"}
