"""
Generalized watch/subscription service.

Provides durable watch registrations, delivery targets, event normalization
helpers, and first-class onboarding for email providers.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from modules.email_providers.base import EmailAttachment, InboundEmail
from modules.models import (
    CalendarProvider,
    EmailProvider,
    InboundEvent,
    IntegrationWatch,
    IntegrationWatchDelivery,
)


EMAIL_WATCH_PROVIDER_NAMES = {"google_mail", "microsoft_mail"}


from modules.base import utc_now


def _parse_datetime(value: Any) -> Optional[datetime]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            if value.endswith("Z"):
                value = value[:-1] + "+00:00"
            return datetime.fromisoformat(value)
        except ValueError:
            return None
    return None


def serialize_inbound_email(inbound_email: InboundEmail) -> Dict[str, Any]:
    data = asdict(inbound_email)
    data["received_at"] = inbound_email.received_at.isoformat()
    serialized_attachments = []
    for attachment in inbound_email.attachments:
        serialized_attachments.append(
            {
                "filename": attachment.filename,
                "content_type": attachment.content_type,
                "inline": attachment.inline,
                "content_id": attachment.content_id,
                "size_bytes": len(attachment.content or b""),
            }
        )
    data["attachments"] = serialized_attachments
    return data


def deserialize_inbound_email(payload: Dict[str, Any]) -> InboundEmail:
    attachments = [
        EmailAttachment(
            filename=item.get("filename") or "attachment",
            content=b"",
            content_type=item.get("content_type") or "application/octet-stream",
            inline=bool(item.get("inline")),
            content_id=item.get("content_id"),
        )
        for item in (payload.get("attachments") or [])
    ]
    return InboundEmail(
        from_email=payload.get("from_email") or "",
        to_email=payload.get("to_email") or "",
        subject=payload.get("subject") or "",
        body_text=payload.get("body_text") or "",
        from_name=payload.get("from_name"),
        body_html=payload.get("body_html"),
        message_id=payload.get("message_id"),
        in_reply_to=payload.get("in_reply_to"),
        references=list(payload.get("references") or []),
        cc=list(payload.get("cc") or []),
        attachments=attachments,
        provider_name=payload.get("provider_name") or "",
        provider_metadata=dict(payload.get("provider_metadata") or {}),
        received_at=_parse_datetime(payload.get("received_at")) or utc_now(),
        spam_score=payload.get("spam_score"),
        spf_result=payload.get("spf_result"),
        dkim_result=payload.get("dkim_result"),
    )


class WatchProviderAdapter(ABC):
    """Provider contract for watch-backed resources."""

    provider_type: str

    @abstractmethod
    def build_watch(self, provider: Any, existing: Optional[IntegrationWatch] = None) -> Dict[str, Any]:
        """Return normalized watch fields for a provider record."""

    @abstractmethod
    def register_watch(self, watch: IntegrationWatch, provider: Any) -> None:
        """Create or refresh provider-side watch registration."""

    @abstractmethod
    def renew_watch(self, watch: IntegrationWatch, provider: Any) -> None:
        """Renew a provider-side lease if one exists."""

    @abstractmethod
    def cancel_watch(self, watch: IntegrationWatch, provider: Any) -> None:
        """Disable provider-side watch registration if needed."""

    @abstractmethod
    def pull_changes(self, watch: IntegrationWatch, provider: Any) -> Dict[str, Any]:
        """Hook for provider-specific polling/delta logic."""

    @abstractmethod
    def normalize_push_event(self, watch: IntegrationWatch, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Normalize a provider webhook into the shared event envelope."""

    @abstractmethod
    def build_dedupe_key(self, watch: IntegrationWatch, payload: Dict[str, Any]) -> Optional[str]:
        """Build a stable dedupe key for inbound events."""

    @abstractmethod
    def health_check(self, watch: IntegrationWatch, provider: Any) -> Dict[str, Any]:
        """Return health metadata for watch state and operator UI."""


