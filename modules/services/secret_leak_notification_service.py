"""Notifications for open ``SecretLeakAlert`` rows.

Fires when the scanner opens a new alert; archives when the scrubber
resolves one (either ``scrubbed`` or ``dismissed``).

Recipients = ecosystem admins + platform superusers. (Once Guard the
auditor agent is wired through the notification system as a non-human
agent, it gets these too via the same call.)

Mirrors the surface of ``AgentOAuthNotificationService`` deliberately:
same upsert-by-dedupe-key + archive-on-cleanup pattern, same group_key
shape, same priority semantics. Operators get one consistent inbox
across credential-related alerts.

Priority mapping:

  - confidence ≥ 0.9 → ``high``: provider-prefixed keys, PEM blocks,
    JWTs, ``ya29.``, ``xoxb-``.
  - 0.8 ≤ confidence < 0.9 → ``normal``: Gmail app-password shape.
  - confidence < 0.8 → ``low``: contextual-line shapes that need
    operator confirmation.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import SecretLeakAlert
from modules.services.agent_oauth_notification_service import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


class SecretLeakNotificationService:
    """Notifications keyed by ``SecretLeakAlert.id``.

    Each alert produces one notification per recipient user. The
    notification's ``data`` field carries the alert id so the
    frontend / MCP renderer can deep-link to the resolution UI.

    Cleanup is idempotent: ``archive_alert_notifications(alert)``
    on a not-yet-fired alert is a no-op.
    """

    NOTIFICATION_TYPE_SECRET_LEAK_DETECTED = "secret_leak_detected"
    NOTIFICATION_CATEGORY = "security"

    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        self.db = db
        self.ecosystem_id = ecosystem_id or ADMIN_ECOSYSTEM_ID

    # ------------------------------------------------------------------
    # Public surface
    # ------------------------------------------------------------------

    def fire_alert_notifications(self, alert: SecretLeakAlert) -> List[int]:
        """Create / refresh one notification per recipient user for ``alert``.

        Returns the list of notification IDs created or updated. The
        first one is also persisted on ``alert.notification_id`` so the
        scrubber can find it for cleanup without an extra query.

        Idempotent: re-firing for the same alert refreshes existing
        notifications (updates priority + last_event_at) but doesn't
        duplicate.
        """
        if alert is None:
            return []
        if alert.status != "open":
            # Closed alerts shouldn't get fresh notifications; that
            # would surface stale content to operators.
            return []

        recipients = self._resolve_recipients()
        if not recipients:
            logger.warning(
                "secret_leak_notification: no recipients in ecosystem %s; "
                "alert %d will not surface to humans until at least one "
                "admin / superuser is provisioned.",
                self.ecosystem_id, alert.id,
            )
            return []

        title = self._title(alert)
        message = self._message(alert)
        priority = self._priority(alert)
        action_buttons = self._action_buttons(alert)
        data = self._notification_data(alert)
        group_key = f"secret_leak:{alert.id}"

        notification_ids: List[int] = []
        for user_id in recipients:
            dedupe_key = f"secret_leak_detected:{alert.id}:user:{user_id}"
            notif = self._upsert(
                user_id=user_id,
                title=title,
                message=message,
                data=data,
                priority=priority,
                action_buttons=action_buttons,
                group_key=group_key,
                dedupe_key=dedupe_key,
            )
            notification_ids.append(int(notif.id))

        # Persist the first notification id on the alert so the
        # scrubber's cleanup path can find it cheaply.
        if notification_ids and not alert.notification_id:
            alert.notification_id = str(notification_ids[0])
            self.db.add(alert)

        return notification_ids

    def archive_alert_notifications(self, alert: SecretLeakAlert) -> int:
        """Archive every notification for this alert. Idempotent.

        Returns the number of notifications archived.
        """
        if alert is None:
            return 0
        from modules._models_core import Notification
        existing = (
            self.db.query(Notification)
            .filter(
                Notification.type == self.NOTIFICATION_TYPE_SECRET_LEAK_DETECTED,
                Notification.group_key == f"secret_leak:{alert.id}",
                Notification.is_archived == False,  # noqa: E712
            )
            .all()
        )
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        for n in existing:
            n.is_archived = True
            n.archived_at = now
            self.db.add(n)
        return len(existing)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _resolve_recipients(self) -> List[int]:
        """Ecosystem admins + platform superusers."""
        from modules._models_core import User, UserEcosystemMembership

        recipient_ids: set = set()

        memberships = (
            self.db.query(UserEcosystemMembership)
            .filter(UserEcosystemMembership.ecosystem_id == self.ecosystem_id)
            .all()
        )
        for membership in memberships:
            user = membership.user
            if not user or not user.is_active:
                continue
            if membership.effective_access_tier in {"owner", "admin"}:
                recipient_ids.add(int(membership.user_id))

        superusers = (
            self.db.query(User)
            .filter(
                User.is_superuser == True,  # noqa: E712
                User.is_active == True,  # noqa: E712
            )
            .all()
        )
        for user in superusers:
            recipient_ids.add(int(user.id))

        return sorted(recipient_ids)

    def _title(self, alert: SecretLeakAlert) -> str:
        # Render the shape as human-readable text.
        shape_label = alert.suspected_shape.replace("_", " ")
        return f"Secret leak detected: {shape_label}"

    def _message(self, alert: SecretLeakAlert) -> str:
        return (
            f"The scanner found credential-shaped material "
            f"({alert.suspected_shape}, confidence {alert.confidence:.2f}) "
            f"in {alert.source_table}.id={alert.source_id}. "
            f"Preview: {alert.preview}. "
            f"Review and either scrub the secret into the encrypted "
            f"credential store or dismiss if it's a false positive."
        )

    def _priority(self, alert: SecretLeakAlert) -> str:
        if alert.confidence >= 0.9:
            return "high"
        if alert.confidence >= 0.8:
            return "normal"
        return "low"

    def _action_buttons(self, alert: SecretLeakAlert) -> List[Dict[str, Any]]:
        # The frontend can wire these to the REST endpoint or to the
        # security MCP tool. Backend surface is complete in this PR;
        # the buttons reference URLs that resolve to the right
        # ``/api/security/secret-leaks/{id}/scrub`` and ``/dismiss``
        # endpoints (added in the MCP tools commit).
        return [
            {
                "label": "Scrub to vault",
                "action": "scrub_secret_leak",
                "url": f"/api/security/secret-leaks/{alert.id}/scrub",
                "method": "POST",
            },
            {
                "label": "Dismiss (false positive)",
                "action": "dismiss_secret_leak",
                "url": f"/api/security/secret-leaks/{alert.id}/dismiss",
                "method": "POST",
            },
        ]

    def _notification_data(self, alert: SecretLeakAlert) -> Dict[str, Any]:
        return {
            "alert_id": int(alert.id),
            "suspected_shape": alert.suspected_shape,
            "confidence": float(alert.confidence),
            "preview": alert.preview,
            "source_table": alert.source_table,
            "source_id": int(alert.source_id),
            "source_column": alert.source_column,
            "detector_note": alert.detector_note,
            "detector_version": alert.detector_version,
            "requires_action": True,
            "action_type": "secret_leak_review",
        }

    def _upsert(
        self,
        *,
        user_id: int,
        title: str,
        message: str,
        data: Dict[str, Any],
        priority: str,
        action_buttons: List[Dict[str, Any]],
        group_key: str,
        dedupe_key: str,
    ):
        """Upsert by dedupe_key — refresh if it exists, create if not."""
        from datetime import datetime, timezone
        from modules._models_core import Notification

        existing = (
            self.db.query(Notification)
            .filter(
                Notification.user_id == user_id,
                Notification.dedupe_key == dedupe_key,
                Notification.is_archived == False,  # noqa: E712
            )
            .first()
        )
        now = datetime.now(timezone.utc)
        if existing is not None:
            existing.title = title
            existing.message = message
            existing.data = data
            existing.priority = priority
            existing.action_buttons = action_buttons
            existing.last_event_at = now
            existing.group_count = (existing.group_count or 1) + 1
            self.db.add(existing)
            return existing

        notif = Notification(
            user_id=user_id,
            ecosystem_id=self.ecosystem_id,
            type=self.NOTIFICATION_TYPE_SECRET_LEAK_DETECTED,
            category=self.NOTIFICATION_CATEGORY,
            priority=priority,
            title=title,
            message=message,
            data=data,
            action_url=None,
            action_buttons=action_buttons,
            is_read=False,
            is_archived=False,
            group_key=group_key,
            dedupe_key=dedupe_key,
            group_count=1,
            last_event_at=now,
        )
        self.db.add(notif)
        self.db.flush()
        return notif
