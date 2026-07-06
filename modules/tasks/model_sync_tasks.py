"""
Model Sync Tasks

Celery tasks for syncing model pricing and metadata from provider APIs.
This enables dynamic pricing updates instead of relying on stale hardcoded data.

Providers with pricing APIs (synced automatically):
- OpenRouter: /api/v1/models returns pricing
- Vertex AI: Pricing API available
- Azure: Pricing API available

Providers without pricing APIs (fallback to LiteLLM):
- OpenAI: Static pricing page only
- Anthropic: Static pricing page only
"""

import logging
import os
from typing import Dict, Any, List

from modules.celery_app import celery_app
from modules.database import SessionLocal
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


# =============================================================================
# Configuration Detection
# =============================================================================

def is_ollama_configured() -> bool:
    """Check if Ollama is configured (env var set or default endpoint expected)."""
    # If OLLAMA_BASE_URL is explicitly set, assume it's configured
    if os.environ.get("OLLAMA_BASE_URL"):
        return True
    # Check for OLLAMA_ENABLED flag (explicit opt-in)
    if os.environ.get("OLLAMA_ENABLED", "").lower() in ("true", "1", "yes"):
        return True
    # Default: not configured (avoid noise from trying default endpoint)
    return False


def is_huggingface_local_configured() -> bool:
    """Check if a local HuggingFace endpoint (vLLM/TGI) is configured."""
    # Explicit endpoint URL set
    if os.environ.get("HF_LOCAL_ENDPOINT"):
        return True
    # Explicit opt-in flag
    if os.environ.get("HF_LOCAL_ENABLED", "").lower() in ("true", "1", "yes"):
        return True
    return False


def is_openrouter_configured() -> bool:
    """Check if OpenRouter API key is configured."""
    return _provider_api_key_configured("openrouter", env_var="OPENROUTER_API_KEY")


def is_deepseek_configured() -> bool:
    """Check if DeepSeek API key is configured.

    DeepSeek is a discovery-only provider in the sync loop (it doesn't
    return pricing via /v1/models — only the live model list), but having
    its key configured still lets us refresh the catalog with retirements
    and new releases (e.g. the V4-Pro / V4-Flash lineup shipping
    2026-04-24).
    """
    return _provider_api_key_configured("deepseek", env_var="DEEPSEEK_API_KEY")


def _provider_api_key_configured(provider: str, *, env_var: str) -> bool:
    """Shared helper: env var first, then config/api_keys.yaml.

    Rejects empty strings and any value starting with ``placeholder`` so
    seed-stage configs don't get mistaken for live keys.
    """
    api_key = os.environ.get(env_var, "")
    if api_key and not api_key.startswith("placeholder"):
        return True

    try:
        from modules.import_api_keys import APIKeyImporter

        config = APIKeyImporter().load_api_keys_config() or {}
        provider_config = config.get(provider) or {}
        configured_key = str(provider_config.get("api_key", "") or "").strip()
        return bool(
            configured_key
            and not configured_key.startswith("placeholder")
        )
    except Exception:
        return False

# Providers that support dynamic pricing via API
PROVIDERS_WITH_PRICING_API = [
    "openrouter",  # Returns pricing in /models endpoint
    # "vertex_ai",  # TODO: Implement Vertex AI pricing API
    # "azure",      # TODO: Implement Azure pricing API
]


