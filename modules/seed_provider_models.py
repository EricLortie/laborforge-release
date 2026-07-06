"""
Provider Model Seeding - Initial Population of provider_models Table

This module seeds the provider_models table with initial model metadata from:
1. Free-tier models (critical for zero-cost startup)
2. LiteLLM's pricing database (comprehensive baseline)
3. Top-tier curated models (high-confidence capability data)

Strategy:
- Seed free-tier models first (ensures zero cost startup)
- Seed from LiteLLM (1200+ models, good pricing data)
- Apply curated overrides for flagship models (GPT-4, Claude, Gemini, Llama, etc.)
"""

import logging
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import insert as pg_insert
from datetime import datetime, timezone
from modules.database import SessionLocal
from modules.providers.model_metadata import upsert_model, get_model_stats
from modules.models import Ecosystem, ProviderModel, ProviderModelSnapshot

logger = logging.getLogger(__name__)


# Providers that should NEVER be auto-populated into any ecosystem's
# snapshot table without explicit opt-in. Even if an ecosystem has
# the provider listed in ``settings.provider_configs`` (e.g. admin
# inherits the full ``api_keys.yaml`` provider set via
# ``import_api_keys``), we still skip these unless an opt-in flag
# turns them on.
#
# The intent: these providers either need infra the deployment may not
# have (local Ollama daemon, on-prem inference servers), or are
# otherwise opt-in by environment. A non-credit dev reset would
# otherwise auto-list ollama models in every ecosystem's UI picker
# even though no Ollama daemon is running — confusing users and
# tripping uniqueness violations when the same model gets multi-
# inserted from different code paths.
#
# The opt-in is the platform-level setting
# ``api_keys.local_mode_enabled`` (or environment override
# ``LF_LOCAL_MODE_ENABLED``). When that toggle lands, the platform
# moves to a local Ollama LLM stack and these snapshots become the
# primary picker source. Until then, they stay out.
EXCLUDED_PROVIDERS_UNLESS_LOCAL_MODE: frozenset = frozenset({
    "ollama",
})


def _local_mode_enabled(db: Optional[Session] = None) -> bool:
    """Return True when the platform is running in local-models mode.

    Delegates to the platform's canonical flag in
    ``modules.local_models_overlay`` — that module owns the rest of
    the local-models swap (ProviderModel upserts, ecosystem
    model_config rewrites, capability dropping, etc.), so this
    function must stay in lockstep with it. Prior implementations
    invented a separate ``LF_LOCAL_MODE_ENABLED`` env var here that
    never got read by the overlay code, which produced the
    inconsistency observed in the 2026-05-19 local reset: the
    overlay registered local Ollama models but this snapshot seeder
    still ran in cloud mode and skipped them.

    Two checks, in order:

      1. ``local_models_overlay.is_enabled()`` — reads the
         ``LF_LOCAL_MODELS_ENABLED`` env var the CLI sets when
         invoking the seed subprocess. The seeder runs inside that
         subprocess, so this is the authoritative answer at seed time.
      2. ``local_models_overlay.is_local_mode_active(db)`` —
         persistent-state fallback for any post-seed callsite that
         might invoke this from outside the seed subprocess (e.g.
         a future re-bootstrap path running in the api container).
         Requires a db session; skipped when one isn't supplied.
    """
    try:
        from modules.local_models_overlay import is_enabled, is_local_mode_active
    except Exception:  # noqa: BLE001 — keep snapshot seeder robust
        return False

    if is_enabled():
        return True
    if db is not None:
        try:
            return bool(is_local_mode_active(db))
        except Exception:  # noqa: BLE001
            return False
    return False

