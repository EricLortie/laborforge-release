"""Tests for the ``get_platform_urls`` admin MCP tool.

The tool gives an agent in any LaborForge deployment a way to answer
"what URL would a human type into a browser to view this platform?" —
without hard-coding hostnames. It's the foundation for any
agent-driven flow that needs to drive the platform UI from inside
the platform (smoke tests, screenshot tours, accessibility audits,
"show me what I look like to a logged-in user," etc.).

Pinned behaviours:
  - Resolves from env vars (BASE_URL > APP_URL > FRONTEND_URL >
    LABORFORGE_BASE_URL), matching the rest of the codebase.
  - Returns ``configured=False`` + a structured hint when no env var
    is set, instead of pretending and returning a placeholder.
  - Composes ``api_url`` and ``ecosystem_url`` from the platform_url
    so callers don't have to do string surgery.
  - Surfaces ``environment`` from the standard ENVIRONMENT env var so
    agents can adapt behaviour per deployment.
  - Ecosystem lookup failures are non-fatal — the platform-level
    URLs come back populated even when the ecosystem can't be
    resolved.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Optional
from unittest.mock import patch

import pytest

from modules.mcp_servers.admin.tools.diagnostics_tools import (
    DiagnosticsToolsMixin,
)


class _Server(DiagnosticsToolsMixin):
    """Bare instance that mixes in the tool methods, no framework wiring."""


@pytest.fixture
def server():
    return _Server()


# ---------------------------------------------------------------------------
# Resolution from environment variables
# ---------------------------------------------------------------------------

class TestEnvResolution:

    @pytest.mark.asyncio
    async def test_base_url_set_returns_platform_url(self, server, monkeypatch):
        monkeypatch.setenv("BASE_URL", "https://app.example.com")
        # Clear the others to make sure precedence is unambiguous
        monkeypatch.delenv("APP_URL", raising=False)
        monkeypatch.delenv("FRONTEND_URL", raising=False)
        monkeypatch.delenv("LABORFORGE_BASE_URL", raising=False)

        result = await server.get_platform_urls()
        assert result["success"] is True
        assert result["platform_url"] == "https://app.example.com"
        assert result["api_url"] == "https://app.example.com/api"
        assert result["configured"] is True
        assert result["hint"] is None

    @pytest.mark.asyncio
    async def test_no_env_vars_returns_unconfigured_with_hint(self, server, monkeypatch):
        for key in ("BASE_URL", "APP_URL", "FRONTEND_URL", "LABORFORGE_BASE_URL"):
            monkeypatch.delenv(key, raising=False)

        result = await server.get_platform_urls()
        assert result["success"] is True
        assert result["platform_url"] is None
        assert result["api_url"] is None
        assert result["ecosystem_url"] is None
        assert result["configured"] is False
        assert result["hint"] is not None
        assert "BASE_URL" in result["hint"]

    @pytest.mark.asyncio
    async def test_strips_trailing_slash(self, server, monkeypatch):
        monkeypatch.setenv("BASE_URL", "http://laborforge.localhost/")
        for key in ("APP_URL", "FRONTEND_URL", "LABORFORGE_BASE_URL"):
            monkeypatch.delenv(key, raising=False)

        result = await server.get_platform_urls()
        # No double-slash in api_url
        assert result["platform_url"] == "http://laborforge.localhost"
        assert result["api_url"] == "http://laborforge.localhost/api"

    @pytest.mark.asyncio
    async def test_environment_value_passes_through(self, server, monkeypatch):
        monkeypatch.setenv("BASE_URL", "http://laborforge.localhost")
        monkeypatch.setenv("ENVIRONMENT", "production")

        result = await server.get_platform_urls()
        assert result["environment"] == "production"


# ---------------------------------------------------------------------------
# Per-ecosystem URL composition
# ---------------------------------------------------------------------------

class TestEcosystemUrl:

    @pytest.mark.asyncio
    async def test_ecosystem_id_composes_full_url(self, server, monkeypatch):
        monkeypatch.setenv("BASE_URL", "https://app.example.com")
        monkeypatch.delenv("APP_URL", raising=False)
        monkeypatch.delenv("FRONTEND_URL", raising=False)

        # Patch the DB lookup to return a fake ecosystem with a known slug.
        fake_eco = SimpleNamespace(slug="acme-co")

        class _FakeQuery:
            def filter(self, *args, **kwargs):
                return self

            def first(self):
                return fake_eco

        class _FakeDB:
            def query(self, model):
                return _FakeQuery()

            def close(self):
                pass

        with patch(
            "modules.database.SessionLocal", return_value=_FakeDB()
        ):
            result = await server.get_platform_urls(ecosystem_id=42)

        assert result["ecosystem_url"] == "https://app.example.com/ecosystem/acme-co"

    @pytest.mark.asyncio
    async def test_no_ecosystem_id_skips_workspace_url(self, server, monkeypatch):
        monkeypatch.setenv("BASE_URL", "http://laborforge.localhost")
        monkeypatch.delenv("APP_URL", raising=False)
        monkeypatch.delenv("FRONTEND_URL", raising=False)

        result = await server.get_platform_urls()  # no ecosystem_id
        assert result["ecosystem_url"] is None
        assert result["platform_url"] == "http://laborforge.localhost"

    @pytest.mark.asyncio
    async def test_missing_ecosystem_does_not_break_platform_url(self, server, monkeypatch):
        monkeypatch.setenv("BASE_URL", "http://laborforge.localhost")
        monkeypatch.delenv("APP_URL", raising=False)
        monkeypatch.delenv("FRONTEND_URL", raising=False)

        class _FakeQuery:
            def filter(self, *args, **kwargs):
                return self

            def first(self):
                return None  # ecosystem doesn't exist

        class _FakeDB:
            def query(self, model):
                return _FakeQuery()

            def close(self):
                pass

        with patch("modules.database.SessionLocal", return_value=_FakeDB()):
            result = await server.get_platform_urls(ecosystem_id=999)

        # Platform-level URLs still come back
        assert result["platform_url"] == "http://laborforge.localhost"
        assert result["api_url"] == "http://laborforge.localhost/api"
        # Per-ecosystem URL is None (couldn't resolve), not an error
        assert result["ecosystem_url"] is None
        assert result["success"] is True

    @pytest.mark.asyncio
    async def test_ecosystem_db_exception_does_not_fail_tool(self, server, monkeypatch):
        """A DB blip during ecosystem lookup shouldn't break the whole call."""
        monkeypatch.setenv("BASE_URL", "http://laborforge.localhost")
        monkeypatch.delenv("APP_URL", raising=False)
        monkeypatch.delenv("FRONTEND_URL", raising=False)

        def _exploding_sessionlocal():
            raise RuntimeError("postgres unreachable")

        with patch(
            "modules.database.SessionLocal", side_effect=_exploding_sessionlocal
        ):
            result = await server.get_platform_urls(ecosystem_id=1)

        # Tool still succeeds with platform-level URLs; ecosystem URL is None
        assert result["success"] is True
        assert result["platform_url"] == "http://laborforge.localhost"
        assert result["ecosystem_url"] is None
