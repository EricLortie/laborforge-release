"""Tests for the ``verify_browser_state`` tool on the browser MCP.

This tool composes ``browser_screenshot`` + ``vision.analyze_image``
into a single "did the click actually work?" check. It's the platform
primitive that closes the loop on browser automation — without it,
agents have to interpret raw screenshots themselves, which is
expensive (LLM tokens), unreliable (the planning LLM and the vision
LLM see the world differently), and unstructured.

Test surface:

- Happy paths: VERDICT: YES / NO parsing, with and without
  extraction.
- Format drift tolerance: missing VERDICT label (fallback to word
  scanning), extra whitespace, mixed casing.
- Stage-specific error reporting: screenshot fails → stage="screenshot",
  vision fails → stage="vision", input invalid → stage="input".
- Extraction: not_found / N/A treated as None; real value extracted
  verbatim.
- Confidence tiers: explicit VERDICT is high-confidence; fallback /
  ambiguous lower.
- Prompt format is locked (it's the contract with the vision model).
"""

from __future__ import annotations

from typing import Any, Dict, List
from unittest.mock import AsyncMock, patch

import pytest

from modules.mcp_servers.browser.server import BrowserServer


# ---------------------------------------------------------------------------
# Prompt structure: contract with the vision model
# ---------------------------------------------------------------------------

class TestPromptComposition:

    def test_prompt_has_required_labels(self):
        prompt = BrowserServer._build_verification_question(
            expected_state="the publish button is visible",
            extract_text=None,
        )
        assert "VERDICT:" in prompt
        assert "EXPLANATION:" in prompt
        assert "the publish button is visible" in prompt
        # No EXTRACT block when extract_text not requested.
        assert "EXTRACT:" not in prompt

    def test_prompt_includes_extract_when_requested(self):
        prompt = BrowserServer._build_verification_question(
            expected_state="the OTP screen is showing",
            extract_text="the 6-digit code displayed",
        )
        assert "EXTRACT:" in prompt
        assert "the 6-digit code displayed" in prompt
        # Hint to fall back on not_found is in the prompt so the
        # model knows what to do when extraction fails.
        assert "not_found" in prompt


# ---------------------------------------------------------------------------
# Response parser: VERDICT branch
# ---------------------------------------------------------------------------

class TestResponseParser:

    def test_clean_yes_verdict(self):
        text = (
            "VERDICT: YES\n"
            "EXPLANATION: The publish button is visible in the top-right "
            "corner with the label 'Publish'."
        )
        result = BrowserServer._parse_verification_response(
            response_text=text, expects_extraction=False,
        )
        assert result["matches_expected"] is True
        assert result["confidence"] == 0.9
        assert "publish button" in result["explanation"].lower()
        assert result["extracted_text"] is None

    def test_clean_no_verdict(self):
        text = (
            "VERDICT: NO\n"
            "EXPLANATION: The page shows an error dialog instead of "
            "the publish form."
        )
        result = BrowserServer._parse_verification_response(
            response_text=text, expects_extraction=False,
        )
        assert result["matches_expected"] is False
        assert result["confidence"] == 0.9

    def test_verdict_with_extra_text_on_same_line(self):
        """Some models add reasoning on the same line as VERDICT."""
        text = (
            "VERDICT: YES, the page clearly shows the expected state.\n"
            "EXPLANATION: All required elements are present."
        )
        result = BrowserServer._parse_verification_response(
            response_text=text, expects_extraction=False,
        )
        assert result["matches_expected"] is True

    def test_fallback_to_word_scan_when_verdict_label_missing(self):
        """If the model doesn't follow the format, we still pick up
        an unambiguous yes/no from the response body."""
        text = "Yes, the publish button is visible and clickable."
        result = BrowserServer._parse_verification_response(
            response_text=text, expects_extraction=False,
        )
        assert result["matches_expected"] is True

    def test_fallback_word_match_uses_word_boundaries(self):
        """'anyone' shouldn't read as 'yes'; 'node' shouldn't read as 'no'.

        This is the case that breaks if you use a substring search
        instead of word-boundary regex. Vision models occasionally
        write prose like 'anyone visiting this page would see...' —
        we must NOT extract a yes from that."""
        text = (
            "I cannot definitively determine the state from this image. "
            "Anyone visiting the page would see various controls."
        )
        result = BrowserServer._parse_verification_response(
            response_text=text, expects_extraction=False,
        )
        # No standalone "yes" or "no" — confidence stays at default ambiguous.
        assert result["confidence"] == 0.5
        assert result["matches_expected"] is False  # default when unparseable

    def test_ambiguous_verdict_drops_confidence(self):
        """A VERDICT line that says something other than yes/no drops
        confidence — the model didn't follow the format."""
        text = "VERDICT: UNCLEAR\nEXPLANATION: The image is blurry."
        result = BrowserServer._parse_verification_response(
            response_text=text, expects_extraction=False,
        )
        assert result["confidence"] == 0.4