def _seed_model_snapshots_from_catalog(
    db: Session,
    *,
    limit_per_provider: int = 500,
) -> Dict[str, Any]:
    """
    Bootstrap ProviderModelSnapshot rows from the global ProviderModel catalog.

    Why this exists:
    - UI model pickers primarily read ProviderModelSnapshot (ecosystem-scoped availability).
    - seed_provider_models() populates ProviderModel (global catalog) but does not hit provider APIs,
      so snapshots would otherwise be empty after reset/seed.

    This makes "seeded models" appear immediately after a reset without requiring network/API-key
    discovery calls.
    """
    results: Dict[str, Any] = {"success": True, "ecosystems": 0, "snapshots_added": 0, "providers": {}}
    local_mode = _local_mode_enabled(db)
    results["local_mode"] = local_mode
    try:
        ecosystems: List[Ecosystem] = db.query(Ecosystem).all()
        now = datetime.now(timezone.utc)

        for eco in ecosystems:
            ecosystem_id = int(eco.id)
            results["ecosystems"] += 1

            settings = eco.settings if isinstance(eco.settings, dict) else {}
            provider_cfgs = settings.get("provider_configs") if isinstance(settings.get("provider_configs"), dict) else {}
            provider_names = [str(p).strip() for p in provider_cfgs.keys() if str(p).strip()]
            using_fallback = False
            if not provider_names:
                # Fallback: seed snapshots for every provider in the catalog.
                using_fallback = True
                provider_names = [
                    r[0] for r in db.query(ProviderModel.provider).distinct().all()
                    if r and r[0]
                ]

            # Augment with providers actually USED by this ecosystem's agents.
            #
            # The May 2026 reset audit caught `providers.agent_model_catalog_missing`
            # FAILs for (brand, openrouter) and (social, openrouter): both
            # ecosystems list only `elevenlabs` in `provider_configs` (voice),
            # but their agents are configured with `provider="openrouter"`.
            # The settings-only enumeration above missed those pairs and left
            # the snapshots empty, so the catalog-missing integrity check ran
            # red. Read the agent table to close the gap.
            try:
                from modules.models import Agent
                agent_providers = {
                    row[0].strip()
                    for row in db.query(Agent.provider)
                    .filter(Agent.ecosystem_id == ecosystem_id)
                    .filter(Agent.provider.isnot(None))
                    .distinct()
                    .all()
                    if row and row[0]
                }
                for ap in agent_providers:
                    if ap and ap not in provider_names:
                        provider_names.append(ap)
            except Exception as e:
                logger.debug(
                    "Could not augment provider_names from agents for ecosystem %s: %s",
                    ecosystem_id,
                    e,
                )

            # Apply opt-in-only exclusions on BOTH paths (configured AND
            # fallback). ``provider_configs`` can include ollama because
            # ``import_api_keys`` mirrors the full api_keys.yaml provider
            # set into admin's settings, but we don't want those
            # snapshots populated unless local-only mode is on.
            if not local_mode:
                provider_names = [
                    p for p in provider_names
                    if p not in EXCLUDED_PROVIDERS_UNLESS_LOCAL_MODE
                ]

            for provider in provider_names:
                # Pull from global catalog (stable ordering).
                catalog_rows: List[ProviderModel] = (
                    db.query(ProviderModel)
                    .filter(ProviderModel.provider == provider)
                    .filter(ProviderModel.is_available == True)  # noqa: E712
                    .order_by(ProviderModel.model_name.asc().nullslast())
                    .limit(limit_per_provider)
                    .all()
                )
                if not catalog_rows:
                    continue

                # ON CONFLICT DO NOTHING upsert: the unique constraint
                # ``uix_ecosystem_provider_model_snapshot`` covers
                # (ecosystem_id, provider, model_id). Re-running this
                # bootstrap (e.g. after a partial seed, or when a second
                # code path — provider API sync — has already inserted
                # some rows) must not raise IntegrityError. The previous
                # implementation pre-queried existing rows but that
                # was racy: any row inserted by another seed step
                # AFTER the query but BEFORE this commit would
                # collide. UPSERT is the correctness fix.
                values_to_insert = []
                for row in catalog_rows:
                    model_id = row.model_id or f"{provider}/{row.model_name}"
                    values_to_insert.append({
                        "ecosystem_id": ecosystem_id,
                        "provider": provider,
                        "model_id": model_id,
                        "model_name": row.model_name,
                        "is_available": True,
                        "source": "catalog_seed",
                        "last_discovered_at": now,
                        "raw_discovery": {"source": "catalog_seed"},
                    })
                if not values_to_insert:
                    continue

                stmt = pg_insert(ProviderModelSnapshot).values(values_to_insert)
                stmt = stmt.on_conflict_do_nothing(
                    index_elements=["ecosystem_id", "provider", "model_id"],
                )
                result = db.execute(stmt)
                added_for_provider = int(result.rowcount or 0)

                if added_for_provider:
                    results["snapshots_added"] += added_for_provider
                    results["providers"][provider] = int(results["providers"].get(provider, 0)) + added_for_provider

            if using_fallback and "_fallback_ecosystems" not in results:
                results["_fallback_ecosystems"] = []
            if using_fallback:
                results["_fallback_ecosystems"].append(eco.slug)

        db.commit()
        return results
    except Exception as e:
        logger.error("Provider model snapshot bootstrap failed: %s", e, exc_info=True)
        db.rollback()
        return {"success": False, "message": str(e), "snapshots_added": 0}


