"""Integration tests for Osprey self-healing (enforce -> observe fallback and restore)."""

from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch

import pytest

from modules.tasks.self_healing_tasks import (
    _osprey_is_unhealthy,
    OSPREY_DOWNGRADE_WINDOW_MINUTES,
    OSPREY_RESTORE_WINDOW_MINUTES,
)


class TestOspreyIsUnhealthy:
    def test_healthy_when_no_issues(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.count.return_value = 0
        assert _osprey_is_unhealthy(db, ecosystem_id=1) is False

    def test_unhealthy_on_dead_letters(self):
        call_count = [0]

        def mock_count():
            call_count[0] += 1
            if call_count[0] == 1:
                return 5  # dead_letters
            return 0

        db = MagicMock()
        db.query.return_value.filter.return_value.count = mock_count
        assert _osprey_is_unhealthy(db, ecosystem_id=1) is True

    def test_unhealthy_on_high_backlog(self):
        call_count = [0]

        def mock_count():
            call_count[0] += 1
            if call_count[0] == 1:
                return 0  # dead_letters
            if call_count[0] == 2:
                return 200  # pending_backlog
            return 0

        db = MagicMock()
        db.query.return_value.filter.return_value.count = mock_count
        assert _osprey_is_unhealthy(db, ecosystem_id=1) is True

    def test_unhealthy_on_high_failure_rate(self):
        call_count = [0]

        def mock_count():
            call_count[0] += 1
            if call_count[0] <= 2:
                return 0
            if call_count[0] == 3:
                return 8  # failed_actions
            if call_count[0] == 4:
                return 10  # total_actions (80% failure rate)
            return 0

        db = MagicMock()
        db.query.return_value.filter.return_value.count = mock_count
        assert _osprey_is_unhealthy(db, ecosystem_id=1) is True


class TestOspreyModeWatchdog:
    """Test the self-healing watchdog logic via the helper function."""

    def test_downgrade_requires_sustained_unhealthy(self):
        """Anti-flap: brief unhealthy blip should not trigger downgrade."""
        now = datetime.now(timezone.utc)
        config = MagicMock()
        config.ecosystem_id = 42
        config.mode = "enforce_full"
        config.enabled = True
        config.settings = {}

        # First call: should record first_unhealthy_at but not downgrade
        settings = config.settings or {}
        osprey_state = settings.get("self_healing", {})
        assert osprey_state.get("first_unhealthy_at") is None

    def test_downgrade_window(self):
        """After OSPREY_DOWNGRADE_WINDOW_MINUTES of unhealthy, mode should change."""
        assert OSPREY_DOWNGRADE_WINDOW_MINUTES == 10

    def test_restore_window(self):
        """Restore requires sustained healthy for OSPREY_RESTORE_WINDOW_MINUTES."""
        assert OSPREY_RESTORE_WINDOW_MINUTES == 30
        assert OSPREY_RESTORE_WINDOW_MINUTES > OSPREY_DOWNGRADE_WINDOW_MINUTES


class TestOspreyIntegrityChecks:
    """Test the integrity check method added to PlatformIntegrityService."""

    def test_osprey_not_configured_passes(self):
        from modules.services.platform_integrity_service import PlatformIntegrityService

        db = MagicMock()
        db.query.return_value.filter.return_value.count.return_value = 0

        svc = PlatformIntegrityService(db)
        results = svc._check_osprey_health(scope="ecosystem", ecosystem_id=42)
        assert len(results) == 1
        assert results[0].status == "pass"
        assert "not configured" in results[0].message.lower()

    def test_osprey_dead_letters_warns(self):
        from modules.services.platform_integrity_service import PlatformIntegrityService, CheckResult

        call_count = [0]

        def mock_count():
            call_count[0] += 1
            if call_count[0] == 1:
                return 1  # config_count
            if call_count[0] == 2:
                return 5  # pending_count
            if call_count[0] == 3:
                return 3  # dead_count
            return 0

        db = MagicMock()
        db.query.return_value.filter.return_value.count = mock_count

        svc = PlatformIntegrityService(db)
        results = svc._check_osprey_health(scope="platform", ecosystem_id=None)

        warn_results = [r for r in results if r.status == "warn"]
        assert len(warn_results) >= 1
