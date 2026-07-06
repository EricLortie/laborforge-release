"""
Context Translators - Convert system context to music parameters.

Translators analyze system state and produce MusicParams that reflect
the current context (e.g., high CPU = energetic, errors = tense).
"""

from .telemetry import TelemetryToMusicTranslator

__all__ = ["TelemetryToMusicTranslator"]
