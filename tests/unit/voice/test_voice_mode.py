"""
Voice Mode Configuration Tests

Tests for voice mode settings resolution and configuration parsing.
"""

import pytest
from modules.voice.voice_mode import (
    VoiceMode,
    VoiceModeSettings,
    TraditionalModeConfig,
    RealtimeModeConfig,
    get_voice_mode_from_settings,
    resolve_voice_mode,
    get_voice_mode_websocket_path,
    list_realtime_providers,
    REALTIME_PROVIDERS,
    _deep_merge,
)


@pytest.mark.unit
class TestVoiceModeEnum:
    """Test VoiceMode enum values"""

    def test_traditional_mode_value(self):
        """Traditional mode has correct string value"""
        assert VoiceMode.TRADITIONAL.value == "traditional"

    def test_realtime_mode_value(self):
        """Realtime mode has correct string value"""
        assert VoiceMode.REALTIME.value == "realtime"

    def test_modes_are_distinct(self):
        """Voice modes are distinct values"""
        assert VoiceMode.TRADITIONAL != VoiceMode.REALTIME


@pytest.mark.unit
class TestTraditionalModeConfig:
    """Test TraditionalModeConfig dataclass"""

    def test_default_values(self):
        """Default traditional config: ALL provider + model fields are
        None — the seeded YAML must supply them. No Python defaults
        for either providers or models, per platform policy."""
        config = TraditionalModeConfig()
        assert config.stt_provider is None, "no hardcoded provider default"
        assert config.stt_model is None, "no hardcoded model default"
        assert config.tts_provider is None, "no hardcoded provider default"
        assert config.tts_model is None, "no hardcoded model default"
        assert config.tts_voice_id is None

    def test_custom_values(self):
        """Custom values are preserved"""
        config = TraditionalModeConfig(
            stt_provider="whisper",
            stt_model="whisper-1",
            tts_provider="openai",
            tts_model="tts-1",
            tts_voice_id="alloy",
        )
        assert config.stt_provider == "whisper"
        assert config.stt_model == "whisper-1"
        assert config.tts_provider == "openai"
        assert config.tts_model == "tts-1"
        assert config.tts_voice_id == "alloy"


@pytest.mark.unit
class TestRealtimeModeConfig:
    """Test RealtimeModeConfig dataclass"""

    def test_default_values(self):
        """Default realtime config: ``provider`` is None (seeded YAML
        must supply it). Non-model knobs (voice_id, temperature, etc.)
        still have safe defaults."""
        config = RealtimeModeConfig()
        assert config.provider is None, "no hardcoded provider default"
        assert config.voice_id == "marin"
        assert config.temperature == 0.8
        assert config.enable_tools is True
        assert config.language == "en"
        assert config.extra == {}

    def test_custom_provider(self):
        """Can specify alternate provider"""
        config = RealtimeModeConfig(provider="elevenlabs_convai")
        assert config.provider == "elevenlabs_convai"

    def test_extra_dict_initialized(self):
        """Extra dict is auto-initialized if None"""
        config = RealtimeModeConfig(extra=None)
        assert config.extra == {}

    def test_extra_preserves_values(self):
        """Extra dict preserves provider-specific settings"""
        config = RealtimeModeConfig(
            provider="elevenlabs_convai",
            extra={
                "llm_provider": "anthropic",
                "llm_model": "claude-3-5-sonnet",
                "tts_model": "eleven_multilingual_v2",
            }
        )
        assert config.extra["llm_provider"] == "anthropic"
        assert config.extra["llm_model"] == "claude-3-5-sonnet"


@pytest.mark.unit
class TestVoiceModeSettings:
    """Test VoiceModeSettings dataclass"""

    def test_default_is_traditional(self):
        """Default mode is traditional"""
        settings = VoiceModeSettings()
        assert settings.mode == VoiceMode.TRADITIONAL
        assert settings.traditional is not None
        assert settings.realtime is None

    def test_realtime_mode_creates_config(self):
        """Realtime mode auto-creates realtime config"""
        settings = VoiceModeSettings(mode=VoiceMode.REALTIME)
        assert settings.mode == VoiceMode.REALTIME
        assert settings.realtime is not None
        assert settings.traditional is None

    def test_explicit_configs_preserved(self):
        """Explicit configs are not overwritten"""
        traditional = TraditionalModeConfig(stt_provider="custom_stt")
        settings = VoiceModeSettings(
            mode=VoiceMode.TRADITIONAL,
            traditional=traditional,
        )
        assert settings.traditional.stt_provider == "custom_stt"


