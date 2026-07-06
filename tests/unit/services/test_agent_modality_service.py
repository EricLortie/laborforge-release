"""Unit tests for the DB-bound modality resolver.

The pure gating logic is covered in tests/unit/agents/test_modality_registry.py;
here we verify the service correctly *gathers* signals (declared capabilities,
tool-surface capabilities, fusion grant, voice config) and threads them into the
pure evaluator. External lookups are monkeypatched so no DB is required.
"""
from types import SimpleNamespace

import pytest

from modules.services import agent_modality_service as svc


def _agent(**kw):
    base = dict(id=1, ecosystem_id=1, capabilities=[], settings={})
    base.update(kw)
    return SimpleNamespace(**base)


def _by_key(results):
    return {r["key"]: r for r in results}


@pytest.fixture
def patched(monkeypatch):
    """Patch the service's external dependencies; tests tune the return values."""
    state = {"surface_caps": set(), "fusion": False, "resolve_error": None, "surface": ["t"]}

    class FakeResolver:
        def __init__(self, db):
            pass

        def resolve(self, agent, *, ecosystem_id=None):
            return SimpleNamespace(error=state["resolve_error"], surface=state["surface"])

    import modules.snapshots.agent_resolvers as resolvers_mod
    import modules.providers.fusion as fusion_mod

    monkeypatch.setattr(resolvers_mod, "AgentToolResolver", FakeResolver)
    monkeypatch.setattr(fusion_mod, "agent_has_fusion_grant", lambda agent: state["fusion"])
    # Bypass the MCPDiscoveredTool query — feed surface caps directly.
    monkeypatch.setattr(svc, "_surface_capabilities", lambda db, surface: state["surface_caps"])
    return state


class TestResolveAgentModalities:
    def test_declared_capability_backed_by_surface_enables_tool_modality(self, patched):
        patched["surface_caps"] = {"media.generate_image"}
        agent = _agent(capabilities=["media.generate_image"])
        res = _by_key(svc.resolve_agent_modalities(None, agent, ecosystem_id=1))
        assert res["generate_image"]["enabled"] is True
        assert res["generate_image"]["surface_verified"] is True

    def test_declared_without_tool_is_disabled(self, patched):
        patched["surface_caps"] = set()
        agent = _agent(capabilities=["media.generate_image"])
        res = _by_key(svc.resolve_agent_modalities(None, agent, ecosystem_id=1))
        assert res["generate_image"]["enabled"] is False
        assert res["generate_image"]["reason"] == "no_tool"

    def test_resolver_error_falls_back_to_declared(self, patched):
        # When tool resolution errors, surface_caps stays None → declared-only.
        patched["resolve_error"] = "boom"
        agent = _agent(capabilities=["media.generate_image"])
        res = _by_key(svc.resolve_agent_modalities(None, agent, ecosystem_id=1))
        assert res["generate_image"]["enabled"] is True
        assert res["generate_image"]["surface_verified"] is False

    def test_fusion_grant_enables_deliberation(self, patched):
        patched["fusion"] = True
        res = _by_key(svc.resolve_agent_modalities(None, _agent(), ecosystem_id=1))
        assert res["deliberate"]["enabled"] is True

    def test_voice_config_enables_voice(self, patched):
        agent = _agent(settings={"voice": {"provider": "x"}})
        res = _by_key(svc.resolve_agent_modalities(None, agent, ecosystem_id=1))
        assert res["voice"]["enabled"] is True

    def test_no_voice_config_disables_voice(self, patched):
        res = _by_key(svc.resolve_agent_modalities(None, _agent(settings={}), ecosystem_id=1))
        assert res["voice"]["enabled"] is False

    def test_chat_always_present(self, patched):
        res = _by_key(svc.resolve_agent_modalities(None, _agent(), ecosystem_id=1))
        assert res["chat"]["enabled"] is True

    def test_voice_available_handles_bad_settings(self):
        # _voice_available must tolerate non-dict settings.
        assert svc._voice_available(SimpleNamespace(settings=None)) is False
        assert svc._voice_available(SimpleNamespace(settings="nope")) is False
        assert svc._voice_available(SimpleNamespace(settings={"voice": {"a": 1}})) is True


def test_surface_capability_query_columns_exist():
    """_surface_capabilities queries MCPDiscoveredTool.tool_name + .capabilities.

    The other tests mock _surface_capabilities, so they can't catch a wrong
    column name — which once made the query raise AttributeError, get swallowed
    by the function's fail-soft except, and silently disable the tool-surface
    gate for every agent. A schema rename must break loudly here instead.
    """
    from modules.models import MCPDiscoveredTool

    assert hasattr(MCPDiscoveredTool, "tool_name")
    assert hasattr(MCPDiscoveredTool, "capabilities")
