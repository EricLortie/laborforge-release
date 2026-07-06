#!/usr/bin/env python3
"""
Force Re-seed File Storage Providers

This script forces re-seeding of ALL file storage providers by first clearing
existing ones, then creating the complete set for testing and configuration.
"""

import sys
import os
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

def force_reseed_file_storage_providers():
    """Force re-seed ALL file storage providers in ecosystem 1 (admin)."""
    db = SessionLocal()
    
    try:
        # Get admin ecosystem (ecosystem 1)
        admin_ecosystem = db.query(Ecosystem).filter_by(id=1).first()
        if not admin_ecosystem:
            logger.error("Admin ecosystem (ID: 1) not found!")
            return False, "Admin ecosystem not found"
        
        logger.info(f"Processing admin ecosystem: {admin_ecosystem.name} (ID: {admin_ecosystem.id})")
        
        # Delete existing providers in admin ecosystem
        existing_providers = db.query(FileStorageProvider).filter_by(
            ecosystem_id=admin_ecosystem.id
        ).all()
        
        if existing_providers:
            logger.info(f"Deleting {len(existing_providers)} existing providers in admin ecosystem:")
            for provider in existing_providers:
                logger.info(f"  • Deleting {provider.provider_name}")
                db.delete(provider)
            
            db.commit()
            logger.info("Existing providers deleted")
        
        seeded_providers = []
        
        # Create default local storage provider in admin ecosystem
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
            is_public=False,  # NOT available to other ecosystems by default
            is_active=True,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow()
        )
        db.add(local_provider)
        seeded_providers.append(f"local provider in admin ecosystem")
        
        # Create MinIO provider in admin ecosystem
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
            is_public=False,  # NOT available to other ecosystems by default
            is_active=True,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow()
        )
        db.add(minio_provider)
        seeded_providers.append(f"minio provider in admin ecosystem")
        
        # Create AWS S3 provider template in admin ecosystem (disabled by default)
        aws_s3_provider = FileStorageProvider(
            ecosystem_id=admin_ecosystem.id,
            provider_name='aws_s3',
            provider_config={
                'enabled': False,  # Disabled by default
                'region': 'us-east-1',
                'bucket': 'laborforge-storage',
                'type': 'aws_s3',
                'description': 'AWS S3 storage for production deployments',
                'capabilities': ['upload', 'download', 'delete', 'list', 'versioning', 'lifecycle', 'encryption'],
                'is_shared': True,
                'requires_config': True,
                'requires_credentials': True
            },
            is_default=False,
            is_public=False,  # NOT available to other ecosystems until configured
            is_active=False,  # Inactive until configured
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow()
        )
        db.add(aws_s3_provider)
        seeded_providers.append(f"aws_s3 provider in admin ecosystem")
        
        # Create Azure Blob Storage Provider
        azure_blob_provider = FileStorageProvider(
            ecosystem_id=admin_ecosystem.id,
            provider_name='azure_blob',
            provider_config={
                'enabled': False,  # Disabled by default
                'account_name': 'laborforge',
                'container': 'uploads',
                'type': 'azure_blob',
                'description': 'Azure Blob Storage for enterprise deployments',
                'capabilities': ['upload', 'download', 'delete', 'list', 'versioning', 'encryption'],
                'is_shared': True,
                'requires_config': True,
                'requires_credentials': True
            },
            is_default=False,
            is_public=False,  # NOT available to other ecosystems until configured
            is_active=False,  # Inactive until configured
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow()
        )
        db.add(azure_blob_provider)
        seeded_providers.append(f"azure_blob provider in admin ecosystem")
        
        # Create Google Cloud Storage Provider
        google_cloud_provider = FileStorageProvider(
            ecosystem_id=admin_ecosystem.id,
            provider_name='google_cloud',
            provider_config={
                'enabled': False,  # Disabled by default
                'project_id': 'laborforge-project',
                'bucket': 'laborforge-storage',
                'type': 'google_cloud',
                'description': 'Google Cloud Storage for GCP deployments',
                'capabilities': ['upload', 'download', 'delete', 'list', 'versioning', 'lifecycle', 'encryption'],
                'is_shared': True,
                'requires_config': True,
                'requires_credentials': True
            },
            is_default=False,
            is_public=False,  # NOT available to other ecosystems until configured
            is_active=False,  # Inactive until configured
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow()
        )
        db.add(google_cloud_provider)
        seeded_providers.append(f"google_cloud provider in admin ecosystem")
        
        # Create Cloudflare R2 Provider (S3-compatible)
        cloudflare_r2_provider = FileStorageProvider(
            ecosystem_id=admin_ecosystem.id,
            provider_name='cloudflare_r2',
            provider_config={
                'enabled': False,  # Disabled by default
                'account_id': 'your-account-id',
                'bucket': 'laborforge-storage',
                'endpoint_url': 'https://your-account-id.r2.cloudflarestorage.com',
                'type': 'cloudflare_r2',
                'description': 'Cloudflare R2 storage (S3-compatible) for edge deployments',
                'capabilities': ['upload', 'download', 'delete', 'list', 'versioning'],
                'is_shared': True,
                'requires_config': True,
                'requires_credentials': True
            },
            is_default=False,
            is_public=False,  # NOT available to other ecosystems until configured
            is_active=False,  # Inactive until configured
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow()
        )
        db.add(cloudflare_r2_provider)
        seeded_providers.append(f"cloudflare_r2 provider in admin ecosystem")
        
        # Commit all changes
        db.commit()
        
        logger.info(f"Successfully force re-seeded {len(seeded_providers)} file storage providers in admin ecosystem:")
        for provider in seeded_providers:
            logger.info(f"  • {provider}")
        
        logger.info("\nStorage providers are now seeded in ecosystem 1 (admin).")
        logger.info("Other ecosystems can reference these providers with ecosystem-specific configurations.")
        logger.info("To enable a provider for a specific ecosystem, update the provider_config and set is_active=True.")
        logger.info("\nProvider Status:")
        logger.info("  • local: Active (default) - NOT available to other ecosystems - Ready for use")
        logger.info("  • minio: Active - NOT available to other ecosystems - Ready for use with MinIO service")
        logger.info("  • aws_s3: Inactive - NOT available to other ecosystems - Configure with AWS credentials to enable")
        logger.info("  • azure_blob: Inactive - NOT available to other ecosystems - Configure with Azure credentials to enable")
        logger.info("  • google_cloud: Inactive - NOT available to other ecosystems - Configure with GCP credentials to enable")
        logger.info("  • cloudflare_r2: Inactive - NOT available to other ecosystems - Configure with Cloudflare credentials to enable")
        logger.info("\nTo make ANY provider available to other ecosystems:")
        logger.info("  1. Configure the provider in ecosystem 1")
        logger.info("  2. Set is_active=True")
        logger.info("  3. Set is_public=True")
        logger.info("\nEcosystem 1 has full control over which providers are available to other ecosystems.")
        
        return True, f"Force re-seeded {len(seeded_providers)} file storage providers in admin ecosystem"
        
    except Exception as e:
        logger.error(f"Error force re-seeding file storage providers: {e}")
        db.rollback()
        return False, f"Error: {e}"
    finally:
        db.close()

if __name__ == "__main__":
    print("Force re-seeding file storage providers...")
    success, message = force_reseed_file_storage_providers()
    
    if success:
        print(f"✅ SUCCESS: {message}")
        sys.exit(0)
    else:
        print(f"❌ FAILED: {message}")
        sys.exit(1) 