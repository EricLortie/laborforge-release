"""Auto-skip the LLM onboarding workflow when the backbone is account-down.

A no-credit seed used to run the full multi-turn onboarding interview for every
agent into an OPEN provider circuit (observed: ~57 min, agents inactive anyway).
``_skip_agent_onboarding_for_seed`` now also returns True when the shared LLM
backbone is account-down — but only in non-prod (fail-closed): prod always runs
the real onboarding workflow so a credit outage surfaces instead of silently
seeding every agent consent-exempt.
"""
import modules.services.agent_lifecycle_service as als

ENV = "modules.mcp_environment_profiles.get_current_environment"
GATE = "modules.tasks._llm_gate.llm_backbone_blocked"


def _reset():
    als._AUTOSKIP_ONBOARDING_WARNED = False


def test_explicit_flag_skips_in_nonprod(monkeypatch):
    _reset()
    monkeypatch.setenv("SKIP_AGENT_ONBOARDING", "1")
    monkeypatch.setattr(ENV, lambda: "local")
    assert als._skip_agent_onboarding_for_seed() is True


def test_explicit_flag_ignored_in_prod(monkeypatch):
    _reset()
    monkeypatch.setenv("SKIP_AGENT_ONBOARDING", "1")
    monkeypatch.setattr(ENV, lambda: "prod")
    assert als._skip_agent_onboarding_for_seed() is False


def test_autoskip_when_backbone_down_nonprod(monkeypatch):
    _reset()
    monkeypatch.delenv("SKIP_AGENT_ONBOARDING", raising=False)
    monkeypatch.setattr(ENV, lambda: "local")
    monkeypatch.setattr(GATE, lambda *a, **k: (True, "circuit OPEN: credits exhausted"))
    assert als._skip_agent_onboarding_for_seed() is True


def test_no_autoskip_when_backbone_down_but_prod(monkeypatch):
    # Fail-closed: prod must always run the real onboarding workflow, even if
    # the provider circuit is open (a credit outage should surface, not skip).
    _reset()
    monkeypatch.delenv("SKIP_AGENT_ONBOARDING", raising=False)
    monkeypatch.setattr(ENV, lambda: "prod")
    monkeypatch.setattr(GATE, lambda *a, **k: (True, "circuit OPEN"))
    assert als._skip_agent_onboarding_for_seed() is False


def test_no_skip_when_backbone_healthy(monkeypatch):
    _reset()
    monkeypatch.delenv("SKIP_AGENT_ONBOARDING", raising=False)
    monkeypatch.setattr(ENV, lambda: "local")
    monkeypatch.setattr(GATE, lambda *a, **k: (False, ""))
    assert als._skip_agent_onboarding_for_seed() is False


def test_fail_open_when_gate_raises(monkeypatch):
    # A flaky health check must never wedge the seed: treat as not-blocked.
    _reset()
    monkeypatch.delenv("SKIP_AGENT_ONBOARDING", raising=False)
    monkeypatch.setattr(ENV, lambda: "local")

    def _boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(GATE, _boom)
    assert als._skip_agent_onboarding_for_seed() is False
