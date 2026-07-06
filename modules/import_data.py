# modules/import_data.py

import csv
import os
import logging
import yaml
import requests
from pathlib import Path
from typing import Dict, List, Any, Optional, Set, Tuple
from sqlalchemy.orm import Session
from slugify import slugify

from modules.database import SessionLocal
from modules.models import Ecosystem, User, Agent, UserEcosystemMembership, ContentCategory

logger = logging.getLogger(__name__)


class ModelValidationError(Exception):
    """Raised when agent model validation fails during seeding."""
    pass


class AgentModelValidator:
    """
    Validates agent model names against provider APIs before seeding.

    This prevents seeding agents with invalid/nonexistent model names,
    which would cause LLM calls to fail and trigger the degradation system.

    Supports validation for all LLM providers by using each provider's
    list_models() method from the provider infrastructure.
    """

    # API endpoints for direct validation (fallback when provider client unavailable)
    PROVIDER_API_ENDPOINTS = {
        "openrouter": "https://openrouter.ai/api/v1/models",
        "openai": "https://api.openai.com/v1/models",
        "anthropic": "https://api.anthropic.com/v1/models",
        "mistral": "https://api.mistral.ai/v1/models",
    }

    # Providers that don't require API validation (local or no model list endpoint)
    SKIP_VALIDATION_PROVIDERS = {"ollama", "local", "custom"}

    def __init__(self, imports_dir: str = "imports", api_keys_path: str = "config/api_keys.yaml"):
        self.imports_dir = Path(imports_dir)
        self.api_keys_path = Path(api_keys_path)
        self._models_cache: Dict[str, Set[str]] = {}

    def _load_api_key(self, provider: str) -> Optional[str]:
        """Load API key for a provider from config/api_keys.yaml."""
        if not self.api_keys_path.exists():
            logger.warning(f"API keys config not found: {self.api_keys_path}")
            return None

        try:
            with open(self.api_keys_path, 'r') as f:
                config = yaml.safe_load(f) or {}

            # Handle both string and dict formats
            # Also handle provider name variants (e.g., "google" vs "gemini")
            provider_variants = [provider, provider.replace("_", "")]
            if provider == "gemini":
                provider_variants.append("google")
            elif provider == "google":
                provider_variants.append("gemini")

            for prov_name in provider_variants:
                provider_config = config.get(prov_name)
                if provider_config:
                    if isinstance(provider_config, str):
                        return provider_config if provider_config != "placeholder" else None
                    elif isinstance(provider_config, dict):
                        key = provider_config.get("api_key", "")
                        return key if key and key != "placeholder" else None
            return None
        except Exception as e:
            logger.warning(f"Error loading API key for {provider}: {e}")
            return None

    def _create_provider_client(self, provider: str, api_key: str):
        """
        Create a provider client for model listing.

        Uses the provider's native list_models() method for accurate validation.
        """
        try:
            if provider == "openrouter":
                from modules.providers.openrouter import Client as OpenRouterClient
                return OpenRouterClient(api_key=api_key)
            elif provider == "openai":
                from modules.providers.openai import Client as OpenAIClient
                return OpenAIClient(api_key=api_key)
            elif provider == "anthropic":
                from modules.providers.anthropic import Client as AnthropicClient
                return AnthropicClient(api_key=api_key)
            elif provider in ("gemini", "google"):
                from modules.providers.gemini import Client as GeminiClient
                return GeminiClient(api_key=api_key)
            elif provider == "mistral":
                from modules.providers.mistral import Client as MistralClient
                return MistralClient(api_key=api_key)
            elif provider == "huggingface":
                from modules.providers.huggingface import Client as HuggingFaceClient
                return HuggingFaceClient(api_key=api_key)
            else:
                logger.debug(f"No dedicated client for provider {provider}, will use direct API call")
                return None
        except Exception as e:
            logger.warning(f"Failed to create client for {provider}: {e}")
            return None

    def _fetch_models_via_client(self, provider: str, client) -> Set[str]:
        """Fetch models using provider client's list_models()."""
        try:
            models_list = client.list_models()
            # Extract model IDs/names from the response
            model_ids = set()
            for model in models_list:
                if isinstance(model, dict):
                    # Try common keys for model ID
                    model_id = model.get("id") or model.get("name") or model.get("model")
                    if model_id:
                        model_ids.add(model_id)
                elif isinstance(model, str):
                    model_ids.add(model)
            return model_ids
        except Exception as e:
            logger.warning(f"Failed to fetch models via client for {provider}: {e}")
            return set()

    def _fetch_models_via_api(self, provider: str, api_key: str) -> Set[str]:
        """Fetch models via direct API call (fallback method)."""
        endpoint = self.PROVIDER_API_ENDPOINTS.get(provider)
        if not endpoint:
            logger.warning(f"No API endpoint configured for provider {provider}")
            return set()

        try:
            headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
            # Anthropic uses different auth header
            if provider == "anthropic":
                headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}

            response = requests.get(endpoint, headers=headers, timeout=30)
            response.raise_for_status()

            data = response.json()
            models = set()

            # Handle different response formats
            model_list = data.get("data", data.get("models", []))
            if isinstance(model_list, list):
                for m in model_list:
                    if isinstance(m, dict):
                        model_id = m.get("id") or m.get("name") or m.get("model")
                        if model_id:
                            models.add(model_id)
                    elif isinstance(m, str):
                        models.add(m)

            return models
        except Exception as e:
            logger.warning(f"Failed to fetch models via API for {provider}: {e}")
            return set()

    def _fetch_models_for_provider(self, provider: str) -> Set[str]:
        """
        Fetch available models for a provider.

        Strategy:
        1. Try to use provider client's list_models() (most accurate)
        2. Fall back to direct API call if client unavailable
        3. Return empty set if validation cannot be performed
        """
        if provider in self._models_cache:
            return self._models_cache[provider]

        if provider in self.SKIP_VALIDATION_PROVIDERS:
            logger.info(f"Skipping model validation for provider {provider} (local/custom)")
            return set()  # Empty = skip validation

        api_key = self._load_api_key(provider)
        if not api_key:
            logger.warning(f"No API key available for provider {provider}")
            return set()

        # Try using provider client first
        client = self._create_provider_client(provider, api_key)
        if client:
            models = self._fetch_models_via_client(provider, client)
            if models:
                logger.info(f"Fetched {len(models)} models from {provider} via client")
                self._models_cache[provider] = models
                return models

        # Fall back to direct API call
        models = self._fetch_models_via_api(provider, api_key)
        if models:
            logger.info(f"Fetched {len(models)} models from {provider} via API")
            self._models_cache[provider] = models

        return models

    def _scan_agent_models(self) -> List[Tuple[str, str, str, str]]:
        """
        Scan package-based agent imports and extract provider + model combinations.

        Returns list of tuples: (ecosystem_name, agent_name, provider, model_name)
        """
        agent_models = []
        try:
            from modules.yaml_importer import YAMLImporter

            importer = YAMLImporter(self.imports_dir)
            all_data = importer.import_all()
            for agent in all_data.get("agents", []):
                if not isinstance(agent, dict):
                    continue

                model = agent.get("model")
                provider = str(agent.get("provider", "")).strip().lower()
                agent_name = agent.get("name", agent.get("slug", "unknown"))
                ecosystem_name = agent.get("ecosystem_name", "unknown")

                if model and provider:
                    agent_models.append((ecosystem_name, agent_name, provider, model))
        except Exception as e:
            logger.warning(f"Error scanning package agent models from {self.imports_dir}: {e}")

        return agent_models

    def validate(self, strict: bool = True) -> Dict[str, Any]:
        """
        Validate all agent models against their providers.

        Args:
            strict: If True, raises ModelValidationError on invalid models.
                   If False, just logs warnings and returns results.

        Returns:
            Dict with validation results:
            {
                "valid": bool,
                "total_checked": int,
                "providers_checked": list,
                "invalid_models": [{"ecosystem": str, "agent": str, "provider": str, "model": str}],
                "skipped_providers": [{"provider": str, "reason": str}]
            }
        """
        result = {
            "valid": True,
            "total_checked": 0,
            "providers_checked": [],
            "invalid_models": [],
            "skipped_providers": [],
        }

        # Scan all agent models
        agent_models = self._scan_agent_models()
        if not agent_models:
            logger.info("No agent models found to validate")
            return result

        # Group by provider
        providers_to_check: Dict[str, List[Tuple[str, str, str]]] = {}
        for ecosystem, agent_name, provider, model in agent_models:
            if provider not in providers_to_check:
                providers_to_check[provider] = []
            providers_to_check[provider].append((ecosystem, agent_name, model))

        logger.info(f"Validating models for {len(providers_to_check)} provider(s): {list(providers_to_check.keys())}")

        # Validate models for each provider
        for provider, models in providers_to_check.items():
            if provider in self.SKIP_VALIDATION_PROVIDERS:
                result["skipped_providers"].append({
                    "provider": provider,
                    "reason": "Local/custom provider - no API validation"
                })
                continue

            available_models = self._fetch_models_for_provider(provider)
            if not available_models:
                result["skipped_providers"].append({
                    "provider": provider,
                    "reason": "Could not fetch models (no API key or API error)"
                })
                logger.warning(f"Skipping validation for {provider}: no model list available")
                continue

            result["providers_checked"].append(provider)

            for ecosystem, agent_name, model in models:
                result["total_checked"] += 1

                if model not in available_models:
                    result["valid"] = False
                    invalid_entry = {
                        "ecosystem": ecosystem,
                        "agent": agent_name,
                        "provider": provider,
                        "model": model,
                    }
                    result["invalid_models"].append(invalid_entry)
                    logger.error(
                        f"INVALID MODEL: Agent '{agent_name}' in ecosystem '{ecosystem}' "
                        f"uses model '{model}' which does not exist on {provider}"
                    )

        # Report results
        if result["valid"]:
            logger.info(
                f"Model validation PASSED: {result['total_checked']} models verified "
                f"across {len(result['providers_checked'])} provider(s)"
            )
        else:
            error_msg = f"Model validation FAILED: {len(result['invalid_models'])} invalid model(s) found:\n"
            for inv in result["invalid_models"]:
                error_msg += f"  - {inv['ecosystem']}/{inv['agent']}: {inv['provider']}/{inv['model']}\n"

            logger.error(error_msg)

            if strict:
                raise ModelValidationError(error_msg)

        return result


