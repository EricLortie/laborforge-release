#!/usr/bin/env python3
"""
Cleanup File Storage Providers

This script removes all file storage providers except those in ecosystem 1 (admin)
to prepare for proper vector provider pattern seeding.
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

def cleanup_file_storage_providers():
    """Clean up file storage providers to prepare for vector provider pattern."""
    db = SessionLocal()
    
    try:
        # Get all file storage providers
        all_providers = db.query(FileStorageProvider).all()
        logger.info(f"Found {len(all_providers)} total file storage providers")
        
        # Count providers by ecosystem
        ecosystem_counts = {}
        for provider in all_providers:
            ecosystem_counts[provider.ecosystem_id] = ecosystem_counts.get(provider.ecosystem_id, 0) + 1
        
        logger.info("Current provider distribution:")
        for eco_id, count in ecosystem_counts.items():
            ecosystem = db.query(Ecosystem).filter_by(id=eco_id).first()
            eco_name = ecosystem.name if ecosystem else f"Unknown (ID: {eco_id})"
            logger.info(f"  • Ecosystem {eco_id} ({eco_name}): {count} providers")
        
        # Keep only admin ecosystem (ID: 1) providers
        providers_to_keep = db.query(FileStorageProvider).filter_by(ecosystem_id=1).all()
        providers_to_delete = db.query(FileStorageProvider).filter(FileStorageProvider.ecosystem_id != 1).all()
        
        logger.info(f"\nKeeping {len(providers_to_keep)} providers in admin ecosystem:")
        for provider in providers_to_keep:
            logger.info(f"  • {provider.provider_name}")
        
        logger.info(f"\nDeleting {len(providers_to_delete)} providers from other ecosystems:")
        for provider in providers_to_delete:
            ecosystem = db.query(Ecosystem).filter_by(id=provider.ecosystem_id).first()
            eco_name = ecosystem.name if ecosystem else f"Unknown (ID: {provider.ecosystem_id})"
            logger.info(f"  • {provider.provider_name} from {eco_name}")
        
        # Confirm deletion
        if providers_to_delete:
            logger.info(f"\nDeleting {len(providers_to_delete)} providers...")
            for provider in providers_to_delete:
                db.delete(provider)
            
            db.commit()
            logger.info("Cleanup completed successfully!")
        else:
            logger.info("No cleanup needed - only admin ecosystem has providers")
        
        # Verify final state
        final_providers = db.query(FileStorageProvider).all()
        logger.info(f"\nFinal state: {len(final_providers)} providers remain")
        
        for provider in final_providers:
            ecosystem = db.query(Ecosystem).filter_by(id=provider.ecosystem_id).first()
            eco_name = ecosystem.name if ecosystem else f"Unknown (ID: {provider.ecosystem_id})"
            logger.info(f"  • {provider.provider_name} in {eco_name}")
        
        return True, f"Cleanup completed. {len(final_providers)} providers remain in admin ecosystem."
        
    except Exception as e:
        logger.error(f"Error during cleanup: {e}")
        db.rollback()
        return False, f"Error: {e}"
    finally:
        db.close()

if __name__ == "__main__":
    print("Cleaning up file storage providers...")
    success, message = cleanup_file_storage_providers()
    
    if success:
        print(f"✅ SUCCESS: {message}")
        sys.exit(0)
    else:
        print(f"❌ FAILED: {message}")
        sys.exit(1) 