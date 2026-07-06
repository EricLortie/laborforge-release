"""
Voice service using RealTimeTTS with existing configuration system.
Integrates with existing provider management and ecosystem configuration.

Production-ready with:
- Circuit breaker for provider failures
- Retry with exponential backoff
- Structured error handling
- Credential validation
- Buffer limits to prevent memory issues
- Voice ID validation
"""
import logging
import asyncio
import os
import re
from typing import AsyncIterator, Dict, Any, Optional
from contextlib import asynccontextmanager

from modules.database import SessionLocal
from modules.cascading_config import CascadingConfigManager
from modules.voice.tts_base import TTSRequest, TTSResponse
from modules.voice.stt_base import STTRequest, STTResponse
from modules.services.voice_sidecar_client import VoiceSidecarClient
from modules.voice.resilience import (
    VoiceCircuitBreaker,
    VoiceError,
    VoiceErrorType,
    classify_voice_error,
    validate_api_key,
    VoiceSessionLogger,
)

logger = logging.getLogger(__name__)


# =============================================================================
# Buffer and Validation Limits
# =============================================================================

# Maximum audio buffer size for STT (10 MB - ~5 minutes at 16kHz 16-bit mono)
MAX_STT_AUDIO_BYTES = 10 * 1024 * 1024

# Maximum text length for TTS (10000 chars - ~15 minutes of speech)
MAX_TTS_TEXT_LENGTH = 10000

# Minimum text length for TTS (avoid empty requests)
MIN_TTS_TEXT_LENGTH = 1

# ElevenLabs voice ID pattern (21-character alphanumeric)
ELEVENLABS_VOICE_ID_PATTERN = re.compile(r'^[a-zA-Z0-9]{20,24}$')


def _validate_voice_id(voice_id: str, provider: str = "elevenlabs") -> bool:
    """
    Validate voice ID format for the given provider.

    Returns True if valid, False if invalid.
    Does NOT verify the voice exists on the provider.
    """
    if not voice_id or not isinstance(voice_id, str):
        return False

    voice_id = voice_id.strip()

    if provider == "elevenlabs":
        # ElevenLabs voice IDs are 21 alphanumeric characters
        if not ELEVENLABS_VOICE_ID_PATTERN.match(voice_id):
            return False

    elif provider == "openai":
        # OpenAI voices are named: alloy, echo, fable, onyx, nova, shimmer
        valid_openai_voices = {"alloy", "echo", "fable", "onyx", "nova", "shimmer"}
        if voice_id.lower() not in valid_openai_voices:
            return False

    return True


def _resolve_traditional_tts(
    settings: Dict[str, Any],
    agent_settings: Optional[Dict[str, Any]],
) -> "tuple[Optional[str], Optional[str], Optional[str]]":
    """Effective traditional-mode TTS (provider, model, voice_id).

    ``voice_mode.traditional`` (agent > ecosystem) is the canonical source;
    the legacy ``voice_config.tts_plugin`` key remains a provider fallback.
    Every element may be None — the sidecar defaults to ElevenLabs when no
    provider is sent (back-compat) and fails loud when no model reaches it
    (platform policy: providers/models come from seeded YAML, never Python).
    """
    provider = model = trad_voice = None
    try:
        from modules.voice.voice_mode import resolve_voice_mode

        mode_settings = resolve_voice_mode(
            agent_settings=agent_settings,
            ecosystem_settings=settings,
            system_settings=None,
        )
        trad = mode_settings.traditional
        if trad:
            provider = trad.tts_provider
            model = trad.tts_model
            trad_voice = trad.tts_voice_id
    except Exception:
        logger.warning(
            "[VOICE] voice_mode resolution failed; falling back to legacy voice_config",
            exc_info=True,
        )
    if not provider:
        provider = (settings.get("voice_config", {}) or {}).get("tts_plugin")
    return provider, model, trad_voice


