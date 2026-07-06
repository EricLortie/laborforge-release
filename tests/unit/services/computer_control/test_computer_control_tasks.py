"""
Tests for Computer Control Celery Tasks

Tests the background tasks for session cleanup, pattern analysis,
compliance reporting, and verdict archival.

Note: These tests mock the database and model imports at the module level
to avoid hitting real model validation. The tasks assume certain model
attributes that may differ from actual models.
"""

import pytest
from unittest.mock import MagicMock, patch, PropertyMock
from datetime import datetime, timezone, timedelta
from decimal import Decimal


# Mock models module-level to avoid import issues
@pytest.fixture
def mock_models():
    """Create mock models for computer control tasks."""
    mock_session = MagicMock()
    mock_action = MagicMock()
    mock_stats = MagicMock()
    mock_incident = MagicMock()
    mock_verdict = MagicMock()
    return {
        "ComputerControlSession": mock_session,
        "ComputerControlAction": mock_action,
        "ComputerControlSessionStats": mock_stats,
        "ComputerControlIncident": mock_incident,
        "ComputerControlGuardVerdict": mock_verdict,
    }


class TestSessionCleanupTask:
    """Tests for the session_cleanup task."""

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_marks_stale_sessions(self, mock_session_local):
        """Test that inactive sessions are marked as stale (disconnected)."""
        from modules.tasks.computer_control_tasks import session_cleanup

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        # Create stale session instance
        stale_session = MagicMock()
        stale_session.connected = True
        stale_session.last_heartbeat = datetime.now(timezone.utc) - timedelta(minutes=15)

        mock_db.query.return_value.filter.return_value.all.return_value = [stale_session]
        mock_db.query.return_value.filter.return_value.count.return_value = 0

        result = session_cleanup()

        assert result["sessions_marked_stale"] == 1
        assert stale_session.connected == False
        mock_db.commit.assert_called()

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_archives_old_sessions(self, mock_session_local):
        """Test that old disconnected sessions are identified for cleanup."""
        from modules.tasks.computer_control_tasks import session_cleanup

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        old_session = MagicMock()
        old_session.connected = False
        old_session.last_heartbeat = datetime.now(timezone.utc) - timedelta(days=100)
        old_session.session_id = "test-session-1"

        # First call returns no stale sessions, second returns old sessions
        mock_db.query.return_value.filter.return_value.all.side_effect = [
            [],  # stale sessions
            [old_session],  # old sessions
        ]
        mock_db.query.return_value.filter.return_value.count.return_value = 0

        result = session_cleanup()

        assert result["sessions_archived"] == 1
        mock_db.commit.assert_called()

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_cleans_screenshot_data(self, mock_session_local):
        """Test that screenshot actions are counted for archived sessions."""
        from modules.tasks.computer_control_tasks import session_cleanup

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        archived_session = MagicMock()
        archived_session.session_id = "archived-session"
        archived_session.connected = False
        archived_session.last_heartbeat = datetime.now(timezone.utc) - timedelta(days=100)

        mock_db.query.return_value.filter.return_value.all.side_effect = [
            [],  # stale sessions
            [archived_session],  # old sessions
        ]
        mock_db.query.return_value.filter.return_value.count.return_value = 5

        result = session_cleanup()

        assert result["actions_cleaned"] == 5

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_no_sessions_to_cleanup(self, mock_session_local):
        """Test when there are no sessions to clean up."""
        from modules.tasks.computer_control_tasks import session_cleanup

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db
        mock_db.query.return_value.filter.return_value.all.return_value = []

        result = session_cleanup()

        assert result["sessions_marked_stale"] == 0
        assert result["sessions_archived"] == 0
        assert result["actions_cleaned"] == 0

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_error_handling_and_retry(self, mock_session_local):
        """Test that errors trigger retry."""
        from modules.tasks.computer_control_tasks import session_cleanup

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db
        mock_db.query.side_effect = Exception("Database error")

        # The task should raise to trigger retry
        with pytest.raises(Exception):
            session_cleanup()

        mock_db.rollback.assert_called()
        mock_db.close.assert_called()

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_result_includes_timestamps(self, mock_session_local):
        """Test that result includes start and completion timestamps."""
        from modules.tasks.computer_control_tasks import session_cleanup

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db
        mock_db.query.return_value.filter.return_value.all.return_value = []

        result = session_cleanup()

        assert "started_at" in result
        assert "completed_at" in result