def seed_from_litellm(db: Session) -> Dict[str, Any]:
    """
    Seed initial model data from LiteLLM's pricing database.
    
    Returns:
        Dict with success status and statistics
    """
    try:
        logger.info("Starting LiteLLM model seeding...")
        
        # Import LiteLLM's model cost map
        try:
            from litellm import model_cost
        except ImportError:
            logger.warning("LiteLLM not available - skipping LiteLLM seeding")
            return {"success": False, "message": "LiteLLM not installed", "models_added": 0}
        
        models_added = 0
        models_skipped = 0
        errors = []
        
        # Helper function to safely convert to integer
        def safe_int(value):
            """Safely convert value to int, returning None if not possible"""
            if value is None:
                return None
            if isinstance(value, int):
                return value
            if isinstance(value, (float, str)):
                try:
                    return int(float(value))
                except (ValueError, TypeError):
                    return None
            return None
        
        # Helper function to safely convert to float
        def safe_float(value):
            """Safely convert value to float, returning None if not possible"""
            if value is None:
                return None
            if isinstance(value, (int, float)):
                return float(value)
            if isinstance(value, str):
                try:
                    return float(value)
                except (ValueError, TypeError):
                    return None
            return None
        
        for model_full_name, cost_data in model_cost.items():
            try:
                # Parse provider and model name
                # LiteLLM format: "provider/model" or just "model"
                if "/" in model_full_name:
                    provider, model_name = model_full_name.split("/", 1)
                else:
                    # Default to the provider if no slash
                    provider = "openai"  # LiteLLM defaults
                    model_name = model_full_name
                
                # Extract pricing data
                input_cost = cost_data.get("input_cost_per_token", 0)
                output_cost = cost_data.get("output_cost_per_token", 0)
                
                # Convert per-token to per-1M tokens
                input_price_per_1m = input_cost * 1_000_000 if input_cost else None
                output_price_per_1m = output_cost * 1_000_000 if output_cost else None
                
                # Also store per-1K for compatibility
                input_price_per_1k = input_cost * 1_000 if input_cost else None
                output_price_per_1k = output_cost * 1_000 if output_cost else None
                
                # Extract max tokens with sanitization (LiteLLM has data quality issues)
                max_tokens = safe_int(cost_data.get("max_tokens"))
                max_input_tokens = safe_int(cost_data.get("max_input_tokens"))
                max_output_tokens = safe_int(cost_data.get("max_output_tokens"))
                
                # Extract additional fields from LiteLLM if available
                mode = cost_data.get("mode")  # "chat", "completion", "embedding", "image_generation"
                # Default to TRUE (2025+): Function calling is now standard for all frontier models
                supports_function_calling = cost_data.get("supports_function_calling", True)
                supports_vision = cost_data.get("supports_vision", False)
                
                # Build model data
                model_data = {
                    "provider": provider.lower(),
                    "model_name": model_name,
                    "model_id": model_full_name,
                    "input_price_per_1k_tokens": input_price_per_1k,
                    "output_price_per_1k_tokens": output_price_per_1k,
                    "input_price_per_1m_tokens": input_price_per_1m,
                    "output_price_per_1m_tokens": output_price_per_1m,
                    "context_window": max_tokens,
                    "max_input_tokens": max_input_tokens,
                    "max_output_tokens": max_output_tokens,
                    # Default to TRUE: Function calling is standard in 2025, safer to assume support
                    "supports_function_calling": supports_function_calling if isinstance(supports_function_calling, bool) else True,
                    "supports_vision": supports_vision if isinstance(supports_vision, bool) else False,
                    "data_source": "litellm",
                    "verification_url": "https://github.com/BerriAI/litellm",
                    "verification_method": "litellm_database",
                    "last_verified": datetime.now(timezone.utc),
                    "verified_by": "seed_script",
                    "confidence_score": 0.85,  # High confidence, but not agent-verified
                    "is_available": True,
                    "raw_api_response": cost_data,  # Store raw data for debugging and future use
                }
                
                # Add mode-specific tags
                if mode:
                    model_data["tags"] = [mode]
                
                # Upsert to database
                upsert_model(db, model_data, commit=False)
                models_added += 1
                
                if models_added % 50 == 0:
                    db.commit()
                    logger.info(f"Progress: {models_added} models seeded from LiteLLM...")
                
            except Exception as e:
                models_skipped += 1
                errors.append(f"{model_full_name}: {str(e)}")
                logger.debug(f"Skipped {model_full_name}: {e}")
        
        # Final commit
        db.commit()
        
        logger.info(f"LiteLLM seeding complete: {models_added} models added, {models_skipped} skipped")
        
        return {
            "success": True,
            "models_added": models_added,
            "models_skipped": models_skipped,
            "errors": errors[:10]  # First 10 errors
        }
        
    except Exception as e:
        logger.error(f"LiteLLM seeding failed: {e}")
        db.rollback()
        return {
            "success": False,
            "message": str(e),
            "models_added": 0
        }


