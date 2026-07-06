"""
Base interface for Speech-to-Text providers.
"""
from typing import Dict, Any, Optional
from dataclasses import dataclass
from abc import ABC, abstractmethod


@dataclass
class STTRequest:
    """Request model for STT transcription."""
    audio_data: bytes
    sample_rate_hz: int = 16000
    format: str = "pcm_s16le"
    language: Optional[str] = None
    ecosystem_id: int = 0
    conversation_id: int = 0
    metadata: Optional[Dict[str, Any]] = None


@dataclass
class STTResponse:
    """Response model for STT transcription."""
    success: bool
    transcript: Optional[str] = None
    confidence: Optional[float] = None
    language: Optional[str] = None
    error_message: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


class STTProvider(ABC):
    """Abstract base class for STT providers."""
    
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
    
    @abstractmethod
    async def transcribe(self, req: STTRequest) -> STTResponse:
        """
        Transcribe audio to text.
        
        Args:
            req: STT request containing audio data and parameters
            
        Returns:
            STT response with transcript and confidence
        """
        pass
    
    async def close(self) -> None:
        """Clean up resources."""
        pass