class TestPatternAnalysisTask:
    """Tests for the pattern_analysis task."""

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_analyzes_recent_sessions(self, mock_session_local):
        """Test that sessions in the analysis window are counted."""
        from modules.tasks.computer_control_tasks import pattern_analysis

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        # Mock sessions
        mock_sessions = [MagicMock(), MagicMock(), MagicMock()]
        mock_db.query.return_value.filter.return_value.all.return_value = mock_sessions
        mock_db.query.return_value.filter.return_value.group_by.return_value.all.return_value = (
            []
        )
        mock_db.query.return_value.filter.return_value.first.return_value = None

        result = pattern_analysis()

        assert result["sessions_analyzed"] == 3

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_detects_high_incident_rate_anomaly(self, mock_session_local):
        """Test that high incident rates are detected as anomalies."""
        from modules.tasks.computer_control_tasks import pattern_analysis

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        # No sessions
        mock_db.query.return_value.filter.return_value.all.return_value = []

        # High incident count for one ecosystem
        mock_db.query.return_value.filter.return_value.group_by.return_value.all.return_value = [
            (1, 10),  # ecosystem_id=1, count=10 (> 5 is anomaly)
            (2, 2),  # ecosystem_id=2, count=2 (normal)
        ]
        mock_db.query.return_value.filter.return_value.first.return_value = None

        result = pattern_analysis()

        assert result["anomalies_detected"] >= 1

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_detects_velocity_anomaly(self, mock_session_local):
        """Test that velocity anomalies are detected."""
        from modules.tasks.computer_control_tasks import pattern_analysis

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        mock_db.query.return_value.filter.return_value.all.return_value = []
        mock_db.query.return_value.filter.return_value.group_by.return_value.all.return_value = (
            []
        )

        # Velocity stats where max > 3x average
        velocity_stats = MagicMock()
        velocity_stats.avg = Decimal("1.0")
        velocity_stats.max = Decimal("5.0")  # > 3x average
        mock_db.query.return_value.filter.return_value.first.return_value = (
            velocity_stats
        )

        result = pattern_analysis()

        assert result["anomalies_detected"] >= 1

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_no_anomalies_in_normal_operation(self, mock_session_local):
        """Test that normal operation shows no anomalies."""
        from modules.tasks.computer_control_tasks import pattern_analysis

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        mock_db.query.return_value.filter.return_value.all.return_value = []
        mock_db.query.return_value.filter.return_value.group_by.return_value.all.return_value = [
            (1, 2),  # Normal incident count
        ]

        # Normal velocity
        velocity_stats = MagicMock()
        velocity_stats.avg = Decimal("2.0")
        velocity_stats.max = Decimal("3.0")  # < 3x average
        mock_db.query.return_value.filter.return_value.first.return_value = (
            velocity_stats
        )

        result = pattern_analysis()

        assert result["anomalies_detected"] == 0

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_error_handling(self, mock_session_local):
        """Test error handling triggers retry."""
        from modules.tasks.computer_control_tasks import pattern_analysis

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db
        mock_db.query.side_effect = Exception("Database error")

        with pytest.raises(Exception):
            pattern_analysis()

        mock_db.rollback.assert_called()
        mock_db.close.assert_called()