def validate_agent_models(imports_dir: str = "imports", strict: bool = True) -> Dict[str, Any]:
    """
    Validate all agent models before seeding.

    This function should be called before import_all_data() to ensure
    all agent model names are valid. Invalid models cause LLM failures
    which trigger the degradation system and disable ecosystems.

    Args:
        imports_dir: Path to imports directory
        strict: If True, raises ModelValidationError on failure

    Returns:
        Validation results dict

    Raises:
        ModelValidationError: If strict=True and invalid models found
    """
    validator = AgentModelValidator(imports_dir)
    return validator.validate(strict=strict)


class SeedingPreflightValidator:
    """
    Pre-flight validation before seeding to prevent failure states.

    Checks:
    1. At least one LLM provider has valid API keys
    2. Provider API is reachable
    3. Vector/embedding infrastructure exists (optional)
    4. Basic system health

    This prevents seeding agents that will immediately fail and trigger
    the degradation system.
    """

    def __init__(self, api_keys_path: str = "config/api_keys.yaml"):
        self.api_keys_path = Path(api_keys_path)

    def _check_llm_provider_available(self) -> Dict[str, Any]:
        """Check that at least one LLM provider has valid API keys."""
        result = {
            "passed": False,
            "providers_with_keys": [],
            "providers_without_keys": [],
            "message": "",
        }

        if not self.api_keys_path.exists():
            result["message"] = f"API keys config not found: {self.api_keys_path}"
            return result

        try:
            with open(self.api_keys_path, 'r') as f:
                config = yaml.safe_load(f) or {}

            # LLM providers we check for
            llm_providers = [
                "openrouter", "openai", "anthropic", "gemini", "google",
                "mistral", "cohere", "together", "perplexity", "groq", "deepseek"
            ]

            for provider in llm_providers:
                provider_config = config.get(provider)
                if not provider_config:
                    result["providers_without_keys"].append(provider)
                    continue

                # Check if it's a valid key (not placeholder)
                if isinstance(provider_config, str):
                    if provider_config and provider_config not in ("placeholder", "your_api_key_here", ""):
                        result["providers_with_keys"].append(provider)
                    else:
                        result["providers_without_keys"].append(provider)
                elif isinstance(provider_config, dict):
                    key = provider_config.get("api_key", "")
                    if key and key not in ("placeholder", "your_api_key_here", ""):
                        result["providers_with_keys"].append(provider)
                    else:
                        result["providers_without_keys"].append(provider)
                else:
                    result["providers_without_keys"].append(provider)

            if result["providers_with_keys"]:
                result["passed"] = True
                result["message"] = f"Found {len(result['providers_with_keys'])} LLM provider(s) with API keys: {', '.join(result['providers_with_keys'])}"
            else:
                result["message"] = "No LLM providers have valid API keys. Agents will fail immediately after seeding."

            return result

        except Exception as e:
            result["message"] = f"Error checking API keys: {e}"
            return result

    def _check_vector_infrastructure(self) -> Dict[str, Any]:
        """Check that vector database infrastructure exists."""
        result = {
            "passed": False,
            "chromadb_available": False,
            "embedding_provider": None,
            "message": "",
        }

        try:
            # Check ChromaDB connectivity
            import os
            chroma_host = os.environ.get("CHROMA_HOST", "chroma")
            chroma_port = int(os.environ.get("CHROMA_PORT", "8000"))

            try:
                import chromadb
                from chromadb.config import Settings as _ChromaSettings
                # anonymized_telemetry=False — without this, chromadb's
                # client-side posthog tries to call its `capture()` with
                # an old signature and spams the API logs with
                # "capture() takes 1 positional argument but 3 were given".
                # The compose env var only covers the server image.
                client = chromadb.HttpClient(
                    host=chroma_host,
                    port=chroma_port,
                    settings=_ChromaSettings(anonymized_telemetry=False),
                )
                client.heartbeat()
                result["chromadb_available"] = True
                result["passed"] = True
                result["message"] = f"ChromaDB available at {chroma_host}:{chroma_port}"
            except Exception as e:
                result["message"] = f"ChromaDB not available ({chroma_host}:{chroma_port}): {e}"

            return result

        except ImportError:
            result["message"] = "chromadb package not installed"
            return result
        except Exception as e:
            result["message"] = f"Error checking vector infrastructure: {e}"
            return result

    def run_preflight_checks(self, strict: bool = False) -> Dict[str, Any]:
        """
        Run all pre-flight checks.

        Args:
            strict: If True, raises exception on critical failures

        Returns:
            Dict with check results
        """
        results = {
            "all_passed": True,
            "critical_passed": True,
            "checks": {},
            "warnings": [],
            "errors": [],
        }

        # Check 1: LLM provider availability (critical)
        llm_check = self._check_llm_provider_available()
        results["checks"]["llm_provider"] = llm_check
        if not llm_check["passed"]:
            results["critical_passed"] = False
            results["all_passed"] = False
            results["errors"].append(llm_check["message"])
            logger.error(f"[PREFLIGHT] LLM check failed: {llm_check['message']}")
        else:
            logger.info(f"[PREFLIGHT] LLM check passed: {llm_check['message']}")

        # Check 2: Vector infrastructure (warning only)
        vector_check = self._check_vector_infrastructure()
        results["checks"]["vector_infrastructure"] = vector_check
        if not vector_check["passed"]:
            results["all_passed"] = False
            results["warnings"].append(vector_check["message"])
            logger.warning(f"[PREFLIGHT] Vector check warning: {vector_check['message']}")
        else:
            logger.info(f"[PREFLIGHT] Vector check passed: {vector_check['message']}")

        # Summary
        if results["all_passed"]:
            logger.info("[PREFLIGHT] All pre-flight checks passed")
        elif results["critical_passed"]:
            logger.warning(
                f"[PREFLIGHT] Pre-flight checks completed with warnings: "
                f"{len(results['warnings'])} warning(s)"
            )
        else:
            error_msg = f"Pre-flight checks FAILED with {len(results['errors'])} critical error(s)"
            logger.error(f"[PREFLIGHT] {error_msg}")
            if strict:
                raise ModelValidationError(error_msg + ": " + "; ".join(results["errors"]))

        return results


