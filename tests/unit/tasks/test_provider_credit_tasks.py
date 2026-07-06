"""Operator pre-exhaustion alerting: credit + backlog SitewideNotices.

Wires the previously-dead ProviderCreditService.check_all_and_warn into operator
notices (warn before $0), plus an aggregate deferred-task backlog notice.
Hermetic: no DB, no LLM — MagicMock db, real SitewideNotice construction.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

from modules.tasks.provider_credit_tasks import (
    BACKLOG_NOTICE_TYPE,
    CREDIT_NOTICE_TYPE,
    TASK_BACKLOG_NOTICE_THRESHOLD,
    _emit_or_clear_backlog_notice,
    _emit_or_clear_credit_notices,
)


def test_credit_notice_created_for_critical():
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None  # no existing
    db.query.return_value.filter.return_value.all.return_value = []       # no stale
    summary = {"critical": [{"provider": "openrouter", "remaining_usd": 0.5}], "warnings": []}

    touched = _emit_or_clear_credit_notices(db, summary)

    assert touched == 1 and db.add.called
    notice = db.add.call_args[0][0]
    assert notice.notice_type == CREDIT_NOTICE_TYPE
    assert notice.severity == "error"          # critical -> error
    assert "openrouter" in notice.title
    assert notice.notice_metadata["level"] == "critical"


def test_credit_notice_warning_for_low():
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None
    db.query.return_value.filter.return_value.all.return_value = []
    summary = {"critical": [], "warnings": [{"provider": "openrouter", "remaining_usd": 3.0}]}

    _emit_or_clear_credit_notices(db, summary)

    notice = db.add.call_args[0][0]
    assert notice.severity == "warning" and notice.notice_metadata["level"] == "low"


def test_credit_notice_cleared_on_recovery():
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None
    stale = SimpleNamespace(is_active=True, updated_at=None,
                            notice_metadata={"provider": "openrouter"})
    db.query.return_value.filter.return_value.all.return_value = [stale]

    touched = _emit_or_clear_credit_notices(db, {"critical": [], "warnings": []})

    assert stale.is_active is False and touched == 1
    assert not db.add.called  # nothing flagged -> no new notice


def test_backlog_notice_created_above_threshold():
    db = MagicMock()
    db.query.return_value.filter.return_value.scalar.return_value = TASK_BACKLOG_NOTICE_THRESHOLD + 5
    db.query.return_value.filter.return_value.first.return_value = None

    changed = _emit_or_clear_backlog_notice(db)

    assert changed == 1 and db.add.called
    notice = db.add.call_args[0][0]
    assert notice.notice_type == BACKLOG_NOTICE_TYPE
    assert notice.notice_metadata["backlog"] == TASK_BACKLOG_NOTICE_THRESHOLD + 5


def test_backlog_notice_cleared_below_threshold():
    db = MagicMock()
    db.query.return_value.filter.return_value.scalar.return_value = 3  # below threshold
    existing = SimpleNamespace(is_active=True, updated_at=None)
    db.query.return_value.filter.return_value.first.return_value = existing

    changed = _emit_or_clear_backlog_notice(db)

    assert changed == 1 and existing.is_active is False
    assert not db.add.called
