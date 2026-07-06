"""The orphaned-degradation-pause reconciler must clear an ecosystem left
``paused`` with ``source=degradation`` when no *unrecovered* backing
``DegradationState`` justifies it, and preserve the pause while a genuinely
active (``recovered_at IS NULL``) degradation still exists.

``recovered_at`` — not ``status`` — is the source of truth for "still active":
the recovery path stamps ``recovered_at`` but can leave ``status`` at
'degraded'. The fake DB below models the reconciler's ``recovered_at IS NULL``
filter so a recovered-but-stale-status row does NOT preserve the pause — the bug
that left all ecosystems paused after a restart re-tripped then recovered the
provider-health degradation.

Wired to a recurring beat (reconcile_degradation_activity_pauses) so orphaned
pauses self-heal instead of blocking the ecosystem forever.
"""
from __future__ import annotations

from types import SimpleNamespace

from modules.services.degradation_action_service import (
    reconcile_orphaned_degradation_activity_pauses,
)


class _EcoQuery:
    def __init__(self, ecos):
        self._ecos = ecos

    def filter(self, *a, **k):
        return self

    def all(self):
        return self._ecos


class _StateQuery:
    """Models the reconciler's active-state query, applying the
    ``recovered_at IS NULL`` filter (detected from the query expressions) so a
    recovered-but-stale-status row is correctly excluded."""

    def __init__(self, states):
        self._states = list(states)
        self._require_unrecovered = False

    def filter(self, *exprs, **k):
        for expr in exprs:
            if "recovered_at" in str(expr).lower():
                self._require_unrecovered = True
        return self

    def first(self):
        for s in self._states:
            if self._require_unrecovered and getattr(s, "recovered_at", None) is not None:
                continue
            return s
        return None


class _FakeDB:
    def __init__(self, ecos, state_rows):
        self._ecos = ecos
        self._state_rows = list(state_rows)
        self.committed = False

    def query(self, model):
        name = getattr(model, "__name__", str(model))
        if "Ecosystem" in name:
            return _EcoQuery(self._ecos)
        return _StateQuery(self._state_rows)

    def commit(self):
        self.committed = True


def _paused_eco(eco_id=1):
    return SimpleNamespace(
        id=eco_id,
        settings={
            "activity_control": {
                "mode": "paused",
                "source": "degradation",
                "threshold_key": "ecosystem.llm_provider_health",
            },
            "other": "keep-me",
        },
    )


def _state(recovered=False):
    return SimpleNamespace(recovered_at=(object() if recovered else None))


def test_clears_orphaned_pause_with_no_states():
    eco = _paused_eco()
    db = _FakeDB([eco], state_rows=[])  # no backing degradation at all -> orphan
    res = reconcile_orphaned_degradation_activity_pauses(db)
    assert res["pauses_cleared"] == 1
    assert res["pauses_preserved"] == 0
    assert "activity_control" not in eco.settings  # pause removed
    assert eco.settings.get("other") == "keep-me"  # rest of settings untouched
    assert db.committed is True


def test_clears_when_states_are_recovered():
    # The real prod bug: degraded rows exist but every recovered_at is SET, so
    # the recovered_at-IS-NULL filter excludes them -> the pause is orphaned.
    # (Without the filter this preserves the pause forever.)
    eco = _paused_eco()
    db = _FakeDB([eco], state_rows=[_state(recovered=True), _state(recovered=True)])
    res = reconcile_orphaned_degradation_activity_pauses(db)
    assert res["pauses_cleared"] == 1
    assert "activity_control" not in eco.settings


def test_preserves_pause_with_unrecovered_state():
    eco = _paused_eco()
    db = _FakeDB([eco], state_rows=[_state(recovered=False)])  # genuinely active
    res = reconcile_orphaned_degradation_activity_pauses(db)
    assert res["pauses_cleared"] == 0
    assert res["pauses_preserved"] == 1
    assert "activity_control" in eco.settings  # pause kept
    assert db.committed is False


def test_no_paused_ecosystems_is_noop():
    db = _FakeDB([], state_rows=[])
    res = reconcile_orphaned_degradation_activity_pauses(db)
    assert res == {"candidate_ecosystems": 0, "pauses_cleared": 0, "pauses_preserved": 0}
    assert db.committed is False
