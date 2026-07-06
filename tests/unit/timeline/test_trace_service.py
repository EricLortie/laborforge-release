"""Phase 4: TraceService visibility + not-found + otel-link.

Covers the access gate (raises before any assembly query runs), the empty-trace
path, and the OTEL deep-link gating. The full multi-table reconstruction is
verified live post-deploy.
"""
from unittest.mock import MagicMock

import pytest

from modules.timeline.activity_query_service import ActivityAccessError, ActivityPrincipal
from modules.timeline.trace_service import TraceService


def _svc(ecosystems):
    s = TraceService(MagicMock())
    s._trace_ecosystems = lambda tid: set(ecosystems)  # type: ignore[assignment]
    return s


def test_expand_requires_trace_id():
    s = TraceService(MagicMock())
    with pytest.raises(ActivityAccessError):
        s.expand(ActivityPrincipal(is_superuser=True, platform_ok=True), "")


def test_expand_not_found_when_no_rows():
    s = _svc(set())
    res = s.expand(ActivityPrincipal(is_superuser=True, platform_ok=True), "deadbeef")
    assert res["found"] is False
    assert res["ecosystems"] == []


def test_expand_denied_when_trace_outside_principal():
    s = _svc({2})
    p = ActivityPrincipal(member_ecosystem_ids=frozenset({1}))
    with pytest.raises(ActivityAccessError):
        s.expand(p, "abc")


def test_otel_link_disabled_by_default(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_ENABLED", raising=False)
    assert TraceService._otel_link("abc") is None


def test_otel_link_enabled(monkeypatch):
    monkeypatch.setenv("OTEL_EXPORTER_ENABLED", "true")
    monkeypatch.setenv("OTEL_TRACE_UI_URL", "http://phoenix:6006")
    assert TraceService._otel_link("abc") == "http://phoenix:6006?trace_id=abc"