def _emit_sync_skip_timeline_event(*, reason: str, detail: str) -> None:
    """Surface a sync-skip on the admin Timeline so operators see the gap.

    The model pricing sync runs twice daily. If it skips silently (e.g.
    OpenRouter not configured), the YAML seed catalog stays the only source
    of truth and goes stale within weeks. Emitting a timeline event makes
    the skip visible in the same UI surface as successful syncs — operators
    glancing at "what is the model catalog doing?" see the answer.

    Failures inside this helper are non-fatal: if the timeline emit itself
    can't run (DB unreachable, table missing in early bootstrap), we log a
    debug-level note and let the task continue. The skip reason has already
    been logged at WARNING by the caller.
    """
    try:
        from modules.timeline.emitters import emit_model_event

        db = SessionLocal()
        try:
            emit_model_event(
                db,
                ecosystem_id=ADMIN_ECOSYSTEM_ID,
                event_type="model_pricing_sync_skipped",
                provider="platform",
                summary=detail,
                metadata={
                    "skip_reason": reason,
                    "scheduled_task": "sync_model_pricing",
                    "remediation": (
                        "Set OPENROUTER_API_KEY (env var or config/api_keys.yaml) "
                        "to enable dynamic model pricing refresh."
                    ),
                },
                include_snapshot=False,
                status="completed",
            )
            db.commit()
        finally:
            db.close()
    except Exception as e:
        logger.debug("[MODEL_SYNC] Could not emit skip-timeline event: %s", e)

# All providers to attempt sync (including those that may not have pricing)
ALL_SYNC_PROVIDERS = [
    "openrouter",
    "openai",
    "anthropic",
    "google",
    "ollama",
    "huggingface",
]


@celery_app.task(
    name="modules.tasks.model_sync_tasks.sync_model_pricing",
    bind=True,
    max_retries=2,
    default_retry_delay=300,  # 5 minutes
)
def sync_model_pricing(self) -> Dict[str, Any]:
    """
    Sync model pricing from all configured providers.

    This task:
    1. Checks if any pricing-enabled providers are configured
    2. Iterates through configured providers
    3. Calls their list_models() API to get current pricing
    4. Updates ProviderModel records with fresh pricing data
    5. Falls back to LiteLLM pricing map for providers without APIs

    Returns:
        Dict with sync results per provider
    """
    # Skip if no pricing providers are configured.
    #
    # This task was previously a *silent* skip at DEBUG level when OpenRouter
    # wasn't configured — but OpenRouter is currently the only provider that
    # supplies live pricing through its `/models` endpoint, so the entire
    # dynamic-pricing system is gated on it. A silent skip meant the platform
    # could run on stale YAML-seeded prices for months without any operator
    # signal that the refresh path was never firing.
    #
    # We surface the gate as:
    #   1. A WARNING-level log line (actionable: tells the operator which env
    #      var to set), and
    #   2. A platform-scope timeline event so the skip is visible in the
    #      admin Timeline UI alongside other model-catalog activity (the
    #      `model_pricing_refreshed` / `model_snapshot_refreshed` events).
    #
    # We do NOT emit a DegradationEvent: this is a configuration gap, not a
    # circuit-breaker-style failure, and the DegradationState machine is
    # reserved for runtime degradation (high error rates, repeated provider
    # auth failures, etc.). The timeline event + log is enough signal.
    if not is_openrouter_configured():
        logger.warning(
            "[MODEL_SYNC] Skipped — no pricing-capable provider configured. "
            "OpenRouter is currently the only provider that returns live "
            "pricing from `/api/v1/models`; until OPENROUTER_API_KEY is set "
            "(or config/api_keys.yaml has a real key), the platform's "
            "ProviderModel catalog will only reflect YAML-seed data, which "
            "goes stale within weeks. Set OPENROUTER_API_KEY to enable "
            "automatic pricing refresh."
        )
        _emit_sync_skip_timeline_event(
            reason="openrouter_not_configured",
            detail=(
                "OPENROUTER_API_KEY missing or placeholder. Set it to enable "
                "the twice-daily model pricing sync."
            ),
        )
        return {
            "status": "skipped",
            "reason": "No pricing providers configured (OpenRouter API key not set)",
            "skip_alarmed": True,
        }

    from modules.providers.model_metadata import sync_models_from_provider_api
    from modules.services.model_discovery_service import ModelDiscoveryService
    from modules.models import Ecosystem

    db = SessionLocal()
    results = {
        "success": True,
        "providers_synced": [],
        "providers_failed": [],
        "total_models_updated": 0,
        "pricing_updates": 0,
        "errors": [],
    }

    try:
        # Get admin ecosystem for provider configs
        admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        if not admin_ecosystem:
            logger.warning("Admin ecosystem not found, skipping model pricing sync")
            results["success"] = False
            results["errors"].append("Admin ecosystem not found")
            return results

        # Sync each provider
        for provider in PROVIDERS_WITH_PRICING_API:
            try:
                logger.info(f"Syncing models from {provider}...")

                # Use the existing sync function which handles pricing extraction
                sync_result = sync_models_from_provider_api(db, provider, ecosystem_id=1)

                if sync_result.get("success"):
                    results["providers_synced"].append(provider)
                    results["total_models_updated"] += sync_result.get("synced_count", 0)
                    results["pricing_updates"] += sync_result.get("total_updated", 0)

                    # Log pricing updates
                    new_count = len(sync_result.get("new_models", []))
                    updated_count = sync_result.get("total_updated", 0)
                    logger.info(
                        f"[MODEL_SYNC] {provider}: {new_count} new models, "
                        f"{updated_count} pricing updates"
                    )
                else:
                    results["providers_failed"].append(provider)
                    error_msg = sync_result.get("message", "Unknown error")
                    results["errors"].append(f"{provider}: {error_msg}")
                    logger.warning(f"[MODEL_SYNC] {provider} failed: {error_msg}")

            except Exception as e:
                results["providers_failed"].append(provider)
                results["errors"].append(f"{provider}: {str(e)}")
                logger.error(f"[MODEL_SYNC] Error syncing {provider}: {e}", exc_info=True)

        # Also refresh LiteLLM pricing for providers without APIs
        try:
            discovery_service = ModelDiscoveryService(db)
            litellm_result = discovery_service.refresh_catalog_pricing_from_litellm()
            if litellm_result.get("success"):
                logger.info(
                    f"[MODEL_SYNC] LiteLLM pricing refreshed: "
                    f"{litellm_result.get('models_touched', 0)} models"
                )
            else:
                logger.warning(f"[MODEL_SYNC] LiteLLM refresh failed: {litellm_result}")
        except Exception as e:
            logger.warning(f"[MODEL_SYNC] LiteLLM refresh error: {e}")

        db.commit()

        # Set overall success based on whether any providers succeeded
        results["success"] = len(results["providers_synced"]) > 0

        logger.info(
            f"[MODEL_SYNC] Complete: {len(results['providers_synced'])} providers synced, "
            f"{results['total_models_updated']} models, {results['pricing_updates']} pricing updates"
        )

        return results

    except Exception as e:
        db.rollback()
        logger.error(f"[MODEL_SYNC] Task failed: {e}", exc_info=True)
        results["success"] = False
        results["errors"].append(str(e))
        return results

    finally:
        db.close()


