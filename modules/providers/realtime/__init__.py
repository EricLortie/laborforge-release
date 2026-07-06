"""
Realtime Voice Providers

Provider-agnostic abstraction for real-time voice chat modality.
Supports multiple backends (OpenAI Realtime, ElevenLabs ConvAI, future providers).

The realtime modality is an alternative to the traditional 3-hop (STT → LLM → TTS)
architecture, offering lower latency through integrated voice processing.
"""

from modules.providers.realtime.base import (
    RealtimeVoiceProvider,
    RealtimeSessionConfig,
    RealtimeEvent,
    RealtimeVoice,
)

__all__ = [
    "RealtimeVoiceProvider",
    "RealtimeSessionConfig",
    "RealtimeEvent",
    "RealtimeVoice",
]
