"""Unit tests for email-attachment plumbing on the Communication MCP server.

Covers:
- ``_resolve_email_attachments`` helper: ``file_id`` refs into FileRecord +
  inline base64 specs, plus all the validation/error branches.
- The four MCP tools that now accept ``attachments``: ``send_email``,
  ``send_notification``, ``send_bulk_notifications``, ``reply_to_email``.
"""

from __future__ import annotations

import base64
import io
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def server():
    from modules.mcp_servers.communication.server import CommunicationServer

    return CommunicationServer()


@pytest.fixture
def mock_db():
    return MagicMock()


def _file_record(*, file_id=42, ecosystem_id=1, filename="report.pdf", content_type="application/pdf"):
    """Build a fake FileRecord row."""
    fr = MagicMock()
    fr.id = file_id
    fr.ecosystem_id = ecosystem_id
    fr.original_filename = filename
    fr.content_type = content_type
    return fr


def _patch_file_lookup(db, file_record):
    """Wire ``db.query(FileRecord).filter(...).first()`` to return file_record."""
    db.query.return_value.filter.return_value.first.return_value = file_record


# ---------------------------------------------------------------------------
# _resolve_email_attachments
# ---------------------------------------------------------------------------


class TestResolveEmailAttachments:
    @pytest.mark.asyncio
    async def test_returns_empty_list_for_none(self, server, mock_db):
        result = await server._resolve_email_attachments(mock_db, 1, None)
        assert result == []

    @pytest.mark.asyncio
    async def test_returns_empty_list_for_empty(self, server, mock_db):
        result = await server._resolve_email_attachments(mock_db, 1, [])
        assert result == []

    @pytest.mark.asyncio
    async def test_rejects_non_list(self, server, mock_db):
        with pytest.raises(ValueError, match="must be a list"):
            await server._resolve_email_attachments(mock_db, 1, {"file_id": 1})  # type: ignore[arg-type]

    @pytest.mark.asyncio
    async def test_rejects_too_many(self, server, mock_db):
        specs = [{"file_id": i} for i in range(11)]
        with pytest.raises(ValueError, match="too many attachments"):
            await server._resolve_email_attachments(mock_db, 1, specs, max_count=10)

    @pytest.mark.asyncio
    async def test_rejects_non_dict_spec(self, server, mock_db):
        with pytest.raises(ValueError, match="must be a dict"):
            await server._resolve_email_attachments(mock_db, 1, ["not-a-dict"])

    @pytest.mark.asyncio
    async def test_rejects_spec_without_file_id_or_inline(self, server, mock_db):
        with pytest.raises(ValueError, match="file_id"):
            await server._resolve_email_attachments(mock_db, 1, [{"filename": "x"}])

    # ---- file_id refs ----

    @pytest.mark.asyncio
    async def test_file_id_resolves_via_storage_service(self, server, mock_db):
        fr = _file_record(file_id=42, filename="report.pdf", content_type="application/pdf")
        _patch_file_lookup(mock_db, fr)

        fake_storage = MagicMock()
        fake_storage.download_file = AsyncMock(return_value=io.BytesIO(b"PDFBYTES"))

        with patch(
            "modules.services.file_storage_service.FileStorageService",
            return_value=fake_storage,
        ):
            attachments = await server._resolve_email_attachments(
                mock_db, 1, [{"file_id": 42}],
            )

        assert len(attachments) == 1
        att = attachments[0]
        assert att.filename == "report.pdf"
        assert att.content_type == "application/pdf"
        assert att.content == b"PDFBYTES"
        fake_storage.download_file.assert_awaited_once_with(42)

    @pytest.mark.asyncio
    async def test_file_id_overrides_filename_and_content_type(self, server, mock_db):
        fr = _file_record(file_id=42, filename="real-name.bin", content_type="application/octet-stream")
        _patch_file_lookup(mock_db, fr)

        fake_storage = MagicMock()
        fake_storage.download_file = AsyncMock(return_value=io.BytesIO(b"x"))

        with patch(
            "modules.services.file_storage_service.FileStorageService",
            return_value=fake_storage,
        ):
            attachments = await server._resolve_email_attachments(
                mock_db,
                1,
                [
                    {
                        "file_id": 42,
                        "filename": "branded.pdf",
                        "content_type": "application/pdf",
                    }
                ],
            )

        assert attachments[0].filename == "branded.pdf"
        assert attachments[0].content_type == "application/pdf"

    @pytest.mark.asyncio
    async def test_file_id_must_be_int(self, server, mock_db):
        with pytest.raises(ValueError, match="file_id must be an int"):
            await server._resolve_email_attachments(mock_db, 1, [{"file_id": "42"}])

    @pytest.mark.asyncio
    async def test_file_id_not_found_in_ecosystem(self, server, mock_db):
        mock_db.query.return_value.filter.return_value.first.return_value = None
        with pytest.raises(ValueError, match="not found in ecosystem 1"):
            await server._resolve_email_attachments(mock_db, 1, [{"file_id": 42}])

    @pytest.mark.asyncio
    async def test_file_id_storage_returns_none(self, server, mock_db):
        fr = _file_record(file_id=42)
        _patch_file_lookup(mock_db, fr)

        fake_storage = MagicMock()
        fake_storage.download_file = AsyncMock(return_value=None)

        with patch(
            "modules.services.file_storage_service.FileStorageService",
            return_value=fake_storage,
        ):
            with pytest.raises(ValueError, match="could not be downloaded"):
                await server._resolve_email_attachments(
                    mock_db, 1, [{"file_id": 42}],
                )

    @pytest.mark.asyncio
    async def test_file_id_falls_back_to_octet_stream_when_record_has_none(self, server, mock_db):
        fr = _file_record(file_id=42, filename="x.bin", content_type=None)
        _patch_file_lookup(mock_db, fr)

        fake_storage = MagicMock()
        fake_storage.download_file = AsyncMock(return_value=io.BytesIO(b"x"))

        with patch(
            "modules.services.file_storage_service.FileStorageService",
            return_value=fake_storage,
        ):
            attachments = await server._resolve_email_attachments(
                mock_db, 1, [{"file_id": 42}],
            )

        assert attachments[0].content_type == "application/octet-stream"

    # ---- inline base64 ----

    @pytest.mark.asyncio
    async def test_inline_base64_decodes(self, server, mock_db):
        data = b"hello world"
        encoded = base64.b64encode(data).decode("ascii")
        attachments = await server._resolve_email_attachments(
            mock_db,
            1,
            [
                {
                    "filename": "hello.txt",
                    "content_type": "text/plain",
                    "data_base64": encoded,
                }
            ],
        )
        assert len(attachments) == 1
        assert attachments[0].filename == "hello.txt"
        assert attachments[0].content_type == "text/plain"
        assert attachments[0].content == data

    @pytest.mark.asyncio
    async def test_inline_requires_filename(self, server, mock_db):
        with pytest.raises(ValueError, match="filename is required"):
            await server._resolve_email_attachments(
                mock_db,
                1,
                [{"data_base64": base64.b64encode(b"x").decode()}],
            )

    @pytest.mark.asyncio
    async def test_inline_rejects_invalid_base64(self, server, mock_db):
        with pytest.raises(ValueError, match="invalid base64"):
            await server._resolve_email_attachments(
                mock_db,
                1,
                [
                    {
                        "filename": "x.txt",
                        "data_base64": "this isn't valid base64 !!!",
                    }
                ],
            )

    @pytest.mark.asyncio
    async def test_inline_defaults_content_type_to_octet_stream(self, server, mock_db):
        attachments = await server._resolve_email_attachments(
            mock_db,
            1,
            [
                {
                    "filename": "blob.bin",
                    "data_base64": base64.b64encode(b"x").decode(),
                }
            ],
        )
        assert attachments[0].content_type == "application/octet-stream"

    # ---- aggregate size cap ----

    @pytest.mark.asyncio
    async def test_total_size_cap_enforced(self, server, mock_db):
        big = base64.b64encode(b"x" * (5 * 1024 * 1024)).decode()
        specs = [
            {"filename": f"f{i}.bin", "data_base64": big} for i in range(6)
        ]
        with pytest.raises(ValueError, match="exceed total size"):
            await server._resolve_email_attachments(
                mock_db, 1, specs, max_total_bytes=25 * 1024 * 1024,
            )


