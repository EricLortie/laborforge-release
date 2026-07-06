"""Interactive operating-mode activation (Capability A / A6).

The `enter_mode` / `exit_mode` agent tools (wired as closures in
`graph_factory._get_agent_tools`) call these helpers to set or clear the active
operating mode on the *live* conversation. A mode written here takes effect from
the agent's NEXT turn — the current turn's tool surface + prompt were already
assembled (the resolver reads `conversation_metadata["operating_mode"]` at the
start of each turn: graph_factory tool scoping + the prompt posture section).

`set_operating_mode` / `clear_operating_mode` are pure-ish + synchronous (DB
mutation only) so they are unit-testable without an event loop.
`instrument_mode_transition` is the async durable-log + monitoring-event half,
mirroring `graph_executor._instrument_resume` (B1c).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


def _lookup_mode(db: Any, agent: Any, slug: str) -> Optional[Any]:
    """Look up an OperatingMode by slug — agent ecosystem first, then system
    scope (owner_ecosystem_id IS NULL). Mirrors resolve_operating_mode's lookup."""
    from modules.models import OperatingMode

    eco_id = getattr(agent, "ecosystem_id", None)
    mode = None
    if eco_id is not None:
        mode = (
            db.query(OperatingMode)
            .filter(OperatingMode.slug == slug, OperatingMode.owner_ecosystem_id == eco_id)
            .first()
        )
    if mode is None:
        mode = (
            db.query(OperatingMode)
            .filter(OperatingMode.slug == slug, OperatingMode.owner_ecosystem_id.is_(None))
            .first()
        )
    return mode


def set_operating_mode(
    db: Any, agent: Any, conversation: Any, mode_slug: str, pinned: bool = False
) -> Dict[str, Any]:
    """Set the active operating mode on the live conversation, gated by the
    agent's ``mode_policy``. Returns a result dict (never raises).

    When ``pinned`` is True the mode is **enforced**: the ``enter_mode`` /
    ``exit_mode`` tools are withheld next turn so the agent cannot leave it itself —
    only an external actor (the operator endpoint, a schedule, a supervisor, or an
    approved escalation) can change it. The agent's own ``enter_mode`` tool never
    pins (cooperative self-select). Default ``pinned=False`` preserves today's
    cooperative behavior.

    Fail paths return ``{"success": False, "error": ...}`` without mutating:
    empty slug, mode forbidden by mode_policy, or mode not found.
    """
    from modules.conversations.operating_mode_resolver import is_mode_allowed_for_agent

    try:
        slug = (mode_slug or "").strip()
        if not slug:
            return {"success": False, "error": "mode_slug is required"}
        if not is_mode_allowed_for_agent(agent, slug):
            return {
                "success": False,
                "error": f"Operating mode '{slug}' is not permitted for this agent by its mode policy.",
            }
        mode = _lookup_mode(db, agent, slug)
        if mode is None:
            return {"success": False, "error": f"Operating mode '{slug}' not found."}

        meta = dict(getattr(conversation, "conversation_metadata", None) or {})
        meta["operating_mode"] = slug
        if pinned:
            meta["operating_mode_pinned"] = True
        else:
            meta.pop("operating_mode_pinned", None)  # un-pin when re-set cooperatively
        conversation.conversation_metadata = meta  # reassign so SQLAlchemy flushes the JSONB
        db.commit()

        enforcement = getattr(mode, "enforcement", "strict")
        scope = (
            "your tool surface will narrow to this mode's scope and its posture will guide your work"
            if enforcement != "advisory"
            else "its posture will guide your work (advisory — your tool surface is unchanged)"
        )
        exit_hint = (
            " You cannot exit this mode yourself; it stays until an operator or an "
            "approved escalation changes it."
            if pinned
            else " Call exit_mode to return to your full surface."
        )
        return {
            "success": True,
            "mode_slug": slug,
            "display_name": getattr(mode, "display_name", slug),
            "enforcement": enforcement,
            "pinned": bool(pinned),
            "message": (
                f"Operating mode set to '{getattr(mode, 'display_name', slug)}'. "
                f"It applies from your NEXT turn — {scope}.{exit_hint}"
            ),
        }
    except Exception as exc:
        try:
            db.rollback()
        except Exception:
            pass
        logger.warning("set_operating_mode failed: %s", exc)
        return {"success": False, "error": f"Failed to set operating mode: {exc}"}