def seed_from_curated_yaml(db: Session) -> Dict[str, Any]:
    """
    Seed/override models from curated YAML file.
    This provides high-confidence data for flagship models.
    
    Returns:
        Dict with success status and statistics
    """
    try:
        import yaml
        from pathlib import Path
        
        logger.info("Starting curated YAML model seeding...")
        
        # Path to curated data - use top_tier_models.yaml for flagship models
        yaml_path = Path("modules/providers/capability_data/top_tier_models.yaml")
        
        if not yaml_path.exists():
            logger.warning(f"Curated YAML not found: {yaml_path}")
            return {"success": False, "message": "YAML file not found", "models_added": 0}
        
        # Load YAML
        with open(yaml_path, 'r') as f:
            data = yaml.safe_load(f)
        
        models_added = 0
        
        # Process each provider's models
        for provider, models_data in data.items():
            if not isinstance(models_data, dict):
                continue
            
            models = models_data.get("models", {})
            
            for model_name, model_info in models.items():
                try:
                    # Build comprehensive model data
                    capabilities = model_info.get("capabilities", {})
                    pricing = model_info.get("pricing", {})
                    technical = model_info.get("technical", {})
                    modality = model_info.get("modality", "llm")  # Default to LLM

                    # Normalize provider name for embedding models (remove _embedding suffix)
                    normalized_provider = provider.replace("_embedding", "")

                    model_data = {
                        "provider": normalized_provider,
                        "model_name": model_name,
                        "model_id": model_info.get("model_id", f"{normalized_provider}/{model_name}"),
                        "display_name": model_info.get("display_name"),
                        "description": model_info.get("description"),

                        # Capabilities (for non-embedding models)
                        "supports_function_calling": capabilities.get("function_calling", False),
                        "supports_streaming": capabilities.get("streaming", True),
                        "supports_vision": capabilities.get("vision", False),
                        "supports_audio_input": capabilities.get("audio_input", False),
                        "supports_audio_output": capabilities.get("audio_output", False),
                        # Image generation capability: curated entries declare
                        # `image_generation: true` for image models so the
                        # pricing safety check accepts them. Previously this
                        # mapping didn't exist, so even curated image models
                        # ended up with `supports_image_generation=False` in
                        # the DB and the per-image pricing check refused them.
                        "supports_image_generation": capabilities.get("image_generation", False),

                        # Technical specs
                        "context_window": technical.get("context_window"),
                        "max_output_tokens": technical.get("max_output_tokens"),

                        # Embedding-specific fields
                        "embedding_dimension": technical.get("embedding_dimension"),
                        "max_input_tokens": technical.get("max_input_tokens"),

                        # Pricing
                        "input_price_per_1m_tokens": pricing.get("input_per_1m"),
                        "output_price_per_1m_tokens": pricing.get("output_per_1m"),
                        # Per-image price for image-gen models priced per
                        # artifact rather than per token. Optional — token-
                        # priced image models can leave this unset and rely
                        # on input/output_per_1m to satisfy the pricing check
                        # (see UnifiedCostService.get_modality_pricing fallback).
                        "image_output_price": pricing.get("per_image"),

                        # Provenance
                        "data_source": "curated",
                        "verification_url": model_info.get("verification_url"),
                        "verification_method": "manual_curation",
                        "last_verified": datetime.now(timezone.utc),
                        "verified_by": "seed_script",
                        "confidence_score": 0.98,  # Very high confidence
                        "is_available": True,
                    }

                    # Tag non-text modalities so they are queryable and never
                    # treated as a generic text/background default — embeddings,
                    # and the OpenRouter Fusion deliberation router (see
                    # modules/providers/fusion.py).
                    if modality in ("embedding", "deliberation"):
                        model_data["tags"] = [modality]
                    
                    # Upsert (will override LiteLLM data if exists)
                    upsert_model(db, model_data, commit=False)
                    models_added += 1
                    
                except Exception as e:
                    logger.warning(f"Failed to seed {provider}/{model_name}: {e}")
        
        db.commit()
        
        logger.info(f"Curated YAML seeding complete: {models_added} models added/updated")
        
        return {
            "success": True,
            "models_added": models_added
        }
        
    except Exception as e:
        logger.error(f"Curated YAML seeding failed: {e}")
        db.rollback()
        return {
            "success": False,
            "message": str(e),
            "models_added": 0
        }