def _resolve_provider_keyed_voice(
    voice_config: Optional[Dict[str, Any]],
    agent_settings: Optional[Dict[str, Any]],
    plugin: str,
) -> Dict[str, Optional[str]]:
    """Per-agent voice identity for the active provider.

    Merges the agent's ``settings.voice`` onto the ecosystem ``voice_config`` and
    resolves ``{model, voice_id, voice}`` for ``plugin`` via the shared resolver
    (`modules/agents/voice_resolution.py`). This is what lets each agent carry a
    distinct local (Piper) voice the way per-agent ElevenLabs ``voice_id``s work
    on the cloud path. Never raises — voice degrades to the ecosystem default
    rather than failing TTS.
    """
    try:
        from modules.agents.voice_resolution import resolve_tts_identity

        agent_voice: Dict[str, Any] = {}
        if isinstance(agent_settings, dict):
            av = agent_settings.get("voice")
            if isinstance(av, dict):
                agent_voice = av
        merged = {**(voice_config or {}), **agent_voice}
        return resolve_tts_identity(merged, plugin=plugin)
    except Exception:  # noqa: BLE001
        logger.warning("[VOICE] provider-keyed voice resolution skipped", exc_info=True)
        return {"model": None, "voice_id": None, "voice": None}


def _require_voice_secret() -> str:
    """
    Get the voice sidecar JWT secret.

    SECURITY: Fails loudly if not configured in production.
    In development, uses a dev secret but logs a warning.
    """
    secret = os.environ.get("VOICE_SIDECAR_JWT_SECRET")
    if secret:
        return secret

    # Check environment - be strict about production detection
    environment = os.environ.get("ENVIRONMENT", "").lower()
    is_production = environment in ("production", "prod", "live")

    # Also check for common production indicators
    if not is_production:
        # Check if running in cloud environment
        is_production = any([
            os.environ.get("KUBERNETES_SERVICE_HOST"),  # K8s
            os.environ.get("GAE_APPLICATION"),          # Google App Engine
            os.environ.get("AWS_EXECUTION_ENV"),        # AWS Lambda
            os.environ.get("DYNO"),                     # Heroku
            os.environ.get("GCP_PROJECT"),              # GCP
        ])

    if is_production:
        raise RuntimeError(
            "SECURITY ERROR: VOICE_SIDECAR_JWT_SECRET must be set in production. "
            "Voice services are disabled until this is configured. "
            "Generate a secure secret: python -c \"import secrets; print(secrets.token_hex(32))\""
        )

    # Development fallback - but make it very visible
    logger.warning(
        "=" * 60 + "\n"
        "WARNING: Using development voice secret.\n"
        "Set VOICE_SIDECAR_JWT_SECRET for production.\n"
        "=" * 60
    )
    return "dev-voice-secret-do-not-use-in-production"