def clear_operating_mode(db: Any, conversation: Any) -> Dict[str, Any]:
    """Clear the active operating mode on the live conversation. Returns a result
    dict (never raises). Idempotent — clearing when none is active succeeds."""
    try:
        meta = dict(getattr(conversation, "conversation_metadata", None) or {})
        previous = meta.pop("operating_mode", None)
        meta.pop("operating_mode_pinned", None)  # clearing the mode clears any pin
        conversation.conversation_metadata = meta
        db.commit()
        if previous:
            return {
                "success": True,
                "previous_mode": previous,
                "message": (
                    f"Exited operating mode '{previous}'. Your full tool surface is "
                    "restored from your next turn."
                ),
            }
        return {"success": True, "previous_mode": None, "message": "No operating mode was active."}
    except Exception as exc:
        try:
            db.rollback()
        except Exception:
            pass
        logger.warning("clear_operating_mode failed: %s", exc)
        return {"success": False, "error": f"Failed to clear operating mode: {exc}"}


def request_mode_escalation(
    db: Any, agent: Any, conversation: Any, target_mode: str, reason: str = ""
) -> Dict[str, Any]:
    """Record a request to escalate the conversation to a wider operating mode (C-2).

    A pinned agent cannot change its own mode (B-1 withholds enter/exit), but it may
    *request* one; an operator then approves via the escalation endpoint, which calls
    ``set_operating_mode``. The request rides ``conversation_metadata["mode_escalation"]``
    (JSONB — no migration). Gated by the agent's ``mode_policy``: it can only request a
    mode it is permitted to use (escalation widens *within* policy, it does not grant a
    new permission). Returns a result dict (never raises).
    """
    from modules.conversations.operating_mode_resolver import is_mode_allowed_for_agent

    try:
        slug = (target_mode or "").strip()
        if not slug:
            return {"success": False, "error": "target_mode is required"}
        if not is_mode_allowed_for_agent(agent, slug):
            return {
                "success": False,
                "error": f"Operating mode '{slug}' is not permitted for this agent by its mode policy.",
            }
        mode = _lookup_mode(db, agent, slug)
        if mode is None:
            return {"success": False, "error": f"Operating mode '{slug}' not found."}

        meta = dict(getattr(conversation, "conversation_metadata", None) or {})
        if meta.get("operating_mode") == slug:
            return {"success": False, "error": f"This conversation is already in '{slug}' mode."}
        meta["mode_escalation"] = {
            "target_mode": slug,
            "reason": (reason or "").strip()[:1000],
            "status": "pending",
            "from_mode": meta.get("operating_mode"),
            "requested_by_agent_id": getattr(agent, "id", None),
        }
        conversation.conversation_metadata = meta  # reassign so SQLAlchemy flushes the JSONB
        db.commit()
        return {
            "success": True,
            "target_mode": slug,
            "display_name": getattr(mode, "display_name", slug),
            "message": (
                f"Requested a switch to '{getattr(mode, 'display_name', slug)}' mode. An operator "
                "will review and approve or deny it; until then you stay in your current mode. "
                "Carry on within your current scope in the meantime."
            ),
        }
    except Exception as exc:
        try:
            db.rollback()
        except Exception:
            pass
        logger.warning("request_mode_escalation failed: %s", exc)
        return {"success": False, "error": f"Failed to request mode escalation: {exc}"}


