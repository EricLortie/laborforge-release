"""
Base interface for Text-to-Speech providers.
"""
from typing import AsyncIterator, Optional, Dict, Any
from dataclasses import dataclass
from abc import ABC, abstractmethod


@dataclass
class TTSRequest:
    """Request model for TTS generation."""
    text: str
    voice_id: Optional[str] = None
    language: Optional[str] = None
    sample_rate_hz: int = 16000
    format: str = "pcm_s16le"
    ecosystem_id: int = 0
    conversation_id: int = 0
    metadata: Optional[Dict[str, Any]] = None


@dataclass
class TTSResponse:
    """Response model for TTS generation."""
    success: bool
    audio_data: Optional[bytes] = None
    error_message: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


class TTSProvider(ABC):
    """Abstract base class for TTS providers."""
    
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
    
    @abstractmethod
    async def stream(self, req: TTSRequest) -> AsyncIterator[bytes]:
        """
        Stream audio frames as bytes.
        
        Args:
            req: TTS request containing text and parameters
            
        Yields:
            Raw audio frames (20-60ms chunks) as bytes (PCM S16LE)
        """
        pass
    
    @abstractmethod
    async def generate(self, req: TTSRequest) -> TTSResponse:
        """
        Generate complete audio response.
        
        Args:
            req: TTS request containing text and parameters
            
        Returns:
            Complete TTS response with audio data
        """
        pass
    
    async def close(self) -> None:
        """Clean up resources."""
        pass
