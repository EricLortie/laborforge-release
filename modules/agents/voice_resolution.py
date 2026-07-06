"""Per-agent, per-provider TTS voice resolution.

A single pure function that both voice paths — the LiveKit realtime worker
(`modules/livekit/agent_worker.py`) and the traditional sidecar via
`modules/services/voice_service.py` — call to decide which voice an agent speaks
in for the *active* TTS provider.

Voice is a multiprovider capability: an agent carries a voice identity per
provider under ``settings.voice.providers[<plugin>]``, and whichever provider is
live (``voice_config.tts_plugin`` — ``elevenlabs`` in cloud, ``openai_compatible``
in local) selects that agent's voice for *that* provider. ElevenLabs selects a
voice by ``voice_id`` (one model, many voices); a Piper voice *is* a LocalAI
model (the model is the voice). This module abstracts both shapes so the decision
lives in exactly one place.

See docs/architecture/MULTIPROVIDER_AGENT_VOICE.md.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

# The provider key a legacy flat voice block (no ``providers`` map) belongs to.
# Historically ``settings.voice`` carried a bare ElevenLabs ``voice_id``.
LEGACY_PROVIDER = "elevenlabs"


def active_tts_plugin(voice_config: Dict[str, Any]) -> str:
    """The live TTS provider key from a (merged) ``voice_config``."""
    if not isinstance(voice_config, dict):
        return LEGACY_PROVIDER
    return (
        voice_config.get("tts_plugin")
        or voice_config.get("tts_provider")
        or LEGACY_PROVIDER
    )


def provider_voice_block(
    voice_config: Dict[str, Any], plugin: Optional[str] = None
) -> Dict[str, Any]:
    """The per-provider voice block for ``plugin`` (default: the active one).

    Provider-keyed: ``voice_config["providers"][plugin]``. Returns an empty dict
    when there is no such block — callers then fall back to the flat/ecosystem
    fields, which is exactly how a legacy agent (bare ``voice_id``, no
    ``providers`` map) keeps resolving its ElevenLabs voice.
    """
    if not isinstance(voice_config, dict):
        return {}
    plugin = plugin or active_tts_plugin(voice_config)
    providers = voice_config.get("providers")
    if isinstance(providers, dict):
        block = providers.get(plugin)
        if isinstance(block, dict):
            return block
    return {}


def resolve_tts_identity(
    voice_config: Dict[str, Any], plugin: Optional[str] = None
) -> Dict[str, Optional[str]]:
    """Resolve ``{model, voice_id, voice}`` for the active TTS provider.

    ``voice_config`` is the ecosystem ``voice_config`` shallow-merged with the
    agent's ``settings.voice`` (the merge both callers already build). Resolution
    per field is: **agent provider block -> flat/legacy field -> ecosystem
    default**.

    - ``model``  — the provider model. For Piper this *is* the voice
      (``vits-piper-…``); for ElevenLabs it is the engine (``eleven_flash_v2_5``).
    - ``voice_id`` — the ElevenLabs-style identity (one model, many voices).
      ``None`` for model-is-voice providers like Piper.
    - ``voice`` — a named voice for openai-style TTS; rarely set for Piper (the
      model carries identity) but plumbed for completeness.
    """
    if not isinstance(voice_config, dict):
        voice_config = {}
    plugin = plugin or active_tts_plugin(voice_config)
    block = provider_voice_block(voice_config, plugin)

    model = (
        block.get("model")
        or voice_config.get("tts_model")
        or voice_config.get("model")
    )
    voice_id = (
        block.get("voice_id")
        or voice_config.get("voice_id")
        or voice_config.get("default_voice_id")
    )
    voice = block.get("voice") or voice_config.get("voice")

    return {"model": model, "voice_id": voice_id, "voice": voice}