def resolve_mode_escalation(
    db: Any, agent: Any, conversation: Any, decision: str, pinned: bool = True
) -> Dict[str, Any]:
    """Approve or deny a pending mode-escalation request (C-2, operator side).

    ``"approve"`` clears the pending request and sets the requested mode via
    ``set_operating_mode`` — kept **pinned** by default, so an escalated agent stays
    enforced at the wider scope (the operator can later unpin via the mode-set
    endpoint). ``"deny"`` clears the request without changing the mode. Returns a
    result dict (never raises); fails cleanly when no request is pending.
    """
    try:
        meta = dict(getattr(conversation, "conversation_metadata", None) or {})
        req = meta.get("mode_escalation")
        if not isinstance(req, dict) or req.get("status") != "pending":
            return {"success": False, "error": "No pending mode-escalation request on this conversation."}
        target = req.get("target_mode")

        meta.pop("mode_escalation", None)  # clear the request either way
        conversation.conversation_metadata = meta  # in-memory; set_operating_mode commits on approve

        if (decision or "").strip().lower() == "approve":
            result = set_operating_mode(db, agent, conversation, target, pinned=pinned)
            result["escalation"] = "approved"
            return result

        db.commit()  # persist the cleared request on deny
        return {
            "success": True,
            "escalation": "denied",
            "target_mode": target,
            "message": f"Mode-escalation request to '{target}' was denied; the conversation's mode is unchanged.",
        }
    except Exception as exc:
        try:
            db.rollback()
        except Exception:
            pass
        logger.warning("resolve_mode_escalation failed: %s", exc)
        return {"success": False, "error": f"Failed to resolve mode escalation: {exc}"}


async def instrument_mode_transition(
    db: Any, agent: Any, conversation: Any, mode_slug: str, action: str
) -> None:
    """Durable LogEntry + monitoring event for an enter/exit transition (A6).

    Best-effort; never raises into the tool call. ``action`` is one of "entered" /
    "exited" / "escalation_requested" / "escalation_approved" / "escalation_denied".
    Mirrors graph_executor._instrument_resume (B1c): the LogEntry lands
    on an independent session so it survives, and a MonitoringEvent feeds the
    activity feed / metrics. The per-turn cost attribution (A7b) is separate.
    """
    ecosystem_id = getattr(agent, "ecosystem_id", None)
    agent_id = getattr(agent, "id", None)
    conversation_id = getattr(conversation, "id", None)

    try:
        import uuid as _uuid
        from modules.database import SessionLocal
        from modules.models import LogEntry

        _ldb = SessionLocal()
        try:
            _ldb.add(
                LogEntry(
                    log_id=str(_uuid.uuid4()),
                    timestamp=datetime.now(timezone.utc),
                    level=20,  # INFO
                    message=f"Operating-mode transition '{action}': '{mode_slug}'",
                    logger=__name__,
                    category="agent_operating_mode",
                    severity="info",
                    error_type=None,
                    ecosystem_id=ecosystem_id,
                    log_scope="ecosystem" if ecosystem_id is not None else "request",
                    tenant_isolated=bool(ecosystem_id),
                    agent_id=agent_id,
                    conversation_id=conversation_id,
                    operation_name=f"operating_mode_{action}",
                    success=True,
                    context={"operating_mode": mode_slug, "action": action},
                )
            )
            _ldb.commit()
        finally:
            _ldb.close()
    except Exception:
        logger.debug("operating-mode LogEntry persist failed (non-fatal)", exc_info=True)

    try:
        from modules.monitoring import emit_agent_event, MonitoringEventType

        event_type = {
            "entered": MonitoringEventType.AGENT_MODE_ENTERED,
            "exited": MonitoringEventType.AGENT_MODE_EXITED,
            "escalation_requested": MonitoringEventType.AGENT_MODE_ESCALATION_REQUESTED,
            "escalation_approved": MonitoringEventType.AGENT_MODE_ESCALATION_APPROVED,
            "escalation_denied": MonitoringEventType.AGENT_MODE_ESCALATION_DENIED,
        }.get(action, MonitoringEventType.AGENT_MODE_ENTERED)
        if agent_id is not None and ecosystem_id is not None:
            await emit_agent_event(
                event_type,
                agent_id=int(agent_id),
                ecosystem_id=int(ecosystem_id),
                conversation_id=int(conversation_id) if conversation_id else None,
                operating_mode=mode_slug,
            )
    except Exception:
        logger.debug("operating-mode event emit failed (non-fatal)", exc_info=True)