@pytest.mark.unit
class TestGetVoiceModeFromSettings:
    """Test get_voice_mode_from_settings function"""

    def test_empty_settings_returns_traditional(self):
        """Empty settings default to traditional mode"""
        settings = get_voice_mode_from_settings({})
        assert settings.mode == VoiceMode.TRADITIONAL

    def test_parses_traditional_mode(self):
        """Parses traditional mode settings"""
        raw = {
            "voice_mode": {
                "mode": "traditional",
                "traditional": {
                    "stt_provider": "whisper",
                    "stt_model": "whisper-large-v3",
                    "tts_provider": "elevenlabs",
                    "tts_model": "eleven_turbo_v2_5",
                    "tts_voice_id": "rachel",
                }
            }
        }
        settings = get_voice_mode_from_settings(raw)
        assert settings.mode == VoiceMode.TRADITIONAL
        assert settings.traditional.stt_provider == "whisper"
        assert settings.traditional.stt_model == "whisper-large-v3"
        assert settings.traditional.tts_voice_id == "rachel"

    def test_parses_realtime_mode(self):
        """Parses realtime mode settings"""
        raw = {
            "voice_mode": {
                "mode": "realtime",
                "realtime": {
                    "provider": "openai_realtime",
                    "voice_id": "coral",
                    "temperature": 0.7,
                    "enable_tools": False,
                    "model": "gpt-4o-realtime-preview",
                }
            }
        }
        settings = get_voice_mode_from_settings(raw)
        assert settings.mode == VoiceMode.REALTIME
        assert settings.realtime.provider == "openai_realtime"
        assert settings.realtime.voice_id == "coral"
        assert settings.realtime.temperature == 0.7
        assert settings.realtime.enable_tools is False
        assert settings.realtime.extra["model"] == "gpt-4o-realtime-preview"

    def test_parses_elevenlabs_convai(self):
        """Parses ElevenLabs ConvAI settings"""
        raw = {
            "voice_mode": {
                "mode": "realtime",
                "realtime": {
                    "provider": "elevenlabs_convai",
                    "voice_id": "rachel",
                    "llm_provider": "anthropic",
                    "llm_model": "claude-3-5-sonnet",
                    "tts_model": "eleven_flash_v2_5",
                }
            }
        }
        settings = get_voice_mode_from_settings(raw)
        assert settings.realtime.provider == "elevenlabs_convai"
        assert settings.realtime.extra["llm_provider"] == "anthropic"
        assert settings.realtime.extra["llm_model"] == "claude-3-5-sonnet"
        assert settings.realtime.extra["tts_model"] == "eleven_flash_v2_5"

    def test_invalid_mode_defaults_to_traditional(self):
        """Invalid mode string defaults to traditional"""
        raw = {
            "voice_mode": {
                "mode": "invalid_mode",
            }
        }
        settings = get_voice_mode_from_settings(raw)
        assert settings.mode == VoiceMode.TRADITIONAL

    def test_voice_key_fallback(self):
        """Supports 'voice' as alias for 'voice_id'"""
        raw = {
            "voice_mode": {
                "mode": "realtime",
                "realtime": {
                    "voice": "alloy",  # Legacy key
                }
            }
        }
        settings = get_voice_mode_from_settings(raw)
        assert settings.realtime.voice_id == "alloy"