def run_seeding_preflight(
    api_keys_path: str = "config/api_keys.yaml",
    strict: bool = False
) -> Dict[str, Any]:
    """
    Run pre-flight validation before seeding.

    This should be called at the start of any seeding operation to ensure
    the system has the minimum required configuration for agents to function.

    Args:
        api_keys_path: Path to API keys config
        strict: If True, raises exception on critical failures

    Returns:
        Pre-flight check results
    """
    validator = SeedingPreflightValidator(api_keys_path)
    return validator.run_preflight_checks(strict=strict)

# Fix bcrypt version issue by using a more robust password hashing approach
try:
    from passlib.context import CryptContext
    pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
except Exception as e:
    logger.warning(f"Failed to initialize bcrypt password context: {e}")
    # Fallback to simple hashing for development
    import hashlib
    class SimplePasswordContext:
        def hash(self, password):
            return hashlib.sha256(password.encode()).hexdigest()
    pwd_context = SimplePasswordContext()

class DataImporter:
    """Compatibility wrapper for package/YAML seeding and category helpers."""
    
    def __init__(self, imports_dir: str = "imports"):
        self.imports_dir = Path(imports_dir)
        self.db = SessionLocal()
        
    def __del__(self):
        if hasattr(self, 'db'):
            self.db.close()
    
    def _ensure_all_ecosystems_active(self):
        """Ensure all ecosystems are active after import."""
        try:
            inactive_ecosystems = self.db.query(Ecosystem).filter_by(is_active=False).all()
            if inactive_ecosystems:
                for ecosystem in inactive_ecosystems:
                    ecosystem.is_active = True
                    logger.info(f"Activated ecosystem: {ecosystem.name} (slug: {ecosystem.slug})")
                self.db.commit()
                logger.info(f"Activated {len(inactive_ecosystems)} previously inactive ecosystems")
            else:
                logger.info("All ecosystems are already active")
        except Exception as e:
            logger.error(f"Error activating ecosystems: {e}")
            self.db.rollback()

    def scan_and_import_all(self, skip_model_validation: bool = False, skip_preflight: bool = False) -> Dict[str, Any]:
        """Seed package-based import data from YAML."""
        logger.info("=== scan_and_import_all started (package/YAML mode) ===")
        results: Dict[str, Any] = {"preflight_validation": None}

        if not skip_preflight:
            logger.info("=== Running pre-flight system checks ===")
            try:
                results["preflight_validation"] = run_seeding_preflight(strict=False)
            except Exception as e:
                logger.warning("Pre-flight checks failed with error: %s", e)
                results["preflight_validation"] = {"error": str(e)}

        from modules.yaml_seeder import YAMLSeeder

        seeder = YAMLSeeder(self.imports_dir)
        if getattr(seeder, "db", None) is not self.db:
            try:
                seeder.db.close()
            except Exception:
                pass
            seeder.db = self.db

        seed_results = seeder.seed_all(skip_model_validation=skip_model_validation)
        if results["preflight_validation"] is not None:
            seed_results["preflight_validation"] = results["preflight_validation"]

        logger.info("=== scan_and_import_all completed (package/YAML mode) ===")
        return seed_results
    
    def validate_csv_files(self) -> Dict[str, List[str]]:
        """CSV validation has been removed."""
        raise RuntimeError(
            "CSV import validation has been removed. LaborForge seeds from package/YAML imports."
        )
        
        # Original CSV validation code commented out below:
        # validation_errors = {
        #     "ecosystems": [],
        #     "users": [],
        #     "agents": [],
        #     "tools": []
        # }
        # 
    def _import_tool_configs(self) -> List[Dict[str, Any]]:
        """
        DEPRECATED: Tool configuration import via CSV.

        The legacy ToolRegistry system has been replaced by MCP (Model Context Protocol).
        Tools are now:
        - Defined by standalone MCP server packages in imports/packages/mcp_servers/
        - Stored in MCPServerDefinition and MCPServerInstance tables
        - Discovered dynamically via MCPDiscoveredTool
        - Access controlled via AgentMCPPermission

        This method is kept as a no-op for backward compatibility.
        """
        logger.info("Tool config import skipped - legacy ToolRegistry replaced by MCP tool system")
        return []

    def _import_ecosystem(self, ecosystem_dir: Path) -> Optional[Dict[str, Any]]:
        """CSV ecosystem import has been removed."""
        raise RuntimeError(
            f"CSV ecosystem import has been removed for '{ecosystem_dir}'. Use package/YAML seeding instead."
        )
    
    def _import_users(self, ecosystem_dir: Path, ecosystem_name: str) -> List[Dict[str, Any]]:
        """CSV user import has been removed."""
        raise RuntimeError(
            f"CSV user import has been removed for ecosystem '{ecosystem_name}'. Use package/YAML seeding instead."
        )
    
    def _import_agents(self, ecosystem_dir: Path, ecosystem_name: str) -> List[Dict[str, Any]]:
        """CSV agent import has been removed."""
        raise RuntimeError(
            f"CSV agent import has been removed for ecosystem '{ecosystem_name}'. Use package/YAML seeding instead."
        )
    
    def _create_ecosystem_from_row(self, row: Dict[str, str]) -> Dict[str, Any]:
        """Create ecosystem from CSV row."""
        logger.info(f"=== _create_ecosystem_from_row started ===")
        try:
            logger.info(f"DEBUG: Row type: {type(row)}")
            logger.info(f"DEBUG: Row content: {row}")
            logger.info(f"DEBUG: Row keys: {list(row.keys()) if hasattr(row, 'keys') else 'No keys'}")
            
            # Validate row structure
            if not isinstance(row, dict):
                logger.error(f"Invalid row type: {type(row)}, expected dict")
                return {"error": f"Invalid row type: {type(row)}, expected dict"}
            
            if not row:
                logger.error("Empty row data")
                return {"error": "Empty row data"}
            
            # Required fields
            logger.info("DEBUG: About to extract name field")
            name = row.get('name', '').strip()
            logger.info(f"DEBUG: name = '{name}'")
            
            logger.info("DEBUG: About to extract slug field")
            slug = row.get('slug', '').strip() or slugify(name)
            logger.info(f"DEBUG: slug = '{slug}'")
            
            logger.info("DEBUG: About to extract description field")
            description = row.get('description', '').strip()
            logger.info(f"DEBUG: description = '{description}'")
            
            logger.info(f"Creating ecosystem: name='{name}', slug='{slug}', description='{description}'")
            
            if not name:
                logger.error("Ecosystem name is required")
                return {"error": "Ecosystem name is required"}
            
            # Validate slug format
            if not slug or not slug.replace('-', '').replace('_', '').isalnum():
                logger.error(f"Invalid slug format: {slug}")
                return {"error": f"Invalid slug format: {slug}"}
            
            # Check if ecosystem already exists
            logger.info("DEBUG: About to check if ecosystem already exists")
            existing = self.db.query(Ecosystem).filter_by(slug=slug).first()
            if existing:
                logger.info(f"Ecosystem {name} (slug: {slug}) already exists with id {existing.id}, is_active={existing.is_active}")
                return {"status": "exists", "name": name, "slug": slug, "id": existing.id}
            
            # Parse settings and add primary_agent_name if provided
            logger.info("DEBUG: About to parse settings field")
            settings = self._parse_json_field(row.get('settings', '{}'))
            logger.info(f"DEBUG: settings = {settings}")
            
            # Validate settings is a dict
            if not isinstance(settings, dict):
                logger.warning(f"Settings field is not a dict, resetting to empty dict. Type: {type(settings)}, Value: {settings}")
                settings = {}
            
            logger.info("DEBUG: About to extract primary_agent_name field")
            primary_agent_name = row.get('primary_agent_name', '').strip()
            logger.info(f"DEBUG: primary_agent_name = '{primary_agent_name}'")
            
            if primary_agent_name:
                settings['primary_agent_name'] = primary_agent_name
                logger.info(f"Set primary_agent_name for {name}: {primary_agent_name}")
            
            logger.info(f"Creating new ecosystem with settings: {settings}")
            
            # Create new ecosystem - always set is_active to true for imported ecosystems
            logger.info("DEBUG: About to create Ecosystem object")
            ecosystem = Ecosystem(
                name=name,
                slug=slug,
                description=description,
                ecosystem_prompt=row.get('ecosystem_prompt', '').strip(),
                system_prompt=row.get('system_prompt', '').strip(),
                logo_url=row.get('logo_url', '').strip(),
                website_url=row.get('website_url', '').strip(),
                contact_email=row.get('contact_email', '').strip(),
                settings=settings,
                is_active=True  # Always set to true for imported ecosystems
            )
            
            logger.info("DEBUG: About to add ecosystem to database")
            self.db.add(ecosystem)
            logger.info("DEBUG: About to commit ecosystem to database")
            self.db.commit()
            logger.info("DEBUG: About to refresh ecosystem from database")
            self.db.refresh(ecosystem)
            
            logger.info(f"SUCCESS: Created ecosystem: {name} (slug: {slug}, id: {ecosystem.id}) - is_active={ecosystem.is_active}")
            
            # Verify the ecosystem was actually created and is active
            logger.info("DEBUG: About to verify ecosystem creation")
            verification = self.db.query(Ecosystem).filter_by(id=ecosystem.id).first()
            if verification:
                logger.info(f"SUCCESS: Verification: Ecosystem {verification.name} exists with is_active={verification.is_active}")
            else:
                logger.error(f"ERROR: Verification failed: Ecosystem {ecosystem.id} not found after creation!")
            
            logger.info(f"=== _create_ecosystem_from_row completed successfully ===")
            return {"status": "created", "name": name, "slug": slug, "id": ecosystem.id}
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"ERROR: Error creating ecosystem: {e}")
            logger.error(f"DEBUG: Exception type: {type(e)}")
            logger.error(f"DEBUG: Exception args: {e.args}")
            import traceback
            logger.error(f"DEBUG: Full traceback: {traceback.format_exc()}")
            return {"error": str(e)}
    
    def _create_user_from_row(self, row: Dict[str, str], ecosystem_name: str) -> Optional[Dict[str, Any]]:
        """Create user from CSV row."""
        try:
            # Validate row structure
            if not isinstance(row, dict):
                logger.error(f"Invalid user row type: {type(row)}, expected dict")
                return {"error": f"Invalid user row type: {type(row)}, expected dict"}
            
            if not row:
                logger.error("Empty user row data")
                return {"error": "Empty user row data"}
            
            # Required fields
            username = row.get('username', '').strip()
            email = row.get('email', '').strip()
            role = row.get('role', 'member').strip()
            
            if not username:
                logger.error("User username is required")
                return {"error": "User username is required"}
            
            if not email:
                logger.error("User email is required")
                return {"error": "User email is required"}
            
            # Validate email format (basic)
            if '@' not in email or '.' not in email:
                logger.error(f"Invalid email format: {email}")
                return {"error": f"Invalid email format: {email}"}
            
            # Validate role
            valid_roles = ['owner', 'admin', 'member', 'viewer']
            if role not in valid_roles:
                logger.warning(f"Invalid role '{role}', defaulting to 'member'")
                role = 'member'
            
            # Handle password - use CSV value if provided, otherwise hash default
            csv_password = row.get('hashed_password', '').strip()
            if csv_password:
                # If CSV has a password, use it directly (assume it's already hashed or plain text)
                # For security, we'll hash it if it looks like plain text
                if len(csv_password) < 60:  # Likely plain text, hash it
                    # Bcrypt has a 72-byte limit - truncate password if necessary
                    password_bytes = csv_password.encode('utf-8')
                    if len(password_bytes) > 72:
                        logger.warning(f"Password for user {username} exceeds 72 bytes, truncating")
                        password_bytes = password_bytes[:72]
                        csv_password = password_bytes.decode('utf-8', errors='ignore')
                    hashed_password = pwd_context.hash(csv_password)
                else:  # Likely already hashed, use as-is
                    hashed_password = csv_password
            else:
                # Use default password if none provided
                default_password = "changeme123"  # Users should change this
                hashed_password = pwd_context.hash(default_password)
            
            # Check if user already exists
            existing_user = self.db.query(User).filter_by(username=username).first()
            if existing_user:
                logger.info(f"User {username} already exists with id {existing_user.id}")
                return {"status": "exists", "username": username, "id": existing_user.id}
            
            # Get ecosystem
            ecosystem = self.db.query(Ecosystem).filter_by(slug=ecosystem_name).first()
            if not ecosystem:
                logger.error(f"Ecosystem {ecosystem_name} not found")
                return {"error": f"Ecosystem {ecosystem_name} not found"}
            
            # Create user
            user = User(
                username=username,
                email=email,
                hashed_password=hashed_password,
                is_active=True
            )
            
            self.db.add(user)
            self.db.commit()
            self.db.refresh(user)
            
            # Create ecosystem membership
            membership = UserEcosystemMembership(
                user_id=user.id,
                ecosystem_id=ecosystem.id,
                role=role
            )
            
            self.db.add(membership)
            self.db.commit()
            
            logger.info(f"Created user: {username} (id: {user.id}) in ecosystem {ecosystem_name} with role {role}")
            return {"status": "created", "email": email, "username": username, "ecosystem": ecosystem_name, "role": role, "user_id": user.id}
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"Error creating user: {e}")
            return {"error": str(e)}
    
    def _create_agent_from_row(self, row: Dict[str, str], ecosystem_name: str) -> Optional[Dict[str, Any]]:
        """Create agent from CSV row."""
        try:
            # Validate row structure
            if not isinstance(row, dict):
                logger.error(f"Invalid agent row type: {type(row)}, expected dict")
                return {"error": f"Invalid agent row type: {type(row)}, expected dict"}
            
            if not row:
                logger.error("Empty agent row data")
                return {"error": "Empty agent row data"}
            
            # Required fields
            name = row.get('name', '').strip()
            provider = row.get('provider', '').strip()
            model = row.get('model', '').strip()
            
            if not name:
                logger.error("Agent name is required")
                return {"error": "Agent name is required"}
            
            # Validate provider (required)
            if not provider:
                logger.error(f"Provider is required for agent {name}")
                return {"error": f"Provider is required for agent {name}"}
            
            valid_providers = ['openai', 'anthropic', 'gemini', 'huggingface', 'openrouter', 'ollama']
            if provider not in valid_providers:
                logger.error(f"Invalid provider '{provider}' for agent {name}. Must be one of: {valid_providers}")
                return {"error": f"Invalid provider '{provider}' for agent {name}"}
            
            # Validate model (required)
            if not model:
                logger.error(f"Model is required for agent {name}")
                return {"error": f"Model is required for agent {name}"}
            
            # Get ecosystem
            ecosystem = self.db.query(Ecosystem).filter_by(slug=ecosystem_name).first()
            if not ecosystem:
                logger.error(f"Ecosystem {ecosystem_name} not found")
                return {"error": f"Ecosystem {ecosystem_name} not found"}
            
            # Check if agent already exists in this ecosystem
            existing_agent = self.db.query(Agent).filter_by(
                name=name, 
                ecosystem_id=ecosystem.id
            ).first()
            
            if existing_agent:
                logger.info(f"Agent {name} already exists in ecosystem {ecosystem_name} with id {existing_agent.id}")
                return {"status": "exists", "name": name, "id": existing_agent.id}
            
            # Parse settings
            settings = self._parse_json_field(row.get('settings', '{}'))
            if not isinstance(settings, dict):
                logger.warning(f"Agent settings is not a dict, resetting to empty dict. Type: {type(settings)}")
                settings = {}
            
            # Create agent
            agent = Agent(
                name=name,
                slug=row.get('slug', slugify(name)),
                provider=provider,
                model=model,
                ecosystem_id=ecosystem.id,
                persona=row.get('persona', '').strip(),
                instructions=row.get('instructions', '').strip(),
                capabilities=self._parse_json_field(row.get('capabilities', '[]')),
                tools=self._parse_json_field(row.get('tools', '[]')),
                confidence=float(row.get('confidence', 0.85)),
                memory_scope=row.get('memory_scope', 'all').strip(),
                enabled=row.get('enabled', 'true').lower() == 'true',
                is_platform_agent=row.get('is_platform_agent', 'false').lower() == 'true',
                response_format=row.get('response_format', 'auto').strip()
            )
            
            self.db.add(agent)
            self.db.commit()
            self.db.refresh(agent)

            # Trigger consent workflow for CSV-imported agent
            try:
                from modules.services.agent_lifecycle_service import (
                    seed_agent_with_consent,
                    CreationPathway,
                )
                seed_agent_with_consent(self.db, agent, creation_pathway=CreationPathway.YAML_SEED)
            except Exception as consent_err:
                logger.warning(f"Consent workflow error: {consent_err}")

            logger.info(f"Created agent: {name} (id: {agent.id}) in ecosystem {ecosystem_name}")
            return {"status": "created", "name": name, "slug": agent.slug, "ecosystem": ecosystem_name, "id": agent.id}
            
        except Exception as e:
            self.db.rollback()
            logger.error(f"Error creating agent: {e}")
            return {"error": str(e)}
    
    def _parse_json_field(self, value: str) -> Any:
        """Parse JSON field from CSV string with improved error handling."""
        logger.info(f"=== _parse_json_field started with value: '{value}' ===")
        import json
        try:
            if not value.strip():
                logger.info("DEBUG: Empty value, returning empty list")
                return []
            
            # Handle CSV-escaped JSON and clean up the value
            logger.info("DEBUG: About to clean value")
            cleaned_value = value.strip()
            # Remove any leading/trailing whitespace and quotes
            cleaned_value = cleaned_value.strip('"\'')
            logger.info(f"DEBUG: cleaned_value = '{cleaned_value}'")
            
            # First, try to parse as valid JSON (object or array)
            logger.info("DEBUG: About to try parsing as valid JSON")
            try:
                parsed = json.loads(cleaned_value)
                logger.info(f"DEBUG: JSON parsing successful: {parsed} (type: {type(parsed)})")
                # If it's a dict or list, return it as-is
                if isinstance(parsed, (dict, list)):
                    logger.info("DEBUG: Returning parsed JSON as-is")
                    return parsed
                # If it's a primitive value, wrap in array
                logger.info("DEBUG: Wrapping primitive value in array")
                return [parsed] if parsed is not None else []
            except json.JSONDecodeError as e:
                logger.info(f"DEBUG: JSON parsing failed: {e}")
                pass
            
            # Handle common CSV escaping issues for non-JSON values
            logger.info("DEBUG: About to try alternative parsing methods")
            if cleaned_value.startswith('[') and cleaned_value.endswith(']'):
                # Try to parse as JSON array
                logger.info("DEBUG: Trying to parse as JSON array")
                return json.loads(cleaned_value)
            elif ',' in cleaned_value and not cleaned_value.startswith('['):
                # Handle comma-separated values as array
                logger.info("DEBUG: Parsing as comma-separated values")
                items = [item.strip().strip('"\'') for item in cleaned_value.split(',')]
                result = [item for item in items if item]
                logger.info(f"DEBUG: Comma-separated parsing result: {result}")
                return result
            else:
                # Single value, wrap in array
                logger.info("DEBUG: Wrapping single value in array")
                result = [cleaned_value] if cleaned_value else []
                logger.info(f"DEBUG: Single value wrapping result: {result}")
                return result
                
        except json.JSONDecodeError as e:
            logger.warning(f"Invalid JSON in field: '{value}' - Error: {e}")
            # Try to extract meaningful data from malformed JSON
            logger.info("DEBUG: About to try malformed JSON recovery")
            try:
                # Remove problematic characters and try to parse
                cleaned = value.replace('\n', ' ').replace('\r', ' ').strip()
                if cleaned.startswith('[') and not cleaned.endswith(']'):
                    cleaned += ']'
                elif cleaned.endswith(']') and not cleaned.startswith('['):
                    cleaned = '[' + cleaned
                logger.info(f"DEBUG: Attempting to parse cleaned value: '{cleaned}'")
                result = json.loads(cleaned)
                logger.info(f"DEBUG: Malformed JSON recovery successful: {result}")
                return result
            except Exception as recovery_error:
                logger.info(f"DEBUG: Malformed JSON recovery failed: {recovery_error}")
                # Last resort: return as single item array
                result = [value.strip()] if value.strip() else []
                logger.info(f"DEBUG: Last resort result: {result}")
                return result
        except Exception as e:
            logger.error(f"DEBUG: Unexpected error in _parse_json_field: {e}")
            import traceback
            logger.error(f"DEBUG: Full traceback: {traceback.format_exc()}")
            # Last resort: return as single item array
            result = [value.strip()] if value.strip() else []
            logger.info(f"DEBUG: Exception handler last resort result: {result}")
            return result

    def _seed_default_categories(self):
        """Seed default content categories for the admin ecosystem from YAML."""
        try:
            # Get admin ecosystem
            admin_ecosystem = self.db.query(Ecosystem).filter_by(slug="admin").first()
            if not admin_ecosystem:
                logger.warning("Admin ecosystem not found, skipping category seeding")
                return

            # Load categories from YAML (format-aware path resolution)
            from modules.import_path_resolver import get_ecosystem_file
            categories_yaml_path = get_ecosystem_file("admin", "content_categories.yaml")

            if not categories_yaml_path.exists():
                logger.warning(f"Content categories YAML not found at {categories_yaml_path}, using fallback")
                # Fallback to minimal default if YAML missing
                DEFAULT_CATEGORIES = [
                    {"slug": "general", "name": "General", "icon": "Folder", "description": "Uncategorized content", "display_order": 999, "is_public": True, "is_system": True},
                ]
            else:
                with open(categories_yaml_path, 'r', encoding='utf-8') as f:
                    yaml_data = yaml.safe_load(f)
                    DEFAULT_CATEGORIES = yaml_data.get('categories', [])
                    logger.info(f"Loaded {len(DEFAULT_CATEGORIES)} categories from YAML")

            for cat_data in DEFAULT_CATEGORIES:
                existing = self.db.query(ContentCategory).filter_by(
                    ecosystem_id=admin_ecosystem.id,
                    slug=cat_data["slug"]
                ).first()

                if not existing:
                    # Extract fields with defaults
                    category = ContentCategory(
                        ecosystem_id=admin_ecosystem.id,
                        slug=cat_data["slug"],
                        name=cat_data["name"],
                        description=cat_data.get("description"),
                        icon=cat_data.get("icon", "Article"),
                        is_public=cat_data.get("is_public", True),
                        is_system=cat_data.get("is_system", True),
                        display_order=cat_data.get("display_order", 0),
                    )
                    self.db.add(category)
                    logger.info(f"Created system category: {cat_data['name']}")
                else:
                    # Update existing category with latest YAML values
                    existing.name = cat_data["name"]
                    existing.description = cat_data.get("description")
                    existing.icon = cat_data.get("icon", "Article")
                    existing.is_public = cat_data.get("is_public", True)
                    existing.is_system = cat_data.get("is_system", True)
                    existing.display_order = cat_data.get("display_order", 0)
                    logger.info(f"Updated system category: {cat_data['name']}")
            
            self.db.commit()
            logger.info("Content category seeding completed successfully")

        except Exception as e:
            logger.error(f"Error seeding default categories: {e}", exc_info=True)
            self.db.rollback()

def import_all_data(imports_dir: str = "imports", skip_model_validation: bool = False) -> Dict[str, Any]:
    """
    Compatibility entrypoint for seeding package/YAML import data.

    Args:
        imports_dir: Path to imports directory
        skip_model_validation: If True, skips pre-seeding model validation.
                              Use only for debugging when API keys unavailable.

    Returns:
        Dict with import results including model_validation status
    """
    logger.info(f"=== import_all_data called with imports_dir: {imports_dir} ===")
    importer = DataImporter(imports_dir)
    result = importer.scan_and_import_all(skip_model_validation=skip_model_validation)
    logger.info("=== import_all_data completed ===")
    return result

if __name__ == "__main__":
    # REMOVED: Automatic seeding - this was causing issues!
    # Seeding should only be controlled by the launcher, not automatic on import
    print("Import data module loaded - use import_all_data() function explicitly") 