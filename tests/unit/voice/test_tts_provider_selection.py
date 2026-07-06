"""Unit tests for vendor-agnostic TTS provider selection.

Covers the three layers: voice_service resolution (voice_mode.traditional
with legacy fallbacks), the sidecar client payload contract, and the
sidecar's provider/model dispatch helpers. No network, no DB.
"""
import pytest
from fastapi import HTTPException

from modules.services.voice_service import _resolve_traditional_tts
from modules.services.voice_sidecar_client import _tts_payload
from modules.voice_sidecar.app import (
    DEEPGRAM_SPEAK_MAX_CHARS,
    _resolve_tts_model,
    _resolve_tts_provider,
    _split_text_for_tts,
)


# ---------------------------------------------------------------------------
# voice_service: _resolve_traditional_tts
# ---------------------------------------------------------------------------

class TestResolveTraditionalTts:
    def test_ecosystem_voice_mode_wins(self):
        settings = {
            "voice_mode": {
                "traditional": {
                    "tts_provider": "deepgram",
                    "tts_model": "model-from-eco-yaml",
                    "tts_voice_id": None,
                }
            }
        }
        provider, model, voice = _resolve_traditional_tts(settings, None)
        assert provider == "deepgram"
        assert model == "model-from-eco-yaml"
        assert voice is None

    def test_agent_overrides_ecosystem(self):
        settings = {
            "voice_mode": {"traditional": {"tts_provider": "deepgram", "tts_model": "eco-model"}}
        }
        agent_settings = {
            "voice_mode": {"traditional": {"tts_provider": "elevenlabs", "tts_model": "agent-model", "tts_voice_id": "agent-voice"}}
        }
        provider, model, voice = _resolve_traditional_tts(settings, agent_settings)
        assert provider == "elevenlabs"
        assert model == "agent-model"
        assert voice == "agent-voice"

    def test_legacy_tts_plugin_is_provider_fallback(self):
        settings = {"voice_config": {"tts_plugin": "deepgram"}}
        provider, model, voice = _resolve_traditional_tts(settings, None)
        assert provider == "deepgram"
        assert model is None
        assert voice is None

    def test_unconfigured_resolves_to_nones(self):
        provider, model, voice = _resolve_traditional_tts({}, None)
        assert provider is None and model is None and voice is None


# ---------------------------------------------------------------------------
# sidecar client: payload contract
# ---------------------------------------------------------------------------

class TestTtsPayload:
    def test_omits_provider_and_model_when_unset(self):
        payload = _tts_payload("hi", "voice", "en", 7)
        assert "provider" not in payload and "model" not in payload
        assert payload["text"] == "hi" and payload["ecosystem_id"] == 7

    def test_includes_provider_and_model_when_set(self):
        payload = _tts_payload("hi", None, None, 7, provider="deepgram", model="some-model")
        assert payload["provider"] == "deepgram"
        assert payload["model"] == "some-model"
        assert payload["voice_id"] is None


# ---------------------------------------------------------------------------
# sidecar: dispatch helpers
# ---------------------------------------------------------------------------

class TestSidecarDispatch:
    def test_provider_defaults_to_elevenlabs_for_backcompat(self):
        assert _resolve_tts_provider({}) == "elevenlabs"
        assert _resolve_tts_provider({"provider": None}) == "elevenlabs"

    def test_known_providers_accepted_case_insensitively(self):
        assert _resolve_tts_provider({"provider": "Deepgram "}) == "deepgram"
        assert _resolve_tts_provider({"provider": "elevenlabs"}) == "elevenlabs"

    def test_unknown_provider_rejected(self):
        with pytest.raises(HTTPException) as exc:
            _resolve_tts_provider({"provider": "acme-tts"})
        assert exc.value.status_code == 400

    def test_model_payload_wins(self, monkeypatch):
        monkeypatch.setenv("ELEVENLABS_TTS_MODEL", "env-model")
        assert _resolve_tts_model({"model": "payload-model"}, "elevenlabs") == "payload-model"

    def test_elevenlabs_model_falls_back_to_env(self, monkeypatch):
        monkeypatch.setenv("ELEVENLABS_TTS_MODEL", "env-model")
        assert _resolve_tts_model({}, "elevenlabs") == "env-model"

    def test_missing_model_fails_loud_per_provider(self, monkeypatch):
        monkeypatch.delenv("ELEVENLABS_TTS_MODEL", raising=False)
        for provider in ("elevenlabs", "deepgram"):
            with pytest.raises(HTTPException) as exc:
                _resolve_tts_model({}, provider)
            assert exc.value.status_code == 400
            assert "voice_mode.traditional.tts_model" in exc.value.detail

    def test_deepgram_model_never_uses_elevenlabs_env(self, monkeypatch):
        monkeypatch.setenv("ELEVENLABS_TTS_MODEL", "env-model")
        with pytest.raises(HTTPException):
            _resolve_tts_model({}, "deepgram")


class TestSplitTextForTts:
    def test_short_text_passes_through(self):
        assert _split_text_for_tts("hello world") == ["hello world"]

    def test_empty_text_yields_nothing(self):
        assert _split_text_for_tts("   ") == []

    def test_long_text_splits_on_whitespace_under_cap(self):
        text = " ".join(["word"] * 1000)  # ~5000 chars
        chunks = _split_text_for_tts(text)
        assert len(chunks) > 1
        assert all(len(c) <= DEEPGRAM_SPEAK_MAX_CHARS for c in chunks)
        # No content lost
        assert " ".join(chunks).split() == text.split()

    def test_single_oversized_token_is_kept_whole(self):
        # Degenerate input (no whitespace): we keep it rather than corrupting it.
        blob = "x" * (DEEPGRAM_SPEAK_MAX_CHARS + 50)
        chunks = _split_text_for_tts(blob)
        assert chunks == [blob]