# ---------------------------------------------------------------------------
# MCP tools accept attachments and pass them through
# ---------------------------------------------------------------------------


def _success_send_email():
    """Build a mock EmailService whose send_email returns a success result."""
    result = MagicMock()
    result.success = True
    result.message_id = "msg-1"
    result.error_message = None

    service = MagicMock()
    service.send_email = AsyncMock(return_value=result)
    service.send_from_agent_binding = AsyncMock(return_value=result)
    return service, result


class TestSendNotificationAttachments:
    @pytest.mark.asyncio
    async def test_attachments_threaded_through_to_email_service(self, server, mock_db):
        service, _ = _success_send_email()

        # Resolver returns an empty list for None — we want non-empty here so
        # we can verify the kwargs make it through. Patch the resolver.
        from modules.email_providers.base import EmailAttachment

        attachment = EmailAttachment(
            filename="x.pdf",
            content=b"PDF",
            content_type="application/pdf",
        )

        with patch.object(server, "_get_db_session", return_value=mock_db), patch(
            "modules.mcp_servers.communication.server.EmailService",
            return_value=service,
        ), patch.object(
            server,
            "_resolve_email_attachments",
            new=AsyncMock(return_value=[attachment]),
        ):
            result = await server._send_notification(
                to_email="alice@example.com",
                subject="hi",
                message="body",
                attachments=[{"file_id": 42}],
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        service.send_email.assert_awaited_once()
        kwargs = service.send_email.await_args.kwargs
        assert kwargs["attachments"] == [attachment]

    @pytest.mark.asyncio
    async def test_resolver_validation_error_short_circuits(self, server, mock_db):
        service, _ = _success_send_email()

        with patch.object(server, "_get_db_session", return_value=mock_db), patch(
            "modules.mcp_servers.communication.server.EmailService",
            return_value=service,
        ), patch.object(
            server,
            "_resolve_email_attachments",
            new=AsyncMock(side_effect=ValueError("attachment 0: file_id 99 not found in ecosystem 1")),
        ):
            result = await server._send_notification(
                to_email="alice@example.com",
                subject="hi",
                message="body",
                attachments=[{"file_id": 99}],
                ecosystem_id=1,
            )

        assert result["status"] == "error"
        assert "file_id 99 not found" in result["error"]
        service.send_email.assert_not_called()

    @pytest.mark.asyncio
    async def test_no_attachments_passes_none(self, server, mock_db):
        """When the agent doesn't pass attachments, we pass None (not []) to send_email."""
        service, _ = _success_send_email()

        with patch.object(server, "_get_db_session", return_value=mock_db), patch(
            "modules.mcp_servers.communication.server.EmailService",
            return_value=service,
        ):
            result = await server._send_notification(
                to_email="alice@example.com",
                subject="hi",
                message="body",
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        kwargs = service.send_email.await_args.kwargs
        assert kwargs["attachments"] is None

    @pytest.mark.asyncio
    async def test_agent_id_routes_through_send_from_agent_binding(self, server, mock_db):
        service, _ = _success_send_email()
        from modules.email_providers.base import EmailAttachment

        attachment = EmailAttachment(
            filename="x.pdf", content=b"PDF", content_type="application/pdf"
        )

        with patch.object(server, "_get_db_session", return_value=mock_db), patch(
            "modules.mcp_servers.communication.server.EmailService",
            return_value=service,
        ), patch.object(
            server,
            "_resolve_email_attachments",
            new=AsyncMock(return_value=[attachment]),
        ):
            await server._send_notification(
                to_email="alice@example.com",
                subject="hi",
                message="body",
                attachments=[{"file_id": 42}],
                ecosystem_id=1,
                agent_id=7,
            )

        service.send_from_agent_binding.assert_awaited_once()
        kwargs = service.send_from_agent_binding.await_args.kwargs
        assert kwargs["attachments"] == [attachment]


class TestSendEmailAlias:
    @pytest.mark.asyncio
    async def test_send_email_passes_attachments_through_to_send_notification(
        self, server, mock_db
    ):
        with patch.object(
            server,
            "_send_notification",
            new=AsyncMock(return_value={"status": "success"}),
        ) as inner:
            await server._send_email(
                to_email="a@b.c",
                subject="s",
                message="m",
                attachments=[{"file_id": 1}],
                ecosystem_id=1,
            )

        inner.assert_awaited_once()
        kwargs = inner.await_args.kwargs
        assert kwargs["attachments"] == [{"file_id": 1}]


class TestSendBulkAttachments:
    @pytest.mark.asyncio
    async def test_attachments_resolved_once_and_reused(self, server, mock_db):
        service, _ = _success_send_email()
        from modules.email_providers.base import EmailAttachment

        attachment = EmailAttachment(
            filename="x.pdf", content=b"PDF", content_type="application/pdf"
        )

        resolver = AsyncMock(return_value=[attachment])

        with patch.object(server, "_get_db_session", return_value=mock_db), patch(
            "modules.mcp_servers.communication.server.EmailService",
            return_value=service,
        ), patch.object(server, "_resolve_email_attachments", new=resolver):
            result = await server._send_bulk_notifications(
                to_emails=["a@b.c", "d@e.f", "g@h.i"],
                subject="hi",
                message="body",
                attachments=[{"file_id": 42}],
                ecosystem_id=1,
            )

        # Resolved exactly once for the whole batch.
        resolver.assert_awaited_once()
        # send_email called once per recipient with the resolved list.
        assert service.send_email.await_count == 3
        for call in service.send_email.await_args_list:
            assert call.kwargs["attachments"] == [attachment]
        assert result["status"] == "success"
        assert result["success_count"] == 3

    @pytest.mark.asyncio
    async def test_resolver_validation_error_aborts_whole_bulk(self, server, mock_db):
        service, _ = _success_send_email()

        with patch.object(server, "_get_db_session", return_value=mock_db), patch(
            "modules.mcp_servers.communication.server.EmailService",
            return_value=service,
        ), patch.object(
            server,
            "_resolve_email_attachments",
            new=AsyncMock(side_effect=ValueError("too many attachments")),
        ):
            result = await server._send_bulk_notifications(
                to_emails=["a@b.c", "d@e.f"],
                subject="hi",
                message="body",
                attachments=[{"file_id": 1}] * 50,
                ecosystem_id=1,
            )

        assert result["status"] == "error"
        assert "too many attachments" in result["error"]
        service.send_email.assert_not_called()


class TestReplyToEmailAttachments:
    @pytest.mark.asyncio
    async def test_reply_threads_attachments_through(self, server, mock_db):
        service, _ = _success_send_email()
        from modules.email_providers.base import EmailAttachment

        attachment = EmailAttachment(
            filename="x.pdf", content=b"PDF", content_type="application/pdf"
        )

        original_email = {
            "status": "success",
            "email": {
                "subject": "hello",
                "from": {"email": "alice@example.com"},
                "message_id": "<msg-1@example.com>",
                "references": [],
            },
        }

        with patch.object(server, "_get_db_session", return_value=mock_db), patch(
            "modules.mcp_servers.communication.server.EmailService",
            return_value=service,
        ), patch.object(
            server,
            "_get_email",
            new=AsyncMock(return_value=original_email),
        ), patch.object(
            server,
            "_resolve_email_attachments",
            new=AsyncMock(return_value=[attachment]),
        ):
            result = await server._reply_to_email(
                message_uid="42",
                message="thanks",
                attachments=[{"file_id": 42}],
                ecosystem_id=1,
            )

        assert result["status"] == "success"
        kwargs = service.send_email.await_args.kwargs
        assert kwargs["attachments"] == [attachment]
        # Subject auto-prefixed with Re:
        assert kwargs["subject"].lower().startswith("re:")
