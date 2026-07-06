"""Tests for the Browser MCP router's response-unpacking helpers.

The router proxies tool calls to ``@playwright/mcp`` via the
mcp-runtime gateway, which returns responses in the MCP content-array
shape: ``{"success": bool, "content": [...]}`` where each content
item is ``{"type": "text"|"image", ...}``.

Earlier router code reached for ``result["structured_content"]["data"]``
which only existed on the legacy stdio path and was always None on
the gateway path — so screenshots came back null and DOM content
came back empty even though the underlying browser was working.

These tests lock down the new helpers:
  - ``_first_image_b64`` — extract image from gateway response
  - ``_concat_text`` — extract text/snapshot from gateway response
  - ``_tool_level_error`` — detect ``### Error\\n...`` text responses
    that indicate a transport-success-but-tool-failure case
"""

from __future__ import annotations

import pytest

from modules.mcp_servers.browser.server import BrowserServer


# ---------------------------------------------------------------------------
# _first_image_b64
# ---------------------------------------------------------------------------

class TestFirstImageB64:

    def test_extracts_image_from_gateway_content(self):
        result = {
            "success": True,
            "content": [
                {"type": "image", "data": "iVBORw0KGgoAAAA==", "mimeType": "image/png"}
            ],
        }
        assert BrowserServer._first_image_b64(result) == "iVBORw0KGgoAAAA=="

    def test_extracts_image_among_text_items(self):
        """Some screenshot tools emit a text status line + the image."""
        result = {
            "success": True,
            "content": [
                {"type": "text", "text": "### Page\\nURL: https://example.com"},
                {"type": "image", "data": "FAKEPNGBASE64", "mimeType": "image/png"},
            ],
        }
        assert BrowserServer._first_image_b64(result) == "FAKEPNGBASE64"

    def test_falls_back_to_legacy_structured_content_data(self):
        """Stdio-path responses that used the older structured_content shape."""
        result = {
            "success": True,
            "content": [],
            "structured_content": {"data": "LEGACYPNGBASE64"},
        }
        assert BrowserServer._first_image_b64(result) == "LEGACYPNGBASE64"

    def test_falls_back_to_legacy_image_base64_key(self):
        result = {
            "success": True,
            "structured_content": {"image_base64": "OTHERLEGACY"},
        }
        assert BrowserServer._first_image_b64(result) == "OTHERLEGACY"

    def test_returns_none_when_no_image(self):
        result = {"success": True, "content": [{"type": "text", "text": "no image here"}]}
        assert BrowserServer._first_image_b64(result) is None

    def test_returns_none_on_empty_result(self):
        assert BrowserServer._first_image_b64({}) is None
        assert BrowserServer._first_image_b64({"success": True}) is None
        assert BrowserServer._first_image_b64({"content": []}) is None

    def test_skips_image_with_empty_data(self):
        """An image item with no payload shouldn't false-match."""
        result = {"content": [{"type": "image", "data": ""}]}
        assert BrowserServer._first_image_b64(result) is None


# ---------------------------------------------------------------------------
# _concat_text
# ---------------------------------------------------------------------------

class TestConcatText:

    def test_extracts_single_text_block(self):
        result = {
            "content": [
                {"type": "text", "text": "### Page\\nURL: https://example.com\\n### Snapshot\\n- button [ref=e1]"}
            ]
        }
        out = BrowserServer._concat_text(result)
        assert "Page" in out and "Snapshot" in out

    def test_concatenates_multiple_text_blocks(self):
        result = {
            "content": [
                {"type": "text", "text": "first block"},
                {"type": "text", "text": "second block"},
            ]
        }
        assert BrowserServer._concat_text(result) == "first block\nsecond block"

    def test_skips_non_text_items(self):
        result = {
            "content": [
                {"type": "image", "data": "..."},
                {"type": "text", "text": "the text"},
            ]
        }
        assert BrowserServer._concat_text(result) == "the text"

    def test_falls_back_to_structured_content_string(self):
        result = {"structured_content": "stdio-era plain string"}
        assert BrowserServer._concat_text(result) == "stdio-era plain string"

    def test_falls_back_to_structured_content_text_key(self):
        result = {"structured_content": {"text": "stdio-era nested"}}
        assert BrowserServer._concat_text(result) == "stdio-era nested"

    def test_returns_empty_when_no_text(self):
        assert BrowserServer._concat_text({}) == ""
        assert BrowserServer._concat_text({"content": []}) == ""
        assert BrowserServer._concat_text({"content": [{"type": "image"}]}) == ""

    def test_ignores_empty_text_items(self):
        result = {
            "content": [
                {"type": "text", "text": ""},
                {"type": "text", "text": "real text"},
            ]
        }
        assert BrowserServer._concat_text(result) == "real text"


# ---------------------------------------------------------------------------
# _tool_level_error
# ---------------------------------------------------------------------------

class TestToolLevelError:

    def test_detects_classic_tool_not_found(self):
        """@playwright/mcp's response shape when a tool name is wrong."""
        result = {
            "success": True,
            "content": [
                {"type": "text", "text": '### Error\nTool "browser_fill" not found'}
            ],
        }
        err = BrowserServer._tool_level_error(result)
        assert err is not None
        assert "browser_fill" in err
        assert err.startswith("Tool")  # the markdown header is stripped

    def test_detects_with_leading_whitespace(self):
        result = {
            "content": [
                {"type": "text", "text": "  \n### Error\nSomething broke"}
            ]
        }
        err = BrowserServer._tool_level_error(result)
        assert err == "Something broke"

    def test_returns_none_when_no_error_marker(self):
        result = {
            "content": [
                {"type": "text", "text": "### Page\nURL: https://x.com\n..."}
            ]
        }
        assert BrowserServer._tool_level_error(result) is None

    def test_returns_none_on_empty_content(self):
        assert BrowserServer._tool_level_error({}) is None
        assert BrowserServer._tool_level_error({"content": []}) is None

    def test_does_not_trip_on_image_content(self):
        result = {"content": [{"type": "image", "data": "..."}]}
        assert BrowserServer._tool_level_error(result) is None

    def test_handles_error_with_no_body(self):
        """Just the header, no follow-up text."""
        result = {"content": [{"type": "text", "text": "### Error"}]}
        err = BrowserServer._tool_level_error(result)
        assert err == "tool call failed"

    def test_only_matches_at_start(self):
        """Text mentioning ``### Error`` mid-content shouldn't count."""
        result = {
            "content": [
                {"type": "text", "text": "Normal page content. Some marker like ### Error in the middle."}
            ]
        }
        assert BrowserServer._tool_level_error(result) is None
