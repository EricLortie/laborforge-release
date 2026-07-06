"""Platform-generalized human-interaction routing — many humans, first-class like agents.

A reach-out is addressed to the right human(s) for *its context*, never a single
per-ecosystem contact: a specific person, a role, the people in this very
conversation, or a configured audience of many. Humans are plural and first-class —
the same way the platform has many agents, an ecosystem has many humans, each a valid
comms target.

Routing policy lives in cascading config under ``settings["human_interaction"]``,
seeded once at the platform (admin) level so every ecosystem inherits a working
default, and overridable per tenant. This module is the single resolver from that
config to concrete recipients. Every path resolves to *this ecosystem's own people* —
there is deliberately no global/superuser funnel.

See docs/architecture/HUMAN_PACED_ENGAGEMENT_KEYSTONE.md and
modules/services/engagement_service.py.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

SETTING_KEY = "human_interaction"

# Fail-safe defaults — used only if the platform-level block is somehow absent.
# The real defaults live in the admin ecosystem.yaml so operators can tune routing
# without a code change.
_DEFAULT_CADENCE = {
    "deadline_business_days": 5,
    "nudge_interval_business_days": 2,
    "max_nudges": 3,
}
_DEFAULT_ROUTING: Dict[str, Any] = {
    # When a reach-out is bound to a conversation, address its human participants —
    # the people the agent is actually working with (varies per conversation).
    "prefer_conversation_participants": True,
    # For an autonomous reach-out (no conversation, no explicit target), the audience
    # is the ecosystem members holding any of these roles — however many hold them.
    "default_audience_roles": ["owner", "admin"],
    # A tenant may pin explicit recipients (in addition to / instead of roles).
    "default_audience_user_ids": [],
    # If no audience role/user matches, fall back to ALL members of the ecosystem
    # (its people) rather than a platform-wide contact.
    "fallback_to_all_members": True,
}


def get_human_interaction_config(db: Session, ecosystem_id: int) -> Dict[str, Any]:
    """Resolve the cascading ``human_interaction`` block (ecosystem → admin → {})."""
    try:
        from modules.cascading_config import CascadingConfigManager

        cfg = CascadingConfigManager(db).get_setting(ecosystem_id, SETTING_KEY, default=None)
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("human_interaction config lookup failed for eco %s: %s", ecosystem_id, exc)
        cfg = None
    return cfg if isinstance(cfg, dict) else {}


def is_enabled(db: Session, ecosystem_id: int) -> bool:
    """Whether human-interaction reach-outs are enabled (defaults True; a tenant can
    set ``human_interaction.enabled: false`` to mute its ecosystem)."""
    return bool(get_human_interaction_config(db, ecosystem_id).get("enabled", True))


def resolve_engagement_cadence(db: Session, ecosystem_id: int) -> Dict[str, int]:
    """Resolve the business-day engagement cadence from cascading config."""
    cfg = get_human_interaction_config(db, ecosystem_id)
    cadence = cfg.get("engagement") if isinstance(cfg.get("engagement"), dict) else {}
    out = dict(_DEFAULT_CADENCE)
    for key in out:
        val = cadence.get(key)
        if isinstance(val, int) and val > 0:
            out[key] = val
    return out


def _routing(db: Session, ecosystem_id: int) -> Dict[str, Any]:
    cfg = get_human_interaction_config(db, ecosystem_id)
    raw = cfg.get("routing") if isinstance(cfg.get("routing"), dict) else {}
    out = dict(_DEFAULT_ROUTING)
    out.update({k: v for k, v in raw.items() if v is not None})
    return out


def _dedupe_ints(values: List[Any]) -> List[int]:
    seen: set = set()
    out: List[int] = []
    for value in values:
        try:
            iv = int(value)
        except (TypeError, ValueError):
            continue
        if iv not in seen:
            seen.add(iv)
            out.append(iv)
    return out


def members_with_roles(db: Session, ecosystem_id: int, roles: List[str]) -> List[int]:
    """User ids of ecosystem members holding any of ``roles`` (owner/admin/member/...)."""
    roles = [str(r).strip() for r in (roles or []) if str(r).strip()]
    if not roles:
        return []
    from modules.models import UserEcosystemMembership

    rows = (
        db.query(UserEcosystemMembership.user_id)
        .filter(
            UserEcosystemMembership.ecosystem_id == ecosystem_id,
            UserEcosystemMembership.role.in_(roles),
        )
        .order_by(UserEcosystemMembership.user_id.asc())
        .all()
    )
    return _dedupe_ints([r[0] for r in rows])


def all_members(db: Session, ecosystem_id: int) -> List[int]:
    """User ids of every member of the ecosystem."""
    from modules.models import UserEcosystemMembership

    rows = (
        db.query(UserEcosystemMembership.user_id)
        .filter(UserEcosystemMembership.ecosystem_id == ecosystem_id)
        .order_by(UserEcosystemMembership.user_id.asc())
        .all()
    )
    return _dedupe_ints([r[0] for r in rows])


def conversation_humans(db: Session, ecosystem_id: int, conversation_id: int) -> List[int]:
    """User ids of the active human participants of a conversation (the people the
    agent is actually talking to). Scoped to the ecosystem's own conversation."""
    from modules.models import Conversation, ConversationParticipant

    conv = (
        db.query(Conversation.id)
        .filter(Conversation.id == conversation_id, Conversation.ecosystem_id == ecosystem_id)
        .first()
    )
    if not conv:
        return []
    rows = (
        db.query(ConversationParticipant.participant_id)
        .filter(
            ConversationParticipant.conversation_id == conversation_id,
            ConversationParticipant.participant_type == "user",
            ConversationParticipant.status == "active",
        )
        .order_by(ConversationParticipant.join_order.asc())
        .all()
    )
    return _dedupe_ints([r[0] for r in rows])


def resolve_recipients(
    db: Session,
    ecosystem_id: int,
    *,
    conversation_id: Optional[int] = None,
    target_user_id: Optional[int] = None,
    target_role: Optional[str] = None,
) -> List[int]:
    """Resolve the human recipient(s) for a reach-out — possibly many.

    Order (first non-empty wins):
      1. an explicit ``target_user_id`` — address that person;
      2. an explicit ``target_role`` — every member holding it (many);
      3. the active human participants of ``conversation_id`` — the people the agent
         is working with right now (when routing.prefer_conversation_participants);
      4. the configured default audience — explicit user ids + members holding any
         ``default_audience_roles`` (many);
      5. all members of the ecosystem.

    Every path resolves to *this ecosystem's own people*; there is no global/superuser
    funnel. Returns ``[]`` only when the ecosystem genuinely has no resolvable human,
    which the caller surfaces as a clear error.
    """
    if target_user_id:
        return [int(target_user_id)]
    if target_role:
        return members_with_roles(db, ecosystem_id, [target_role])

    routing = _routing(db, ecosystem_id)

    if conversation_id and routing.get("prefer_conversation_participants", True):
        humans = conversation_humans(db, ecosystem_id, conversation_id)
        if humans:
            return humans

    audience = _dedupe_ints(
        list(routing.get("default_audience_user_ids") or [])
        + members_with_roles(db, ecosystem_id, routing.get("default_audience_roles") or [])
    )
    if audience:
        return audience

    if routing.get("fallback_to_all_members", True):
        return all_members(db, ecosystem_id)
    return []
