"""
Maps internal LaborForge runtime events to OspreyEventV1 contracts.

The mapper is intentionally thin: it translates known internal event shapes
into the canonical outbound schema without adding speculative fields.
Callers are responsible for payload redaction before passing data here.
"""

import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from modules.integrations.osprey.contracts import (
    EventAction,
    EventActor,
    EventContext,
    EventSource,
    EventTenant,
    OspreyEventV1,
)

logger = logging.getLogger(__name__)

_ENV = os.getenv("ENVIRONMENT", "development").lower()
_REGION = os.getenv("LABORFORGE_REGION", "local")


def _build_source() -> EventSource:
    return EventSource(service="laborforge-api", environment=_ENV, region=_REGION)


def map_conversation_event(
    *,
    event_type: str,
    ecosystem_id: int,
    ecosystem_slug: Optional[str] = None,
    agent_id: Optional[int] = None,
    user_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    message_id: Optional[int] = None,
    payload: Optional[Dict[str, Any]] = None,
    correlation_id: Optional[str] = None,
) -> OspreyEventV1:
    return OspreyEventV1(
        event_id=uuid.uuid4().hex,
        correlation_id=correlation_id,
        occurred_at=datetime.now(timezone.utc),
        source=_build_source(),
        tenant=EventTenant(ecosystem_id=ecosystem_id, ecosystem_slug=ecosystem_slug),
        actor=EventActor(actor_type="agent" if agent_id else "user", agent_id=agent_id, user_id=user_id),
        context=EventContext(conversation_id=conversation_id, message_id=message_id),
        action=EventAction(type=event_type),
        payload=payload or {},
    )


def map_tool_event(
    *,
    event_type: str,
    ecosystem_id: int,
    ecosystem_slug: Optional[str] = None,
    agent_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
    tool_name: Optional[str] = None,
    risk_level: str = "low",
    is_side_effecting: bool = False,
    payload: Optional[Dict[str, Any]] = None,
    correlation_id: Optional[str] = None,
) -> OspreyEventV1:
    return OspreyEventV1(
        event_id=uuid.uuid4().hex,
        correlation_id=correlation_id,
        occurred_at=datetime.now(timezone.utc),
        source=_build_source(),
        tenant=EventTenant(ecosystem_id=ecosystem_id, ecosystem_slug=ecosystem_slug),
        actor=EventActor(actor_type="agent", agent_id=agent_id),
        context=EventContext(conversation_id=conversation_id),
        action=EventAction(
            type=event_type,
            name=tool_name,
            risk_level=risk_level,
            is_side_effecting=is_side_effecting,
        ),
        payload=payload or {},
    )


def map_task_event(
    *,
    event_type: str,
    ecosystem_id: int,
    ecosystem_slug: Optional[str] = None,
    agent_id: Optional[int] = None,
    task_id: Optional[str] = None,
    payload: Optional[Dict[str, Any]] = None,
    correlation_id: Optional[str] = None,
) -> OspreyEventV1:
    return OspreyEventV1(
        event_id=uuid.uuid4().hex,
        correlation_id=correlation_id,
        occurred_at=datetime.now(timezone.utc),
        source=_build_source(),
        tenant=EventTenant(ecosystem_id=ecosystem_id, ecosystem_slug=ecosystem_slug),
        actor=EventActor(actor_type="agent" if agent_id else "system", agent_id=agent_id),
        context=EventContext(task_id=task_id),
        action=EventAction(type=event_type),
        payload=payload or {},
    )


def map_integrity_event(
    *,
    event_type: str,
    ecosystem_id: int,
    ecosystem_slug: Optional[str] = None,
    payload: Optional[Dict[str, Any]] = None,
    correlation_id: Optional[str] = None,
) -> OspreyEventV1:
    return OspreyEventV1(
        event_id=uuid.uuid4().hex,
        correlation_id=correlation_id,
        occurred_at=datetime.now(timezone.utc),
        source=_build_source(),
        tenant=EventTenant(ecosystem_id=ecosystem_id, ecosystem_slug=ecosystem_slug),
        actor=EventActor(actor_type="system"),
        context=EventContext(),
        action=EventAction(type=event_type),
        payload=payload or {},
    )
