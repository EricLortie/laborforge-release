"""
Unified public interaction rate limiting with peek (read-only) vs consume (increment).

Canonical identifier format: ``user_{id}`` / ``ip_{address}``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

from sqlalchemy import and_
from sqlalchemy.orm import Session

from modules.models import PublicInteractionLimit, PublicRateLimitEvent, User

logger = logging.getLogger(__name__)

WINDOW_HOURLY = timedelta(hours=1)
WINDOW_DAILY = timedelta(days=1)


@dataclass
class LimitStatus:
    within_limit: bool
    remaining_hour: int
    remaining_day: Optional[int]
    interaction_count_hour: int
    interaction_count_day: int
    limit_hour: int
    limit_day: Optional[int]
    window_end_hour: Optional[datetime]
    window_end_day: Optional[datetime]
    depleted: bool
    identifier: str
    identifier_type: str


def normalize_identifier(
    *,
    user: Optional[User] = None,
    ip_address: Optional[str] = None,
    raw_identifier: Optional[str] = None,
    raw_identifier_type: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """Return canonical (identifier, identifier_type) or (None, None)."""
    if user is not None:
        return f"user_{user.id}", "user"
    if raw_identifier:
        return canonicalize_legacy_identifier(raw_identifier, raw_identifier_type)
    if ip_address:
        return f"ip_{ip_address}", "ip"
    return None, None


def canonicalize_legacy_identifier(
    identifier: str,
    identifier_type: Optional[str] = None,
) -> Tuple[str, str]:
    """Normalize legacy rows (raw IP, numeric user id) to canonical keys."""
    if identifier.startswith("user_"):
        return identifier, "user"
    if identifier.startswith("ip_"):
        return identifier, "ip"
    if identifier_type == "user":
        return f"user_{identifier}", "user"
    if identifier.isdigit() and identifier_type != "ip":
        return f"user_{identifier}", "user"
    if "." in identifier or ":" in identifier:
        return f"ip_{identifier}", "ip"
    if identifier_type == "ip":
        return f"ip_{identifier}", "ip"
    return f"user_{identifier}", "user"


def legacy_identifier_variants(identifier: str, identifier_type: str) -> list[str]:
    """Identifiers that may exist in DB from pre-unification writers."""
    canonical, _ = canonicalize_legacy_identifier(identifier, identifier_type)
    variants = {canonical, identifier}
    if canonical.startswith("user_"):
        variants.add(canonical.removeprefix("user_"))
    elif canonical.startswith("ip_"):
        variants.add(canonical.removeprefix("ip_"))
    return list(variants)


class PublicRateLimitService:
    def __init__(self, db: Session):
        self.db = db

    def _active_window(
        self,
        *,
        identifier_variants: list[str],
        resource_type: str,
        resource_id: int,
        window_kind: str,
    ) -> Optional[PublicInteractionLimit]:
        now = datetime.now(timezone.utc)
        query = self.db.query(PublicInteractionLimit).filter(
            PublicInteractionLimit.identifier.in_(identifier_variants),
            PublicInteractionLimit.resource_type == resource_type,
            PublicInteractionLimit.resource_id == resource_id,
            PublicInteractionLimit.window_end > now,
        )
        if window_kind == "hour":
            query = query.filter(
                PublicInteractionLimit.window_end <= now + timedelta(hours=1, minutes=5)
            )
        else:
            query = query.filter(
                PublicInteractionLimit.window_end > now + timedelta(hours=1)
            )
        records = query.all()
        if not records:
            return None
        return max(records, key=lambda r: r.interaction_count or 0)

    def _get_or_create_window(
        self,
        *,
        identifier: str,
        identifier_type: str,
        resource_type: str,
        resource_id: int,
        window_duration: timedelta,
    ) -> PublicInteractionLimit:
        now = datetime.now(timezone.utc)
        window_kind = "day" if window_duration >= timedelta(hours=2) else "hour"
        variants = legacy_identifier_variants(identifier, identifier_type)
        existing = self._active_window(
            identifier_variants=variants,
            resource_type=resource_type,
            resource_id=resource_id,
            window_kind=window_kind,
        )
        if existing:
            if existing.identifier != identifier:
                existing.identifier = identifier
                existing.identifier_type = identifier_type
            return existing

        record = PublicInteractionLimit(
            identifier=identifier,
            identifier_type=identifier_type,
            resource_type=resource_type,
            resource_id=resource_id,
            interaction_count=0,
            window_start=now,
            window_end=now + window_duration,
        )
        self.db.add(record)
        try:
            self.db.commit()
            self.db.refresh(record)
        except Exception as exc:
            logger.warning("Failed to create rate limit window: %s", exc)
            self.db.rollback()
            raise
        return record

    def peek_limit(
        self,
        *,
        identifier: str,
        identifier_type: str,
        resource_type: str,
        resource_id: int,
        limit_hour: int,
        limit_day: Optional[int] = None,
    ) -> LimitStatus:
        """Read-only status; never increments counters or creates windows."""
        canonical, id_type = canonicalize_legacy_identifier(identifier, identifier_type)
        variants = legacy_identifier_variants(canonical, id_type)

        hourly = self._active_window(
            identifier_variants=variants,
            resource_type=resource_type,
            resource_id=resource_id,
            window_kind="hour",
        )
        daily = None
        if limit_day is not None:
            daily = self._active_window(
                identifier_variants=variants,
                resource_type=resource_type,
                resource_id=resource_id,
                window_kind="day",
            )

        hour_count = int(hourly.interaction_count or 0) if hourly else 0
        day_count = int(daily.interaction_count or 0) if daily else 0
        within_hour = hour_count < limit_hour
        within_day = True if limit_day is None else day_count < limit_day
        remaining_hour = max(0, limit_hour - hour_count)
        remaining_day = (
            max(0, limit_day - day_count) if limit_day is not None else None
        )

        return LimitStatus(
            within_limit=within_hour and within_day,
            remaining_hour=remaining_hour,
            remaining_day=remaining_day,
            interaction_count_hour=hour_count,
            interaction_count_day=day_count,
            limit_hour=limit_hour,
            limit_day=limit_day,
            window_end_hour=hourly.window_end if hourly else None,
            window_end_day=daily.window_end if daily else None,
            depleted=not (within_hour and within_day),
            identifier=canonical,
            identifier_type=id_type,
        )

    def consume_limit(
        self,
        *,
        identifier: str,
        identifier_type: str,
        resource_type: str,
        resource_id: int,
        limit_hour: int,
        limit_day: Optional[int] = None,
        trigger: str,
        request_path: Optional[str] = None,
        user_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> LimitStatus:
        """Increment hourly (and daily when configured) counters after successful peek."""
        status = self.peek_limit(
            identifier=identifier,
            identifier_type=identifier_type,
            resource_type=resource_type,
            resource_id=resource_id,
            limit_hour=limit_hour,
            limit_day=limit_day,
        )
        if not status.within_limit:
            self.log_denial(
                identifier=identifier,
                identifier_type=identifier_type,
                resource_type=resource_type,
                resource_id=resource_id,
                trigger=trigger,
                request_path=request_path,
                user_id=user_id,
                conversation_id=conversation_id,
                metadata=metadata,
            )
            return status

        canonical, id_type = status.identifier, status.identifier_type
        hourly = self._get_or_create_window(
            identifier=canonical,
            identifier_type=id_type,
            resource_type=resource_type,
            resource_id=resource_id,
            window_duration=WINDOW_HOURLY,
        )
        hourly.interaction_count = int(hourly.interaction_count or 0) + 1

        if limit_day is not None:
            daily = self._get_or_create_window(
                identifier=canonical,
                identifier_type=id_type,
                resource_type=resource_type,
                resource_id=resource_id,
                window_duration=WINDOW_DAILY,
            )
            daily.interaction_count = int(daily.interaction_count or 0) + 1

        self._write_event(
            identifier=canonical,
            identifier_type=id_type,
            resource_type=resource_type,
            resource_id=resource_id,
            trigger=trigger,
            request_path=request_path,
            user_id=user_id,
            conversation_id=conversation_id,
            count_after=int(hourly.interaction_count or 0),
            denied=False,
            metadata=metadata,
        )

        try:
            self.db.commit()
        except Exception as exc:
            logger.warning("Failed to commit rate limit consume: %s", exc)
            self.db.rollback()
            raise

        return self.peek_limit(
            identifier=canonical,
            identifier_type=id_type,
            resource_type=resource_type,
            resource_id=resource_id,
            limit_hour=limit_hour,
            limit_day=limit_day,
        )

    def log_denial(
        self,
        *,
        identifier: str,
        identifier_type: str,
        resource_type: str,
        resource_id: int,
        trigger: str,
        request_path: Optional[str] = None,
        user_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Record a blocked request without incrementing counters."""
        canonical, id_type = canonicalize_legacy_identifier(identifier, identifier_type)
        status = self.peek_limit(
            identifier=canonical,
            identifier_type=id_type,
            resource_type=resource_type,
            resource_id=resource_id,
            limit_hour=1,
        )
        self._write_event(
            identifier=canonical,
            identifier_type=id_type,
            resource_type=resource_type,
            resource_id=resource_id,
            trigger=trigger,
            request_path=request_path,
            user_id=user_id,
            conversation_id=conversation_id,
            count_after=status.interaction_count_hour,
            denied=True,
            metadata=metadata,
        )
        try:
            self.db.commit()
        except Exception as exc:
            logger.warning("Failed to log rate limit denial: %s", exc)
            self.db.rollback()

    def _write_event(
        self,
        *,
        identifier: str,
        identifier_type: str,
        resource_type: str,
        resource_id: int,
        trigger: str,
        request_path: Optional[str],
        user_id: Optional[int],
        conversation_id: Optional[int],
        count_after: Optional[int],
        denied: bool,
        metadata: Optional[Dict[str, Any]],
    ) -> None:
        meta = dict(metadata or {})
        if denied:
            meta["denied"] = True
        event = PublicRateLimitEvent(
            identifier=identifier,
            identifier_type=identifier_type,
            resource_type=resource_type,
            resource_id=resource_id,
            trigger=trigger,
            request_path=request_path,
            user_id=user_id,
            conversation_id=conversation_id,
            count_after=count_after,
            event_metadata=meta,
        )
        self.db.add(event)


def derive_rate_limit_trigger(
    request_path: str,
    *,
    resource_type: str,
    interaction_type: str,
    method: str = "GET",
) -> str:
    """Best-effort trigger label from HTTP context."""
    path = (request_path or "").lower()
    method = (method or "GET").upper()
    if "session-hud" in path:
        return "session_hud"
    if resource_type == "agent_chat" or interaction_type == "chat":
        if method == "POST" and "/agents/" in path:
            return "public_chat_create"
        if method == "POST":
            return "public_message_send"
    if "/agents/" in path and method == "GET":
        return "discover_agent_view"
    if "/ecosystems/" in path and method == "GET":
        return "discover_ecosystem_view"
    if "/conversations" in path:
        return "public_conversation_view"
    if interaction_type == "search":
        return "public_search"
    return f"public_{interaction_type or 'view'}"