def seed_free_tier_models(db: Session) -> Dict[str, Any]:
    """
    Seed known free-tier models manually.
    These are critical for the app to start with zero cost.
    
    Returns:
        Dict with success status and statistics
    """
    try:
        logger.info("Starting free-tier model seeding...")
        
        # Free tier models as of Oct 2025
        free_models = [
            {
                "provider": "openrouter",
                "model_name": "openai/gpt-oss-120b",
                "model_id": "openai/gpt-oss-120b",
                "display_name": "GPT-OSS 120B",
                "description": "OpenAI's open-weight 120B model - FREE on OpenRouter",
                "supports_function_calling": True,
                "supports_streaming": True,
                "context_window": 128000,
                "input_price_per_1m_tokens": 0.0,
                "output_price_per_1m_tokens": 0.0,
                "data_source": "curated",
                "verification_url": "https://openrouter.ai/models",
                "confidence_score": 0.95,
            },
            {
                "provider": "openrouter",
                "model_name": "meta-llama/llama-3.1-405b-instruct",
                "model_id": "meta-llama/llama-3.1-405b-instruct",
                "display_name": "Llama 3.1 405B Instruct",
                "description": "Meta's largest Llama model - FREE on OpenRouter",
                "supports_function_calling": True,
                "supports_streaming": True,
                "context_window": 128000,
                "input_price_per_1m_tokens": 0.0,
                "output_price_per_1m_tokens": 0.0,
                "data_source": "curated",
                "verification_url": "https://openrouter.ai/models",
                "confidence_score": 0.95,
            },
            {
                "provider": "openrouter",
                "model_name": "meta-llama/llama-3.2-90b-vision-instruct",
                "model_id": "meta-llama/llama-3.2-90b-vision-instruct",
                "display_name": "Llama 3.2 90B Vision",
                "description": "Meta's multimodal vision model - FREE on OpenRouter",
                "supports_function_calling": True,
                "supports_streaming": True,
                "supports_vision": True,
                "context_window": 128000,
                "input_price_per_1m_tokens": 0.0,
                "output_price_per_1m_tokens": 0.0,
                "data_source": "curated",
                "verification_url": "https://openrouter.ai/models",
                "confidence_score": 0.95,
            },
            {
                "provider": "openrouter",
                "model_name": "black-forest-labs/flux-1-schnell-free",
                "model_id": "black-forest-labs/flux-1-schnell-free",
                "display_name": "FLUX.1 Schnell (Free)",
                "description": "Fast image generation - FREE on OpenRouter",
                "supports_image_generation": True,
                "supports_streaming": False,
                "input_price_per_1m_tokens": 0.0,
                "output_price_per_1m_tokens": 0.0,
                "image_output_price": 0.0,
                "data_source": "curated",
                "verification_url": "https://openrouter.ai/models",
                "confidence_score": 0.95,
            },
            {
                "provider": "ollama",
                "model_name": "bge-m3:latest",
                "model_id": "bge-m3:latest",
                "display_name": "BGE-M3",
                "description": "Industry-leading embeddings model - FREE local via Ollama",
                "supports_streaming": False,
                "input_price_per_1m_tokens": 0.0,
                "output_price_per_1m_tokens": 0.0,
                "data_source": "curated",
                "verification_url": "https://ollama.ai/library/bge-m3",
                "confidence_score": 0.98,
            },
        ]
        
        models_added = 0
        
        for model_data in free_models:
            # Add common fields
            model_data.update({
                "is_available": True,
                "verification_method": "manual_curation",
                "last_verified": datetime.now(timezone.utc),
                "verified_by": "seed_script",
            })
            
            upsert_model(db, model_data, commit=False)
            models_added += 1
        
        db.commit()
        
        logger.info(f"Free-tier model seeding complete: {models_added} models added")
        
        return {
            "success": True,
            "models_added": models_added
        }
        
    except Exception as e:
        logger.error(f"Free-tier model seeding failed: {e}")
        db.rollback()
        return {
            "success": False,
            "message": str(e),
            "models_added": 0
        }