class EmailWatchProviderAdapter(WatchProviderAdapter):
    provider_type = "email"

    def _mailbox_id(self, provider: EmailProvider) -> str:
        inbound_config = provider.inbound_config or {}
        if provider.connected_account and provider.connected_account.account_email:
            return provider.connected_account.account_email
        if inbound_config.get("imap_username"):
            return str(inbound_config["imap_username"])
        if provider.provider_config.get("from_address"):
            return str(provider.provider_config["from_address"])
        return f"provider:{provider.id}"

    def _mode(self, provider: EmailProvider) -> str:
        inbound_config = provider.inbound_config or {}
        method = inbound_config.get("method")
        if method == "webhook":
            return "push"
        if provider.provider_name in EMAIL_WATCH_PROVIDER_NAMES:
            return "hybrid"
        return "poll"

    def _poll_interval_seconds(self, provider: EmailProvider) -> int:
        inbound_config = provider.inbound_config or {}
        return int(inbound_config.get("polling_interval") or 300)

    def _status(self, provider: EmailProvider) -> str:
        from modules.email_providers.auth_modes import (
            AUTH_MODE_OAUTH_USER,
            AUTH_MODE_SERVICE_ACCOUNT,
            resolve_auth_mode,
        )

        inbound_config = provider.inbound_config or {}
        provider_config = provider.provider_config or {}
        if not provider.is_active or not provider.supports_inbound:
            return "paused"

        mode = resolve_auth_mode(provider)

        # OAuth-user providers are only "watching" once the per-user OAuth flow
        # has completed (oauth_status == authenticated).
        if (
            mode == AUTH_MODE_OAUTH_USER
            and provider.provider_name in EMAIL_WATCH_PROVIDER_NAMES
            and provider.oauth_status != "authenticated"
        ):
            return "connected" if provider.connected_account_id else "configured"

        # Service-account (domain-wide-delegation) providers have no per-user
        # OAuth handshake and no stored key; readiness = a delegated SA to
        # impersonate plus a subject mailbox. oauth_status is irrelevant.
        if mode == AUTH_MODE_SERVICE_ACCOUNT:
            has_sa = bool(
                provider_config.get("delegated_service_account")
                or provider_config.get("delegated_sa_email")
            )
            has_subject = bool(
                provider_config.get("subject")
                or provider_config.get("from_address")
                or provider_config.get("account_email")
                or (provider.connected_account and provider.connected_account.account_email)
            )
            return "watching" if (has_sa and has_subject) else "configured"

        method = inbound_config.get("method")
        if method == "imap":
            # Password can be stored two ways:
            #   - plaintext ``imap_password`` (legacy / dev-seed)
            #   - encrypted ``secrets_ref`` pointing at ecosystem_secrets
            #     (canonical post-credential-architecture; see
            #     docs/architecture/CREDENTIAL_ARCHITECTURE.md and
            #     ProviderVerificationService).
            # The polling path resolves both via ``build_inbound_runtime_config``,
            # so either is sufficient for the watch to be "watching".
            has_password_source = bool(
                inbound_config.get("imap_password")
                or inbound_config.get("secrets_ref")
            )
            if not (
                inbound_config.get("imap_host")
                and inbound_config.get("imap_username")
                and has_password_source
            ):
                return "configured"
        if method in {"webhook", "imap", "api_poll"} or provider.provider_name in EMAIL_WATCH_PROVIDER_NAMES:
            return "watching"
        return "configured"

    def _cursor_state(self, provider: EmailProvider, existing: Optional[IntegrationWatch]) -> Dict[str, Any]:
        inbound_config = provider.inbound_config or {}
        cursor_state = dict(existing.cursor_state or {}) if existing else {}
        for key in ("last_history_id", "delta_link"):
            if inbound_config.get(key):
                cursor_state[key] = inbound_config.get(key)
        if inbound_config.get("last_poll_at"):
            cursor_state["last_poll_at"] = inbound_config.get("last_poll_at")
        return cursor_state

    def build_watch(self, provider: EmailProvider, existing: Optional[IntegrationWatch] = None) -> Dict[str, Any]:
        inbound_config = dict(provider.inbound_config or {})
        mode = self._mode(provider)
        status = self._status(provider)
        poll_interval_seconds = self._poll_interval_seconds(provider)
        now = utc_now()
        next_sync_at = existing.next_sync_at if existing else None
        if status == "watching" and mode in {"poll", "hybrid"}:
            next_sync_at = next_sync_at or now

        watch_config = dict(existing.watch_config or {}) if existing else {}
        watch_config.update(
            {
                "method": inbound_config.get("method") or ("api_poll" if provider.provider_name in EMAIL_WATCH_PROVIDER_NAMES else "imap"),
                "poll_interval_seconds": poll_interval_seconds,
                "push_supported": provider.provider_name in EMAIL_WATCH_PROVIDER_NAMES or inbound_config.get("method") == "webhook",
                "poll_supported": inbound_config.get("method") != "webhook" or provider.provider_name in EMAIL_WATCH_PROVIDER_NAMES,
                "provider_supports_inbound": provider.supports_inbound,
                "oauth_required": provider.provider_name in EMAIL_WATCH_PROVIDER_NAMES,
            }
        )

        lease_expires_at = existing.lease_expires_at if existing else None
        if watch_config["push_supported"] and provider.oauth_expires_at:
            lease_expires_at = provider.oauth_expires_at

        return {
            "ecosystem_id": provider.ecosystem_id,
            "connected_account_id": provider.connected_account_id,
            "provider_type": self.provider_type,
            "provider_name": provider.provider_name,
            "provider_id": provider.id,
            "resource_type": "mailbox",
            "resource_id": self._mailbox_id(provider),
            "display_name": provider.display_name or self._mailbox_id(provider),
            "event_types": ["email.received"],
            "mode": mode,
            "status": status,
            "is_active": bool(provider.is_active and provider.supports_inbound),
            "watch_config": watch_config,
            "routing_config": {
                "service_callback": "inbound_email",
                "provider_id": provider.id,
                "provider_name": provider.provider_name,
            },
            "cursor_state": self._cursor_state(provider, existing),
            "failure_state": dict(existing.failure_state or {}) if existing else {},
            "external_watch_id": existing.external_watch_id if existing else None,
            "last_error": existing.last_error if existing else None,
            "last_event_at": existing.last_event_at if existing else None,
            "last_polled_at": existing.last_polled_at if existing else _parse_datetime(inbound_config.get("last_poll_at")),
            "next_sync_at": next_sync_at,
            "last_renewed_at": existing.last_renewed_at if existing else None,
            "lease_expires_at": lease_expires_at,
        }

    def register_watch(self, watch: IntegrationWatch, provider: EmailProvider) -> None:
        if watch.mode in {"push", "hybrid"} and provider.oauth_expires_at:
            watch.last_renewed_at = utc_now()
            watch.lease_expires_at = provider.oauth_expires_at

    def renew_watch(self, watch: IntegrationWatch, provider: EmailProvider) -> None:
        if watch.mode not in {"push", "hybrid"}:
            return
        watch.last_renewed_at = utc_now()
        if provider.oauth_expires_at:
            watch.lease_expires_at = provider.oauth_expires_at

    def cancel_watch(self, watch: IntegrationWatch, provider: EmailProvider) -> None:
        watch.status = "paused"
        watch.is_active = False
        watch.last_error = None

    def pull_changes(self, watch: IntegrationWatch, provider: EmailProvider) -> Dict[str, Any]:
        return {
            "provider_id": provider.id,
            "provider_name": provider.provider_name,
            "mode": watch.mode,
        }

    def normalize_push_event(self, watch: IntegrationWatch, payload: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "provider_type": watch.provider_type,
            "provider_name": watch.provider_name,
            "resource_type": watch.resource_type,
            "resource_id": watch.resource_id,
            "event_type": "email.received",
            "normalized_payload": payload,
        }

    def build_dedupe_key(self, watch: IntegrationWatch, payload: Dict[str, Any]) -> Optional[str]:
        message_id = payload.get("message_id")
        if not message_id:
            return None
        return f"{watch.provider_type}:{watch.provider_name}:{watch.resource_id}:{message_id}"

    def health_check(self, watch: IntegrationWatch, provider: EmailProvider) -> Dict[str, Any]:
        return {
            "status": watch.status,
            "oauth_status": provider.oauth_status,
            "supports_inbound": provider.supports_inbound,
            "connected_account_id": provider.connected_account_id,
            "last_event_at": watch.last_event_at.isoformat() if watch.last_event_at else None,
            "last_polled_at": watch.last_polled_at.isoformat() if watch.last_polled_at else None,
            "next_sync_at": watch.next_sync_at.isoformat() if watch.next_sync_at else None,
        }


