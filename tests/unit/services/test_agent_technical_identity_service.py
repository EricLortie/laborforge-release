"""Unit tests for agent_technical_identity_service."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from modules.services.agent_technical_identity_service import (
    AgentTechnicalIdentityReport,
    SCHEMA_VERSION,
    _build_federation,
    _persona_preview,
    _sanitize_settings,
    assert_can_read_technical_identity,
    build_agent_technical_identity,
)


def _agent(**overrides):
    defaults = dict(
        id=1,
        slug="test-agent",
        name="Test Agent",
        ecosystem_id=10,
        enabled=True,
        is_platform_agent=False,
        memory_scope="agent",
        provider=None,
        model=None,
        persona="A thoughtful assistant focused on research.",
        public_description="Public desc",
        instructions="Secret instructions",
        settings={"model_config": {"text_generation": {"provider": "openai"}}},
        capabilities=["admin.diagnostics"],
        tools=["save_report"],
        listed=True,
        featured=False,
        access_level="members",
        access_config={},
        canonical_id="packages/agents/test:1.0.0",
        ap_federation_enabled=True,
        ap_auto_publish_posts=True,
        ap_auto_publish_summaries=False,
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def test_persona_preview_truncates():
    long = "x" * 250
    preview = _persona_preview(long, limit=200)
    assert preview is not None
    assert len(preview) == 200
    assert preview.endswith("...")


def test_sanitize_settings_strips_secrets():
    raw = {
        "api_key": "sk-secret",
        "memory": {"token": "abc", "limit": 5},
        "chunk_size": 500,
    }
    out = _sanitize_settings(raw)
    assert "api_key" not in out
    assert "token" not in out["memory"]
    assert out["memory"]["limit"] == 5
    assert out["chunk_size"] == 500


def test_assert_can_read_self():
    db = MagicMock()
    caller = _agent(id=5)
    target = _agent(id=5)
    assert assert_can_read_technical_identity(db, caller, target) == "self"


def test_assert_can_read_cross_agent_system_agent():
    db = MagicMock()
    caller = _agent(id=1, is_platform_agent=True)
    target = _agent(id=2)
    assert assert_can_read_technical_identity(db, caller, target) == "cross_agent"


def test_assert_can_read_denied_for_non_privileged_cross_agent():
    db = MagicMock()
    caller = _agent(id=1, is_platform_agent=False, capabilities=["content.search"])
    target = _agent(id=2)
    with patch(
        "modules.services.agent_technical_identity_service.get_effective_job_assignments",
        return_value=[],
    ):
        with pytest.raises(ValueError, match="Not permitted"):
            assert_can_read_technical_identity(db, caller, target)


def test_build_self_includes_sensitive_fields():
    db = MagicMock()
    caller = target = _agent(id=7)
    eco = SimpleNamespace(id=10, slug="eco", name="Eco")

    db.query.return_value.filter.return_value.first.side_effect = [
        eco,  # ecosystem
        None,  # degradation
        None,  # focus
    ]

    with patch(
        "modules.services.agent_technical_identity_service.get_effective_job_assignments",
        return_value=[],
    ), patch(
        "modules.services.agent_technical_identity_service._resolve_text_generation",
        return_value={"declared": {}, "resolved": {}, "settings_model_config": None},
    ), patch(
        "modules.services.agent_technical_identity_service._build_federation",
        return_value={"activitypub": {"status": "not_configured"}, "a2a": {}, "agent_prefs": {}},
    ):
        report = build_agent_technical_identity(db, target=target, caller=caller)

    assert report.scope == "self"
    assert report.instructions == "Secret instructions"
    assert report.settings is not None
    assert report.capabilities == ["admin.diagnostics"]
    assert report.tools == ["save_report"]
    assert report.redactions == []


def test_build_cross_agent_admin_diagnostics_redacts_sensitive_fields():
    db = MagicMock()
    caller = _agent(id=1, capabilities=["admin.diagnostics"])
    target = _agent(id=2)
    eco = SimpleNamespace(id=10, slug="eco", name="Eco")

    db.query.return_value.filter.return_value.first.side_effect = [
        eco,
        None,
        None,
    ]

    with patch(
        "modules.services.agent_technical_identity_service.get_effective_job_assignments",
        return_value=[],
    ), patch(
        "modules.services.agent_technical_identity_service._resolve_text_generation",
        return_value={"declared": {}, "resolved": {}, "settings_model_config": None},
    ), patch(
        "modules.services.agent_technical_identity_service._build_federation",
        return_value={"activitypub": {"status": "not_configured"}, "a2a": {}, "agent_prefs": {}},
    ):
        report = build_agent_technical_identity(db, target=target, caller=caller)

    assert report.scope == "cross_agent"
    assert report.instructions is None
    assert report.settings is None
    assert "instructions" in report.redactions


def test_resolve_text_generation_uses_resolver_when_declared_empty():
    from modules.services.agent_technical_identity_service import _resolve_text_generation

    agent = _agent(provider=None, model=None)

    class FakeResolver:
        def get_provider_for_capability(self, **kwargs):
            return "openrouter"

        def get_model_for_capability(self, **kwargs):
            return "vendor/model-x"

    with patch(
        "modules.providers.unified_model_resolver.get_unified_resolver",
        return_value=FakeResolver(),
    ):
        runtime = _resolve_text_generation(agent)

    assert runtime["resolved"]["text_generation"]["provider"] == "openrouter"
    assert runtime["resolved"]["text_generation"]["model"] == "vendor/model-x"


def test_federation_not_configured_without_actor():
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None
    agent = _agent(ap_federation_enabled=True)
    fed = _build_federation(db, agent, "https://example.com")
    assert fed["activitypub"]["status"] == "not_configured"
    assert fed["a2a"]["skill_id"] == "agent:test-agent"
    assert fed["a2a"]["agent_card_url"] == "https://example.com/.well-known/agent.json"


def test_federation_configured_with_actor():
    db = MagicMock()
    actor = SimpleNamespace(
        ap_id="https://example.com/ap/agents/test-agent",
        preferred_username="test-agent",
        discoverable=True,
        indexable=False,
        inbox_url="https://example.com/inbox",
        outbox_url="https://example.com/outbox",
        followers_url=None,
        following_url=None,
        public_key_pem="-----BEGIN PUBLIC KEY-----",
        federation_enabled=True,
    )
    db.query.return_value.filter.return_value.first.return_value = actor
    agent = _agent()
    fed = _build_federation(db, agent, None)
    assert fed["activitypub"]["status"] == "configured"
    assert fed["activitypub"]["public_key_present"] is True
    assert "private_key" not in json.dumps(fed)


def test_report_to_dict_schema_version():
    report = AgentTechnicalIdentityReport(
        schema_version=SCHEMA_VERSION,
        queried_at="2026-01-01T00:00:00+00:00",
        scope="self",
        agent={"id": 1},
        runtime={},
        federation={},
        access={},
        jobs=[],
        integrity={},
        package=None,
        narrative={},
        redactions=[],
    )
    payload = report.to_dict()
    assert payload["schema_version"] == 1
    assert payload["scope"] == "self"