def seed_provider_models_catalog(db: Optional[Session] = None) -> Dict[str, Any]:
    """Seed the global ProviderModel catalog only — no per-ecosystem step.

    Splits the catalog write (steps 1-3) from the per-ecosystem snapshot
    bootstrap (step 4) so the catalog can be seeded BEFORE ecosystems
    exist. The motivating bug: ``run_seed.py`` used to call
    ``seed_provider_models`` (the combined function) at step 3a, AFTER
    ``YAMLSeeder.seed_all`` had already triggered ~270 embedding calls
    against agents being seeded — six minutes of "No pricing data
    available" warnings and 218 cost records that had to be reconciled
    after-the-fact.

    The catalog seed itself has no ecosystem dependency: it reads
    bundled YAML + LiteLLM's offline data and writes ``ProviderModel``
    rows. Snapshot bootstrap (step 4) DOES read ``Ecosystem`` rows; that
    stays in the original ``seed_provider_models`` function and runs
    after ``seed_all``.

    Args:
        db: Database session (creates new if not provided)

    Returns:
        Dict with per-source statistics. Caller (``run_seed.py``)
        commits.
    """
    close_db = False
    if db is None:
        db = SessionLocal()
        close_db = True

    try:
        logger.info("=" * 60)
        logger.info("STARTING PROVIDER MODEL CATALOG SEEDING")
        logger.info("=" * 60)

        results = {
            "free_tier": {},
            "litellm": {},
            "curated": {},
        }

        # Step 1: Seed free-tier models (CRITICAL - ensures zero cost startup)
        logger.info("\n[Catalog 1/3] Seeding free-tier models...")
        results["free_tier"] = seed_free_tier_models(db)

        # Step 2: Seed from LiteLLM (comprehensive baseline)
        logger.info("\n[Catalog 2/3] Seeding from LiteLLM database...")
        results["litellm"] = seed_from_litellm(db)

        # Step 3: Seed from curated YAML (high-confidence overrides for flagship models)
        logger.info("\n[Catalog 3/3] Seeding top-tier curated models...")
        results["curated"] = seed_from_curated_yaml(db)

        stats = get_model_stats(db)

        logger.info("\n" + "=" * 60)
        logger.info("PROVIDER MODEL CATALOG SEED COMPLETE")
        logger.info("=" * 60)
        logger.info(f"Free-tier models: {results['free_tier'].get('models_added', 0)}")
        logger.info(f"LiteLLM models: {results['litellm'].get('models_added', 0)}")
        logger.info(f"Top-tier curated models: {results['curated'].get('models_added', 0)}")
        logger.info(f"Total models in database: {stats.get('total_models', 0)}")
        logger.info(f"Available models: {stats.get('available_models', 0)}")
        logger.info("=" * 60)

        return {
            "success": True,
            "results": results,
            "stats": stats,
        }

    except Exception as e:
        logger.error(f"Provider model catalog seeding failed: {e}")
        return {
            "success": False,
            "message": str(e),
        }

    finally:
        if close_db:
            db.close()


