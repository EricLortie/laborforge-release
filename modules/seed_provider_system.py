#!/usr/bin/env python3
"""
Comprehensive Provider Seeding System

This module provides a unified approach to seeding all provider configurations
across the LaborForge ecosystem, including:

1. LLM Providers (OpenAI, Gemini, HuggingFace, etc.)
2. Vector Database Providers (Chroma, Qdrant, Milvus)
3. Ecosystem-Specific Configurations
4. Cascading Configuration Management

The system integrates with existing infrastructure and provides multiple
seeding sources for flexibility and robustness.
"""

import logging
import yaml
import os
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
from sqlalchemy.orm import Session

from modules.models import Ecosystem, EcosystemAPIKey, EcosystemVectorProvider
from modules.seed_vector_db import seed_vector_db_providers, seed_vector_db_collections
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)

class ComprehensiveProviderSeeder:
    """Comprehensive provider seeding system for LaborForge."""
    
    def __init__(self, db: Session):
        """Initialize the comprehensive provider seeder."""
        self.db = db
        self.project_root = self._find_project_root()
        self.settings_path = self.project_root / "config" / "settings.yaml"
        self.imports_dir = self.project_root / "imports"
        
    def _find_project_root(self) -> Path:
        """Find the LaborForge project root directory."""
        current = Path.cwd()
        while current != current.parent:
            if (current / "pyproject.toml").exists() and (current / "config" / "settings.yaml").exists():
                return current
            current = current.parent
        return Path.cwd()
    
    def seed_all_providers(self) -> Dict[str, Any]:
        """
        Seed all provider configurations comprehensively.
        
        Returns:
            Dictionary with seeding results and statistics
        """
        results = {
            "llm_providers": {"seeded": 0, "errors": []},
            "vector_providers": {"seeded": 0, "errors": []},
            "ecosystem_configs": {"seeded": 0, "errors": []},
            "total_ecosystems": 0,
            "success": True
        }
        
        try:
            logger.info("=== STARTING COMPREHENSIVE PROVIDER SEEDING ===")
            
            # Get all ecosystems
            ecosystems = self.db.query(Ecosystem).all()
            results["total_ecosystems"] = len(ecosystems)
            logger.info(f"Found {len(ecosystems)} ecosystems to configure")
            
            # Step 1: Seed LLM Provider Configurations FIRST
            logger.info("Step 1: Seeding LLM Provider Configurations")
            llm_results = self._seed_llm_providers(ecosystems)
            results["llm_providers"].update(llm_results)
            
            # Step 2: Seed Vector Database Providers
            logger.info("Step 2: Seeding Vector Database Providers")
            vector_results = self._seed_vector_providers(ecosystems)
            results["vector_providers"].update(vector_results)
            
            # Step 3: Configure Ecosystem-Specific Settings
            logger.info("Step 3: Configuring Ecosystem-Specific Settings")
            ecosystem_results = self._configure_ecosystem_settings(ecosystems)
            results["ecosystem_configs"].update(ecosystem_results)
            
            # Step 4: Apply Cascading Configuration (AFTER provider configs exist)
            logger.info("Step 4: Applying Cascading Configuration")
            self._apply_cascading_configuration(ecosystems)
            
            # Commit all changes
            self.db.commit()
            logger.info(" SUCCESS: All provider configurations committed to database")
            
            # Final verification (AFTER commit)
            self._verify_seeding_results(ecosystems)
            
        except Exception as e:
            logger.error(f" ERROR in comprehensive provider seeding: {e}")
            self.db.rollback()
            results["success"] = False
            import traceback
            traceback.print_exc()
        
        return results
    
    def _seed_llm_providers(self, ecosystems: List[Ecosystem]) -> Dict[str, Any]:
        """Seed LLM provider configurations from multiple sources."""
        results = {"seeded": 0, "errors": []}
        
        try:
            # Source 1: Load from settings.yaml
            settings_providers = self._load_providers_from_settings()
            if settings_providers:
                logger.info(f" Loaded {len(settings_providers)} providers from settings.yaml")
                
                # Seed into system ecosystem (ID: 1)
                system_ecosystem = next((e for e in ecosystems if e.id == ADMIN_ECOSYSTEM_ID), None)
                if system_ecosystem:
                    success = self._seed_llm_providers_to_ecosystem(system_ecosystem, settings_providers)
                    if success:
                        results["seeded"] += len(settings_providers)
                        logger.info(f" Seeded {len(settings_providers)} LLM providers to system ecosystem")
                    else:
                        results["errors"].append("Failed to seed LLM providers to system ecosystem")
                else:
                    results["errors"].append("System ecosystem (ID: 1) not found")
            else:
                logger.warning(" No providers found in settings.yaml")
            
            # Source 2: Try CSV import (enhancement)
            try:
                csv_providers = self._load_providers_from_csv()
                if csv_providers:
                    logger.info(f" Loaded {len(csv_providers)} providers from CSV")
                    # Merge with settings providers
                    if settings_providers:
                        settings_providers.update(csv_providers)
                        logger.info(" Merged CSV providers with settings.yaml providers")
            except Exception as e:
                logger.warning(f" CSV import failed: {e}")
                results["errors"].append(f"CSV import failed: {e}")
            
        except Exception as e:
            logger.error(f" Error seeding LLM providers: {e}")
            results["errors"].append(str(e))
        
        return results
    
    def _load_providers_from_settings(self) -> Dict[str, Any]:
        """Load provider configurations from settings.yaml."""
        try:
            if not self.settings_path.exists():
                logger.warning(f"Settings file not found: {self.settings_path}")
                return {}
            
            with open(self.settings_path, 'r') as f:
                settings = yaml.safe_load(f)
            
            providers = settings.get("providers", {})
            providers_config = settings.get("providers_config", {})
            
            # Convert to the format expected by CascadingConfigManager
            converted_providers = {}
            for provider_name, config in providers.items():
                # Check if provider is enabled
                provider_enabled = False
                if provider_name in providers_config:
                    provider_enabled = providers_config[provider_name].get("enabled", False)
                
                converted_config = {
                    "client_class": config.get("client_class"),
                    "default_chat_model": config.get("chat_model"),
                    "default_embedding_model": config.get("embedding_model"),
                    "default_reasoning_model": config.get("reasoning_model"),
                    "api_key_env": config.get("api_key_env"),
                    "config_data": {},
                    "is_enabled": provider_enabled,
                    "priority": 1
                }
                
                converted_providers[provider_name] = converted_config
                logger.info(f" Converted provider config for {provider_name}: {converted_config['client_class']}")
            
            return converted_providers
            
        except Exception as e:
            logger.error(f" Failed to load providers from settings.yaml: {e}")
            return {}
    
    def _load_providers_from_csv(self) -> Dict[str, Any]:
        """Load provider configurations from CSV files (enhancement)."""
        try:
            # This would load from the CSV files in imports/system/
            # For now, return empty dict as enhancement
            return {}
        except Exception as e:
            logger.warning(f" CSV import not implemented yet: {e}")
            return {}
    
    def _seed_llm_providers_to_ecosystem(self, ecosystem: Ecosystem, providers: Dict[str, Any]) -> bool:
        """Seed LLM provider configurations to a specific ecosystem."""
        try:
            # Initialize ecosystem settings if None
            if ecosystem.settings is None:
                ecosystem.settings = {}
            
            # Add provider configurations (merge with existing instead of overwriting)
            if "provider_configs" not in ecosystem.settings:
                ecosystem.settings["provider_configs"] = {}
            ecosystem.settings["provider_configs"].update(providers)
            
            # Also seed individual provider fields for backward compatibility
            for provider_name, config in providers.items():
                logger.info(f" Seeding provider: {provider_name} with client_class: {config.get('client_class')}")
                if provider_name == "openai":
                    ecosystem.openai_client_class = config.get("client_class")
                    ecosystem.openai_chat_model = config.get("default_chat_model")
                    ecosystem.openai_embedding_model = config.get("default_embedding_model")
                elif provider_name == "gemini":
                    ecosystem.gemini_client_class = config.get("client_class")
                    ecosystem.gemini_chat_model = config.get("default_chat_model")
                    ecosystem.gemini_embedding_model = config.get("default_embedding_model")
                elif provider_name == "anthropic":
                    ecosystem.anthropic_client_class = config.get("client_class")
                    ecosystem.anthropic_chat_model = config.get("default_chat_model")
                    ecosystem.anthropic_embedding_model = config.get("default_embedding_model")
                elif provider_name == "huggingface":
                    ecosystem.huggingface_client_class = config.get("client_class")
                    ecosystem.huggingface_chat_model = config.get("default_chat_model")
                    ecosystem.huggingface_embedding_model = config.get("default_embedding_model")
                elif provider_name == "ollama":
                    ecosystem.ollama_client_class = config.get("client_class")
                    ecosystem.ollama_chat_model = config.get("default_chat_model")
                    ecosystem.ollama_embedding_model = config.get("default_chat_model")
            
            return True
            
        except Exception as e:
            logger.error(f" Error seeding LLM providers to ecosystem {ecosystem.name}: {e}")
            return False
    
    def _seed_vector_providers(self, ecosystems: List[Ecosystem]) -> Dict[str, Any]:
        """Seed vector database providers using existing infrastructure."""
        results = {"seeded": 0, "errors": []}
        
        try:
            # Use the existing working vector DB seeding functions
            logger.info("Using existing vector DB seeding infrastructure")
            
            # Seed vector DB providers
            seed_vector_db_providers(self.db)
            results["seeded"] += 1
            
            # Seed vector DB collections
            seed_vector_db_collections(self.db)
            results["seeded"] += 1
            
            logger.info(" Vector DB providers and collections seeded successfully")
            
        except Exception as e:
            logger.error(f" Error seeding vector providers: {e}")
            results["errors"].append(str(e))
        
        return results
    
    def _configure_ecosystem_settings(self, ecosystems: List[Ecosystem]) -> Dict[str, Any]:
        """Configure ecosystem-specific settings and defaults."""
        results = {"seeded": 0, "errors": []}
        
        try:
            # Load default models from settings.yaml
            default_models = self._load_default_models_from_settings()
            
            for ecosystem in ecosystems:
                try:
                    # Initialize ecosystem settings if None
                    if ecosystem.settings is None:
                        ecosystem.settings = {}
                    
                    # Ensure settings is a dict (fix for CSV import issues)
                    if not isinstance(ecosystem.settings, dict):
                        logger.warning(f" Ecosystem {ecosystem.name} has non-dict settings: {type(ecosystem.settings)}. Converting to dict.")
                        ecosystem.settings = {}
                    
                    # Apply ecosystem-specific configurations
                    if ecosystem.slug == "admin":
                        # System ecosystem gets comprehensive defaults
                        ecosystem.settings.update({
                            "vector_store": "chroma",
                            "vector_store_config": {},
                            "database": {},
                            "api": {},
                            "content": {},
                            "approval_required_actions": [],
                            "tasks": {},
                            "agents": {},
                            "ui": {},
                            "logging": {},
                            "features": {},
                            "tool_prompts": {},
                            "system_prompt": None,
                            "ecosystem_prompt": None,
                            "llm_provider": "gemini",
                            "local_dev": {"enabled": False, "provider": "ollama", "endpoint": "http://localhost:11434"}
                        })
                        
                        # Add default models
                        if default_models:
                            ecosystem.settings["default_models"] = default_models
                            # Ecosystem.default_embedding_model column was removed; embedding defaults live in settings.model_config.embedding
                        
                        results["seeded"] += 1
                        logger.info(f" Configured system ecosystem: {ecosystem.name}")
                        
                    elif ecosystem.slug == "brand":
                        # Main brand ecosystem gets project-focused defaults
                        ecosystem.settings.update({
                            "project_focused": True,
                            "local_dev": {"enabled": False, "provider": "ollama", "endpoint": "http://localhost:11434"}
                        })
                        # NOTE: No default_models inheritance from admin
                        # LaborForge ecosystem must configure its own models via package import
                        # or will degrade gracefully if LLM features are needed

                        results["seeded"] += 1
                        logger.info(f" Configured main ecosystem: {ecosystem.name}")

                    else:
                        # Additional ecosystems get basic configuration
                        ecosystem.settings.update({
                            "local_dev": {"enabled": False, "provider": "ollama", "endpoint": "http://localhost:11434"}
                        })
                        # NOTE: No default_models inheritance from admin
                        # Each ecosystem must configure its own models via package import
                        # or will degrade gracefully if LLM features are needed

                        results["seeded"] += 1
                        logger.info(f" Configured additional ecosystem: {ecosystem.name}")
                        
                except Exception as e:
                    logger.error(f" Error configuring ecosystem {ecosystem.name}: {e}")
                    results["errors"].append(f"Ecosystem {ecosystem.name}: {e}")
            
        except Exception as e:
            logger.error(f" Error configuring ecosystem settings: {e}")
            results["errors"].append(str(e))
        
        return results
    
    def _load_default_models_from_settings(self) -> Dict[str, str]:
        """Load default models from settings.yaml."""
        try:
            if not self.settings_path.exists():
                return {}
            
            with open(self.settings_path, 'r') as f:
                settings = yaml.safe_load(f)
            
            default_models = {
                "text_generation": settings.get("default_model_text_generation"),
                "embedding": settings.get("default_model_embedding"),
                "image_generation": settings.get("default_model_image_gen"),
                "image_analysis": settings.get("default_model_image_analysis"),
                "audio_generation": settings.get("default_model_audio_gen"),
                "audio_transcription": settings.get("default_model_audio_transcription"),
                "video_generation": settings.get("default_model_video_gen"),
                "video_analysis": settings.get("default_model_video_analysis"),
                "reasoning": settings.get("default_model_reasoning"),
                "code_generation": settings.get("default_model_code_gen"),
                "multimodal": settings.get("default_model_multimodal_input")
            }
            
            # Filter out None values
            return {k: v for k, v in default_models.items() if v is not None}
            
        except Exception as e:
            logger.warning(f" Failed to load default models: {e}")
            return {}
    
    def _apply_cascading_configuration(self, ecosystems: List[Ecosystem]):
        """
        Apply cascading configuration principles across ecosystems.

        NOTE: Cascading is DISABLED for non-admin ecosystems.
        Each ecosystem must configure its own provider settings and models.
        If an ecosystem lacks configuration, it will degrade gracefully rather
        than inherit from admin (which would be a security and isolation concern).

        This function now only logs the configuration state for visibility.
        """
        try:
            logger.info("Verifying ecosystem configurations (cascading disabled for isolation)...")

            for ecosystem in ecosystems:
                if ecosystem.settings is None:
                    ecosystem.settings = {}

                # Log what each ecosystem has configured
                has_provider_configs = "provider_configs" in ecosystem.settings and ecosystem.settings["provider_configs"]
                has_default_models = "default_models" in ecosystem.settings and ecosystem.settings["default_models"]
                has_model_config = "model_config" in ecosystem.settings and ecosystem.settings["model_config"]

                if ecosystem.id == ADMIN_ECOSYSTEM_ID:
                    logger.info(f" Admin ecosystem: provider_configs={has_provider_configs}, default_models={has_default_models}, model_config={has_model_config}")
                else:
                    if has_provider_configs or has_default_models or has_model_config:
                        logger.info(f" Ecosystem {ecosystem.name}: Has own configuration (will NOT inherit from admin)")
                    else:
                        logger.warning(f" Ecosystem {ecosystem.name}: No provider configuration - will degrade gracefully if LLM/RAG features needed")

            logger.info(" Configuration verification complete")

        except Exception as e:
            logger.error(f" Error verifying configurations: {e}")
    
    def _verify_seeding_results(self, ecosystems: List[Ecosystem]):
        """Verify that seeding was successful."""
        try:
            logger.info(" === VERIFYING SEEDING RESULTS ===")
            
            for ecosystem in ecosystems:
                logger.info(f" Ecosystem {ecosystem.id}: {ecosystem.name} (slug: {ecosystem.slug})")
                
                if ecosystem.settings:
                    settings_keys = list(ecosystem.settings.keys())
                    logger.info(f"   Settings keys: {settings_keys}")
                    
                    if "provider_configs" in ecosystem.settings:
                        provider_count = len(ecosystem.settings["provider_configs"])
                        logger.info(f"   Provider configs: {provider_count}")
                        logger.info(f"   Provider names: {list(ecosystem.settings['provider_configs'].keys())}")
                    else:
                        logger.warning(f"   No provider_configs")
                    
                    if "default_models" in ecosystem.settings:
                        model_count = len(ecosystem.settings["default_models"])
                        logger.info(f"   Default models: {model_count}")
                        logger.info(f"   Model types: {list(ecosystem.settings['default_models'].keys())}")
                    else:
                        logger.warning(f"   No default_models")
                else:
                    logger.warning(f"   No settings")
            
            # Test CascadingConfigManager
            try:
                from modules.cascading_config import CascadingConfigManager
                config_manager = CascadingConfigManager()
                
                # Test with a provider that should exist
                test_providers = ["openai", "gemini", "huggingface"]
                for provider in test_providers:
                    try:
                        config = config_manager.get_provider_config(1, provider)
                        logger.info(f" CascadingConfigManager test: {provider} config retrieved successfully")
                    except Exception as e:
                        logger.warning(f" CascadingConfigManager test: {provider} failed - {e}")
                
                config_manager.db.close()
                
            except Exception as e:
                logger.error(f" CascadingConfigManager test failed: {e}")
            
            logger.info(" === VERIFICATION COMPLETE ===")
            
        except Exception as e:
            logger.error(f" Error during verification: {e}")


def seed_comprehensive_providers(db: Session) -> Dict[str, Any]:
    """
    Main function to seed all provider configurations comprehensively.
    
    This function integrates with the existing reset system and provides
    a unified approach to seeding all provider types.
    
    Args:
        db: Database session
        
    Returns:
        Dictionary with seeding results and statistics
    """
    seeder = ComprehensiveProviderSeeder(db)
    return seeder.seed_all_providers() 