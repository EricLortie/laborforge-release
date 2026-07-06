"""Unit tests for bug report PM sync."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from modules.services.bug_report_sync_service import sync_bug_report_to_lf_project


def test_sync_skips_non_triaged():
    db = MagicMock()
    report = SimpleNamespace(id=1, status="new", sync_status="pending")
    db.query.return_value.filter.return_value.first.return_value = report

    result = sync_bug_report_to_lf_project(db, 1)
    assert result.get("skipped") is True
    assert result.get("reason") == "not_triaged"


@patch("modules.services.bug_report_sync_service._sync_async")
def test_sync_delegates_to_async_helper(mock_sync):
    db = MagicMock()
    report = SimpleNamespace(id=2, status="triaged", sync_status="pending")
    db.query.return_value.filter.return_value.first.return_value = report
    mock_sync.return_value = {"success": True, "issue_identifier": "LF-1"}

    result = sync_bug_report_to_lf_project(db, 2)
    assert result["success"] is True
    mock_sync.assert_called_once()
