"""
Music Provider Package - Real-time generative music integration.

Provides shared music streaming sessions via external providers (Google Lyria, Mubert).
"""

from .base import BaseMusicProvider, MusicParams, MusicStream, MusicMood
from .session_manager import MusicSessionManager, MusicSession, SessionScope
from .factory import MusicProviderFactory

__all__ = [
    "BaseMusicProvider",
    "MusicParams",
    "MusicStream",
    "MusicMood",
    "MusicSessionManager",
    "MusicSession",
    "SessionScope",
    "MusicProviderFactory",
]
