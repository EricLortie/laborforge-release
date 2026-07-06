"""
Unit tests for LiveKit Agent Worker.

Tests the AgentSession integration (livekit-agents 1.5), the cascading
context loader, and the STT/TTS plugin configuration helpers.

The custom-LLM and stream layers (``LaborForgeLLM`` / ``LaborForgeLLMStream``)
subclass ``livekit.agents.llm.LLM`` / ``LLMStream``, which are only
installed inside the livekit-agents container. Those layers are now
covered by the in-container smoke harness — see PHASE B in the voice
migration handoff. The legacy ``LLMChunk``/``LLMChoice``/``LLMDelta``
shape classes were removed in the 1.5 migration; the SDK's own
``ChatChunk`` + ``ChoiceDelta`` are used instead.
"""

import pytest
from unittest.mock import MagicMock, AsyncMock, patch


def _livekit_plugins_available():
    """Check if LiveKit plugins are available."""
    try:
        import livekit.plugins
        return True
    except ImportError:
        return False


@pytest.mark.skipif(not _livekit_plugins_available(),
                    reason="LiveKit plugins only available in livekit-agents container")
class TestPluginConfiguration:
    """Tests for STT/TTS plugin configuration.

    These tests require LiveKit plugins which are only installed in the
    livekit-agents container. They are skipped when run in the API container.
    """

    def test_get_stt_plugin_deepgram(self):
        """Test Deepgram STT plugin configuration."""
        from modules.livekit.agent_worker import get_stt_plugin

        with patch.dict('os.environ', {"DEEPGRAM_API_KEY": "test_key"}):
            config = {"plugin": "deepgram", "model": "nova-2", "language": "en"}
            result = get_stt_plugin(config, ecosystem_id=1)
            # Should return a Deepgram STT instance
            assert result is not None

    def test_get_stt_plugin_default_to_deepgram(self):
        """Test that STT defaults to Deepgram when no plugin specified."""
        from modules.livekit.agent_worker import get_stt_plugin

        config = {}  # No plugin specified
        result = get_stt_plugin(config)
        assert result is not None

    def test_get_tts_plugin_elevenlabs(self):
        """Test ElevenLabs TTS plugin configuration."""
        from modules.livekit.agent_worker import get_tts_plugin

        with patch.dict('os.environ', {"ELEVENLABS_API_KEY": "test_key"}):
            config = {
                "plugin": "elevenlabs",
                "voice_id": "abc123",
                "model": "eleven_flash_v2_5"
            }
            result = get_tts_plugin(config, ecosystem_id=1)
            assert result is not None

    def test_get_tts_plugin_default_to_elevenlabs(self):
        """Test that TTS defaults to ElevenLabs when no plugin specified."""
        from modules.livekit.agent_worker import get_tts_plugin

        config = {}  # No plugin specified
        result = get_tts_plugin(config)
        assert result is not None


class TestLiveKitAgentContext:
    """Tests for LiveKitAgentContext."""

    def test_context_initialization(self):
        """Test context initialization."""
        from modules.livekit.agent_worker import LiveKitAgentContext

        context = LiveKitAgentContext(
            ecosystem_slug="admin",
            agent_slug="concierge"
        )

        assert context.ecosystem_slug == "admin"
        assert context.agent_slug == "concierge"
        assert context._db is None
        assert context._ecosystem is None
        assert context._agent is None

    def test_get_stt_config(self):
        """Test getting STT config from voice config."""
        from modules.livekit.agent_worker import LiveKitAgentContext

        context = LiveKitAgentContext("admin", "test")
        context._ecosystem_settings = {
            "voice_config": {
                "stt_plugin": "deepgram",
                "stt_model": "nova-2",
                "language": "en"
            }
        }

        config = context.get_stt_config()

        assert config["plugin"] == "deepgram"
        assert config["model"] == "nova-2"
        assert config["language"] == "en"

    def test_get_tts_config(self):
        """Test getting TTS config from voice config."""
        from modules.livekit.agent_worker import LiveKitAgentContext

        context = LiveKitAgentContext("admin", "test")
        context._ecosystem_settings = {
            "voice_config": {
                "tts_plugin": "elevenlabs",
                "tts_model": "eleven_flash_v2_5",
                "default_voice_id": "abc123"
            }
        }

        config = context.get_tts_config()

        assert config["plugin"] == "elevenlabs"
        assert config["model"] == "eleven_flash_v2_5"
        assert config["voice_id"] == "abc123"

    def test_get_voice_config_merge(self):
        """Test voice config merging ecosystem and agent settings."""
        from modules.livekit.agent_worker import LiveKitAgentContext

        context = LiveKitAgentContext("admin", "test")
        context._ecosystem_settings = {
            "voice_config": {
                "enabled": True,
                "default_voice_id": "eco_voice"
            }
        }
        context._agent = MagicMock()
        context._agent.voice_settings = None
        context._agent.settings = {
            "voice": {
                "voice_id": "agent_voice"
            }
        }

        config = context.get_voice_config()

        # Agent settings should override ecosystem
        assert config["voice_id"] == "agent_voice"
        # Ecosystem settings should be included
        assert config["enabled"] == True
