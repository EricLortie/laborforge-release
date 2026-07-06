"""Unit tests for the `get_local_model_runtime_state` MCP tool.

The tool exists to close the visibility gap that hid the 2026-05-12
ollama context-shrink bug: every onboarding LLM call was timing out at
300 s because Ollama silently shrank `qwen2.5:14b`'s context window from
32 K → 4 K to fit available VRAM, but no platform tool surfaced
``context_length`` from a live ``/api/ps`` probe. ``diagnose_provider_issue``
reported "healthy."

These tests pin:

- The tool extracts the live Ollama state shape correctly
- The catalog-drift detector compares live ``context_length`` against
  the seeded ``ProviderModel.context_window`` and flags shrinks with
  appropriate severity
- Unreachable Ollama returns a structured error, not an exception
- The exact 2026-05-12 scenario (32K → 4K = 87.5% shrink) flags `high`
"""

from __future__ import annotations

import json
from io import BytesIO
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def mixin_instance():
    """Standalone instance of the mixin — no admin-server context needed."""
    from modules.mcp_servers.admin.tools.provider_health import (
        ProviderHealthToolsMixin,
    )

    class _Standalone(ProviderHealthToolsMixin):
        pass

    return _Standalone()


class _FakeHTTPResponse:
    """Tiny urllib.request response stand-in."""

    def __init__(self, body: bytes):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._body


def _patch_ollama_response(payload: dict):
    """Patch urllib.request.urlopen to return a fixed JSON payload."""
    body = json.dumps(payload).encode("utf-8")
    return patch("urllib.request.urlopen", return_value=_FakeHTTPResponse(body))


def _patch_overlay(enabled: bool = True):
    """Patch the local-models overlay observable check.

    The tool used to call ``is_enabled()`` (env-var-based), but that's
    silently False in the api/worker containers where the tool actually
    runs because ``LF_LOCAL_MODELS_ENABLED`` isn't propagated past the
    seed subprocess. The tool now calls ``is_local_mode_active()``,
    which queries a persisted DB row (``ProviderModel.data_source =
    'local_models_overlay'``) — so the test patches THAT symbol.
    """
    return patch(
        "modules.local_models_overlay.is_local_mode_active",
        return_value=enabled,
    )


def _patch_catalog(rows):
    """Patch SessionLocal to return a stub session with fixed ProviderModel rows."""
    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = rows
    db.rollback = MagicMock()
    db.close = MagicMock()
    return patch("modules.database.SessionLocal", return_value=db)


def _provider_model(model_id: str, context_window: int):
    """Stand-in for a ProviderModel row."""
    m = MagicMock()
    m.model_id = model_id
    m.context_window = context_window
    return m


# ---------------------------------------------------------------------------
# Headline case — the 2026-05-12 bug
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_detects_2026_05_12_context_shrink(mixin_instance):
    """qwen2.5:14b seeded at 32K, Ollama loaded with 4K → flag `high` severity."""
    payload = {
        "models": [
            {
                "name": "qwen2.5:14b",
                "size": 10_310_086_656,
                "size_vram": 6_041_890_816,
                "context_length": 4096,
                "details": {
                    "parameter_size": "14.8B",
                    "quantization_level": "Q4_K_M",
                    "family": "qwen2",
                },
                "expires_at": "2026-05-12T10:49:02-03:00",
            }
        ]
    }

    with _patch_overlay(True), _patch_ollama_response(payload), _patch_catalog(
        [_provider_model("qwen2.5:14b", 32768)]
    ):
        result = await mixin_instance.get_local_model_runtime_state()

    assert result["success"] is True
    assert result["reachable"] is True
    assert result["overlay_active"] is True

    # One loaded model, normalized to the documented shape.
    loaded = result["loaded_models"]
    assert len(loaded) == 1
    m = loaded[0]
    assert m["name"] == "qwen2.5:14b"
    assert m["context_length"] == 4096
    assert m["size_bytes"] == 10_310_086_656
    assert m["size_vram_bytes"] == 6_041_890_816
    # CPU offload ~= 41% on an 8 GB card.
    assert 35.0 <= m["cpu_offload_pct"] <= 50.0
    assert m["parameter_size"] == "14.8B"
    assert m["quantization"] == "Q4_K_M"

    # Catalog drift detected and severity high.
    drift = result["catalog_drift"]
    assert len(drift) == 1
    assert drift[0]["model"] == "qwen2.5:14b"
    assert drift[0]["live_context_length"] == 4096
    assert drift[0]["seeded_context_window"] == 32768
    assert drift[0]["severity"] == "high"
    assert 80.0 <= drift[0]["shrink_pct"] <= 100.0

    # Recommendations include the env-var override hint.
    assert any("LF_LOCAL_MODELS_OLLAMA_NUM_CTX" in r for r in result["recommendations"])


