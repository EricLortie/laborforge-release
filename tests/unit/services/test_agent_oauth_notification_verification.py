"""Tests for the verification-notification surface on AgentOAuthNotificationService.

The verification flow is the parallel to the OAuth flow for non-OAuth
providers (IMAP / SMTP / app-password / API-key). Mutually exclusive
with the OAuth notifications by design — these tests pin the cases
that would silently double-notify if the wedge ever drifted:

  - oauth_status='needs_auth' + verification_status='unverified'
      → OAuth notification fires, verification skips
  - oauth_status='not_required' + verification_status='unverified'
      → verification notification fires
  - oauth_status='not_required' + verification_status='verified'
      → no notification; previous verification notifications archived
  - oauth_status='not_required' + verification_status='failed'
      → high-priority verification notification with the error

Plus the standard concerns: recipient resolution (ecosystem admins +
superusers), dedupe key stability across re-runs, dependent-agent
rollup, cleanup on resolution.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

import pytest

from modules.services.agent_oauth_notification_service import (
    AgentOAuthNotificationService,
)


# ---------------------------------------------------------------------------
# Test harness
# ---------------------------------------------------------------------------

class _SQLClause:
    """Stand-in for a SQLAlchemy BinaryExpression / In clause.

    Carries the column name in str() and exposes ``.right.value`` (for
    ``==``) or ``.right.element.clauses`` (each with ``.value`` — for
    ``.in_()``) so the existing _FakeQuery._apply matcher can read it
    the same way it reads real SQLAlchemy clauses.
    """

    def __init__(self, attr, op, value):
        self._attr = attr
        self._op = op
        if op == "in":
            self.right = SimpleNamespace(
                element=SimpleNamespace(
                    clauses=[SimpleNamespace(value=v) for v in value]
                )
            )
        else:
            self.right = SimpleNamespace(value=value)

    def __str__(self):
        return f"notifications.{self._attr} {self._op} :param"


class _SQLColumn:
    """Class-level descriptor that mimics enough of a SQLAlchemy column
    for the service's filter expressions: ``Notification.col == x`` and
    ``Notification.col.in_([...])``. Instance attributes set in
    _FakeNotification.__init__ shadow these at the row level."""

    def __init__(self, attr):
        self._attr = attr

    def __eq__(self, other):
        return _SQLClause(self._attr, "=", other)

    def __ne__(self, other):
        return _SQLClause(self._attr, "!=", other)

    def in_(self, values):
        return _SQLClause(self._attr, "in", list(values))

    def __hash__(self):
        return hash(self._attr)


class _FakeNotification:
    """Stand-in for the Notification ORM row.

    The service reads/writes these via .filter().first() patterns;
    the harness just appends to a list and lets the matcher logic
    against attribute access work directly.

    Class-level _SQLColumn descriptors cover the columns the service
    references at class scope (``Notification.ecosystem_id == ...``,
    ``Notification.type.in_(...)``). Instance attributes set via
    ``setattr`` in __init__ shadow these so per-row reads return the
    real value.
    """

    ecosystem_id = _SQLColumn("ecosystem_id")
    type = _SQLColumn("type")
    user_id = _SQLColumn("user_id")
    dedupe_key = _SQLColumn("dedupe_key")
    is_archived = _SQLColumn("is_archived")
    is_read = _SQLColumn("is_read")

    def __init__(self, **kwargs):
        for k, v in kwargs.items():
            setattr(self, k, v)
        # Use __dict__ rather than hasattr — the class-level _SQLColumn
        # descriptors above make hasattr() always return True, so a
        # plain hasattr-guarded default would never fire.
        self.__dict__.setdefault("is_read", False)
        self.__dict__.setdefault("is_archived", False)
        self.__dict__.setdefault("updated_at", None)


class _FakeDB:
    def __init__(self, *, ecosystems=None, users=None, memberships=None, agents=None, bindings=None):
        self.ecosystems = list(ecosystems or [])
        self.users = list(users or [])
        self.memberships = list(memberships or [])
        self.agents = list(agents or [])
        self.bindings = list(bindings or [])
        self.notifications: List[_FakeNotification] = []
        self.added: List[Any] = []

    def add(self, obj):
        self.added.append(obj)
        if isinstance(obj, _FakeNotification):
            self.notifications.append(obj)

    def flush(self):
        pass

    def commit(self):
        pass

    def refresh(self, obj):
        # The real Session.refresh re-reads the row from the DB. There's
        # nothing to re-read here — the fake row is already current.
        pass

    def query(self, model):
        return _FakeQuery(self, model)


class _FakeQuery:
    def __init__(self, db, model):
        self.db = db
        self.model = model
        self._filters: List[Any] = []

    def filter(self, *args):
        self._filters.extend(args)
        return self

    def join(self, *args, **kwargs):
        return self

    def order_by(self, *args):
        return self

    def first(self):
        rows = self._resolve()
        return rows[0] if rows else None

    def all(self):
        return self._resolve()

    def _resolve(self):
        name = getattr(self.model, "__name__", str(self.model))
        # Order matters: "Membership" must be checked before "User"
        # because "User" is a substring of "UserEcosystemMembership".
        if name == "Ecosystem":
            rows = list(self.db.ecosystems)
        elif "Membership" in name:
            rows = list(self.db.memberships)
        elif "User" in name:
            rows = list(self.db.users)
        elif "Agent" in name and "Binding" not in name:
            rows = list(self.db.agents)
        elif "Notification" in name:
            rows = list(self.db.notifications)
        elif "Binding" in name:
            rows = list(self.db.bindings)
        else:
            rows = []
        for clause in self._filters:
            rows = self._apply(rows, clause)
        return rows

    @staticmethod
    def _apply(rows, clause):
        text = str(clause).lower()
        try:
            right = clause.right.value
        except AttributeError:
            try:
                right = [c.value for c in clause.right.element.clauses]
            except Exception:
                right = None

        if "notifications.ecosystem_id" in text and right is not None:
            return [r for r in rows if getattr(r, "ecosystem_id", None) == right]
        if "notifications.type" in text:
            if isinstance(right, list):
                return [r for r in rows if getattr(r, "type", None) in right]
            if right is not None:
                return [r for r in rows if getattr(r, "type", None) == right]
        if "notifications.is_archived" in text:
            return [r for r in rows if getattr(r, "is_archived", False) is False]
        if "notifications.is_read" in text:
            return [r for r in rows if getattr(r, "is_read", False) is False]
        if "notifications.user_id" in text and right is not None:
            return [r for r in rows if getattr(r, "user_id", None) == right]
        if "notifications.dedupe_key" in text and right is not None:
            return [r for r in rows if getattr(r, "dedupe_key", None) == right]
        if "userecosystemmembership.ecosystem_id" in text and right is not None:
            return [r for r in rows if getattr(r, "ecosystem_id", None) == right]
        if "users.is_superuser" in text:
            return [r for r in rows if getattr(r, "is_superuser", False)]
        if "users.is_active" in text:
            return [r for r in rows if getattr(r, "is_active", True)]
        if "ecosystems.id" in text and right is not None:
            return [r for r in rows if getattr(r, "id", None) == right]
        return rows


def _make_ecosystem(*, ecosystem_id=42, slug="sonder-uncertainly"):
    return SimpleNamespace(id=ecosystem_id, slug=slug)


def _make_superuser(*, user_id=1):
    return SimpleNamespace(id=user_id, is_superuser=True, is_active=True)


def _make_provider(
    *,
    provider_id=200,
    ecosystem_id=42,
    display_name="Gmail — Test",
    provider_name="smtp",
    oauth_status="not_required",
    verification_status="unverified",
    verification_error=None,
):
    return SimpleNamespace(
        id=provider_id,
        ecosystem_id=ecosystem_id,
        display_name=display_name,
        provider_name=provider_name,
        oauth_status=oauth_status,
        verification_status=verification_status,
        verification_error=verification_error,
        oauth_user_id=None,
        connected_account=None,
    )


@pytest.fixture(autouse=True)
def patch_notification_class(monkeypatch):
    """Make the service's ``Notification`` import return our fake so
    constructor calls create _FakeNotification instances instead of
    SQLAlchemy rows."""
    monkeypatch.setattr(
        "modules.services.agent_oauth_notification_service.Notification",
        _FakeNotification,
    )


# ===========================================================================
# The mutual-exclusion contract: OAuth blocks → verification skips
# ===========================================================================

class TestOAuthVsVerificationMutex:

    def test_oauth_blocked_provider_skips_verification_notification(self):
        """A provider in OAuth-blocked state (needs_auth/expired/error)
        owns the notification surface — verification stays silent."""
        eco = _make_ecosystem()
        superuser = _make_superuser()
        db = _FakeDB(ecosystems=[eco], users=[superuser])
        svc = AgentOAuthNotificationService(db, eco.id)

        provider = _make_provider(
            oauth_status="needs_auth",       # OAuth-blocked
            verification_status="unverified" # would normally fire verification
        )
        created = svc.sync_provider_verification_notifications(
            provider_type="email", provider=provider,
        )
        assert created == []
        # Also: no _FakeNotification rows added.
        assert db.notifications == []

    @pytest.mark.parametrize("oauth_state", ["needs_auth", "expired", "error"])
    def test_all_oauth_blocking_states_skip_verification(self, oauth_state):
        eco = _make_ecosystem()
        superuser = _make_superuser()
        db = _FakeDB(ecosystems=[eco], users=[superuser])
        svc = AgentOAuthNotificationService(db, eco.id)
        provider = _make_provider(
            oauth_status=oauth_state,
            verification_status="unverified",
        )
        assert svc.sync_provider_verification_notifications(
            provider_type="email", provider=provider,
        ) == []

    @pytest.mark.parametrize("oauth_state", ["not_required", "authenticated", "connected"])
    def test_non_oauth_blocking_states_allow_verification(self, oauth_state):
        """When OAuth isn't the blocking issue (not_required / already
        authenticated), verification notifications can fire if the
        verification_status calls for it."""
        eco = _make_ecosystem()
        superuser = _make_superuser()
        db = _FakeDB(ecosystems=[eco], users=[superuser])
        svc = AgentOAuthNotificationService(db, eco.id)
        provider = _make_provider(
            oauth_status=oauth_state,
            verification_status="unverified",
        )
        created = svc.sync_provider_verification_notifications(
            provider_type="email", provider=provider,
        )
        assert len(created) >= 1


# ===========================================================================
# Status-based notification firing
# ===========================================================================

class TestVerificationStatusFiring:

    def test_unverified_fires_normal_priority_notification(self):
        eco = _make_ecosystem()
        superuser = _make_superuser()
        db = _FakeDB(ecosystems=[eco], users=[superuser])
        svc = AgentOAuthNotificationService(db, eco.id)
        provider = _make_provider(verification_status="unverified")
        created = svc.sync_provider_verification_notifications(
            provider_type="email", provider=provider,
        )
        assert len(created) == 1
        notif = created[0]
        assert notif.priority == "normal"
        assert "Verify Connection" in notif.title

    def test_failed_fires_high_priority_notification_with_error(self):
        eco = _make_ecosystem()
        superuser = _make_superuser()
        db = _FakeDB(ecosystems=[eco], users=[superuser])
        svc = AgentOAuthNotificationService(db, eco.id)
        provider = _make_provider(
            verification_status="failed",
            verification_error="IMAP LOGIN failed: Invalid credentials",
        )
        created = svc.sync_provider_verification_notifications(
            provider_type="email", provider=provider,
        )
        assert len(created) == 1
        notif = created[0]
        assert notif.priority == "high"
        assert "Connection Failed" in notif.title
        assert "Invalid credentials" in notif.message
        assert notif.data["verification_error"] == "IMAP LOGIN failed: Invalid credentials"

    def test_verified_archives_existing_and_creates_no_new(self):
        eco = _make_ecosystem()
        superuser = _make_superuser()
        # Pre-existing verification notification from a prior sync
        existing = _FakeNotification(
            user_id=superuser.id,
            ecosystem_id=eco.id,
            type=AgentOAuthNotificationService.NOTIFICATION_TYPE_PROVIDER_VERIFICATION_REQUIRED,
            data={"provider_type": "email", "provider_id": 200},
        )
        db = _FakeDB(ecosystems=[eco], users=[superuser])
        db.notifications.append(existing)
        svc = AgentOAuthNotificationService(db, eco.id)
        provider = _make_provider(verification_status="verified")
        created = svc.sync_provider_verification_notifications(
            provider_type="email", provider=provider,
        )
        assert created == []
        # Existing notification got archived.
        assert existing.is_archived is True


# ===========================================================================
# Cleanup helper
# ===========================================================================

class TestCleanup:

    def test_cleanup_archives_both_notification_types(self):
        eco = _make_ecosystem()
        db = _FakeDB(ecosystems=[eco])
        # Two pre-existing notifications: one provider-level, one
        # agent-blocked. Cleanup should archive both.
        provider_notif = _FakeNotification(
            user_id=1, ecosystem_id=eco.id,
            type=AgentOAuthNotificationService.NOTIFICATION_TYPE_PROVIDER_VERIFICATION_REQUIRED,
            data={"provider_type": "email", "provider_id": 200},
        )
        agent_notif = _FakeNotification(
            user_id=1, ecosystem_id=eco.id,
            type=AgentOAuthNotificationService.NOTIFICATION_TYPE_PROVIDER_AGENT_VERIFICATION_BLOCKED,
            data={"provider_type": "email", "provider_id": 200, "agent_id": 10},
        )
        db.notifications.extend([provider_notif, agent_notif])

        svc = AgentOAuthNotificationService(db, eco.id)
        count = svc.cleanup_provider_verification_notifications(
            provider_type="email", provider_id=200,
        )
        assert count == 2
        assert provider_notif.is_archived is True
        assert agent_notif.is_archived is True

    def test_cleanup_doesnt_touch_other_providers_notifications(self):
        eco = _make_ecosystem()
        db = _FakeDB(ecosystems=[eco])
        own_notif = _FakeNotification(
            user_id=1, ecosystem_id=eco.id,
            type=AgentOAuthNotificationService.NOTIFICATION_TYPE_PROVIDER_VERIFICATION_REQUIRED,
            data={"provider_type": "email", "provider_id": 200},
        )
        other_notif = _FakeNotification(
            user_id=1, ecosystem_id=eco.id,
            type=AgentOAuthNotificationService.NOTIFICATION_TYPE_PROVIDER_VERIFICATION_REQUIRED,
            data={"provider_type": "email", "provider_id": 999},  # different provider
        )
        db.notifications.extend([own_notif, other_notif])

        svc = AgentOAuthNotificationService(db, eco.id)
        svc.cleanup_provider_verification_notifications(
            provider_type="email", provider_id=200,
        )
        assert own_notif.is_archived is True
        assert other_notif.is_archived is False


# ===========================================================================
# Action button + URL composition
# ===========================================================================

class TestActionButtons:

    def test_email_provider_gets_verify_action_button(self):
        eco = _make_ecosystem()
        superuser = _make_superuser()
        db = _FakeDB(ecosystems=[eco], users=[superuser])
        svc = AgentOAuthNotificationService(db, eco.id)
        provider = _make_provider(verification_status="unverified")
        created = svc.sync_provider_verification_notifications(
            provider_type="email", provider=provider,
        )
        notif = created[0]
        # Action buttons should include both the verify-action POST
        # and the settings-page navigation.
        labels = [b.get("label") for b in (notif.action_buttons or [])]
        assert "Verify Connection" in labels

    def test_verify_action_url_is_email_provider_endpoint(self):
        eco = _make_ecosystem()
        superuser = _make_superuser()
        db = _FakeDB(ecosystems=[eco], users=[superuser])
        svc = AgentOAuthNotificationService(db, eco.id)
        provider = _make_provider(provider_id=200, verification_status="unverified")
        created = svc.sync_provider_verification_notifications(
            provider_type="email", provider=provider,
        )
        notif = created[0]
        # Action_url points at the verify endpoint we'll add next.
        assert notif.action_url == "/api/email-providers/200/verify"


# ===========================================================================
# Dedupe key stability
# ===========================================================================

class TestDedupeKey:

    def test_status_change_changes_dedupe_key(self):
        """If verification flips from 'unverified' to 'failed', the
        dedupe_key changes so the new notification doesn't update the
        old row in place. This matters because 'failed' is a stronger
        signal — the operator should see a fresh unread item, not a
        silently-mutated row."""
        eco = _make_ecosystem()
        superuser = _make_superuser()
        db = _FakeDB(ecosystems=[eco], users=[superuser])
        svc = AgentOAuthNotificationService(db, eco.id)

        # First sync: unverified.
        provider = _make_provider(provider_id=200, verification_status="unverified")
        first = svc.sync_provider_verification_notifications(
            provider_type="email", provider=provider,
        )

        # Second sync: failed.
        provider.verification_status = "failed"
        provider.verification_error = "boom"
        second = svc.sync_provider_verification_notifications(
            provider_type="email", provider=provider,
        )

        first_dedupe = first[0].dedupe_key
        second_dedupe = second[0].dedupe_key
        assert first_dedupe != second_dedupe
        # And the failed-state dedupe key carries the status marker so
        # operators querying for failed-only items can filter cleanly.
        assert "failed" in second_dedupe
