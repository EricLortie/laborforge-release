#!/usr/bin/env python3
"""
Seed File Storage Providers

This script creates default file storage providers in the database.
Run this after the database is set up to ensure file storage functionality works.
"""

import sys
import os
import yaml
from pathlib import Path

# Add the project root to the Python path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from modules.database import SessionLocal
from modules.models import FileStorageProvider, Ecosystem
from datetime import datetime
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def load_enhanced_file_storage_configs() -> dict:
    """Load enhanced file storage provider configurations from YAML file."""
    try:
        # Get the path to file_storage_providers.yaml relative to the project root
        config_path = project_root / "imports" / "system" / "file_storage_providers.yaml"
        
        if not config_path.exists():
            logger.info("Enhanced file storage provider config not found, using defaults")
            return {}
        
        with open(config_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)
        
        logger.info(f"Loaded enhanced file storage provider config with {len(config.get('providers', {}))} providers")
        return config.get('providers', {})
        
    except Exception as e:
        logger.warning(f"Failed to load enhanced file storage provider config: {e}")
        return {}

def seed_file_storage_providers():
    """Seed ALL available file storage providers in ecosystem 1 (admin) following the vector provider pattern.
    
    Storage providers are seeded ONLY in ecosystem 1 (admin) and can be
    referenced by other ecosystems with ecosystem-specific configurations.
    All available providers are created for testing and configuration purposes.
    """
    db = SessionLocal()
    
    try:
        # Get admin ecosystem (ecosystem 1)
        admin_ecosystem = db.query(Ecosystem).filter_by(id=1).first()
        if not admin_ecosystem:
            logger.error("Admin ecosystem (ID: 1) not found!")
            return False, "Admin ecosystem not found"
        
        logger.info(f"Processing admin ecosystem: {admin_ecosystem.name} (ID: {admin_ecosystem.id})")
        
        # Check if admin ecosystem already has file storage providers
        existing_providers = db.query(FileStorageProvider).filter_by(
            ecosystem_id=admin_ecosystem.id
        ).all()
        
        if existing_providers:
            logger.info(f"Admin ecosystem already has {len(existing_providers)} providers")
            logger.info("Storage providers are already seeded - no action needed")
            return True, f"Storage providers already exist ({len(existing_providers)} providers)"
        
        # Load enhanced provider configurations
        enhanced_configs = load_enhanced_file_storage_configs()
        
        seeded_providers = []
        
        if enhanced_configs:
            # Create providers based on enhanced configuration
            for provider_name, config in enhanced_configs.items():
                try:
                    # Create provider with enhanced configuration
                    provider = FileStorageProvider(
                        ecosystem_id=admin_ecosystem.id,
                        provider_name=provider_name,
                        provider_config={
                            'enabled': config.get('is_active', True),
                            'type': config.get('provider_type', 'local'),
                            'description': config.get('description', f'{provider_name} provider'),
                            'capabilities': config.get('capabilities', ['upload', 'download', 'delete', 'list']),
                            'is_shared': config.get('is_public', False),
                            'requires_config': config.get('provider_type') != 'local',
                            # Add enhanced connection config
                            **config.get('connection_config', {})
                        },
                        is_default=config.get('is_default', False),
                        is_public=config.get('is_public', False),
                        is_active=config.get('is_active', True),
                        created_at=datetime.utcnow(),
                        updated_at=datetime.utcnow()
                    )
                    
                    db.add(provider)
                    seeded_providers.append(f"{provider_name} provider in admin ecosystem")
                    logger.info(f"Created enhanced {provider_name} provider")
                    
                except Exception as e:
                    logger.error(f"Failed to create enhanced {provider_name} provider: {e}")
                    continue
            
            # Ensure only one default provider
            default_providers = db.query(FileStorageProvider).filter_by(
                ecosystem_id=admin_ecosystem.id,
                is_default=True
            ).all()
            
            if len(default_providers) > 1:
                # Keep the first one as default, unset others
                for provider in default_providers[1:]:
                    provider.is_default = False
                    logger.info(f"Unset default flag for {provider.provider_name}")
            
            elif len(default_providers) == 0:
                # Set the first provider as default if none are set
                first_provider = db.query(FileStorageProvider).filter_by(
                    ecosystem_id=admin_ecosystem.id
                ).first()
                if first_provider:
                    first_provider.is_default = True
                    logger.info(f"Set {first_provider.provider_name} as default")
        
        else:
            # Fallback to basic providers (existing behavior)
            # 1. Local Storage Provider (Default)
            local_provider = FileStorageProvider(
                ecosystem_id=admin_ecosystem.id,
                provider_name='local',
                provider_config={
                    'enabled': True,
                    'base_path': '/app/data/uploads',
                    'type': 'local',
                    'description': 'Local file system storage for development and testing',
                    'capabilities': ['upload', 'download', 'delete', 'list'],
                    'is_shared': True,
                    'requires_config': False
                },
                is_default=True,
                is_public=False,
                is_active=True,
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow()
            )
            db.add(local_provider)
            seeded_providers.append(f"local provider in admin ecosystem")
            
            # 2. MinIO Provider (S3-compatible local)
            minio_provider = FileStorageProvider(
                ecosystem_id=admin_ecosystem.id,
                provider_name='minio',
                provider_config={
                    'enabled': True,
                    'endpoint': 'http://minio:9000',
                    'access_key': 'minioadmin',
                    'secret_key': 'minioadmin',
                    'bucket': 'laborforge',
                    'region': 'us-east-1',
                    'secure': False,
                    'type': 'minio',
                    'description': 'S3-compatible object storage for local development and testing',
                    'capabilities': ['upload', 'download', 'delete', 'list', 'versioning'],
                    'is_shared': True,
                    'requires_config': True
                },
                is_default=False,
                is_public=False,
                is_active=True,
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow()
            )
            db.add(minio_provider)
            seeded_providers.append(f"minio provider in admin ecosystem")
        
        db.commit()
        logger.info(f"SUCCESS: File storage providers seeded successfully")
        logger.info(f"  Providers created: {len(seeded_providers)}")
        for provider in seeded_providers:
            logger.info(f"    - {provider}")
        
        return True, f"Storage providers seeded successfully ({len(seeded_providers)} providers)"
        
    except Exception as e:
        logger.error(f"ERROR: Failed to seed file storage providers: {e}")
        import traceback
        traceback.print_exc()
        db.rollback()
        return False, f"Failed to seed storage providers: {e}"
    
    finally:
        db.close()

if __name__ == "__main__":
    success, message = seed_file_storage_providers()
    if success:
        print(f"SUCCESS: {message}")
        sys.exit(0)
    else:
        print(f"ERROR: {message}")
        sys.exit(1) 