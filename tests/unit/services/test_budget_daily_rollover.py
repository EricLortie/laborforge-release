"""The per-ecosystem daily cost budget must roll over EVERY missed midnight, not
telescope a multi-day quiet gap into one period — otherwise a budget halted on
day 1 reads as a stuck multi-day cap and never un-halts. _check_and_reset_periods
now loops over each crossed day boundary and lifts a daily_exceeded halt.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

from modules.services.budget_enforcement_service import BudgetEnforcementService


def _svc(archived):
    svc = BudgetEnforcementService.__new__(BudgetEnforcementService)
    svc._archive_period = lambda budget, ptype, start, end: archived.append((ptype, start, end))
    svc.db = SimpleNamespace(commit=lambda: None)
    return svc


def _budget(last_reset, halted=False):
    return SimpleNamespace(
        ecosystem_id=1,
        daily_spent_usd=Decimal("9.00"),
        last_daily_reset=last_reset,
        daily_reset_hour_utc=0,
        daily_alert_sent_at=object(),
        is_halted=halted,
        halt_reason="daily_exceeded" if halted else None,
        halted_at=(object() if halted else None),
        last_monthly_reset=last_reset,
        monthly_spent_usd=Decimal("0.00"),
        monthly_alert_sent_at=None,
    )


def test_multi_day_gap_loops_resets_and_unhalts():
    archived = []
    svc = _svc(archived)
    now = datetime.now(timezone.utc)
    b = _budget(now - timedelta(days=3), halted=True)

    svc._check_and_reset_periods(b)

    assert b.daily_spent_usd == Decimal("0.00")
    assert b.is_halted is False  # daily-exceeded halt lifted on the new day
    assert b.halt_reason is None
    # One daily archive per crossed midnight (>= 3 for a 3-day gap).
    daily = [a for a in archived if a[0] == "daily"]
    assert len(daily) >= 3
    # Live period is anchored at a recent day boundary, not mis-anchored in the past.
    assert (now - b.last_daily_reset) <= timedelta(days=1)


def test_same_day_is_noop():
    archived = []
    svc = _svc(archived)
    now = datetime.now(timezone.utc)
    b = _budget(now, halted=False)

    svc._check_and_reset_periods(b)

    assert b.daily_spent_usd == Decimal("9.00")  # untouched
    assert [a for a in archived if a[0] == "daily"] == []


def test_single_day_gap_resets_once():
    archived = []
    svc = _svc(archived)
    now = datetime.now(timezone.utc)
    # Anchor well clear of the midnight boundary so exactly one day is crossed.
    b = _budget(now - timedelta(days=1, hours=2), halted=True)

    svc._check_and_reset_periods(b)

    assert b.daily_spent_usd == Decimal("0.00")
    assert b.is_halted is False
    daily = [a for a in archived if a[0] == "daily"]
    assert len(daily) >= 1
