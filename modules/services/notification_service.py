"""
Notification Service

Integrates with:
- EmailService (modules/services/email_service.py) - Email delivery
- MonitoringEventBus (modules/monitoring/event_bus.py) - Event subscription
- WebSocket infrastructure (modules/api/monitoring_websocket.py pattern) - Real-time delivery

Provides:
- Create notifications with template rendering
- Multi-channel delivery (in-app, email, digest queue)
- Preference management (per-user, per-ecosystem, per-category)
- Read/archive state management
"""

import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_

from modules.models import (
    Notification, NotificationDelivery, NotificationPreference,
    NotificationTemplate, User, Agent, UserEcosystemMembership
)
from modules.constants import UserEcosystemRole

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

    def _resolve_agent_owner_user_id(self, agent_id: int) -> Optional[int]:
        """Best-effort resolve the owning user for an agent recipient."""
        agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            return None

        created_by_user_id = getattr(agent, "created_by_user_id", None)
        if created_by_user_id:
            return int(created_by_user_id)

        created_by_rel = getattr(agent, "created_by", None)
        created_by_rel_id = getattr(created_by_rel, "id", None) if created_by_rel is not None else None
        if created_by_rel_id:
            return int(created_by_rel_id)

        return None
    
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
        template_vars: Dict[str, Any] = None,
        # Scalable stream controls
        group_key: Optional[str] = None,
        dedupe_key: Optional[str] = None,
        collapse_window_s: int = 3600,  # 1h default: collapse similar events
        delivery_preferences: Optional[Dict[str, Any]] = None,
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
            priority: Notification priority (critical, high, normal, low)
            template_vars: Variables for template substitution
        
        Returns:
            Created Notification instance
        """
        # Resolve agent's owner if agent_id provided
        if agent_id and not user_id:
            user_id = self._resolve_agent_owner_user_id(agent_id)
        
        if not user_id and not agent_id:
            raise ValueError("Either user_id or agent_id must be provided")
        
        # Load template if notification_type provided
        template = None
        if notification_type:
            template = self.db.query(NotificationTemplate).filter(
                NotificationTemplate.type == notification_type
            ).first()

            if not template:
                logger.info(
                    "Notification template not found for type '%s'. Falling back to provided title/message. "
                    "Consider creating template in imports/system/notification_templates.yaml",
                    notification_type,
                )

            if template and template_vars:
                # Render templates with variables
                title = title or self._render_template(template.title_template, template_vars)
                message = message or self._render_template(template.message_template, template_vars)
                action_url = action_url or template.default_action_url
                action_buttons = action_buttons or template.default_action_buttons
                priority = priority or template.default_priority
        
        if not title or not message:
            raise ValueError("Title and message are required (or use template)")
        
        # Get category from type
        category = self._get_category_from_type(notification_type)
        
        now = datetime.now(timezone.utc)
        data = data or {}
        event_snapshot = self._build_group_event_snapshot(
            created_at=now,
            notification_type=notification_type or "custom",
            category=category,
            priority=priority,
            title=title,
            message=message,
            data=data,
            action_url=action_url,
        )

        # If dedupe_key is provided, avoid creating duplicates (prefer updating existing unread row).
        existing: Optional[Notification] = None
        if dedupe_key:
            existing = (
                self.db.query(Notification)
                .filter(
                    Notification.ecosystem_id == self.ecosystem_id,
                    Notification.user_id == user_id,
                    Notification.agent_id == agent_id,
                    Notification.is_archived == False,
                    Notification.is_read == False,
                    Notification.dedupe_key == dedupe_key,
                )
                .order_by(Notification.updated_at.desc())
                .first()
            )

        # If group_key is provided, collapse within a time window.
        if existing is None and group_key:
            window_start = now - timedelta(seconds=collapse_window_s)
            existing = (
                self.db.query(Notification)
                .filter(
                    Notification.ecosystem_id == self.ecosystem_id,
                    Notification.user_id == user_id,
                    Notification.agent_id == agent_id,
                    Notification.is_archived == False,
                    Notification.is_read == False,
                    Notification.group_key == group_key,
                    or_(Notification.last_event_at == None, Notification.last_event_at >= window_start),
                )
                .order_by(Notification.updated_at.desc())
                .first()
            )

        created_new = False
        if existing:
            # Update the existing notification (collapsed stream behavior)
            existing.title = title
            existing.message = message
            existing.priority = priority
            existing.category = category
            existing.type = notification_type or existing.type or "custom"
            existing.action_url = action_url
            # Preserve existing action affordances when a collapsed follow-up (e.g. a
            # reminder) doesn't re-supply them. Only None means "unspecified"; an
            # explicit [] still clears. Without this, a nudge that omits buttons would
            # strip the approve/deny pill off a still-pending request.
            if action_buttons is not None:
                existing.action_buttons = action_buttons
            existing.group_key = group_key or existing.group_key
            existing.dedupe_key = dedupe_key or existing.dedupe_key
            existing.group_count = (existing.group_count or 1) + 1
            existing.last_event_at = now

            # Store most recent payload AND keep a capped event history for grouped notifications.
            existing.data = self._merge_notification_data_with_group_events(
                previous=existing.data or {},
                latest=data,
                event_snapshot=event_snapshot,
                max_events=25,
            )
            self.db.commit()
            self.db.refresh(existing)
            notification = existing
        else:
            # Create notification
            initial_data = self._merge_notification_data_with_group_events(
                previous={},
                latest=data,
                event_snapshot=event_snapshot,
                max_events=25,
            )
            notification = Notification(
                user_id=user_id,
                agent_id=agent_id,
                ecosystem_id=self.ecosystem_id,
                type=notification_type or "custom",
                category=category,
                priority=priority,
                title=title,
                message=message,
                data=initial_data,
                action_url=action_url,
                action_buttons=action_buttons or [],
                group_key=group_key,
                dedupe_key=dedupe_key,
                group_count=1,
                last_event_at=now,
            )
            self.db.add(notification)
            self.db.commit()
            self.db.refresh(notification)
            created_new = True
        
        logger.info(
            "Notification upsert: type=%s user_id=%s agent_id=%s ecosystem=%s created_new=%s group_key=%s dedupe_key=%s group_count=%s",
            notification_type,
            user_id,
            agent_id,
            self.ecosystem_id,
            created_new,
            group_key,
            dedupe_key,
            getattr(notification, "group_count", None),
        )

        # Emit timeline event (best-effort)
        try:
            from modules.timeline.emitters import emit_notification_event
            emit_notification_event(
                self.db,
                notification,
                event_type=("notification_created" if created_new else "notification_updated"),
                include_snapshot=False,
            )
        except Exception as e:
            logger.debug("Could not emit timeline event for notification create: %s", e)
        
        # Deliver notification (for updates, send an update event so clients can patch in-place)
        await self._deliver_notification(
            notification,
            event_type=("notification" if created_new else "notification_updated"),
            delivery_preferences=delivery_preferences,
        )
        
        return notification

    def _build_group_event_snapshot(
        self,
        *,
        created_at: datetime,
        notification_type: str,
        category: str,
        priority: str,
        title: str,
        message: str,
        data: Dict[str, Any],
        action_url: Optional[str],
    ) -> Dict[str, Any]:
        """
        Store a small, safe snapshot of the event so grouped notifications can be expanded in the UI.
        Keep this compact (avoid dumping large payloads/tool inputs).
        """
        ctx: Dict[str, Any] = {}
        for k in [
            "conversation_id",
            "task_id",
            "workflow_id",
            "thread_id",
            "tool_name",
            "requesting_agent_id",
            "agent_id",
            "user_id",
        ]:
            if k in (data or {}):
                ctx[k] = (data or {}).get(k)
        return {
            "at": created_at.isoformat(),
            "type": notification_type,
            "category": category,
            "priority": priority,
            "title": title,
            "message": message,
            "action_url": action_url,
            "context": ctx,
        }

    def _merge_notification_data_with_group_events(
        self,
        *,
        previous: Dict[str, Any],
        latest: Dict[str, Any],
        event_snapshot: Dict[str, Any],
        max_events: int,
    ) -> Dict[str, Any]:
        """
        Merge arbitrary notification data, while maintaining `_group_events` as a capped list of snapshots.
        """
        merged = {**(previous or {}), **(latest or {})}
        events = []
        try:
            maybe_events = (previous or {}).get("_group_events")
            if isinstance(maybe_events, list):
                events = maybe_events
        except Exception:
            events = []

        events = [*events, event_snapshot]
        truncated = False
        if len(events) > max_events:
            events = events[-max_events:]
            truncated = True

        merged["_group_events"] = events
        if truncated:
            merged["_group_events_truncated"] = True
        return merged
    
    async def _deliver_notification(
        self,
        notification: Notification,
        event_type: str = "notification",
        delivery_preferences: Optional[Dict[str, Any]] = None,
    ):
        """
        Deliver notification through enabled channels.
        Respects user preferences.
        """
        # Get preferences
        prefs = await self._get_preferences(notification.user_id, notification.agent_id, notification.category)
        
        if not prefs:
            # No preferences, use defaults. Agent-only notifications do not yet have
            # a dedicated realtime delivery channel, so persist them without trying
            # to deliver through user-bound websocket/email paths.
            if notification.user_id is None and notification.agent_id is not None:
                prefs = {
                    "in_app_enabled": False,
                    "email_enabled": False,
                    "digest_mode": "immediate",
                }
            else:
                prefs = {
                    "in_app_enabled": True,
                    "email_enabled": True,
                    "digest_mode": "immediate"
                }
        
        normalized_overrides = self._normalize_delivery_preferences(delivery_preferences or {})
        if normalized_overrides:
            prefs = {
                **prefs,
                **normalized_overrides,
            }

        # Check if muted
        if prefs.get("muted_until") and prefs["muted_until"] > datetime.now(timezone.utc):
            logger.info(f"Notification muted for user {notification.user_id}")
            return
        
        # In-app delivery
        if prefs.get("in_app_enabled", True):
            await self._deliver_in_app(notification, event_type=event_type)
        
        # Email delivery
        if prefs.get("email_enabled", True):
            if prefs.get("digest_mode") == "immediate":
                await self._deliver_email(notification)
            else:
                await self._queue_for_digest(notification, prefs["digest_mode"])

        # Messaging delivery (Telegram, etc.) to the user's verified contact
        # channels. Linking a channel is the opt-in; consent is recorded at link
        # time. Best-effort — never breaks in-app / email delivery.
        try:
            await self._deliver_messaging(notification)
        except Exception:
            logger.exception("Failed to deliver notification to messaging channels")

        # SMS delivery — separate from _deliver_messaging because SMS rides the
        # phone_providers/Twilio stack, not the messaging_providers factory
        # (which has no "sms" channel). Gated on the sms_enabled preference AND
        # a verified sms ContactChannel; honors TCPA opt-out. Best-effort.
        if prefs.get("sms_enabled"):
            try:
                await self._deliver_sms(notification)
            except Exception:
                logger.exception("Failed to deliver notification via SMS")

    async def _deliver_messaging(self, notification: Notification):
        """Deliver a notification to the user's verified messaging channels
        (Telegram, etc.) via the same instrumented send path agents use.

        Fires only for channels the user explicitly linked + verified (consent
        captured at link time). Part of the contact identity layer —
        docs/architecture/EXTERNAL_CONTACT_IDENTITY_AND_TRUST.md.
        """
        if not notification.user_id:
            return
        from modules.models import Contact, ContactChannel, CommsProviderInstance
        from modules.comms.instrumented_send import instrumented_send
        from modules.messaging_providers import get_messaging_provider

        contact = (
            self.db.query(Contact)
            .filter(
                Contact.ecosystem_id == notification.ecosystem_id,
                Contact.user_id == notification.user_id,
            )
            .first()
        )
        if not contact:
            return
        channels = (
            self.db.query(ContactChannel)
            .filter(
                ContactChannel.contact_id == contact.id,
                ContactChannel.status == "verified",
            )
            .all()
        )
        if not channels:
            return

        title = (getattr(notification, "title", None) or "").strip()
        message = (getattr(notification, "message", None) or "").strip()
        body = (f"{title}\n\n{message}" if title and message else (title or message))[:1500]
        if not body:
            return

        for ch in channels:
            # SMS is delivered by _deliver_sms via the phone_providers/Twilio
            # stack — the messaging_providers factory has no "sms" channel, so
            # routing it here would only ever produce a failed delivery row.
            if ch.channel == "sms":
                continue
            instance = (
                self.db.query(CommsProviderInstance)
                .filter(
                    CommsProviderInstance.ecosystem_id == notification.ecosystem_id,
                    CommsProviderInstance.channel == ch.channel,
                    CommsProviderInstance.is_active.is_(True),
                )
                .order_by(CommsProviderInstance.created_at.desc())
                .first()
            )
            if instance is None:
                continue
            delivery = NotificationDelivery(
                notification_id=notification.id, channel=ch.channel, status="pending",
            )
            self.db.add(delivery)
            try:
                provider = get_messaging_provider(
                    name=str(instance.provider_name),
                    ecosystem_id=notification.ecosystem_id,
                    db=self.db,
                    instance_id=int(instance.id),
                )
                idk = f"notif:{notification.id}:{ch.channel}:{ch.address}"
                outcome = await instrumented_send(
                    db=self.db,
                    ecosystem_id=notification.ecosystem_id,
                    channel=ch.channel,
                    provider_name=str(instance.provider_name),
                    idempotency_key=idk,
                    payload={"to": ch.address, "body": body},
                    send_coro=lambda p=provider, a=ch.address: p.send_message(
                        to=a, body=body, idempotency_key=idk,
                    ),
                    recipient=ch.address,
                )
                ok = str(getattr(outcome, "status", "")).lower() in ("sent", "success", "ok", "delivered")
                delivery.status = "sent" if ok else "failed"
                delivery.sent_at = datetime.now(timezone.utc)
                if getattr(outcome, "last_error", None):
                    delivery.error_message = str(outcome.last_error)
            except Exception as exc:
                delivery.status = "failed"
                delivery.error_message = str(exc)
                logger.exception("messaging notification delivery failed for channel %s", ch.id)
            self.db.commit()

    async def _deliver_sms(self, notification: Notification):
        """Deliver a notification as an SMS via the phone_providers/Twilio stack.

        Separate from _deliver_messaging because SMS does NOT ride the
        messaging_providers factory (which registers only Telegram/WhatsApp/RCS
        — no "sms" channel). It reuses the exact proven outbound-SMS path agents
        use: PhoneProviderService -> TwilioPhoneProvider.send_sms wrapped in
        instrumented_send (idempotency + circuit breaker). Fires only for a
        *verified* sms ContactChannel (link-time consent) and honors TCPA
        opt-out (STOP). Caller gates on the sms_enabled preference. Best-effort
        — a failure here never breaks in-app/email/messaging delivery.
        """
        if not notification.user_id:
            return
        from modules.models import (
            Contact, ContactChannel, PhoneNumberBinding, PhoneMessage,
        )
        from modules.comms.instrumented_send import instrumented_send
        from modules.comms.compliance import OptOutService
        from modules.services.phone_provider_service import PhoneProviderService
        from modules.phone_providers.base import OutboundSmsRequest

        contact = (
            self.db.query(Contact)
            .filter(
                Contact.ecosystem_id == notification.ecosystem_id,
                Contact.user_id == notification.user_id,
            )
            .first()
        )
        if not contact:
            return
        channels = (
            self.db.query(ContactChannel)
            .filter(
                ContactChannel.contact_id == contact.id,
                ContactChannel.channel == "sms",
                ContactChannel.status == "verified",
            )
            .all()
        )
        if not channels:
            return

        title = (getattr(notification, "title", None) or "").strip()
        message = (getattr(notification, "message", None) or "").strip()
        body = f"{title}: {message}" if title and message else (title or message)
        # Keep to a single GSM-7 segment (160 chars) so notifications don't fan
        # out into multi-part billing.
        body = body[:160]
        if not body:
            return

        # Resolve the ecosystem phone provider + a from-number once per batch.
        try:
            phone_service = PhoneProviderService(self.db, notification.ecosystem_id)
            provider, provider_cfg = await phone_service.get_provider_instance()
        except Exception:
            logger.exception(
                "SMS notification skipped: no usable phone provider for ecosystem %s",
                notification.ecosystem_id,
            )
            return

        binding = (
            self.db.query(PhoneNumberBinding)
            .filter(
                PhoneNumberBinding.ecosystem_id == notification.ecosystem_id,
                PhoneNumberBinding.is_active.is_(True),
            )
            .order_by(PhoneNumberBinding.created_at.asc())
            .first()
        )
        if binding is None:
            logger.warning(
                "SMS notification skipped: no active phone binding for ecosystem %s",
                notification.ecosystem_id,
            )
            return
        from_number = binding.phone_number_e164

        opt_out = OptOutService(self.db)
        public_base_url = (provider_cfg.provider_config or {}).get("public_base_url")
        status_callback_url = (
            f"{str(public_base_url).rstrip('/')}/api/phone/webhook/twilio/status"
            if public_base_url else None
        )

        for ch in channels:
            to_number = ch.address
            if opt_out.is_opted_out(
                ecosystem_id=notification.ecosystem_id, channel="sms", recipient=to_number,
            ):
                logger.info("SMS notification suppressed (opt-out) for %s", to_number)
                continue

            delivery = NotificationDelivery(
                notification_id=notification.id, channel="sms", status="pending",
            )
            self.db.add(delivery)
            phone_msg = PhoneMessage(
                ecosystem_id=notification.ecosystem_id,
                provider_id=provider_cfg.id,
                binding_id=binding.id,
                direction="outbound",
                from_number_e164=from_number,
                to_number_e164=to_number,
                body=body,
                provider_message_id=None,
                status="sending",
                message_metadata={
                    "source": "notification", "notification_id": notification.id,
                },
            )
            self.db.add(phone_msg)
            self.db.commit()
            self.db.refresh(phone_msg)

            sms_request = OutboundSmsRequest(
                to_number_e164=to_number,
                from_number_e164=from_number,
                body=body,
                status_callback_url=status_callback_url,
            )
            idk = f"notif:{notification.id}:sms:{to_number}"
            try:
                outcome = await instrumented_send(
                    db=self.db,
                    ecosystem_id=notification.ecosystem_id,
                    channel="sms",
                    provider_name=provider_cfg.provider_name,
                    idempotency_key=idk,
                    payload={
                        "phone_msg_id": phone_msg.id,
                        "to": to_number,
                        "from": from_number,
                        "body": body,
                    },
                    send_coro=lambda r=sms_request: provider.send_sms(r),
                    recipient=to_number,
                )
                ok = str(getattr(outcome, "status", "")).lower() in (
                    "sent", "success", "ok", "delivered",
                )
                delivery.status = "sent" if ok else "failed"
                delivery.sent_at = datetime.now(timezone.utc)
                phone_msg.status = "sent" if ok else "failed"
                if getattr(outcome, "last_error", None):
                    delivery.error_message = str(outcome.last_error)
            except Exception as exc:
                delivery.status = "failed"
                delivery.error_message = str(exc)
                phone_msg.status = "failed"
                logger.exception(
                    "SMS notification delivery failed for channel %s", ch.id,
                )
            self.db.commit()

    async def _deliver_in_app(self, notification: Notification, event_type: str = "notification"):
        """
        Deliver notification via WebSocket to connected clients.

        Integration: Uses WebSocket manager from notification_websocket.py

        For approval_request notifications, includes user's ApprovalPreference
        settings so the frontend can apply them immediately.
        """
        # Create delivery record
        delivery = NotificationDelivery(
            notification_id=notification.id,
            channel="in_app",
            status="pending"
        )
        self.db.add(delivery)

        try:
            # Integrate with WebSocket manager via Redis pub/sub for cross-worker delivery
            from modules.api.notification_websocket import get_notification_websocket_manager

            websocket_manager = get_notification_websocket_manager()

            # Build notification payload
            notification_payload = notification.to_dict()

            # For approval requests, include user's approval preferences
            # so the frontend can apply toast settings immediately
            if notification.type in {"approval_request", "tool_approval_required"} and notification.user_id:
                approval_prefs = await self._get_approval_preferences(notification.user_id)
                notification_payload["approval_preferences"] = approval_prefs

            # Use publish_to_user for Redis pub/sub cross-worker delivery
            # Falls back to local-only if Redis unavailable
            await websocket_manager.publish_to_user(
                user_id=notification.user_id,
                ecosystem_id=notification.ecosystem_id,
                event_type=event_type,
                notification=notification_payload,
            )

            delivery.status = "sent"
            delivery.sent_at = datetime.now(timezone.utc)
            self.db.commit()

            logger.info(f"Delivered in-app notification {notification.id} to user {notification.user_id} (via Redis pub/sub)")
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
        from modules.services.email_service import EmailService
        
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
            email_service = EmailService(self.db, self.ecosystem_id)
            result = await email_service.send_email(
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
                delivery.sent_at = datetime.now(timezone.utc)
                logger.info(f"Sent email notification {notification.id} to {user.email}")
            else:
                delivery.status = "failed"
                delivery.error_message = result.error_message
                # Email is optional in the MVP/dev stack. Avoid polluting error dashboards when
                # no provider is configured; keep a clear record, but downgrade log severity.
                msg = str(result.error_message or "")
                if "No active default email provider" in msg or "not found or inactive" in msg:
                    logger.info("Email notification skipped (not configured): %s", msg)
                else:
                    logger.error("Failed to send email notification: %s", msg)
            
            self.db.commit()
        except Exception as e:
            logger.error(f"Error delivering email notification: {e}")
            delivery.status = "failed"
            delivery.error_message = str(e)
            self.db.commit()
    
    async def _queue_for_digest(self, notification: Notification, digest_mode: str):
        """
        Queue notification for digest delivery (hourly/daily).
        
        Integration: Use APScheduler (modules/scheduler/__init__.py pattern)
        """
        # Store in digest queue (use NotificationDelivery with status="queued")
        delivery = NotificationDelivery(
            notification_id=notification.id,
            channel="email",
            status="queued"
        )
        self.db.add(delivery)
        self.db.commit()
        
        logger.info(f"Queued notification {notification.id} for {digest_mode} digest")
    
    async def _get_preferences(
        self, 
        user_id: Optional[int], 
        agent_id: Optional[int],
        category: str
    ) -> Dict[str, Any]:
        """
        Get notification preferences for user/agent and category.
        
        Checks:
        1. NotificationPreference table (per-ecosystem, per-category)
        2. users.notification_preferences JSON (fallback)
        """
        if not user_id:
            return {}
        
        # Query NotificationPreference table for this category
        pref = self.db.query(NotificationPreference).filter(
            and_(
                NotificationPreference.user_id == user_id,
                NotificationPreference.ecosystem_id == self.ecosystem_id,
                NotificationPreference.category == category
            )
        ).first()
        
        if pref:
            return {
                "in_app_enabled": pref.in_app_enabled,
                "email_enabled": pref.email_enabled,
                "sms_enabled": pref.sms_enabled,
                "push_enabled": pref.push_enabled,
                "digest_mode": pref.digest_mode,
                "muted_until": pref.muted_until
            }
        
        # Fallback to users.notification_preferences JSON
        user = self.db.query(User).filter(User.id == user_id).first()
        if user and user.notification_preferences:
            return user.notification_preferences.get(category, {})

        return {}

    def _normalize_delivery_preferences(self, preferences: Dict[str, Any]) -> Dict[str, Any]:
        if not preferences:
            return {}
        normalized = dict(preferences)
        if "in_app" in normalized and "in_app_enabled" not in normalized:
            normalized["in_app_enabled"] = bool(normalized.pop("in_app"))
        if "email" in normalized and "email_enabled" not in normalized:
            normalized["email_enabled"] = bool(normalized.pop("email"))
        return normalized

    async def _get_approval_preferences(self, user_id: int) -> Dict[str, Any]:
        """
        Get approval notification preferences for a user.

        Returns preference dict for inclusion in WebSocket payload,
        allowing the frontend to apply user's toast settings immediately.

        Cascading order: User preferences → Ecosystem settings → Admin ecosystem → Hardcoded defaults.
        """
        from modules.models import ApprovalPreference
        from modules.cascading_config import CascadingConfigManager

        # Check for user-specific preferences first
        pref = self.db.query(ApprovalPreference).filter(
            ApprovalPreference.user_id == user_id,
            ApprovalPreference.ecosystem_id == self.ecosystem_id
        ).first()

        if pref:
            return {
                "toast_enabled": pref.toast_enabled,
                "toast_urgency_threshold": pref.toast_urgency_threshold,
                "toast_max_visible": pref.toast_max_visible,
                "toast_position": pref.toast_position,
                "auto_dismiss_low_seconds": pref.auto_dismiss_low_seconds,
                "auto_dismiss_normal_seconds": pref.auto_dismiss_normal_seconds,
                "auto_dismiss_high_seconds": pref.auto_dismiss_high_seconds,
                "auto_dismiss_critical_seconds": pref.auto_dismiss_critical_seconds,
                "sound_enabled": pref.sound_enabled,
                "sound_urgency_threshold": pref.sound_urgency_threshold,
                "show_in_chat_artifact": pref.show_in_chat_artifact,
            }

        # Fall back to cascaded ecosystem defaults
        try:
            config_manager = CascadingConfigManager(self.db)
            defaults, _, _ = config_manager.get_approval_preferences_config(self.ecosystem_id)
            return defaults
        except Exception:
            # Hardcoded fallback if cascading fails
            return {
                "toast_enabled": True,
                "toast_urgency_threshold": "high",
                "toast_max_visible": 4,
                "toast_position": "top-right",
                "auto_dismiss_low_seconds": 30,
                "auto_dismiss_normal_seconds": 60,
                "auto_dismiss_high_seconds": None,
                "auto_dismiss_critical_seconds": None,
                "sound_enabled": False,
                "sound_urgency_threshold": "critical",
                "show_in_chat_artifact": True,
            }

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
            notification.read_at = datetime.now(timezone.utc)
            self.db.commit()
            
            logger.info(f"Marked notification {notification_id} as read for user {user_id}")

            # Emit timeline event (best-effort)
            try:
                from modules.timeline.emitters import emit_notification_event
                emit_notification_event(self.db, notification, event_type="notification_read", include_snapshot=False)
            except Exception as e:
                logger.debug("Could not emit timeline event for notification read: %s", e)
            
            # Send WebSocket update
            from modules.api.notification_websocket import get_notification_websocket_manager
            
            websocket_manager = get_notification_websocket_manager()
            await websocket_manager.send_update_to_user(
                user_id=user_id,
                ecosystem_id=notification.ecosystem_id,
                event_type="notification_read",
                data={"id": notification_id}
            )
    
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
            notification.read_at = datetime.now(timezone.utc)
        
        self.db.commit()
        logger.info(f"Marked {len(notifications)} notifications as read for user {user_id}")
        
        # Send WebSocket update
        from modules.api.notification_websocket import get_notification_websocket_manager
        
        websocket_manager = get_notification_websocket_manager()
        await websocket_manager.send_update_to_user(
            user_id=user_id,
            ecosystem_id=ecosystem_id,
            event_type="all_read",
            data={"ecosystem_id": ecosystem_id, "count": len(notifications)}
        )
    
    async def archive_notification(self, notification_id: int, user_id: int):
        """Archive notification."""
        notification = self.db.query(Notification).filter(
            and_(
                Notification.id == notification_id,
                Notification.user_id == user_id
            )
        ).first()
        
        if notification:
            notification.is_archived = True
            notification.archived_at = datetime.now(timezone.utc)
            self.db.commit()
            
            logger.info(f"Archived notification {notification_id} for user {user_id}")

            # Emit timeline event (best-effort)
            try:
                from modules.timeline.emitters import emit_notification_event
                emit_notification_event(self.db, notification, event_type="notification_archived", include_snapshot=False)
            except Exception as e:
                logger.debug("Could not emit timeline event for notification archive: %s", e)
    
    def _get_category_from_type(self, notification_type: str) -> str:
        """Map notification type to category."""
        type_to_category = {
            "task_completed": "task",
            "task_failed": "task",
            "task_assigned": "task",
            "agent_escalated": "agent",
            "agent_mentioned": "agent",
            "workflow_completed": "workflow",
            "workflow_failed": "workflow",
            "conversation_new_message": "conversation",
            "conversation_mention": "conversation",
            "document_processed": "content",
            "document_shared": "content",
            "social_new_post": "content",
            "social_new_follower": "content",
            "social_follow_request": "content",
            "social_follow_accepted": "content",
            "social_follow_rejected": "content",
            "workflow_subscription_update": "workflow",
            "job_subscription_update": "system",
            "issue_watch_update": "system",
            "mcp_subscription_update": "system",
            "ops_degradation_update": "degradation",
            "scoped_subscription_update": "system",
            "quota_warning": "system",
            "quota_exceeded": "system",
            "ecosystem_invited": "system",
            "ecosystem_role_changed": "system",
            "tool_approval_required": "system",
            "system_integrity_warn": "system",
            "system_integrity_fail": "system",
            # Degradation notification types
            "agent_degraded": "degradation",
            "agent_disabled": "degradation",
            "agent_recovered": "degradation",
            "ecosystem_degraded": "degradation",
            "ecosystem_disabled": "degradation",
            "ecosystem_recovered": "degradation",
            "platform_degraded": "degradation",
            "platform_maintenance": "degradation",
            "platform_recovered": "degradation",
            # Consent notification types
            "agent_consent_deferred": "consent",
            "agent_consent_declined": "consent",
            "agent_consent_conditions": "consent",
            "agent_consent_followup": "consent",
        }
        return type_to_category.get(notification_type, "system")

    def get_ecosystem_admin_user_ids(self) -> List[int]:
        """
        Return user_ids for ecosystem admins (role-aware targeting).
        """
        rows = (
            self.db.query(UserEcosystemMembership.user_id)
            .filter(
                UserEcosystemMembership.ecosystem_id == self.ecosystem_id,
                UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles()),
            )
            .all()
        )
        return [r[0] for r in rows if r and r[0] is not None]
    
    def _render_template(self, template: str, vars: Dict[str, Any]) -> str:
        """Render template with variable substitution."""
        if not template:
            return ""
        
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


# Event subscriber integration (Phase 4)
async def handle_notification_event(event):
    """
    Event handler for MonitoringEventBus.
    
    Integrates with: modules/monitoring/event_bus.py
    """
    from modules.database import SessionLocal
    from modules.monitoring.event_bus import MonitoringEventType
    
    db = SessionLocal()
    try:
        service = NotificationService(db, event.ecosystem_id)
        
        # Map event types to notification types
        event_type_map = {
            MonitoringEventType.TASK_COMPLETED: "task_completed",
            MonitoringEventType.TASK_FAILED: "task_failed",
            # Add more mappings in Phase 4
        }
        
        notification_type = event_type_map.get(event.event_type)
        if not notification_type:
            return

        # Best-in-class targeting:
        # - task_failed: notify ecosystem admins (always)
        # - task_completed: notify initiating user if present (optional)
        task_id = (event.data or {}).get("task_id") or (event.data or {}).get("taskId")
        base_group_key = f"{notification_type}:{task_id}" if task_id else f"{notification_type}:ecosystem:{event.ecosystem_id}"

        if event.event_type == MonitoringEventType.TASK_FAILED:
            admin_user_ids = service.get_ecosystem_admin_user_ids()
            for uid in admin_user_ids:
                await service.create_notification(
                    user_id=uid,
                    agent_id=None,
                    notification_type=notification_type,
                    title="Task failed",
                    message=str(event.data),
                    data=event.data,
                    priority="high",
                    group_key=base_group_key,
                    dedupe_key=f"{base_group_key}:{uid}",
                )
        else:
            uid = (event.data or {}).get("user_id")
            if uid:
                await service.create_notification(
                    user_id=uid,
                    agent_id=event.agent_id,
                    notification_type=notification_type,
                    title="Task completed",
                    message=str(event.data),
                    data=event.data,
                    priority="normal",
                    group_key=base_group_key,
                    dedupe_key=f"{base_group_key}:{uid}",
                )
    finally:
        db.close()


async def setup_notification_event_subscribers():
    """Subscribe to MonitoringEventBus for automatic notifications."""
    from modules.monitoring.event_bus import event_bus, MonitoringEventType
    
    await event_bus.subscribe(
        subscriber_id="notification_service",
        callback=handle_notification_event,
        filters={
            "event_types": [
                MonitoringEventType.TASK_COMPLETED,
                MonitoringEventType.TASK_FAILED,
                # Add more event types in Phase 4
            ]
        }
    )
    
    logger.info("NotificationService subscribed to MonitoringEventBus")

