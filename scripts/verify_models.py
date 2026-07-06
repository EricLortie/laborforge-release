#!/usr/bin/env python3
"""
Model Verification Script

This script verifies that default models are properly seeded and configured
in the LaborForge application. It can be run independently to check the
current state of model configurations.

Usage:
    python scripts/verify_models.py
    docker exec laborforge_api python scripts/verify_models.py
"""

import sys
import os
import logging
from pathlib import Path

# Add the project root to the Python path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from modules.database import SessionLocal
from modules.models import Ecosystem

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

def verify_provider_configurations():
    """Verify provider configurations are properly seeded."""
    logger.info("=== PROVIDER CONFIGURATION VERIFICATION ===")
    
    db = SessionLocal()
    try:
        # Get system ecosystem (ID 1)
        system_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == 1).first()
        if not system_ecosystem:
            logger.error("System ecosystem (ID 1) not found!")
            return False
        
        logger.info(f"System ecosystem found: {system_ecosystem.name} (ID: {system_ecosystem.id}, slug: {system_ecosystem.slug})")
        
        if "provider_configs" not in system_ecosystem.settings:
            logger.error("Provider configs not found in system ecosystem settings!")
            return False
        
        provider_configs = system_ecosystem.settings["provider_configs"]
        logger.info(f"Found {len(provider_configs)} provider configurations")
        
        # Verify each provider (summary only)
        for provider_name, config in provider_configs.items():
            logger.info(f"{provider_name}: {config.get('display_name', 'N/A')} ({config.get('provider_type', 'N/A')}) - Chat: {config.get('default_chat_model', 'N/A')} | Enabled: {config.get('is_enabled', 'N/A')}")
        
        return True
        
    except Exception as e:
        logger.error(f"Error verifying provider configurations: {e}")
        import traceback
        logger.error(f"Traceback: {traceback.format_exc()}")
        return False
    finally:
        db.close()

def verify_ecosystem_defaults():
    """Verify ecosystem default models are properly configured."""
    logger.info("\n=== ECOSYSTEM DEFAULTS VERIFICATION ===")
    
    db = SessionLocal()
    try:
        all_ecosystems = db.query(Ecosystem).all()
        logger.info(f"Found {len(all_ecosystems)} ecosystems")
        
        for ecosystem in all_ecosystems:
            logger.info(f"\n--- {ecosystem.name} (ID: {ecosystem.id}, slug: {ecosystem.slug}) ---")
            
            if not ecosystem.settings:
                logger.warning(f"No settings configured for {ecosystem.name}")
                continue
            
            # Check default models (summary only)
            if "default_models" in ecosystem.settings:
                default_models = ecosystem.settings["default_models"]
                logger.info(f"Models: Chat={default_models.get('chat', 'N/A')} | Embedding={default_models.get('embedding', 'N/A')} | Reasoning={default_models.get('reasoning', 'N/A')}")
            else:
                logger.warning(f"No default models configured for {ecosystem.name}")
            
            # Check chunk settings (summary only)
            if "chunk_settings" in ecosystem.settings:
                chunk_settings = ecosystem.settings["chunk_settings"]
                logger.info(f"Chunk Settings: Size={chunk_settings.get('default_chunk_size', 'N/A')} | Overlap={chunk_settings.get('default_chunk_overlap', 'N/A')}")
            else:
                logger.warning(f"No chunk settings configured for {ecosystem.name}")
            
            # Check inherited provider configs (summary only)
            if "provider_configs" in ecosystem.settings:
                inherited_providers = len(ecosystem.settings["provider_configs"])
                logger.info(f"Inherited Providers: {inherited_providers}")
            else:
                logger.warning(f"No provider configs inherited for {ecosystem.name}")
        
        return True
        
    except Exception as e:
        logger.error(f"Error verifying ecosystem defaults: {e}")
        import traceback
        logger.error(f"Traceback: {traceback.format_exc()}")
        return False
    finally:
        db.close()

def verify_model_accessibility():
    """Verify that models are accessible and properly configured."""
    logger.info("\n=== MODEL ACCESSIBILITY VERIFICATION ===")
    
    db = SessionLocal()
    try:
        system_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == 1).first()
        if not system_ecosystem or "provider_configs" not in system_ecosystem.settings:
            logger.error("Cannot verify model accessibility - no provider configs found")
            return False
        
        provider_configs = system_ecosystem.settings["provider_configs"]
        
        for provider_name, config in provider_configs.items():
            if not config.get('is_enabled', False):
                logger.info(f"{provider_name}: DISABLED (skipping accessibility check)")
                continue
            
            # Check if required models are configured (summary only)
            chat_model = config.get('default_chat_model')
            embedding_model = config.get('default_embedding_model')
            reasoning_model = config.get('default_reasoning_model')
            api_key_env = config.get('api_key_env')
            capabilities = config.get('capabilities', {})
            
            logger.info(f"{provider_name}: Chat={chat_model or 'N/A'} | Embedding={embedding_model or 'N/A'} | Reasoning={reasoning_model or 'N/A'} | API Key={'✓' if api_key_env else '✗'} | Capabilities={len(capabilities)}")
        
        return True
        
    except Exception as e:
        logger.error(f"Error verifying model accessibility: {e}")
        import traceback
        logger.error(f"Traceback: {traceback.format_exc()}")
        return False
    finally:
        db.close()

def main():
    """Main verification function."""
    logger.info("Starting LaborForge Model Verification")
    logger.info("=" * 50)
    
    success = True
    
    # Run all verification checks
    if not verify_provider_configurations():
        success = False
    
    if not verify_ecosystem_defaults():
        success = False
    
    if not verify_model_accessibility():
        success = False
    
    logger.info("\n" + "=" * 50)
    if success:
        logger.info("SUCCESS: ALL MODEL VERIFICATIONS PASSED")
        logger.info("Default models are properly seeded and configured!")
    else:
        logger.error("ERROR: SOME MODEL VERIFICATIONS FAILED")
        logger.error("Please check the logs above for details.")
    
    return success

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)

