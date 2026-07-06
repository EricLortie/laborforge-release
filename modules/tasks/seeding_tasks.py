#!/usr/bin/env python3
"""
Seeding Tasks for LaborForge

This module provides scheduled tasks for seeding the database with:
1. Provider configurations
2. Vector database providers
3. Ecosystem settings
4. Default models and configurations

These tasks run after app launch to ensure proper database initialization.
"""

import logging
from typing import Dict, Any, List
from sqlalchemy.orm import Session
from datetime import datetime, timedelta, timezone

from modules.database import SessionLocal
from modules.models import Ecosystem, Task
from modules.seed_provider_system import seed_comprehensive_providers
from modules.seed_vector_db import seed_vector_db_providers, seed_vector_db_collections
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)

class SeedingTaskManager:
    """Manages seeding tasks and their execution."""
    
    def __init__(self):
        self.db = SessionLocal()
    
    def create_seeding_tasks(self) -> List[Task]:
        """Create seeding tasks for the system."""
        tasks = []
        
        # Task 1: Seed provider configurations (highest priority)
        provider_task = Task(
            task_id=f"seeding_providers_{int(datetime.now(timezone.utc).timestamp())}",
            description="Seed Provider Configurations - Seed LLM and vector database provider configurations",
            task_type="system",
            priority="critical",
            scheduled_for=datetime.now(timezone.utc) + timedelta(seconds=30),  # Run 30 seconds after launch
            status="scheduled",
            created_by="system",
            provider="system",
            action_type="seeding",
            ecosystem_id=ADMIN_ECOSYSTEM_ID,
            rag_max_retries=3,
            rag_retry_count=0,
            function_name="seed_providers",
            function_params={"seeding_type": "providers"},
            input_data={"seeding_type": "providers", "dependencies": []}
        )
        tasks.append(provider_task)
        
        # Task 2: Seed vector database providers
        vector_task = Task(
            task_id=f"seeding_vector_db_{int(datetime.now(timezone.utc).timestamp())}",
            description="Seed Vector Database Providers - Initialize vector database providers and collections",
            task_type="system",
            priority="high",
            scheduled_for=datetime.now(timezone.utc) + timedelta(minutes=1),  # Run 1 minute after launch
            status="scheduled",
            created_by="system",
            provider="system",
            action_type="seeding",
            ecosystem_id=ADMIN_ECOSYSTEM_ID,
            rag_max_retries=3,
            rag_retry_count=0,
            function_name="seed_vector_db",
            function_params={"seeding_type": "vector_db"},
            input_data={"seeding_type": "vector_db", "dependencies": ["providers"]}
        )
        tasks.append(vector_task)
        
        # Task 3: Configure ecosystem settings
        ecosystem_task = Task(
            task_id=f"seeding_ecosystems_{int(datetime.now(timezone.utc).timestamp())}",
            description="Configure Ecosystem Settings - Apply ecosystem-specific configurations and defaults",
            task_type="system",
            priority="normal",
            scheduled_for=datetime.now(timezone.utc) + timedelta(minutes=2),  # Run 2 minutes after launch
            status="scheduled",
            created_by="system",
            provider="system",
            action_type="seeding",
            ecosystem_id=ADMIN_ECOSYSTEM_ID,
            rag_max_retries=3,
            rag_retry_count=0,
            function_name="seed_ecosystems",
            function_params={"seeding_type": "ecosystems"},
            input_data={"seeding_type": "ecosystems", "dependencies": ["providers", "vector_db"]}
        )
        tasks.append(ecosystem_task)
        
        # Task 4: Apply cascading configuration
        cascading_task = Task(
            task_id=f"seeding_cascading_{int(datetime.now(timezone.utc).timestamp())}",
            description="Apply Cascading Configuration - Apply system-wide defaults to all ecosystems",
            task_type="system",
            priority="normal",
            scheduled_for=datetime.now(timezone.utc) + timedelta(minutes=3),  # Run 3 minutes after launch
            status="scheduled",
            created_by="system",
            provider="system",
            action_type="seeding",
            ecosystem_id=ADMIN_ECOSYSTEM_ID,
            rag_max_retries=3,
            rag_retry_count=0,
            function_name="seed_cascading",
            function_params={"seeding_type": "cascading"},
            input_data={"seeding_type": "cascading", "dependencies": ["providers", "ecosystems"]}
        )
        tasks.append(cascading_task)
        
        # Task 5: Verify seeding results
        verify_task = Task(
            task_id=f"seeding_verification_{int(datetime.now(timezone.utc).timestamp())}",
            description="Verify Seeding Results - Verify all seeding operations completed successfully",
            task_type="system",
            priority="low",
            scheduled_for=datetime.now(timezone.utc) + timedelta(minutes=4),  # Run 4 minutes after launch
            status="scheduled",
            created_by="system",
            provider="system",
            action_type="verification",
            ecosystem_id=ADMIN_ECOSYSTEM_ID,
            rag_max_retries=2,
            rag_retry_count=0,
            function_name="seed_verification",
            function_params={"seeding_type": "verification"},
            input_data={"seeding_type": "verification", "dependencies": ["providers", "vector_db", "ecosystems", "cascading"]}
        )
        tasks.append(verify_task)
        
        return tasks
    
    def execute_provider_seeding(self) -> Dict[str, Any]:
        """Execute provider configuration seeding."""
        try:
            logger.info("Starting provider seeding task...")

            # Use the comprehensive provider seeding system
            results = seed_comprehensive_providers(self.db)

            if results["success"]:
                logger.info("Provider seeding task completed successfully")
                logger.info(f"Results: {results['llm_providers']['seeded']} LLM providers, {results['vector_providers']['seeded']} vector providers")

                # Sync models from configured provider APIs to populate ProviderModel table
                logger.info("Syncing models from provider APIs...")
                model_sync_results = sync_all_provider_models(self.db)
                results["model_sync"] = model_sync_results

                if model_sync_results.get("success"):
                    logger.info(f"Model sync complete: {model_sync_results.get('total_models', 0)} models from {model_sync_results.get('providers_synced', 0)} providers")
                else:
                    logger.warning(f"Model sync had issues: {model_sync_results}")
            else:
                logger.error("Provider seeding task failed")
                logger.error(f"Error details: {results}")

            return results

        except Exception as e:
            logger.error(f" Provider seeding task error: {e}")
            return {"success": False, "error": str(e)}
    
    def execute_vector_db_seeding(self) -> Dict[str, Any]:
        """Execute vector database seeding."""
        try:
            logger.info("Starting vector DB seeding task...")
            
            # Seed vector DB providers
            seed_vector_db_providers(self.db)
            logger.info(" Vector DB providers seeded")
            
            # Seed vector DB collections
            seed_vector_db_collections(self.db)
            logger.info(" Vector DB collections seeded")
            
            return {"success": True, "seeded": 2}
            
        except Exception as e:
            logger.error(f" Vector DB seeding task error: {e}")
            return {"success": False, "error": str(e)}
    
    def execute_ecosystem_configuration(self) -> Dict[str, Any]:
        """Execute ecosystem configuration."""
        try:
            logger.info(" Starting ecosystem configuration task...")

            # Seed platform-wide subscription tiers first
            try:
                from modules.seed_subscriptions import seed_subscriptions
                sub_results = seed_subscriptions(self.db)
                logger.info(
                    f" Subscription seeding: {sub_results.get('tiers_created', 0)} tiers created, "
                    f"{sub_results.get('tiers_updated', 0)} tiers updated"
                )
            except Exception as e:
                logger.warning(f" Subscription seeding failed (non-fatal): {e}")

            # Get all ecosystems
            ecosystems = self.db.query(Ecosystem).all()
            configured_count = 0
            
            for ecosystem in ecosystems:
                try:
                    # Initialize ecosystem settings if None
                    if ecosystem.settings is None:
                        ecosystem.settings = {}
                    
                    # Ensure settings is a dict (fix for CSV import issues)
                    if not isinstance(ecosystem.settings, dict):
                        logger.warning(f" Ecosystem {ecosystem.name} has non-dict settings: {type(ecosystem.settings)}. Converting to dict.")
                        ecosystem.settings = {}
                    
                    # Apply basic configuration
                    if ecosystem.slug == "admin":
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
                            "tool_prompts": {}
                        })
                    elif ecosystem.slug == "brand":
                        ecosystem.settings.update({
                            "project_focused": True,
                            "local_dev": {"enabled": False, "provider": "ollama", "endpoint": "http://localhost:11434"}
                        })
                    else:
                        ecosystem.settings.update({
                            "local_dev": {"enabled": False, "provider": "ollama", "endpoint": "http://localhost:11434"}
                        })
                    
                    configured_count += 1
                    logger.info(f" Configured ecosystem: {ecosystem.name}")
                    
                except Exception as e:
                    logger.error(f" Error configuring ecosystem {ecosystem.name}: {e}")
            
            logger.info(f" Ecosystem configuration task completed: {configured_count} ecosystems configured")
            return {"success": True, "configured": configured_count}
            
        except Exception as e:
            logger.error(f" Ecosystem configuration task error: {e}")
            return {"success": False, "error": str(e)}
    
    def execute_cascading_configuration(self) -> Dict[str, Any]:
        """Execute cascading configuration."""
        try:
            logger.info(" Starting cascading configuration task...")
            
            # Get system ecosystem
            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if not system_ecosystem:
                logger.warning(" System ecosystem not found for cascading configuration")
                return {"success": False, "error": "System ecosystem not found"}

            # Verify that provider configs exist
            if not (system_ecosystem.settings and "provider_configs" in system_ecosystem.settings):
                logger.warning(" System ecosystem provider configs not found - skipping cascading configuration")
                return {"success": False, "error": "Provider configs not found"}

            # Apply system defaults to other ecosystems
            ecosystems = self.db.query(Ecosystem).filter(Ecosystem.id != ADMIN_ECOSYSTEM_ID).all()
            applied_count = 0
            
            for ecosystem in ecosystems:
                try:
                    # Initialize ecosystem settings if None
                    if ecosystem.settings is None:
                        ecosystem.settings = {}
                    
                    # Inherit provider configurations from system ecosystem
                    if "provider_configs" in system_ecosystem.settings:
                        ecosystem.settings["provider_configs"] = system_ecosystem.settings["provider_configs"]
                        logger.info(f" Applied cascading provider configs to {ecosystem.name}")
                    
                    # Inherit default models from system ecosystem
                    if "default_models" in system_ecosystem.settings:
                        ecosystem.settings["default_models"] = system_ecosystem.settings["default_models"]
                        logger.info(f" Applied cascading default models to {ecosystem.name}")
                    
                    applied_count += 1
                    
                except Exception as e:
                    logger.error(f" Error applying cascading config to {ecosystem.name}: {e}")
            
            logger.info(f" Cascading configuration task completed: {applied_count} ecosystems updated")
            return {"success": True, "applied": applied_count}
            
        except Exception as e:
            logger.error(f" Cascading configuration task error: {e}")
            return {"success": False, "error": str(e)}
    
    def execute_verification(self) -> Dict[str, Any]:
        """Execute seeding verification."""
        try:
            logger.info(" Starting verification task...")
            
            # Check all ecosystems
            ecosystems = self.db.query(Ecosystem).all()
            verification_results = {}
            
            for ecosystem in ecosystems:
                eco_status = {
                    "has_settings": bool(ecosystem.settings),
                    "has_provider_configs": bool(ecosystem.settings and "provider_configs" in ecosystem.settings),
                    "has_default_models": bool(ecosystem.settings and "default_models" in ecosystem.settings),
                    "settings_keys": list(ecosystem.settings.keys()) if ecosystem.settings else []
                }
                
                if ecosystem.settings and "provider_configs" in ecosystem.settings:
                    eco_status["provider_count"] = len(ecosystem.settings["provider_configs"])
                    eco_status["provider_names"] = list(ecosystem.settings["provider_configs"].keys())
                
                verification_results[ecosystem.name] = eco_status
                logger.info(f" {ecosystem.name}: {eco_status}")
            
            # Test CascadingConfigManager
            try:
                from modules.cascading_config import CascadingConfigManager
                config_manager = CascadingConfigManager()
                
                # Test with a provider that should exist
                test_providers = ["openai", "gemini", "huggingface"]
                provider_tests = {}
                
                for provider in test_providers:
                    try:
                        config = config_manager.get_provider_config(1, provider)
                        provider_tests[provider] = {"success": True, "client_class": config.get("client_class")}
                        logger.info(f" CascadingConfigManager test: {provider} config retrieved successfully")
                    except Exception as e:
                        provider_tests[provider] = {"success": False, "error": str(e)}
                        logger.warning(f" CascadingConfigManager test: {provider} failed - {e}")
                
                config_manager.db.close()
                verification_results["cascading_config_tests"] = provider_tests
                
            except Exception as e:
                logger.error(f" CascadingConfigManager test failed: {e}")
                verification_results["cascading_config_tests"] = {"error": str(e)}
            
            logger.info(" Verification task completed")
            return {"success": True, "results": verification_results}
            
        except Exception as e:
            logger.error(f" Verification task error: {e}")
            return {"success": False, "error": str(e)}
    
    def close(self):
        """Close the database session."""
        if self.db:
            self.db.close()


