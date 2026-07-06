#!/usr/bin/env python3
"""
Test File Storage API

This script tests the file storage API endpoints to verify they're working
with the vector provider pattern.
"""

import sys
import os
from pathlib import Path

# Add the project root to the Python path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from modules.database import SessionLocal
from modules.models import FileStorageProvider, Ecosystem
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def test_file_storage_providers():
    """Test the file storage provider setup."""
    db = SessionLocal()
    
    try:
        # Check ecosystems
        ecosystems = db.query(Ecosystem).all()
        logger.info(f"Found {len(ecosystems)} ecosystems:")
        for eco in ecosystems:
            logger.info(f"  • {eco.name} (ID: {eco.id})")
        
        # Check file storage providers
        providers = db.query(FileStorageProvider).all()
        logger.info(f"\nFound {len(providers)} file storage providers:")
        
        for provider in providers:
            ecosystem = db.query(Ecosystem).filter_by(id=provider.ecosystem_id).first()
            logger.info(f"  • {provider.provider_name} in {ecosystem.name} (ecosystem {provider.ecosystem_id})")
            logger.info(f"    - Active: {provider.is_active}")
            logger.info(f"    - Default: {provider.is_default}")
            logger.info(f"    - Public: {provider.is_public}")
            logger.info(f"    - Config: {provider.provider_config}")
        
        # Check admin ecosystem providers specifically
        admin_providers = db.query(FileStorageProvider).filter_by(ecosystem_id=1).all()
        logger.info(f"\nAdmin ecosystem (ID: 1) has {len(admin_providers)} providers:")
        for provider in admin_providers:
            logger.info(f"  • {provider.provider_name} - {provider.provider_config.get('type', 'unknown')}")
        
        # Check if other ecosystems have overrides
        other_ecosystems = [eco for eco in ecosystems if eco.id != 1]
        for eco in other_ecosystems:
            eco_providers = db.query(FileStorageProvider).filter_by(ecosystem_id=eco.id).all()
            if eco_providers:
                logger.info(f"\n{eco.name} has {len(eco_providers)} ecosystem-specific overrides:")
                for provider in eco_providers:
                    logger.info(f"  • {provider.provider_name} - {provider.provider_config.get('type', 'unknown')}")
            else:
                logger.info(f"\n{eco.name} has no ecosystem-specific overrides (will use admin defaults)")
        
        return True, "File storage provider test completed successfully"
        
    except Exception as e:
        logger.error(f"Error testing file storage providers: {e}")
        return False, f"Error: {e}"
    finally:
        db.close()

if __name__ == "__main__":
    print("Testing file storage API setup...")
    success, message = test_file_storage_providers()
    
    if success:
        print(f"✅ SUCCESS: {message}")
        sys.exit(0)
    else:
        print(f"❌ FAILED: {message}")
        sys.exit(1) 