#!/usr/bin/env python3
"""
OAuth2 Seeder Module

This module handles seeding OAuth2 clients and configuration from YAML files.
It integrates with the existing seeding system and ensures OAuth2 clients are
created during system initialization.
"""

import os
import yaml
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from modules.database import SessionLocal
from modules.models import OAuth2Client
from modules.log_handlers_utils import get_logger

logger = get_logger(__name__)

class OAuth2Seeder:
    """Handles seeding OAuth2 clients and configuration."""
    
    def __init__(self, db: Session):
        self.db = db
        self.logger = get_logger(f"{__name__}.OAuth2Seeder")
    
    def load_oauth2_config(self, config_path: str = None) -> Dict[str, Any]:
        """Load OAuth2 configuration from YAML file."""
        from modules.import_path_resolver import get_system_file

        try:
            # Use format-aware path resolution if no custom path provided
            if config_path is None:
                config_path = get_system_file("oauth2_defaults.yaml")
            else:
                config_path = Path(config_path)

            if not config_path.exists():
                self.logger.warning(f"OAuth2 config file not found: {config_path}")
                return {}

            with open(config_path, 'r', encoding='utf-8') as file:
                config = yaml.safe_load(file)
                self.logger.info(f"Loaded OAuth2 config from {config_path}")
                return config or {}

        except Exception as e:
            self.logger.error(f"Failed to load OAuth2 config from {config_path}: {e}")
            return {}
    
    def get_environment(self) -> str:
        """Get current environment (development, staging, production)."""
        env = os.getenv('ENVIRONMENT', 'development').lower()
        return env if env in ['development', 'staging', 'production'] else 'development'
    
    def should_seed_client(self, client_config: Dict[str, Any]) -> bool:
        """Determine if a client should be seeded based on environment."""
        client_env = client_config.get('environment', 'all')
        current_env = self.get_environment()
        
        return client_env == 'all' or client_env == current_env
    
    def apply_environment_overrides(self, config: Dict[str, Any]) -> Dict[str, Any]:
        """Apply environment-specific overrides to the configuration."""
        current_env = self.get_environment()
        overrides = config.get('environment_overrides', {}).get(current_env, {})
        
        if not overrides:
            return config
        
        # Apply overrides to clients
        if 'oauth2_clients' in overrides:
            override_clients = overrides['oauth2_clients']
            original_clients = config.get('oauth2_clients', [])
            
            # Update existing clients with overrides
            for override_client in override_clients:
                client_id = override_client.get('client_id')
                if client_id:
                    # Find and update existing client
                    for i, original_client in enumerate(original_clients):
                        if original_client.get('client_id') == client_id:
                            original_clients[i].update(override_client)
                            break
                    else:
                        # Add new client if not found
                        original_clients.append(override_client)
            
            config['oauth2_clients'] = original_clients
        
        self.logger.info(f"Applied environment overrides for {current_env}")
        return config
    
    def seed_oauth2_clients(self, config: Dict[str, Any]) -> int:
        """Seed OAuth2 clients from configuration."""
        clients_config = config.get('oauth2_clients', [])
        seeded_count = 0
        
        for client_config in clients_config:
            if not self.should_seed_client(client_config):
                self.logger.debug(f"Skipping client {client_config.get('client_id')} for environment {self.get_environment()}")
                continue
            
            try:
                # Resolve env-var placeholders for secrets and URIs (e.g., "${OAUTH2_CLIENT_SECRET}")
                # and skip seeding if required values are not available.
                client_secret = client_config.get("client_secret")
                if isinstance(client_secret, str) and client_secret.startswith("${") and client_secret.endswith("}"):
                    env_key = client_secret[2:-1]
                    resolved = os.getenv(env_key)
                    if not resolved:
                        self.logger.info(
                            "Skipping OAuth2 client %s - env var %s not set",
                            client_config.get('client_id'),
                            env_key,
                        )
                        continue
                    client_secret = resolved

                redirect_uris = client_config.get("redirect_uris", [])
                resolved_redirect_uris: List[str] = []
                for uri in redirect_uris or []:
                    if isinstance(uri, str) and uri.startswith("${") and uri.endswith("}"):
                        env_key = uri[2:-1]
                        resolved = os.getenv(env_key)
                        if not resolved:
                            self.logger.info(
                                "Skipping OAuth2 client %s - env var %s not set",
                                client_config.get('client_id'),
                                env_key,
                            )
                            resolved_redirect_uris = []
                            break
                        resolved_redirect_uris.append(resolved)
                    else:
                        resolved_redirect_uris.append(uri)
                if not resolved_redirect_uris:
                    continue

                # Check if client already exists
                existing_client = self.db.query(OAuth2Client).filter(
                    OAuth2Client.client_id == client_config['client_id']
                ).first()
                
                if existing_client:
                    self.logger.debug(f"OAuth2 client {client_config['client_id']} already exists, skipping")
                    continue
                
                # Create new OAuth2 client
                # Use ecosystem_id from config, or default to admin ecosystem (1)
                ecosystem_id = client_config.get('ecosystem_id', 1)
                
                oauth2_client = OAuth2Client(
                    client_id=client_config['client_id'],
                    client_secret=client_secret,
                    name=client_config['name'],
                    redirect_uris=resolved_redirect_uris,
                    scopes=client_config['scopes'],
                    ecosystem_id=ecosystem_id,
                    is_active=client_config.get('is_active', True)
                )
                
                self.db.add(oauth2_client)
                seeded_count += 1
                
                self.logger.info(f"Seeded OAuth2 client: {client_config['client_id']} ({client_config['name']})")
                
            except Exception as e:
                self.logger.error(f"Failed to seed OAuth2 client {client_config.get('client_id', 'unknown')}: {e}")
                continue
        
        return seeded_count
    
    def seed_oauth2_config(self, config: Dict[str, Any]) -> bool:
        """Seed OAuth2 configuration settings."""
        oauth2_config = config.get('oauth2_config', {})
        
        if not oauth2_config:
            self.logger.debug("No OAuth2 configuration to seed")
            return True
        
        try:
            # Store OAuth2 configuration in environment variables or database
            # For now, we'll just log the configuration
            self.logger.info("OAuth2 configuration loaded:")
            for key, value in oauth2_config.items():
                self.logger.info(f"  {key}: {value}")
            
            return True
            
        except Exception as e:
            self.logger.error(f"Failed to seed OAuth2 configuration: {e}")
            return False
    
    def seed_all(self, config_path: str = None) -> Dict[str, Any]:
        """Seed all OAuth2 data from configuration file."""
        self.logger.info("Starting OAuth2 seeding process")

        # Load configuration (format-aware if no custom path)
        config = self.load_oauth2_config(config_path)
        if not config:
            self.logger.warning("No OAuth2 configuration loaded")
            return {"success": False, "message": "No configuration loaded"}
        
        # Apply environment overrides
        config = self.apply_environment_overrides(config)
        
        try:
            # Seed OAuth2 clients
            clients_seeded = self.seed_oauth2_clients(config)
            
            # Seed OAuth2 configuration
            config_seeded = self.seed_oauth2_config(config)
            
            # Commit all changes
            self.db.commit()
            
            result = {
                "success": True,
                "clients_seeded": clients_seeded,
                "config_seeded": config_seeded,
                "message": f"Successfully seeded {clients_seeded} OAuth2 clients"
            }
            
            self.logger.info(f"OAuth2 seeding completed: {result}")
            return result
            
        except Exception as e:
            self.logger.error(f"OAuth2 seeding failed: {e}")
            self.db.rollback()
            return {
                "success": False,
                "message": f"OAuth2 seeding failed: {e}"
            }
    
    def cleanup_oauth2_clients(self) -> int:
        """Clean up OAuth2 clients (for testing/reset purposes)."""
        try:
            deleted_count = self.db.query(OAuth2Client).delete()
            self.db.commit()
            self.logger.info(f"Cleaned up {deleted_count} OAuth2 clients")
            return deleted_count
        except Exception as e:
            self.logger.error(f"Failed to cleanup OAuth2 clients: {e}")
            self.db.rollback()
            return 0

def seed_oauth2(db: Session = None) -> Dict[str, Any]:
    """Convenience function to seed OAuth2 data."""
    if db is None:
        db = SessionLocal()
        try:
            seeder = OAuth2Seeder(db)
            return seeder.seed_all()
        finally:
            db.close()
    else:
        seeder = OAuth2Seeder(db)
        return seeder.seed_all()

def cleanup_oauth2(db: Session = None) -> int:
    """Convenience function to cleanup OAuth2 data."""
    if db is None:
        db = SessionLocal()
        try:
            seeder = OAuth2Seeder(db)
            return seeder.cleanup_oauth2_clients()
        finally:
            db.close()
    else:
        seeder = OAuth2Seeder(db)
        return seeder.cleanup_oauth2_clients()

if __name__ == "__main__":
    # Allow running as standalone script
    result = seed_oauth2()
    print(f"OAuth2 seeding result: {result}")
