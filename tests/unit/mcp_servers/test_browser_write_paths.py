"""Tests for the Browser MCP router's write paths (``browser_click``, ``browser_fill``).

Before this PR, both tools called upstream tool names that either
didn't exist (``browser_fill`` is not a real @playwright/mcp tool —
the real name is ``browser_type``) or used the wrong argument shape
(``browser_click`` was called with ``{selector: ...}``; upstream
wants ``{target: ..., element: ...}``). The router also didn't
apply ``_tool_level_error`` to write paths, so the gateway's
``success=True`` with the error buried in ``content[0].text``
slipped through as a false success — agents thought their fill /
click had worked.

Both bugs were surfaced live during the Substack login dogfood:

  await browser_fill(selector='textbox "Email"',
                     value='eidolon.eric@gmail.com',
                     ecosystem_id=5)
  → {status: 'success',
     content: [{type: 'text',
                text: '### Error\\nTool "browser_fill" not found'}]}

This test file pins:
  - The correct upstream tool name (``browser_type`` for fill,
    ``browser_click`` for click).
  - The correct upstream argument shape (``target``, ``text``,
    ``element``).
  - That ``_tool_level_error`` is applied so transport-success +
    tool-error responses become structured errors.
  - That a missing-arg / missing-ecosystem guard fires before any
    upstream call.
"""

from __future__ import annotations

from typing import Any, Dict, Optional
from unittest.mock import AsyncMock, patch

import pytest

from modules.mcp_servers.browser.server import BrowserBackend, BrowserServer


# ---------------------------------------------------------------------------
# Test harness
# ---------------------------------------------------------------------------

def _make_server() -> BrowserServer:
    """Bare BrowserServer instance — no MCP framework wiring."""
    return BrowserServer.__new__(BrowserServer)


def _patch_external_mcp(return_value: Optional[Dict[str, Any]] = None):
    """Patch ``_call_external_mcp`` so we can assert call args."""
    return patch.object(
        BrowserServer,
        "_call_external_mcp",
        new=AsyncMock(
            return_value=return_value
            or {
                "success": True,
                "content": [{"type": "text", "text": "ok"}],
            }
        ),
    )


def _force_backend(backend: BrowserBackend):
    """Patch ``_get_backend`` so backend selection is deterministic."""
    return patch.object(BrowserServer, "_get_backend", return_value=backend)


# ---------------------------------------------------------------------------
# browser_fill (Playwright)
# ---------------------------------------------------------------------------

class TestBrowserFillPlaywright:

    @pytest.mark.asyncio
    async def test_calls_browser_type_not_browser_fill(self):
        """Hard pin on the bug that motivated this PR."""
        server = _make_server()
        with _force_backend(BrowserBackend.PLAYWRIGHT), _patch_external_mcp() as ext:
            await server.browser_fill(selector="e23", value="alice@x.com", ecosystem_id=5)
        assert ext.await_args.kwargs["tool_name"] == "browser_type"
        assert ext.await_args.kwargs["server_name"] == "playwright"

    @pytest.mark.asyncio
    async def test_passes_target_and_text(self):
        server = _make_server()
        with _force_backend(BrowserBackend.PLAYWRIGHT), _patch_external_mcp() as ext:
            await server.browser_fill(selector="e23", value="hello", ecosystem_id=5)
        args = ext.await_args.kwargs["arguments"]
        assert args["target"] == "e23"
        assert args["text"] == "hello"
        assert "element" in args  # human-readable description

    @pytest.mark.asyncio
    async def test_includes_content_after_on_success(self):
        server = _make_server()
        upstream = {
            "success": True,
            "content": [{"type": "text", "text": "### Page\nURL: https://x.com"}],
        }
        with _force_backend(BrowserBackend.PLAYWRIGHT), _patch_external_mcp(upstream):
            r = await server.browser_fill(selector="e23", value="x", ecosystem_id=5)
        assert r["status"] == "success"
        assert "URL: https://x.com" in r["content_after"]

    @pytest.mark.asyncio
    async def test_tool_level_error_surfaced_as_error_status(self):
        """The core regression — gateway success=True with embedded
        error text must become a structured failure."""
        server = _make_server()
        upstream = {
            "success": True,
            "content": [
                {"type": "text", "text": '### Error\nTool "browser_fill" not found'}
            ],
        }
        with _force_backend(BrowserBackend.PLAYWRIGHT), _patch_external_mcp(upstream):
            r = await server.browser_fill(selector="x", value="y", ecosystem_id=5)
        assert r["status"] == "error"
        assert "browser_fill" in r["error"]

    @pytest.mark.asyncio
    async def test_transport_failure_surfaces(self):
        server = _make_server()
        upstream = {"success": False, "error_message": "connection refused"}
        with _force_backend(BrowserBackend.PLAYWRIGHT), _patch_external_mcp(upstream):
            r = await server.browser_fill(selector="x", value="y", ecosystem_id=5)
        assert r["status"] == "error"
        assert "connection refused" in r["error"]

    @pytest.mark.asyncio
    async def test_missing_args_rejected_before_upstream(self):
        server = _make_server()
        with _patch_external_mcp() as ext:
            r1 = await server.browser_fill(selector="", value="x", ecosystem_id=5)
            r2 = await server.browser_fill(selector="x", value=None, ecosystem_id=5)
            r3 = await server.browser_fill(selector="x", value="y", ecosystem_id=None)
        for r in (r1, r2, r3):
            assert r["status"] == "error"
        ext.assert_not_called()


