"""
Google Gemini Provider
Handles integration with Google's Gemini models.
"""

import os
import logging
import requests
from typing import List, Dict, Any, Optional, Iterator
# No longer using LangChain wrapper - using direct API

logger = logging.getLogger(__name__)

class Client:
    """Google Gemini LLM client - Legacy wrapper for compatibility."""
    
    def __init__(self, api_key: str = None, models_path: str = None, timeout: float = 300.0):
        """Initialize Gemini client."""
        self.api_key = api_key or os.getenv("GOOGLE_API_KEY")
        if not self.api_key:
            raise ValueError("Google API key is required. Set GOOGLE_API_KEY environment variable.")
        
        # Delegate to the new direct provider
        from modules.providers.gemini_direct import Client as DirectClient
        self._direct_client = DirectClient(api_key=api_key, timeout=timeout)
        logger.info("Initialized Google Gemini client (Legacy wrapper -> Direct API)")
    
    def list_models(self) -> List[Dict[str, Any]]:
        """List available Gemini models dynamically from Google API."""
        return self._direct_client.list_models()
    
    def get_model_metadata(self, model_name: str) -> Dict[str, Any]:
        """Get detailed metadata for a specific Gemini model."""
        return self._direct_client.get_model_metadata(model_name)
    
    def to_langchain_model(self, **kwargs):
        """Convert to LangChain model for LangGraph compatibility."""
        return self._direct_client.to_langchain_model(**kwargs)
    
    def _get_timeout_for_model(self, model: str) -> float:
        """Get appropriate timeout based on model size and complexity."""
        # Gemini models are generally fast, but larger models need more time
        if any(large_model in model.lower() for large_model in ['ultra', 'pro-1.5']):
            return 120.0  # 2 minutes for large models
        elif any(medium_model in model.lower() for medium_model in ['pro', 'flash']):
            return 60.0   # 1 minute for medium models
        else:
            return 30.0   # 30 seconds for smaller models
    
    def chat(self, messages: List[Dict[str, str]], model: Optional[str] = None, temperature: float = 1.0, max_tokens: Optional[int] = None, stream: bool = False) -> str | Iterator[str]:
        """
        Send a chat completion request to Gemini.
        """
        return self._direct_client.chat(messages, model, temperature, max_tokens, stream)
    
    def embeddings(self, text: str, model: Optional[str] = None) -> List[float]:
        """Generate embeddings using Gemini."""
        return self._direct_client.embeddings(text, model)
    
    def test_connection(self) -> Dict[str, Any]:
        """Test the connection to Gemini API."""
        return self._direct_client.test_connection() 