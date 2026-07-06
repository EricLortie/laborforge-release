"""Transient gate-EVALUATION failures (import race, DB blip, gate crash) and a
degradation-inactive ecosystem must DEFER, not permanently skip — otherwise a
one-time task is silently lost over an infrastructure hiccup. _guard_retry_delay_seconds
marks these recoverable; genuine/unknown reasons still return None (terminal skip).
"""
from __future__ import annotations

from modules.tasks.scheduled_tasks import _guard_retry_delay_seconds


def test_transient_eval_errors_defer_5m():
    for reason in (
        "provider_health_check_unavailable",
        "provider_health_check_error",
        "activity_control_error",
        "osprey_gate_error",
    ):
        assert _guard_retry_delay_seconds({"reason": reason}) == 300, reason


def test_ecosystem_inactive_defers_longer():
    # Restored by the reactivation reconciler within ~5 min; defer (longer) so a
    # one-time task survives the window instead of a permanent skip.
    assert _guard_retry_delay_seconds({"reason": "ecosystem_inactive"}) == 600


def test_genuine_or_unknown_reasons_still_terminal():
    # A real policy reject or an unrecognized reason is NOT auto-deferred.
    assert _guard_retry_delay_seconds({"reason": "osprey_reject"}) is None
    assert _guard_retry_delay_seconds({"reason": "permanent_block"}) is None
    assert _guard_retry_delay_seconds({}) is None
