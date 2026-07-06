"""Regression: the consent-convergence janitor must gate on backbone health.

``converge_stuck_consents`` (the 15-min beat task) drives
``initiate_agent_onboarding`` — an LLM call — for every stuck consent record.
When the shared LLM backbone is account-down (provider circuit OPEN), running it
just fails into the open circuit every tick with no progress. It must consult
``skip_if_backbone_down`` and no-op until the backbone recovers, matching the
onboarding recovery drivers and the seed-time auto-skip.
"""
import modules.tasks._llm_gate as gate
import modules.tasks.consent_convergence_tasks as cct
import modules.services.consent_convergence_service as svc


def test_convergence_skips_when_backbone_down(monkeypatch):
    sentinel = {"skipped": True, "reason": "llm_backbone_down", "detail": "circuit OPEN (test)"}
    monkeypatch.setattr(gate, "skip_if_backbone_down", lambda *a, **k: sentinel)

    # Prove the convergence service is never invoked when gated.
    def _should_not_run(*args, **kwargs):
        raise AssertionError("convergence ran despite the backbone being down")

    monkeypatch.setattr(svc, "converge_pending_consents", _should_not_run)

    assert cct.converge_stuck_consents_sync() == sentinel


def test_convergence_proceeds_when_backbone_up(monkeypatch):
    # Gate returns None when healthy → the task proceeds into the convergence
    # service (fail-open). We force the service to crash so the test doesn't
    # need a live DB; the point is only that the gate did not short-circuit.
    monkeypatch.setattr(gate, "skip_if_backbone_down", lambda *a, **k: None)

    marker = {}

    async def _fake_converge(**kwargs):
        marker["ran"] = True
        raise RuntimeError("stop here")

    monkeypatch.setattr(svc, "converge_pending_consents", _fake_converge)

    out = cct.converge_stuck_consents_sync()
    assert marker.get("ran") is True  # proceeded past the gate
    assert out.get("success") is False  # the forced crash, caught by the task
    assert out.get("reason") != "llm_backbone_down"  # not a backbone skip
