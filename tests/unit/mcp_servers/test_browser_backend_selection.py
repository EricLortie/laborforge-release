"""Tests for the Browser MCP router's backend selection + session threading.

Three layers are exercised here:

1. ``_get_backend`` accepts an explicit ``backend_override`` and honours
   it without consulting the credential heuristic. AUTO / None falls
   through to the heuristic. Unknown strings warn and fall through.

2. ``_validate_backend_credentials`` returns an error response when
   Browserbase is requested without configured creds. Playwright is
   always credential-free, so the validator never errors for it.

3. ``_browserbase_session_args`` injects the resolved backend session
   ID into the upstream arguments dict so cloud-browser calls keep
   the same persisted session — and is a no-op when no session was
   resolved (one-shot ephemeral case).

The actual HTTP-to-stdio plumbing (``_call_external_mcp`` →
mcp-runtime → @browserbase/mcp-server) is out of scope here; that
lives in the gateway/transport tests.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from modules.mcp_servers.browser.server import BrowserBackend, BrowserServer


# ---------------------------------------------------------------------------
# _get_backend with backend_override
# ---------------------------------------------------------------------------

class TestGetBackendOverride:

    def setup_method(self):
        # Build a bare instance without exercising BaseMCPServer's
        # ``__init__`` — none of the methods under test touch self.
        self.server = BrowserServer.__new__(BrowserServer)

    def _patch_has_browserbase(self, has: bool):
        return patch.object(
            BrowserServer,
            "_has_browserbase_credentials",
            return_value=has,
        )

    def test_override_playwright_is_honoured(self):
        # Even with credentials present and prefer_cloud=True, an
        # explicit playwright override wins.
        with self._patch_has_browserbase(True):
            result = self.server._get_backend(
                ecosystem_id=1,
                prefer_cloud=True,
                backend_override="playwright",
            )
        assert result == BrowserBackend.PLAYWRIGHT

    def test_override_browserbase_is_honoured_without_creds(self):
        # The override returns the named backend; missing creds are
        # surfaced separately by _validate_backend_credentials. The
        # split keeps the override behaviour predictable.
        with self._patch_has_browserbase(False):
            result = self.server._get_backend(
                ecosystem_id=1,
                backend_override="browserbase",
            )
        assert result == BrowserBackend.BROWSERBASE

    def test_override_browserbase_is_honoured_with_creds(self):
        with self._patch_has_browserbase(True):
            result = self.server._get_backend(
                ecosystem_id=1,
                backend_override="browserbase",
            )
        assert result == BrowserBackend.BROWSERBASE

    def test_auto_falls_through_to_heuristic_no_creds(self):
        with self._patch_has_browserbase(False):
            result = self.server._get_backend(
                ecosystem_id=1,
                backend_override="auto",
            )
        assert result == BrowserBackend.PLAYWRIGHT

    def test_auto_with_prefer_cloud_picks_browserbase_when_available(self):
        with self._patch_has_browserbase(True):
            result = self.server._get_backend(
                ecosystem_id=1,
                prefer_cloud=True,
                backend_override="auto",
            )
        assert result == BrowserBackend.BROWSERBASE

    def test_no_override_uses_heuristic(self):
        with self._patch_has_browserbase(False):
            result = self.server._get_backend(ecosystem_id=1)
        assert result == BrowserBackend.PLAYWRIGHT

    def test_unknown_override_string_falls_through(self):
        # Don't crash on garbage; warn + heuristic.
        with self._patch_has_browserbase(False):
            result = self.server._get_backend(
                ecosystem_id=1,
                backend_override="weird-cloud-thing",
            )
        assert result == BrowserBackend.PLAYWRIGHT

    def test_override_is_case_insensitive_and_strips(self):
        with self._patch_has_browserbase(False):
            assert (
                self.server._get_backend(
                    ecosystem_id=1, backend_override="  PLAYWRIGHT  "
                )
                == BrowserBackend.PLAYWRIGHT
            )
            assert (
                self.server._get_backend(
                    ecosystem_id=1, backend_override="BrowserBase"
                )
                == BrowserBackend.BROWSERBASE
            )

    def test_require_cloud_features_with_creds_picks_browserbase(self):
        """Legacy behaviour: cloud-feature requirement + creds → cloud."""
        with self._patch_has_browserbase(True):
            result = self.server._get_backend(
                ecosystem_id=1,
                require_cloud_features=["anti_detect"],
            )
        assert result == BrowserBackend.BROWSERBASE


# ---------------------------------------------------------------------------
# _validate_backend_credentials
# ---------------------------------------------------------------------------

class TestValidateBackendCredentials:

    def setup_method(self):
        self.server = BrowserServer.__new__(BrowserServer)

    def test_playwright_never_errors(self):
        with patch.object(
            BrowserServer, "_has_browserbase_credentials", return_value=False
        ):
            assert (
                self.server._validate_backend_credentials(
                    BrowserBackend.PLAYWRIGHT, ecosystem_id=1
                )
                is None
            )

    def test_browserbase_with_creds_passes(self):
        with patch.object(
            BrowserServer, "_has_browserbase_credentials", return_value=True
        ):
            assert (
                self.server._validate_backend_credentials(
                    BrowserBackend.BROWSERBASE, ecosystem_id=1
                )
                is None
            )

    def test_browserbase_without_creds_returns_error(self):
        with patch.object(
            BrowserServer, "_has_browserbase_credentials", return_value=False
        ):
            result = self.server._validate_backend_credentials(
                BrowserBackend.BROWSERBASE, ecosystem_id=1
            )
        assert result is not None
        assert result["status"] == "error"
        assert result["backend"] == "browserbase"
        assert "credentials" in result["error"].lower()
        assert "api_key" in result["hint"]


# ---------------------------------------------------------------------------
# _browserbase_session_args
# ---------------------------------------------------------------------------

class TestBrowserbaseSessionArgs:

    def test_no_session_returns_extra_unchanged(self):
        args = BrowserServer._browserbase_session_args(
            session_info=None, extra={"url": "https://example.com"}
        )
        assert args == {"url": "https://example.com"}

    def test_no_session_no_extra_returns_empty(self):
        assert BrowserServer._browserbase_session_args(None) == {}

    def test_session_id_injected_into_args(self):
        session_info = {
            "status": "success",
            "session_id": "lf-sess-123",
            "backend": "browserbase",
            "backend_session_id": "bb-sess-xyz",
        }
        args = BrowserServer._browserbase_session_args(
            session_info, {"url": "https://example.com"}
        )
        assert args == {"url": "https://example.com", "sessionId": "bb-sess-xyz"}

    def test_session_without_backend_session_id_is_noop(self):
        # Local-only session (no Browserbase counterpart) shouldn't
        # inject anything — the cloud server would reject an empty id.
        session_info = {
            "status": "success",
            "session_id": "lf-sess-123",
            "backend": "playwright",
            "backend_session_id": None,
        }
        args = BrowserServer._browserbase_session_args(
            session_info, {"url": "https://example.com"}
        )
        assert args == {"url": "https://example.com"}

    def test_caller_provided_session_id_not_overwritten(self):
        # If the caller already set sessionId (e.g. a passthrough
        # surface), respect it rather than clobbering.
        session_info = {"backend_session_id": "bb-sess-from-resolver"}
        args = BrowserServer._browserbase_session_args(
            session_info, {"sessionId": "caller-set-id"}
        )
        assert args["sessionId"] == "caller-set-id"

    def test_non_dict_session_info_is_noop(self):
        # Resilience: unexpected types shouldn't crash.
        assert (
            BrowserServer._browserbase_session_args("not-a-dict", {"a": 1})
            == {"a": 1}
        )