class VoiceService:
    """Voice service using RealTimeTTS with existing ecosystem configuration."""

    def __init__(self, ecosystem_id: int, db=None):
        self.ecosystem_id = ecosystem_id
        # Pass db to avoid connection leaks in long-running processes
        self.config_manager = CascadingConfigManager(db)
        self._sidecar: Optional[VoiceSidecarClient] = None
        self._initialized = False
    
    async def _ensure_initialized(self):
        """Initialize voice providers using existing configuration system."""
        if self._initialized:
            return
        
        try:
            # Get ecosystem settings using existing config system
            settings = self.config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            
            # Check if voice is enabled for this ecosystem
            voice_config = settings.get("voice_config", {})
            if not voice_config.get("enabled", True):
                raise ValueError(f"Voice is disabled for ecosystem {self.ecosystem_id}")
            
            # Initialize sidecar client (mandatory path)
            sidecar_url = settings.get("voice_config", {}).get("sidecar_url") or settings.get("voice_config", {}).get("VOICE_SIDECAR_URL") or settings.get("VOICE_SIDECAR_URL")
            if not sidecar_url:
                # also allow environment variable via CascadingConfigManager
                import os
                sidecar_url = os.environ.get("VOICE_SIDECAR_URL")
            if not sidecar_url:
                raise ValueError("VOICE_SIDECAR_URL not configured. Voice sidecar is required.")
            timeout_ms = int(settings.get("voice_config", {}).get("sidecar_timeout_ms", 15000))
            self._sidecar = VoiceSidecarClient(base_url=sidecar_url, timeout_ms=timeout_ms)
            
            self._initialized = True
            logger.info(f"Voice service initialized for ecosystem {self.ecosystem_id}")
            
        except Exception as e:
            logger.error(f"Failed to initialize voice service for ecosystem {self.ecosystem_id}: {e}")
            raise
    
    async def transcribe_audio(self, audio_data: bytes, sample_rate: int = 16000,
                             language: Optional[str] = None) -> Dict[str, Any]:
        """
        Transcribe audio using existing ecosystem configuration.

        Args:
            audio_data: Raw audio data (PCM format)
            sample_rate: Audio sample rate
            language: Optional language hint

        Returns:
            Dict with transcription results
        """
        try:
            # Validate audio buffer size to prevent memory issues
            if not audio_data:
                return {
                    "success": False,
                    "error_message": "No audio data provided"
                }

            audio_size = len(audio_data)
            if audio_size > MAX_STT_AUDIO_BYTES:
                logger.warning(
                    f"[VOICE] Audio buffer too large: {audio_size} bytes "
                    f"(max: {MAX_STT_AUDIO_BYTES})"
                )
                return {
                    "success": False,
                    "error_message": f"Audio file too large ({audio_size // (1024 * 1024)}MB). "
                                    f"Maximum size is {MAX_STT_AUDIO_BYTES // (1024 * 1024)}MB."
                }

            await self._ensure_initialized()

            # Local OpenAI-compatible STT routing (LocalAI Whisper): the sidecar
            # falls through to Deepgram unless provider == openai_compatible.
            stt_provider = stt_base_url = stt_model = None
            try:
                settings = self.config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
                vc = settings.get("voice_config", {}) or {}
                stt_provider = vc.get("stt_plugin")
                if (stt_provider or "").strip().lower() == "openai_compatible":
                    stt_base_url = vc.get("base_url")
                    stt_model = vc.get("stt_model")
            except Exception:
                logger.debug("[VOICE] stt provider resolution failed; using sidecar default", exc_info=True)

            # Sign short-lived JWT for provider access
            auth_token = self._create_sidecar_jwt()
            # Transcribe via sidecar
            result = await self._sidecar.stt(
                audio_data, sample_rate, language, self.ecosystem_id,
                auth_token=auth_token,
                provider=stt_provider,
                base_url=stt_base_url,
                model=stt_model,
            )
            return {
                "success": True,
                "transcript": result.get("text", ""),
                "confidence": result.get("confidence", 0.0),
                "language": result.get("language", "en"),
                "metadata": {"provider": "voice_sidecar", "ecosystem_id": self.ecosystem_id}
            }
            
        except Exception as e:
            logger.error(f"Voice transcription error: {e}")
            return {
                "success": False,
                "error_message": str(e)
            }
    
    async def generate_tts_stream(self, text: str, voice_id: Optional[str] = None,
                                language: Optional[str] = None, agent_id: Optional[int] = None) -> AsyncIterator[bytes]:
        """
        Generate streaming TTS using agent-specific or ecosystem configuration.

        Args:
            text: Text to convert to speech
            voice_id: Optional voice ID override
            language: Optional language hint
            agent_id: Optional agent ID for agent-specific voice settings

        Yields:
            Raw audio chunks (PCM S16LE format)

        Raises:
            ValueError: If text is too long or voice_id is invalid
        """
        # Validate text length before any processing
        if not text or len(text.strip()) < MIN_TTS_TEXT_LENGTH:
            logger.warning("[VOICE] TTS request with empty or too short text")
            return  # Empty iterator

        text_length = len(text)
        if text_length > MAX_TTS_TEXT_LENGTH:
            raise ValueError(
                f"Text too long for TTS ({text_length} characters). "
                f"Maximum is {MAX_TTS_TEXT_LENGTH} characters."
            )

        try:
            await self._ensure_initialized()

            # Get voice configuration from ecosystem settings
            settings = self.config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            voice_config = settings.get("voice_config", {})
            provider_configs = settings.get("provider_configs", {})
            
            # Use configured voice or override, with fallback to provider config
            if not voice_id:
                voice_id = voice_config.get("default_voice_id")
                if not voice_id:
                    eleven_cfg = provider_configs.get("elevenlabs", {}) if isinstance(provider_configs, dict) else {}
                    # Try connection_config first (where it's actually stored in YAML)
                    voice_id = eleven_cfg.get("connection_config", {}).get("default_voice_id")
                    if not voice_id:
                        # Fallback to top-level (for manual config)
                        voice_id = eleven_cfg.get("default_voice_id")
            
            # Apply agent-specific voice settings if agent_id provided (BEFORE error checking)
            agent_settings_dict = None
            if agent_id:
                try:
                    from modules.models import Agent
                    from modules.database import SessionLocal

                    db = SessionLocal()
                    try:
                        agent = db.query(Agent).filter(Agent.id == agent_id).first()
                        logger.info(f"[VOICE] Loading voice settings for agent_id={agent_id}, agent found: {agent is not None}")
                        if agent:
                            logger.info(f"[VOICE] Agent settings type: {type(agent.settings)}, value: {agent.settings}")

                        if agent and agent.settings and isinstance(agent.settings, dict):
                            agent_settings_dict = agent.settings
                            agent_voice_settings = agent.settings.get("voice", {})
                            logger.info(f"[VOICE] Agent voice settings: {agent_voice_settings}")

                            if agent_voice_settings:
                                # Override with agent-specific settings
                                if agent_voice_settings.get("voice_id"):
                                    old_voice = voice_id
                                    voice_id = agent_voice_settings["voice_id"]
                                    logger.info(f"[VOICE] Overriding voice_id from '{old_voice}' to '{voice_id}'")

                                # Note: agent settings use "model", not "model_id"
                                if agent_voice_settings.get("model") or agent_voice_settings.get("model_id"):
                                    model_val = agent_voice_settings.get("model") or agent_voice_settings.get("model_id")
                                    logger.info(f"[VOICE] Setting TTS model to: {model_val}")
                                    provider_configs = provider_configs.copy()
                                    if "elevenlabs" not in provider_configs:
                                        provider_configs["elevenlabs"] = {}
                                    provider_configs["elevenlabs"]["default_tts_model"] = model_val

                                if agent_voice_settings.get("voice_settings"):
                                    provider_configs = provider_configs.copy()
                                    if "elevenlabs" not in provider_configs:
                                        provider_configs["elevenlabs"] = {}
                                    provider_configs["elevenlabs"]["voice_settings"] = agent_voice_settings["voice_settings"]
                            else:
                                logger.warning(f"[VOICE] Agent {agent_id} has no voice settings in settings.voice")
                    finally:
                        db.close()
                except Exception as e:
                    logger.error(f"Failed to load agent voice settings for agent {agent_id}: {e}", exc_info=True)

            # Vendor-agnostic TTS selection: voice_mode.traditional (agent >
            # ecosystem) decides provider + model; legacy keys are fallbacks.
            tts_provider, tts_model, trad_voice_id = _resolve_traditional_tts(
                settings, agent_settings_dict
            )
            if not voice_id and trad_voice_id:
                voice_id = trad_voice_id
            effective_provider = (tts_provider or "elevenlabs").strip().lower()
            if not tts_model and effective_provider == "elevenlabs":
                eleven_cfg = provider_configs.get("elevenlabs", {}) if isinstance(provider_configs, dict) else {}
                tts_model = (
                    eleven_cfg.get("default_tts_model")
                    or eleven_cfg.get("connection_config", {}).get("default_tts_model")
                )

            # Provider-keyed per-agent voice (see generate_tts / voice_resolution).
            identity = _resolve_provider_keyed_voice(
                voice_config, agent_settings_dict, effective_provider
            )
            if identity.get("voice_id"):
                voice_id = identity["voice_id"]
            if identity.get("model"):
                tts_model = identity["model"]

            if effective_provider == "elevenlabs":
                # NOW check if we have a voice_id (after agent had a chance to provide one)
                if not voice_id:
                    raise RuntimeError("No default voice_id configured for TTS")
                if not _validate_voice_id(voice_id, effective_provider):
                    logger.warning(
                        f"[VOICE] Unexpected voice_id format: '{voice_id}' for provider '{effective_provider}'. "
                        "This may indicate a configuration issue."
                    )
                    # Log warning but don't fail - let the provider validate
                    # This allows for custom/premium voices with non-standard IDs
            # Non-ElevenLabs providers (e.g. Deepgram Aura) encode the voice in
            # the model id; no separate voice_id is required.

            auth_token = self._create_sidecar_jwt()
            # Stream TTS chunks immediately for lower latency.
            # The sidecar returns MP3 chunks which are self-framing and can be played
            # incrementally. This reduces time-to-first-audio significantly.
            # Note: If static/artifacts occur, the caller (voice_websocket.py) can
            # implement buffering at that layer if needed for specific playback scenarios.
            chunk_count = 0
            async for chunk in self._sidecar.tts_stream(
                text,
                voice_id,
                language,
                self.ecosystem_id,
                auth_token=auth_token,
                provider=tts_provider,
                model=tts_model,
            ):
                if chunk:
                    chunk_count += 1
                    yield chunk

            if chunk_count == 0:
                # No audio data - this might indicate an error
                raise RuntimeError("TTS generation returned no audio data. Check voice configuration.")

            logger.debug(f"[VOICE] TTS streamed {chunk_count} chunks for text length {len(text)}")
                    
        except Exception as e:
            error_str = str(e).lower()
            # If the sidecar/provider dies mid-stream, treat as configuration/provider error (not a 500)
            # so callers can show actionable guidance.
            if "incomplete chunked read" in error_str or "peer closed connection" in error_str:
                logger.error("Voice TTS streaming error - interrupted stream: %s", e)
                raise RuntimeError(
                    "TTS generation failed due to voice configuration or provider error. "
                    "If you recently changed voices, verify the configured voice_id is valid."
                )
            # Check for voice_not_found errors from ElevenLabs
            if 'voice_not_found' in error_str or ('404' in error_str and 'voice' in error_str):
                logger.error(f"Voice TTS streaming error - voice not found: {e}")
                raise RuntimeError(f"TTS voice not found. The configured voice '{voice_id}' does not exist. Please update the voice settings.")
            # Check for other HTTP errors
            if 'httpx' in error_str or 'httpstatuserror' in error_str or '404' in error_str:
                logger.error(f"Voice TTS streaming error - HTTP error: {e}")
                raise RuntimeError("TTS generation failed: Voice API error. Please check voice configuration.")
            logger.error(f"Voice TTS streaming error: {e}")
            raise RuntimeError(f"TTS generation failed: {str(e)}")
    
    async def generate_tts(self, text: str, voice_id: Optional[str] = None, 
                         language: Optional[str] = None, agent_id: Optional[int] = None) -> Dict[str, Any]:
        """
        Generate complete TTS audio using agent-specific or ecosystem configuration.
        
        Args:
            text: Text to convert to speech
            voice_id: Optional voice ID override
            language: Optional language hint
            agent_id: Optional agent ID for agent-specific voice settings
            
        Returns:
            Dict with audio data and metadata
        """
        try:
            await self._ensure_initialized()
            
            # Get voice configuration from ecosystem settings
            settings = self.config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            voice_config = settings.get("voice_config", {})
            provider_configs = settings.get("provider_configs", {})
            
            # Use configured voice or override, with fallback to provider config
            if not voice_id:
                voice_id = voice_config.get("default_voice_id")
                if not voice_id:
                    eleven_cfg = provider_configs.get("elevenlabs", {}) if isinstance(provider_configs, dict) else {}
                    # Try connection_config first (where it's actually stored in YAML)
                    voice_id = eleven_cfg.get("connection_config", {}).get("default_voice_id")
                    if not voice_id:
                        # Fallback to top-level (for manual config)
                        voice_id = eleven_cfg.get("default_voice_id")
            
            # Apply agent-specific voice settings if agent_id provided (BEFORE error checking)
            agent_settings_dict = None
            if agent_id:
                try:
                    from modules.models import Agent
                    from modules.database import SessionLocal

                    db = SessionLocal()
                    try:
                        agent = db.query(Agent).filter(Agent.id == agent_id).first()
                        logger.info(f"[VOICE] Loading voice settings for agent_id={agent_id}, agent found: {agent is not None}")
                        if agent:
                            logger.info(f"[VOICE] Agent settings type: {type(agent.settings)}, value: {agent.settings}")

                        if agent and agent.settings and isinstance(agent.settings, dict):
                            agent_settings_dict = agent.settings
                            agent_voice_settings = agent.settings.get("voice", {})
                            logger.info(f"[VOICE] Agent voice settings: {agent_voice_settings}")

                            if agent_voice_settings:
                                # Override with agent-specific settings
                                if agent_voice_settings.get("voice_id"):
                                    old_voice = voice_id
                                    voice_id = agent_voice_settings["voice_id"]
                                    logger.info(f"[VOICE] Overriding voice_id from '{old_voice}' to '{voice_id}'")

                                # Note: agent settings use "model", not "model_id"
                                if agent_voice_settings.get("model") or agent_voice_settings.get("model_id"):
                                    model_val = agent_voice_settings.get("model") or agent_voice_settings.get("model_id")
                                    logger.info(f"[VOICE] Setting TTS model to: {model_val}")
                                    provider_configs = provider_configs.copy()
                                    if "elevenlabs" not in provider_configs:
                                        provider_configs["elevenlabs"] = {}
                                    provider_configs["elevenlabs"]["default_tts_model"] = model_val

                                if agent_voice_settings.get("voice_settings"):
                                    provider_configs = provider_configs.copy()
                                    if "elevenlabs" not in provider_configs:
                                        provider_configs["elevenlabs"] = {}
                                    provider_configs["elevenlabs"]["voice_settings"] = agent_voice_settings["voice_settings"]
                            else:
                                logger.warning(f"[VOICE] Agent {agent_id} has no voice settings in settings.voice")
                    finally:
                        db.close()
                except Exception as e:
                    logger.error(f"Failed to load agent voice settings for agent {agent_id}: {e}", exc_info=True)

            # Vendor-agnostic TTS selection (same contract as the streaming path).
            tts_provider, tts_model, trad_voice_id = _resolve_traditional_tts(
                settings, agent_settings_dict
            )
            if not voice_id and trad_voice_id:
                voice_id = trad_voice_id
            effective_provider = (tts_provider or "elevenlabs").strip().lower()
            if not tts_model and effective_provider == "elevenlabs":
                eleven_cfg = provider_configs.get("elevenlabs", {}) if isinstance(provider_configs, dict) else {}
                tts_model = (
                    eleven_cfg.get("default_tts_model")
                    or eleven_cfg.get("connection_config", {}).get("default_tts_model")
                )

            # Provider-keyed per-agent voice: an agent's own voice for the ACTIVE
            # provider (settings.voice.providers[<provider>]) wins. This is what
            # gives each agent a distinct local (Piper) voice the way per-agent
            # ElevenLabs voice_ids work on the cloud path. Legacy flat agents
            # resolve unchanged (see modules/agents/voice_resolution.py).
            identity = _resolve_provider_keyed_voice(
                voice_config, agent_settings_dict, effective_provider
            )
            if identity.get("voice_id"):
                voice_id = identity["voice_id"]
            if identity.get("model"):
                tts_model = identity["model"]

            # Local OpenAI-compatible TTS (LocalAI Piper): model/voice/base_url.
            # The model (the Piper voice) is resolved per-agent above; base_url is
            # ecosystem-level (set by the local-models overlay).
            local_base_url = None
            local_voice = None
            if effective_provider == "openai_compatible":
                if not tts_model:
                    tts_model = voice_config.get("tts_model")
                local_base_url = voice_config.get("base_url")
                local_voice = identity.get("voice") or voice_config.get("voice")

            if effective_provider == "elevenlabs" and not voice_id:
                # NOW check if we have a voice_id (after agent had a chance to provide one)
                raise RuntimeError("No default voice_id configured for TTS")

            auth_token = self._create_sidecar_jwt()
            # Non-streaming TTS via sidecar
            audio_data = await self._sidecar.tts(
                text,
                voice_id,
                language,
                self.ecosystem_id,
                auth_token=auth_token,
                provider=tts_provider,
                model=tts_model,
                base_url=local_base_url,
                voice=local_voice,
            )
            return {
                "success": True,
                "audio_data": audio_data,
                "metadata": {"provider": "voice_sidecar", "ecosystem_id": self.ecosystem_id}
            }
            
        except Exception as e:
            logger.error(f"Voice TTS generation error: {e}")
            return {
                "success": False,
                "error_message": str(e)
            }
    
    async def get_voice_settings(self) -> Dict[str, Any]:
        """Get voice settings for the ecosystem."""
        try:
            settings = self.config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            voice_config = settings.get("voice_config", {})
            provider_configs = settings.get("provider_configs", {})
            
            # Get ElevenLabs configuration
            elevenlabs_config = provider_configs.get("elevenlabs", {})
            
            return {
                "enabled": voice_config.get("enabled", True),
                "default_voice_id": elevenlabs_config.get("default_voice_id", "Rachel"),
                "default_tts_model": elevenlabs_config.get("default_tts_model", "eleven_multilingual_v2"),
                "default_stt_model": elevenlabs_config.get("default_stt_model", "scribe_v1"),
                "provider_enabled": elevenlabs_config.get("is_enabled", False),
                "sample_rate": 16000,
                "format": "pcm_s16le"
            }
            
        except Exception as e:
            logger.error(f"Error getting voice settings: {e}")
            return {
                "enabled": False,
                "error": str(e)
            }
    
    async def close(self):
        """Clean up voice service resources."""
        try:
            if self._sidecar:
                await self._sidecar.close()
            
            self._initialized = False
            logger.info(f"Voice service closed for ecosystem {self.ecosystem_id}")
            
        except Exception as e:
            logger.warning(f"Error closing voice service: {e}")
    
    def _create_sidecar_jwt(self) -> str:
        """
        Create a short-lived JWT conveying ecosystem and scopes for the sidecar.

        SECURITY: Uses _require_voice_secret() which fails loudly in production
        if VOICE_SIDECAR_JWT_SECRET is not set.
        """
        try:
            import time
            import jwt

            secret = _require_voice_secret()

            payload = {
                "ecosystem_id": self.ecosystem_id,
                "scopes": ["tts", "stt"],
                "exp": int(time.time()) + 60,
                "iat": int(time.time()),
            }
            token = jwt.encode(payload, secret, algorithm="HS256")
            if isinstance(token, bytes):
                token = token.decode("utf-8")
            return token
        except RuntimeError:
            # Re-raise security errors
            raise
        except Exception as e:
            logger.error(f"Failed to create sidecar JWT: {e}")
            raise VoiceError(
                error_type=VoiceErrorType.CONFIGURATION,
                message=f"Failed to create voice authentication token: {e}",
                operation="create_jwt",
            ) from e
    
    async def __aenter__(self):
        """Async context manager entry."""
        await self._ensure_initialized()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit."""
        await self.close()


# Factory function for creating voice services
async def get_voice_service(ecosystem_id: int) -> VoiceService:
    """Get voice service instance for ecosystem."""
    service = VoiceService(ecosystem_id)
    await service._ensure_initialized()
    return service