@celery_app.task(
    name="modules.tasks.model_sync_tasks.sync_single_provider",
    bind=True,
    max_retries=2,
)
def sync_single_provider(self, provider: str, ecosystem_id: int = 1) -> Dict[str, Any]:
    """
    Sync models from a single provider. Useful for on-demand syncs.

    Args:
        provider: Provider name (e.g., "openrouter")
        ecosystem_id: Ecosystem ID for provider config

    Returns:
        Sync result dict
    """
    from modules.providers.model_metadata import sync_models_from_provider_api

    db = SessionLocal()

    try:
        logger.info(f"[MODEL_SYNC] On-demand sync for {provider}...")
        result = sync_models_from_provider_api(db, provider, ecosystem_id)
        db.commit()
        return result

    except Exception as e:
        db.rollback()
        logger.error(f"[MODEL_SYNC] Single provider sync failed for {provider}: {e}")
        return {"success": False, "error": str(e)}

    finally:
        db.close()


@celery_app.task(
    name="modules.tasks.model_sync_tasks.sync_ollama_models",
    bind=True,
    max_retries=0,  # Don't retry - Ollama may simply not be running
    soft_time_limit=30,
    time_limit=60,
)
def sync_ollama_models(self) -> Dict[str, Any]:
    """
    Auto-discover and sync models from local Ollama instance.

    This task:
    1. Checks if Ollama is configured (OLLAMA_BASE_URL or OLLAMA_ENABLED)
    2. Checks if Ollama is reachable at the configured endpoint
    3. Lists all installed models via /api/tags
    4. Registers/updates them in ProviderModel with $0 pricing
    5. Detects tool-calling capability per model

    Unlike cloud providers, this task:
    - Does NOT retry on failure (Ollama may simply not be installed)
    - Runs more frequently (local, no rate limits)
    - Sets all pricing to $0.00 (local execution)

    Returns:
        Dict with sync results
    """
    # Skip if Ollama is not configured
    if not is_ollama_configured():
        logger.debug("[OLLAMA_SYNC] Ollama not configured, skipping sync")
        return {
            "status": "skipped",
            "reason": "Ollama not configured (set OLLAMA_BASE_URL or OLLAMA_ENABLED=true)",
        }

    from modules.providers.ollama import Client as OllamaClient
    from modules.providers.model_metadata import upsert_model
    from modules.models import ProviderModel
    from datetime import datetime, timezone

    db = SessionLocal()
    results = {
        "success": False,
        "ollama_available": False,
        "models_discovered": 0,
        "models_added": [],
        "models_updated": [],
        "errors": [],
    }

    try:
        # Initialize Ollama client with default endpoint
        # Docker containers use host.docker.internal, native uses localhost
        import os
        endpoint = os.environ.get(
            "OLLAMA_BASE_URL",
            "http://host.docker.internal:11434"
        )
        client = OllamaClient(endpoint=endpoint, timeout=10)

        # Quick health check - don't proceed if Ollama isn't responding
        health = client.test_connection()
        if not health.get("ok"):
            logger.debug("[OLLAMA_SYNC] Ollama not available, skipping sync")
            results["errors"].append("Ollama not reachable")
            return results

        results["ollama_available"] = True
        logger.info(
            f"[OLLAMA_SYNC] Ollama available with {health.get('models_count', 0)} models"
        )

        # List all models from Ollama
        models = client.list_models()
        if not models:
            logger.info("[OLLAMA_SYNC] No models installed in Ollama")
            results["success"] = True
            return results

        results["models_discovered"] = len(models)

        # Get existing Ollama models in database
        existing = {
            m.model_name: m
            for m in db.query(ProviderModel).filter(
                ProviderModel.provider == "ollama"
            ).all()
        }

        now = datetime.now(timezone.utc)

        for model_data in models:
            model_name = model_data.get("name") or model_data.get("id")
            if not model_name:
                continue

            try:
                # Extract capabilities from model data. ollama.py's
                # _extract_ollama_capabilities returns a flat List[str] of
                # capability names (e.g. ["text_generation", "function_calling",
                # "vision"]), not a dict of booleans — membership check, not
                # .get(). "function_calling" is the string it actually emits;
                # "tool_calling" (the prior check here) is never produced.
                capabilities = model_data.get("capabilities") or []
                supports_tools = "function_calling" in capabilities
                supports_vision = "vision" in capabilities

                # Build model record - all Ollama models are free (local)
                model_record = {
                    "provider": "ollama",
                    "model_name": model_name,
                    "model_id": f"ollama/{model_name}",
                    "display_name": model_data.get("display_name", model_name),
                    "input_price_per_1m_tokens": 0.0,
                    "output_price_per_1m_tokens": 0.0,
                    "context_window": model_data.get("context_length"),
                    "supports_function_calling": supports_tools,  # ProviderModel column name
                    "supports_vision": supports_vision,
                    "data_source": "ollama_api",
                    "verification_method": "auto_discovery",
                    "last_verified": now,
                    "verified_by": "ollama_sync_task",
                    "confidence_score": 0.95,  # High confidence - direct from API
                    "is_available": True,
                }

                # Upsert to database
                is_new = model_name not in existing
                upsert_model(db, model_record, commit=False)

                if is_new:
                    results["models_added"].append(model_name)
                else:
                    results["models_updated"].append(model_name)

            except Exception as e:
                logger.warning(f"[OLLAMA_SYNC] Failed to process model {model_name}: {e}")
                results["errors"].append(f"{model_name}: {str(e)}")

        db.commit()
        results["success"] = True

        logger.info(
            f"[OLLAMA_SYNC] Complete: {len(results['models_added'])} new, "
            f"{len(results['models_updated'])} updated"
        )

        return results

    except Exception as e:
        db.rollback()
        logger.warning(f"[OLLAMA_SYNC] Task failed: {e}")
        results["errors"].append(str(e))
        return results

    finally:
        db.close()


