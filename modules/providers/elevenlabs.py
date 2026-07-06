"""
ElevenLabs Provider Implementation
Handles Text-to-Speech (TTS) and Speech-to-Text (STT) capabilities
"""

import logging
import requests
from typing import List, Dict, Any, Optional
from .base import BaseLLMClient
from modules.providers.external_service_rate_limiter import (
    ServiceRateLimitScope,
    acquire_service_slot,
    release_service_slot,
    record_service_error,
)

logger = logging.getLogger(__name__)

class Client(BaseLLMClient):
    """
    ElevenLabs provider client for TTS and STT capabilities.
    """
    
    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.elevenlabs.io/v1",
        timeout: int = 30,
        **kwargs: Any
    ):
        super().__init__()
        self.api_key = api_key
        self.base_url = base_url.rstrip('/')
        self.timeout = timeout
        self.custom_config = kwargs
        self.ecosystem_id: Optional[int] = kwargs.get("ecosystem_id")

        # Set up headers
        self._headers = {
            "xi-api-key": self.api_key,
            "Content-Type": "application/json"
        }

    def _get_rate_limit_scope(self) -> ServiceRateLimitScope:
        """Get rate limit scope for this provider instance."""
        api_key_hash = ServiceRateLimitScope.hash_api_key(self.api_key) if self.api_key else None
        return ServiceRateLimitScope(
            service_type="voice",
            provider="elevenlabs",
            api_key_id=api_key_hash,
            ecosystem_id=self.ecosystem_id,
        )

    def list_models(self) -> List[Dict[str, Any]]:
        """
        List available ElevenLabs models with dynamic capability detection.
        Fetches models from the ElevenLabs API and maps them to capabilities.
        """
        # Check rate limit before making request
        scope = self._get_rate_limit_scope()
        rate_result = acquire_service_slot(scope)
        if not rate_result.allowed:
            logger.warning(f"ElevenLabs rate limited: {rate_result.reason}")
            return self._get_fallback_models()

        try:
            models = []

            # Fetch models from ElevenLabs API
            response = requests.get(
                f"{self.base_url}/models",
                headers=self._headers,
                timeout=self.timeout
            )
            response.raise_for_status()

            models_data = response.json()
            logger.info(f"Fetched {len(models_data)} models from ElevenLabs API")
            
            for model_data in models_data:
                try:
                    model_info = self._process_model_data(model_data)
                    if model_info:
                        models.append(model_info)
                except Exception as e:
                    logger.warning(f"Failed to process model {model_data.get('model_id', 'unknown')}: {e}")
                    continue
            
            # Add fallback models if API fails or returns empty
            if not models:
                logger.warning("No models returned from API, using fallback models")
                models = self._get_fallback_models()
            
            logger.info(f"Successfully processed {len(models)} ElevenLabs models")
            return models
            
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to fetch models from ElevenLabs API: {e}")
            # Record rate limit errors for cooldown
            if hasattr(e, 'response') and e.response is not None and e.response.status_code == 429:
                record_service_error(scope, str(e))
            logger.info("Using fallback models")
            return self._get_fallback_models()
        except Exception as e:
            logger.error(f"Unexpected error in list_models: {e}")
            return self._get_fallback_models()
        finally:
            release_service_slot(scope)

    def _process_model_data(self, model_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Process a single model from ElevenLabs API response.
        """
        model_id = model_data.get('model_id', '')
        if not model_id:
            return None
        
        # Extract capabilities based on model features from actual ElevenLabs API
        capabilities = self._extract_capabilities(model_data)
        
        # Extract supported voices if available
        supported_voices = self._extract_supported_voices(model_data)
        
        # Create model info
        model_info = {
            "name": model_id,
            "display_name": model_data.get('name', model_id),
            "description": model_data.get('description', ''),
            "capabilities": capabilities,
            "provider": "elevenlabs",
            "metadata": {
                "model_id": model_id,
                "can_do_text_to_speech": model_data.get('can_do_text_to_speech', False),
                "can_do_voice_conversion": model_data.get('can_do_voice_conversion', False),
                "can_use_style": model_data.get('can_use_style', False),
                "can_use_emotion": model_data.get('can_use_emotion', False),
                "serves_optimized_streaming": model_data.get('serves_optimized_streaming', False),
                "max_characters_request_subscription": model_data.get('max_characters_request_subscription', 0),
                "max_characters_request_free": model_data.get('max_characters_request_free', 0),
                "languages_detected": model_data.get('languages_detected', []),
                "languages_native": model_data.get('languages_native', []),
                "supported_voices": supported_voices
            }
        }
        
        return self._standardize_model_info(model_info)

    def _extract_capabilities(self, model_data: Dict[str, Any]) -> List[str]:
        """
        Extract capabilities from model data based on actual ElevenLabs API response.
        """
        capabilities = []
        
        # Map ElevenLabs API fields to our capabilities
        if model_data.get('can_do_text_to_speech', False):
            capabilities.extend(['text_to_speech', 'audio_generation'])
        
        # Note: ElevenLabs doesn't have STT models in their models endpoint
        # STT is handled through their speech-to-text API endpoint separately
        # For now, we'll add it as a capability for models that support it
        if model_data.get('can_do_voice_conversion', False):
            capabilities.extend(['speech_to_text', 'audio_transcription'])
        
        # Add streaming capability if supported
        if model_data.get('serves_optimized_streaming', False):
            capabilities.append('streaming')
        
        # Add voice cloning capability if supported (voice conversion)
        if model_data.get('can_do_voice_conversion', False):
            capabilities.append('voice_cloning')
        
        # Add style/emotion capabilities if supported
        if model_data.get('can_use_style', False):
            capabilities.append('style_control')
        if model_data.get('can_use_emotion', False):
            capabilities.append('emotion_control')
        
        # Add multilingual capability if multiple languages supported
        languages_detected = model_data.get('languages_detected', [])
        languages_native = model_data.get('languages_native', [])
        total_languages = len(set(languages_detected + languages_native))
        if total_languages > 1:
            capabilities.append('multilingual')
        
        return list(set(capabilities))  # Remove duplicates

    def _extract_supported_voices(self, model_data: Dict[str, Any]) -> List[str]:
        """
        Extract supported voices for the model.
        NOTE: Voice availability is provider-account-specific and must be discovered dynamically.
        We intentionally do not hardcode voice names here.
        """
        return []

    def _get_fallback_models(self) -> List[Dict[str, Any]]:
        """
        Return fallback models when API is unavailable.
        """
        return [
            {
                "name": "eleven_multilingual_v2",
                "display_name": "Eleven Multilingual v2",
                "description": "High-quality multilingual text-to-speech model",
                "capabilities": ["text_to_speech", "audio_generation", "multilingual", "streaming"],
                "provider": "elevenlabs",
                "metadata": {
                    "model_id": "eleven_multilingual_v2",
                    "can_do_text_to_speech": True,
                    "can_do_voice_conversion": True,
                    "can_use_style": True,
                    "can_use_emotion": True,
                    "serves_optimized_streaming": True,
                    "languages_detected": ["en", "es", "fr", "de", "it", "pt", "pl", "tr", "ru", "nl", "cs", "ar", "zh", "ja", "hu", "ko"],
                    "languages_native": ["en"],
                    "supported_voices": [
                        'default', 'rachel', 'drew', 'clyde', 'paul', 'domi', 'dave', 'fin',
                        'sarah', 'antoni', 'thomas', 'charlie', 'emily', 'eli', 'maya',
                        'cody', 'stella', 'callum', 'michael', 'james', 'joseph', 'jeremy',
                        'ethan', 'gigi', 'freya', 'grace', 'daniel', 'lily', 'serena',
                        'adam', 'nicole', 'jessie', 'ryan', 'sam', 'glinda', 'giovanni', 'mimi'
                    ]
                }
            },
            {
                "name": "eleven_turbo_v2",
                "display_name": "Eleven Turbo v2",
                "description": "Fast, low-latency text-to-speech model",
                "capabilities": ["text_to_speech", "audio_generation", "streaming"],
                "provider": "elevenlabs",
                "metadata": {
                    "model_id": "eleven_turbo_v2",
                    "can_do_text_to_speech": True,
                    "can_do_voice_conversion": False,
                    "can_use_style": False,
                    "can_use_emotion": False,
                    "serves_optimized_streaming": True,
                    "languages_detected": ["en"],
                    "languages_native": ["en"],
                    "supported_voices": [
                        'default', 'rachel', 'drew', 'clyde', 'paul', 'domi', 'dave', 'fin',
                        'sarah', 'antoni', 'thomas', 'charlie', 'emily', 'eli', 'maya',
                        'cody', 'stella', 'callum', 'michael', 'james', 'joseph', 'jeremy',
                        'ethan', 'gigi', 'freya', 'grace', 'daniel', 'lily', 'serena',
                        'adam', 'nicole', 'jessie', 'ryan', 'sam', 'glinda', 'giovanni', 'mimi'
                    ]
                }
            },
            {
                "name": "eleven_turbo_v2_5",
                "display_name": "Eleven Turbo v2.5",
                "description": "Latest fast, low-latency text-to-speech model",
                "capabilities": ["text_to_speech", "audio_generation", "streaming"],
                "provider": "elevenlabs",
                "metadata": {
                    "model_id": "eleven_turbo_v2_5",
                    "can_do_text_to_speech": True,
                    "can_do_voice_conversion": False,
                    "can_use_style": False,
                    "can_use_emotion": False,
                    "serves_optimized_streaming": True,
                    "languages_detected": ["en"],
                    "languages_native": ["en"],
                    "supported_voices": [
                        'default', 'rachel', 'drew', 'clyde', 'paul', 'domi', 'dave', 'fin',
                        'sarah', 'antoni', 'thomas', 'charlie', 'emily', 'eli', 'maya',
                        'cody', 'stella', 'callum', 'michael', 'james', 'joseph', 'jeremy',
                        'ethan', 'gigi', 'freya', 'grace', 'daniel', 'lily', 'serena',
                        'adam', 'nicole', 'jessie', 'ryan', 'sam', 'glinda', 'giovanni', 'mimi'
                    ]
                }
            },
            {
                "name": "eleven_multilingual_v1",
                "display_name": "Eleven Multilingual v1",
                "description": "Multilingual text-to-speech model (legacy)",
                "capabilities": ["text_to_speech", "audio_generation", "multilingual"],
                "provider": "elevenlabs",
                "metadata": {
                    "model_id": "eleven_multilingual_v1",
                    "can_do_text_to_speech": True,
                    "can_do_voice_conversion": True,
                    "can_use_style": True,
                    "can_use_emotion": True,
                    "serves_optimized_streaming": False,
                    "languages_detected": ["en", "es", "fr", "de", "it", "pt", "pl", "tr", "ru", "nl", "cs", "ar", "zh", "ja", "hu", "ko"],
                    "languages_native": ["en"],
                    "supported_voices": [
                        'default', 'rachel', 'drew', 'clyde', 'paul', 'domi', 'dave', 'fin',
                        'sarah', 'antoni', 'thomas', 'charlie', 'emily', 'eli', 'maya',
                        'cody', 'stella', 'callum', 'michael', 'james', 'joseph', 'jeremy',
                        'ethan', 'gigi', 'freya', 'grace', 'daniel', 'lily', 'serena',
                        'adam', 'nicole', 'jessie', 'ryan', 'sam', 'glinda', 'giovanni', 'mimi'
                    ]
                }
            },
            {
                "name": "eleven_monolingual_v1",
                "display_name": "Eleven Monolingual v1",
                "description": "English-only text-to-speech model (legacy)",
                "capabilities": ["text_to_speech", "audio_generation"],
                "provider": "elevenlabs",
                "metadata": {
                    "model_id": "eleven_monolingual_v1",
                    "can_do_text_to_speech": True,
                    "can_do_voice_conversion": True,
                    "can_use_style": True,
                    "can_use_emotion": True,
                    "serves_optimized_streaming": False,
                    "languages_detected": ["en"],
                    "languages_native": ["en"],
                    "supported_voices": [
                        'default', 'rachel', 'drew', 'clyde', 'paul', 'domi', 'dave', 'fin',
                        'sarah', 'antoni', 'thomas', 'charlie', 'emily', 'eli', 'maya',
                        'cody', 'stella', 'callum', 'michael', 'james', 'joseph', 'jeremy',
                        'ethan', 'gigi', 'freya', 'grace', 'daniel', 'lily', 'serena',
                        'adam', 'nicole', 'jessie', 'ryan', 'sam', 'glinda', 'giovanni', 'mimi'
                    ]
                }
            },
            {
                "name": "eleven_stt_v1",
                "display_name": "Eleven Speech-to-Text v1",
                "description": "ElevenLabs speech-to-text model for audio transcription",
                "capabilities": ["speech_to_text", "audio_transcription"],
                "provider": "elevenlabs",
                "metadata": {
                    "model_id": "eleven_stt_v1",
                    "can_do_text_to_speech": False,
                    "can_do_voice_conversion": False,
                    "can_use_style": False,
                    "can_use_emotion": False,
                    "serves_optimized_streaming": True,
                    "languages_detected": ["en", "es", "fr", "de", "it", "pt", "pl", "tr", "ru", "nl", "cs", "ar", "zh", "ja", "hu", "ko"],
                    "languages_native": ["en"],
                    "supported_voices": []
                }
            }
        ]

    def get_voices(self) -> List[Dict[str, Any]]:
        """
        Get available voices from ElevenLabs API.
        """
        # Check rate limit before making request
        scope = self._get_rate_limit_scope()
        rate_result = acquire_service_slot(scope)
        if not rate_result.allowed:
            logger.warning(f"ElevenLabs rate limited: {rate_result.reason}")
            raise RuntimeError(f"Rate limited: {rate_result.reason}")

        try:
            response = requests.get(
                f"{self.base_url}/voices",
                headers=self._headers,
                timeout=self.timeout
            )
            response.raise_for_status()
            
            voices_data = response.json()
            voices = []
            
            for voice_data in voices_data.get('voices', []):
                voice_info = {
                    "voice_id": voice_data.get('voice_id', ''),
                    "name": voice_data.get('name', ''),
                    "category": voice_data.get('category', ''),
                    "description": voice_data.get('description', ''),
                    "labels": voice_data.get('labels', {}),
                    "preview_url": voice_data.get('preview_url', ''),
                    "available_for_tiers": voice_data.get('available_for_tiers', []),
                    "settings": voice_data.get('settings', {}),
                    "sharing": voice_data.get('sharing', {}),
                    "high_quality_base_model_ids": voice_data.get('high_quality_base_model_ids', []),
                    "safety_control": voice_data.get('safety_control', {}),
                    "voice_verification": voice_data.get('voice_verification', {}),
                    "permission_on_voice": voice_data.get('permission_on_voice', ''),
                    "name_locked": voice_data.get('name_locked', False),
                    "labels_locked": voice_data.get('labels_locked', False),
                    "free_users_allowed": voice_data.get('free_users_allowed', False),
                    "live_moderation_enabled": voice_data.get('live_moderation_enabled', False),
                    "rate_limit_requests_per_minute": voice_data.get('rate_limit_requests_per_minute', 0),
                    "notice_period": voice_data.get('notice_period', 0),
                    "sharing_notifications_disabled": voice_data.get('sharing_notifications_disabled', False)
                }
                voices.append(voice_info)
            
            logger.info(f"Fetched {len(voices)} voices from ElevenLabs API")
            return voices
            
        except requests.exceptions.RequestException as e:
            # Do not silently swallow provider errors; callers should surface actionable info in UI.
            status_code = getattr(getattr(e, "response", None), "status_code", None)
            body_text = ""
            try:
                if getattr(e, "response", None) is not None:
                    body_text = e.response.text or ""
            except Exception:
                body_text = ""
            logger.error("Failed to fetch voices from ElevenLabs API: %s", e)
            # Record rate limit errors for cooldown
            if status_code == 429:
                record_service_error(scope, str(e))
            msg = f"Failed to fetch voices from ElevenLabs API"
            if status_code:
                msg += f" (status {status_code})"
            if body_text:
                msg += f": {body_text}"
            raise RuntimeError(msg)
        except Exception as e:
            logger.error("Unexpected error in get_voices: %s", e)
            raise RuntimeError(f"Unexpected error fetching voices from ElevenLabs API: {e}")
        finally:
            release_service_slot(scope)

    def get_user_info(self) -> Dict[str, Any]:
        """
        Get user information and capabilities from ElevenLabs API.
        """
        # Check rate limit before making request
        scope = self._get_rate_limit_scope()
        rate_result = acquire_service_slot(scope)
        if not rate_result.allowed:
            logger.warning(f"ElevenLabs rate limited: {rate_result.reason}")
            return {}

        try:
            response = requests.get(
                f"{self.base_url}/user",
                headers=self._headers,
                timeout=self.timeout
            )
            response.raise_for_status()

            user_data = response.json()
            logger.info("Fetched user info from ElevenLabs API")
            return user_data

        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to fetch user info from ElevenLabs API: {e}")
            # Record rate limit errors for cooldown
            if hasattr(e, 'response') and e.response is not None and e.response.status_code == 429:
                record_service_error(scope, str(e))
            return {}
        except Exception as e:
            logger.error(f"Unexpected error in get_user_info: {e}")
            return {}
        finally:
            release_service_slot(scope)

    def test_connection(self) -> Dict[str, Any]:
        """
        Test connection to ElevenLabs API.
        """
        try:
            # Try to fetch user info as a connection test
            user_info = self.get_user_info()
            
            if user_info:
                return {
                    "success": True,
                    "message": "Successfully connected to ElevenLabs API",
                    "user_info": user_info
                }
            else:
                return {
                    "success": False,
                    "message": "Failed to connect to ElevenLabs API"
                }
                
        except Exception as e:
            logger.error(f"Connection test failed: {e}")
            return {
                "success": False,
                "message": f"Connection test failed: {str(e)}"
            }

    # Required abstract methods from BaseLLMClient
    
    def chat(self, messages: List[Dict[str, str]], **kwargs) -> str:
        """
        ElevenLabs is not a chat provider - this method is not applicable.
        """
        raise NotImplementedError("ElevenLabs is a voice provider, not a chat provider. Use transcribe_audio() or generate_tts() methods instead.")
    
    def embeddings(self, text: str) -> List[float]:
        """
        ElevenLabs does not provide embeddings - this method is not applicable.
        """
        raise NotImplementedError("ElevenLabs does not provide embeddings. Use a text embedding provider instead.")
    
    def get_model_metadata(self, model: str) -> Dict[str, Any]:
        """
        Get metadata for a specific ElevenLabs model.
        """
        try:
            models = self.list_models()
            for model_info in models:
                if model_info.get("name") == model:
                    return model_info.get("metadata", {})
            return {}
        except Exception as e:
            logger.error(f"Failed to get model metadata for {model}: {e}")
            return {}
    
    def to_langchain_model(self, **kwargs):
        """
        ElevenLabs is not a LangChain-compatible LLM provider.
        """
        raise NotImplementedError("ElevenLabs is a voice provider and cannot be converted to a LangChain model.")



