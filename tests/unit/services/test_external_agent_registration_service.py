from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.models import PendingAgentInvite
from modules.services.external_agent_registration_service import (
    ExternalAgentRegistrationService,
    STATUS_DENIED,
    STATUS_PENDING_REVIEW,
)


class _FakeQuery:
    def __init__(self, *, first_result=None, count_result=0):
        self._first_result = first_result
        self._count_result = count_result

    def filter(self, *args, **kwargs):
        return self

    def count(self):
        return self._count_result

    def first(self):
        return self._first_result


class _FakeDB:
    def __init__(self, *, pending_count=0):
        self.pending_count = pending_count
        self.added = []

    def query(self, model):
        if model is PendingAgentInvite:
            return _FakeQuery(count_result=self.pending_count)
        return _FakeQuery()

    def add(self, value):
        self.added.append(value)

    def commit(self):
        return None

    def refresh(self, _value):
        return None


def _policy(**overrides):
    base = {
        "enabled": True,
        "mode": "hybrid",
        "default_profile": "restricted_participant",
        "default_categories": ["read"],
        "default_allowed_mcp_servers": ["search", "content"],
        "default_tool_policy": {"mode": "inherit", "allowed_tools": [], "denied_tools": []},
        "default_rate_limits": {"rpm": 15, "rph": 250},
        "self_serve": {
            "enabled": True,
            "requires_human_approval": True,
            "require_verification": False,
            "daily_limit": 25,
            "allowed_agent_types": [],
            "allowed_domains": [],
            "blocked_domains": [],
        },
        "limits": {"rpm": 15, "rph": 250, "max_concurrent_actions": 1, "tool_calls_per_minute": 120},
        "review": {"auto_approve_rules": [], "risk_scoring_enabled": True, "escalation_behavior": "require_human"},
    }
    base.update(overrides)
    return base


def test_build_effective_access_policy_intersects_requested_scope():
    service = ExternalAgentRegistrationService(MagicMock())

    result = service.build_effective_access_policy(
        policy=_policy(),
        requested_categories=["read", "admin"],
        requested_mcp_servers=["content", "security"],
        requested_tool_policy={"mode": "allowlist", "allowed_tools": ["search_public_web"]},
    )

    assert result["categories"] == ["read"]
    assert result["allowed_mcp_servers"] == ["content"]
    assert result["tool_policy"]["mode"] == "allowlist"
    assert result["tool_policy"]["allowed_tools"] == ["search_public_web"]


def test_validate_self_serve_registration_blocked_when_creation_disabled():
    service = ExternalAgentRegistrationService(MagicMock())
    service._agent_creation_enabled = lambda _ecosystem_id: False  # type: ignore[method-assign]

    ok, code, message = service.validate_self_serve_registration(
        ecosystem=SimpleNamespace(id=2, slug="brand", name="Brand"),
        agent_name="Scout Agent",
        contact_email="agent@example.com",
        agent_endpoint=None,
    )

    assert ok is False
    assert code == "creation_disabled"
    assert "platform policy" in (message or "").lower()


def test_create_self_serve_request_records_pending_review_reason(monkeypatch):
    db = _FakeDB()
    service = ExternalAgentRegistrationService(db)
    monkeypatch.setattr(service, "get_agent_policy", lambda _ecosystem_id: _policy())
    monkeypatch.setattr(service, "log_event", lambda **kwargs: None)

    ecosystem = SimpleNamespace(id=7, slug="brand", name="Brand")
    invite = service.create_self_serve_request(
        ecosystem=ecosystem,
        agent_name="Scout Agent",
        contact_email="agent@example.com",
        agent_endpoint=None,
        requested_categories=["read"],
        requested_mcp_servers=["search"],
    )

    assert invite.status == STATUS_PENDING_REVIEW
    assert invite.registration_context["decision"]["reason"] == "approval_required"
    assert invite.registration_context["offered_mcp_servers"] == ["search"]
    assert invite.offered_categories == ["read"]


def test_review_request_denial_records_reason():
    db = _FakeDB()
    service = ExternalAgentRegistrationService(db)
    service.log_event = lambda **kwargs: None
    invite = PendingAgentInvite(
        id=12,
        ecosystem_id=5,
        # Test only exercises status-transition + context bookkeeping; supply
        # a placeholder hash to satisfy the NOT NULL constraint.
        registration_token_hash="placeholder-hash",
        status=STATUS_PENDING_REVIEW,
        registration_context={"source": "self_serve", "policy_snapshot": _policy(), "decision": {"status": STATUS_PENDING_REVIEW}},
    )
    reviewer = SimpleNamespace(id=77)

    reviewed = service.review_request(invite=invite, reviewer=reviewer, approve=False, note="manual_denial")

    assert reviewed.status == STATUS_DENIED
    assert reviewed.registration_context["decision"]["status"] == STATUS_DENIED
    assert reviewed.registration_context["decision"]["reason"] == "manual_denial"
    assert reviewed.registration_context["reviewed_by_user_id"] == 77


def test_create_self_serve_request_denial_logs_reason(monkeypatch):
    service = ExternalAgentRegistrationService(MagicMock())
    captured = {}

    monkeypatch.setattr(
        service,
        "validate_self_serve_registration",
        lambda **kwargs: (False, "blocked_domain", "Domain is blocked"),
    )
    monkeypatch.setattr(service, "log_event", lambda **kwargs: captured.update(kwargs))

    with pytest.raises(ValueError, match="Domain is blocked"):
        service.create_self_serve_request(
            ecosystem=SimpleNamespace(id=1, slug="brand", name="Brand"),
            agent_name="Blocked Agent",
            contact_email="agent@blocked.example",
            agent_endpoint=None,
        )

    assert captured["success"] is False
    assert captured["error_code"] == "blocked_domain"
