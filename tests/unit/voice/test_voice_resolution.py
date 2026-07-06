"""Unit tests for per-agent, per-provider TTS voice resolution.

The resolver picks an agent's voice for whichever TTS provider is live, from a
provider-keyed ``settings.voice`` block (merged onto the ecosystem voice_config),
while keeping the legacy flat ElevenLabs ``voice_id`` path working unchanged.

See docs/architecture/MULTIPROVIDER_AGENT_VOICE.md.
"""

from modules.agents.voice_resolution import (
    active_tts_plugin,
    provider_voice_block,
    resolve_tts_identity,
)


def test_active_plugin_defaults_to_elevenlabs():
    assert active_tts_plugin({}) == "elevenlabs"
    assert active_tts_plugin({"tts_plugin": "openai_compatible"}) == "openai_compatible"
    # tts_provider is the older key name.
    assert active_tts_plugin({"tts_provider": "elevenlabs"}) == "elevenlabs"


def test_provider_keyed_local_voice_wins():
    """In local mode the agent's own Piper model resolves as the model/voice."""
    vc = {
        "tts_plugin": "openai_compatible",
        "tts_model": "vits-piper-en_US-amy-sherpa",  # ecosystem default Piper
        "base_url": "http://localai:8080/v1",
        "providers": {
            "openai_compatible": {"model": "vits-piper-en_GB-alan-medium"},
            "elevenlabs": {"voice_id": "EL_ALAN"},
        },
    }
    out = resolve_tts_identity(vc)
    assert out["model"] == "vits-piper-en_GB-alan-medium"  # agent override beats default


def test_provider_keyed_cloud_voice_wins():
    """In cloud mode the agent's ElevenLabs voice_id resolves."""
    vc = {
        "tts_plugin": "elevenlabs",
        "providers": {
            "openai_compatible": {"model": "vits-piper-en_GB-alan-medium"},
            "elevenlabs": {"voice_id": "EL_ALAN", "model": "eleven_flash_v2_5"},
        },
    }
    out = resolve_tts_identity(vc)
    assert out["voice_id"] == "EL_ALAN"
    assert out["model"] == "eleven_flash_v2_5"


def test_legacy_flat_voice_id_resolves_as_elevenlabs():
    """An agent with only a flat voice_id (no providers map) still resolves."""
    vc = {"tts_plugin": "elevenlabs", "voice_id": "EL_LEGACY"}
    out = resolve_tts_identity(vc)
    assert out["voice_id"] == "EL_LEGACY"


def test_legacy_agent_in_local_mode_falls_back_to_ecosystem_piper():
    """A legacy agent (flat EL voice_id only) in local mode gets the default Piper."""
    vc = {
        "tts_plugin": "openai_compatible",
        "tts_model": "vits-piper-en_US-amy-sherpa",
        "voice_id": "EL_LEGACY",  # meaningless to Piper; must not become the model
    }
    out = resolve_tts_identity(vc)
    assert out["model"] == "vits-piper-en_US-amy-sherpa"


def test_ecosystem_default_voice_id_fallback():
    """No agent block at all -> ecosystem default_voice_id / tts_model."""
    vc = {"tts_plugin": "elevenlabs", "default_voice_id": "ECO_DEFAULT"}
    out = resolve_tts_identity(vc)
    assert out["voice_id"] == "ECO_DEFAULT"


def test_same_agent_resolves_differently_per_provider():
    """The crux: one agent, two providers, the live provider selects the voice."""
    providers = {
        "elevenlabs": {"voice_id": "EL_JESSICA"},
        "openai_compatible": {"model": "vits-piper-en_GB-jenny-medium"},
    }
    cloud = resolve_tts_identity({"tts_plugin": "elevenlabs", "providers": providers})
    local = resolve_tts_identity(
        {"tts_plugin": "openai_compatible", "providers": providers}
    )
    assert cloud["voice_id"] == "EL_JESSICA"
    assert local["model"] == "vits-piper-en_GB-jenny-medium"
    assert cloud["model"] != local["model"]


def test_provider_voice_block_explicit_plugin():
    vc = {"providers": {"elevenlabs": {"voice_id": "X"}}}
    assert provider_voice_block(vc, "elevenlabs") == {"voice_id": "X"}
    assert provider_voice_block(vc, "openai_compatible") == {}


def test_non_dict_voice_config_is_safe():
    assert resolve_tts_identity(None) == {"model": None, "voice_id": None, "voice": None}
