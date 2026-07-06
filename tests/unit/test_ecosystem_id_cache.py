"""
Ecosystem-id resolution must not block the event loop per request (Phase E).

The logging, error-handling, and RLS middlewares resolved the request tenant by
issuing a synchronous Ecosystem lookup inside an async def — one blocking DB
round-trip on the event loop for every slug/domain-routed request. They now
share a short-TTL cache so the lookup runs at most once per key per TTL. These
tests lock the caching, negative-caching, TTL expiry, and empty-input
short-circuit.
"""

from unittest.mock import MagicMock

import pytest

import modules.middleware as mw


@pytest.fixture(autouse=True)
def _clear_cache():
    mw._ECO_ID_CACHE.clear()
    yield
    mw._ECO_ID_CACHE.clear()


def _mock_sessionlocal(row_value):
    session = MagicMock()
    session.query.return_value.filter_by.return_value.first.return_value = row_value
    return MagicMock(return_value=session)


def test_slug_resolution_is_cached(monkeypatch):
    factory = _mock_sessionlocal((7,))
    monkeypatch.setattr(mw, "SessionLocal", factory)
    assert mw._ecosystem_id_by_slug("Acme") == 7
    assert mw._ecosystem_id_by_slug("acme") == 7  # case-insensitive same key
    assert factory.call_count == 1  # second call served from cache


def test_negative_result_is_cached(monkeypatch):
    factory = _mock_sessionlocal(None)
    monkeypatch.setattr(mw, "SessionLocal", factory)
    assert mw._ecosystem_id_by_slug("ghost") is None
    assert mw._ecosystem_id_by_slug("ghost") is None
    assert factory.call_count == 1  # don't re-query a known miss within TTL


def test_empty_input_short_circuits_without_db(monkeypatch):
    factory = _mock_sessionlocal((1,))
    monkeypatch.setattr(mw, "SessionLocal", factory)
    assert mw._ecosystem_id_by_slug("") is None
    assert mw._ecosystem_id_by_slug(None) is None
    assert mw._ecosystem_id_by_custom_domain("") is None
    assert factory.call_count == 0


def test_ttl_expiry_requeries(monkeypatch):
    factory = _mock_sessionlocal((3,))
    monkeypatch.setattr(mw, "SessionLocal", factory)
    monkeypatch.setattr(mw, "_ECO_ID_CACHE_TTL", 0.0)  # everything immediately stale
    assert mw._ecosystem_id_by_slug("acme") == 3
    assert mw._ecosystem_id_by_slug("acme") == 3
    assert factory.call_count == 2


def test_custom_domain_resolution_is_cached(monkeypatch):
    factory = _mock_sessionlocal((9,))
    monkeypatch.setattr(mw, "SessionLocal", factory)
    assert mw._ecosystem_id_by_custom_domain("Acme.com") == 9
    assert mw._ecosystem_id_by_custom_domain("acme.com") == 9
    assert factory.call_count == 1
