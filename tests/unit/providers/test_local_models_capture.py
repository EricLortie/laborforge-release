"""Unit tests: local-mode capture at the write spine + embedding divert gate.

Regression guards for the 2026-07-03 admin openrouter-embeddings incident:
on a local-models stack, a post-seed writer handed EcosystemService a raw
(cloud) model_config, which re-derived ``capability_models.embedding`` to
``openrouter:qwen/qwen3-embedding-8b``. Every admin memory_save then routed
embeddings to openrouter, opening its circuit breaker and stalling the work
queue.

Two defenses, both tested here:

- ``local_models_overlay.capture_model_config_write`` — the write-spine hook
  EcosystemService now routes incoming model_config through: applies the
  overlay when EITHER the seed-time env flag or the runtime persisted signal
  says local mode; passthrough otherwise.
- ``EmbeddingService._resolve_embedding_model`` — the runtime backstop:
  cloud-provider embedding resolutions are diverted to the overlay's local
  embedding model while local mode is active, so stale rows that predate the
  capture can't reach a cloud provider.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from modules import local_models_overlay
from modules.local_models_overlay import capture_model_config_write


CLOUD_CONFIG = {
    "embedding": {"provider": "openrouter", "model": "qwen/qwen3-embedding-8b"},
    "text_generation": {"provider": "openrouter", "model": "deepseek/deepseek-v4-pro"},
    "video_generation": {"provider": "openrouter", "model": "google/gemini-3.1-flash-image-preview"},
}


# --- capture_model_config_write ---------------------------------------------

def test_passthrough_when_not_local_mode():
    db = MagicMock()
    with patch("modules.local_models_overlay.is_enabled", return_value=False), \
         patch("modules.local_models_overlay.is_local_mode_active", return_value=False):
        out = capture_model_config_write(db, CLOUD_CONFIG)
    assert out == CLOUD_CONFIG  # untouched — cloud stacks keep cloud config


def test_capture_applies_overlay_when_runtime_signal_active():
    """The incident case: runtime writer on a local stack (env flag absent)."""
    db = MagicMock()
    with patch("modules.local_models_overlay.is_enabled", return_value=False), \
         patch("modules.local_models_overlay.is_local_mode_active", return_value=True):
        out = capture_model_config_write(db, CLOUD_CONFIG)

    # Embedding + text must be diverted off the cloud provider…
    assert out["embedding"]["provider"] != "openrouter"
    assert out["text_generation"]["provider"] != "openrouter"
    # …to exactly what the overlay's own map says (no hardcoded model names).
    overrides = local_models_overlay.get_local_model_overrides()
    assert out["embedding"] == {**out["embedding"], **overrides["embedding"]}
    assert out["text_generation"]["model"] == overrides["text_generation"]["model"]
    # Unservable capabilities are dropped, not left pointing at the cloud.
    assert "video_generation" not in out


def test_capture_applies_overlay_at_seed_time():
    db = MagicMock()
    with patch("modules.local_models_overlay.is_enabled", return_value=True), \
         patch("modules.local_models_overlay.is_local_mode_active", return_value=False):
        out = capture_model_config_write(db, CLOUD_CONFIG)
    assert out["embedding"]["provider"] != "openrouter"


def test_capture_is_idempotent():
    db = MagicMock()
    with patch("modules.local_models_overlay.is_enabled", return_value=False), \
         patch("modules.local_models_overlay.is_local_mode_active", return_value=True):
        once = capture_model_config_write(db, CLOUD_CONFIG)
        twice = capture_model_config_write(db, once)
    assert once == twice


def test_capture_tolerates_non_dict():
    assert capture_model_config_write(MagicMock(), None) == {}
    assert capture_model_config_write(MagicMock(), "nonsense") == {}


# --- EmbeddingService divert gate --------------------------------------------

def _service_with_settings(all_settings):
    from modules.services.embedding_service import EmbeddingService

    svc = EmbeddingService(MagicMock())
    mgr = MagicMock()
    mgr.get_all_settings_for_ecosystem.return_value = all_settings
    return svc, mgr


def test_cloud_embedding_diverted_to_local_when_local_mode_active():
    svc, mgr = _service_with_settings(
        {"capability_models": {"embedding": "openrouter:qwen/qwen3-embedding-8b"}}
    )
    with patch("modules.cascading_config.CascadingConfigManager", return_value=mgr), \
         patch("modules.local_models_overlay.is_local_mode_active", return_value=True):
        resolved = svc._resolve_embedding_model(1)

    assert resolved is not None
    provider_key, model_name, full = resolved
    local_embed = local_models_overlay.get_local_model_overrides()["embedding"]
    assert provider_key == local_embed["provider"]
    assert model_name == local_embed["model"]
    assert full == f"{local_embed['provider']}:{local_embed['model']}"


def test_cloud_embedding_untouched_when_not_local_mode():
    svc, mgr = _service_with_settings(
        {"capability_models": {"embedding": "openrouter:qwen/qwen3-embedding-8b"}}
    )
    with patch("modules.cascading_config.CascadingConfigManager", return_value=mgr), \
         patch("modules.local_models_overlay.is_local_mode_active", return_value=False):
        resolved = svc._resolve_embedding_model(1)

    assert resolved == ("openrouter", "qwen/qwen3-embedding-8b", "openrouter:qwen/qwen3-embedding-8b")


def test_local_embedding_never_diverted():
    """ollama/openai_compatible resolutions must not hit the gate at all."""
    svc, mgr = _service_with_settings(
        {"capability_models": {"embedding": "ollama:bge-m3"}}
    )
    with patch("modules.cascading_config.CascadingConfigManager", return_value=mgr), \
         patch("modules.local_models_overlay.is_local_mode_active", side_effect=AssertionError("gate must not be consulted for local providers")):
        resolved = svc._resolve_embedding_model(1)

    assert resolved == ("ollama", "bge-m3", "ollama:bge-m3")


def test_memory_specific_override_also_diverted():
    """settings.memory.embedding_model (priority 1) is covered by the same gate."""
    svc, mgr = _service_with_settings(
        {"memory": {"embedding_model": "openai:text-embedding-3-small"}}
    )
    with patch("modules.cascading_config.CascadingConfigManager", return_value=mgr), \
         patch("modules.local_models_overlay.is_local_mode_active", return_value=True):
        resolved = svc._resolve_embedding_model(1)

    local_embed = local_models_overlay.get_local_model_overrides()["embedding"]
    assert resolved[0] == local_embed["provider"]
