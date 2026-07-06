"""
Whisper Provider Implementation
Handles local Speech-to-Text (STT) using OpenAI's Whisper models via faster-whisper.

This provider is designed for local development and offline transcription.
Uses the faster-whisper library (CTranslate2) for efficient inference.

Models are automatically downloaded to the Hugging Face cache on first use.
Default cache location: ~/.cache/huggingface/hub/
"""

import logging
from typing import List, Dict, Any, Optional
from .base import BaseLLMClient

logger = logging.getLogger(__name__)


class Client(BaseLLMClient):
    """Whisper provider client for local STT capabilities."""

    def __init__(
        self, 
        api_key: str = "",  # Not used, but required by interface
        base_url: str = "", 
        timeout: int = 300,  # Longer timeout for model downloads
        **kwargs: Any
    ):
        super().__init__()
        self.timeout = timeout
        self.custom_config = kwargs
        
        # Whisper-specific config
        self.device = kwargs.get("device", "auto")  # "cpu", "cuda", or "auto"
        self.compute_type = kwargs.get("compute_type", "int8")  # int8, float16, float32
        self.download_root = kwargs.get("download_root", None)  # Optional custom cache location
        
        logger.info(
            "[WHISPER] Initialized | device=%s, compute_type=%s", 
            self.device, 
            self.compute_type
        )

    def list_models(self) -> List[Dict[str, Any]]:
        """
        List available Whisper models for local STT.
        
        Returns a curated list of Whisper models with resource requirements
        and quality ratings. Models are downloaded on first use.
        
        Returns:
            List of standardized model information dictionaries
        """
        try:
            logger.info("[WHISPER] Listing available models")
            models = self._get_whisper_models()
            logger.info("[WHISPER] Returning %d models", len(models))
            return models
        except Exception as e:
            logger.error("Whisper.list_models error: %s", e)
            return self._get_whisper_models()  # Return fallback on error

    def _get_whisper_models(self) -> List[Dict[str, Any]]:
        """
        Return the standard set of Whisper models with detailed metadata.
        
        Model sizes and requirements based on OpenAI's official Whisper paper
        and faster-whisper benchmarks.
        """
        models = [
            {
                "name": "whisper-tiny",
                "display_name": "Whisper Tiny",
                "description": "Fastest model, ~1GB RAM, 32x realtime. Good for quick transcription and testing.",
                "capabilities": ["speech_to_text", "audio_transcription", "multilingual"],
                "provider": "whisper",
                "metadata": {
                    "model_id": "tiny",
                    "parameters": "39M",
                    "vram_gb": 1,
                    "ram_gb": 1,
                    "speed": "32x realtime",
                    "quality": "fair",
                    "languages": 99,
                    "use_case": "quick_transcription",
                    "recommended_for": "testing",
                },
            },
            {
                "name": "whisper-base",
                "display_name": "Whisper Base",
                "description": "Fast model, ~1GB RAM, 16x realtime. Good balance for development.",
                "capabilities": ["speech_to_text", "audio_transcription", "multilingual"],
                "provider": "whisper",
                "metadata": {
                    "model_id": "base",
                    "parameters": "74M",
                    "vram_gb": 1,
                    "ram_gb": 1,
                    "speed": "16x realtime",
                    "quality": "good",
                    "languages": 99,
                    "use_case": "development",
                    "recommended_for": "local_dev",
                },
            },
            {
                "name": "whisper-small",
                "display_name": "Whisper Small",
                "description": "Balanced model, ~2GB RAM, 6x realtime. Recommended for local development.",
                "capabilities": ["speech_to_text", "audio_transcription", "multilingual", "high_accuracy"],
                "provider": "whisper",
                "metadata": {
                    "model_id": "small",
                    "parameters": "244M",
                    "vram_gb": 2,
                    "ram_gb": 2,
                    "speed": "6x realtime",
                    "quality": "very_good",
                    "languages": 99,
                    "use_case": "local_development",
                    "recommended_for": "local_dev",
                    "recommended": True,
                },
            },
            {
                "name": "whisper-medium",
                "display_name": "Whisper Medium",
                "description": "High-quality model, ~5GB RAM, 2x realtime. Production-ready accuracy.",
                "capabilities": ["speech_to_text", "audio_transcription", "multilingual", "high_accuracy"],
                "provider": "whisper",
                "metadata": {
                    "model_id": "medium",
                    "parameters": "769M",
                    "vram_gb": 5,
                    "ram_gb": 5,
                    "speed": "2x realtime",
                    "quality": "excellent",
                    "languages": 99,
                    "use_case": "production",
                    "recommended_for": "production",
                },
            },
            {
                "name": "whisper-large-v2",
                "display_name": "Whisper Large v2",
                "description": "Best quality model, ~10GB RAM, 1x realtime. Highest accuracy for critical transcription.",
                "capabilities": ["speech_to_text", "audio_transcription", "multilingual", "high_accuracy", "timestamp_word_level"],
                "provider": "whisper",
                "metadata": {
                    "model_id": "large-v2",
                    "parameters": "1550M",
                    "vram_gb": 10,
                    "ram_gb": 10,
                    "speed": "1x realtime",
                    "quality": "best",
                    "languages": 99,
                    "use_case": "high_accuracy",
                    "recommended_for": "accuracy_critical",
                },
            },
            {
                "name": "whisper-large-v3",
                "display_name": "Whisper Large v3",
                "description": "Latest Whisper model, ~10GB RAM, 1x realtime. Improved accuracy and language support.",
                "capabilities": ["speech_to_text", "audio_transcription", "multilingual", "high_accuracy", "timestamp_word_level"],
                "provider": "whisper",
                "metadata": {
                    "model_id": "large-v3",
                    "parameters": "1550M",
                    "vram_gb": 10,
                    "ram_gb": 10,
                    "speed": "1x realtime",
                    "quality": "best",
                    "languages": 99,
                    "use_case": "high_accuracy",
                    "recommended_for": "latest",
                    "latest": True,
                },
            },
            {
                "name": "whisper-large-v3-turbo",
                "display_name": "Whisper Large v3 Turbo",
                "description": "Optimized large model, ~6GB RAM, 8x realtime. Best balance of speed and quality.",
                "capabilities": ["speech_to_text", "audio_transcription", "multilingual", "high_accuracy", "fast_inference"],
                "provider": "whisper",
                "metadata": {
                    "model_id": "large-v3-turbo",
                    "parameters": "809M",
                    "vram_gb": 6,
                    "ram_gb": 6,
                    "speed": "8x realtime",
                    "quality": "excellent",
                    "languages": 99,
                    "use_case": "production_fast",
                    "recommended_for": "production",
                    "latest": True,
                    "turbo": True,
                },
            },
        ]
        
        return [self._standardize_model_info(m) for m in models]

    def get_model_metadata(self, model_name: str) -> Dict[str, Any]:
        """
        Get detailed metadata for a specific Whisper model.
        
        Args:
            model_name: Name of the model (e.g., "whisper-small")
            
        Returns:
            Standardized model metadata dictionary
        """
        # Extract model_id from full name (e.g., "whisper-small" -> "small")
        model_id = model_name.replace("whisper-", "")
        
        # Find the model in our list
        models = self._get_whisper_models()
        for model in models:
            if model["metadata"]["model_id"] == model_id or model["name"] == model_name:
                return self._standardize_model_info(model)
        
        # Return minimal metadata if not found
        return {
            "name": model_name,
            "display_name": model_name,
            "provider": "whisper",
            "capabilities": ["speech_to_text", "audio_transcription"],
            "metadata": {"model_id": model_id, "source": "unknown"},
        }

    def transcribe(
        self,
        audio_file: str,
        model_name: str = "whisper-small",
        language: Optional[str] = None,
        **kwargs: Any
    ) -> Dict[str, Any]:
        """
        Transcribe audio file using Whisper.
        
        Note: This is a convenience method. Actual transcription in production
        should be handled by a dedicated service or background job.
        
        Args:
            audio_file: Path to audio file
            model_name: Whisper model to use
            language: Optional language code (e.g., "en", "es")
            **kwargs: Additional transcription parameters
            
        Returns:
            Transcription result with text and metadata
        """
        try:
            from faster_whisper import WhisperModel
            
            # Extract model_id
            model_id = model_name.replace("whisper-", "")
            
            logger.info(
                "[WHISPER] Transcribing | model=%s, device=%s, compute_type=%s",
                model_id,
                self.device,
                self.compute_type
            )
            
            # Initialize model
            model = WhisperModel(
                model_id,
                device=self.device,
                compute_type=self.compute_type,
                download_root=self.download_root
            )
            
            # Transcribe
            segments, info = model.transcribe(
                audio_file,
                language=language,
                **kwargs
            )
            
            # Collect results
            text_segments = []
            for segment in segments:
                text_segments.append({
                    "start": segment.start,
                    "end": segment.end,
                    "text": segment.text.strip(),
                })
            
            full_text = " ".join([s["text"] for s in text_segments])
            
            return {
                "text": full_text,
                "segments": text_segments,
                "language": info.language,
                "language_probability": info.language_probability,
                "duration": info.duration,
                "model": model_name,
            }
            
        except ImportError:
            raise ImportError(
                "faster-whisper is required for Whisper transcription. "
                "Install with: pip install faster-whisper"
            )
        except Exception as e:
            logger.error("[WHISPER] Transcription error: %s", e)
            raise

    # --- Required abstract methods (not applicable for Whisper; provided as stubs) ---
    
    def chat(self, messages: List[Dict[str, str]]) -> str:
        """Whisper does not support text chat."""
        raise NotImplementedError("Whisper client does not support text chat")

    def embeddings(self, text: str) -> List[float]:
        """Whisper does not provide text embeddings."""
        raise NotImplementedError("Whisper client does not provide embeddings")

    def to_langchain_model(self, **kwargs):  # type: ignore[override]
        """Whisper is not a LangChain-compatible chat model."""
        raise NotImplementedError("Whisper client is not a chat model")


