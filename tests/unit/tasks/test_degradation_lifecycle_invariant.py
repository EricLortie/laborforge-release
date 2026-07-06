"""The degradation-lifecycle janitor must keep the recovered_at/status invariant
in BOTH directions:

* status='healthy' but recovered_at=NULL  -> backfill recovered_at (existing),
* recovered_at SET but status!='healthy'  -> normalize status to 'healthy' (new).

The second direction fixes recovered-but-stale-status rows that some recovery
paths leave behind — which showed phantom degradation banners on the public
status page long after the platform recovered.
"""
from __future__ import annotations

from types import SimpleNamespace

from modules.tasks.degradation_lifecycle_tasks import (
    cleanup_stale_degradation_states_sync,
)


class _Q:
    """Distinguishes the two janitor queries by their filter expressions: the
    'mislabeled' query carries ``recovered_at IS NOT NULL``."""

    def __init__(self, stale_rows, mislabeled_rows):
        self._stale = stale_rows
        self._mislabeled = mislabeled_rows
        self._filters = []

    def filter(self, *exprs):
        self._filters.extend(str(e) for e in exprs)
        return self

    def all(self):
        joined = " ".join(self._filters).lower()
        if "is not null" in joined:
            return self._mislabeled
        return self._stale


class _FakeDB:
    def __init__(self, stale_rows, mislabeled_rows):
        self._stale = stale_rows
        self._mislabeled = mislabeled_rows
        self.committed = False

    def query(self, model):
        return _Q(self._stale, self._mislabeled)

    def commit(self):
        self.committed = True


def _row(status, recovered):
    return SimpleNamespace(
        id=1, scope="ecosystem", entity_id=1, threshold_key="ecosystem.llm_provider_health",
        status=status, recovered_at=(object() if recovered else None),
        degraded_at=None, updated_at=None,
    )


def test_normalizes_recovered_but_stale_status():
    # The prod bug: recovered_at SET, status still 'degraded'.
    row = _row(status="degraded", recovered=True)
    db = _FakeDB(stale_rows=[], mislabeled_rows=[row])
    res = cleanup_stale_degradation_states_sync(db)
    assert res["status_normalized"] == 1
    assert row.status == "healthy"
    assert db.committed is True


def test_backfills_recovered_at_on_stale_healthy():
    # Existing direction still works: healthy but recovered_at NULL.
    row = _row(status="healthy", recovered=False)
    db = _FakeDB(stale_rows=[row], mislabeled_rows=[])
    res = cleanup_stale_degradation_states_sync(db)
    assert res["marked_recovered"] == 1
    assert row.recovered_at is not None
    assert db.committed is True


def test_noop_when_clean():
    db = _FakeDB(stale_rows=[], mislabeled_rows=[])
    res = cleanup_stale_degradation_states_sync(db)
    assert res == {"scanned": 0, "marked_recovered": 0, "status_normalized": 0, "details": []}
    assert db.committed is False
