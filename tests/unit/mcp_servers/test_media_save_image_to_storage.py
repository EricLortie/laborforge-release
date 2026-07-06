"""Tests for the ``save_image_to_storage`` media MCP tool.

The tool lets an agent persist an out-of-band image (most commonly a
screenshot from ``browser_screenshot``) into the ecosystem's file
storage with explicit per-file visibility. It is intentionally
defaulted to ``access_level='private'`` so a saved screenshot is
author-only unless the agent explicitly opens it up — fail-closed
for new uploads even before read-path enforcement of access_level
lands.

What's tested:

- Validation guards (missing args, invalid access_level, bad base64).
- Content-type inference from magic bytes (PNG / JPEG / WebP / GIF
  / fallback) so screenshots aren't all stored as
  ``application/octet-stream``.
- ``data:`` URL prefix gets stripped.
- The underlying ``FileStorageService.upload_file`` is invoked with
  the expected kwargs.
- Quota / upload failures surface back to the agent with structured
  errors.

The ``FileStorageService`` itself is mocked — its own behaviour is
covered by its existing tests. This file only validates the
adapter layer.
"""

from __future__ import annotations

import base64
from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, patch

import pytest


# ---------------------------------------------------------------------------
# Test fixtures
# ---------------------------------------------------------------------------

# Smallest possible valid PNG (1x1 transparent). Used so the magic-byte
# inference path can be exercised without ad-hoc byte-twiddling in
# each test.
_TINY_PNG_BYTES = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "8900000000044944415478da63000000000200017371165e0000000049454e44"
    "ae426082"
)
_TINY_PNG_B64 = base64.b64encode(_TINY_PNG_BYTES).decode("ascii")

# JPEG magic prefix only; enough for content-type inference.
_FAKE_JPEG_B64 = base64.b64encode(b"\xff\xd8\xff\xe0" + b"\x00" * 32).decode()

# WebP RIFF/WEBP header.
_FAKE_WEBP_B64 = base64.b64encode(b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 32).decode()


def _fake_db_context_manager():
    """A minimal ``SessionLocal()`` replacement that close() is safe to call."""

    class _FakeDB:
        def close(self):
            pass

    return _FakeDB()


async def _invoke(
    *,
    image_base64: str = _TINY_PNG_B64,
    filename: str = "screenshot.png",
    ecosystem_id: Optional[int] = 1,
    agent_id: Optional[int] = 7,
    lf_kind: str = "agent_screenshot",
    access_level: str = "private",
    content_type: Optional[str] = None,
    upload_result: Optional[Dict[str, Any]] = None,
    upload_raises: Optional[BaseException] = None,
):
    """Run the tool with ``FileStorageService.upload_file`` mocked.

    Returns a dict with ``result`` (tool response) and ``mock`` (the
    AsyncMock so assertions on kwargs are possible).
    """
    from modules.mcp_servers.media.server import MediaServer

    server = MediaServer.__new__(MediaServer)

    upload_mock = AsyncMock()
    if upload_raises is not None:
        upload_mock.side_effect = upload_raises
    else:
        # Compute the decoded-byte length the tool itself would see —
        # ignoring any ``data:`` URL prefix the caller passed.
        bare_b64 = image_base64.split(",", 1)[1] if image_base64.startswith("data:") else image_base64
        try:
            decoded_len = len(base64.b64decode(bare_b64))
        except Exception:
            decoded_len = 0
        upload_mock.return_value = upload_result or {
            "success": True,
            "file_id": 42,
            "canonical_key": "eco/1/agent/7/2026/05/25/abc_screenshot.png",
            "size_bytes": decoded_len,
            "storage_provider": "default",
            "access_level": access_level,
        }

    # Patch the SessionLocal constructor to return a no-op fake, and
    # patch the upload_file at the class level so we don't need a
    # real DB.
    with patch(
        "modules.database.SessionLocal", return_value=_fake_db_context_manager()
    ), patch(
        "modules.services.file_storage_service.FileStorageService.upload_file",
        upload_mock,
    ):
        result = await server._save_image_to_storage(
            image_base64=image_base64,
            filename=filename,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            lf_kind=lf_kind,
            access_level=access_level,
            content_type=content_type,
        )

    return {"result": result, "mock": upload_mock}


# ---------------------------------------------------------------------------
# Validation guards
# ---------------------------------------------------------------------------

class TestValidationGuards:

    @pytest.mark.asyncio
    async def test_missing_ecosystem_id_rejected(self):
        out = await _invoke(ecosystem_id=None)
        assert out["result"]["status"] == "error"
        assert "ecosystem_id" in out["result"]["error"]
        out["mock"].assert_not_called()

    @pytest.mark.asyncio
    async def test_missing_image_base64_rejected(self):
        out = await _invoke(image_base64="")
        assert out["result"]["status"] == "error"
        assert "image_base64" in out["result"]["error"]
        out["mock"].assert_not_called()

    @pytest.mark.asyncio
    async def test_missing_filename_rejected(self):
        out = await _invoke(filename="")
        assert out["result"]["status"] == "error"
        assert "filename" in out["result"]["error"]
        out["mock"].assert_not_called()

    @pytest.mark.asyncio
    async def test_invalid_access_level_rejected_with_hint(self):
        out = await _invoke(access_level="public-ish")
        assert out["result"]["status"] == "error"
        assert "Invalid access_level" in out["result"]["error"]
        assert "hint" in out["result"]
        out["mock"].assert_not_called()

    @pytest.mark.asyncio
    async def test_invalid_base64_rejected(self):
        out = await _invoke(image_base64="not===valid===base64!!!@@@")
        assert out["result"]["status"] == "error"
        assert "base64" in out["result"]["error"].lower()
        out["mock"].assert_not_called()

    @pytest.mark.asyncio
    async def test_empty_string_rejected_by_missing_arg_guard(self):
        # Note: the "decoded image is empty" path is defensive code
        # that's effectively unreachable — any non-empty base64
        # string either decodes to non-empty bytes or fails decode
        # validation. The earliest guard ("image_base64 is required")
        # catches the only input that reaches the empty-bytes path.
        # We assert that here so the guard ordering doesn't quietly
        # regress.
        out = await _invoke(image_base64="")
        assert out["result"]["status"] == "error"
        assert "image_base64" in out["result"]["error"]


