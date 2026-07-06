"""Tests for the ``trigger_inbound_poll`` MCP tool on the communication server.

The tool is the agent-facing on-demand poll surface: after clicking
"send magic link" in a browser session, the agent calls
``trigger_inbound_poll`` so the platform pulls the verification mail
right now instead of waiting for the next 60-second Celery tick. It
delegates to ``poll_inbound_emails_job`` with three new optional
filters: ``ecosystem_id``, ``provider_ids``, and
``bypass_watch_due_check=True``.

What's tested here:

- The four validation guards (missing ecosystem_id, missing provider,
  cross-tenant provider, success case).
- The job is invoked with the right filter arguments.
- The job's return value is surfaced as ``summary`` to the caller.
- The job failing (raised exception) becomes an error response, not
  an unhandled traceback.

The polling job itself is mocked — its internal behaviour is covered
by separate scheduler tests. This file only asserts the wiring.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, patch

import pytest


# ---------------------------------------------------------------------------
# Fake harness
# ---------------------------------------------------------------------------

class _FakeQuery:
    def __init__(self, rows):
        self._rows = list(rows)
        self._filters = []

    def filter(self, *args, **kwargs):
        self._filters.extend(args)
        return self

    def first(self):
        rows = self._apply_filters()
        return rows[0] if rows else None

    def all(self):
        return self._apply_filters()

    def _apply_filters(self):
        rows = list(self._rows)
        for clause in self._filters:
            text = str(clause).lower()
            try:
                right = clause.right.value
            except AttributeError:
                right = None
            if "email_providers.id" in text and right is not None:
                rows = [r for r in rows if getattr(r, "id", None) == right]
        return rows


class _FakeDB:
    def __init__(self, providers=None):
        self.providers = list(providers or [])
        self.closed = False

    def query(self, model):
        name = model.__name__ if hasattr(model, "__name__") else str(model)
        if "EmailProvider" in name:
            return _FakeQuery(self.providers)
        return _FakeQuery([])

    def close(self):
        self.closed = True


class _FakeMCPServer:
    """Just enough of BaseMCPServer to invoke ``_trigger_inbound_poll``."""

    def __init__(self, db: _FakeDB):
        self._db = db

    def _get_db_session(self):
        return self._db


def _make_provider(provider_id: int = 7, ecosystem_id: int = 42):
    return SimpleNamespace(id=provider_id, ecosystem_id=ecosystem_id)


# ---------------------------------------------------------------------------
# Invoke the tool
# ---------------------------------------------------------------------------

async def _invoke(
    db: _FakeDB,
    *,
    ecosystem_id: Optional[int] = 42,
    provider_id: Optional[int] = None,
    mock_summary: Optional[Dict[str, Any]] = None,
    mock_raises: Optional[BaseException] = None,
) -> Dict[str, Any]:
    """Call ``_trigger_inbound_poll`` with the polling job mocked."""
    from modules.mcp_servers.communication.server import CommunicationServer

    server = _FakeMCPServer(db)

    job_mock = AsyncMock()
    if mock_raises is not None:
        job_mock.side_effect = mock_raises
    else:
        job_mock.return_value = mock_summary or {
            "providers_scanned": 1,
            "providers_polled": 1,
            "providers_skipped": 0,
            "providers_errored": 0,
            "emails_dispatched": 0,
            "per_provider": [],
        }

    target = (
        "modules.scheduler.inbound_email_polling.poll_inbound_emails_job"
    )
    with patch(target, job_mock):
        result = await CommunicationServer._trigger_inbound_poll(
            server,
            provider_id=provider_id,
            ecosystem_id=ecosystem_id,
        )
    return {"result": result, "job_mock": job_mock}


# ---------------------------------------------------------------------------
# Validation guards
# ---------------------------------------------------------------------------

class TestValidationGuards:

    @pytest.mark.asyncio
    async def test_missing_ecosystem_id_returns_error(self):
        out = await _invoke(_FakeDB(), ecosystem_id=None)
        assert out["result"]["status"] == "error"
        assert "ecosystem_id" in out["result"]["error"]
        # Job should NOT have been invoked when the guard fires.
        out["job_mock"].assert_not_called()

    @pytest.mark.asyncio
    async def test_missing_provider_returns_error(self):
        # provider_id is set, but no provider with that id exists
        db = _FakeDB(providers=[_make_provider(provider_id=7)])
        out = await _invoke(db, provider_id=999)
        assert out["result"]["status"] == "error"
        assert "999" in out["result"]["error"]
        out["job_mock"].assert_not_called()

    @pytest.mark.asyncio
    async def test_cross_tenant_provider_rejected(self):
        # Provider exists but belongs to a different ecosystem
        db = _FakeDB(providers=[_make_provider(provider_id=7, ecosystem_id=99)])
        out = await _invoke(db, ecosystem_id=42, provider_id=7)
        assert out["result"]["status"] == "error"
        assert "not permitted" in out["result"]["hint"].lower()
        out["job_mock"].assert_not_called()


# ---------------------------------------------------------------------------
# Happy paths
# ---------------------------------------------------------------------------

class TestHappyPath:

    @pytest.mark.asyncio
    async def test_polls_all_providers_in_ecosystem_when_no_provider_id(self):
        out = await _invoke(_FakeDB(), ecosystem_id=42)
        assert out["result"]["status"] == "success"
        # Job invoked with ecosystem scope and bypass flag, no provider_ids
        out["job_mock"].assert_awaited_once_with(
            ecosystem_id=42,
            provider_ids=None,
            bypass_watch_due_check=True,
        )

    @pytest.mark.asyncio
    async def test_polls_specific_provider(self):
        db = _FakeDB(providers=[_make_provider(provider_id=7, ecosystem_id=42)])
        out = await _invoke(db, ecosystem_id=42, provider_id=7)
        assert out["result"]["status"] == "success"
        out["job_mock"].assert_awaited_once_with(
            ecosystem_id=42,
            provider_ids=[7],
            bypass_watch_due_check=True,
        )

    @pytest.mark.asyncio
    async def test_surfaces_summary_from_job(self):
        summary = {
            "providers_scanned": 2,
            "providers_polled": 2,
            "providers_skipped": 0,
            "providers_errored": 0,
            "emails_dispatched": 3,
            "per_provider": [
                {"provider_id": 7, "emails_found": 2, "emails_dispatched": 2, "status": "polled"},
                {"provider_id": 8, "emails_found": 1, "emails_dispatched": 1, "status": "polled"},
            ],
        }
        out = await _invoke(_FakeDB(), ecosystem_id=42, mock_summary=summary)
        assert out["result"]["status"] == "success"
        assert out["result"]["summary"] == summary


# ---------------------------------------------------------------------------
# Error surfacing
# ---------------------------------------------------------------------------

class TestErrorSurfacing:

    @pytest.mark.asyncio
    async def test_polling_exception_becomes_error_response(self):
        out = await _invoke(
            _FakeDB(),
            ecosystem_id=42,
            mock_raises=RuntimeError("imap host unreachable"),
        )
        assert out["result"]["status"] == "error"
        assert "imap host unreachable" in out["result"]["error"]