@pytest.mark.unit
class TestResolveVoiceMode:
    """Test resolve_voice_mode cascading function"""

    def test_system_settings_only(self):
        """System settings used as baseline"""
        system = {
            "voice_mode": {
                "mode": "traditional",
                "traditional": {"stt_provider": "system_stt"},
            }
        }
        result = resolve_voice_mode(system_settings=system)
        assert result.traditional.stt_provider == "system_stt"

    def test_ecosystem_overrides_system(self):
        """Ecosystem settings override system"""
        system = {
            "voice_mode": {
                "mode": "traditional",
                "traditional": {"stt_provider": "system_stt", "tts_provider": "system_tts"},
            }
        }
        ecosystem = {
            "voice_mode": {
                "traditional": {"stt_provider": "ecosystem_stt"},
            }
        }
        result = resolve_voice_mode(ecosystem_settings=ecosystem, system_settings=system)
        assert result.traditional.stt_provider == "ecosystem_stt"
        # TTS should still be system value (not overridden)
        assert result.traditional.tts_provider == "system_tts"

    def test_agent_overrides_ecosystem(self):
        """Agent settings override ecosystem"""
        ecosystem = {
            "voice_mode": {
                "mode": "traditional",
                "traditional": {"tts_voice_id": "eco_voice"},
            }
        }
        agent = {
            "voice_mode": {
                "traditional": {"tts_voice_id": "agent_voice"},
            }
        }
        result = resolve_voice_mode(
            agent_settings=agent,
            ecosystem_settings=ecosystem,
        )
        assert result.traditional.tts_voice_id == "agent_voice"

    def test_agent_can_switch_mode(self):
        """Agent can switch from traditional to realtime"""
        system = {
            "voice_mode": {"mode": "traditional"},
        }
        agent = {
            "voice_mode": {
                "mode": "realtime",
                "realtime": {"provider": "openai_realtime"},
            }
        }
        result = resolve_voice_mode(agent_settings=agent, system_settings=system)
        assert result.mode == VoiceMode.REALTIME

    def test_all_levels_none(self):
        """Returns defaults when all levels are None"""
        result = resolve_voice_mode()
        assert result.mode == VoiceMode.TRADITIONAL

    def test_cascading_realtime_provider(self):
        """Realtime provider cascades correctly"""
        system = {
            "voice_mode": {
                "mode": "realtime",
                "realtime": {"provider": "openai_realtime", "voice_id": "marin"},
            }
        }
        ecosystem = {
            "voice_mode": {
                "realtime": {"provider": "elevenlabs_convai"},
            }
        }
        result = resolve_voice_mode(ecosystem_settings=ecosystem, system_settings=system)
        assert result.realtime.provider == "elevenlabs_convai"
        # Voice should cascade from system
        assert result.realtime.voice_id == "marin"


@pytest.mark.unit
class TestDeepMerge:
    """Test _deep_merge helper function"""

    def test_simple_override(self):
        """Simple key override"""
        base = {"a": 1, "b": 2}
        override = {"b": 3}
        result = _deep_merge(base, override)
        assert result == {"a": 1, "b": 3}

    def test_nested_merge(self):
        """Nested dict merge"""
        base = {"x": {"a": 1, "b": 2}}
        override = {"x": {"b": 3, "c": 4}}
        result = _deep_merge(base, override)
        assert result == {"x": {"a": 1, "b": 3, "c": 4}}

    def test_adds_new_keys(self):
        """Override can add new keys"""
        base = {"a": 1}
        override = {"b": 2}
        result = _deep_merge(base, override)
        assert result == {"a": 1, "b": 2}

    def test_does_not_mutate_base(self):
        """Base dict is not mutated"""
        base = {"a": 1}
        override = {"a": 2}
        result = _deep_merge(base, override)
        assert base == {"a": 1}
        assert result == {"a": 2}


@pytest.mark.unit
class TestGetVoiceModeWebsocketPath:
    """Test get_voice_mode_websocket_path function"""

    def test_traditional_path(self):
        """Traditional mode uses /api/voice/ws"""
        path = get_voice_mode_websocket_path(VoiceMode.TRADITIONAL)
        assert path == "/api/voice/ws"

    def test_realtime_path(self):
        """Realtime mode uses unified /api/voice/realtime"""
        path = get_voice_mode_websocket_path(VoiceMode.REALTIME)
        assert path == "/api/voice/realtime"


@pytest.mark.unit
class TestRealtimeProviders:
    """Test realtime providers registry"""

    def test_openai_realtime_registered(self):
        """OpenAI Realtime is registered"""
        assert "openai_realtime" in REALTIME_PROVIDERS
        provider = REALTIME_PROVIDERS["openai_realtime"]
        assert provider["display_name"] == "OpenAI Realtime"
        assert "native_tool_calling" in provider["features"]

    def test_elevenlabs_convai_registered(self):
        """ElevenLabs ConvAI is registered"""
        assert "elevenlabs_convai" in REALTIME_PROVIDERS
        provider = REALTIME_PROVIDERS["elevenlabs_convai"]
        assert provider["display_name"] == "ElevenLabs Conversational AI"
        assert "ultra_low_latency_tts" in provider["features"]

    def test_list_realtime_providers(self):
        """list_realtime_providers returns all providers"""
        providers = list_realtime_providers()
        assert "openai_realtime" in providers
        assert "elevenlabs_convai" in providers

    def test_providers_have_required_fields(self):
        """All providers have required metadata fields"""
        required_fields = ["display_name", "description", "latency_range", "features"]
        for name, provider in REALTIME_PROVIDERS.items():
            for field in required_fields:
                assert field in provider, f"{name} missing {field}"
            assert isinstance(provider["features"], list)