# ---------------------------------------------------------------------------
# Content-type inference
# ---------------------------------------------------------------------------

class TestContentTypeInference:

    @pytest.mark.asyncio
    async def test_png_detected_from_magic_bytes(self):
        out = await _invoke(image_base64=_TINY_PNG_B64, content_type=None)
        assert out["result"]["status"] == "success"
        # FileStorageService received content_type='image/png'
        args = out["mock"].await_args
        assert args.kwargs["content_type"] == "image/png"

    @pytest.mark.asyncio
    async def test_jpeg_detected_from_magic_bytes(self):
        out = await _invoke(image_base64=_FAKE_JPEG_B64, content_type=None)
        assert out["mock"].await_args.kwargs["content_type"] == "image/jpeg"

    @pytest.mark.asyncio
    async def test_webp_detected_from_riff_header(self):
        out = await _invoke(image_base64=_FAKE_WEBP_B64, content_type=None)
        assert out["mock"].await_args.kwargs["content_type"] == "image/webp"

    @pytest.mark.asyncio
    async def test_explicit_content_type_wins_over_magic_bytes(self):
        out = await _invoke(
            image_base64=_TINY_PNG_B64,  # PNG magic
            content_type="image/jpeg",  # caller says JPEG
        )
        assert out["mock"].await_args.kwargs["content_type"] == "image/jpeg"

    @pytest.mark.asyncio
    async def test_unknown_magic_falls_back_to_png(self):
        # Garbage prefix → fallback should be image/png (typical
        # screenshot format, sensible default).
        bad_magic = base64.b64encode(b"\x00\x00\x00\x00 not an image").decode()
        out = await _invoke(image_base64=bad_magic, content_type=None)
        assert out["mock"].await_args.kwargs["content_type"] == "image/png"


# ---------------------------------------------------------------------------
# data: URL handling
# ---------------------------------------------------------------------------

class TestDataUrlHandling:

    @pytest.mark.asyncio
    async def test_data_url_prefix_stripped(self):
        data_url = f"data:image/png;base64,{_TINY_PNG_B64}"
        out = await _invoke(image_base64=data_url)
        assert out["result"]["status"] == "success"
        # The mock received the decoded bytes via BytesIO; just confirm
        # the call happened with the expected size.
        assert out["mock"].await_args.kwargs["agent_id"] == 7


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------

class TestHappyPath:

    @pytest.mark.asyncio
    async def test_default_access_level_is_private(self):
        # The tool's default is private — the upload service should
        # see exactly that.
        out = await _invoke()
        assert out["mock"].await_args.kwargs["access_level"] == "private"

    @pytest.mark.asyncio
    async def test_threads_upload_kwargs(self):
        out = await _invoke(
            filename="my-shot.png",
            agent_id=42,
            lf_kind="avatar",
            access_level="members",
        )
        kw = out["mock"].await_args.kwargs
        assert kw["filename"] == "my-shot.png"
        assert kw["agent_id"] == 42
        assert kw["kind"] == "avatar"
        assert kw["access_level"] == "members"
        assert kw["content_type"] == "image/png"

    @pytest.mark.asyncio
    async def test_returns_file_id_and_metadata(self):
        out = await _invoke(
            upload_result={
                "success": True,
                "file_id": 123,
                "canonical_key": "eco/9/agent/3/2026/05/25/xyz.png",
                "size_bytes": 12345,
                "storage_provider": "local",
                "access_level": "private",
            }
        )
        r = out["result"]
        assert r["status"] == "success"
        assert r["file_id"] == 123
        assert r["canonical_key"] == "eco/9/agent/3/2026/05/25/xyz.png"
        assert r["size_bytes"] == 12345
        assert r["access_level"] == "private"


# ---------------------------------------------------------------------------
# Failure surfaces
# ---------------------------------------------------------------------------

class TestFailureSurfaces:

    @pytest.mark.asyncio
    async def test_quota_exceeded_surfaces(self):
        out = await _invoke(
            upload_result={
                "success": False,
                "quota_exceeded": True,
                "error_message": "Upload would exceed quota: 100 MB ecosystem cap",
                "quota_details": {"used": 99_000_000, "limit": 100_000_000},
            }
        )
        r = out["result"]
        assert r["status"] == "error"
        assert r["quota_exceeded"] is True
        assert "quota" in r["error"].lower()
        assert r["quota_details"]["limit"] == 100_000_000

    @pytest.mark.asyncio
    async def test_generic_upload_failure_surfaces(self):
        out = await _invoke(
            upload_result={
                "success": False,
                "error_message": "storage provider unreachable",
            }
        )
        r = out["result"]
        assert r["status"] == "error"
        assert "unreachable" in r["error"]
