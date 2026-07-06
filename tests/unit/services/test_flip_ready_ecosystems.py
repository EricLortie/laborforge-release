"""Phase 3: flip_ready_ecosystems convergence sweep.

Shared by the seed (post-audit flip) and the beat sweep. Flips provisioning
ecosystems that have become ready; leaves the rest provisioning.
"""

from unittest.mock import MagicMock, patch

from modules.services import activity_readiness as ar


def _ready(eid, ready, reasons=()):
    return ar.EcosystemReadiness(ecosystem_id=eid, ready=ready, reasons=list(reasons))


def test_flips_ready_leaves_not_ready():
    db = MagicMock()
    with patch.object(ar, "list_provisioning_ecosystem_ids", return_value=[2, 3, 4]), patch.object(
        ar,
        "compute_ecosystem_ready",
        side_effect=lambda d, eid: _ready(eid, eid in (2, 4), () if eid in (2, 4) else ["content_vectorizing:5"]),
    ), patch.object(ar, "clear_ecosystem_provisioning") as clear:
        summary = ar.flip_ready_ecosystems(db, source="test")
    assert sorted(summary["flipped"]) == [2, 4]
    assert [s["ecosystem_id"] for s in summary["still_provisioning"]] == [3]
    assert summary["checked"] == 3
    assert clear.call_count == 2


def test_restricts_to_ecosystem_ids():
    db = MagicMock()
    with patch.object(ar, "list_provisioning_ecosystem_ids", return_value=[2, 3, 4]), patch.object(
        ar, "compute_ecosystem_ready", side_effect=lambda d, eid: _ready(eid, True)
    ), patch.object(ar, "clear_ecosystem_provisioning") as clear:
        summary = ar.flip_ready_ecosystems(db, ecosystem_ids=[3], source="test")
    assert summary["flipped"] == [3]
    assert summary["checked"] == 1
    assert clear.call_count == 1


def test_no_provisioning_is_noop():
    db = MagicMock()
    with patch.object(ar, "list_provisioning_ecosystem_ids", return_value=[]), patch.object(
        ar, "clear_ecosystem_provisioning"
    ) as clear:
        summary = ar.flip_ready_ecosystems(db, source="test")
    assert summary == {"flipped": [], "still_provisioning": [], "checked": 0}
    assert clear.call_count == 0


def _flip_with_age(age_hours):
    """Run flip with one not-ready ecosystem whose provisioning LoadState started
    `age_hours` ago, returning its still_provisioning entry."""
    from datetime import datetime, timezone, timedelta

    db = MagicMock()
    started = datetime.now(timezone.utc) - timedelta(hours=age_hours)
    # The enrichment query: db.query(LoadState.entity_id, LoadState.started_at)...all()
    db.query.return_value.filter.return_value.all.return_value = [(7, started)]
    with patch.object(ar, "list_provisioning_ecosystem_ids", return_value=[7]), patch.object(
        ar, "compute_ecosystem_ready", side_effect=lambda d, e: _ready(7, False, ["onboarding_pending:3"])
    ), patch.object(ar, "clear_ecosystem_provisioning"):
        summary = ar.flip_ready_ecosystems(db, source="test")
    return summary["still_provisioning"][0]


def test_long_provisioning_flagged_stuck():
    s = _flip_with_age(age_hours=5)
    assert s["ecosystem_id"] == 7
    assert s["stuck"] is True
    assert s["age_hours"] >= 4.9


def test_recent_provisioning_not_stuck():
    s = _flip_with_age(age_hours=0.1)
    assert s["stuck"] is False
    assert s["age_hours"] < ar.STUCK_PROVISIONING_ALERT_HOURS
