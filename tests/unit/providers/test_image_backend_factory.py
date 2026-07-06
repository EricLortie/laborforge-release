"""Unit tests for the image-generation backend factory and local overlay wiring.

Covers the two load-bearing seams introduced for local image generation:

1. `get_image_backend` dispatch — cloud providers (and anything unknown) go to
   the LiteLLM cloud backend; the OpenAI-compatible local providers go to the
   LocalAI backend. A regression here silently sends local generation to a
   cloud provider (and a 401 without credits) or vice versa.

2. The `local_models_overlay` image_generation wiring — un-dropped and fanned
   across every resolver layer as `openai_compatible:<model>`. A regression
   here leaves image generation either disabled or pointed at the cloud in
   local mode.

No DB or running engine required: the TEST_MODE stub short-circuits before any
network/DB call.
"""

from __future__ import annotations

import pytest

from modules.providers.image import (
    ImageGenerationResult,
    get_image_backend,
)
from modules.providers.image.litellm_cloud_backend import LiteLLMCloudBackend
from modules.providers.image.openai_compatible_backend import OpenAICompatibleBackend


def _backend(provider: str, model: str = "m"):
    return get_image_backend(
        provider_name=provider,
        ecosystem_id=1,
        call_spec=None,
        model_name=model,
    )


# ---------------------------------------------------------------------------
# Factory dispatch
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "provider", ["openai", "openrouter", "gemini", "google", "vertex_ai", "azure"]
)
def test_cloud_providers_route_to_litellm_backend(provider):
    assert isinstance(_backend(provider), LiteLLMCloudBackend)


@pytest.mark.parametrize("provider", ["openai_compatible", "localai", "LocalAI", "OPENAI_COMPATIBLE"])
def test_local_providers_route_to_openai_compatible_backend(provider):
    # Registration is case-insensitive.
    assert isinstance(_backend(provider), OpenAICompatibleBackend)


def test_unknown_provider_falls_back_to_cloud_backend():
    # Preserves pre-factory behavior for any provider not explicitly registered.
    assert isinstance(_backend("some-future-provider"), LiteLLMCloudBackend)


def test_result_as_dict_matches_hero_image_contract():
    result = ImageGenerationResult(
        image_bytes=b"abc",
        provider_name="openai_compatible",
        model_name="sdxl",
        prompt="a cat",
        litellm_model="openai/sdxl",
    )
    d = result.as_dict()
    assert set(d) == {"image_bytes", "provider_name", "model_name", "litellm_model", "prompt"}
    assert d["image_bytes"] == b"abc"
    assert d["litellm_model"] == "openai/sdxl"


# ---------------------------------------------------------------------------
# LocalAI backend — TEST_MODE stub (no engine / no DB)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_openai_compatible_testmode_returns_free_stub(monkeypatch):
    monkeypatch.setenv("TEST_MODE", "true")
    backend = _backend("localai", model="sdxl")
    result = await backend.generate(prompt="a fox", size="1024x1024")
    assert isinstance(result, ImageGenerationResult)
    assert result.image_bytes and result.image_bytes[:4] == b"\x89PNG"
    assert result.cost_usd == 0.0
    assert result.litellm_model == "openai/sdxl"
    assert result.extra.get("stub") is True


# ---------------------------------------------------------------------------
# Local overlay image_generation wiring
# ---------------------------------------------------------------------------


def test_image_generation_is_no_longer_dropped():
    from modules import local_models_overlay as overlay

    assert "image_generation" not in overlay.DROPPED_CAPABILITIES
    # The other media capabilities remain dropped.
    assert "image_analysis" in overlay.DROPPED_CAPABILITIES


def test_overrides_map_image_to_openai_compatible(monkeypatch):
    monkeypatch.delenv("LF_LOCAL_MODELS_IMAGE_MODEL", raising=False)
    monkeypatch.setenv("LF_LOCAL_IMAGE_GPU", "1")  # image gen is GPU-gated
    from modules import local_models_overlay as overlay

    ov = overlay.get_local_model_overrides()["image_generation"]
    assert ov["provider"] == "openai_compatible"
    assert ov["model"]  # a default model id is always present


def test_image_model_is_env_overridable(monkeypatch):
    monkeypatch.setenv("LF_LOCAL_IMAGE_GPU", "1")
    monkeypatch.setenv("LF_LOCAL_MODELS_IMAGE_MODEL", "flux-quant")
    from modules import local_models_overlay as overlay

    assert overlay.get_local_model_overrides()["image_generation"]["model"] == "flux-quant"


