"""
YAML Provider Configuration Importer

Replaces CSV-based provider configuration import with YAML-based system.
"""

import yaml
import logging
from pathlib import Path
from typing import Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from modules.database import SessionLocal
from modules.import_path_resolver import get_ecosystems_path, get_system_path
from modules.models import Ecosystem
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules import local_models_overlay

logger = logging.getLogger(__name__)

class YAMLProviderImporter:
    """Imports provider configurations from YAML files."""
    
    def __init__(self, config_dir: Path):
        self.config_dir = Path(config_dir)
        self.db = SessionLocal()
        
    def __del__(self):
        if hasattr(self, 'db'):
            self.db.close()
    
    def import_provider_configs(self) -> Dict[str, Any]:
        """Import provider configurations from YAML files."""
        logger.info("Starting YAML-based provider configuration import...")
        
        results = {
            "providers_imported": 0,
            "ecosystems_updated": 0,
            "errors": [],
            "warnings": []
        }
        
        try:
            # Import LLM provider configurations
            provider_configs = self._import_provider_configs()
            if provider_configs:
                results["providers_imported"] += len(provider_configs)
                logger.info(f"Imported {len(provider_configs)} LLM provider configurations")
            
            # Import voice provider configurations
            voice_configs = self._import_voice_provider_configs()
            if voice_configs:
                results["providers_imported"] += len(voice_configs)
                logger.info(f"Imported {len(voice_configs)} voice provider configurations")

            # Import phone provider configurations
            phone_configs = self._import_phone_provider_configs()
            if phone_configs:
                results["providers_imported"] += len(phone_configs)
                logger.info(f"Imported {len(phone_configs)} phone provider configurations")
            
            # Import video provider configurations
            video_configs = self._import_video_provider_configs()
            if video_configs:
                results["providers_imported"] += len(video_configs)
                logger.info(f"Imported {len(video_configs)} video provider configurations")
            
            # Import ecosystem defaults
            ecosystem_updates = self._import_ecosystem_defaults()
            if ecosystem_updates:
                results["ecosystems_updated"] = len(ecosystem_updates)
                logger.info(f"Updated {len(ecosystem_updates)} ecosystem configurations")
            
            # Ensure all ecosystems inherit provider configs
            self._ensure_provider_inheritance()
            
            logger.info("YAML provider configuration import completed successfully!")
            
        except Exception as e:
            logger.error(f"Error during provider configuration import: {e}")
            results["errors"].append(str(e))
            self.db.rollback()
        
        return results
    
    def _import_provider_configs(self) -> Optional[Dict[str, Any]]:
        """Import provider configurations from YAML file."""
        try:
            provider_configs_file = get_system_path() / "provider_configs.yaml"
            if not provider_configs_file.exists():
                logger.warning("provider_configs.yaml not found, skipping provider import")
                return None
            
            logger.info(f"Reading provider configs from: {provider_configs_file}")
            with open(provider_configs_file, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)
            
            if not data or "providers" not in data:
                logger.warning("No providers found in provider_configs.yaml")
                return None

            try:
                provider_keys = list(data.get("providers", {}).keys())
                logger.info(f"Providers found in YAML: {provider_keys}")
            except Exception as e:
                logger.warning(f"Unable to list providers from YAML: {e}")
            
            # Get system ecosystem (ID 1) - should be admin ecosystem
            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if not system_ecosystem:
                logger.error("System ecosystem (ID 1) not found, cannot import provider configs")
                return None
            
            logger.info(f"Found system ecosystem: {system_ecosystem.name} (ID: {system_ecosystem.id}, slug: {system_ecosystem.slug})")
            
            # Initialize settings
            if system_ecosystem.settings is None:
                system_ecosystem.settings = {}
            elif not isinstance(system_ecosystem.settings, dict):
                logger.warning("System ecosystem settings is not a dict, resetting to empty dict")
                system_ecosystem.settings = {}
            
            # Initialize provider_configs
            if "provider_configs" not in system_ecosystem.settings:
                system_ecosystem.settings["provider_configs"] = {}
            
            # Import each provider with full configuration including display names, types, and capabilities
            for provider_name, provider_data in data["providers"].items():
                logger.info(f"Processing provider from YAML: {provider_name}")
                # Build the provider config structure - handle missing fields gracefully
                provider_config = {
                    "client_class": provider_data["client_class"],
                    "display_name": provider_data.get("display_name", provider_name.title()),
                    "provider_type": provider_data.get("provider_type", "unknown"),
                    "api_key_env": provider_data["api_key_env"],
                    "config_data": provider_data.get("config_data", {}),
                    "is_enabled": provider_data.get("is_enabled", True),
                    "priority": provider_data.get("priority", 999),
                    "capabilities": provider_data.get("capabilities", {})
                }
                
                # Only add LLM-specific fields if they exist in the YAML
                # This allows voice providers like ElevenLabs/Deepgram to omit these fields
                if "default_chat_model" in provider_data:
                    provider_config["default_chat_model"] = provider_data["default_chat_model"]
                if "default_embedding_model" in provider_data:
                    provider_config["default_embedding_model"] = provider_data["default_embedding_model"]
                if "default_reasoning_model" in provider_data:
                    provider_config["default_reasoning_model"] = provider_data["default_reasoning_model"]
                # Merge through any additional provider-specific fields (e.g., default_voice_id, voice_settings)
                for extra_key, extra_val in provider_data.items():
                    if extra_key not in provider_config:
                        provider_config[extra_key] = extra_val
                
                system_ecosystem.settings["provider_configs"][provider_name] = provider_config
                
                # Log provider import with appropriate fields based on provider type
                if "default_chat_model" in provider_data:
                    logger.info(f"Imported LLM provider {provider_name}: {provider_data['default_chat_model']} chat, {provider_data.get('default_embedding_model', 'N/A')} embedding")
                else:
                    logger.info(f"Imported voice provider {provider_name}: {provider_data.get('provider_type', 'unknown')} type")
            
            # Force SQLAlchemy to detect the JSONB field change
            flag_modified(system_ecosystem, "settings")
            self.db.commit()
            logger.info(f"Successfully imported {len(data['providers'])} provider configurations")
            return data["providers"]
            
        except Exception as e:
            logger.error(f"Error importing provider configs: {e}")
            self.db.rollback()
            return None
    
    def _import_ecosystem_defaults(self) -> Optional[Dict[str, Any]]:
        """Import ecosystem default models and settings from individual ecosystem.yaml files."""
        try:
            updated_ecosystems = {}
            
            # Get all ecosystem directories
            ecosystems_dir = get_ecosystems_path()
            if not ecosystems_dir.exists():
                logger.warning("ecosystems directory not found, skipping ecosystem defaults import")
                return None
            
            ecosystem_dirs = [d for d in ecosystems_dir.iterdir() if d.is_dir()]
            logger.info(f"Found {len(ecosystem_dirs)} ecosystem directories: {[d.name for d in ecosystem_dirs]}")
            
            for ecosystem_dir in ecosystem_dirs:
                ecosystem_slug = ecosystem_dir.name
                ecosystem_file = ecosystem_dir / "ecosystem.yaml"
                
                if not ecosystem_file.exists():
                    logger.warning(f"ecosystem.yaml not found in {ecosystem_slug}, skipping")
                    continue
                
                # Load ecosystem configuration
                with open(ecosystem_file, 'r', encoding='utf-8') as f:
                    ecosystem_data = yaml.safe_load(f)
                
                # Find ecosystem in database
                ecosystem = self.db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
                if not ecosystem:
                    logger.warning(f"Ecosystem {ecosystem_slug} not found, skipping defaults")
                    continue
                
                # Check if this ecosystem has default model configurations
                if not any(key in ecosystem_data for key in [
                    'default_llm_provider', 'default_chat_model', 'default_embedding_model', 
                    'default_reasoning_model', 'model_config'
                ]):
                    logger.info(f"No default model configuration found for {ecosystem_slug}, skipping")
                    continue
                
                # Initialize settings
                if not ecosystem.settings:
                    ecosystem.settings = {}
                elif not isinstance(ecosystem.settings, dict):
                    logger.warning(f"Ecosystem {ecosystem_slug} settings is not a dict, resetting to empty dict")
                    ecosystem.settings = {}
                
                # Set default models from model_config (be resilient to partial configs)
                if 'model_config' in ecosystem_data and isinstance(ecosystem_data.get("model_config"), dict):
                    model_config = ecosystem_data["model_config"]
                    
                    default_models = {}
                    text_gen = model_config.get("text_generation")
                    if isinstance(text_gen, dict) and text_gen.get("provider") and text_gen.get("model"):
                        default_models["llm_provider"] = text_gen["provider"]
                        default_models["chat"] = f"{text_gen['provider']}:{text_gen['model']}"
                    
                    embedding = model_config.get("embedding")
                    if isinstance(embedding, dict) and embedding.get("provider") and embedding.get("model"):
                        default_models["embedding"] = f"{embedding['provider']}:{embedding['model']}"
                        # Ecosystem.default_embedding_model column was removed; embedding defaults live in settings.model_config
                    
                    reasoning = model_config.get("reasoning")
                    if isinstance(reasoning, dict) and reasoning.get("provider") and reasoning.get("model"):
                        default_models["reasoning"] = f"{reasoning['provider']}:{reasoning['model']}"
                    
                    if default_models:
                        ecosystem.settings['default_models'] = default_models
                
                # Set chunk settings (canonical source of truth: settings.chunking_config + settings.vector.default_collection)
                chunk_settings_data = ecosystem_data.get("chunk_settings", {})
                default_chunk_size = ecosystem_data.get("default_chunk_size") or chunk_settings_data.get("chunk_size", 512)
                default_chunk_overlap = ecosystem_data.get("default_chunk_overlap") or chunk_settings_data.get("chunk_overlap", 100)
                default_vector_collection = ecosystem_data.get("default_vector_collection", "default")

                ecosystem.settings.setdefault("chunking_config", {})
                ecosystem.settings["chunking_config"]["default_chunk_size"] = default_chunk_size
                ecosystem.settings["chunking_config"]["default_chunk_overlap"] = default_chunk_overlap

                # Preserve the rest of chunk_settings (if provided) in the canonical location.
                if isinstance(chunk_settings_data, dict) and chunk_settings_data:
                    if "default_strategy" in chunk_settings_data:
                        ecosystem.settings["chunking_config"]["default_strategy"] = chunk_settings_data.get("default_strategy")
                    if "min_chunk_size" in chunk_settings_data:
                        ecosystem.settings["chunking_config"]["min_chunk_size"] = chunk_settings_data.get("min_chunk_size")
                    if "max_chunk_size" in chunk_settings_data:
                        ecosystem.settings["chunking_config"]["max_chunk_size"] = chunk_settings_data.get("max_chunk_size")

                    for key in (
                        "adaptive_thresholds",
                        "force_major_heading_breaks",
                        "break_threshold_ratio",
                        "respect_all_section_breaks",
                    ):
                        if key in chunk_settings_data:
                            ecosystem.settings["chunking_config"][key] = chunk_settings_data.get(key)

                    if isinstance(chunk_settings_data.get("strategies"), dict):
                        ecosystem.settings["chunking_config"]["strategies"] = chunk_settings_data.get("strategies", {})

                    if isinstance(chunk_settings_data.get("tokenizer"), dict):
                        ecosystem.settings["chunking_config"]["tokenizer"] = chunk_settings_data.get("tokenizer", {})

                ecosystem.settings.setdefault("vector", {})
                ecosystem.settings["vector"]["default_collection"] = default_vector_collection
                
                # Process model_config section for capability-based models (for UI Model Configuration tab)
                if 'model_config' in ecosystem_data:
                    model_config = ecosystem_data['model_config']
                    capability_models = {}

                    # Convert model_config to capability-based "provider:model"
                    # strings. Two supported shapes:
                    #   - Flat: {provider, model, ...}
                    #   - Fallback-capable: {primary: {provider, model, ...},
                    #                       fallbacks: [{provider, model}, ...]}
                    # Only the primary lands here; runtime fallback selection
                    # is handled by unified_model_resolver.resolve_with_fallbacks().
                    # Older code stringified unknown shapes via str(config),
                    # which silently propagated a Python dict-repr all the way
                    # to litellm and produced an OpenRouter 400 the moment any
                    # agent with agent.model=None hit this fallback path.
                    for capability, config in model_config.items():
                        provider = model = None
                        if isinstance(config, dict):
                            primary = config.get('primary')
                            if isinstance(primary, dict):
                                provider = primary.get('provider')
                                model = primary.get('model')
                            if not (provider and model):
                                provider = config.get('provider')
                                model = config.get('model')

                        if provider and model:
                            capability_models[capability] = f"{provider}:{model}"
                        else:
                            logger.error(
                                "yaml_provider_importer: refusing to convert "
                                "model_config[%r] for %s — unrecognized shape "
                                "(%s: %r). Capability skipped; downstream "
                                "resolver will fall back to default_models / "
                                "provider default.",
                                capability, ecosystem_slug,
                                type(config).__name__, config,
                            )

                    # Store capability models in ecosystem settings
                    ecosystem.settings['capability_models'] = capability_models
                    logger.info(f"Set capability models for {ecosystem_slug}: {capability_models}")
                
                # Update with ecosystem-specific settings
                if 'settings' in ecosystem_data:
                    # IMPORTANT: Merge provider_configs instead of replacing them!
                    # The ecosystem YAML may have provider-specific overrides (e.g., elevenlabs voice_id)
                    # but we don't want to lose the system-level provider configurations.
                    if 'provider_configs' in ecosystem_data['settings']:
                        existing_provider_configs = ecosystem.settings.get('provider_configs', {})
                        yaml_provider_configs = ecosystem_data['settings'].pop('provider_configs')
                        # Merge: ecosystem-specific configs override system configs
                        for provider_name, provider_config in yaml_provider_configs.items():
                            if provider_name in existing_provider_configs:
                                # Deep merge the config
                                existing_provider_configs[provider_name].update(provider_config)
                            else:
                                existing_provider_configs[provider_name] = provider_config
                        ecosystem.settings['provider_configs'] = existing_provider_configs
                        logger.debug(f"Merged provider_configs for {ecosystem_slug}: {list(existing_provider_configs.keys())}")

                    ecosystem.settings.update(ecosystem_data['settings'])

                # Local-models overlay: re-apply AFTER this importer's writes.
                # yaml_provider_importer runs after _seed_ecosystems (where the
                # seeder's apply_to_settings first rewrites routing to ollama
                # for local mode), and unconditionally overwrites
                # `capability_models` from the YAML's model_config — which
                # always carries the cloud defaults. Without this re-apply,
                # local-mode seeds end up with admin.capability_models still
                # pointing at openrouter, every memory recall pings the
                # broken cloud account, agents look like they're hybrid even
                # when the operator picked "all local". No-op when local
                # mode is off.
                ecosystem.settings = local_models_overlay.apply_to_settings(ecosystem.settings)

                updated_ecosystems[ecosystem_slug] = ecosystem_data
                logger.info(f"Updated ecosystem defaults for {ecosystem_slug}")

                # Force SQLAlchemy to detect the JSONB field change for this ecosystem
                flag_modified(ecosystem, "settings")
            
            # Commit all changes
            self.db.commit()
            logger.info(f"Successfully updated {len(updated_ecosystems)} ecosystem configurations")
            return updated_ecosystems
            
        except Exception as e:
            logger.error(f"Error importing ecosystem defaults: {e}")
            self.db.rollback()
            return None
    
    def _ensure_provider_inheritance(self):
        """Ensure all ecosystems inherit provider configs from system ecosystem."""
        try:
            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if not system_ecosystem or "provider_configs" not in system_ecosystem.settings:
                logger.warning("System ecosystem has no provider configs, skipping inheritance")
                return
            
            system_provider_count = len(system_ecosystem.settings.get("provider_configs", {}))
            system_provider_names = list(system_ecosystem.settings.get("provider_configs", {}).keys())
            logger.info(f"System provider configs available for inheritance: {system_provider_count} providers: {system_provider_names}")
            all_ecosystems = self.db.query(Ecosystem).all()
            inherited_count = 0
            
            for ecosystem in all_ecosystems:
                if ecosystem.id != 1:  # Skip system ecosystem
                    if not ecosystem.settings:
                        ecosystem.settings = {}
                    elif not isinstance(ecosystem.settings, dict):
                        logger.warning(f"Ecosystem {ecosystem.name} settings is not a dict, resetting to empty dict")
                        ecosystem.settings = {}
                    
                    # Inherit provider configs from system ecosystem
                    ecosystem.settings["provider_configs"] = system_ecosystem.settings["provider_configs"].copy()
                    inherited_count += 1
                    logger.info(f"Inherited {system_provider_count} provider configs for ecosystem {ecosystem.name} (ID: {ecosystem.id})")
            
            self.db.commit()
            logger.info(f"Successfully inherited provider configs for {inherited_count} ecosystems")
            
        except Exception as e:
            logger.error(f"Error ensuring provider inheritance: {e}")
            self.db.rollback()
    
    def verify_import(self) -> bool:
        """Verify that the provider configurations were imported correctly."""
        try:
            logger.info("=== PROVIDER CONFIGURATION VERIFICATION ===")
            
            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if not system_ecosystem:
                logger.error("System ecosystem not found during verification")
                return False
            
            logger.info(f"System ecosystem found: {system_ecosystem.name} (ID: {system_ecosystem.id}, slug: {system_ecosystem.slug})")
            
            if "provider_configs" not in system_ecosystem.settings:
                logger.error("Provider configs not found in system ecosystem settings")
                return False
            
            provider_count = len(system_ecosystem.settings["provider_configs"])
            logger.info(f"Verification successful: {provider_count} providers configured")
            
            # Detailed provider verification
            logger.info("=== PROVIDER DETAILS ===")
            for provider_name, config in system_ecosystem.settings["provider_configs"].items():
                logger.info(f"Provider: {provider_name}")
                logger.info(f"  Display Name: {config.get('display_name', 'N/A')}")
                logger.info(f"  Provider Type: {config.get('provider_type', 'N/A')}")
                logger.info(f"  Client Class: {config.get('client_class', 'N/A')}")
                logger.info(f"  Default Chat Model: {config.get('default_chat_model', 'N/A')}")
                logger.info(f"  Default Embedding Model: {config.get('default_embedding_model', 'N/A')}")
                logger.info(f"  Default Reasoning Model: {config.get('default_reasoning_model', 'N/A')}")
                logger.info(f"  API Key Env: {config.get('api_key_env', 'N/A')}")
                logger.info(f"  Priority: {config.get('priority', 'N/A')}")
                logger.info(f"  Is Enabled: {config.get('is_enabled', 'N/A')}")
                
                # Log capabilities if present
                capabilities = config.get('capabilities', {})
                if capabilities:
                    logger.info(f"  Capabilities: {capabilities}")
                else:
                    logger.info(f"  Capabilities: None")
                
                # Log config data if present
                config_data = config.get('config_data', {})
                if config_data:
                    logger.info(f"  Config Data: {config_data}")
                else:
                    logger.info(f"  Config Data: None")
                
                logger.info("  ---")
            
            # Verify ecosystem defaults
            logger.info("=== ECOSYSTEM DEFAULTS VERIFICATION ===")
            all_ecosystems = self.db.query(Ecosystem).all()
            for ecosystem in all_ecosystems:
                logger.info(f"Ecosystem: {ecosystem.name} (ID: {ecosystem.id}, slug: {ecosystem.slug})")
                
                if ecosystem.settings and "default_models" in ecosystem.settings:
                    default_models = ecosystem.settings["default_models"]
                    logger.info(f"  Default Models:")
                    logger.info(f"    LLM Provider: {default_models.get('llm_provider', 'N/A')}")
                    logger.info(f"    Chat: {default_models.get('chat', 'N/A')}")
                    logger.info(f"    Embedding: {default_models.get('embedding', 'N/A')}")
                    logger.info(f"    Reasoning: {default_models.get('reasoning', 'N/A')}")
                else:
                    logger.info(f"  Default Models: Not configured")
                
                if ecosystem.settings and "chunking_config" in ecosystem.settings:
                    chunking_config = ecosystem.settings.get("chunking_config") or {}
                    vector_cfg = ecosystem.settings.get("vector") or {}
                    logger.info("  Chunking Config:")
                    logger.info(f"    Default Chunk Size: {chunking_config.get('default_chunk_size', 'N/A')}")
                    logger.info(f"    Default Chunk Overlap: {chunking_config.get('default_chunk_overlap', 'N/A')}")
                    logger.info(f"    Vector Collection: {vector_cfg.get('default_collection', 'N/A')}")
                else:
                    logger.info("  Chunking Config: Not configured")
                
                # Check if provider configs are inherited
                if ecosystem.settings and "provider_configs" in ecosystem.settings:
                    inherited_providers = len(ecosystem.settings["provider_configs"])
                    logger.info(f"  Inherited Providers: {inherited_providers}")
                else:
                    logger.info(f"  Inherited Providers: None")
                
                logger.info("  ---")
            
            logger.info("=== END PROVIDER CONFIGURATION VERIFICATION ===")
            return True
            
        except Exception as e:
            logger.error(f"Verification failed: {e}")
            import traceback
            logger.error(f"Traceback: {traceback.format_exc()}")
            return False
    
    def verify_model_capabilities(self) -> bool:
        """Verify that model capabilities are properly configured and accessible."""
        try:
            logger.info("=== MODEL CAPABILITIES VERIFICATION ===")
            
            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if not system_ecosystem:
                logger.error("System ecosystem not found during model capabilities verification")
                return False
            
            if "provider_configs" not in system_ecosystem.settings:
                logger.error("Provider configs not found in system ecosystem settings")
                return False
            
            # Check each provider's model capabilities
            for provider_name, config in system_ecosystem.settings["provider_configs"].items():
                logger.info(f"=== {provider_name.upper()} MODEL CAPABILITIES ===")
                
                # Check if provider is enabled
                if not config.get('is_enabled', False):
                    logger.warning(f"  Provider {provider_name} is DISABLED")
                    continue
                
                # Verify default models are configured
                chat_model = config.get('default_chat_model')
                embedding_model = config.get('default_embedding_model')
                reasoning_model = config.get('default_reasoning_model')
                
                logger.info(f"  Default Chat Model: {chat_model}")
                logger.info(f"  Default Embedding Model: {embedding_model}")
                logger.info(f"  Default Reasoning Model: {reasoning_model}")
                
                # Check capabilities
                capabilities = config.get('capabilities', {})
                if capabilities:
                    logger.info(f"  Capabilities:")
                    for cap_name, cap_value in capabilities.items():
                        logger.info(f"    {cap_name}: {cap_value}")
                else:
                    logger.warning(f"  No capabilities configured for {provider_name}")
                
                # Check config data
                config_data = config.get('config_data', {})
                if config_data:
                    logger.info(f"  Config Data:")
                    for config_key, config_value in config_data.items():
                        logger.info(f"    {config_key}: {config_value}")
                
                # Verify API key environment variable
                api_key_env = config.get('api_key_env')
                if api_key_env:
                    logger.info(f"  API Key Environment Variable: {api_key_env}")
                    # Note: We don't check if the env var is actually set to avoid exposing keys
                else:
                    logger.warning(f"  No API key environment variable configured for {provider_name}")
                
                logger.info(f"  Priority: {config.get('priority', 'N/A')}")
                logger.info("  ---")
            
            # Verify ecosystem-specific model configurations
            logger.info("=== ECOSYSTEM MODEL CONFIGURATIONS ===")
            all_ecosystems = self.db.query(Ecosystem).all()
            for ecosystem in all_ecosystems:
                logger.info(f"Ecosystem: {ecosystem.name} (ID: {ecosystem.id})")
                
                if ecosystem.settings and "default_models" in ecosystem.settings:
                    default_models = ecosystem.settings["default_models"]
                    logger.info(f"  Default Models Configuration:")
                    logger.info(f"    LLM Provider: {default_models.get('llm_provider', 'N/A')}")
                    logger.info(f"    Chat Model: {default_models.get('chat', 'N/A')}")
                    logger.info(f"    Embedding Model: {default_models.get('embedding', 'N/A')}")
                    logger.info(f"    Reasoning Model: {default_models.get('reasoning', 'N/A')}")
                    
                    # Verify model format (should be provider:model)
                    chat_model = default_models.get('chat', '')
                    if ':' in chat_model:
                        provider, model = chat_model.split(':', 1)
                        logger.info(f"    Chat Model Parsed: Provider={provider}, Model={model}")
                    else:
                        logger.warning(f"    Chat Model Format Issue: {chat_model} (should be provider:model)")
                    
                    reasoning_model = default_models.get('reasoning', '')
                    if ':' in reasoning_model:
                        provider, model = reasoning_model.split(':', 1)
                        logger.info(f"    Reasoning Model Parsed: Provider={provider}, Model={model}")
                    else:
                        logger.warning(f"    Reasoning Model Format Issue: {reasoning_model} (should be provider:model)")
                else:
                    logger.warning(f"  No default models configured for {ecosystem.name}")
                
                logger.info("  ---")
            
            logger.info("=== END MODEL CAPABILITIES VERIFICATION ===")
            return True
            
        except Exception as e:
            logger.error(f"Model capabilities verification failed: {e}")
            import traceback
            logger.error(f"Traceback: {traceback.format_exc()}")
            return False
    
    def _import_voice_provider_configs(self) -> Optional[Dict[str, Any]]:
        """Import voice provider configurations from voice_providers.yaml."""
        try:
            voice_providers_file = get_system_path() / "voice_providers.yaml"
            if not voice_providers_file.exists():
                logger.warning("voice_providers.yaml not found, skipping voice provider import")
                return None
            
            logger.info(f"Reading voice provider configs from: {voice_providers_file}")
            with open(voice_providers_file, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)
            
            if not data or "providers" not in data:
                logger.warning("No providers found in voice_providers.yaml")
                return None
            
            # Get system ecosystem (admin)
            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if not system_ecosystem:
                logger.error("System ecosystem not found for voice provider import")
                return None
            
            # Initialize settings
            if system_ecosystem.settings is None:
                system_ecosystem.settings = {}
            if "provider_configs" not in system_ecosystem.settings:
                system_ecosystem.settings["provider_configs"] = {}
            
            # Import each voice provider
            for provider_name, provider_data in data["providers"].items():
                logger.info(f"Processing voice provider: {provider_name}")
                
                # Build the provider config structure
                provider_config = {
                    "display_name": provider_data.get("display_name", provider_name.title()),
                    "provider_type": provider_data.get("provider_type", "voice"),
                    "is_enabled": provider_data.get("is_active", True),
                    "is_public": provider_data.get("is_public", True),
                    "is_default": provider_data.get("is_default", False),
                    "description": provider_data.get("description", ""),
                    "connection_config": provider_data.get("connection_config", {}),
                    "voice_settings": provider_data.get("voice_settings", {}),
                    "audio_settings": provider_data.get("audio_settings", {}),
                    "capabilities": provider_data.get("capabilities", {}),
                    "processing_capabilities": provider_data.get("processing_capabilities", []),
                    "rate_limits": provider_data.get("rate_limits", {}),
                    "supported_languages": provider_data.get("supported_languages", []),
                    "supported_voices": provider_data.get("supported_voices", []),
                }
                
                system_ecosystem.settings["provider_configs"][provider_name] = provider_config
                logger.info(f"Imported voice provider: {provider_name}")
            
            # Force SQLAlchemy to detect the JSONB field change
            flag_modified(system_ecosystem, "settings")
            self.db.commit()
            logger.info(f"Successfully imported {len(data['providers'])} voice provider configurations")
            return data["providers"]
            
        except Exception as e:
            logger.error(f"Error importing voice provider configs: {e}")
            raise

    def _import_phone_provider_configs(self) -> Optional[Dict[str, Any]]:
        """Import phone provider configurations from phone_providers.yaml."""
        try:
            phone_providers_file = get_system_path() / "phone_providers.yaml"
            if not phone_providers_file.exists():
                logger.warning("phone_providers.yaml not found, skipping phone provider import")
                return None

            logger.info("Reading phone provider configs from: %s", phone_providers_file)
            with open(phone_providers_file, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)

            if not data or "providers" not in data:
                logger.warning("No providers found in phone_providers.yaml")
                return None

            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if not system_ecosystem:
                logger.error("System ecosystem not found for phone provider import")
                return None

            if system_ecosystem.settings is None:
                system_ecosystem.settings = {}
            if "provider_configs" not in system_ecosystem.settings:
                system_ecosystem.settings["provider_configs"] = {}

            for provider_name, provider_data in data["providers"].items():
                logger.info("Processing phone provider: %s", provider_name)
                provider_config = {
                    "display_name": provider_data.get("display_name", provider_name.title()),
                    "provider_type": provider_data.get("provider_type", "phone"),
                    "is_enabled": provider_data.get("is_active", True),
                    "is_public": provider_data.get("is_public", True),
                    "is_default": provider_data.get("is_default", False),
                    "description": provider_data.get("description", ""),
                    "connection_config": provider_data.get("connection_config", {}),
                    "capabilities": provider_data.get("capabilities", {}),
                }
                system_ecosystem.settings["provider_configs"][provider_name] = provider_config

            flag_modified(system_ecosystem, "settings")
            self.db.commit()
            logger.info("Successfully imported %d phone provider configurations", len(data["providers"]))
            return data["providers"]
        except Exception as e:
            logger.error("Error importing phone provider configs: %s", e)
            raise
    
    def _import_video_provider_configs(self) -> Optional[Dict[str, Any]]:
        """Import video provider configurations from video_providers.yaml."""
        try:
            video_providers_file = get_system_path() / "video_providers.yaml"
            if not video_providers_file.exists():
                logger.warning("video_providers.yaml not found, skipping video provider import")
                return None
            
            logger.info(f"Reading video provider configs from: {video_providers_file}")
            with open(video_providers_file, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)
            
            if not data or "providers" not in data:
                logger.warning("No providers found in video_providers.yaml")
                return None
            
            # Get system ecosystem (admin)
            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if not system_ecosystem:
                logger.error("System ecosystem not found for video provider import")
                return None
            
            # Initialize settings
            if system_ecosystem.settings is None:
                system_ecosystem.settings = {}
            if "provider_configs" not in system_ecosystem.settings:
                system_ecosystem.settings["provider_configs"] = {}
            
            # Import each video provider
            for provider_name, provider_data in data["providers"].items():
                logger.info(f"Processing video provider: {provider_name}")
                
                # Build the provider config structure
                provider_config = {
                    "display_name": provider_data.get("display_name", provider_name.title()),
                    "provider_type": provider_data.get("provider_type", "video"),
                    "is_enabled": provider_data.get("is_active", True),
                    "is_public": provider_data.get("is_public", True),
                    "is_default": provider_data.get("is_default", False),
                    "description": provider_data.get("description", ""),
                    "connection_config": provider_data.get("connection_config", {}),
                    "video_settings": provider_data.get("video_settings", {}),
                    "capabilities": provider_data.get("capabilities", {}),
                    "processing_capabilities": provider_data.get("processing_capabilities", []),
                    "rate_limits": provider_data.get("rate_limits", {}),
                    "supported_languages": provider_data.get("supported_languages", []),
                    "supported_resolutions": provider_data.get("supported_resolutions", []),
                    "supported_formats": provider_data.get("supported_formats", []),
                    "default_avatars": provider_data.get("default_avatars", []),
                    "default_voices": provider_data.get("default_voices", []),
                    "emotions": provider_data.get("emotions", []),
                    "cost_tracking": provider_data.get("cost_tracking", {}),
                }
                
                system_ecosystem.settings["provider_configs"][provider_name] = provider_config
                logger.info(f"Imported video provider: {provider_name}")
            
            # Force SQLAlchemy to detect the JSONB field change
            flag_modified(system_ecosystem, "settings")
            self.db.commit()
            logger.info(f"Successfully imported {len(data['providers'])} video provider configurations")
            return data["providers"]
            
        except Exception as e:
            logger.error(f"Error importing video provider configs: {e}")
            raise 