@celery_app.task(
    name="modules.tasks.model_sync_tasks.sync_huggingface_models",
    bind=True,
    max_retries=1,
    soft_time_limit=120,
    time_limit=180,
)
def sync_huggingface_models(self) -> Dict[str, Any]:
    """
    Discover and sync popular chat models from HuggingFace Hub.

    This task:
    1. Uses HFModelDiscoveryService to find trending/popular chat models
    2. Detects capabilities (tool calling, vision, context window, etc.)
    3. Registers them in ProviderModel with appropriate pricing tier
    4. Supports both Inference API (cloud) and local backends (vLLM/TGI)

    HuggingFace pricing tiers (Inference API):
    - Free tier: Rate-limited, $0 pricing
    - Pro tier: Higher limits, usage-based pricing
    - Enterprise: Custom endpoints

    For local deployments (vLLM/TGI), all models are $0.

    Returns:
        Dict with sync results
    """
    from modules.providers.model_metadata import upsert_model
    from modules.models import ProviderModel
    from datetime import datetime, timezone

    db = SessionLocal()
    results = {
        "success": False,
        "hf_hub_available": False,
        "models_discovered": 0,
        "models_added": [],
        "models_updated": [],
        "errors": [],
    }

    try:
        # Import HF discovery service
        try:
            from modules.providers.hf_model_discovery import (
                get_hf_discovery_service,
                HFBackend,
                HF_HUB_AVAILABLE,
            )
        except ImportError as e:
            logger.warning(f"[HF_SYNC] HuggingFace discovery not available: {e}")
            results["errors"].append("HuggingFace discovery module not available")
            return results

        if not HF_HUB_AVAILABLE:
            logger.info("[HF_SYNC] huggingface_hub not installed, skipping sync")
            results["errors"].append("huggingface_hub package not installed")
            return results

        results["hf_hub_available"] = True
        discovery_service = get_hf_discovery_service()

        # Discover popular chat models
        # Focus on models that work well with Inference API or vLLM/TGI
        logger.info("[HF_SYNC] Discovering HuggingFace chat models...")

        discovered_models = discovery_service.discover_chat_models(
            limit=50,  # Top 50 by downloads
            allow_commercial=True,  # Include commercially-usable models
            require_tools=False,  # Don't require tool calling (will detect it)
            backend_preference=None,  # Auto-detect backend
        )

        if not discovered_models:
            logger.info("[HF_SYNC] No models discovered from HuggingFace Hub")
            results["success"] = True
            return results

        results["models_discovered"] = len(discovered_models)
        logger.info(f"[HF_SYNC] Discovered {len(discovered_models)} models")

        # Get existing HuggingFace models in database
        existing = {
            m.model_name: m
            for m in db.query(ProviderModel).filter(
                ProviderModel.provider == "huggingface"
            ).all()
        }

        now = datetime.now(timezone.utc)

        for model_info in discovered_models:
            model_id = model_info.model_id
            if not model_id:
                continue

            try:
                # Determine pricing based on backend
                # Inference API free tier: $0 (rate-limited)
                # Local (vLLM/TGI/Transformers): $0
                # Note: HF Pro pricing would require API key tier detection
                if model_info.backend == HFBackend.INFERENCE_API:
                    # Free tier pricing (usage-based Pro tier not implemented)
                    input_price = 0.0
                    output_price = 0.0
                    data_source = "huggingface_inference_api"
                elif model_info.backend == HFBackend.OPENAI_COMPAT:
                    # vLLM/TGI - local execution
                    input_price = 0.0
                    output_price = 0.0
                    data_source = "huggingface_openai_compat"
                else:
                    # Transformers local - free
                    input_price = 0.0
                    output_price = 0.0
                    data_source = "huggingface_transformers"

                # Check for tool calling capability
                from modules.providers.capability_system import Capability
                supports_tools = Capability.TOOLS in model_info.capabilities
                supports_vision = Capability.MULTIMODAL in model_info.capabilities

                # Build model record
                model_record = {
                    "provider": "huggingface",
                    "model_name": model_id,
                    "model_id": f"huggingface/{model_id}",
                    "display_name": model_id.split("/")[-1] if "/" in model_id else model_id,
                    "input_price_per_1m_tokens": input_price,
                    "output_price_per_1m_tokens": output_price,
                    "context_window": model_info.context_window,
                    "supports_function_calling": supports_tools,  # ProviderModel column name
                    "supports_vision": supports_vision,
                    "data_source": data_source,
                    "verification_method": "hf_hub_discovery",
                    "last_verified": now,
                    "verified_by": "huggingface_sync_task",
                    "confidence_score": 0.85,  # Good confidence from Hub metadata
                    "is_available": True,
                    # Additional metadata (stored in extended_metadata JSON column)
                    "extended_metadata": {
                        "backend": model_info.backend.value,
                        "license": model_info.license,
                        "gated": model_info.gated,
                        "has_chat_template": model_info.has_chat_template,
                        "quantization": model_info.quantization,
                        "safetensors": model_info.safetensors,
                        "commercial_use": model_info.commercial_use,
                        "download_count": model_info.download_count,
                    },
                }

                # Upsert to database
                is_new = model_id not in existing
                upsert_model(db, model_record, commit=False)

                if is_new:
                    results["models_added"].append(model_id)
                else:
                    results["models_updated"].append(model_id)

            except Exception as e:
                logger.warning(f"[HF_SYNC] Failed to process model {model_id}: {e}")
                results["errors"].append(f"{model_id}: {str(e)}")

        db.commit()
        results["success"] = True

        logger.info(
            f"[HF_SYNC] Complete: {len(results['models_added'])} new, "
            f"{len(results['models_updated'])} updated"
        )

        return results

    except Exception as e:
        db.rollback()
        logger.error(f"[HF_SYNC] Task failed: {e}", exc_info=True)
        results["errors"].append(str(e))
        return results

    finally:
        db.close()