def seed_provider_models(db: Optional[Session] = None) -> Dict[str, Any]:
    """
    Main seeding function - seeds provider models from all sources.

    Seeding order:
    1. Free-tier models (critical for zero-cost startup)
    2. LiteLLM database (comprehensive baseline)
    3. Top-tier curated models (high-confidence flagship model data)
    4. Per-ecosystem ProviderModelSnapshot bootstrap from the catalog

    Composes :func:`seed_provider_models_catalog` (steps 1-3) + the
    snapshot bootstrap (step 4). Kept as the public entrypoint for
    backwards compatibility — existing callers (admin MCP tool,
    standalone CLI use, the post-bootstrap retry path) keep working
    without change.

    Callers that need the catalog seeded BEFORE ecosystems exist
    should use ``seed_provider_models_catalog`` directly, then run
    ``_seed_model_snapshots_from_catalog`` after ecosystem seeding.

    Args:
        db: Database session (creates new if not provided)

    Returns:
        Dict with overall statistics
    """
    close_db = False
    if db is None:
        db = SessionLocal()
        close_db = True

    try:
        catalog_result = seed_provider_models_catalog(db)
        if not catalog_result.get("success"):
            return catalog_result

        # Step 4: Bootstrap ecosystem-scoped snapshots from the global catalog (post-reset UX)
        logger.info("\n[Step 4/4] Bootstrapping ProviderModelSnapshot from catalog...")
        snapshots = _seed_model_snapshots_from_catalog(db)

        results = catalog_result.get("results", {})
        results["snapshots"] = snapshots

        # Refresh stats after step 4 in case it touched anything observable.
        stats = get_model_stats(db)

        return {
            "success": True,
            "results": results,
            "stats": stats,
        }

    except Exception as e:
        logger.error(f"Provider model seeding failed: {e}")
        return {
            "success": False,
            "message": str(e)
        }

    finally:
        if close_db:
            db.close()


if __name__ == "__main__":
    """Run seeding standalone"""
    logging.basicConfig(level=logging.INFO)
    
    result = seed_provider_models()
    
    if result["success"]:
        print("\nProvider model seeding completed successfully!")
    else:
        print(f"\nProvider model seeding failed: {result.get('message')}")