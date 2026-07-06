"""Unit tests for PresenceService's pure resolution logic (no DB).

Covers the green/yellow/red agent chat-status tiers and the human
online/away/offline timing. These exercise the real model-attribute reads
(`agent.enabled`, `agent.lifecycle_status`, `agent.chat_policy`,
`presence.open_to_chat`, `presence.status`, `degradation.status`) via stubs,
so an attribute rename surfaces here. Privacy gating in
``resolve_user_presence`` is DB-backed and covered at the API/integration layer.
"""

from datetime import timedelta
from types import SimpleNamespace

from modules.services.presence_service import (
    AGENT_CHAT_AVAILABLE,
    AGENT_CHAT_RESTRICTED,
    AGENT_CHAT_UNAVAILABLE,
    HUMAN_AWAY,
    HUMAN_OFFLINE,
    HUMAN_ONLINE,
    PresenceService,
    _utcnow,
)


def _svc() -> PresenceService:
    svc = PresenceService(db=None, ecosystem_id=1)
    # Bypass the DB-backed cascading config with the documented defaults.
    svc._config = {
        "human_online_timeout_seconds": 120,
        "human_away_timeout_seconds": 900,
        "show_last_seen": True,
        "snapshot_agent_limit": 100,
    }
    return svc


def _agent(**kw):
    base = dict(
        id=1, name="A", slug="a", ecosystem_id=1,
        enabled=True, lifecycle_status="active", chat_policy="open",
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _deg(status, reason="reason"):
    return SimpleNamespace(status=status, reason=reason)


def _pres(**kw):
    base = dict(open_to_chat=True, status="active")
    base.update(kw)
    return SimpleNamespace(**base)


class TestAgentChatStatus:
    def test_disabled_agent_is_red(self):
        assert _svc()._compute_agent_chat_status(_agent(enabled=False), _pres(), None, None)[:2] == (
            AGENT_CHAT_UNAVAILABLE, "red")

    def test_inactive_lifecycle_is_red(self):
        assert _svc()._compute_agent_chat_status(_agent(lifecycle_status="archived"), _pres(), None, None)[:2] == (
            AGENT_CHAT_UNAVAILABLE, "red")

    def test_chat_policy_disabled_is_red(self):
        assert _svc()._compute_agent_chat_status(_agent(chat_policy="disabled"), _pres(), None, None)[:2] == (
            AGENT_CHAT_UNAVAILABLE, "red")

    def test_agent_degradation_disabled_is_red(self):
        assert _svc()._compute_agent_chat_status(_agent(), _pres(), _deg("disabled"), None)[:2] == (
            AGENT_CHAT_UNAVAILABLE, "red")

    def test_ecosystem_maintenance_is_red(self):
        assert _svc()._compute_agent_chat_status(_agent(), _pres(), None, _deg("maintenance"))[:2] == (
            AGENT_CHAT_UNAVAILABLE, "red")

    def test_not_open_to_chat_is_red(self):
        assert _svc()._compute_agent_chat_status(_agent(), _pres(open_to_chat=False), None, None)[:2] == (
            AGENT_CHAT_UNAVAILABLE, "red")

    def test_members_only_policy_is_yellow(self):
        assert _svc()._compute_agent_chat_status(_agent(chat_policy="members_only"), _pres(), None, None)[:2] == (
            AGENT_CHAT_RESTRICTED, "yellow")

    def test_agent_degraded_is_yellow(self):
        assert _svc()._compute_agent_chat_status(_agent(), _pres(), _deg("degraded"), None)[:2] == (
            AGENT_CHAT_RESTRICTED, "yellow")

    def test_no_presence_signal_is_yellow(self):
        assert _svc()._compute_agent_chat_status(_agent(), None, None, None)[:2] == (
            AGENT_CHAT_RESTRICTED, "yellow")

    def test_busy_presence_is_yellow(self):
        assert _svc()._compute_agent_chat_status(_agent(), _pres(status="busy"), None, None)[:2] == (
            AGENT_CHAT_RESTRICTED, "yellow")

    def test_healthy_open_active_is_green(self):
        assert _svc()._compute_agent_chat_status(_agent(), _pres(), _deg("healthy"), _deg("healthy"))[:2] == (
            AGENT_CHAT_AVAILABLE, "green")


class TestHumanState:
    def test_none_is_offline(self):
        assert _svc()._human_state_from_activity(None) == HUMAN_OFFLINE

    def test_recent_is_online(self):
        assert _svc()._human_state_from_activity(_utcnow() - timedelta(seconds=30)) == HUMAN_ONLINE

    def test_minutes_is_away(self):
        assert _svc()._human_state_from_activity(_utcnow() - timedelta(minutes=5)) == HUMAN_AWAY

    def test_hours_is_offline(self):
        assert _svc()._human_state_from_activity(_utcnow() - timedelta(hours=2)) == HUMAN_OFFLINE