def create_seeding_tasks() -> List[Task]:
    """Create seeding tasks for the system."""
    manager = SeedingTaskManager()
    try:
        tasks = manager.create_seeding_tasks()
        return tasks
    finally:
        manager.close()


def execute_seeding_task(task_name: str) -> Dict[str, Any]:
    """Execute a specific seeding task."""
    manager = SeedingTaskManager()
    try:
        if task_name == "providers":
            return manager.execute_provider_seeding()
        elif task_name == "vector_db":
            return manager.execute_vector_db_seeding()
        elif task_name == "ecosystems":
            return manager.execute_ecosystem_configuration()
        elif task_name == "cascading":
            return manager.execute_cascading_configuration()
        elif task_name == "verification":
            return manager.execute_verification()
        else:
            return {"success": False, "error": f"Unknown task: {task_name}"}
    finally:
        manager.close()


def sync_all_provider_models(db: Session = None) -> Dict[str, Any]:
    """
    Sync models from all configured provider APIs.

    This populates the ProviderModel table by fetching model lists from
    each provider's API. Should be called after API keys are seeded.

    Args:
        db: Optional database session. If not provided, creates one.

    Returns:
        Dict with sync results per provider
    """
    from modules.providers.model_metadata import sync_models_from_provider_api

    close_db = False
    if db is None:
        db = SessionLocal()
        close_db = True

    results = {
        "success": True,
        "providers_synced": 0,
        "providers_failed": 0,
        "total_models": 0,
        "details": {}
    }

    try:
        # Get list of configured providers (those with API keys)
        configured_providers = _get_configured_providers()

        # Providers that support model listing
        syncable_providers = ["openrouter", "openai", "gemini", "anthropic", "huggingface"]

        for provider in syncable_providers:
            if provider not in configured_providers:
                logger.debug(f"Skipping {provider} - no API key configured")
                continue

            try:
                logger.info(f"Syncing models from {provider}...")
                result = sync_models_from_provider_api(db, provider, ADMIN_ECOSYSTEM_ID)

                if result.get("success", False):
                    results["providers_synced"] += 1
                    results["total_models"] += result.get("synced_count", 0)
                    results["details"][provider] = {
                        "success": True,
                        "models": result.get("synced_count", 0),
                        "new": len(result.get("new_models", [])),
                    }
                    logger.info(f"  {provider}: {result.get('synced_count', 0)} models synced")
                else:
                    results["providers_failed"] += 1
                    results["details"][provider] = {
                        "success": False,
                        "error": result.get("error", "Unknown error")
                    }
                    logger.warning(f"  {provider}: sync failed - {result.get('error')}")

            except Exception as e:
                results["providers_failed"] += 1
                results["details"][provider] = {
                    "success": False,
                    "error": str(e)
                }
                logger.warning(f"  {provider}: sync error - {e}")

        results["success"] = results["providers_failed"] == 0

        logger.info(
            f"Provider model sync complete: "
            f"{results['providers_synced']} providers, "
            f"{results['total_models']} models"
        )

        return results

    except Exception as e:
        logger.error(f"Provider model sync failed: {e}")
        return {"success": False, "error": str(e)}
    finally:
        if close_db:
            db.close()


def _get_configured_providers() -> List[str]:
    """Get list of providers that have API keys configured."""
    try:
        from modules.import_api_keys import APIKeyImporter

        config = APIKeyImporter().load_api_keys_config()
        if not config:
            return []

        providers = []
        for provider_name, provider_config in config.items():
            if isinstance(provider_config, dict):
                api_key = provider_config.get("api_key", "")
                if api_key and api_key != "placeholder" and not api_key.startswith("placeholder"):
                    providers.append(provider_name)

        return providers
    except Exception as e:
        logger.warning(f"Could not determine configured providers: {e}")
        return []