def test_image_generation_is_gpu_gated_off_without_gpu(monkeypatch):
    """No GPU → image_generation is NOT routed local and is dropped everywhere,
    so it resolves to unavailable instead of pointing at an engine that can't
    perform (CPU diffusion) or the seeded cloud provider."""
    monkeypatch.delenv("LF_LOCAL_IMAGE_GPU", raising=False)
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
    from modules import local_models_overlay as overlay

    assert "image_generation" not in overlay.get_local_model_overrides()
    mc = overlay.apply_to_model_config(
        {
            "image_generation": {"provider": "openai", "model": "dall-e-3"},
            "text_generation": {"provider": "openrouter", "model": "x"},
        }
    )
    assert "image_generation" not in mc  # seeded cloud entry dropped
    s = overlay.apply_to_settings({})
    assert s["capability_models"]["image_generation"] == "disabled:none"
    assert s["default_providers"]["image_generation"] == "disabled"


def test_image_generation_routed_local_with_gpu(monkeypatch):
    monkeypatch.setenv("LF_LOCAL_IMAGE_GPU", "1")
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
    from modules import local_models_overlay as overlay

    assert overlay.get_local_model_overrides()["image_generation"]["provider"] == "openai_compatible"
    mc = overlay.apply_to_model_config({"text_generation": {"provider": "openrouter", "model": "x"}})
    assert mc["image_generation"]["provider"] == "openai_compatible"


# ---------------------------------------------------------------------------
# Local overlay audio wiring (TTS + STT) — mirrors image: un-dropped + routed to
# the host OpenAI-compatible engine. The model is served by the local-audio work.
# ---------------------------------------------------------------------------


def test_audio_capabilities_are_no_longer_dropped():
    from modules import local_models_overlay as overlay

    assert "audio_generation" not in overlay.DROPPED_CAPABILITIES
    assert "audio_transcription" not in overlay.DROPPED_CAPABILITIES
    # Video stays dropped (no local engine).
    assert "video_generation" in overlay.DROPPED_CAPABILITIES


def test_overrides_route_audio_to_openai_compatible(monkeypatch):
    monkeypatch.delenv("LF_LOCAL_MODELS_AUDIO_GEN_MODEL", raising=False)
    monkeypatch.delenv("LF_LOCAL_MODELS_AUDIO_TRANSCRIBE_MODEL", raising=False)
    from modules import local_models_overlay as overlay

    ov = overlay.get_local_model_overrides()
    assert ov["audio_generation"]["provider"] == "openai_compatible"
    assert ov["audio_transcription"]["provider"] == "openai_compatible"
    # A model id is always present (default or env) so the capability resolves.
    assert ov["audio_generation"]["model"]
    assert ov["audio_transcription"]["model"]


def test_audio_models_are_env_overridable(monkeypatch):
    monkeypatch.setenv("LF_LOCAL_MODELS_AUDIO_GEN_MODEL", "piper-en")
    monkeypatch.setenv("LF_LOCAL_MODELS_AUDIO_TRANSCRIBE_MODEL", "whisper-base-ggml")
    from modules import local_models_overlay as overlay

    ov = overlay.get_local_model_overrides()
    assert ov["audio_generation"]["model"] == "piper-en"
    assert ov["audio_transcription"]["model"] == "whisper-base-ggml"


def test_apply_to_settings_fans_image_across_layers(monkeypatch):
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
    monkeypatch.delenv("LF_LOCAL_MODELS_IMAGE_MODEL", raising=False)
    from modules import local_models_overlay as overlay

    s = overlay.apply_to_settings({})
    assert s["capability_models"]["image_generation"] == "openai_compatible:sdxl"
    assert s["default_providers"]["image_generation"] == "openai_compatible"
    assert s["model_config"]["image_generation"] == {"provider": "openai_compatible", "model": "sdxl"}


def test_image_endpoint_default_and_override(monkeypatch):
    from modules import local_models_overlay as overlay

    monkeypatch.delenv("LF_LOCAL_MODELS_IMAGE_ENDPOINT", raising=False)
    assert overlay.get_image_endpoint() == overlay.DEFAULT_LOCAL_IMAGE_ENDPOINT
    monkeypatch.setenv("LF_LOCAL_MODELS_IMAGE_ENDPOINT", "http://example.invalid:9000")
    assert overlay.get_image_endpoint() == "http://example.invalid:9000"