class TestDailyComplianceReportTask:
    """Tests for the daily_compliance_report task."""

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_generates_session_counts(self, mock_session_local):
        """Test that session counts by ecosystem are generated."""
        from modules.tasks.computer_control_tasks import daily_compliance_report

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        # Session counts
        mock_db.query.return_value.filter.return_value.group_by.return_value.all.side_effect = [
            [(1, 10), (2, 5)],  # sessions by ecosystem
            [("click", 50), ("screenshot", 30)],  # actions by type
            [("high", 2), ("low", 5)],  # incidents by severity
        ]
        mock_db.query.return_value.filter.return_value.scalar.return_value = 0

        result = daily_compliance_report()

        assert result["sessions"]["total"] == 15
        assert 1 in result["sessions"]
        assert 2 in result["sessions"]

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_generates_action_counts(self, mock_session_local):
        """Test that action counts by type are generated."""
        from modules.tasks.computer_control_tasks import daily_compliance_report

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        mock_db.query.return_value.filter.return_value.group_by.return_value.all.side_effect = [
            [(1, 10)],  # sessions
            [("click", 100), ("type", 50), ("screenshot", 200)],  # actions
            [],  # incidents
        ]
        mock_db.query.return_value.filter.return_value.scalar.return_value = 0

        result = daily_compliance_report()

        assert result["actions"]["total"] == 350
        assert result["actions"]["click"] == 100
        assert result["actions"]["type"] == 50
        assert result["actions"]["screenshot"] == 200

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_generates_incident_counts(self, mock_session_local):
        """Test that incident counts by severity are generated."""
        from modules.tasks.computer_control_tasks import daily_compliance_report

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        mock_db.query.return_value.filter.return_value.group_by.return_value.all.side_effect = [
            [],  # sessions
            [],  # actions
            [("critical", 1), ("high", 3), ("medium", 5)],  # incidents
        ]
        mock_db.query.return_value.filter.return_value.scalar.return_value = 0

        result = daily_compliance_report()

        assert result["incidents"]["total"] == 9
        assert result["incidents"]["by_severity"]["critical"] == 1
        assert result["incidents"]["by_severity"]["high"] == 3

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_calculates_resolution_rate(self, mock_session_local):
        """Test that incident resolution rate is calculated."""
        from modules.tasks.computer_control_tasks import daily_compliance_report

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        mock_db.query.return_value.filter.return_value.group_by.return_value.all.side_effect = [
            [],  # sessions
            [],  # actions
            [("resolved", 8), ("open", 2)],  # incidents: 8 resolved out of 10
        ]
        # resolved_count = 8
        mock_db.query.return_value.filter.return_value.scalar.side_effect = [8, 0, 0]

        result = daily_compliance_report()

        # 8/10 = 80%
        assert result["compliance_metrics"]["incident_resolution_rate"] == 80.0

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_calculates_block_rate(self, mock_session_local):
        """Test that action block rate is calculated."""
        from modules.tasks.computer_control_tasks import daily_compliance_report

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        mock_db.query.return_value.filter.return_value.group_by.return_value.all.side_effect = [
            [],  # sessions
            [("click", 100)],  # 100 total actions
            [],  # incidents
        ]
        # blocked_actions = 5
        mock_db.query.return_value.filter.return_value.scalar.side_effect = [0, 5, 0]

        result = daily_compliance_report()

        # 5/100 = 5%
        assert result["compliance_metrics"]["action_block_rate"] == 5.0

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_zero_division_handling(self, mock_session_local):
        """Test that zero totals don't cause division errors."""
        from modules.tasks.computer_control_tasks import daily_compliance_report

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        # All empty
        mock_db.query.return_value.filter.return_value.group_by.return_value.all.return_value = (
            []
        )
        mock_db.query.return_value.filter.return_value.scalar.return_value = 0

        result = daily_compliance_report()

        # Should default to 100% resolution rate (no incidents = compliant)
        assert result["compliance_metrics"]["incident_resolution_rate"] == 100.0
        # Should default to 0% block rate (no actions = nothing blocked)
        assert result["compliance_metrics"]["action_block_rate"] == 0.0

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_includes_report_date(self, mock_session_local):
        """Test that report includes the date it covers."""
        from modules.tasks.computer_control_tasks import daily_compliance_report

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        mock_db.query.return_value.filter.return_value.group_by.return_value.all.return_value = (
            []
        )
        mock_db.query.return_value.filter.return_value.scalar.return_value = 0

        result = daily_compliance_report()

        assert "report_date" in result
        # Should be yesterday's date
        expected_date = (datetime.now(timezone.utc) - timedelta(days=1)).date()
        assert result["report_date"] == expected_date.isoformat()


class TestCleanupOldVerdictsTask:
    """Tests for the cleanup_old_verdicts task."""

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_computes_verdict_statistics(self, mock_session_local):
        """Test that verdict statistics are computed before cleanup."""
        from modules.tasks.computer_control_tasks import cleanup_old_verdicts

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        # Verdict statistics
        mock_db.query.return_value.filter.return_value.group_by.return_value.all.return_value = [
            ("ok", 100, Decimal("0.95")),
            ("flagged", 20, Decimal("0.75")),
            ("blocked", 5, Decimal("0.99")),
        ]
        mock_db.query.return_value.filter.return_value.update.return_value = 0

        result = cleanup_old_verdicts()

        assert result["statistics_computed"] is True
        assert "verdict_statistics" in result
        assert "ok" in result["verdict_statistics"]
        assert result["verdict_statistics"]["ok"]["count"] == 100
        assert result["verdict_statistics"]["ok"]["avg_confidence"] == 0.95

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_archives_old_verdicts(self, mock_session_local):
        """Test that old verdicts have analysis_details removed."""
        from modules.tasks.computer_control_tasks import cleanup_old_verdicts

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        mock_db.query.return_value.filter.return_value.group_by.return_value.all.return_value = (
            []
        )
        mock_db.query.return_value.filter.return_value.update.return_value = 50

        result = cleanup_old_verdicts()

        assert result["verdicts_archived"] == 50

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_no_verdicts_to_archive(self, mock_session_local):
        """Test when there are no old verdicts to archive."""
        from modules.tasks.computer_control_tasks import cleanup_old_verdicts

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        mock_db.query.return_value.filter.return_value.group_by.return_value.all.return_value = (
            []
        )
        mock_db.query.return_value.filter.return_value.update.return_value = 0

        result = cleanup_old_verdicts()

        assert result["verdicts_archived"] == 0

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_handles_null_confidence(self, mock_session_local):
        """Test handling of null confidence values in statistics."""
        from modules.tasks.computer_control_tasks import cleanup_old_verdicts

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db

        # Null confidence
        mock_db.query.return_value.filter.return_value.group_by.return_value.all.return_value = [
            ("ok", 10, None),  # null avg confidence
        ]
        mock_db.query.return_value.filter.return_value.update.return_value = 0

        result = cleanup_old_verdicts()

        assert result["verdict_statistics"]["ok"]["avg_confidence"] == 0

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_error_handling(self, mock_session_local):
        """Test error handling triggers retry."""
        from modules.tasks.computer_control_tasks import cleanup_old_verdicts

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db
        mock_db.query.side_effect = Exception("Database error")

        with pytest.raises(Exception):
            cleanup_old_verdicts()

        mock_db.rollback.assert_called()
        mock_db.close.assert_called()


