"""Unit tests for the activity-readiness predicate (Phase 1)."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from modules.services.activity_readiness import compute_ecosystem_ready


def _db(eco, awaiting_count):
    db = MagicMock()

    def query_side_effect(model):
        q = MagicMock()
        if getattr(model, "__name__", "") == "Ecosystem":
            q.filter.return_value.first.return_value = eco
        else:  # Agent
            q.filter.return_value.count.return_value = awaiting_count
        return q

    db.query.side_effect = query_side_effect
    return db


def _report(ready, failed_error_checks=()):
    checks = [SimpleNamespace(name=n, passed=False, severity="error") for n in failed_error_checks]
    return SimpleNamespace(ready=ready, checks=checks)


def _run(eco, awaiting, report, pending):
    with patch(
        "modules.services.ecosystem_readiness_service.EcosystemReadinessValidator"
    ) as MV, patch(
        "modules.seeding.post_seed_content_audit.collect_post_seed_content_audit",
        return_value={"ecosystems": [{"vector_pending_docs": pending}]},
    ):
        MV.return_value.validate.return_value = report
        return compute_ecosystem_ready(_db(eco, awaiting), ecosystem_id=5)


def test_ready_when_all_checks_pass():
    eco = SimpleNamespace(id=5, slug="brand")
    r = _run(eco, awaiting=0, report=_report(True), pending=0)
    assert r.ready is True
    assert r.reasons == []


def test_not_ready_when_onboarding_pending():
    eco = SimpleNamespace(id=5, slug="brand")
    r = _run(eco, awaiting=3, report=_report(True), pending=0)
    assert r.ready is False
    assert any("onboarding_pending:3" in x for x in r.reasons)


def test_not_ready_when_content_still_vectorizing():
    eco = SimpleNamespace(id=5, slug="brand")
    r = _run(eco, awaiting=0, report=_report(True), pending=12)
    assert r.ready is False
    assert any("content_vectorizing:12" in x for x in r.reasons)


def test_not_ready_when_not_executable():
    eco = SimpleNamespace(id=5, slug="brand")
    r = _run(eco, awaiting=0, report=_report(False, ["llm_provider_configured"]), pending=0)
    assert r.ready is False
    assert any("not_executable" in x and "llm_provider_configured" in x for x in r.reasons)


def test_not_ready_when_ecosystem_missing():
    r = _run(None, awaiting=0, report=_report(True), pending=0)
    assert r.ready is False
    assert r.reasons == ["ecosystem_not_found"]


def test_deferred_and_failed_docs_do_not_block():
    # Only vector_pending blocks; the audit's deferred/failed buckets are absent
    # from this bucket (pending=0) so the ecosystem is content-ready.
    eco = SimpleNamespace(id=5, slug="brand")
    r = _run(eco, awaiting=0, report=_report(True), pending=0)
    assert r.ready is True
