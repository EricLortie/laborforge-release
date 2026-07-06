"""
Provider Setup Utilities
Setup and configuration utilities for various providers.
"""

import subprocess
import time
import logging
import os
import requests
from typing import Optional, Dict, Any

logger = logging.getLogger(__name__)

class OllamaSetup:
    """Setup utilities for Ollama provider."""
    
    def __init__(self, endpoint: str = None):
        """
        Initialize Ollama setup utilities.
        
        Args:
            endpoint: Ollama endpoint URL. If None, uses OLLAMA_ENDPOINT env var,
                     or defaults to host.docker.internal:11434 (Docker-aware default)
        """
        if endpoint is None:
            endpoint = os.getenv("OLLAMA_ENDPOINT", "http://host.docker.internal:11434")
        
        self.endpoint = endpoint.rstrip('/')
    
    def wait_for_service(self, timeout: int = 60) -> bool:
        """Wait for Ollama service to be ready."""
        logger.info(f"Waiting for Ollama service at {self.endpoint}...")
        
        start_time = time.time()
        while time.time() - start_time < timeout:
            try:
                response = requests.get(f"{self.endpoint}/api/tags", timeout=5)
                if response.status_code == 200:
                    logger.info("[OK] Ollama service is ready")
                    return True
            except requests.exceptions.RequestException:
                pass
            
            time.sleep(2)
        
        logger.error(f"❌ Ollama service not ready after {timeout} seconds")
        return False
    
    def pull_embedding_model(self, model_name: str = "bge-m3:latest") -> bool:
        """Pull the specified embedding model."""
        logger.info(f"Pulling Ollama embedding model: {model_name}")
        
        try:
            # Use ollama pull command via Docker exec
            cmd = ["docker", "exec", "laborforge-dev-ollama-1", "ollama", "pull", model_name]
            result = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=300)
            
            if result.returncode == 0:
                logger.info("[OK] Successfully pulled %s", model_name)
                return True
            else:
                logger.error(f"❌ Failed to pull {model_name}: {result.stderr}")
                return False
                
        except subprocess.TimeoutExpired:
            logger.error(f"❌ Timeout pulling {model_name}")
            return False
        except Exception as e:
            logger.error("[ERROR] Error pulling %s: %s", model_name, e)
            return False
    
    def verify_model_available(self, model_name: str = "bge-m3:latest") -> bool:
        """Verify that the model is available."""
        try:
            response = requests.get(f"{self.endpoint}/api/tags", timeout=10)
            if response.status_code == 200:
                models = response.json().get("models", [])
                model_names = [model["name"] for model in models]
                
                if model_name in model_names:
                    logger.info("[OK] Model %s is available", model_name)
                    return True
                else:
                    logger.warning(f"⚠️ Model {model_name} not found. Available models: {model_names}")
                    return False
            else:
                logger.error(f"❌ Failed to get model list: HTTP {response.status_code}")
                return False
                
        except Exception as e:
            logger.error("[ERROR] Error verifying model availability: %s", e)
            return False
    
    def test_embedding_generation(self, model_name: str = "bge-m3:latest") -> bool:
        """Test embedding generation with the model."""
        logger.info(f"Testing embedding generation with {model_name}")
        
        try:
            test_text = "This is a test for embedding generation."
            
            response = requests.post(
                f"{self.endpoint}/api/embeddings",
                json={
                    "model": model_name,
                    "prompt": test_text
                },
                timeout=30
            )
            
            if response.status_code == 200:
                data = response.json()
                if "embedding" in data and len(data["embedding"]) > 0:
                    logger.info("[OK] Embedding generation successful (dimension: %s)", len(data["embedding"]))
                    return True
                else:
                    logger.error("❌ No embedding returned")
                    return False
            else:
                logger.error(f"❌ Embedding generation failed: HTTP {response.status_code}")
                return False
                
        except Exception as e:
            logger.error("[ERROR] Error testing embedding generation: %s", e)
            return False
    
    def setup_embedding_model(self, model_name: str = "bge-m3:latest") -> bool:
        """Complete setup process for embedding model."""
        logger.info("🚀 Setting up Ollama embedding model for cost-effective seeding")
        
        # Step 1: Wait for Ollama service
        if not self.wait_for_service():
            logger.error("❌ Setup failed: Ollama service not ready")
            return False
        
        # Step 2: Check if model is already available
        if self.verify_model_available(model_name):
            logger.info("[OK] Model %s already available", model_name)
        else:
            # Step 3: Pull the model
            if not self.pull_embedding_model(model_name):
                logger.error("❌ Setup failed: Could not pull embedding model")
                return False
        
        # Step 4: Test embedding generation
        if not self.test_embedding_generation(model_name):
            logger.error("❌ Setup failed: Embedding generation test failed")
            return False
        
        logger.info("🎉 Ollama embedding setup completed successfully!")
        logger.info(f"   Model: {model_name}")
        logger.info(f"   Endpoint: {self.endpoint}")
        logger.info("   Ready for cost-effective document seeding")
        
        return True

def setup_ollama_embedding(model_name: str = None, endpoint: str = None) -> bool:
    """
    Convenience function to set up Ollama embedding model.
    
    Args:
        model_name: Model name (e.g., 'bge-m3:latest'). If None, reads from admin ecosystem config.
        endpoint: Ollama endpoint URL. If None, uses OLLAMA_ENDPOINT env var or Docker-aware default.
    
    Returns:
        True if setup succeeded, False otherwise
    """
    # If no model name provided, get it from admin ecosystem config
    if model_name is None:
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.database import get_db
            
            db = next(get_db())
            config_manager = CascadingConfigManager()
            
            # Get embedding model from admin ecosystem (id=1)
            model_config = config_manager.get_default_model_config(1, 'embedding')
            if model_config and model_config.get('provider') == 'ollama':
                model_name = model_config.get('model', 'bge-m3:latest')
                logger.info(f"Using embedding model from admin ecosystem config: {model_name}")
            else:
                model_name = "bge-m3:latest"  # Fallback
                logger.warning(f"Could not get model from config, using fallback: {model_name}")
        except Exception as e:
            logger.warning(f"Could not read model from config: {e}, using fallback: bge-m3:latest")
            model_name = "bge-m3:latest"
    
    setup = OllamaSetup(endpoint)
    return setup.setup_embedding_model(model_name)

# Future: Add setup utilities for other providers
# class OpenAISetup:
#     """Setup utilities for OpenAI provider."""
#     pass

# class HuggingFaceSetup:
#     """Setup utilities for HuggingFace provider."""
#     pass

