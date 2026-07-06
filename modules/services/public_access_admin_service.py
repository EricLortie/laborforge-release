"""Operator queries for public rate limits and conversation correlation."""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    Conversation,
    Ecosystem,
    PublicInteraction,
    PublicInteractionLimit,
    PublicRateLimitEvent,
)
from modules.services.public_rate_limit_service import (
    PublicRateLimitService,
    canonicalize_legacy_identifier,
)
from modules.utils.resource_reference import create_resource_reference


def redact_identifier(identifier: str, identifier_type: str) -> str:
    """Partially redact IP identifiers for ecosystem-admin views."""
    canonical, id_type = canonicalize_legacy_identifier(identifier, identifier_type)
    if id_type == "user" or canonical.startswith("user_"):
        suffix = canonical.removeprefix("user_")
        if suffix.isdigit():
            return f"user_{suffix[:1]}***"
        return "user_*"
    raw = canonical.removeprefix("ip_")
    if re.match(r"^\d{1,3}(\.\d{1,3}){3}$", raw):
        parts = raw.split(".")
        return f"ip_{parts[0]}.{parts[1]}.{parts[2]}.*"
    return "ip_*"


def _agent_ids_for_ecosystem(db: Session, ecosystem_id: int) -> List[int]:
    rows = db.query(Agent.id).filter(Agent.ecosystem_id == ecosystem_id).all()
    return [r[0] for r in rows]


def list_active_rate_limit_windows(
    db: Session,
    *,
    ecosystem_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    resource_type: str = "agent_chat",
    redact: bool = False,
    limit: int = 100,
) -> List[Dict[str, Any]]:
    now = datetime.now(timezone.utc)
    query = db.query(PublicInteractionLimit).filter(
        PublicInteractionLimit.window_end > now,
        PublicInteractionLimit.resource_type == resource_type,
    )
    if agent_id is not None:
        query = query.filter(PublicInteractionLimit.resource_id == agent_id)
    elif ecosystem_id is not None:
        agent_ids = _agent_ids_for_ecosystem(db, ecosystem_id)
        if not agent_ids:
            return []
        query = query.filter(PublicInteractionLimit.resource_id.in_(agent_ids))

    rows = query.order_by(desc(PublicInteractionLimit.interaction_count)).limit(limit).all()
    agents_by_id: Dict[int, Agent] = {}
    if rows:
        ids = list({r.resource_id for r in rows})
        for agent in db.query(Agent).filter(Agent.id.in_(ids)).all():
            agents_by_id[agent.id] = agent

    results: List[Dict[str, Any]] = []
    for row in rows:
        agent = agents_by_id.get(row.resource_id)
        if ecosystem_id is not None and agent and agent.ecosystem_id != ecosystem_id:
            continue
        limit_hour = 10
        if agent and isinstance(agent.chat_rate_limits, dict):
            limit_hour = int(agent.chat_rate_limits.get("per_hour") or 10)
        count = int(row.interaction_count or 0)
        utilization = (count / limit_hour * 100.0) if limit_hour > 0 else 0.0
        ident = row.identifier
        id_type = row.identifier_type
        if redact:
            ident = redact_identifier(ident, id_type)
        results.append(
            {
                "id": row.id,
                "identifier": ident,
                "identifier_type": id_type,
                "resource_type": row.resource_type,
                "resource_id": row.resource_id,
                "agent_name": agent.name if agent else None,
                "agent_slug": agent.slug if agent else None,
                "ecosystem_id": agent.ecosystem_id if agent else None,
                "interaction_count": count,
                "limit_hour": limit_hour,
                "utilization_pct": round(utilization, 1),
                "depleted": count >= limit_hour,
                "window_start": row.window_start.isoformat() if row.window_start else None,
                "window_end": row.window_end.isoformat() if row.window_end else None,
                "resource_refs": {
                    "agent": create_resource_reference(
                        "agent",
                        agent.id,
                        db,
                        ecosystem_slug=(
                            db.query(Ecosystem.slug).filter(Ecosystem.id == agent.ecosystem_id).scalar()
                            if agent
                            else None
                        ),
                        display_name=agent.name if agent else None,
                        slug=agent.slug if agent else None,
                    )
                    if agent
                    else None,
                },
            }
        )
    return results