# ---------------------------------------------------------------------------
# Response parser: EXTRACT branch
# ---------------------------------------------------------------------------

class TestExtractionParsing:

    def test_extract_value(self):
        text = (
            "VERDICT: YES\n"
            "EXPLANATION: The OTP screen is showing.\n"
            "EXTRACT: 731924"
        )
        result = BrowserServer._parse_verification_response(
            response_text=text, expects_extraction=True,
        )
        assert result["extracted_text"] == "731924"

    @pytest.mark.parametrize("not_found_value", ["not_found", "Not Found", "none", "N/A", "NONE"])
    def test_extract_not_found_returns_none(self, not_found_value):
        text = (
            f"VERDICT: NO\nEXPLANATION: Could not find the value.\n"
            f"EXTRACT: {not_found_value}"
        )
        result = BrowserServer._parse_verification_response(
            response_text=text, expects_extraction=True,
        )
        assert result["extracted_text"] is None

    def test_extraction_ignored_when_not_requested(self):
        """Even if the model returns an EXTRACT line, it shouldn't be
        reported as extracted_text when the caller didn't ask for it."""
        text = (
            "VERDICT: YES\nEXPLANATION: All good.\nEXTRACT: 999888"
        )
        result = BrowserServer._parse_verification_response(
            response_text=text, expects_extraction=False,
        )
        assert result["extracted_text"] is None


# ---------------------------------------------------------------------------
# End-to-end behavior with mocked screenshot + vision
# ---------------------------------------------------------------------------

class _FakeServer(BrowserServer):
    """A subclass that lets tests stub the two outbound calls
    (screenshot + vision) without touching the framework boot path.

    The actual MCP framework's tool-registration machinery doesn't run
    in unit tests (we call the bare method), but the parent class's
    other internal methods (``_get_backend``, ``_call_external_mcp``)
    still need to be controllable per test."""

    def __init__(self, *, screenshot_result=None, vision_result=None):
        self._screenshot_result = screenshot_result or {
            "status": "success",
            "screenshot_base64": "fake-base64-image-data",
            "content_type": "image/png",
            "backend": "playwright",
        }
        self._vision_result = vision_result or {
            "status": "success",
            "answer": "VERDICT: YES\nEXPLANATION: All good.",
        }

    async def browser_screenshot(self, **_kwargs):
        return self._screenshot_result

    async def _call_external_mcp(self, *, server_name, tool_name, **_kwargs):
        if server_name == "vision":
            return self._vision_result
        return {"status": "error", "error": f"unexpected server {server_name}"}


@pytest.mark.asyncio
async def test_end_to_end_yes_verdict():
    svc = _FakeServer()
    result = await svc.verify_browser_state(
        expected_state="the publish button is visible",
        ecosystem_id=42,
        agent_id=10,
    )
    assert result["status"] == "success"
    assert result["matches_expected"] is True
    assert result["confidence"] == 0.9


@pytest.mark.asyncio
async def test_end_to_end_no_verdict():
    svc = _FakeServer(vision_result={
        "status": "success",
        "answer": "VERDICT: NO\nEXPLANATION: The page shows an error dialog.",
    })
    result = await svc.verify_browser_state(
        expected_state="the publish button is visible",
        ecosystem_id=42,
    )
    assert result["status"] == "success"
    assert result["matches_expected"] is False


