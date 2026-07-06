"""Unit tests for the work-queue drain-ETA helper (pure arithmetic; no DB)."""
import pytest

from modules.api.public.status import _work_queue_eta_minutes


def test_empty_queue_is_zero():
    assert _work_queue_eta_minutes(0, 0, 60) == 0.0
    assert _work_queue_eta_minutes(0, 50, 60) == 0.0


def test_backlog_with_no_throughput_is_indeterminate():
    # A backlog but zero recent completions -> no signal to project; not "instant".
    assert _work_queue_eta_minutes(16, 0, 60) is None
    assert _work_queue_eta_minutes(5, 5, 0) is None


def test_eta_is_backlog_over_throughput():
    # 16 pending, 28/hr -> 16 / (28/60) ~= 34.3 min
    assert _work_queue_eta_minutes(16, 28, 60) == pytest.approx(34.29, abs=0.1)
    # 5 pending, 10/hr -> 30 min
    assert _work_queue_eta_minutes(5, 10, 60) == pytest.approx(30.0, abs=0.1)
