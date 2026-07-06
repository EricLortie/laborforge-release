"""Tests for the policy-change notification surface.

The notification is created by ``AgentConsentNotificationService.
create_policy_change_notification`` when the access-policy PUT
endpoint stages a deferred change. The notification lands on the
agent's surface (user_id=None, addressed to the agent) so the
affected agent sees the request before the lock-in window elapses.

Coverage:

1. Shape — title / message / data fields the agent's notification
   surface depends on.
2. Group + dedupe keys — multiple changes for one agent collapse;
   re-requesting the same change_id doesn't double-notify.
3. Audience — user_id=None (addressed to agent), agent_id present
   in data for the agent surface to filter.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, List

import pytest


class _FakeAgent:
    def __init__(self, agent_id=11, slug="edge", name="EDGE", ecosystem_id=42):
        self.id = agent_id
        self.slug = slug
        self.name = name
        self.ecosystem_id = ecosystem_id
        self.ecosystem = SimpleNamespace(slug="polygone")


class _FakeDB:
    def __init__(self):
        self.added: List[Any] = []
        self.committed = 0

    def add(self, obj):
        self.added.append(obj)

    def commit(self):
        self.committed += 1


def _entry():
    return {
        "change_id": "abc-123",
        "fields": {"chat_policy": "rate_limited"},
        "current_values": {"chat_policy": "disabled"},
        "requested_at": "2026-06-01T12:00:00+00:00",
        "lock_in_at": "2026-06-08T12:00:00+00:00",
        "requested_by_user_id": 99,
        "status": "pending",
    }


class TestCreatePolicyChangeNotification:
    def test_notification_addressed_to_agent_not_user(self):
        from modules.services.agent_consent_notification_service import (
            AgentConsentNotificationService,
        )
        db = _FakeDB()
        svc = AgentConsentNotificationService(db)
        agent = _FakeAgent()
        svc.create_policy_change_notification(
            agent=agent,
            change_entry=_entry(),
            initiating_user_id=99,
        )
        notif = db.added[0]
        # The agent is the audience; user_id stays None.
        assert notif.user_id is None
        # agent_id is in data so the agent surface can filter.
        assert notif.data["agent_id"] == agent.id

    def test_notification_carries_change_id_and_fields(self):
        from modules.services.agent_consent_notification_service import (
            AgentConsentNotificationService,
        )
        db = _FakeDB()
        svc = AgentConsentNotificationService(db)
        svc.create_policy_change_notification(
            agent=_FakeAgent(),
            change_entry=_entry(),
            initiating_user_id=99,
        )
        notif = db.added[0]
        assert notif.data["change_id"] == "abc-123"
        assert notif.data["fields"] == {"chat_policy": "rate_limited"}
        assert notif.data["current_values"] == {"chat_policy": "disabled"}
        assert notif.data["lock_in_at"] == "2026-06-08T12:00:00+00:00"

    def test_message_describes_proposed_change(self):
        from modules.services.agent_consent_notification_service import (
            AgentConsentNotificationService,
        )
        db = _FakeDB()
        svc = AgentConsentNotificationService(db)
        svc.create_policy_change_notification(
            agent=_FakeAgent(),
            change_entry=_entry(),
            initiating_user_id=99,
        )
        notif = db.added[0]
        msg = notif.message
        assert "chat_policy" in msg
        assert "disabled" in msg
        assert "rate_limited" in msg
        # Names the lock-in time so the agent knows the deadline.
        assert "2026-06-08T12:00:00" in msg
        # References the MCP tool the agent can call.
        assert "comment_on_my_policy_change" in msg

    def test_group_key_per_agent_collapses_multiple_changes(self):
        """Multiple pending changes on the same agent should collapse
        into one visible notification entry — operator-bulk changes
        shouldn't spam the agent surface."""
        from modules.services.agent_consent_notification_service import (
            AgentConsentNotificationService,
        )
        db = _FakeDB()
        svc = AgentConsentNotificationService(db)
        agent = _FakeAgent()
        e1 = _entry()
        e2 = dict(_entry(), change_id="xyz-999")
        svc.create_policy_change_notification(
            agent=agent, change_entry=e1, initiating_user_id=99,
        )
        svc.create_policy_change_notification(
            agent=agent, change_entry=e2, initiating_user_id=99,
        )
        # Both notifications share a group_key.
        assert db.added[0].group_key == db.added[1].group_key
        assert agent.id == db.added[0].data["agent_id"]
        # Different dedupe keys (per-change), so neither is dropped.
        assert db.added[0].dedupe_key != db.added[1].dedupe_key

    def test_dedupe_key_includes_change_id(self):
        from modules.services.agent_consent_notification_service import (
            AgentConsentNotificationService,
        )
        db = _FakeDB()
        svc = AgentConsentNotificationService(db)
        svc.create_policy_change_notification(
            agent=_FakeAgent(),
            change_entry=_entry(),
            initiating_user_id=99,
        )
        notif = db.added[0]
        assert "abc-123" in notif.dedupe_key

    def test_action_buttons_link_to_agent_access_policy_tab(self):
        from modules.services.agent_consent_notification_service import (
            AgentConsentNotificationService,
        )
        db = _FakeDB()
        svc = AgentConsentNotificationService(db)
        svc.create_policy_change_notification(
            agent=_FakeAgent(),
            change_entry=_entry(),
            initiating_user_id=99,
        )
        notif = db.added[0]
        buttons = notif.action_buttons
        assert len(buttons) >= 1
        review_button = buttons[0]
        assert "access-policy" in review_button["url"]

    def test_notification_type_is_policy_change_requested(self):
        from modules.services.agent_consent_notification_service import (
            AgentConsentNotificationService,
        )
        db = _FakeDB()
        svc = AgentConsentNotificationService(db)
        svc.create_policy_change_notification(
            agent=_FakeAgent(),
            change_entry=_entry(),
            initiating_user_id=99,
        )
        notif = db.added[0]
        assert notif.type == AgentConsentNotificationService.NOTIFICATION_TYPE_POLICY_CHANGE_REQUESTED
        assert notif.category == AgentConsentNotificationService.NOTIFICATION_CATEGORY
