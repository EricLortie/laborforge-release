"""
File Storage Provider Seeding

Seeds file storage providers for all ecosystems from YAML configuration.
"""

import logging
import os
import yaml
from pathlib import Path
from typing import Dict, Any, List
from sqlalchemy.orm import Session

from modules.models import FileStorageProvider, Ecosystem
from modules.database import SessionLocal
from modules.provider_isolation import (
    build_local_storage_path,
    get_provider_isolation_profile,
)

logger = logging.getLogger(__name__)


def load_file_storage_config() -> Dict[str, Any]:
    """Load file storage provider configuration from YAML."""
    from modules.import_path_resolver import get_system_file
    config_path = get_system_file("file_storage_providers.yaml")
    
    if not config_path.exists():
        logger.warning(f"File storage config not found at {config_path}")
        return {}
    
    try:
        with open(config_path, 'r') as f:
            config = yaml.safe_load(f)
            return config.get('providers', {})
    except Exception as e:
        logger.error(f"Failed to load file storage config: {e}")
        return {}


def seed_file_storage_providers(db: Session):
    """Seed file storage providers for all ecosystems."""
    try:
        logger.info("Seeding file storage providers...")
        
        # Load configuration
        providers_config = load_file_storage_config()
        
        if not providers_config:
            logger.warning("No file storage provider configuration found")
            return

        env_default_provider = os.environ.get("DEFAULT_STORAGE_PROVIDER", "local").strip() or "local"
        
        # Get all ecosystems
        ecosystems = db.query(Ecosystem).all()
        
        for ecosystem in ecosystems:
            logger.info(f"Seeding file storage providers for ecosystem: {ecosystem.name}")
            
            # Check if providers already exist for this ecosystem
            existing_providers = db.query(FileStorageProvider).filter(
                FileStorageProvider.ecosystem_id == ecosystem.id
            ).all()
            
            # Create providers for this ecosystem
            providers_created = 0
            isolation_profile = get_provider_isolation_profile(ecosystem)
            existing_by_name = {provider.provider_name: provider for provider in existing_providers}
            for provider_name, config in providers_config.items():
                # Skip inactive providers
                if not config.get('is_active', True):
                    continue

                provider_config = dict(config.get('connection_config', {}))
                provider_config["data_plane"] = isolation_profile.data_plane
                provider_config["surface_scope"] = isolation_profile.surface
                provider_config["storage_prefix"] = isolation_profile.storage_prefix
                provider_config["ecosystem_slug"] = isolation_profile.slug

                if provider_name == "local":
                    provider_config["storage_path"] = build_local_storage_path(isolation_profile)

                existing_provider = existing_by_name.get(provider_name)
                if existing_provider:
                    merged_config = dict(existing_provider.provider_config or {})
                    merged_config.update(provider_config)
                    if provider_name == "local":
                        # Avoid legacy base_path taking precedence over the tenant root.
                        merged_config.pop("base_path", None)
                    existing_provider.provider_config = merged_config
                    existing_provider.is_default = (provider_name == env_default_provider)
                    existing_provider.is_public = config.get('is_public', False)
                    existing_provider.is_active = True
                    logger.info(
                        "  Updated file storage provider: %s (ecosystem=%s)",
                        provider_name,
                        ecosystem.slug,
                    )
                    continue

                # Create provider
                provider = FileStorageProvider(
                    ecosystem_id=ecosystem.id,
                    provider_name=provider_name,
                    provider_config=provider_config,
                    is_default=(provider_name == env_default_provider),
                    is_public=config.get('is_public', False),
                    is_active=True
                )
                
                db.add(provider)
                providers_created += 1
                
                if config.get('is_default'):
                    logger.info(f"  Created default file storage provider: {provider_name}")
                else:
                    logger.info(f"  Created file storage provider: {provider_name}")
            
            logger.info(f"Created {providers_created} file storage providers for ecosystem {ecosystem.name}")
        
        db.commit()
        logger.info("File storage providers seeded successfully")
        
    except Exception as e:
        logger.error(f"Error seeding file storage providers: {e}", exc_info=True)
        db.rollback()
        raise


