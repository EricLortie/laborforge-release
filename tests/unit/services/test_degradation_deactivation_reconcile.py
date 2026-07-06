"""An ecosystem DEACTIVATED by degradation must come back when the degradation
recovers. The normal path (_recover_entity) flips is_active in the same txn that
stamps recovered_at, but if that update was lost (crash mid-commit) or the state
recovered out of band, the ecosystem is stranded is_active=False forever — the
prod symptom on 'social' (id 3). reconcile_orphaned_deactivated_ecosystems is the
backstop; recovered_at IS NULL (not status) is the source of truth for 'active'.
"""
from __future__ import annotations

from types import SimpleNamespace

from modules.services.degradation_action_service import (
    reconcile_orphaned_deactivated_ecosystems,
)


class _EcoQuery:
    def __init__(self, ecos):
        self._ecos = ecos

    def filter(self, *a, **k):
        return self

    def all(self):
        return self._ecos


class _StateQuery:
    """Distinguishes the reconciler's two state lookups by the IS NULL / IS NOT
    NULL filter on recovered_at."""

    def __init__(self, active, recovered):
        self._active = list(active)
        self._recovered = list(recovered)
        self._mode = None

    def filter(self, *exprs, **k):
        for e in exprs:
            s = str(e).lower()
            if "is not null" in s:
                self._mode = "recovered"
            elif "is null" in s:
                self._mode = "active"
        return self

    def first(self):
        if self._mode == "recovered":
            return self._recovered[0] if self._recovered else None
        if self._mode == "active":
            return self._active[0] if self._active else None
        return None


class _AgentQuery:
    def __init__(self, agents):
        self._agents = agents

    def filter(self, *a, **k):
        return self

    def all(self):
        return self._agents


class _FakeDB:
    def __init__(self, ecos, active=(), recovered=(), agents=()):
        self._ecos = ecos
        self._active = active
        self._recovered = recovered
        self._agents = agents
        self.committed = False

    def query(self, model):
        name = getattr(model, "__name__", str(model))
        if "Ecosystem" in name:
            return _EcoQuery(self._ecos)
        if "Agent" in name:
            return _AgentQuery(self._agents)
        return _StateQuery(self._active, self._recovered)

    def commit(self):
        self.committed = True


def _eco(eco_id=3, settings=None):
    return SimpleNamespace(id=eco_id, name="social", is_active=False,
                           settings=settings if settings is not None else {})


def _state(recovered=False):
    return SimpleNamespace(recovered_at=(object() if recovered else None))


def test_reactivates_orphaned_deactivated_ecosystem():
    eco = _eco()
    # No active degradation, but a recovered one exists -> orphan, reactivate.
    db = _FakeDB([eco], active=[], recovered=[_state(recovered=True)])
    res = reconcile_orphaned_deactivated_ecosystems(db)
    assert res["ecosystems_reactivated"] == 1
    assert eco.is_active is True
    assert db.committed is True


def test_preserves_when_active_degradation_present():
    eco = _eco()
    db = _FakeDB([eco], active=[_state(recovered=False)], recovered=[_state(recovered=True)])
    res = reconcile_orphaned_deactivated_ecosystems(db)
    assert res["ecosystems_reactivated"] == 0
    assert res["skipped_active_degradation"] == 1
    assert eco.is_active is False


def test_skips_no_degradation_history():
    # Inactive but never degradation-managed (no recovered state) => intentional
    # / seed-disabled => do not touch.
    eco = _eco()
    db = _FakeDB([eco], active=[], recovered=[])
    res = reconcile_orphaned_deactivated_ecosystems(db)
    assert res["ecosystems_reactivated"] == 0
    assert res["skipped_no_degradation_history"] == 1
    assert eco.is_active is False


def test_skips_soft_deleted():
    eco = _eco(settings={"deactivated_by": "delete"})
    db = _FakeDB([eco], active=[], recovered=[_state(recovered=True)])
    res = reconcile_orphaned_deactivated_ecosystems(db)
    assert res["ecosystems_reactivated"] == 0
    assert res["skipped_intentional"] == 1
    assert eco.is_active is False


def test_skips_billing_suspended():
    eco = _eco(settings={"suspension_reason": "payment_failed"})
    db = _FakeDB([eco], active=[], recovered=[_state(recovered=True)])
    res = reconcile_orphaned_deactivated_ecosystems(db)
    assert res["skipped_intentional"] == 1
    assert eco.is_active is False


def test_no_inactive_ecosystems_is_noop():
    db = _FakeDB([], active=[], recovered=[])
    res = reconcile_orphaned_deactivated_ecosystems(db)
    assert res["candidate_ecosystems"] == 0
    assert res["ecosystems_reactivated"] == 0
    assert db.committed is False