@celery_app.task(
    name="modules.tasks.model_sync_tasks.sync_huggingface_local_endpoint",
    bind=True,
    max_retries=0,  # Don't retry - endpoint may not be configured
    soft_time_limit=30,
    time_limit=60,
)
def sync_huggingface_local_endpoint(self, endpoint_url: str = None) -> Dict[str, Any]:
    """
    Sync models from a local HuggingFace-compatible endpoint (vLLM or TGI).

    This task is for local GPU deployments where models are served via
    vLLM or Text Generation Inference (TGI) with OpenAI-compatible APIs.

    Similar to sync_ollama_models but for HF model servers.

    Args:
        endpoint_url: Optional custom endpoint URL. Defaults to HF_LOCAL_ENDPOINT env var
                      or http://host.docker.internal:8000 (standard vLLM port)

    Returns:
        Dict with sync results

    Future work:
    - Add to docker-compose.yml as optional vllm/tgi service
    - GPU passthrough configuration
    - Model download management (similar to Ollama pull)
    - Automatic model warm-up
    """
    # Skip if not configured (unless explicit endpoint_url passed)
    if not endpoint_url and not is_huggingface_local_configured():
        logger.debug("[HF_LOCAL_SYNC] Local HF endpoint not configured, skipping sync")
        return {
            "status": "skipped",
            "reason": "Local HF endpoint not configured (set HF_LOCAL_ENDPOINT or HF_LOCAL_ENABLED=true)",
        }

    import requests
    from modules.providers.model_metadata import upsert_model
    from modules.models import ProviderModel
    from datetime import datetime, timezone

    db = SessionLocal()
    results = {
        "success": False,
        "endpoint_available": False,
        "endpoint_url": None,
        "models_discovered": 0,
        "models_added": [],
        "models_updated": [],
        "errors": [],
    }

    try:
        # Determine endpoint URL
        endpoint = endpoint_url or os.environ.get(
            "HF_LOCAL_ENDPOINT",
            "http://host.docker.internal:8000"  # Standard vLLM port
        )
        results["endpoint_url"] = endpoint

        # Check if endpoint is reachable (OpenAI-compatible /v1/models)
        try:
            response = requests.get(
                f"{endpoint}/v1/models",
                timeout=10,
            )
            if response.status_code != 200:
                logger.debug(f"[HF_LOCAL_SYNC] Endpoint not available: {response.status_code}")
                results["errors"].append(f"Endpoint returned {response.status_code}")
                return results

            models_data = response.json().get("data", [])
            results["endpoint_available"] = True

        except requests.exceptions.RequestException as e:
            logger.debug(f"[HF_LOCAL_SYNC] Local HF endpoint not reachable: {e}")
            results["errors"].append(f"Endpoint not reachable: {str(e)}")
            return results

        if not models_data:
            logger.info("[HF_LOCAL_SYNC] No models found at local endpoint")
            results["success"] = True
            return results

        results["models_discovered"] = len(models_data)
        logger.info(f"[HF_LOCAL_SYNC] Found {len(models_data)} models at {endpoint}")

        # Get existing local HF models
        existing = {
            m.model_name: m
            for m in db.query(ProviderModel).filter(
                ProviderModel.provider == "huggingface",
                ProviderModel.data_source == "huggingface_local_endpoint",
            ).all()
        }

        now = datetime.now(timezone.utc)

        for model_data in models_data:
            model_id = model_data.get("id", "")
            if not model_id:
                continue

            try:
                # Local models are free
                model_record = {
                    "provider": "huggingface",
                    "model_name": model_id,
                    "model_id": f"huggingface/{model_id}",
                    "display_name": model_id.split("/")[-1] if "/" in model_id else model_id,
                    "input_price_per_1m_tokens": 0.0,
                    "output_price_per_1m_tokens": 0.0,
                    "context_window": model_data.get("context_length"),
                    "supports_function_calling": True,  # vLLM/TGI support tools
                    "supports_vision": False,  # Would need model-specific detection
                    "data_source": "huggingface_local_endpoint",
                    "verification_method": "local_endpoint_discovery",
                    "last_verified": now,
                    "verified_by": "huggingface_local_sync_task",
                    "confidence_score": 0.95,  # High confidence - direct from endpoint
                    "is_available": True,
                    "extended_metadata": {
                        "endpoint": endpoint,
                        "backend": "openai_compat",
                    },
                }

                is_new = model_id not in existing
                upsert_model(db, model_record, commit=False)

                if is_new:
                    results["models_added"].append(model_id)
                else:
                    results["models_updated"].append(model_id)

            except Exception as e:
                logger.warning(f"[HF_LOCAL_SYNC] Failed to process model {model_id}: {e}")
                results["errors"].append(f"{model_id}: {str(e)}")

        db.commit()
        results["success"] = True

        logger.info(
            f"[HF_LOCAL_SYNC] Complete: {len(results['models_added'])} new, "
            f"{len(results['models_updated'])} updated"
        )

        return results

    except Exception as e:
        db.rollback()
        logger.warning(f"[HF_LOCAL_SYNC] Task failed: {e}")
        results["errors"].append(str(e))
        return results

    finally:
        db.close()