# ---------------------------------------------------------------------------
# No drift — happy path
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_no_drift_when_live_matches_seed(mixin_instance):
    """When live context_length equals seeded value, no drift entries."""
    payload = {
        "models": [
            {
                "name": "qwen2.5:14b",
                "size": 9_000_000_000,
                "size_vram": 8_000_000_000,
                "context_length": 8192,
                "details": {"parameter_size": "14.8B", "quantization_level": "Q4_K_M"},
            }
        ]
    }
    with _patch_overlay(True), _patch_ollama_response(payload), _patch_catalog(
        [_provider_model("qwen2.5:14b", 8192)]
    ):
        result = await mixin_instance.get_local_model_runtime_state()

    assert result["catalog_drift"] == []


@pytest.mark.asyncio
async def test_no_drift_when_live_exceeds_seed(mixin_instance):
    """Defensive: live > seed is not a problem — the runtime has MORE room."""
    payload = {
        "models": [{"name": "qwen2.5:14b", "size": 1, "context_length": 16384}]
    }
    with _patch_overlay(True), _patch_ollama_response(payload), _patch_catalog(
        [_provider_model("qwen2.5:14b", 8192)]
    ):
        result = await mixin_instance.get_local_model_runtime_state()

    assert result["catalog_drift"] == []


# ---------------------------------------------------------------------------
# Severity tiers
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_medium_severity_for_30pct_shrink(mixin_instance):
    """30% shrink (e.g. 8K → 5.5K) → severity medium."""
    payload = {
        "models": [{"name": "m", "size": 1, "context_length": 5500}]
    }
    with _patch_overlay(True), _patch_ollama_response(payload), _patch_catalog(
        [_provider_model("m", 8000)]
    ):
        result = await mixin_instance.get_local_model_runtime_state()

    assert result["catalog_drift"][0]["severity"] == "medium"


@pytest.mark.asyncio
async def test_low_severity_for_10pct_shrink(mixin_instance):
    """10% shrink (e.g. 8K → 7.2K) → severity low."""
    payload = {
        "models": [{"name": "m", "size": 1, "context_length": 7200}]
    }
    with _patch_overlay(True), _patch_ollama_response(payload), _patch_catalog(
        [_provider_model("m", 8000)]
    ):
        result = await mixin_instance.get_local_model_runtime_state()

    assert result["catalog_drift"][0]["severity"] == "low"


# ---------------------------------------------------------------------------
# Reachability + defense
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_unreachable_ollama_returns_structured_error(mixin_instance):
    """Defensive: connection failure surfaces as a clear payload, not an exception."""
    import urllib.error

    with _patch_overlay(True), patch(
        "urllib.request.urlopen",
        side_effect=urllib.error.URLError("connection refused"),
    ):
        result = await mixin_instance.get_local_model_runtime_state()

    assert result["success"] is True
    assert result["reachable"] is False
    assert "Could not reach Ollama" in result["error"]
    assert any("host.docker.internal" in r for r in result["recommendations"])


@pytest.mark.asyncio
async def test_no_loaded_models_when_overlay_active_recommends_warm(mixin_instance):
    """Overlay active but no models loaded — recommend warming a model."""
    with _patch_overlay(True), _patch_ollama_response({"models": []}), _patch_catalog([]):
        result = await mixin_instance.get_local_model_runtime_state()

    assert result["loaded_models"] == []
    assert any("cold load" in r for r in result["recommendations"])


@pytest.mark.asyncio
async def test_overlay_off_still_works(mixin_instance):
    """Tool is still useful even when local-mode isn't active — operator
    might be investigating BEFORE flipping the overlay on."""
    payload = {"models": [{"name": "x", "size": 1, "context_length": 8000}]}
    with _patch_overlay(False), _patch_ollama_response(payload), _patch_catalog([]):
        result = await mixin_instance.get_local_model_runtime_state()

    assert result["success"] is True
    assert result["overlay_active"] is False
    assert result["reachable"] is True