@pytest.mark.asyncio
async def test_with_extraction():
    svc = _FakeServer(vision_result={
        "status": "success",
        "answer": (
            "VERDICT: YES\n"
            "EXPLANATION: The OTP screen is showing.\n"
            "EXTRACT: 731924"
        ),
    })
    result = await svc.verify_browser_state(
        expected_state="the OTP screen is showing",
        ecosystem_id=42,
        extract_text="the 6-digit code displayed",
    )
    assert result["matches_expected"] is True
    assert result["extracted_text"] == "731924"


@pytest.mark.asyncio
async def test_screenshot_failure_reports_stage():
    """When the screenshot stage fails, the response stage='screenshot'
    so the caller knows which step broke."""
    svc = _FakeServer(screenshot_result={
        "status": "error",
        "error": "browserbase quota exceeded",
        "backend": "browserbase",
    })
    result = await svc.verify_browser_state(
        expected_state="anything",
        ecosystem_id=42,
    )
    assert result["status"] == "error"
    assert result["stage"] == "screenshot"
    assert "quota" in result["error"]


@pytest.mark.asyncio
async def test_vision_failure_reports_stage():
    """When the vision stage fails (or returns no answer), the response
    stage='vision' so the caller knows the screenshot worked but the
    analysis didn't."""
    svc = _FakeServer(vision_result={
        "status": "error",
        "error": "vision model rate limited",
    })
    result = await svc.verify_browser_state(
        expected_state="anything",
        ecosystem_id=42,
    )
    assert result["status"] == "error"
    assert result["stage"] == "vision"


@pytest.mark.asyncio
async def test_empty_expected_state_errors_at_input_stage():
    svc = _FakeServer()
    result = await svc.verify_browser_state(
        expected_state="",
        ecosystem_id=42,
    )
    assert result["status"] == "error"
    assert result["stage"] == "input"


@pytest.mark.asyncio
async def test_whitespace_only_expected_state_errors():
    svc = _FakeServer()
    result = await svc.verify_browser_state(
        expected_state="   \n  ",
        ecosystem_id=42,
    )
    assert result["status"] == "error"
    assert result["stage"] == "input"


@pytest.mark.asyncio
async def test_missing_ecosystem_id_errors():
    svc = _FakeServer()
    result = await svc.verify_browser_state(
        expected_state="anything",
    )
    assert result["status"] == "error"
    assert "ecosystem_id" in result["error"]


@pytest.mark.asyncio
async def test_screenshot_returns_no_image_data():
    """Edge case: screenshot status=success but no base64. Don't
    proceed to vision with empty input — surface the error."""
    svc = _FakeServer(screenshot_result={
        "status": "success",
        "screenshot_base64": None,
    })
    result = await svc.verify_browser_state(
        expected_state="anything",
        ecosystem_id=42,
    )
    assert result["status"] == "error"
    assert result["stage"] == "screenshot"


@pytest.mark.asyncio
async def test_vision_response_in_legacy_envelope():
    """The vision MCP sometimes returns ``{success: True, structured_content: {answer: ...}}``
    instead of the newer ``{status: 'success', answer: ...}``. Parser
    handles both."""
    svc = _FakeServer(vision_result={
        "success": True,
        "structured_content": {"answer": "VERDICT: YES\nEXPLANATION: Ok."},
    })
    result = await svc.verify_browser_state(
        expected_state="anything",
        ecosystem_id=42,
    )
    assert result["status"] == "success"
    assert result["matches_expected"] is True


@pytest.mark.asyncio
async def test_session_id_threaded_into_response():
    """When the caller passes session_id, it comes back in the
    response so chained calls can keep using it without re-threading."""
    svc = _FakeServer()
    result = await svc.verify_browser_state(
        expected_state="anything",
        ecosystem_id=42,
        session_id="sess-xyz",
    )
    assert result["session_id"] == "sess-xyz"
