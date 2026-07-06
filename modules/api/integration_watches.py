"""
Integration watch management API.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from modules.api.agents import get_current_ecosystem_id
from modules.api.auth import current_active_user
from modules.constants import UserEcosystemRole
from modules.database import get_db
from modules.models import (
    InboundEvent,
    IntegrationWatch,
    IntegrationWatchDelivery,
    User,
    UserEcosystemMembership,
)
from modules.services.watch_event_dispatcher import WatchEventDispatcher
from modules.services.watch_subscription_service import WatchSubscriptionService

router = APIRouter(prefix="/integration-watches", tags=["integration_watches"])


def _require_admin_or_superuser(user: User, ecosystem_id: int, db: Session):
    if user.is_superuser:
        return True

    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id,
    ).first()
    if not membership:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You must be a member of this ecosystem",
        )
    if membership.role not in UserEcosystemRole.admin_roles():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only ecosystem administrators can manage integration watches",
        )
    return membership


class IntegrationWatchDeliveryWrite(BaseModel):
    delivery_type: str = Field(..., pattern="^(service|workflow|agent|notification)$")
    target_service: Optional[str] = None
    target_workflow_id: Optional[int] = None
    target_agent_id: Optional[int] = None
    delivery_config: Dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True


class IntegrationWatchDeliveryRead(IntegrationWatchDeliveryWrite):
    id: int
    watch_id: int

    model_config = ConfigDict(from_attributes=True)


class IntegrationWatchRead(BaseModel):
    id: int
    ecosystem_id: int
    connected_account_id: Optional[int] = None
    provider_type: str
    provider_name: str
    provider_id: Optional[int] = None
    resource_type: str
    resource_id: str
    display_name: Optional[str] = None
    event_types: List[str] = Field(default_factory=list)
    mode: str
    status: str
    is_active: bool
    watch_config: Dict[str, Any] = Field(default_factory=dict)
    routing_config: Dict[str, Any] = Field(default_factory=dict)
    cursor_state: Dict[str, Any] = Field(default_factory=dict)
    failure_state: Dict[str, Any] = Field(default_factory=dict)
    external_watch_id: Optional[str] = None
    last_error: Optional[str] = None
    last_event_at: Optional[str] = None
    last_polled_at: Optional[str] = None
    next_sync_at: Optional[str] = None
    last_renewed_at: Optional[str] = None
    lease_expires_at: Optional[str] = None
    deliveries: List[IntegrationWatchDeliveryRead] = Field(default_factory=list)
    event_count: int = 0
    created_at: str
    updated_at: str


class IntegrationWatchSummary(BaseModel):
    provider_type: str
    counts: Dict[str, int]


class InboundEventRead(BaseModel):
    id: int
    ecosystem_id: int
    watch_id: Optional[int] = None
    provider_type: str
    provider_name: str
    provider_id: Optional[int] = None
    event_type: str
    resource_type: str
    resource_id: Optional[str] = None
    delivery_mode: Optional[str] = None
    dedupe_key: Optional[str] = None
    normalized_payload: Dict[str, Any] = Field(default_factory=dict)
    processing_status: str
    processing_result: Dict[str, Any] = Field(default_factory=dict)
    error_message: Optional[str] = None
    processed_at: Optional[str] = None
    received_at: str


def _serialize_delivery(delivery: IntegrationWatchDelivery) -> IntegrationWatchDeliveryRead:
    return IntegrationWatchDeliveryRead(
        id=delivery.id,
        watch_id=delivery.watch_id,
        delivery_type=delivery.delivery_type,
        target_service=delivery.target_service,
        target_workflow_id=delivery.target_workflow_id,
        target_agent_id=delivery.target_agent_id,
        delivery_config=delivery.delivery_config or {},
        is_active=delivery.is_active,
    )


def _serialize_watch(db: Session, watch: IntegrationWatch) -> IntegrationWatchRead:
    event_count = db.query(InboundEvent).filter(InboundEvent.watch_id == watch.id).count()
    return IntegrationWatchRead(
        id=watch.id,
        ecosystem_id=watch.ecosystem_id,
        connected_account_id=watch.connected_account_id,
        provider_type=watch.provider_type,
        provider_name=watch.provider_name,
        provider_id=watch.provider_id,
        resource_type=watch.resource_type,
        resource_id=watch.resource_id,
        display_name=watch.display_name,
        event_types=list(watch.event_types or []),
        mode=watch.mode,
        status=watch.status,
        is_active=watch.is_active,
        watch_config=watch.watch_config or {},
        routing_config=watch.routing_config or {},
        cursor_state=watch.cursor_state or {},
        failure_state=watch.failure_state or {},
        external_watch_id=watch.external_watch_id,
        last_error=watch.last_error,
        last_event_at=watch.last_event_at.isoformat() if watch.last_event_at else None,
        last_polled_at=watch.last_polled_at.isoformat() if watch.last_polled_at else None,
        next_sync_at=watch.next_sync_at.isoformat() if watch.next_sync_at else None,
        last_renewed_at=watch.last_renewed_at.isoformat() if watch.last_renewed_at else None,
        lease_expires_at=watch.lease_expires_at.isoformat() if watch.lease_expires_at else None,
        deliveries=[_serialize_delivery(delivery) for delivery in (watch.deliveries or []) if delivery.is_active],
        event_count=event_count,
        created_at=watch.created_at.isoformat() if watch.created_at else "",
        updated_at=watch.updated_at.isoformat() if watch.updated_at else "",
    )


def _serialize_event(event: InboundEvent) -> InboundEventRead:
    return InboundEventRead(
        id=event.id,
        ecosystem_id=event.ecosystem_id,
        watch_id=event.watch_id,
        provider_type=event.provider_type,
        provider_name=event.provider_name,
        provider_id=event.provider_id,
        event_type=event.event_type,
        resource_type=event.resource_type,
        resource_id=event.resource_id,
        delivery_mode=event.delivery_mode,
        dedupe_key=event.dedupe_key,
        normalized_payload=event.normalized_payload or {},
        processing_status=event.processing_status,
        processing_result=event.processing_result or {},
        error_message=event.error_message,
        processed_at=event.processed_at.isoformat() if event.processed_at else None,
        received_at=event.received_at.isoformat() if event.received_at else "",
    )


@router.get("", response_model=List[IntegrationWatchRead], summary="List integration watches")
async def list_integration_watches(
    provider_type: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    _require_admin_or_superuser(user, ecosystem_id, db)
    service = WatchSubscriptionService(db, ecosystem_id)
    watches = service.list_watches(provider_type=provider_type)
    return [_serialize_watch(db, watch) for watch in watches]


@router.get("/summary", response_model=List[IntegrationWatchSummary], summary="Summarize watches by provider type")
async def summarize_integration_watches(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    _require_admin_or_superuser(user, ecosystem_id, db)
    service = WatchSubscriptionService(db, ecosystem_id)
    summary = service.build_watch_summary(service.list_watches())
    return [IntegrationWatchSummary(provider_type=provider_type, counts=counts) for provider_type, counts in summary.items()]


@router.post("/{watch_id}/pause", response_model=IntegrationWatchRead, summary="Pause a watch")
async def pause_integration_watch(
    watch_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    _require_admin_or_superuser(user, ecosystem_id, db)
    watch = db.query(IntegrationWatch).filter(
        IntegrationWatch.id == watch_id,
        IntegrationWatch.ecosystem_id == ecosystem_id,
    ).first()
    if not watch:
        raise HTTPException(status_code=404, detail="Integration watch not found")
    watch.is_active = False
    watch.status = "paused"
    db.add(watch)
    db.commit()
    db.refresh(watch)
    return _serialize_watch(db, watch)


@router.post("/{watch_id}/resume", response_model=IntegrationWatchRead, summary="Resume a watch")
async def resume_integration_watch(
    watch_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    _require_admin_or_superuser(user, ecosystem_id, db)
    watch = db.query(IntegrationWatch).filter(
        IntegrationWatch.id == watch_id,
        IntegrationWatch.ecosystem_id == ecosystem_id,
    ).first()
    if not watch:
        raise HTTPException(status_code=404, detail="Integration watch not found")
    watch.is_active = True
    watch.status = "watching" if watch.mode in {"poll", "hybrid", "push"} else "connected"
    db.add(watch)
    db.commit()
    db.refresh(watch)
    return _serialize_watch(db, watch)


@router.get("/{watch_id}/events", response_model=List[InboundEventRead], summary="List inbound events for a watch")
async def list_watch_events(
    watch_id: int,
    limit: int = Query(25, ge=1, le=200),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    _require_admin_or_superuser(user, ecosystem_id, db)
    watch = db.query(IntegrationWatch).filter(
        IntegrationWatch.id == watch_id,
        IntegrationWatch.ecosystem_id == ecosystem_id,
    ).first()
    if not watch:
        raise HTTPException(status_code=404, detail="Integration watch not found")

    events = db.query(InboundEvent).filter(
        InboundEvent.watch_id == watch.id,
        InboundEvent.ecosystem_id == ecosystem_id,
    ).order_by(InboundEvent.received_at.desc(), InboundEvent.id.desc()).limit(limit).all()
    return [_serialize_event(event) for event in events]


@router.post("/{watch_id}/deliveries", response_model=IntegrationWatchDeliveryRead, summary="Create a watch delivery target")
async def create_watch_delivery(
    watch_id: int,
    payload: IntegrationWatchDeliveryWrite,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    _require_admin_or_superuser(user, ecosystem_id, db)
    watch = db.query(IntegrationWatch).filter(
        IntegrationWatch.id == watch_id,
        IntegrationWatch.ecosystem_id == ecosystem_id,
    ).first()
    if not watch:
        raise HTTPException(status_code=404, detail="Integration watch not found")

    delivery = IntegrationWatchDelivery(
        watch_id=watch.id,
        delivery_type=payload.delivery_type,
        target_service=payload.target_service,
        target_workflow_id=payload.target_workflow_id,
        target_agent_id=payload.target_agent_id,
        delivery_config=payload.delivery_config,
        is_active=payload.is_active,
    )
    db.add(delivery)
    db.commit()
    db.refresh(delivery)
    return _serialize_delivery(delivery)


@router.delete("/{watch_id}/deliveries/{delivery_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a watch delivery target")
async def delete_watch_delivery(
    watch_id: int,
    delivery_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    _require_admin_or_superuser(user, ecosystem_id, db)
    delivery = db.query(IntegrationWatchDelivery).join(IntegrationWatch).filter(
        IntegrationWatchDelivery.id == delivery_id,
        IntegrationWatchDelivery.watch_id == watch_id,
        IntegrationWatch.ecosystem_id == ecosystem_id,
    ).first()
    if not delivery:
        raise HTTPException(status_code=404, detail="Watch delivery not found")
    db.delete(delivery)
    db.commit()
    return None


@router.post("/events/{event_id}/replay", response_model=InboundEventRead, summary="Replay an inbound event")
async def replay_inbound_event(
    event_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    _require_admin_or_superuser(user, ecosystem_id, db)
    event = db.query(InboundEvent).filter(
        InboundEvent.id == event_id,
        InboundEvent.ecosystem_id == ecosystem_id,
    ).first()
    if not event:
        raise HTTPException(status_code=404, detail="Inbound event not found")
    await WatchEventDispatcher(db).dispatch_event(event)
    db.refresh(event)
    return _serialize_event(event)