def list_rate_limit_events(
    db: Session,
    *,
    ecosystem_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    identifier: Optional[str] = None,
    trigger: Optional[str] = None,
    hours: int = 24,
    redact: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> Dict[str, Any]:
    since = datetime.now(timezone.utc) - timedelta(hours=max(1, hours))
    query = db.query(PublicRateLimitEvent).filter(PublicRateLimitEvent.created_at >= since)
    if agent_id is not None:
        query = query.filter(
            PublicRateLimitEvent.resource_type == "agent_chat",
            PublicRateLimitEvent.resource_id == agent_id,
        )
    elif ecosystem_id is not None:
        agent_ids = _agent_ids_for_ecosystem(db, ecosystem_id)
        if not agent_ids:
            return {"total": 0, "items": []}
        query = query.filter(
            PublicRateLimitEvent.resource_type == "agent_chat",
            PublicRateLimitEvent.resource_id.in_(agent_ids),
        )
    if identifier:
        canonical, _ = canonicalize_legacy_identifier(identifier, None)
        query = query.filter(PublicRateLimitEvent.identifier == canonical)
    if trigger:
        query = query.filter(PublicRateLimitEvent.trigger == trigger)

    total = query.count()
    rows = query.order_by(desc(PublicRateLimitEvent.created_at)).offset(offset).limit(limit).all()

    agents_by_id: Dict[int, Agent] = {}
    agent_ids_needed = list({r.resource_id for r in rows if r.resource_type == "agent_chat"})
    if agent_ids_needed:
        for agent in db.query(Agent).filter(Agent.id.in_(agent_ids_needed)).all():
            agents_by_id[agent.id] = agent

    items = []
    for row in rows:
        agent = agents_by_id.get(row.resource_id) if row.resource_type == "agent_chat" else None
        ident = row.identifier
        if redact:
            ident = redact_identifier(ident, row.identifier_type)
        meta = row.event_metadata if isinstance(row.event_metadata, dict) else {}
        conv_ref = None
        if row.conversation_id:
            conv = db.query(Conversation).filter(Conversation.id == row.conversation_id).first()
            if conv:
                eco = db.query(Ecosystem).filter(Ecosystem.id == conv.ecosystem_id).first()
                conv_ref = create_resource_reference(
                    "conversation",
                    conv.id,
                    db,
                    ecosystem_slug=eco.slug if eco else None,
                    display_name=conv.title,
                    slug=getattr(conv, "slug", None),
                )
        items.append(
            {
                "id": row.id,
                "identifier": ident,
                "identifier_type": row.identifier_type,
                "resource_type": row.resource_type,
                "resource_id": row.resource_id,
                "trigger": row.trigger,
                "request_path": row.request_path,
                "user_id": row.user_id,
                "conversation_id": row.conversation_id,
                "count_after": row.count_after,
                "denied": bool(meta.get("denied")),
                "metadata": meta,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "agent_name": agent.name if agent else None,
                "resource_refs": {
                    "agent": create_resource_reference(
                        "agent",
                        agent.id,
                        db,
                        ecosystem_slug=(
                            db.query(Ecosystem.slug).filter(Ecosystem.id == agent.ecosystem_id).scalar()
                            if agent
                            else None
                        ),
                        display_name=agent.name if agent else None,
                        slug=agent.slug if agent else None,
                    )
                    if agent
                    else None,
                    "conversation": conv_ref,
                },
            }
        )
    return {"total": total, "items": items}


def list_public_interactions(
    db: Session,
    *,
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
    hours: int = 24,
    limit: int = 100,
    offset: int = 0,
    redact: bool = False,
) -> Dict[str, Any]:
    since = datetime.now(timezone.utc) - timedelta(hours=max(1, hours))
    query = db.query(PublicInteraction).filter(
        PublicInteraction.created_at >= since,
        PublicInteraction.resource_type == "agent",
    )
    if agent_id is not None:
        query = query.filter(PublicInteraction.resource_id == agent_id)
    elif ecosystem_id is not None:
        agent_ids = _agent_ids_for_ecosystem(db, ecosystem_id)
        if not agent_ids:
            return {"total": 0, "items": []}
        query = query.filter(PublicInteraction.resource_id.in_(agent_ids))

    total = query.count()
    rows = query.order_by(desc(PublicInteraction.created_at)).offset(offset).limit(limit).all()
    items = []
    for row in rows:
        ident = row.identifier
        if redact and ident:
            ident = redact_identifier(ident, "ip")
        items.append(
            {
                "id": row.id,
                "resource_id": row.resource_id,
                "interaction_type": row.interaction_type,
                "user_id": row.user_id,
                "identifier": ident,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
        )
    return {"total": total, "items": items}


def get_public_access_correlation(
    db: Session,
    *,
    agent_id: int,
    identifier: Optional[str] = None,
    hours: int = 24,
    redact: bool = False,
) -> Dict[str, Any]:
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        return {"success": False, "error": "Agent not found"}

    chat_limits = agent.chat_rate_limits if isinstance(agent.chat_rate_limits, dict) else {}
    limit_hour = int(chat_limits.get("per_hour") or 10)

    window_payload = None
    if identifier:
        canonical, id_type = canonicalize_legacy_identifier(identifier, None)
        svc = PublicRateLimitService(db)
        status = svc.peek_limit(
            identifier=canonical,
            identifier_type=id_type,
            resource_type="agent_chat",
            resource_id=agent_id,
            limit_hour=limit_hour,
            limit_day=chat_limits.get("per_day"),
        )
        ident_display = redact_identifier(canonical, id_type) if redact else canonical
        window_payload = {
            "identifier": ident_display,
            "agent_id": agent_id,
            "count": status.interaction_count_hour,
            "limit": limit_hour,
            "depleted": status.depleted,
            "remaining": status.remaining_hour,
            "window_end": status.window_end_hour.isoformat() if status.window_end_hour else None,
        }

    events = list_rate_limit_events(
        db,
        agent_id=agent_id,
        identifier=identifier,
        hours=hours,
        redact=redact,
        limit=500,
    )
    trigger_counts = Counter(
        item["trigger"] for item in events["items"] if not item.get("denied")
    )
    denial_counts = Counter(
        item["trigger"] for item in events["items"] if item.get("denied")
    )

    interactions = list_public_interactions(
        db, agent_id=agent_id, hours=hours, limit=500, redact=redact
    )
    chat_starts = sum(
        1 for i in interactions["items"] if i.get("interaction_type") == "chat_start"
    )

    since = datetime.now(timezone.utc) - timedelta(hours=max(1, hours))
    conv_query = db.query(Conversation).filter(
        Conversation.agent_id == agent_id,
        Conversation.updated_at >= since,
    ).order_by(desc(Conversation.updated_at)).limit(20)
    linked = []
    for conv in conv_query.all():
        meta = conv.conversation_metadata if isinstance(conv.conversation_metadata, dict) else {}
        ctx = meta.get("conversation_context") if isinstance(meta.get("conversation_context"), dict) else {}
        source = ctx.get("source") if isinstance(ctx, dict) else None
        eco = db.query(Ecosystem).filter(Ecosystem.id == conv.ecosystem_id).first()
        linked.append(
            {
                "id": conv.id,
                "title": conv.title,
                "slug": conv.slug,
                "message_count": int(conv.message_count or 0),
                "source": source,
                "updated_at": conv.updated_at.isoformat() if conv.updated_at else None,
                "resource_refs": {
                    "conversation": create_resource_reference(
                        "conversation",
                        conv.id,
                        db,
                        ecosystem_slug=eco.slug if eco else None,
                        display_name=conv.title,
                        slug=getattr(conv, "slug", None),
                    ),
                },
            }
        )

    return {
        "success": True,
        "agent_id": agent_id,
        "agent_name": agent.name,
        "agent_slug": agent.slug,
        "ecosystem_id": agent.ecosystem_id,
        "window": window_payload,
        "recent_chat_starts": chat_starts,
        "recent_events_by_trigger": dict(trigger_counts),
        "recent_denials_by_trigger": dict(denial_counts),
        "linked_conversations": linked,
        "resource_refs": {
            "agent": create_resource_reference(
                "agent",
                agent.id,
                db,
                ecosystem_slug=db.query(Ecosystem.slug).filter(Ecosystem.id == agent.ecosystem_id).scalar(),
                display_name=agent.name,
                slug=agent.slug,
            ),
        },
    }


def purge_public_access_retention(db: Session) -> Dict[str, int]:
    """Purge old rate-limit events and expired limit windows."""
    now = datetime.now(timezone.utc)
    event_cutoff = now - timedelta(days=30)
    window_cutoff = now - timedelta(days=7)

    deleted_events = (
        db.query(PublicRateLimitEvent)
        .filter(PublicRateLimitEvent.created_at < event_cutoff)
        .delete(synchronize_session=False)
    )
    deleted_windows = (
        db.query(PublicInteractionLimit)
        .filter(PublicInteractionLimit.window_end < window_cutoff)
        .delete(synchronize_session=False)
    )
    db.commit()
    return {
        "deleted_events": int(deleted_events or 0),
        "deleted_windows": int(deleted_windows or 0),
    }