class CalendarWatchProviderAdapter(WatchProviderAdapter):
    provider_type = "calendar"

    def _resource_id(self, provider: CalendarProvider) -> str:
        if provider.connected_account and provider.connected_account.account_email:
            return provider.connected_account.account_email
        if provider.default_calendar_id:
            return provider.default_calendar_id
        return f"provider:{provider.id}"

    def _poll_interval_seconds(self, provider: CalendarProvider) -> int:
        provider_config = provider.provider_config or {}
        interval_minutes = int(provider_config.get("sync_interval_minutes") or 15)
        return max(interval_minutes, 5) * 60

    def _status(self, provider: CalendarProvider) -> str:
        if not provider.is_active:
            return "paused"
        if provider.oauth_status in {"expired", "revoked"}:
            return "degraded"
        if provider.oauth_status != "authenticated":
            return "configured"
        if provider.sync_error:
            return "degraded"
        if provider.sync_enabled:
            return "watching"
        return "connected"

    def build_watch(self, provider: CalendarProvider, existing: Optional[IntegrationWatch] = None) -> Dict[str, Any]:
        provider_config = dict(provider.provider_config or {})
        poll_interval_seconds = self._poll_interval_seconds(provider)
        status = self._status(provider)
        now = utc_now()
        next_sync_at = existing.next_sync_at if existing else None
        if status in {"watching", "connected"}:
            next_sync_at = next_sync_at or now

        watch_config = dict(existing.watch_config or {}) if existing else {}
        watch_config.update(
            {
                "poll_interval_seconds": poll_interval_seconds,
                "push_supported": False,
                "future_push_candidate": provider.provider_name in {"google_calendar", "microsoft_outlook"},
                "provider_sync_enabled": provider.sync_enabled,
            }
        )

        cursor_state = dict(existing.cursor_state or {}) if existing else {}
        if provider.default_calendar_id:
            cursor_state["default_calendar_id"] = provider.default_calendar_id
        if provider.last_sync_at:
            cursor_state["last_sync_at"] = provider.last_sync_at.isoformat()

        return {
            "ecosystem_id": provider.ecosystem_id,
            "connected_account_id": provider.connected_account_id,
            "provider_type": self.provider_type,
            "provider_name": provider.provider_name,
            "provider_id": provider.id,
            "resource_type": "calendar_account",
            "resource_id": self._resource_id(provider),
            "display_name": provider.display_name or self._resource_id(provider),
            "event_types": ["calendar.sync.health", "calendar.event.changed"],
            "mode": "poll",
            "status": status,
            "is_active": bool(provider.is_active),
            "watch_config": watch_config,
            "routing_config": dict(existing.routing_config or {}) if existing else {},
            "cursor_state": cursor_state,
            "failure_state": dict(existing.failure_state or {}) if existing else {},
            "external_watch_id": existing.external_watch_id if existing else None,
            "last_error": provider.sync_error or (existing.last_error if existing else None),
            "last_event_at": existing.last_event_at if existing else None,
            "last_polled_at": provider.last_sync_at or (existing.last_polled_at if existing else None),
            "next_sync_at": next_sync_at,
            "last_renewed_at": existing.last_renewed_at if existing else None,
            "lease_expires_at": provider.oauth_expires_at or (existing.lease_expires_at if existing else None),
        }

    def register_watch(self, watch: IntegrationWatch, provider: CalendarProvider) -> None:
        if provider.oauth_expires_at:
            watch.lease_expires_at = provider.oauth_expires_at

    def renew_watch(self, watch: IntegrationWatch, provider: CalendarProvider) -> None:
        if provider.oauth_expires_at:
            watch.last_renewed_at = utc_now()
            watch.lease_expires_at = provider.oauth_expires_at

    def cancel_watch(self, watch: IntegrationWatch, provider: CalendarProvider) -> None:
        watch.status = "paused"
        watch.is_active = False

    def pull_changes(self, watch: IntegrationWatch, provider: CalendarProvider) -> Dict[str, Any]:
        return {
            "provider_id": provider.id,
            "provider_name": provider.provider_name,
            "default_calendar_id": provider.default_calendar_id,
        }

    def normalize_push_event(self, watch: IntegrationWatch, payload: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "provider_type": watch.provider_type,
            "provider_name": watch.provider_name,
            "resource_type": watch.resource_type,
            "resource_id": watch.resource_id,
            "event_type": payload.get("event_type", "calendar.event.changed"),
            "normalized_payload": payload,
        }

    def build_dedupe_key(self, watch: IntegrationWatch, payload: Dict[str, Any]) -> Optional[str]:
        event_id = payload.get("event_id") or payload.get("sync_marker")
        if not event_id:
            return None
        return f"{watch.provider_type}:{watch.provider_name}:{watch.resource_id}:{event_id}"

    def health_check(self, watch: IntegrationWatch, provider: CalendarProvider) -> Dict[str, Any]:
        return {
            "status": watch.status,
            "oauth_status": provider.oauth_status,
            "default_calendar_id": provider.default_calendar_id,
            "sync_enabled": provider.sync_enabled,
            "last_sync_at": provider.last_sync_at.isoformat() if provider.last_sync_at else None,
            "sync_error": provider.sync_error,
        }


