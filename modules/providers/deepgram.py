"""
Deepgram Provider Implementation
Handles Speech-to-Text (STT) model discovery/capabilities for UI and settings.

Note: Real-time transcription is performed in the voice sidecar. This client is
used for listing models and exposing capabilities in the provider registry/UI.
"""

import logging
import requests
from typing import List, Dict, Any
from .base import BaseLLMClient

logger = logging.getLogger(__name__)


class Client(BaseLLMClient):
    """Deepgram provider client for STT capabilities."""

    def __init__(self, api_key: str, base_url: str = "https://api.deepgram.com/v1", timeout: int = 30, **kwargs: Any):
        super().__init__()
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.custom_config = kwargs
        self._headers = {
            "Authorization": f"Token {self.api_key}",
            "Accept": "application/json",
        }

    def list_models(self) -> List[Dict[str, Any]]:
        """
        List available Deepgram STT models with dynamic capability detection.
        Falls back to a curated list if the API is unavailable.
        """
        try:
            logger.info("[DEEPGRAM] list_models starting | base_url=%s, has_project_id=%s", self.base_url, bool(self.custom_config.get("project_id") if isinstance(self.custom_config, dict) else False))
            models: List[Dict[str, Any]] = []

            # Prefer project-scoped models; fallback to public if available, else curated list
            # Deepgram documented endpoints commonly used:
            #  - GET /v1/projects/{project_id}/models (requires project id)
            #  - GET /v1/models (public listing; may be restricted)
            project_id = self.custom_config.get("project_id") if isinstance(self.custom_config, dict) else None
            endpoints = []
            if project_id:
                endpoints.append((f"{self.base_url}/projects/{project_id}/models", True))
            endpoints.append((f"{self.base_url}/models", False))

            last_error = None
            for url, is_project in endpoints:
                try:
                    logger.info("[DEEPGRAM] GET %s", url)
                    resp = requests.get(url, headers=self._headers, timeout=self.timeout)
                    if not resp.ok:
                        last_error = f"{resp.status_code}: {resp.text[:200]}"
                        logger.warning("[DEEPGRAM] Non-OK response: %s", last_error)
                        continue
                    data = resp.json()
                    logger.info("[DEEPGRAM] Response keys: %s", list(data.keys()) if isinstance(data, dict) else type(data))
                    items = data.get("models") if isinstance(data, dict) else data
                    for item in (items or []):
                        model_id = item.get("name") or item.get("id") or item.get("model")
                        if not model_id:
                            continue
                        models.append(self._standardize_model_info({
                            "name": model_id,
                            "display_name": item.get("display_name", model_id),
                            "description": item.get("description", "Deepgram STT model"),
                            "capabilities": ["speech_to_text", "audio_transcription", "streaming", "real_time"],
                            "provider": "deepgram",
                            "metadata": {"model_id": model_id, "source": "project" if is_project else "public"}
                        }))
                    if models:
                        break
                except Exception as e:
                    last_error = str(e)
                    logger.error("[DEEPGRAM] Exception listing models: %s", e)
                    continue
            if not models and last_error:
                logger.info("Deepgram models unavailable; using fallback. Reason: %s", last_error)

            if not models:
                models = self._get_fallback_models()

            logger.info("[DEEPGRAM] Returning %d models (fallback=%s)", len(models), not bool(models))
            return models
        except Exception as e:
            logger.error("Deepgram.list_models error: %s", e)
            return self._get_fallback_models()

    def _get_fallback_models(self) -> List[Dict[str, Any]]:
        """Return a conservative set of commonly used Deepgram models."""
        fallback = [
            {
                "name": "nova-2",
                "display_name": "Nova-2 (English)",
                "description": "Low-latency, high-quality real-time English STT",
                "capabilities": ["speech_to_text", "audio_transcription", "streaming", "real_time"],
                "provider": "deepgram",
                "metadata": {"model_id": "nova-2", "languages": ["en"]},
            },
            {
                "name": "nova-2-general",
                "display_name": "Nova-2 General (Multilingual)",
                "description": "Multilingual real-time STT",
                "capabilities": ["speech_to_text", "audio_transcription", "streaming", "real_time"],
                "provider": "deepgram",
                "metadata": {"model_id": "nova-2-general", "languages": ["multi"]},
            },
        ]
        return [self._standardize_model_info(m) for m in fallback]

    # --- Required abstract methods (not applicable for Deepgram; provided as stubs) ---
    def get_model_metadata(self, model_name: str) -> Dict[str, Any]:
        """Return minimal metadata for compatibility; Deepgram is STT-only here."""
        return {
            "name": model_name,
            "display_name": model_name,
            "provider": "deepgram",
            "capabilities": ["speech_to_text"],
            "metadata": {"source": "stub"},
        }

    def chat(self, messages: List[Dict[str, str]]) -> str:
        raise NotImplementedError("Deepgram client does not support text chat")

    def embeddings(self, text: str) -> List[float]:
        raise NotImplementedError("Deepgram client does not provide embeddings")

    def get_voices(self) -> List[Dict[str, Any]]:
        """
        Get available TTS voices from Deepgram Aura.
        
        Deepgram provides Aura TTS models with different voices. There is no API
        to list voices dynamically, so this returns the static list of available
        Aura voices for UI selection.
        
        Returns:
            List of voice information dictionaries with voice_id, name, description, and category.
        """
        return [
            {
                "voice_id": "aura-asteria-en",
                "name": "Asteria",
                "description": "Natural, conversational English voice with neutral tone",
                "category": "aura",
                "language": "en",
                "preview_url": None,
                "free_users_allowed": False,
            },
            {
                "voice_id": "aura-luna-en",
                "name": "Luna",
                "description": "Warm, friendly English voice ideal for customer service",
                "category": "aura",
                "language": "en",
                "preview_url": None,
                "free_users_allowed": False,
            },
            {
                "voice_id": "aura-stella-en",
                "name": "Stella",
                "description": "Clear, professional English voice for business applications",
                "category": "aura",
                "language": "en",
                "preview_url": None,
                "free_users_allowed": False,
            },
            {
                "voice_id": "aura-athena-en",
                "name": "Athena",
                "description": "Confident, authoritative English voice",
                "category": "aura",
                "language": "en",
                "preview_url": None,
                "free_users_allowed": False,
            },
            {
                "voice_id": "aura-hera-en",
                "name": "Hera",
                "description": "Mature, sophisticated English voice",
                "category": "aura",
                "language": "en",
                "preview_url": None,
                "free_users_allowed": False,
            },
            {
                "voice_id": "aura-orion-en",
                "name": "Orion",
                "description": "Deep, male English voice with gravitas",
                "category": "aura",
                "language": "en",
                "preview_url": None,
                "free_users_allowed": False,
            },
            {
                "voice_id": "aura-arcas-en",
                "name": "Arcas",
                "description": "Friendly, approachable male English voice",
                "category": "aura",
                "language": "en",
                "preview_url": None,
                "free_users_allowed": False,
            },
            {
                "voice_id": "aura-perseus-en",
                "name": "Perseus",
                "description": "Strong, clear male English voice",
                "category": "aura",
                "language": "en",
                "preview_url": None,
                "free_users_allowed": False,
            },
            {
                "voice_id": "aura-angus-en",
                "name": "Angus",
                "description": "Mature, professional male English voice",
                "category": "aura",
                "language": "en",
                "preview_url": None,
                "free_users_allowed": False,
            },
            {
                "voice_id": "aura-orpheus-en",
                "name": "Orpheus",
                "description": "Expressive, dynamic male English voice",
                "category": "aura",
                "language": "en",
                "preview_url": None,
                "free_users_allowed": False,
            },
            {
                "voice_id": "aura-helios-en",
                "name": "Helios",
                "description": "Energetic, enthusiastic male English voice",
                "category": "aura",
                "language": "en",
                "preview_url": None,
                "free_users_allowed": False,
            },
            {
                "voice_id": "aura-zeus-en",
                "name": "Zeus",
                "description": "Commanding, powerful male English voice",
                "category": "aura",
                "language": "en",
                "preview_url": None,
                "free_users_allowed": False,
            },
        ]

    def to_langchain_model(self, **kwargs):  # type: ignore[override]
        raise NotImplementedError("Deepgram client is not a chat model")


