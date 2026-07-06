# Notification System Implementation Guide

**Status**: Planning Phase - Ready for Implementation  
**Priority**: MEDIUM  
**Complexity**: HIGH  
**Estimated Effort**: 2-3 weeks  
**Last Updated**: 2025-01-XX

---

## Executive Summary

This document provides a comprehensive, actionable implementation guide for a dynamic notification system that serves both humans and agents. The system integrates with existing LaborForge infrastructure including the email service, event bus, WebSocket infrastructure, and multi-tenant architecture.

**Key Integration Points**:
- ✅ **EmailService** (`modules/services/email_service.py`) - Already implemented, ecosystem-scoped
- ✅ **MonitoringEventBus** (`modules/monitoring/event_bus.py`) - Event publishing infrastructure
- ✅ **WebSocket Infrastructure** (`modules/api/monitoring_websocket.py`) - Real-time delivery pattern
- ✅ **Agent Notification Tools** (`modules/tools/notification_tools.py`) - Phase 1 implementation exists
- ✅ **User Model** (`modules/models.py`) - Has `notification_preferences` JSON field
- ✅ **Tasks API** (`modules/api/tasks.py`) - Task lifecycle events can trigger notifications

---

## Table of Contents

1. [Architecture Overview](#architecture-overview)
2. [Database Schema](#database-schema)
3. [Backend Implementation](#backend-implementation)
4. [Frontend Implementation](#frontend-implementation)
5. [Integration Points](#integration-points)
6. [Implementation Phases](#implementation-phases)
7. [Testing Strategy](#testing-strategy)

---

## Architecture Overview

### Design Principles

1. **Multi-Tenant Isolation**: All notifications scoped to ecosystems
2. **Dual Audience**: Serve both human users and AI agents programmatically
3. **Multi-Channel**: In-app (WebSocket), email, push (future), SMS (future)
4. **Event-Driven**: Integrate with existing `MonitoringEventBus` for system events
5. **Preference-Driven**: Respect user/agent notification preferences
6. **Real-Time**: < 1 second latency for in-app notifications via WebSocket

### System Flow

```
┌─────────────────────────────────────────────────────────────┐
│                    Event Sources                             │
├─────────────────────────────────────────────────────────────┤
│ • Tasks (completion, failure, approval)                     │
│ • Agents (escalation, mentions, performance)                  │
│ • Workflows (execution lifecycle)                           │
│ • Conversations (new messages, mentions)                     │
│ • Content (processing complete, shared)                     │
│ • System (quota warnings, maintenance)                      │
│ • Ecosystem (invitations, role changes)                     │
└───────────────────────┬─────────────────────────────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────────────┐
│              MonitoringEventBus (existing)                   │
│  • Extend MonitoringEventType enum                          │
│  • Add notification-specific event types                     │
│  • Publish events from existing code                        │
└───────────────────────┬─────────────────────────────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────────────┐
│          NotificationService (NEW)                          │
│  • Subscribe to MonitoringEventBus                           │
│  • Create notification records                               │
│  • Check user/agent preferences                             │
│  • Route to delivery channels                                │
└───────────────────────┬─────────────────────────────────────┘
                        │
        ┌───────────────┼───────────────┐
        ▼               ▼               ▼
┌──────────────┐ ┌──────────────┐ ┌──────────────┐
│  WebSocket   │ │    Email     │ │   Database   │
│  Delivery    │ │   Delivery    │ │   Storage    │
│  (NEW)       │ │  (existing)  │ │   (NEW)      │
└──────────────┘ └──────────────┘ └──────────────┘
```

---

## Database Schema

### 1. Notification Model

**File**: `modules/models.py`

Add to existing models:

```python
class Notification(Base):
    """
    In-app notifications for users and agents.
    Scoped to ecosystems for multi-tenant isolation.
    """
    __tablename__ = "notifications"
    __table_args__ = (
        Index("idx_user_unread", "user_id", "is_read", "created_at"),
        Index("idx_ecosystem", "ecosystem_id", "created_at"),
        Index("idx_type", "type", "created_at"),
        Index("idx_agent", "agent_id", "created_at"),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    
    # Recipients
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id", ondelete="CASCADE"), nullable=True, index=True)
    
    # Multi-tenant scoping
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    
    # Notification metadata
    type = Column(String(50), nullable=False, index=True)  # task_completed, agent_escalated, etc.
    category = Column(String(50), nullable=False)  # system, agent, task, workflow, conversation, content, collaboration
    priority = Column(String(20), default="normal", nullable=False)  # critical, high, normal, low
    
    # Content
    title = Column(String(255), nullable=False)
    message = Column(Text, nullable=False)
    data = Column(JSONB, default={}, nullable=False)  # Additional context
    
    # Actions
    action_url = Column(String(500), nullable=True)  # Link to resource
    action_buttons = Column(JSONB, default=[], nullable=False)  # Quick actions
    
    # State
    is_read = Column(Boolean, default=False, nullable=False)
    read_at = Column(TIMESTAMP(timezone=True), nullable=True)
    is_archived = Column(Boolean, default=False, nullable=False)
    archived_at = Column(TIMESTAMP(timezone=True), nullable=True)
    
    # Lifecycle
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)  # Auto-delete after expiration
    
    # Relationships
    user = relationship("User", foreign_keys=[user_id])
    agent = relationship("Agent", foreign_keys=[agent_id])
    ecosystem = relationship("Ecosystem")
    deliveries = relationship("NotificationDelivery", back_populates="notification", cascade="all, delete-orphan")
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for API/WebSocket delivery."""
        return {
            "id": self.id,
            "user_id": self.user_id,
            "agent_id": self.agent_id,
            "ecosystem_id": self.ecosystem_id,
            "type": self.type,
            "category": self.category,
            "priority": self.priority,
            "title": self.title,
            "message": self.message,
            "data": self.data or {},
            "action_url": self.action_url,
            "action_buttons": self.action_buttons or [],
            "is_read": self.is_read,
            "read_at": self.read_at.isoformat() if self.read_at else None,
            "is_archived": self.is_archived,
            "created_at": self.created_at.isoformat(),
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
        }
```

**Migration**: Create Alembic migration:
```bash
docker exec -it api-1 alembic revision --autogenerate -m "add_notification_system_tables"
```

### 2. NotificationDelivery Model

**File**: `modules/models.py`

```python
class NotificationDelivery(Base):
    """
    Track delivery status across channels (in-app, email, push, SMS).
    Used for analytics and retry logic.
    """
    __tablename__ = "notification_deliveries"
    __table_args__ = (
        Index("idx_notification_channel", "notification_id", "channel"),
        Index("idx_status", "status", "created_at"),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    notification_id = Column(Integer, ForeignKey("notifications.id", ondelete="CASCADE"), nullable=False, index=True)
    
    channel = Column(String(20), nullable=False)  # in_app, email, push, sms
    status = Column(String(20), nullable=False)  # pending, sent, delivered, failed, bounced
    
    # Delivery timestamps
    sent_at = Column(TIMESTAMP(timezone=True), nullable=True)
    delivered_at = Column(TIMESTAMP(timezone=True), nullable=True)
    opened_at = Column(TIMESTAMP(timezone=True), nullable=True)
    clicked_at = Column(TIMESTAMP(timezone=True), nullable=True)
    
    # Error handling
    error_message = Column(Text, nullable=True)
    retry_count = Column(Integer, default=0, nullable=False)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    
    # Relationships
    notification = relationship("Notification", back_populates="deliveries")
```

### 3. NotificationPreference Model

**File**: `modules/models.py`

```python
class NotificationPreference(Base):
    """
    Per-user, per-ecosystem, per-category notification preferences.
    Granular control over notification delivery channels and timing.
    """
    __tablename__ = "notification_preferences"
    __table_args__ = (
        UniqueConstraint('user_id', 'ecosystem_id', 'category', name='uq_notification_preference'),
        Index("idx_user_ecosystem", "user_id", "ecosystem_id"),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id", ondelete="CASCADE"), nullable=False, index=True)
    category = Column(String(50), nullable=False)  # system, agent, task, workflow, conversation, content, collaboration
    
    # Channel preferences
    in_app_enabled = Column(Boolean, default=True, nullable=False)
    email_enabled = Column(Boolean, default=True, nullable=False)
    push_enabled = Column(Boolean, default=False, nullable=False)
    sms_enabled = Column(Boolean, default=False, nullable=False)
    
    # Timing preferences
    digest_mode = Column(String(20), default="immediate", nullable=False)  # immediate, hourly, daily
    muted_until = Column(TIMESTAMP(timezone=True), nullable=True)  # Snooze/DND
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # Relationships
    user = relationship("User")
    ecosystem = relationship("Ecosystem")
```

### 4. NotificationTemplate Model

**File**: `modules/models.py`

```python
class NotificationTemplate(Base):
    """
    Templates for notification types.
    Supports variable substitution for dynamic content.
    """
    __tablename__ = "notification_templates"
    __table_args__ = (
        UniqueConstraint('type', name='uq_notification_template_type'),
        {"extend_existing": True}
    )
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    type = Column(String(50), unique=True, nullable=False, index=True)  # task_completed, agent_escalated, etc.
    name = Column(String(100), nullable=False)
    description = Column(Text, nullable=True)
    
    # In-app templates
    title_template = Column(String(255), nullable=False)  # Supports {variable} substitution
    message_template = Column(Text, nullable=False)
    
    # Email templates
    email_subject_template = Column(String(255), nullable=True)
    email_body_template = Column(Text, nullable=True)
    
    # Defaults
    default_priority = Column(String(20), default="normal", nullable=False)
    default_action_url = Column(String(500), nullable=True)
    default_action_buttons = Column(JSONB, default=[], nullable=False)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
```

**Note**: Existing `users.notification_preferences` JSON field can be migrated to `NotificationPreference` table for better structure.

---

## Backend Implementation

### 1. Notification Service

**File**: `modules/services/notification_service.py` (NEW)

```python
"""
Notification Service

Integrates with:
- EmailService (modules/services/email_service.py) - Email delivery
- MonitoringEventBus (modules/monitoring/event_bus.py) - Event subscription
- WebSocket infrastructure (modules/api/monitoring_websocket.py pattern) - Real-time delivery
"""

import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_

from modules.models import (
    Notification, NotificationDelivery, NotificationPreference, 
    NotificationTemplate, User, Agent, UserEcosystemMembership
)
from modules.services.email_service import EmailService
from modules.monitoring.event_bus import event_bus, MonitoringEventType

logger = logging.getLogger(__name__)


class NotificationService:
    """
    Service for creating and delivering notifications.
    
    Integrates with:
    - EmailService for email delivery
    - MonitoringEventBus for event-driven notifications
    - WebSocket manager for real-time in-app delivery
    """
    
    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.email_service = EmailService(db, ecosystem_id)
    
    async def create_notification(
        self,
        user_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        notification_type: str = None,
        title: str = None,
        message: str = None,
        data: Dict[str, Any] = None,
        action_url: Optional[str] = None,
        action_buttons: List[Dict] = None,
        priority: str = "normal",
        template_vars: Dict[str, Any] = None
    ) -> Notification:
        """
        Create a notification record.
        
        Args:
            user_id: Target user (if None and agent_id provided, agent's owner)
            agent_id: Target agent (programmatic recipient)
            notification_type: Type identifier (e.g., "task_completed")
            title: Notification title (or use template)
            message: Notification message (or use template)
            data: Additional context data
            action_url: URL to navigate to on click
            action_buttons: Quick action buttons
            priority: Notification priority
            template_vars: Variables for template substitution
        
        Returns:
            Created Notification instance
        """
        # Resolve agent's owner if agent_id provided
        if agent_id and not user_id:
            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            if agent and agent.created_by:
                user_id = agent.created_by
        
        if not user_id and not agent_id:
            raise ValueError("Either user_id or agent_id must be provided")
        
        # Load template if notification_type provided
        template = None
        if notification_type:
            template = self.db.query(NotificationTemplate).filter(
                NotificationTemplate.type == notification_type
            ).first()
            
            if template and template_vars:
                # Render templates with variables
                title = title or self._render_template(template.title_template, template_vars)
                message = message or self._render_template(template.message_template, template_vars)
                action_url = action_url or template.default_action_url
                action_buttons = action_buttons or template.default_action_buttons
                priority = priority or template.default_priority
        
        if not title or not message:
            raise ValueError("Title and message are required (or use template)")
        
        # Create notification
        notification = Notification(
            user_id=user_id,
            agent_id=agent_id,
            ecosystem_id=self.ecosystem_id,
            type=notification_type or "custom",
            category=self._get_category_from_type(notification_type),
            priority=priority,
            title=title,
            message=message,
            data=data or {},
            action_url=action_url,
            action_buttons=action_buttons or []
        )
        
        self.db.add(notification)
        self.db.commit()
        self.db.refresh(notification)
        
        logger.info(
            f"Created notification: type={notification_type}, "
            f"user_id={user_id}, agent_id={agent_id}, ecosystem={self.ecosystem_id}"
        )
        
        # Deliver notification
        await self._deliver_notification(notification)
        
        return notification
    
    async def _deliver_notification(self, notification: Notification):
        """
        Deliver notification through enabled channels.
        Respects user preferences.
        """
        # Get preferences
        prefs = await self._get_preferences(notification.user_id, notification.agent_id)
        
        if not prefs:
            # No preferences, use defaults
            prefs = {
                "in_app_enabled": True,
                "email_enabled": True,
                "digest_mode": "immediate"
            }
        
        # Check if muted
        if prefs.get("muted_until") and prefs["muted_until"] > datetime.now():
            logger.info(f"Notification muted for user {notification.user_id}")
            return
        
        # In-app delivery
        if prefs.get("in_app_enabled", True):
            await self._deliver_in_app(notification)
        
        # Email delivery
        if prefs.get("email_enabled", True):
            if prefs.get("digest_mode") == "immediate":
                await self._deliver_email(notification)
            else:
                await self._queue_for_digest(notification, prefs["digest_mode"])
    
    async def _deliver_in_app(self, notification: Notification):
        """
        Deliver notification via WebSocket to connected clients.
        
        Integration: Use WebSocket manager pattern from monitoring_websocket.py
        """
        # Create delivery record
        delivery = NotificationDelivery(
            notification_id=notification.id,
            channel="in_app",
            status="pending"
        )
        self.db.add(delivery)
        
        try:
            # TODO: Integrate with WebSocket manager
            # Pattern: modules/api/monitoring_websocket.py
            # await websocket_manager.send_to_user(
            #     user_id=notification.user_id,
            #     event="notification",
            #     data=notification.to_dict()
            # )
            
            delivery.status = "sent"
            delivery.sent_at = datetime.now()
            self.db.commit()
            
            logger.info(f"Delivered in-app notification {notification.id} to user {notification.user_id}")
        except Exception as e:
            logger.error(f"Failed to deliver in-app notification: {e}")
            delivery.status = "failed"
            delivery.error_message = str(e)
            self.db.commit()
    
    async def _deliver_email(self, notification: Notification):
        """
        Deliver notification via email.
        
        Integration: Uses existing EmailService (modules/services/email_service.py)
        """
        # Create delivery record
        delivery = NotificationDelivery(
            notification_id=notification.id,
            channel="email",
            status="pending"
        )
        self.db.add(delivery)
        
        try:
            # Get user email
            user = self.db.query(User).filter(User.id == notification.user_id).first()
            if not user or not user.email:
                raise ValueError(f"No email for user {notification.user_id}")
            
            # Load email template
            template = None
            if notification.type:
                template = self.db.query(NotificationTemplate).filter(
                    NotificationTemplate.type == notification.type
                ).first()
            
            # Build email subject/body
            if template and template.email_subject_template:
                subject = self._render_template(template.email_subject_template, notification.data)
                body_html = self._render_template(template.email_body_template, notification.data)
            else:
                subject = f"Notification: {notification.title}"
                body_html = f"<h2>{notification.title}</h2><p>{notification.message}</p>"
            
            # Send via EmailService
            result = await self.email_service.send_email(
                to=[user.email],
                subject=subject,
                body=notification.message,
                body_html=body_html,
                priority=self._map_priority_to_email(notification.priority),
                tags=["notification", notification.category],
                metadata={
                    "notification_id": notification.id,
                    "notification_type": notification.type,
                    "action_url": notification.action_url
                }
            )
            
            if result.success:
                delivery.status = "sent"
                delivery.sent_at = datetime.now()
                logger.info(f"Sent email notification {notification.id} to {user.email}")
            else:
                delivery.status = "failed"
                delivery.error_message = result.error_message
                logger.error(f"Failed to send email notification: {result.error_message}")
            
            self.db.commit()
        except Exception as e:
            logger.error(f"Error delivering email notification: {e}")
            delivery.status = "failed"
            delivery.error_message = str(e)
            self.db.commit()
    
    async def _queue_for_digest(self, notification: Notification, digest_mode: str):
        """
        Queue notification for digest delivery (hourly/daily).
        
        Integration: Use APScheduler (modules/api/scheduler.py pattern)
        """
        # Store in digest queue (could be separate table or use NotificationDelivery with status="queued")
        # Scheduled task will process digest queue
        logger.info(f"Queued notification {notification.id} for {digest_mode} digest")
    
    async def _get_preferences(
        self, 
        user_id: Optional[int], 
        agent_id: Optional[int]
    ) -> Dict[str, Any]:
        """
        Get notification preferences for user/agent.
        
        Checks:
        1. NotificationPreference table (per-ecosystem, per-category)
        2. users.notification_preferences JSON (fallback)
        """
        if not user_id:
            return {}
        
        # Query NotificationPreference table
        prefs = self.db.query(NotificationPreference).filter(
            and_(
                NotificationPreference.user_id == user_id,
                NotificationPreference.ecosystem_id == self.ecosystem_id
            )
        ).all()
        
        # Convert to dict by category
        preferences = {}
        for pref in prefs:
            preferences[pref.category] = {
                "in_app_enabled": pref.in_app_enabled,
                "email_enabled": pref.email_enabled,
                "push_enabled": pref.push_enabled,
                "digest_mode": pref.digest_mode,
                "muted_until": pref.muted_until
            }
        
        # Fallback to users.notification_preferences JSON
        if not preferences:
            user = self.db.query(User).filter(User.id == user_id).first()
            if user and user.notification_preferences:
                return user.notification_preferences
        
        return preferences
    
    async def mark_as_read(self, notification_id: int, user_id: int):
        """Mark notification as read."""
        notification = self.db.query(Notification).filter(
            and_(
                Notification.id == notification_id,
                Notification.user_id == user_id
            )
        ).first()
        
        if notification:
            notification.is_read = True
            notification.read_at = datetime.now()
            self.db.commit()
            
            # Send WebSocket update
            # await websocket_manager.send_to_user(user_id, "notification_read", {"id": notification_id})
    
    async def mark_all_as_read(self, user_id: int, ecosystem_id: Optional[int] = None):
        """Mark all notifications as read for user."""
        query = self.db.query(Notification).filter(
            and_(
                Notification.user_id == user_id,
                Notification.is_read == False
            )
        )
        
        if ecosystem_id:
            query = query.filter(Notification.ecosystem_id == ecosystem_id)
        
        notifications = query.all()
        for notification in notifications:
            notification.is_read = True
            notification.read_at = datetime.now()
        
        self.db.commit()
    
    def _get_category_from_type(self, notification_type: str) -> str:
        """Map notification type to category."""
        type_to_category = {
            "task_completed": "task",
            "task_failed": "task",
            "task_assigned": "task",
            "agent_escalated": "agent",
            "agent_mentioned": "agent",
            "workflow_completed": "workflow",
            "conversation_new_message": "conversation",
            "document_processed": "content",
            "quota_warning": "system",
            "ecosystem_invited": "ecosystem",
        }
        return type_to_category.get(notification_type, "system")
    
    def _render_template(self, template: str, vars: Dict[str, Any]) -> str:
        """Render template with variable substitution."""
        result = template
        for key, value in vars.items():
            result = result.replace(f"{{{key}}}", str(value))
        return result
    
    def _map_priority_to_email(self, priority: str):
        """Map notification priority to EmailPriority enum."""
        from modules.email_providers.base import EmailPriority
        mapping = {
            "critical": EmailPriority.URGENT,
            "high": EmailPriority.HIGH,
            "normal": EmailPriority.NORMAL,
            "low": EmailPriority.LOW
        }
        return mapping.get(priority, EmailPriority.NORMAL)


# Event subscriber integration
async def handle_notification_event(event):
    """
    Event handler for MonitoringEventBus.
    
    Integrates with: modules/monitoring/event_bus.py
    """
    from modules.database import SessionLocal
    
    db = SessionLocal()
    try:
        service = NotificationService(db, event.ecosystem_id)
        
        # Map event types to notification types
        event_type_map = {
            MonitoringEventType.TASK_COMPLETED: "task_completed",
            MonitoringEventType.TASK_FAILED: "task_failed",
            MonitoringEventType.QUOTA_WARNING: "quota_warning",
            MonitoringEventType.QUOTA_EXCEEDED: "quota_exceeded",
            # Add more mappings
        }
        
        notification_type = event_type_map.get(event.event_type)
        if notification_type:
            await service.create_notification(
                user_id=event.data.get("user_id"),
                agent_id=event.agent_id,
                notification_type=notification_type,
                title=f"Event: {event.event_type.value}",
                message=str(event.data),
                data=event.data
            )
    finally:
        db.close()
```

### 2. Notification API Endpoints

**File**: `modules/api/notifications.py` (NEW)

```python
"""
Notification API endpoints.

Provides:
- GET /api/notifications - List notifications
- POST /api/notifications/{id}/read - Mark as read
- POST /api/notifications/read-all - Mark all as read
- DELETE /api/notifications/{id} - Archive notification
- GET /api/notifications/preferences - Get preferences
- PUT /api/notifications/preferences - Update preferences
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import List, Optional
from pydantic import BaseModel

from modules.database import get_db
from modules.models import Notification, NotificationPreference, User
from modules.api.auth import current_active_user
from modules.services.notification_service import NotificationService

router = APIRouter(prefix="/notifications", tags=["notifications"])


class NotificationResponse(BaseModel):
    id: int
    type: str
    category: str
    priority: str
    title: str
    message: str
    data: dict
    action_url: Optional[str]
    action_buttons: List[dict]
    is_read: bool
    created_at: str


@router.get("", response_model=List[NotificationResponse])
async def list_notifications(
    ecosystem_id: int = Query(..., description="Ecosystem ID"),
    unread_only: bool = Query(False),
    category: Optional[str] = None,
    limit: int = Query(50, le=100),
    offset: int = Query(0),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """List notifications for current user."""
    query = db.query(Notification).filter(
        Notification.user_id == user.id,
        Notification.ecosystem_id == ecosystem_id
    )
    
    if unread_only:
        query = query.filter(Notification.is_read == False)
    
    if category:
        query = query.filter(Notification.category == category)
    
    notifications = query.order_by(Notification.created_at.desc()).offset(offset).limit(limit).all()
    
    return [NotificationResponse(**n.to_dict()) for n in notifications]


@router.post("/{notification_id}/read")
async def mark_as_read(
    notification_id: int,
    ecosystem_id: int = Query(..., description="Ecosystem ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """Mark notification as read."""
    service = NotificationService(db, ecosystem_id)
    await service.mark_as_read(notification_id, user.id)
    return {"status": "read"}


@router.post("/read-all")
async def mark_all_as_read(
    ecosystem_id: int = Query(..., description="Ecosystem ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """Mark all notifications as read."""
    service = NotificationService(db, ecosystem_id)
    await service.mark_all_as_read(user.id, ecosystem_id)
    return {"status": "all_read"}


@router.get("/preferences")
async def get_preferences(
    ecosystem_id: int = Query(..., description="Ecosystem ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """Get notification preferences."""
    prefs = db.query(NotificationPreference).filter(
        NotificationPreference.user_id == user.id,
        NotificationPreference.ecosystem_id == ecosystem_id
    ).all()
    
    return {p.category: {
        "in_app_enabled": p.in_app_enabled,
        "email_enabled": p.email_enabled,
        "digest_mode": p.digest_mode
    } for p in prefs}


@router.put("/preferences")
async def update_preferences(
    ecosystem_id: int,
    category: str,
    preferences: dict,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """Update notification preferences."""
    pref = db.query(NotificationPreference).filter(
        NotificationPreference.user_id == user.id,
        NotificationPreference.ecosystem_id == ecosystem_id,
        NotificationPreference.category == category
    ).first()
    
    if not pref:
        pref = NotificationPreference(
            user_id=user.id,
            ecosystem_id=ecosystem_id,
            category=category
        )
        db.add(pref)
    
    for key, value in preferences.items():
        setattr(pref, key, value)
    
    db.commit()
    return {"status": "updated"}
```

**Registration**: Add to `runtime/api.py`:
```python
from modules.api.notifications import router as notifications_router
app.include_router(notifications_router)
```

### 3. WebSocket Notification Manager

**File**: `modules/api/notification_websocket.py` (NEW)

**Pattern**: Follow `modules/api/monitoring_websocket.py` structure

```python
"""
WebSocket endpoint for real-time notification delivery.

Endpoint: /ws/notifications
Query params:
  - ecosystem_id: int (required)
"""

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query
from typing import Dict
import json
import uuid
import logging
import jwt

from modules.database import SessionLocal
from modules.models import User, Notification
from modules.api.auth import SECRET

logger = logging.getLogger(__name__)
router = APIRouter()


class NotificationWebSocketManager:
    """Manages notification WebSocket connections."""
    
    def __init__(self):
        self.active_connections: Dict[str, WebSocket] = {}
    
    async def connect(self, websocket: WebSocket, connection_id: str):
        """Accept WebSocket connection."""
        await websocket.accept()
        self.active_connections[connection_id] = websocket
    
    async def disconnect(self, connection_id: str):
        """Remove WebSocket connection."""
        self.active_connections.pop(connection_id, None)
    
    async def send_to_user(self, user_id: int, notification: dict):
        """Send notification to all connections for user."""
        # Find connections for this user
        # Send notification to each
        pass


manager = NotificationWebSocketManager()


@router.websocket("/ws/notifications")
async def notification_websocket(
    websocket: WebSocket,
    ecosystem_id: int = Query(...)
):
    """
    WebSocket endpoint for real-time notifications.
    
    Authentication: JWT token from cookies or query params (same as monitoring_websocket.py)
    """
    connection_id = str(uuid.uuid4())
    
    try:
        # Authenticate user (same pattern as monitoring_websocket.py)
        db = SessionLocal()
        user = None
        try:
            token = websocket.cookies.get("access_token") or websocket.query_params.get("token")
            if token:
                payload = jwt.decode(token, SECRET, algorithms=["HS256"])
                user_id = payload.get("sub")
                if user_id:
                    user = db.query(User).filter(User.id == int(user_id)).first()
        except Exception as e:
            logger.warning(f"WebSocket auth failed: {e}")
        
        if not user:
            await websocket.send_json({"error": "Authentication required"})
            await websocket.close()
            return
        
        await manager.connect(websocket, connection_id)
        
        # Send initial connection confirmation
        await websocket.send_json({
            "type": "connected",
            "connection_id": connection_id,
            "user_id": user.id,
            "ecosystem_id": ecosystem_id
        })
        
        # Listen for messages
        while True:
            message = await websocket.receive_text()
            data = json.loads(message)
            
            if data.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
            
    except WebSocketDisconnect:
        logger.info(f"Notification WebSocket disconnected: {connection_id}")
        await manager.disconnect(connection_id)
    finally:
        db.close()
```

### 4. Integration with MonitoringEventBus

**File**: `modules/services/notification_service.py` (add to existing)

```python
# At module level, subscribe to event bus
from modules.monitoring.event_bus import event_bus, MonitoringEventType

async def setup_notification_event_subscribers():
    """Subscribe to MonitoringEventBus for automatic notifications."""
    await event_bus.subscribe(
        subscriber_id="notification_service",
        callback=handle_notification_event,
        filters={
            "event_types": [
                MonitoringEventType.TASK_COMPLETED,
                MonitoringEventType.TASK_FAILED,
                MonitoringEventType.QUOTA_WARNING,
                MonitoringEventType.QUOTA_EXCEEDED,
            ]
        }
    )
```

**Call in startup**: `runtime/api.py` or `runtime/bootstrap.py`

### 5. Integration with Agent Tools

**File**: `modules/tools/notification_tools.py` (UPDATE existing)

Update `send_notification()` to use `NotificationService`:

```python
from modules.services.notification_service import NotificationService

@tool
def send_notification(
    to_email: str,
    subject: str,
    message: str,
    # ... existing params
) -> str:
    """Send notification via NotificationService."""
    from modules.database import get_session
    
    with get_session() as db:
        # Determine ecosystem
        if agent_id and ecosystem_id is None:
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            if agent:
                ecosystem_id = agent.ecosystem_id
        
        if ecosystem_id is None:
            ecosystem_id = 1
        
        # Use NotificationService
        service = NotificationService(db, ecosystem_id)
        
        # Find user by email
        user = db.query(User).filter(User.email == to_email).first()
        if not user:
            return f"Error: User with email {to_email} not found"
        
        # Create notification
        notification = await service.create_notification(
            user_id=user.id,
            notification_type="agent_notification",
            title=subject,
            message=message,
            priority=priority,
            data={"agent_id": agent_id}
        )
        
        return f"Notification sent to {to_email}"
```

---

## Frontend Implementation

### 1. Notification Center Component

**File**: `frontend/src/components/NotificationCenter.tsx` (NEW)

**Pattern**: Follow `frontend/src/pages/MonitoringPage.tsx` WebSocket pattern

```typescript
/**
 * Notification Center Component
 * 
 * Features:
 * - Real-time notification delivery via WebSocket
 * - Unread count badge
 * - Mark as read / Mark all as read
 * - Notification list with filtering
 * - Action buttons for quick actions
 * 
 * Integration:
 * - WebSocket: /ws/notifications (modules/api/notification_websocket.py)
 * - API: /api/notifications (modules/api/notifications.py)
 */

import React, { useState, useEffect, useRef } from 'react';
import {
  IconButton,
  Badge,
  Popover,
  List,
  ListItem,
  Typography,
  Button,
  Box,
  Chip,
  Divider
} from '@mui/material';
import { Notifications as BellIcon } from '@mui/icons-material';
import { useEcosystem } from '../components/EcosystemProvider';
import { api } from '../api';

interface Notification {
  id: number;
  type: string;
  category: string;
  priority: string;
  title: string;
  message: string;
  data: any;
  action_url?: string;
  action_buttons?: Array<{ label: string; action: string }>;
  is_read: boolean;
  created_at: string;
}

export default function NotificationCenter() {
  const { id: ecosystemId } = useEcosystem();
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [anchorEl, setAnchorEl] = useState<HTMLElement | null>(null);
  const [connectionStatus, setConnectionStatus] = useState<'connecting' | 'connected' | 'disconnected'>('disconnected');
  
  const wsRef = useRef<WebSocket | null>(null);
  
  // Fetch initial notifications
  useEffect(() => {
    fetchNotifications();
  }, [ecosystemId]);
  
  // WebSocket connection (pattern from MonitoringPage.tsx)
  useEffect(() => {
    if (!ecosystemId) return;
    
    const connectWebSocket = () => {
      try {
        // Get auth token from cookies
        const token = document.cookie
          .split('; ')
          .find(row => row.startsWith('access_token='))
          ?.split('=')[1];
        
        const wsUrl = `ws://${window.location.host}/ws/notifications?ecosystem_id=${ecosystemId}&token=${token}`;
        const ws = new WebSocket(wsUrl);
        
        ws.onopen = () => {
          setConnectionStatus('connected');
          console.log('Notification WebSocket connected');
        };
        
        ws.onmessage = (event) => {
          const data = JSON.parse(event.data);
          
          if (data.type === 'notification') {
            // New notification received
            setNotifications(prev => [data.notification, ...prev]);
            setUnreadCount(prev => prev + 1);
            
            // Show browser notification
            if (Notification.permission === 'granted') {
              new window.Notification(data.notification.title, {
                body: data.notification.message,
                icon: '/logo.png'
              });
            }
          }
        };
        
        ws.onerror = (error) => {
          console.error('Notification WebSocket error:', error);
          setConnectionStatus('disconnected');
        };
        
        ws.onclose = () => {
          setConnectionStatus('disconnected');
          // Reconnect after 5 seconds
          setTimeout(connectWebSocket, 5000);
        };
        
        wsRef.current = ws;
      } catch (error) {
        console.error('Failed to connect notification WebSocket:', error);
        setConnectionStatus('disconnected');
      }
    };
    
    connectWebSocket();
    
    // Request browser notification permission
    if ('Notification' in window && Notification.permission === 'default') {
      Notification.requestPermission();
    }
    
    return () => {
      if (wsRef.current) {
        wsRef.current.close();
      }
    };
  }, [ecosystemId]);
  
  const fetchNotifications = async () => {
    try {
      const response = await api.get('/api/notifications', {
        params: {
          ecosystem_id: ecosystemId,
          limit: 50,
          unread_only: false
        }
      });
      
      setNotifications(response.data);
      setUnreadCount(response.data.filter((n: Notification) => !n.is_read).length);
    } catch (error) {
      console.error('Failed to fetch notifications:', error);
    }
  };
  
  const markAsRead = async (notificationId: number) => {
    try {
      await api.post(`/api/notifications/${notificationId}/read`, null, {
        params: { ecosystem_id: ecosystemId }
      });
      
      setNotifications(prev =>
        prev.map(n => n.id === notificationId ? { ...n, is_read: true } : n)
      );
      setUnreadCount(prev => Math.max(0, prev - 1));
    } catch (error) {
      console.error('Failed to mark notification as read:', error);
    }
  };
  
  const markAllAsRead = async () => {
    try {
      await api.post('/api/notifications/read-all', null, {
        params: { ecosystem_id: ecosystemId }
      });
      
      setNotifications(prev => prev.map(n => ({ ...n, is_read: true })));
      setUnreadCount(0);
    } catch (error) {
      console.error('Failed to mark all as read:', error);
    }
  };
  
  const handleAction = (actionUrl: string) => {
    if (actionUrl) {
      window.location.href = actionUrl;
    }
  };
  
  return (
    <>
      <IconButton onClick={(e) => setAnchorEl(e.currentTarget)}>
        <Badge badgeContent={unreadCount} color="error">
          <BellIcon />
        </Badge>
      </IconButton>
      
      <Popover
        open={Boolean(anchorEl)}
        anchorEl={anchorEl}
        onClose={() => setAnchorEl(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
        transformOrigin={{ vertical: 'top', horizontal: 'right' }}
        PaperProps={{ sx: { width: 400, maxHeight: 600 } }}
      >
        <Box sx={{ p: 2, borderBottom: 1, borderColor: 'divider' }}>
          <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <Typography variant="h6">Notifications</Typography>
            {unreadCount > 0 && (
              <Button size="small" onClick={markAllAsRead}>
                Mark all as read
              </Button>
            )}
          </Box>
        </Box>
        
        <List sx={{ maxHeight: 500, overflow: 'auto' }}>
          {notifications.length === 0 ? (
            <ListItem>
              <Typography color="text.secondary">No notifications</Typography>
            </ListItem>
          ) : (
            notifications.map(notification => (
              <NotificationItem
                key={notification.id}
                notification={notification}
                onRead={markAsRead}
                onAction={handleAction}
              />
            ))
          )}
        </List>
      </Popover>
    </>
  );
}

function NotificationItem({ notification, onRead, onAction }: {
  notification: Notification;
  onRead: (id: number) => void;
  onAction: (url: string) => void;
}) {
  return (
    <>
      <ListItem
        sx={{
          bgcolor: notification.is_read ? 'transparent' : 'action.hover',
          '&:hover': { bgcolor: 'action.selected' }
        }}
        onClick={() => !notification.is_read && onRead(notification.id)}
      >
        <Box sx={{ width: '100%' }}>
          <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
            <Typography variant="subtitle2">{notification.title}</Typography>
            <Chip label={notification.priority} size="small" />
          </Box>
          <Typography variant="body2" color="text.secondary">
            {notification.message}
          </Typography>
          {notification.action_buttons && notification.action_buttons.length > 0 && (
            <Box sx={{ mt: 1, display: 'flex', gap: 1 }}>
              {notification.action_buttons.map((button, idx) => (
                <Button
                  key={idx}
                  size="small"
                  onClick={() => onAction(notification.action_url || '')}
                >
                  {button.label}
                </Button>
              ))}
            </Box>
          )}
          <Typography variant="caption" color="text.secondary">
            {new Date(notification.created_at).toLocaleString()}
          </Typography>
        </Box>
      </ListItem>
      <Divider />
    </>
  );
}
```

**Integration**: Add to main layout (e.g., `frontend/src/components/layout/CollapsibleSidebar/Sidebar.tsx` or top navigation)

### 2. Notification Preferences UI

**File**: `frontend/src/components/settings/NotificationPreferencesTab.tsx` (NEW)

```typescript
/**
 * Notification Preferences Tab
 * 
 * Integrates with:
 * - GET /api/notifications/preferences
 * - PUT /api/notifications/preferences
 */

import React, { useState, useEffect } from 'react';
import {
  Box,
  Typography,
  Switch,
  FormControlLabel,
  Select,
  MenuItem,
  FormControl,
  InputLabel,
  Paper
} from '@mui/material';
import { useEcosystem } from '../EcosystemProvider';
import { api } from '../../api';

const CATEGORIES = [
  { value: 'system', label: 'System' },
  { value: 'agent', label: 'Agent' },
  { value: 'task', label: 'Task' },
  { value: 'workflow', label: 'Workflow' },
  { value: 'conversation', label: 'Conversation' },
  { value: 'content', label: 'Content' },
  { value: 'collaboration', label: 'Collaboration' }
];

export default function NotificationPreferencesTab() {
  const { id: ecosystemId } = useEcosystem();
  const [preferences, setPreferences] = useState<Record<string, any>>>({});
  const [loading, setLoading] = useState(true);
  
  useEffect(() => {
    fetchPreferences();
  }, [ecosystemId]);
  
  const fetchPreferences = async () => {
    try {
      const response = await api.get('/api/notifications/preferences', {
        params: { ecosystem_id: ecosystemId }
      });
      setPreferences(response.data);
    } catch (error) {
      console.error('Failed to fetch preferences:', error);
    } finally {
      setLoading(false);
    }
  };
  
  const updatePreference = async (category: string, key: string, value: any) => {
    try {
      const current = preferences[category] || {};
      await api.put('/api/notifications/preferences', {
        ...current,
        [key]: value
      }, {
        params: {
          ecosystem_id: ecosystemId,
          category
        }
      });
      
      setPreferences(prev => ({
        ...prev,
        [category]: { ...current, [key]: value }
      }));
    } catch (error) {
      console.error('Failed to update preference:', error);
    }
  };
  
  if (loading) return <Typography>Loading...</Typography>;
  
  return (
    <Box sx={{ p: 3 }}>
      <Typography variant="h6" gutterBottom>
        Notification Preferences
      </Typography>
      
      {CATEGORIES.map(category => {
        const prefs = preferences[category.value] || {
          in_app_enabled: true,
          email_enabled: true,
          digest_mode: 'immediate'
        };
        
        return (
          <Paper key={category.value} sx={{ p: 2, mb: 2 }}>
            <Typography variant="subtitle1" gutterBottom>
              {category.label}
            </Typography>
            
            <FormControlLabel
              control={
                <Switch
                  checked={prefs.in_app_enabled}
                  onChange={(e) => updatePreference(category.value, 'in_app_enabled', e.target.checked)}
                />
              }
              label="In-App Notifications"
            />
            
            <FormControlLabel
              control={
                <Switch
                  checked={prefs.email_enabled}
                  onChange={(e) => updatePreference(category.value, 'email_enabled', e.target.checked)}
                />
              }
              label="Email Notifications"
            />
            
            <FormControl sx={{ minWidth: 200, mt: 1 }}>
              <InputLabel>Digest Mode</InputLabel>
              <Select
                value={prefs.digest_mode || 'immediate'}
                onChange={(e) => updatePreference(category.value, 'digest_mode', e.target.value)}
              >
                <MenuItem value="immediate">Immediate</MenuItem>
                <MenuItem value="hourly">Hourly Digest</MenuItem>
                <MenuItem value="daily">Daily Digest</MenuItem>
              </Select>
            </FormControl>
          </Paper>
        );
      })}
    </Box>
  );
}
```

**Integration**: Add to Settings page (`frontend/src/components/settings/`)

---

## Integration Points

### 1. Task Completion Notifications

**File**: `modules/api/tasks.py` (UPDATE)

Add notification trigger when task completes:

```python
from modules.services.notification_service import NotificationService

# In task completion handler
async def complete_task(task_id: str, result: str, db: Session):
    task = db.query(ORMTask).filter(ORMTask.task_id == task_id).first()
    
    # ... existing completion logic ...
    
    # Trigger notification
    if task.created_by:
        service = NotificationService(db, task.ecosystem_id)
        await service.create_notification(
            user_id=task.created_by,
            notification_type="task_completed",
            title=f"Task Completed: {task.description}",
            message=f"Task {task.task_id} has been completed successfully.",
            data={"task_id": task.task_id, "result": result},
            action_url=f"/ecosystem/{ecosystem.slug}/tasks/{task.id}",
            priority="normal"
        )
```

### 2. Agent Escalation Notifications

**File**: `modules/conversations/graph_executor.py` (UPDATE)

Add notification when agent escalates:

```python
# In escalation handler
from modules.services.notification_service import NotificationService

async def handle_escalation(agent_id: int, escalation_target_user_id: int, ecosystem_id: int, db: Session):
    service = NotificationService(db, ecosystem_id)
    await service.create_notification(
        user_id=escalation_target_user_id,
        notification_type="agent_escalated",
        title="Agent Escalation",
        message=f"Agent {agent.name} has escalated an issue requiring your attention.",
        priority="high"
    )
```

### 3. Workflow Execution Notifications

**File**: `modules/api/workflows.py` (UPDATE)

Add notification triggers for workflow lifecycle events.

---

## Implementation Phases

### Phase 1: Database & Core Service (Week 1)

**Tasks**:
1. ✅ Create database models (`Notification`, `NotificationDelivery`, `NotificationPreference`, `NotificationTemplate`)
2. ✅ Create Alembic migration
3. ✅ Implement `NotificationService` core functionality
4. ✅ Basic email delivery integration (`EmailService`)
5. ✅ Unit tests for service layer

**Files**:
- `modules/models.py` - Add models
- `alembic/versions/XXXX_add_notification_system.py` - Migration
- `modules/services/notification_service.py` - NEW

### Phase 2: API & WebSocket (Week 1-2)

**Tasks**:
1. ✅ Create notification API endpoints (`modules/api/notifications.py`)
2. ✅ Create WebSocket manager (`modules/api/notification_websocket.py`)
3. ✅ Register routes in `runtime/api.py`
4. ✅ Integration tests for API

**Files**:
- `modules/api/notifications.py` - NEW
- `modules/api/notification_websocket.py` - NEW
- `runtime/api.py` - Register routers

### Phase 3: Frontend Components (Week 2)

**Tasks**:
1. ✅ Create `NotificationCenter` component
2. ✅ Add to main layout
3. ✅ Create `NotificationPreferencesTab`
4. ✅ Add to Settings page
5. ✅ E2E tests for UI

**Files**:
- `frontend/src/components/NotificationCenter.tsx` - NEW
- `frontend/src/components/settings/NotificationPreferencesTab.tsx` - NEW
- Layout integration

### Phase 4: Event Integration (Week 2-3)

**Tasks**:
1. ✅ Extend `MonitoringEventType` enum with notification events
2. ✅ Subscribe `NotificationService` to `MonitoringEventBus`
3. ✅ Integrate with task completion (`modules/api/tasks.py`)
4. ✅ Integrate with agent escalations (`modules/conversations/graph_executor.py`)
5. ✅ Integrate with workflow execution (`modules/api/workflows.py`)
6. ✅ Update agent notification tools (`modules/tools/notification_tools.py`)

**Files**:
- `modules/monitoring/event_bus.py` - Extend enum
- `modules/api/tasks.py` - Add notifications
- `modules/conversations/graph_executor.py` - Add notifications
- `modules/tools/notification_tools.py` - Update to use service

### Phase 5: Digest & Batching (Week 3)

**Tasks**:
1. ✅ Implement digest queue (hourly/daily)
2. ✅ Scheduled task for digest processing (`modules/scheduler/tasks.py`)
3. ✅ Email template rendering
4. ✅ Notification grouping

**Files**:
- `modules/scheduler/tasks.py` - Add digest task
- `modules/services/notification_service.py` - Digest logic

### Phase 6: Templates & Polish (Week 3)

**Tasks**:
1. ✅ Seed notification templates (`modules/seed_complete_database.py`)
2. ✅ Template rendering improvements
3. ✅ Notification analytics
4. ✅ Performance optimization

---

## Testing Strategy

### Unit Tests

**File**: `tests/unit/test_notification_service.py` (NEW)

```python
import pytest
from modules.services.notification_service import NotificationService
from modules.models import Notification, User

def test_create_notification(db_session, test_user, test_ecosystem):
    service = NotificationService(db_session, test_ecosystem.id)
    notification = await service.create_notification(
        user_id=test_user.id,
        notification_type="task_completed",
        title="Test",
        message="Test message"
    )
    assert notification.user_id == test_user.id
    assert notification.title == "Test"
```

### Integration Tests

**File**: `tests/integration/test_notification_api.py` (NEW)

```python
def test_list_notifications(client, auth_headers, test_user, test_ecosystem):
    response = client.get(
        f"/api/notifications?ecosystem_id={test_ecosystem.id}",
        headers=auth_headers
    )
    assert response.status_code == 200
    assert isinstance(response.json(), list)
```

### E2E Tests

Test notification delivery flow from event → database → WebSocket → frontend.

---

## Key Integration Files Reference

### Existing Infrastructure (Leverage)

1. **EmailService**: `modules/services/email_service.py`
   - Already ecosystem-scoped
   - Supports priority, tags, metadata
   - Daily limits, provider abstraction

2. **MonitoringEventBus**: `modules/monitoring/event_bus.py`
   - Event publishing infrastructure
   - Subscribe pattern
   - Filtering support

3. **WebSocket Infrastructure**: `modules/api/monitoring_websocket.py`
   - Authentication pattern (JWT)
   - Connection management
   - Multi-tenant scoping

4. **Agent Notification Tools**: `modules/tools/notification_tools.py`
   - Phase 1 implementation exists
   - Can be updated to use NotificationService

5. **User Model**: `modules/models.py`
   - `notification_preferences` JSON field exists
   - Can migrate to `NotificationPreference` table

### New Files to Create

1. `modules/models.py` - Add Notification models
2. `modules/services/notification_service.py` - Core service
3. `modules/api/notifications.py` - REST API
4. `modules/api/notification_websocket.py` - WebSocket endpoint
5. `frontend/src/components/NotificationCenter.tsx` - UI component
6. `frontend/src/components/settings/NotificationPreferencesTab.tsx` - Preferences UI
7. `alembic/versions/XXXX_add_notification_system.py` - Database migration

---

## Next Steps

1. **Review this document** - Ensure alignment with architecture
2. **Create database migration** - Start with Phase 1
3. **Implement core service** - NotificationService with email delivery
4. **Add API endpoints** - REST API for CRUD operations
5. **Build frontend** - NotificationCenter component
6. **Integrate events** - Connect to MonitoringEventBus
7. **Test thoroughly** - Unit, integration, E2E tests

---

**Status**: Ready for implementation. All integration points documented and tied to existing code.
