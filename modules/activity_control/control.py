"""
Operator-facing activity-control setter — the manual pause/resume "door".

The activity-control gate (``modules/activity_control/gates.py``) reads
``ecosystems.settings.activity_control`` to pause autonomous/ambient categories
while optionally leaving interactive chat available. Until now the ONLY writer
was the degradation system (automatic, ``source="degradation"``). This module
adds the missing OPERATOR door: a manual pause/resume that an operator (CLI, API,
MCP, or a one-off script) can call to put an ecosystem — or the whole platform
(the admin ecosystem, whose policy the gate applies system-wide) — into a
low-autonomy / low-power state at runtime, WITHOUT re-seeding.

Manual pauses use ``source="operator"`` and are preserved by the degradation
system (``degradation_action_service`` only manages its own
``source="degradation"`` pauses), so operator and automatic pauses never clobber
each other. ``resume_activity`` clears only operator pauses unless ``force``.

Persistence mirrors ``degradation_action_service._pause_ecosystem_activity``:
copy settings → set the key → reassign ``ecosystem.settings`` (so SQLAlchemy
flags the JSONB column dirty) → commit.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import Ecosystem

# Ambient categories the gate understands (see gates.ActivityCategory). Pausing
# these while leaving interactive_chat is the "low autonomy, still usable" state.
AUTONOMOUS_CATEGORIES: List[str] = [
    "autonomous_tasks",
    "agent_to_agent",
    "inbound_email",
    "mcp_tool_calls",
    "curator_artifacts",
]
ALL_CATEGORIES: List[str] = ["interactive_chat"] + AUTONOMOUS_CATEGORIES

MANUAL_SOURCE = "operator"


def blocked_categories(ac: Optional[Dict[str, Any]]) -> List[str]:
    """The activity categories actually being blocked right now.

    Single source of truth for "what is blocked" across every reporting surface
    (audit, public status, degradation summaries). It mirrors the enforcement
    gate (``modules/activity_control/gates.check_activity_allowed``): a block map
    is only consulted while ``mode == "paused"``. A block map persisted while
    ``mode == "active"`` is **inert** — the gate never reads it — so reporting it
    as "blocked" is a lie that has bitten us repeatedly (the audit/Console said
    "autonomous work blocked" while the gate was letting everything through).
    Returns ``[]`` unless paused; otherwise the categories whose flag is truthy.
    """
    ac = ac if isinstance(ac, dict) else {}
    if str(ac.get("mode") or "active").strip().lower() != "paused":
        return []
    block = ac.get("block")
    if not isinstance(block, dict):
        return []
    return [c for c, b in block.items() if b]


def _resolve_ecosystem(
    db: Session, *, ecosystem_id: Optional[int], slug: Optional[str]
) -> Optional[Ecosystem]:
    if ecosystem_id is not None:
        return db.query(Ecosystem).filter(Ecosystem.id == int(ecosystem_id)).first()
    if slug:
        return db.query(Ecosystem).filter(Ecosystem.slug == slug).first()
    return None


def _build_block(*, keep_chat: bool) -> Dict[str, bool]:
    """Block map for a paused payload. The gate blocks every category when the
    block map is empty, so we always write an explicit map; keep_chat leaves
    interactive_chat allowed."""
    block = {c: True for c in ALL_CATEGORIES}
    if keep_chat:
        block["interactive_chat"] = False
    return block


def audit_activity_change(
    db: Session,
    eco,
    *,
    action: str,
    source: str = "operator",
    reason: Optional[str] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> None:
    """Best-effort, durable SecurityAudit record for an autonomy-control change.

    Autonomy pause is a documented spend-control lever / kill-switch. This
    records who/what/when in the structured SecurityAudit surface. Used by BOTH
    the operator door (``source="operator"``) and the degradation system
    (``source="degradation"``), so every autonomy-control change is queryable in
    one place rather than operator pauses in SecurityAudit + degradation pauses
    only in scattered logs. Never raises — auditing must not break the
    pause/resume. Call AFTER the settings commit (log_sync commits its own row),
    so the commit=False batching contract is preserved.
    """
    try:
        from modules.security.audit_service import SecurityAudit, SecurityEventType
        is_platform = eco.id == ADMIN_ECOSYSTEM_ID
        SecurityAudit.log_sync(
            event_type=(SecurityEventType.CONFIG_SYSTEM_CHANGE if is_platform
                        else SecurityEventType.CONFIG_ECOSYSTEM_CHANGE),
            db=db,
            ecosystem_id=eco.id,
            resource_type="activity_control",
            resource_id=eco.slug,
            outcome="success",
            details={"action": action, "source": source, "platform": is_platform,
                     "reason": reason, **(extra or {})},
        )
    except Exception:
        import logging
        logging.getLogger(__name__).debug("activity-control audit failed", exc_info=True)


def pause_activity(
    db: Session,
    *,
    ecosystem_id: Optional[int] = None,
    slug: Optional[str] = None,
    platform: bool = False,
    reason: str = "Operator-requested low-autonomy mode",
    keep_chat: bool = True,
    commit: bool = True,
) -> Dict[str, Any]:
    """Pause autonomous activity for one ecosystem, or platform-wide.

    ``platform=True`` targets the admin ecosystem (id=1), whose activity_control
    the gate evaluates as the SYSTEM policy for EVERY ecosystem — i.e. a
    whole-stack low-autonomy switch. Otherwise pass ``ecosystem_id`` or ``slug``.

    ``keep_chat=True`` (default) leaves interactive_chat allowed (low autonomy,
    still usable); ``keep_chat=False`` is a full pause (chat included).

    Idempotent; overwrites any prior pause with an operator pause. Returns a
    small status dict (never raises for "not found").
    """
    if platform:
        ecosystem_id = ADMIN_ECOSYSTEM_ID
    eco = _resolve_ecosystem(db, ecosystem_id=ecosystem_id, slug=slug)
    if eco is None:
        return {"success": False, "error": "ecosystem not found", "ecosystem_id": ecosystem_id, "slug": slug}

    settings = dict(eco.settings or {}) if isinstance(eco.settings, dict) else {}
    block = _build_block(keep_chat=keep_chat)
    settings["activity_control"] = {
        "mode": "paused",
        "source": MANUAL_SOURCE,
        "reason": reason,
        "scope": "system" if eco.id == ADMIN_ECOSYSTEM_ID else "ecosystem",
        "paused_at": datetime.now(timezone.utc).isoformat(),
        "block": block,
    }
    eco.settings = settings
    if commit:
        db.commit()
        audit_activity_change(db, eco, action="autonomy_paused", source="operator", reason=reason, extra={"keep_chat": keep_chat})
    return {
        "success": True,
        "action": "paused",
        "ecosystem_id": eco.id,
        "slug": eco.slug,
        "platform": eco.id == ADMIN_ECOSYSTEM_ID,
        "keep_chat": keep_chat,
        "blocked": [c for c, b in block.items() if b],
    }


def resume_activity(
    db: Session,
    *,
    ecosystem_id: Optional[int] = None,
    slug: Optional[str] = None,
    platform: bool = False,
    force: bool = False,
    commit: bool = True,
) -> Dict[str, Any]:
    """Clear an activity pause (set the ecosystem back to active).

    Only clears an operator-sourced pause by default; a degradation pause is left
    in place (fix the underlying degradation instead) unless ``force=True``.
    """
    if platform:
        ecosystem_id = ADMIN_ECOSYSTEM_ID
    eco = _resolve_ecosystem(db, ecosystem_id=ecosystem_id, slug=slug)
    if eco is None:
        return {"success": False, "error": "ecosystem not found", "ecosystem_id": ecosystem_id, "slug": slug}

    settings = dict(eco.settings or {}) if isinstance(eco.settings, dict) else {}
    current = settings.get("activity_control") if isinstance(settings.get("activity_control"), dict) else None
    if not current or current.get("mode") != "paused":
        return {"success": True, "action": "noop", "ecosystem_id": eco.id, "slug": eco.slug, "reason": "not paused"}

    src = current.get("source")
    if src == "degradation" and not force:
        return {
            "success": False,
            "action": "blocked",
            "ecosystem_id": eco.id,
            "slug": eco.slug,
            "error": "pause is degradation-sourced; resolve the degradation or pass force=True",
        }

    settings.pop("activity_control", None)
    eco.settings = settings
    if commit:
        db.commit()
        audit_activity_change(db, eco, action="autonomy_resumed", source="operator", extra={"prior_source": src})
    return {"success": True, "action": "resumed", "ecosystem_id": eco.id, "slug": eco.slug, "prior_source": src}


def get_activity_status(
    db: Session, *, ecosystem_id: Optional[int] = None, slug: Optional[str] = None, platform: bool = False
) -> Dict[str, Any]:
    """Read the current activity_control for an ecosystem (or the platform)."""
    if platform:
        ecosystem_id = ADMIN_ECOSYSTEM_ID
    eco = _resolve_ecosystem(db, ecosystem_id=ecosystem_id, slug=slug)
    if eco is None:
        return {"success": False, "error": "ecosystem not found"}
    settings = eco.settings if isinstance(eco.settings, dict) else {}
    ac = settings.get("activity_control") if isinstance(settings.get("activity_control"), dict) else {}
    return {
        "success": True,
        "ecosystem_id": eco.id,
        "slug": eco.slug,
        "mode": ac.get("mode", "active"),
        "source": ac.get("source"),
        "reason": ac.get("reason"),
        # Only categories the gate is actually enforcing (empty unless paused);
        # an active-mode block map is inert. See blocked_categories().
        "blocked": blocked_categories(ac),
    }