class TestTaskConfiguration:
    """Tests for task configuration and metadata."""

    def test_session_cleanup_task_name(self):
        """Test session_cleanup task name."""
        from modules.tasks.computer_control_tasks import session_cleanup

        assert session_cleanup.name == "modules.tasks.computer_control_tasks.session_cleanup"

    def test_pattern_analysis_task_name(self):
        """Test pattern_analysis task name."""
        from modules.tasks.computer_control_tasks import pattern_analysis

        assert pattern_analysis.name == "modules.tasks.computer_control_tasks.pattern_analysis"

    def test_daily_compliance_report_task_name(self):
        """Test daily_compliance_report task name."""
        from modules.tasks.computer_control_tasks import daily_compliance_report

        assert (
            daily_compliance_report.name
            == "modules.tasks.computer_control_tasks.daily_compliance_report"
        )

    def test_cleanup_old_verdicts_task_name(self):
        """Test cleanup_old_verdicts task name."""
        from modules.tasks.computer_control_tasks import cleanup_old_verdicts

        assert (
            cleanup_old_verdicts.name
            == "modules.tasks.computer_control_tasks.cleanup_old_verdicts"
        )

    def test_tasks_have_retry_configuration(self):
        """Test that all tasks have retry configuration."""
        from modules.tasks.computer_control_tasks import (
            session_cleanup,
            pattern_analysis,
            daily_compliance_report,
            cleanup_old_verdicts,
        )

        tasks = [
            session_cleanup,
            pattern_analysis,
            daily_compliance_report,
            cleanup_old_verdicts,
        ]

        for task in tasks:
            assert task.max_retries == 3


class TestDatabaseSessionHandling:
    """Tests for proper database session handling."""

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_session_cleanup_closes_db(self, mock_session_local):
        """Test that session_cleanup always closes the database."""
        from modules.tasks.computer_control_tasks import session_cleanup

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db
        mock_db.query.return_value.filter.return_value.all.return_value = []

        session_cleanup()

        mock_db.close.assert_called_once()

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_pattern_analysis_closes_db(self, mock_session_local):
        """Test that pattern_analysis always closes the database."""
        from modules.tasks.computer_control_tasks import pattern_analysis

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db
        mock_db.query.return_value.filter.return_value.all.return_value = []
        mock_db.query.return_value.filter.return_value.group_by.return_value.all.return_value = (
            []
        )
        mock_db.query.return_value.filter.return_value.first.return_value = None

        pattern_analysis()

        mock_db.close.assert_called_once()

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_daily_compliance_report_closes_db(self, mock_session_local):
        """Test that daily_compliance_report always closes the database."""
        from modules.tasks.computer_control_tasks import daily_compliance_report

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db
        mock_db.query.return_value.filter.return_value.group_by.return_value.all.return_value = (
            []
        )
        mock_db.query.return_value.filter.return_value.scalar.return_value = 0

        daily_compliance_report()

        mock_db.close.assert_called_once()

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_cleanup_old_verdicts_closes_db(self, mock_session_local):
        """Test that cleanup_old_verdicts always closes the database."""
        from modules.tasks.computer_control_tasks import cleanup_old_verdicts

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db
        mock_db.query.return_value.filter.return_value.group_by.return_value.all.return_value = (
            []
        )
        mock_db.query.return_value.filter.return_value.update.return_value = 0

        cleanup_old_verdicts()

        mock_db.close.assert_called_once()

    @patch("modules.tasks.computer_control_tasks.SessionLocal")
    def test_db_closed_on_error(self, mock_session_local):
        """Test that database is closed even when errors occur."""
        from modules.tasks.computer_control_tasks import session_cleanup

        mock_db = MagicMock()
        mock_session_local.return_value = mock_db
        mock_db.query.side_effect = Exception("Test error")

        with pytest.raises(Exception):
            session_cleanup()

        # Should still close the connection
        mock_db.close.assert_called_once()
