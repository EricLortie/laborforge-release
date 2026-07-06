"""
Profile Audit Service

Tracks profile changes for compliance and audit purposes.
"""

import json
import logging
from typing import Dict, Any, List, Optional
from datetime import datetime
from sqlalchemy.orm import Session
from fastapi import Request

from modules.models import User, UserProfileAuditLog

logger = logging.getLogger(__name__)


class ProfileAuditService:
    """Track profile changes for compliance."""

    # Fields that should be audited
    AUDITED_FIELDS = {
        "first_name",
        "last_name",
        "bio",
        "avatar_url",
        "location",
        "website_url",
        "social_links",
        "email",
        "username",
        "timezone",
        "language_preference",
        "notification_preferences",
        "privacy_settings",
        "is_email_verified",
        "is_verified",
        "ap_federation_enabled",
        "ap_discoverable",
        "ap_indexable",
    }

    @classmethod
    def log_changes(
        cls,
        user: User,
        updates: Dict[str, Any],
        changed_by_user_id: int,
        request: Optional[Request],
        db: Session,
    ) -> List[UserProfileAuditLog]:
        """
        Log all field changes.

        Args:
            user: User whose profile is being changed
            updates: Dict of field names to new values
            changed_by_user_id: ID of user making the change
            request: FastAPI request for IP/user agent extraction
            db: Database session

        Returns:
            List of created audit log entries
        """
        logs = []
        ip_address = None
        user_agent = None

        # Extract request info
        if request:
            ip_address = cls._get_client_ip(request)
            user_agent = request.headers.get("user-agent")

        for field, new_value in updates.items():
            # Skip non-audited fields
            if field not in cls.AUDITED_FIELDS:
                continue

            # Get current value
            old_value = getattr(user, field, None)

            # Skip if value hasn't changed
            if old_value == new_value:
                continue

            # Convert complex types to JSON strings
            old_value_str = cls._serialize_value(old_value)
            new_value_str = cls._serialize_value(new_value)

            # Create audit log entry
            log = UserProfileAuditLog(
                user_id=user.id,
                field_name=field,
                old_value=old_value_str,
                new_value=new_value_str,
                changed_by_user_id=changed_by_user_id,
                ip_address=ip_address,
                user_agent=user_agent,
            )
            logs.append(log)
            db.add(log)

            logger.info(
                f"Profile audit: user {user.id} field '{field}' changed "
                f"by user {changed_by_user_id}"
            )

        return logs

    @classmethod
    def get_audit_log(
        cls,
        user_id: int,
        db: Session,
        limit: int = 50,
        offset: int = 0,
        field_name: Optional[str] = None,
    ) -> List[UserProfileAuditLog]:
        """
        Get audit log for a user.

        Args:
            user_id: User ID to get logs for
            db: Database session
            limit: Maximum number of entries
            offset: Number of entries to skip
            field_name: Optional filter by field name

        Returns:
            List of audit log entries
        """
        query = db.query(UserProfileAuditLog).filter(
            UserProfileAuditLog.user_id == user_id
        )

        if field_name:
            query = query.filter(UserProfileAuditLog.field_name == field_name)

        return (
            query.order_by(UserProfileAuditLog.created_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )

    @classmethod
    def get_audit_log_count(
        cls,
        user_id: int,
        db: Session,
        field_name: Optional[str] = None,
    ) -> int:
        """
        Get total count of audit log entries for a user.

        Args:
            user_id: User ID to get count for
            db: Database session
            field_name: Optional filter by field name

        Returns:
            Total count of entries
        """
        query = db.query(UserProfileAuditLog).filter(
            UserProfileAuditLog.user_id == user_id
        )

        if field_name:
            query = query.filter(UserProfileAuditLog.field_name == field_name)

        return query.count()

    @classmethod
    def _serialize_value(cls, value: Any) -> Optional[str]:
        """
        Serialize a value to a string for storage.

        Args:
            value: Value to serialize

        Returns:
            String representation of the value
        """
        if value is None:
            return None

        if isinstance(value, (dict, list)):
            return json.dumps(value)

        if isinstance(value, datetime):
            return value.isoformat()

        if isinstance(value, bool):
            return str(value).lower()

        return str(value)

    @classmethod
    def _get_client_ip(cls, request: Request) -> Optional[str]:
        """
        Extract client IP from request headers.

        Handles proxies and load balancers.

        Args:
            request: FastAPI request

        Returns:
            Client IP address
        """
        # Check for proxy headers
        if "x-forwarded-for" in request.headers:
            return request.headers["x-forwarded-for"].split(",")[0].strip()

        if "x-real-ip" in request.headers:
            return request.headers["x-real-ip"]

        # Fall back to direct client
        if request.client:
            return request.client.host

        return None
