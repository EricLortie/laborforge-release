from datetime import datetime, timedelta, timezone

from modules.tasks.vault_sync_tasks import is_scheduled_sync_due


def test_is_scheduled_sync_due_when_no_prior_run():
    now = datetime(2026, 4, 9, 12, 0, tzinfo=timezone.utc)
    assert is_scheduled_sync_due(None, 60, now=now) is True


def test_is_scheduled_sync_due_waits_until_interval_elapsed():
    now = datetime(2026, 4, 9, 12, 0, tzinfo=timezone.utc)
    last_run_at = now - timedelta(minutes=59)
    assert is_scheduled_sync_due(last_run_at, 60, now=now) is False


def test_is_scheduled_sync_due_allows_run_at_interval_boundary():
    now = datetime(2026, 4, 9, 12, 0, tzinfo=timezone.utc)
    last_run_at = now - timedelta(minutes=60)
    assert is_scheduled_sync_due(last_run_at, 60, now=now) is True


def test_is_scheduled_sync_due_rejects_non_positive_interval():
    now = datetime(2026, 4, 9, 12, 0, tzinfo=timezone.utc)
    assert is_scheduled_sync_due(now, 0, now=now) is False
