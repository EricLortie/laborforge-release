"""
Base Music Provider - Abstract interface for real-time music generation.

Providers connect to external services (Lyria, Mubert) and provide
audio streams that can be relayed to multiple listeners.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Dict, Any, Optional, AsyncIterator
import logging
import os

logger = logging.getLogger(__name__)


class MusicMood(Enum):
    """Standardized mood categories mapped to provider-specific values."""
    AMBIENT_CALM = "ambient_calm"
    AMBIENT_DARK = "ambient_dark"
    AMBIENT_HOPEFUL = "ambient_hopeful"
    ENERGETIC = "energetic"
    TENSE = "tense"
    TRIUMPHANT = "triumphant"
    MINIMAL = "minimal"
    GLITCH = "glitch"


@dataclass
class MusicParams:
    """Parameters for real-time music generation."""
    mood: MusicMood = MusicMood.AMBIENT_CALM
    energy: float = 0.5          # 0.0-1.0: Low to high energy
    valence: float = 0.5         # 0.0-1.0: Negative to positive
    tempo_bpm: int = 90          # 60-140 typical range
    intensity: float = 0.5       # 0.0-1.0: Subtle to intense
    genre: str = "ambient"       # Provider-specific genre

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mood": self.mood.value,
            "energy": self.energy,
            "valence": self.valence,
            "tempo_bpm": self.tempo_bpm,
            "intensity": self.intensity,
            "genre": self.genre,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "MusicParams":
        """Create MusicParams from dictionary."""
        mood_value = data.get("mood", "ambient_calm")
        if isinstance(mood_value, str):
            try:
                mood = MusicMood(mood_value)
            except ValueError:
                mood = MusicMood.AMBIENT_CALM
        else:
            mood = mood_value

        return cls(
            mood=mood,
            energy=data.get("energy", 0.5),
            valence=data.get("valence", 0.5),
            tempo_bpm=data.get("tempo_bpm", 90),
            intensity=data.get("intensity", 0.5),
            genre=data.get("genre", "ambient"),
        )


@dataclass
class MusicStream:
    """Represents an active music stream from a provider."""
    stream_id: str
    provider: str
    params: MusicParams
    websocket_url: Optional[str] = None
    audio_url: Optional[str] = None
    status: str = "initializing"  # initializing, playing, paused, stopped, error


class BaseMusicProvider(ABC):
    """
    Abstract base class for music generation providers.

    Each provider maintains a single connection to the external service,
    which is then relayed to multiple listeners via the session manager.
    """

    PROVIDER_ID: str = "base"
    DISPLAY_NAME: str = "Base Music Provider"
    SUPPORTS_STREAMING: bool = False
    SUPPORTS_TRACKS: bool = False
    # Credential provider name - used to look up API keys via UnifiedCredentialService
    # Override this if the provider uses a different credential key (e.g., Lyria uses "gemini")
    CREDENTIAL_PROVIDER: str = "base"

    def __init__(self, ecosystem_id: int, config: Optional[Dict[str, Any]] = None):
        self.ecosystem_id = ecosystem_id
        self.config = config or {}
        self._active_streams: Dict[str, MusicStream] = {}
        self._initialize()

    @abstractmethod
    def _initialize(self) -> None:
        """Initialize provider connection."""
        pass

    @abstractmethod
    async def health_check(self) -> Dict[str, Any]:
        """Check provider availability."""
        pass

    @abstractmethod
    async def start_stream(
        self,
        params: MusicParams,
        stream_id: Optional[str] = None,
    ) -> MusicStream:
        """Start a continuous music stream."""
        pass

    @abstractmethod
    async def update_stream(
        self,
        stream_id: str,
        params: MusicParams,
        transition_ms: int = 2000,
    ) -> MusicStream:
        """Update parameters of an active stream with crossfade."""
        pass

    @abstractmethod
    async def stop_stream(self, stream_id: str) -> None:
        """Stop an active stream."""
        pass

    @abstractmethod
    async def get_audio_chunks(
        self,
        stream_id: str,
    ) -> AsyncIterator[bytes]:
        """
        Yield audio chunks from the provider stream.

        Used by the audio relay server to broadcast to listeners.
        """
        pass

    def get_active_streams(self) -> Dict[str, MusicStream]:
        return self._active_streams.copy()

    def _lookup_api_key_from_http_secrets(self, credential_provider: str) -> Optional[str]:
        if os.environ.get("SECRETS_PROVIDER", "").lower() != "http":
            return None
        try:
            from modules.providers.secrets.http import HTTPSecretsProvider

            http_provider = HTTPSecretsProvider(
                ecosystem_id=self.ecosystem_id,
                provider_config={},
            )
            return http_provider.get_secret(f"api:{credential_provider}:api_key")
        except Exception as exc:
            logger.warning(
                "HTTP secrets API key lookup failed for music provider %s: %s",
                credential_provider,
                exc,
            )
        return None

    def _get_api_key(self) -> str:
        """
        Get API key via UnifiedCredentialService with cascading.

        Uses CREDENTIAL_PROVIDER to look up the API key, which may differ
        from PROVIDER_ID (e.g., Lyria uses 'gemini' credentials).
        """
        from modules.services.credential_service import UnifiedCredentialService
        from modules.database import SessionLocal

        credential_provider = self.CREDENTIAL_PROVIDER or self.PROVIDER_ID

        if os.environ.get("SECRETS_PROVIDER", "").lower() == "http":
            http_key = self._lookup_api_key_from_http_secrets(credential_provider)
            if http_key:
                return http_key

        try:
            db = SessionLocal()
        except Exception as exc:
            logger.warning(
                "Database session unavailable for music credential lookup (%s): %s",
                credential_provider,
                exc,
            )
            return ""

        try:
            cred_service = UnifiedCredentialService(db, self.ecosystem_id)
            creds = cred_service.get_provider_credentials(credential_provider)

            if creds.is_configured and creds.api_key:
                logger.debug(
                    f"Got {credential_provider} API key for music provider {self.PROVIDER_ID} "
                    f"from ecosystem {creds.source_ecosystem_id}"
                )
                return creds.api_key

            logger.warning(
                f"No API key configured for credential provider '{credential_provider}' "
                f"(music provider: {self.PROVIDER_ID}, ecosystem: {self.ecosystem_id})"
            )
            http_key = self._lookup_api_key_from_http_secrets(credential_provider)
            return http_key or ""
        except Exception as e:
            logger.error(f"Failed to get API key via credential service: {e}")
            http_key = self._lookup_api_key_from_http_secrets(credential_provider)
            return http_key or ""
        finally:
            db.close()
