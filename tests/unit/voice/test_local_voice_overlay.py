"""
Unit tests for the local voice overlay: audio capabilities route to LocalAI
(openai_compatible) with the REAL installable model ids in local mode, and
voice_config is rewritten to point the voice paths (LiveKit worker + sidecar)
at LocalAI — while the cloud path is untouched when local mode is off.

See docs/architecture/LOCAL_VOICE_PROVIDER.md and scripts/setup_local_voice.py.
"""

import pytest

import modules.local_models_overlay as ov


@pytest.fixture
def local_mode(monkeypatch):
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "1")
    for v in (
        "LF_LOCAL_MODELS_AUDIO_TTS_MODEL",
        "LF_LOCAL_MODELS_AUDIO_STT_MODEL",
        "LF_LOCAL_MODELS_VOICE_ENDPOINT",
    ):
        monkeypatch.delenv(v, raising=False)
    yield


@pytest.fixture
def cloud_mode(monkeypatch):
    monkeypatch.setenv("LF_LOCAL_MODELS_ENABLED", "0")
    yield


def test_audio_is_no_longer_dropped():
    assert "audio_generation" not in ov.DROPPED_CAPABILITIES
    assert "audio_transcription" not in ov.DROPPED_CAPABILITIES


def test_overrides_use_real_localai_ids(local_mode):
    o = ov.get_local_model_overrides()
    assert o["audio_generation"]["provider"] == "openai_compatible"
    assert o["audio_transcription"]["provider"] == "openai_compatible"
    # Real installable LocalAI ids — NOT the tts-1/whisper-1 placeholders.
    assert o["audio_generation"]["model"] == "vits-piper-en_US-amy-sherpa"
    assert o["audio_transcription"]["model"] == "whisper-small"


def test_apply_to_settings_audio_not_disabled(local_mode):
    s = ov.apply_to_settings({})
    assert s["capability_models"]["audio_generation"].startswith("openai_compatible:")
    assert s["default_providers"]["audio_transcription"] == "openai_compatible"


def test_voice_config_bridged_in_local_mode(local_mode):
    vc = ov.apply_to_voice_config({})
    assert vc["tts_plugin"] == "openai_compatible"
    assert vc["stt_plugin"] == "openai_compatible"
    assert vc["stt_model"] == "whisper-small"
    assert vc["tts_model"] == "vits-piper-en_US-amy-sherpa"
    assert vc["base_url"].endswith("/v1")
    assert vc["enabled"] is True


def test_voice_config_preserves_cloud_voice_id(local_mode):
    vc = ov.apply_to_voice_config({"voice_config": {"default_voice_id": "EL123", "voice_backend": "livekit"}})
    assert vc["default_voice_id"] == "EL123"   # cloud path untouched
    assert vc["voice_backend"] == "livekit"
    assert vc["tts_plugin"] == "openai_compatible"


def test_voice_config_untouched_in_cloud_mode(cloud_mode):
    s = ov.apply_to_settings({"voice_config": {"tts_plugin": "elevenlabs", "stt_plugin": "deepgram"}})
    assert s["voice_config"] == {"tts_plugin": "elevenlabs", "stt_plugin": "deepgram"}


def test_voice_endpoint_default_and_override(local_mode, monkeypatch):
    assert ov.get_voice_endpoint() == "http://localai:8080/v1"
    monkeypatch.setenv("LF_LOCAL_MODELS_VOICE_ENDPOINT", "http://elsewhere:9000/v1")
    assert ov.get_voice_endpoint() == "http://elsewhere:9000/v1"