# ---------------------------------------------------------------------------
# browser_click (Playwright)
# ---------------------------------------------------------------------------

class TestBrowserClickPlaywright:

    @pytest.mark.asyncio
    async def test_calls_browser_click_with_target_arg(self):
        server = _make_server()
        with _force_backend(BrowserBackend.PLAYWRIGHT), _patch_external_mcp() as ext:
            await server.browser_click(selector="e27", ecosystem_id=5)
        assert ext.await_args.kwargs["tool_name"] == "browser_click"
        args = ext.await_args.kwargs["arguments"]
        assert args["target"] == "e27"
        assert "element" in args
        # No legacy ``selector`` arg leaks through to upstream.
        assert "selector" not in args

    @pytest.mark.asyncio
    async def test_tool_level_error_surfaced(self):
        server = _make_server()
        upstream = {
            "success": True,
            "content": [
                {"type": "text", "text": "### Error\nelement not found"}
            ],
        }
        with _force_backend(BrowserBackend.PLAYWRIGHT), _patch_external_mcp(upstream):
            r = await server.browser_click(selector="e99", ecosystem_id=5)
        assert r["status"] == "error"
        assert "not found" in r["error"]

    @pytest.mark.asyncio
    async def test_success_returns_content_after(self):
        server = _make_server()
        upstream = {
            "success": True,
            "content": [{"type": "text", "text": "### Page\nURL: https://x.com/after"}],
        }
        with _force_backend(BrowserBackend.PLAYWRIGHT), _patch_external_mcp(upstream):
            r = await server.browser_click(selector="e27", ecosystem_id=5)
        assert r["status"] == "success"
        assert "after" in r["content_after"]

    @pytest.mark.asyncio
    async def test_missing_args_rejected_before_upstream(self):
        server = _make_server()
        with _patch_external_mcp() as ext:
            r1 = await server.browser_click(selector="", ecosystem_id=5)
            r2 = await server.browser_click(selector="e1", ecosystem_id=None)
        for r in (r1, r2):
            assert r["status"] == "error"
        ext.assert_not_called()


# ---------------------------------------------------------------------------
# Browserbase backend (passthrough preserved, no upstream tested)
# ---------------------------------------------------------------------------

class TestWritePathsBrowserbasePassthrough:
    """The Browserbase backend remains as-shipped — PR #433 only
    validated wiring, never tested against a real cloud browser. This
    test pins that we still call the Browserbase tools with the legacy
    arg shape, so anyone who eventually configures Browserbase isn't
    surprised by a silent rename."""

    @pytest.mark.asyncio
    async def test_browser_fill_routes_to_browserbase_fill(self):
        server = _make_server()
        with _force_backend(BrowserBackend.BROWSERBASE), _patch_external_mcp() as ext:
            await server.browser_fill(selector="#email", value="x", ecosystem_id=5)
        assert ext.await_args.kwargs["tool_name"] == "browserbase_fill"
        assert ext.await_args.kwargs["server_name"] == "browserbase"
        args = ext.await_args.kwargs["arguments"]
        assert args == {"selector": "#email", "value": "x"}

    @pytest.mark.asyncio
    async def test_browser_click_routes_to_browserbase_click(self):
        server = _make_server()
        with _force_backend(BrowserBackend.BROWSERBASE), _patch_external_mcp() as ext:
            await server.browser_click(selector="#submit", ecosystem_id=5)
        assert ext.await_args.kwargs["tool_name"] == "browserbase_click"
        args = ext.await_args.kwargs["arguments"]
        assert args == {"selector": "#submit"}
