"""Unit tests for InstinctService.invoke_instinct with a stubbed LLM.

No DB and no real LLM: the agent resolver and the lazily-imported provider /
config / resolver / emitter functions are monkeypatched, so these exercise the
reflex path's control flow (resolution, prompt build, parse, validate, audit)
in isolation.
"""

import types

import pytest

from modules.services import instinct_service as svc


class FakeAgent:
    def __init__(self, **kw):
        self.id = 1
        self.slug = "gonogo"
        self.enabled = True
        self.ecosystem_id = 1
        self.is_platform_agent = True
        self.persona = "persona"
        self.instructions = "instructions"
        self.provider = "openrouter"
        self.model = "vendor/model"
        self.tags = ["instinct"]
        self.settings = {"instinct": {"kind": "gonogo", "reflex": True, "tier": "background"}}
        for k, v in kw.items():
            setattr(self, k, v)


class FakeLLM:
    def __init__(self, out):
        self._out = out

    def chat(self, messages):
        return self._out


@pytest.fixture
def patched(monkeypatch):
    """Patch everything invoke_instinct lazily imports, except the agent."""
    import modules.cascading_config as cc
    import modules.providers.unified_model_resolver as umr
    import modules.timeline.emitters as em

    monkeypatch.setattr(
        cc, "CascadingConfigManager",
        lambda db: types.SimpleNamespace(get_all_settings_for_ecosystem=lambda e: {}),
    )
    fake_resolver = types.SimpleNamespace(
        resolve_tier_override=lambda e, a, t: ("openrouter", "vendor/cheap"),
        get_provider_for_capability=lambda *a, **k: "openrouter",
        get_model_for_capability=lambda *a, **k: "vendor/cheap",
    )
    monkeypatch.setattr(umr, "get_unified_resolver", lambda: fake_resolver)
    monkeypatch.setattr(em, "emit_agent_event", lambda **k: None)
    return monkeypatch


def _set_llm(monkeypatch, out):
    import modules.providers.factory as fac
    monkeypatch.setattr(fac, "get_llm_client", lambda **k: FakeLLM(out))


def _set_agent(monkeypatch, agent):
    monkeypatch.setattr(svc, "_resolve_instinct_agent", lambda db, slug: agent)


def test_happy_path(patched):
    _set_agent(patched, FakeAgent())
    _set_llm(patched, '{"decision": "go", "reason": "looks fine"}')
    r = svc.invoke_instinct(object(), "gonogo", {"action": "publish"})
    assert r.ok
    assert r.kind == "gonogo"
    assert r.output == {"decision": "go", "reason": "looks fine"}
    assert r.latency_ms is not None


def test_tolerates_fenced_json(patched):
    _set_agent(patched, FakeAgent())
    _set_llm(patched, '```json\n{"decision": "no_go", "reason": "unsafe"}\n```')
    r = svc.invoke_instinct(object(), "gonogo", {"action": "x"})
    assert r.ok and r.output["decision"] == "no_go"


def test_unparseable_output(patched):
    _set_agent(patched, FakeAgent())
    _set_llm(patched, "I cannot comply, here is prose.")
    r = svc.invoke_instinct(object(), "gonogo", {"action": "x"})
    assert not r.ok and r.error == "unparseable_output"


def test_contract_violation(patched):
    _set_agent(patched, FakeAgent())
    _set_llm(patched, '{"decision": "maybe"}')
    r = svc.invoke_instinct(object(), "gonogo", {"action": "x"})
    assert not r.ok and r.error.startswith("contract_violation")


def test_disabled_agent_refused(patched):
    _set_agent(patched, FakeAgent(enabled=False))
    r = svc.invoke_instinct(object(), "gonogo", {"action": "x"})
    assert not r.ok and r.error == "instinct_disabled"


def test_not_found(patched):
    _set_agent(patched, None)
    r = svc.invoke_instinct(object(), "nope", {})
    assert not r.ok and r.error == "instinct_not_found"


def test_non_reflex_instinct_refused(patched):
    # Bot: marked instinct but reflex:false -> not invocable on this rail.
    _set_agent(patched, FakeAgent(slug="bot", settings={"instinct": {"kind": "bot", "reflex": False}}))
    r = svc.invoke_instinct(object(), "bot", {"x": 1})
    assert not r.ok
    assert "no_reflex_contract" in r.error or "not_a_reflex" in r.error


def test_router_label_enforced(patched):
    _set_agent(patched, FakeAgent(slug="router", settings={"instinct": {"kind": "router", "reflex": True}}))
    _set_llm(patched, '{"label": "off_menu"}')
    r = svc.invoke_instinct(object(), "router", {"text": "x", "labels": ["a", "b"]})
    assert not r.ok and r.error.startswith("contract_violation")


def test_router_label_accepted(patched):
    _set_agent(patched, FakeAgent(slug="router", settings={"instinct": {"kind": "router", "reflex": True}}))
    _set_llm(patched, '{"label": "a"}')
    r = svc.invoke_instinct(object(), "router", {"text": "x", "labels": ["a", "b"]})
    assert r.ok and r.output["label"] == "a"


# --- classification helpers (no patching needed) ---


def test_classify_from_fields():
    assert svc.classify_from_fields({"instinct": {"kind": "gonogo"}}) == "instinct"
    assert svc.classify_from_fields(None, ["instinct", "platform"]) == "instinct"
    assert svc.classify_from_fields({"other": 1}) == "standard"
    assert svc.classify_from_fields(None, None) == "standard"


def test_instinct_reflex_kind():
    assert svc.instinct_reflex_kind(FakeAgent()) == "gonogo"
    bot = FakeAgent(settings={"instinct": {"kind": "bot", "reflex": False}})
    assert svc.instinct_reflex_kind(bot) is None
    plain = FakeAgent(settings={}, tags=[])
    assert svc.instinct_reflex_kind(plain) is None