def ensure_default_file_storage_provider(db: Session, ecosystem_id: int) -> None:
    """
    Ensure an ecosystem has an active default file storage provider.

    This is used by YAML seeding steps that upload files (e.g., deterministic branding)
    before the global "seed all file storage providers" step runs.
    """
    providers_config = load_file_storage_config()
    if not providers_config:
        raise ValueError("No file storage provider configuration found in imports/system/file_storage_providers.yaml")

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise ValueError(f"Ecosystem {ecosystem_id} not found")

    existing = db.query(FileStorageProvider).filter(FileStorageProvider.ecosystem_id == ecosystem_id).all()
    active_defaults = [p for p in existing if p.is_active and p.is_default]
    if active_defaults:
        default_provider = active_defaults[0]
        if default_provider.provider_name == "local":
            isolation_profile = get_provider_isolation_profile(ecosystem, ecosystem_id=ecosystem_id)
            provider_config = dict(default_provider.provider_config or {})
            expected_storage_path = build_local_storage_path(isolation_profile)
            if provider_config.get("storage_path") != expected_storage_path or "base_path" in provider_config:
                provider_config["storage_path"] = expected_storage_path
                provider_config["data_plane"] = isolation_profile.data_plane
                provider_config["surface_scope"] = isolation_profile.surface
                provider_config["storage_prefix"] = isolation_profile.storage_prefix
                provider_config["ecosystem_slug"] = isolation_profile.slug
                provider_config.pop("base_path", None)
                default_provider.provider_config = provider_config
                db.commit()
                logger.info(
                    "Updated default local file storage provider root for ecosystem %s",
                    ecosystem_id,
                )
        return

    # If providers exist but none are default+active, pick the first active and mark it default.
    active_any = [p for p in existing if p.is_active]
    if active_any:
        active_any[0].is_default = True
        db.commit()
        logger.info(
            "Set existing file storage provider '%s' as default for ecosystem %s",
            active_any[0].provider_name,
            ecosystem_id,
        )
        return

    # Otherwise, seed providers for this ecosystem.
    providers_created = 0
    default_created = False
    env_default_provider = os.environ.get("DEFAULT_STORAGE_PROVIDER", "local").strip() or "local"
    isolation_profile = get_provider_isolation_profile(ecosystem, ecosystem_id=ecosystem_id)

    for provider_name, config in providers_config.items():
        if not config.get("is_active", True):
            continue

        provider_config = dict(config.get("connection_config", {}))
        provider_config["data_plane"] = isolation_profile.data_plane
        provider_config["surface_scope"] = isolation_profile.surface
        provider_config["storage_prefix"] = isolation_profile.storage_prefix
        provider_config["ecosystem_slug"] = isolation_profile.slug
        if provider_name == "local":
            provider_config["storage_path"] = build_local_storage_path(isolation_profile)

        provider = FileStorageProvider(
            ecosystem_id=ecosystem_id,
            provider_name=provider_name,
            provider_config=provider_config,
            is_default=(provider_name == env_default_provider),
            is_public=bool(config.get("is_public", False)),
            is_active=True,
        )
        db.add(provider)
        providers_created += 1
        default_created = default_created or provider.is_default

    db.commit()

    # Safety: ensure at least one default exists (prefer "local" if present).
    if not default_created:
        providers = db.query(FileStorageProvider).filter(
            FileStorageProvider.ecosystem_id == ecosystem_id,
            FileStorageProvider.is_active == True,  # noqa: E712
        ).all()
        preferred = next((p for p in providers if p.provider_name == "local"), None) or (providers[0] if providers else None)
        if preferred:
            preferred.is_default = True
            db.commit()

    logger.info(
        "Ensured file storage providers for ecosystem %s (%d created)",
        ecosystem_id,
        providers_created,
    )


def main():
    """Main entry point for seeding file storage providers."""
    db = SessionLocal()
    try:
        seed_file_storage_providers(db)
    finally:
        db.close()


if __name__ == "__main__":
    main()

