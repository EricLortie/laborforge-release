"""Unit tests for generation-feed pure helpers (no DB)."""
from datetime import datetime, timezone, timedelta

from modules.services.generation_feed import call_duration_ms, is_active_call

NOW = datetime(2026, 6, 30, 10, 0, 0, tzinfo=timezone.utc)


def test_duration_completed_uses_completed_at():
    assert call_duration_ms(NOW - timedelta(seconds=5), NOW - timedelta(seconds=2), NOW) == 3000


def test_duration_in_flight_uses_now():
    assert call_duration_ms(NOW - timedelta(seconds=4), None, NOW) == 4000


def test_duration_none_when_no_created():
    assert call_duration_ms(None, None, NOW) is None


def test_active_recent_started():
    assert is_active_call("started", NOW - timedelta(seconds=10), NOW, 120) is True


def test_stale_started_is_not_active():
    assert is_active_call("started", NOW - timedelta(seconds=300), NOW, 120) is False


def test_finished_is_not_active():
    assert is_active_call("succeeded", NOW - timedelta(seconds=1), NOW, 120) is False
    assert is_active_call("failed", NOW - timedelta(seconds=1), NOW, 120) is False