class WatchSubscriptionService:
    """Manage durable watches and normalized inbound events."""

    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._email_adapter = EmailWatchProviderAdapter()
        self._calendar_adapter = CalendarWatchProviderAdapter()

    def get_adapter(self, provider_type: str) -> WatchProviderAdapter:
        if provider_type == "email":
            return self._email_adapter
        if provider_type == "calendar":
            return self._calendar_adapter
        raise ValueError(f"No watch adapter registered for provider_type '{provider_type}'")

    def get_watch_for_provider(
        self,
        provider_type: str,
        provider_name: str,
        provider_id: int,
    ) -> Optional[IntegrationWatch]:
        query = self.db.query(IntegrationWatch).filter(
            IntegrationWatch.provider_type == provider_type,
            IntegrationWatch.provider_name == provider_name,
            IntegrationWatch.provider_id == provider_id,
        )
        if self.ecosystem_id is not None:
            query = query.filter(IntegrationWatch.ecosystem_id == self.ecosystem_id)
        return query.first()

    def ensure_email_provider_watch(self, provider: EmailProvider) -> IntegrationWatch:
        adapter = self._email_adapter
        existing = self.get_watch_for_provider("email", provider.provider_name, int(provider.id))
        fields = adapter.build_watch(provider, existing=existing)
        watch = existing or IntegrationWatch()
        for field, value in fields.items():
            setattr(watch, field, value)
        self.db.add(watch)
        self.db.flush()
        adapter.register_watch(watch, provider)
        self.ensure_default_email_delivery(watch)
        return watch

    def ensure_calendar_provider_watch(self, provider: CalendarProvider) -> IntegrationWatch:
        adapter = self._calendar_adapter
        existing = self.get_watch_for_provider("calendar", provider.provider_name, int(provider.id))
        fields = adapter.build_watch(provider, existing=existing)
        watch = existing or IntegrationWatch()
        for field, value in fields.items():
            setattr(watch, field, value)
        self.db.add(watch)
        self.db.flush()
        adapter.register_watch(watch, provider)
        return watch

    def ensure_default_email_delivery(self, watch: IntegrationWatch) -> IntegrationWatchDelivery:
        delivery = self.db.query(IntegrationWatchDelivery).filter(
            IntegrationWatchDelivery.watch_id == watch.id,
            IntegrationWatchDelivery.delivery_type == "service",
            IntegrationWatchDelivery.target_service == "inbound_email",
        ).first()
        if delivery:
            delivery.delivery_config = {
                **(delivery.delivery_config or {}),
                "provider_id": watch.provider_id,
                "provider_name": watch.provider_name,
            }
            delivery.is_active = True
            self.db.add(delivery)
            self.db.flush()
            return delivery

        delivery = IntegrationWatchDelivery(
            watch_id=watch.id,
            delivery_type="service",
            target_service="inbound_email",
            delivery_config={
                "provider_id": watch.provider_id,
                "provider_name": watch.provider_name,
            },
            is_active=True,
        )
        self.db.add(delivery)
        self.db.flush()
        return delivery

    def delete_watch_for_provider(self, provider_type: str, provider_name: str, provider_id: int) -> None:
        watch = self.get_watch_for_provider(provider_type, provider_name, provider_id)
        if watch:
            self.db.delete(watch)
            self.db.flush()

    def list_watches(self, provider_type: Optional[str] = None) -> List[IntegrationWatch]:
        query = self.db.query(IntegrationWatch)
        if self.ecosystem_id is not None:
            query = query.filter(IntegrationWatch.ecosystem_id == self.ecosystem_id)
        if provider_type:
            query = query.filter(IntegrationWatch.provider_type == provider_type)
        return query.order_by(IntegrationWatch.updated_at.desc(), IntegrationWatch.id.desc()).all()

    def get_due_watches(self, provider_type: Optional[str] = None, now: Optional[datetime] = None) -> List[IntegrationWatch]:
        now = now or utc_now()
        query = self.db.query(IntegrationWatch).filter(
            IntegrationWatch.is_active == True,
            IntegrationWatch.status.in_(["watching", "connected"]),
        )
        if self.ecosystem_id is not None:
            query = query.filter(IntegrationWatch.ecosystem_id == self.ecosystem_id)
        if provider_type:
            query = query.filter(IntegrationWatch.provider_type == provider_type)
        watches = query.order_by(IntegrationWatch.next_sync_at.asc().nullsfirst(), IntegrationWatch.id.asc()).all()
        return [watch for watch in watches if self.is_watch_due(watch, now=now)]

    def is_watch_due(self, watch: IntegrationWatch, now: Optional[datetime] = None) -> bool:
        now = now or utc_now()
        if not watch.is_active:
            return False
        if watch.mode == "push":
            return False
        if watch.next_sync_at is None:
            return True
        return watch.next_sync_at <= now

    def mark_watch_polled(
        self,
        watch: IntegrationWatch,
        *,
        cursor_state: Optional[Dict[str, Any]] = None,
        poll_interval_seconds: Optional[int] = None,
        error: Optional[str] = None,
    ) -> IntegrationWatch:
        now = utc_now()
        watch.last_polled_at = now
        if cursor_state:
            watch.cursor_state = {
                **(watch.cursor_state or {}),
                **cursor_state,
            }
        interval = int(poll_interval_seconds or (watch.watch_config or {}).get("poll_interval_seconds") or 300)
        watch.next_sync_at = now + timedelta(seconds=interval)
        if error:
            watch.status = "degraded"
            watch.last_error = error
            watch.failure_state = {
                **(watch.failure_state or {}),
                "last_poll_error": error,
                "last_poll_error_at": now.isoformat(),
            }
        else:
            watch.status = "watching" if watch.is_active else watch.status
            watch.last_error = None
        self.db.add(watch)
        self.db.flush()
        return watch

    def renew_due_watches(self, provider_type: Optional[str] = None) -> int:
        now = utc_now()
        query = self.db.query(IntegrationWatch).filter(
            IntegrationWatch.is_active == True,
            IntegrationWatch.mode.in_(["push", "hybrid"]),
        )
        if self.ecosystem_id is not None:
            query = query.filter(IntegrationWatch.ecosystem_id == self.ecosystem_id)
        if provider_type:
            query = query.filter(IntegrationWatch.provider_type == provider_type)
        watches = query.all()
        renewed = 0
        for watch in watches:
            if watch.provider_type != "email" or watch.provider_id is None:
                if watch.provider_type != "calendar" or watch.provider_id is None:
                    continue
                provider = self.db.query(CalendarProvider).filter(
                    CalendarProvider.id == watch.provider_id,
                    CalendarProvider.ecosystem_id == watch.ecosystem_id,
                ).first()
                if not provider:
                    continue
                if watch.lease_expires_at and watch.lease_expires_at > now + timedelta(minutes=10):
                    continue
                self._calendar_adapter.renew_watch(watch, provider)
                self.db.add(watch)
                renewed += 1
                continue
            provider = self.db.query(EmailProvider).filter(
                EmailProvider.id == watch.provider_id,
                EmailProvider.ecosystem_id == watch.ecosystem_id,
            ).first()
            if not provider:
                continue
            if watch.lease_expires_at and watch.lease_expires_at > now + timedelta(minutes=10):
                continue
            self._email_adapter.renew_watch(watch, provider)
            self.db.add(watch)
            renewed += 1
        if renewed:
            self.db.flush()
        return renewed

    def record_inbound_email_event(
        self,
        *,
        watch: IntegrationWatch,
        provider: EmailProvider,
        inbound_email: InboundEmail,
        delivery_mode: str,
        raw_payload: Optional[Dict[str, Any]] = None,
    ) -> InboundEvent:
        payload = serialize_inbound_email(inbound_email)
        dedupe_key = self._email_adapter.build_dedupe_key(watch, payload)
        if dedupe_key:
            existing = self.db.query(InboundEvent).filter(
                InboundEvent.ecosystem_id == watch.ecosystem_id,
                InboundEvent.dedupe_key == dedupe_key,
            ).first()
            if existing:
                return existing

        event = InboundEvent(
            ecosystem_id=watch.ecosystem_id,
            watch_id=watch.id,
            connected_account_id=provider.connected_account_id,
            provider_type="email",
            provider_name=provider.provider_name,
            provider_id=provider.id,
            event_type="email.received",
            resource_type=watch.resource_type,
            resource_id=watch.resource_id,
            delivery_mode=delivery_mode,
            dedupe_key=dedupe_key,
            raw_payload=raw_payload or payload,
            normalized_payload={"inbound_email": payload},
            processing_status="pending",
        )
        self.db.add(event)
        watch.last_event_at = inbound_email.received_at or utc_now()
        watch.last_error = None
        watch.status = "watching"
        self.db.add(watch)
        self.db.flush()
        return event

    def build_watch_summary(self, watches: Iterable[IntegrationWatch]) -> Dict[str, Dict[str, int]]:
        summary: Dict[str, Dict[str, int]] = {}
        for watch in watches:
            bucket = summary.setdefault(
                watch.provider_type,
                {
                    "total": 0,
                    "watching": 0,
                    "degraded": 0,
                    "paused": 0,
                    "push": 0,
                    "poll": 0,
                    "hybrid": 0,
                },
            )
            bucket["total"] += 1
            bucket[watch.mode] = bucket.get(watch.mode, 0) + 1
            bucket[watch.status] = bucket.get(watch.status, 0) + 1
        return summary
