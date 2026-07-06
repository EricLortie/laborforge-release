"""Regression: LLM-driven onboarding recovery must gate on backbone health.

The beat-scheduled onboarding recovery drivers re-fire
``initiate_agent_onboarding``, which makes an LLM call. When the shared LLM
backbone is account-down (provider-level circuit OPEN/HALF_OPEN), re-firing it
just raises ``circuit breaker is OPEN`` every tick — log noise + a failed task,
no progress. ``recover_stalled_onboarding`` (and its sibling
``recover_stuck_onboarding``) must consult ``skip_if_backbone_down`` and no-op
until the backbone recovers, matching the established gate used by the
scheduler / memory / summary drivers.
"""
import modules.tasks._llm_gate as gate
import modules.tasks.onboarding_tasks as onboarding_tasks


def test_recover_stalled_onboarding_skips_when_backbone_down(monkeypatch):
    sentinel = {"skipped": True, "reason": "llm_backbone_down", "detail": "circuit OPEN (test)"}
    monkeypatch.setattr(gate, "skip_if_backbone_down", lambda *a, **k: sentinel)

    # The gate is placed before the distributed lock. If a regression removed or
    # moved it, the task would proceed to acquire the lock next — make that
    # explode so the test fails loudly instead of silently passing.
    def _should_not_run(*args, **kwargs):
        raise AssertionError("recover_stalled_onboarding proceeded past the backbone gate")

    monkeypatch.setattr(onboarding_tasks, "acquire_task_lock", _should_not_run)

    result = onboarding_tasks.recover_stalled_onboarding.apply(args=[]).get()
    assert result == sentinel


def test_recover_stalled_onboarding_proceeds_when_backbone_up(monkeypatch):
    # When the backbone is healthy the gate returns None and the task proceeds
    # to its normal guards — here the lock is "held" by another run, so it
    # returns the lock-held skip rather than the backbone skip. This proves the
    # gate is fail-open (no-op when healthy), not an unconditional short-circuit.
    monkeypatch.setattr(gate, "skip_if_backbone_down", lambda *a, **k: None)
    monkeypatch.setattr(onboarding_tasks, "acquire_task_lock", lambda *a, **k: (False, None))

    result = onboarding_tasks.recover_stalled_onboarding.apply(args=[]).get()
    assert result == {"skipped": True, "reason": "lock_held"}
