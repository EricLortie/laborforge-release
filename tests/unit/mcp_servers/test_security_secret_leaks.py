"""Tests for the secret-leak MCP tools on ``SecurityServer``.

Two tools to lock down:

  - ``list_secret_leaks``: read-only filter over ``SecretLeakAlert``,
    ecosystem-scoped, with status / shape / confidence filters and a
    capped limit.
  - ``scrub_secret_leak``: write action (``scrub`` or ``dismiss``)
    dispatching to ``SecretScrubberService`` and surfacing its typed
    errors as structured error codes.

The underlying service behavior is already covered in
``tests/unit/services/test_secret_scrubber_service.py`` — this file
just verifies the MCP wrapper translates inputs/outputs correctly
and enforces the ecosystem_id requirement.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from modules.mcp_servers.security.server import SecurityServer


# ---------------------------------------------------------------------------
# Fake alert + helper
# ---------------------------------------------------------------------------

class _FakeAlert:
    def __init__(self, **kw):
        defaults = dict(
            id=1,
            ecosystem_id=42,
            source_table="messages",
            source_id=100,
            source_column="content",
            source_path="",
            span_start=14,
            span_end=33,
            suspected_shape="gmail_app_password",
            confidence=0.85,
            preview="jknq…qacw",
            detector_note=None,
            detector_version="1.0.0",
            status="open",
            resolved_at=None,
            resolved_by_user_id=None,
            resolved_by_agent_id=None,
            resolution_reason=None,
            scrub_credential_namespace=None,
            scrub_credential_identifier=None,
            scrub_token=None,
            notification_id=None,
            created_at=None,
            updated_at=None,
        )
        defaults.update(kw)
        for k, v in defaults.items():
            setattr(self, k, v)


class _FakeQuery:
    """Captures the filter chain so tests can assert on it without
    needing a real SQL backend."""

    def __init__(self, rows):
        self._rows = list(rows)
        self.applied_filters = []
        self._limit = None
        self._order_desc = False

    def filter(self, *clauses):
        for c in clauses:
            self.applied_filters.append(str(c))
        return self

    def order_by(self, *a, **kw):
        self._order_desc = True
        return self

    def limit(self, n):
        self._limit = n
        return self

    def all(self):
        rows = self._rows
        if self._limit is not None:
            rows = rows[: self._limit]
        return rows


def _server_with_fake_db(rows):
    server = SecurityServer()
    fake_db = MagicMock()
    fake_db.query.return_value = _FakeQuery(rows)
    server._get_db_session = MagicMock(return_value=fake_db)
    return server, fake_db


# ---------------------------------------------------------------------------
# list_secret_leaks
# ---------------------------------------------------------------------------

class TestListSecretLeaks:

    def test_returns_serialized_alerts(self):
        alert = _FakeAlert(id=42, suspected_shape="openai_key", confidence=0.95)
        server, _ = _server_with_fake_db([alert])

        import asyncio
        result = asyncio.run(server._list_secret_leaks(ecosystem_id=42))

        assert result["status"] == "success"
        assert result["count"] == 1
        assert result["alerts"][0]["id"] == 42
        assert result["alerts"][0]["detection"]["suspected_shape"] == "openai_key"
        assert result["alerts"][0]["detection"]["confidence"] == 0.95
        # Preview present; raw value never appears in the wire format.
        assert result["alerts"][0]["detection"]["preview"] == "jknq…qacw"

    def test_missing_ecosystem_id_errors(self):
        server, _ = _server_with_fake_db([])
        import asyncio
        result = asyncio.run(server._list_secret_leaks())
        assert result["status"] == "error"
        assert "ecosystem_id" in result["error"]

    def test_defaults_to_open_status(self):
        server, _ = _server_with_fake_db([])
        import asyncio
        result = asyncio.run(server._list_secret_leaks(ecosystem_id=42))
        assert result["filter"]["status"] == "open"

    def test_limit_is_capped_at_500(self):
        server, _ = _server_with_fake_db([])
        import asyncio
        result = asyncio.run(server._list_secret_leaks(ecosystem_id=42, limit=99999))
        assert result["filter"]["limit"] == 500

    def test_serialized_shape_carries_source_coordinates(self):
        alert = _FakeAlert(
            source_table="messages", source_id=1831,
            source_column="content", span_start=14, span_end=33,
        )
        server, _ = _server_with_fake_db([alert])
        import asyncio
        result = asyncio.run(server._list_secret_leaks(ecosystem_id=42))
        source = result["alerts"][0]["source"]
        assert source["table"] == "messages"
        assert source["id"] == 1831
        assert source["column"] == "content"
        assert source["span_start"] == 14
        assert source["span_end"] == 33


# ---------------------------------------------------------------------------
# scrub_secret_leak
# ---------------------------------------------------------------------------

class TestScrubSecretLeak:

    def _patched_scrubber(self, **scrub_kwargs):
        """Patch SecretScrubberService at the import site (the MCP
        tool does a deferred import)."""
        return patch(
            "modules.services.secret_scrubber_service.SecretScrubberService",
            **scrub_kwargs,
        )

    def test_missing_ecosystem_id_errors(self):
        server = SecurityServer()
        import asyncio
        result = asyncio.run(server._scrub_secret_leak(alert_id=1))
        assert result["status"] == "error"

    def test_invalid_action_errors(self):
        server = SecurityServer()
        server._get_db_session = MagicMock(return_value=MagicMock())
        import asyncio
        result = asyncio.run(server._scrub_secret_leak(
            alert_id=1, action="explode", ecosystem_id=42,
        ))
        assert result["status"] == "error"
        assert "scrub" in result["error"].lower()

    def test_dismiss_requires_reason(self):
        server = SecurityServer()
        server._get_db_session = MagicMock(return_value=MagicMock())
        import asyncio
        result = asyncio.run(server._scrub_secret_leak(
            alert_id=1, action="dismiss", ecosystem_id=42,
        ))
        assert result["status"] == "error"
        assert "reason" in result["error"].lower()

    def test_scrub_success_returns_credential_pointer(self):
        server = SecurityServer()
        server._get_db_session = MagicMock(return_value=MagicMock())

        from modules.services.secret_scrubber_service import ScrubResult

        with patch(
            "modules.services.secret_scrubber_service.SecretScrubberService"
        ) as ServiceCls:
            instance = ServiceCls.return_value
            instance.scrub_alert.return_value = ScrubResult(
                alert_id=42,
                status="scrubbed",
                credential_namespace="leak_intake",
                credential_identifier="leak-42-abc12345",
                scrub_token="<<secret:leak_intake/leak-42-abc12345>>",
                preview="jknq…qacw",
            )

            import asyncio
            result = asyncio.run(server._scrub_secret_leak(
                alert_id=42, action="scrub", ecosystem_id=42,
                reason="real Gmail app password",
            ))

        assert result["status"] == "success"
        assert result["action"] == "scrub"
        assert result["alert_id"] == 42
        assert result["alert_status"] == "scrubbed"
        assert result["credential_namespace"] == "leak_intake"
        assert "leak-42-" in result["credential_identifier"]
        assert result["scrub_token"].startswith("<<secret:")
        assert result["preview"] == "jknq…qacw"

    def test_dismiss_success_returns_status(self):
        server = SecurityServer()
        server._get_db_session = MagicMock(return_value=MagicMock())

        with patch(
            "modules.services.secret_scrubber_service.SecretScrubberService"
        ) as ServiceCls:
            instance = ServiceCls.return_value
            instance.dismiss_alert.return_value = {
                "alert_id": 42, "status": "dismissed",
                "reason": "legit public bot id",
            }

            import asyncio
            result = asyncio.run(server._scrub_secret_leak(
                alert_id=42, action="dismiss", ecosystem_id=42,
                reason="legit public bot id",
            ))

        assert result["status"] == "success"
        assert result["action"] == "dismiss"
        assert result["alert_id"] == 42
        assert result["reason"] == "legit public bot id"

    def test_alert_not_found_maps_to_error_code(self):
        server = SecurityServer()
        server._get_db_session = MagicMock(return_value=MagicMock())

        from modules.services.secret_scrubber_service import AlertNotFound

        with patch(
            "modules.services.secret_scrubber_service.SecretScrubberService"
        ) as ServiceCls:
            instance = ServiceCls.return_value
            instance.scrub_alert.side_effect = AlertNotFound("missing")

            import asyncio
            result = asyncio.run(server._scrub_secret_leak(
                alert_id=999, ecosystem_id=42,
            ))

        assert result["status"] == "error"
        assert result["error_code"] == "not_found"

    def test_already_resolved_maps_to_error_code(self):
        server = SecurityServer()
        server._get_db_session = MagicMock(return_value=MagicMock())

        from modules.services.secret_scrubber_service import AlertAlreadyResolved

        with patch(
            "modules.services.secret_scrubber_service.SecretScrubberService"
        ) as ServiceCls:
            instance = ServiceCls.return_value
            instance.scrub_alert.side_effect = AlertAlreadyResolved("dismissed")

            import asyncio
            result = asyncio.run(server._scrub_secret_leak(
                alert_id=42, ecosystem_id=42,
            ))

        assert result["status"] == "error"
        assert result["error_code"] == "already_resolved"

    def test_source_text_drift_maps_to_error_code(self):
        server = SecurityServer()
        server._get_db_session = MagicMock(return_value=MagicMock())

        from modules.services.secret_scrubber_service import SourceTextDrift

        with patch(
            "modules.services.secret_scrubber_service.SecretScrubberService"
        ) as ServiceCls:
            instance = ServiceCls.return_value
            instance.scrub_alert.side_effect = SourceTextDrift("stale")

            import asyncio
            result = asyncio.run(server._scrub_secret_leak(
                alert_id=42, ecosystem_id=42,
            ))

        assert result["status"] == "error"
        assert result["error_code"] == "source_text_drift"
