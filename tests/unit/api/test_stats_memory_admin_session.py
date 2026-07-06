"""The platform memory aggregate must run cross-tenant (BYPASSRLS).

`agent_memories` is RLS-protected; the public /stats endpoint carries no tenant
context, so querying it via the request-path (RLS-restricted) session
fail-closes to zero rows -- the page showed memory.total=0 while the real count
was 261. `_get_stats_memory_metrics` must route to the admin (BYPASSRLS) session.
Hermetic: no DB.
"""
from __future__ import annotations

import logging
from unittest.mock import MagicMock

from modules import database as db_mod
import modules.api.public_helpers.stats as stats_mod


def test_memory_metrics_routes_to_admin_session(monkeypatch):
    events = {"made": 0, "closed": 0}

    class FakeAdmin:
        def __init__(self):
            events["made"] += 1

        def query(self, *a, **k):
            # We only assert routing here; raising lands in the function's
            # except path (available=False) without mocking the whole chain.
            raise RuntimeError("admin-query-reached")

        def close(self):
            events["closed"] += 1

    monkeypatch.setattr(db_mod, "AdminSessionLocal", FakeAdmin)

    request_db = MagicMock(name="rls_restricted_request_session")
    request_db.query.side_effect = AssertionError(
        "request session was queried -- RLS-blind, would fail-close to 0"
    )

    out = stats_mod._get_stats_memory_metrics(request_db, logging.getLogger("test"))

    # Admin session opened + closed; request session never touched.
    assert events["made"] == 1
    assert events["closed"] == 1
    request_db.query.assert_not_called()
    # The raised admin query is handled gracefully (still reports source=live).
    assert out["available"] is False
    assert out["source"] == "live"
