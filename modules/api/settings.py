# modules/api/settings.py

import os
import json
import importlib
import concurrent.futures
from typing     import Any, Dict, List, Optional
from importlib  import import_module
import logging
from datetime import datetime, timedelta
import threading

from fastapi    import APIRouter, HTTPException, status, Body, Depends, Request, Query
from fastapi.responses import StreamingResponse
from pydantic   import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from modules.utils      import get_embedding, init_vector_store
from modules.encryption import encrypt_api_key, decrypt_api_key
from modules.providers.ollama import Client as OllamaClient
from modules.providers.base    import BaseLLMClient
from modules.api.auth import current_active_user
from modules.models import User
from modules.database import SessionLocal, get_db
from modules.cascading_config import CascadingConfigManager
from modules.log_handlers_utils import performance_logger
from modules.api.agents import get_current_ecosystem_id
from modules.api.access import require_ecosystem_membership, require_ecosystem_admin_or_superuser
from modules.providers.factory import get_available_providers
from modules.cache_manager import cache_manager
from modules.models import Ecosystem, UserEcosystemMembership  # Add missing import
from modules.providers.capability_detector import CapabilityDetector
from modules.constants import ADMIN_ECOSYSTEM_ID, UserEcosystemRole

router = APIRouter(prefix="/settings", tags=["settings"])
logger = logging.getLogger(__name__)

# Simple in-memory cache for model lists to avoid repeated API calls
_model_cache = {}
_cache_expiry = {}

def _k_providers(ecosystem_id: int) -> str:
    return cache_manager.build_key("api", "providers", "v1", "eco", str(ecosystem_id))

def _k_provider_full_config(ecosystem_id: int, provider_name: str) -> str:
    return cache_manager.build_key("api", "provider_full_config", "v1", "eco", str(ecosystem_id), "p", provider_name)

def _k_models_snapshot(ecosystem_id: Optional[int], provider_name: str) -> str:
    # Ecosystem-specific snapshots are preferred; fall back to global-only key if ecosystem_id is None.
    if ecosystem_id is None:
        return cache_manager.build_key("api", "models", "v1", "p", provider_name)
    return cache_manager.build_key("api", "models_snapshot", "v1", "eco", str(ecosystem_id), "p", provider_name)

def _legacy_models_snapshot_key(ecosystem_id: Optional[int], provider_name: str) -> str:
    return f"models:snapshot:{ecosystem_id}:{provider_name}" if ecosystem_id is not None else f"models:{provider_name}"

def _legacy_providers_key(ecosystem_id: int) -> str:
    return f"providers:ecosystem:{ecosystem_id}"

def _legacy_provider_full_config_key(ecosystem_id: int, provider_name: str) -> str:
    return f"provider_full_config:{provider_name}:ecosystem:{ecosystem_id}"

def _get_cached_models(provider_name: str, ecosystem_id: Optional[int] = None, max_age_minutes: int = 30) -> Optional[List[Dict[str, Any]]]:
    """Get cached models if they exist and are not expired (ecosystem-aware)."""
    # Try Redis cache first (more persistent, shared across containers)
    try:
        redis_cache_key = _k_models_snapshot(ecosystem_id, provider_name)
        
        cached_result = cache_manager.get_json(redis_cache_key)
        if cached_result:
            logger.info(f"Using Redis cached models for {provider_name}")
            return cached_result

        # Backward-compatible read (legacy keys)
        legacy_key = _legacy_models_snapshot_key(ecosystem_id, provider_name)
        cached_legacy = cache_manager.get_json(legacy_key)
        if cached_legacy:
            # Write-through to new key to migrate gradually
            cache_manager.set_json(redis_cache_key, cached_legacy, ttl=max_age_minutes * 60)
            logger.info(f"Using legacy Redis cached models for {provider_name} (migrated key)")
            return cached_legacy
    except Exception as e:
        logger.debug(f"Redis cache check failed: {e}")
    
    # Fallback to in-memory cache (keyed by provider or provider+ecosystem)
    mem_key = f"{ecosystem_id}:{provider_name}" if ecosystem_id is not None else provider_name
    if mem_key in _model_cache:
        if mem_key in _cache_expiry:
            if datetime.now() < _cache_expiry[mem_key]:
                logger.info(f"Using in-memory cached models for {provider_name} (ecosystem_id={ecosystem_id})")
                return _model_cache[mem_key]
            else:
                logger.info(f"Cache expired for {provider_name}, will refresh")
                del _model_cache[mem_key]
                del _cache_expiry[mem_key]
    return None

def _cache_models(provider_name: str, models: List[Dict[str, Any]], ecosystem_id: Optional[int] = None, max_age_minutes: int = 30):
    """Cache models with expiration in both Redis and in-memory (ecosystem-aware)."""
    # Cache in Redis (more persistent, shared across containers)
    try:
        redis_cache_key = _k_models_snapshot(ecosystem_id, provider_name)
        redis_ttl = max_age_minutes * 60  # Convert minutes to seconds
        
        cache_manager.set_json(redis_cache_key, models, ttl=redis_ttl)
        logger.info(f"Cached {len(models)} models for {provider_name} in Redis (ecosystem_id={ecosystem_id}, expires in {max_age_minutes} minutes)")
    except Exception as e:
        logger.warning(f"Failed to cache models in Redis: {e}")
    
    # Also cache in memory (faster access for same container)
    mem_key = f"{ecosystem_id}:{provider_name}" if ecosystem_id is not None else provider_name
    _model_cache[mem_key] = models
    _cache_expiry[mem_key] = datetime.now() + timedelta(minutes=max_age_minutes)
    logger.info(f"Cached {len(models)} models for {provider_name} in memory (ecosystem_id={ecosystem_id}, expires in {max_age_minutes} minutes)")

def _invalidate_provider_cache(provider_name: str = None, ecosystem_id: int = None):
    """Invalidate cached provider data when configurations change."""
    try:
        if provider_name:
            # Invalidate specific provider cache
            cache_manager.delete(cache_manager.build_key("api", "models", "v1", "p", provider_name))
            cache_manager.delete_pattern(cache_manager.build_key("api", "provider_full_config", "v1", "eco", "*", "p", provider_name))
            # Legacy
            cache_manager.delete(f"models:{provider_name}")
            cache_manager.delete_pattern(f"provider_full_config:{provider_name}:ecosystem:*")
            logger.info(f"Invalidated cache for provider: {provider_name}")
        
        if ecosystem_id:
            # Invalidate ecosystem-wide provider cache
            cache_manager.delete(_k_providers(ecosystem_id))
            cache_manager.delete(_legacy_providers_key(ecosystem_id))
            if provider_name:
                cache_manager.delete(_k_models_snapshot(ecosystem_id, provider_name))
                cache_manager.delete(_legacy_models_snapshot_key(ecosystem_id, provider_name))
            logger.info(f"Invalidated cache for ecosystem: {ecosystem_id}")
        
        # Also clear in-memory cache
        if provider_name:
            if ecosystem_id is not None:
                mem_key = f"{ecosystem_id}:{provider_name}"
                _model_cache.pop(mem_key, None)
                _cache_expiry.pop(mem_key, None)
            _model_cache.pop(provider_name, None)
            _cache_expiry.pop(provider_name, None)
            
    except Exception as e:
        logger.warning(f"Failed to invalidate cache: {e}")


# 
# Provider & Model Schemas
# 

class ProviderConfigDTO(BaseModel):
    api_key_env:        str
    client_class:       str
    chat_model:         str | None = None
    embedding_model:    str | None = None
    reasoning_model:    str | None = None

    model_config = ConfigDict(from_attributes=True)


class ModelInfoDTO(BaseModel):
    name:          str
    display_name:  str
    capabilities:  List[str]
    input_types:   List[str]
    output_types:  List[str]
    context_length: Optional[int] = None
    created: Optional[int] = None
    model_size: Optional[str] = None
    quantization: Optional[str] = None
    provider: Optional[str] = None
    description: Optional[str] = None
    pricing: Optional[Dict[str, Any]] = None

    model_config = ConfigDict(from_attributes=True)


# 
# Core Settings Schemas
# 

class DatabaseConfigDTO(BaseModel):
    url:  str
    echo: bool

    model_config = ConfigDict(from_attributes=True)


class APISettingsDTO(BaseModel):
    host:      str
    port:      int
    reload:    bool
    timeout_s: int

    model_config = ConfigDict(from_attributes=True)


class ContentSettingsDTO(BaseModel):
    allowed_extensions: List[str]
    max_size_mb:        int

    model_config = ConfigDict(from_attributes=True)


class TasksConfigDTO(BaseModel):
    default_poll_interval:       int
    require_approval_by_default: bool
    approval_threshold:          float

    model_config = ConfigDict(from_attributes=True)


class AgentDefaultsDTO(BaseModel):
    default_confidence:   float
    default_memory_scope: str

    model_config = ConfigDict(from_attributes=True)


class UIConfigDTO(BaseModel):
    page_size: int
    theme:     str
    language:  str
    # Chat typing indicator (resolved value and source)
    typing_indicator_style: Optional[str] = None
    typing_indicator_source: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class LoggingConfigDTO(BaseModel):
    level:             str
    langchain_tracing: bool

    model_config = ConfigDict(from_attributes=True)


class FeaturesConfigDTO(BaseModel):
    enable_debates: bool
    enable_rlhf:    bool

    model_config = ConfigDict(from_attributes=True)


# 
# Local-Dev Override Schema
# 

class LocalDevConfigDTO(BaseModel):
    enabled:  bool = False
    provider: str | None = None
    endpoint: str | None = None  # Legacy - no longer used for cloud providers
    models_path: str | None = None

    model_config = ConfigDict(from_attributes=True)


# 
# Provider Settings for UI Toggles and Config
# 

class ProviderSettingsDTO(BaseModel):
    enabled: bool = False
    api_key: str | None = None
    endpoint: str | None = None
    has_api_key: bool = False  # Security: indicates if key is set without exposing it
    # Add other fields as needed (org_id, region, etc)
    # org_id: str | None = None
    # region: str | None = None
    model_config = ConfigDict(from_attributes=True)


# 
# Master Settings Model (named "Settings" to match utils.load_config)
# 

class Settings(BaseModel):
    default_agent:    str
    llm_provider:     str | None = None

    # Default models for different interaction types
    default_model_text_generation:     str | None = None
    default_model_embedding:           str | None = None
    default_model_image_gen:           str | None = None
    default_model_multimodal_input:    str | None = None
    default_model_reasoning:           str | None = None
    
    # New capability-based default models
    default_model_image_analysis:      str | None = None
    default_model_audio_gen:           str | None = None
    default_model_audio_transcription: str | None = None
    default_model_video_gen:           str | None = None
    default_model_video_analysis:      str | None = None
    default_model_code_gen:            str | None = None

    local_dev:        LocalDevConfigDTO

    # Note: Using flexible typing (Dict[str, Any]) because provider configs in the database
    # have evolved beyond the original DTO schemas. They now include extended metadata like
    # capabilities, priorities, display_names, etc. from the unified provider architecture.
    providers:        Dict[str, Any]  # Was: Dict[str, ProviderConfigDTO]
    available_models: Dict[str, Any]  # Was: Dict[str, List[ModelInfoDTO]]

    # New: Per-provider config for toggles and API keys
    providers_config: Dict[str, Any] = {}  # Was: Dict[str, ProviderSettingsDTO]

    vector_store:        str
    vector_store_config: Dict[str, Any]

    database: DatabaseConfigDTO
    api:      APISettingsDTO
    content:  ContentSettingsDTO

    approval_required_actions: List[str]
    tasks:      TasksConfigDTO
    agents:     AgentDefaultsDTO

    ui:       UIConfigDTO
    logging:  LoggingConfigDTO
    features: FeaturesConfigDTO

    # Tool prompt configuration
    tool_prompts: Dict[str, Dict[str, str]] = {}

    # Ecosystem prompt configuration
    system_prompt: str | None = None
    ecosystem_prompt: str | None = None

    model_config = ConfigDict(from_attributes=True)

class SettingsWithErrors(Settings):
    model_errors: dict[str, str]


# Cascading Configuration Models
class SettingOverrideRequest(BaseModel):
    value: Any
    inherited_from: Optional[str] = None

class SettingInheritanceResponse(BaseModel):
    setting_name: str
    ecosystem_id: int
    current_value: Any
    inheritance_source: str
    chain: List[Dict[str, Any]]

class EcosystemSettingsResponse(BaseModel):
    ecosystem_id: int
    settings: Dict[str, Any]  # Changed from nested to flat dictionary


class CommsStrategyConfigResponse(BaseModel):
    ecosystem_id: int
    config: Dict[str, Any]
    source: str
    is_inherited: bool


class CommsStrategySummaryResponse(CommsStrategyConfigResponse):
    degradation: Dict[str, Any]
    executors: Dict[str, Any]
    preview: Dict[str, Any]
    recent_executions: List[Dict[str, Any]]


class CommsStrategyUpdateRequest(BaseModel):
    config: Dict[str, Any]


# Cascading Configuration Endpoints
@router.get("/ecosystems/{ecosystem_id}/settings/inheritance/{setting_name}", response_model=SettingInheritanceResponse)
async def get_setting_inheritance(
    ecosystem_id: int,
    setting_name: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """Get the inheritance chain for a specific setting."""
    # Authorization: must be ecosystem member (or superuser)
    require_ecosystem_membership(db, current_user, ecosystem_id)

    try:
        with CascadingConfigManager(db) as config_manager:
            chain = config_manager.get_inheritance_chain(ecosystem_id, "settings", setting_name)
            if isinstance(chain, dict) and "error" in chain:
                raise HTTPException(status_code=400, detail=chain["error"])
            return SettingInheritanceResponse(**chain)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to get inheritance chain")


@router.get("/ecosystems/{ecosystem_id}/settings", response_model=EcosystemSettingsResponse)
async def get_ecosystem_settings(
    ecosystem_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """Get all settings for an ecosystem with their inheritance status."""
    from modules.constants import ADMIN_ONLY_SETTINGS

    # Authorization: must be ecosystem member (or superuser)
    membership = require_ecosystem_membership(db, current_user, ecosystem_id)

    # Determine if user is an admin
    is_admin = current_user.is_superuser or (
        membership and membership.role in UserEcosystemRole.admin_roles()
    )

    try:
        with CascadingConfigManager(db) as config_manager:
            settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
            if "error" in settings:
                raise HTTPException(status_code=400, detail=settings["error"])

            # Filter out admin-only settings for non-admin users
            if not is_admin:
                settings = {k: v for k, v in settings.items() if k not in ADMIN_ONLY_SETTINGS}

            return EcosystemSettingsResponse(ecosystem_id=ecosystem_id, settings=settings)
    except HTTPException:
        raise
    except Exception as e:
        import traceback
        logger = logging.getLogger("modules.api.settings")
        logger.error(f"Error in get_ecosystem_settings: {e}")
        logger.error(f"Traceback: {traceback.format_exc()}")
        raise HTTPException(status_code=500, detail="Failed to get ecosystem settings")


@router.post("/ecosystems/{ecosystem_id}/settings/{setting_name}/override")
async def set_setting_override(
    ecosystem_id: int,
    setting_name: str,
    request: SettingOverrideRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """Set an ecosystem-specific override for a setting."""
    from modules.constants import ALLOWED_ECOSYSTEM_SETTINGS, SUPERUSER_ONLY_SETTINGS

    # Authorization: must be ecosystem admin (or superuser)
    require_ecosystem_admin_or_superuser(db, current_user, ecosystem_id)

    # Validate setting name against whitelist
    if setting_name not in ALLOWED_ECOSYSTEM_SETTINGS:
        raise HTTPException(status_code=400, detail=f"Invalid setting name: {setting_name}")

    # Some settings require superuser privileges
    if setting_name in SUPERUSER_ONLY_SETTINGS and not current_user.is_superuser:
        raise HTTPException(status_code=403, detail=f"Setting '{setting_name}' requires superuser privileges")

    try:
        with CascadingConfigManager(db) as config_manager:
            result = config_manager.set_ecosystem_override(
                ecosystem_id,
                setting_name,
                request.value,
                request.inherited_from
            )
            if "error" in result:
                raise HTTPException(status_code=400, detail=result["error"])
            return {"message": result["message"]}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to set override")


@router.delete("/ecosystems/{ecosystem_id}/settings/{setting_name}/override")
async def reset_setting_override(
    ecosystem_id: int,
    setting_name: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """Reset a setting to its inherited value."""
    from modules.constants import ALLOWED_ECOSYSTEM_SETTINGS, SUPERUSER_ONLY_SETTINGS

    # Authorization: must be ecosystem admin (or superuser)
    require_ecosystem_admin_or_superuser(db, current_user, ecosystem_id)

    # Validate setting name against whitelist
    if setting_name not in ALLOWED_ECOSYSTEM_SETTINGS:
        raise HTTPException(status_code=400, detail=f"Invalid setting name: {setting_name}")

    # Some settings require superuser privileges
    if setting_name in SUPERUSER_ONLY_SETTINGS and not current_user.is_superuser:
        raise HTTPException(status_code=403, detail=f"Setting '{setting_name}' requires superuser privileges")

    try:
        with CascadingConfigManager(db) as config_manager:
            success = config_manager.reset_to_inherited(ecosystem_id, setting_name)
            if not success:
                raise HTTPException(status_code=400, detail="Failed to reset setting to inherited value")
            return {"message": f"Successfully reset {setting_name} to inherited value"}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail="Failed to reset override")


@router.get("/comms-strategy", response_model=CommsStrategyConfigResponse)
async def get_comms_strategy_config(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """Get the resolved communications strategy configuration for the current ecosystem."""
    require_ecosystem_membership(db, current_user, ecosystem_id)

    from modules.services.comms_strategy_service import CommsStrategyService

    service = CommsStrategyService(db)
    result = service.get_config(ecosystem_id)
    return CommsStrategyConfigResponse(**result)


@router.get("/comms-strategy/summary", response_model=CommsStrategySummaryResponse)
async def get_comms_strategy_summary(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """Get communications strategy config, preview, executor mapping, and recent execution history."""
    require_ecosystem_membership(db, current_user, ecosystem_id)

    from modules.services.comms_strategy_service import CommsStrategyService

    service = CommsStrategyService(db)
    result = service.get_summary(ecosystem_id)
    return CommsStrategySummaryResponse(**result)


@router.put("/comms-strategy", response_model=CommsStrategyConfigResponse)
async def update_comms_strategy_config(
    request: CommsStrategyUpdateRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """Update the ecosystem-specific communications strategy override."""
    require_ecosystem_admin_or_superuser(db, current_user, ecosystem_id)

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    from sqlalchemy.orm.attributes import flag_modified
    from modules.services.comms_strategy_service import CommsStrategyService

    current_settings = dict(ecosystem.settings or {})
    current_settings["comms_strategy"] = request.config
    ecosystem.settings = current_settings
    flag_modified(ecosystem, "settings")
    db.add(ecosystem)
    db.commit()
    db.refresh(ecosystem)

    service = CommsStrategyService(db)
    return CommsStrategyConfigResponse(**service.get_config(ecosystem_id))


@router.delete("/comms-strategy", response_model=CommsStrategyConfigResponse)
async def reset_comms_strategy_config(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """Reset the ecosystem-specific communications strategy so it inherits from admin defaults."""
    require_ecosystem_admin_or_superuser(db, current_user, ecosystem_id)

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    from sqlalchemy.orm.attributes import flag_modified
    from modules.services.comms_strategy_service import CommsStrategyService

    current_settings = dict(ecosystem.settings or {})
    current_settings.pop("comms_strategy", None)
    ecosystem.settings = current_settings
    flag_modified(ecosystem, "settings")
    db.add(ecosystem)
    db.commit()
    db.refresh(ecosystem)

    service = CommsStrategyService(db)
    return CommsStrategyConfigResponse(**service.get_config(ecosystem_id))


@router.post("/comms-strategy/run", response_model=Dict[str, Any])
async def run_comms_strategy_now(
    dispatch: bool = Query(True),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """Evaluate due communications lanes immediately for the current ecosystem."""
    require_ecosystem_admin_or_superuser(db, current_user, ecosystem_id)

    from modules.services.comms_strategy_service import CommsStrategyService

    service = CommsStrategyService(db)
    return await service.run_due_strategies(ecosystem_ids=[ecosystem_id], dispatch=dispatch)


# =============================================================================
# DONATED KEY POOL — per-ecosystem toggle (cascading config)
# =============================================================================


class DonatedKeysConfigResponse(BaseModel):
    """Resolved donated-key-pool config for the current ecosystem."""
    enabled: bool
    inherited: bool          # True when this ecosystem has no own override
    default_enabled: bool    # the platform default (what inheriting resolves to)


class DonatedKeysUpdateRequest(BaseModel):
    enabled: bool


@router.get("/donated-keys", response_model=DonatedKeysConfigResponse)
async def get_donated_keys_config(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """Resolved donated-key-pool toggle for the current ecosystem.

    Cascades ecosystem → admin (platform) → default (enabled). Governs BOTH
    whether this ecosystem accepts donated keys and whether its inference falls
    back to them. See docs/architecture/DONATED_KEY_POOL.md.
    """
    require_ecosystem_membership(db, current_user, ecosystem_id)

    from modules.services.provider_key_pool_service import ProviderKeyPoolService

    return DonatedKeysConfigResponse(**ProviderKeyPoolService(db, ecosystem_id).get_config())


@router.put("/donated-keys", response_model=DonatedKeysConfigResponse)
async def update_donated_keys_config(
    request: DonatedKeysUpdateRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """Set this ecosystem's explicit donated-key-pool override."""
    require_ecosystem_admin_or_superuser(db, current_user, ecosystem_id)

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    from sqlalchemy.orm.attributes import flag_modified

    from modules.services.provider_key_pool_service import ProviderKeyPoolService

    current_settings = dict(ecosystem.settings or {})
    block = dict(current_settings.get("donated_keys") or {})
    block["enabled"] = bool(request.enabled)
    current_settings["donated_keys"] = block
    ecosystem.settings = current_settings
    flag_modified(ecosystem, "settings")
    db.add(ecosystem)
    db.commit()
    db.refresh(ecosystem)

    return DonatedKeysConfigResponse(**ProviderKeyPoolService(db, ecosystem_id).get_config())


@router.delete("/donated-keys", response_model=DonatedKeysConfigResponse)
async def reset_donated_keys_config(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """Reset this ecosystem's override so it inherits the platform default."""
    require_ecosystem_admin_or_superuser(db, current_user, ecosystem_id)

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    from sqlalchemy.orm.attributes import flag_modified

    from modules.services.provider_key_pool_service import ProviderKeyPoolService

    current_settings = dict(ecosystem.settings or {})
    block = dict(current_settings.get("donated_keys") or {})
    block.pop("enabled", None)
    if block:
        current_settings["donated_keys"] = block
    else:
        current_settings.pop("donated_keys", None)
    ecosystem.settings = current_settings
    flag_modified(ecosystem, "settings")
    db.add(ecosystem)
    db.commit()
    db.refresh(ecosystem)

    return DonatedKeysConfigResponse(**ProviderKeyPoolService(db, ecosystem_id).get_config())


# ============================================================
# ACCESS POLICY ENDPOINTS
# ============================================================

class EcosystemAccessPolicyUpdate(BaseModel):
    """Update ecosystem access policy fields."""
    # Discovery
    listed: Optional[bool] = None
    indexable: Optional[bool] = None
    featured: Optional[bool] = None
    
    # Access
    access_level: Optional[str] = None  # none, direct_link, members, authenticated, public
    access_config: Optional[Dict[str, Any]] = None
    
    # Interaction
    interaction_policy: Optional[Dict[str, Any]] = None
    rate_limits: Optional[Dict[str, int]] = None
    fork_policy: Optional[str] = None  # disabled, with_attribution, open
    participation_policy: Optional[Dict[str, Any]] = None


@router.get("/ecosystems/{ecosystem_id}/access-policy")
@performance_logger("get_ecosystem_access_policy")
async def get_ecosystem_access_policy(
    ecosystem_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Get access policy for an ecosystem.
    
    Requires ecosystem membership with at least 'user' role.
    """
    from modules.models import UserEcosystemMembership
    
    # Check membership
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id
    ).first()
    
    if not membership and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Not a member of this ecosystem")
    
    # Get ecosystem
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    return {
        "listed": ecosystem.listed,
        "indexable": ecosystem.indexable,
        "featured": ecosystem.featured,
        "verified": ecosystem.verified,
        "access_level": ecosystem.access_level,
        "access_config": ecosystem.access_config or {},
        "interaction_policy": ecosystem.interaction_policy or {},
        "rate_limits": ecosystem.rate_limits or {"views_per_hour": 100, "chats_per_hour": 10},
        "fork_policy": ecosystem.fork_policy,
        "participation_policy": CascadingConfigManager(db).get_participation_config(ecosystem_id)[0],
    }


@router.put("/ecosystems/{ecosystem_id}/access-policy")
@performance_logger("update_ecosystem_access_policy")
async def update_ecosystem_access_policy(
    ecosystem_id: int,
    policy: EcosystemAccessPolicyUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """
    Update access policy for an ecosystem.
    
    Requires ecosystem membership with 'admin' or 'owner' role.
    """
    from modules.models import UserEcosystemMembership

    # Check admin membership
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id,
        UserEcosystemMembership.role.in_(UserEcosystemRole.admin_roles())
    ).first()

    if not membership and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Admin access required")

    # Get ecosystem
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    # Validate access_level
    valid_access_levels = ['none', 'direct_link', 'members', 'authenticated', 'public']
    if policy.access_level and policy.access_level not in valid_access_levels:
        raise HTTPException(status_code=400, detail=f"Invalid access_level. Must be one of: {valid_access_levels}")
    
    # Validate fork_policy
    valid_fork_policies = ['disabled', 'with_attribution', 'open']
    if policy.fork_policy and policy.fork_policy not in valid_fork_policies:
        raise HTTPException(status_code=400, detail=f"Invalid fork_policy. Must be one of: {valid_fork_policies}")

    # Check feature flags for public visibility
    from modules.cascading_config import CascadingConfigManager
    cfg = CascadingConfigManager(db)
    flags, _, _ = cfg.get_feature_flags(ecosystem_id)
    eco_flags = flags.get('ecosystem_management', {})

    # Check if public ecosystems are allowed
    allow_public = eco_flags.get('allow_public_ecosystems', True)
    if not allow_public:
        # Block setting ecosystem to public visibility
        if policy.access_level == 'public':
            raise HTTPException(
                status_code=403,
                detail="Public ecosystems are not allowed. Contact a platform administrator to enable this feature."
            )
        if policy.listed is True:
            raise HTTPException(
                status_code=403,
                detail="Public listing of ecosystems is not allowed. Contact a platform administrator to enable this feature."
            )

    # Update fields
    if policy.listed is not None:
        ecosystem.listed = policy.listed
    if policy.indexable is not None:
        ecosystem.indexable = policy.indexable
    if policy.featured is not None:
        # Only superusers can change featured status
        if not user.is_superuser:
            raise HTTPException(status_code=403, detail="Only admins can change featured status")
        ecosystem.featured = policy.featured
    if policy.access_level is not None:
        ecosystem.access_level = policy.access_level
    if policy.access_config is not None:
        ecosystem.access_config = {**(ecosystem.access_config or {}), **policy.access_config}
    if policy.interaction_policy is not None:
        ecosystem.interaction_policy = {**(ecosystem.interaction_policy or {}), **policy.interaction_policy}
    if policy.rate_limits is not None:
        ecosystem.rate_limits = {**(ecosystem.rate_limits or {}), **policy.rate_limits}
    if policy.fork_policy is not None:
        ecosystem.fork_policy = policy.fork_policy
    if policy.participation_policy is not None:
        from sqlalchemy.orm.attributes import flag_modified

        ecosystem.settings = ecosystem.settings or {}
        existing_participation = ecosystem.settings.get("participation") or {}
        ecosystem.settings["participation"] = {**existing_participation, **policy.participation_policy}
        flag_modified(ecosystem, "settings")

    db.commit()

    # Auto-versioning: Create version snapshot if significant changes
    try:
        from modules.services.auto_versioning import version_after_update
        changed_fields = []
        if policy.listed is not None:
            changed_fields.append("listed")
        if policy.access_level is not None:
            changed_fields.append("access_level")
        if policy.access_config is not None:
            changed_fields.append("access_config")
        if policy.interaction_policy is not None:
            changed_fields.append("interaction_policy")
        if policy.fork_policy is not None:
            changed_fields.append("fork_policy")

        if changed_fields:
            await version_after_update(
                db=db,
                entity_type="ecosystem",
                entity_id=ecosystem.id,
                update_data={f: getattr(policy, f) for f in changed_fields if hasattr(policy, f)},
                user_id=user.id,
                change_summary=f"Access policy updated: {', '.join(changed_fields)}",
            )
    except Exception as version_err:
        logger.warning(f"Auto-versioning skipped for ecosystem {ecosystem.id}: {version_err}")

    db.refresh(ecosystem)

    logger.info(f"Updated access policy for ecosystem {ecosystem.slug} (id={ecosystem.id})")
    
    return {
        "listed": ecosystem.listed,
        "indexable": ecosystem.indexable,
        "featured": ecosystem.featured,
        "verified": ecosystem.verified,
        "access_level": ecosystem.access_level,
        "access_config": ecosystem.access_config or {},
        "interaction_policy": ecosystem.interaction_policy or {},
        "rate_limits": ecosystem.rate_limits or {"views_per_hour": 100, "chats_per_hour": 10},
        "fork_policy": ecosystem.fork_policy
    }


# 
# Routes
# 

def build_settings_from_database(config_manager: CascadingConfigManager, ecosystem_id: int) -> SettingsWithErrors:
    """Build settings object entirely from database."""
    logger = logging.getLogger("modules.api.settings")
    
    try:
        logger.debug(f" build_settings_from_database called with ecosystem_id={ecosystem_id}")
        
        # Get all settings for the ecosystem
        all_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
        logger.debug(f" Retrieved all_settings from config_manager for ecosystem {ecosystem_id}")
        logger.debug(f" all_settings keys: {list(all_settings.keys())}")
        
        # Check if provider_configs are in the settings
        if "provider_configs" in all_settings:
            provider_configs = all_settings["provider_configs"]
            logger.info(f"SUCCESS: Found provider_configs in all_settings with {len(provider_configs)} providers")
            logger.debug(f" Provider names: {list(provider_configs.keys())}")
        else:
            logger.warning(f"WARNING: No provider_configs found in all_settings")
            logger.debug(f" Available keys: {list(all_settings.keys())}")
        
        # Build the settings object
        settings = SettingsWithErrors(
            default_agent=str(all_settings.get("primary_agent_id", "1")),
            llm_provider=all_settings.get("default_provider") or None,
            default_model_text_generation=all_settings.get("default_model"),
            default_model_embedding=all_settings.get("default_model_embedding"),
            default_model_image_gen=all_settings.get("default_model_image_gen"),
            default_model_multimodal_input=all_settings.get("default_model_multimodal_input"),
            default_model_reasoning=all_settings.get("default_model_reasoning"),
            default_model_image_analysis=all_settings.get("default_model_image_analysis"),
            default_model_audio_gen=all_settings.get("default_model_audio_gen"),
            default_model_audio_transcription=all_settings.get("default_model_audio_transcription"),
            default_model_video_gen=all_settings.get("default_model_video_gen"),
            default_model_video_analysis=all_settings.get("default_model_video_analysis"),
            default_model_code_gen=all_settings.get("default_model_code_gen"),
            local_dev=LocalDevConfigDTO(
                enabled=all_settings.get("local_dev", {}).get("enabled", False),
                provider=all_settings.get("local_dev", {}).get("provider") or None,
                endpoint=all_settings.get("local_dev", {}).get("endpoint", "http://localhost:11434"),
                models_path=all_settings.get("local_dev", {}).get("models_path") or None
            ),
            providers={},  # Will be populated from database
            available_models={},  # Will be populated from database
            providers_config={},  # Will be populated from database
            vector_store=all_settings.get("vector_store", "chroma"),
            vector_store_config=all_settings.get("vector_store_config", {}),
            database=DatabaseConfigDTO(
                url=all_settings.get("database", {}).get("url", ""),
                echo=all_settings.get("database", {}).get("echo", False)
            ),
            api=APISettingsDTO(
                host=all_settings.get("api", {}).get("host", "0.0.0.0"),
                port=all_settings.get("api", {}).get("port", 8000),
                reload=all_settings.get("api", {}).get("reload", True),
                timeout_s=all_settings.get("api", {}).get("timeout_s", 300)
            ),
            content=ContentSettingsDTO(
                allowed_extensions=all_settings.get("content", {}).get("allowed_extensions", [".pdf", ".txt", ".md"]),
                max_size_mb=all_settings.get("content", {}).get("max_size_mb", 50)
            ),
            approval_required_actions=all_settings.get("approval_required_actions", []),
            tasks=TasksConfigDTO(
                default_poll_interval=all_settings.get("tasks", {}).get("default_poll_interval", 15),
                require_approval_by_default=all_settings.get("tasks", {}).get("require_approval_by_default", False),
                approval_threshold=all_settings.get("tasks", {}).get("approval_threshold", 0.5)
            ),
            agents=AgentDefaultsDTO(
                default_confidence=all_settings.get("agents", {}).get("default_confidence", 0.85),
                default_memory_scope=all_settings.get("agents", {}).get("default_memory_scope", "session")
            ),
            ui=UIConfigDTO(
                page_size=all_settings.get("ui", {}).get("page_size", 25),
                theme=all_settings.get("ui", {}).get("theme", "light"),
                language=all_settings.get("ui", {}).get("language", "en"),
                typing_indicator_style=(
                    (all_settings.get("ui", {})
                        .get("chat", {})
                        .get("typing_indicator", {})
                        .get("style"))
                    or "dots_bubble"
                ),
                typing_indicator_source=(
                    "ecosystem" if (all_settings.get("ui", {})
                        .get("chat", {})
                        .get("typing_indicator", {})
                        .get("style")
                    ) else "default"
                )
            ),
            logging=LoggingConfigDTO(
                level=all_settings.get("logging", {}).get("level", "INFO"),
                langchain_tracing=all_settings.get("logging", {}).get("langchain_tracing", False)
            ),
            features=FeaturesConfigDTO(
                enable_debates=all_settings.get("features", {}).get("enable_debates", False),
                enable_rlhf=all_settings.get("features", {}).get("enable_rlhf", False)
            ),
            tool_prompts=all_settings.get("tool_prompts", {}),
            system_prompt=all_settings.get("system_prompt"),
            ecosystem_prompt=all_settings.get("ecosystem_prompt"),
            model_errors={}  # Initialize with empty model errors
        )
        
        logger.info(f"SUCCESS: Built Settings object successfully")
        
        # Now populate providers and models from database
        logger.debug(f" Populating providers and models from database...")
        
        # Get provider configurations from database
        try:
            # Test if we can get provider configs from the database
            # Provider configs will be loaded from all_settings if available
            
            # Get provider configs from the all_settings that we already retrieved
            if "provider_configs" in all_settings:
                provider_configs = all_settings["provider_configs"]
                logger.info(f"SUCCESS: Found provider_configs in all_settings with {len(provider_configs)} providers")
                
                # Populate the settings object with provider configs
                settings.providers = provider_configs
                settings.providers_config = provider_configs
                logger.info(f"SUCCESS: Populated settings.providers and settings.providers_config with {len(provider_configs)} providers")
                
                # Also populate available_models from the provider configs
                available_models = {}
                for provider_name, config in provider_configs.items():
                    if "models" in config:
                        available_models[provider_name] = config["models"]
                
                settings.available_models = available_models
                logger.info(f"SUCCESS: Populated settings.available_models with models from {len(available_models)} providers")
                
            else:
                logger.warning(f"WARNING: No provider_configs found in all_settings")
                
                # Fallback: Try to get provider configs directly from ecosystem settings
                logger.debug(f" Trying to get provider configs directly from ecosystem settings...")
                ecosystem = config_manager.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
                
                if ecosystem and ecosystem.settings:
                    logger.info(f"SUCCESS: Found ecosystem: {ecosystem.name} (ID: {ecosystem.id})")
                    logger.debug(f" Ecosystem settings keys: {list(ecosystem.settings.keys())}")
                    
                    if "provider_configs" in ecosystem.settings:
                        provider_configs = ecosystem.settings["provider_configs"]
                        logger.info(f"SUCCESS: Found provider_configs in ecosystem settings with {len(provider_configs)} providers")
                        logger.debug(f" Provider names: {list(provider_configs.keys())}")
                        
                        # Populate the settings object
                        settings.providers = provider_configs
                        settings.providers_config = provider_configs
                        logger.info(f"SUCCESS: Populated settings.providers and settings.providers_config")
                    else:
                        logger.warning(f"WARNING: No provider_configs found in ecosystem settings")
                else:
                    logger.warning(f"WARNING: Ecosystem {ecosystem_id} not found or has no settings")
            
        except Exception as e:
            logger.error(f"ERROR: Error getting provider configs from database: {e}")
            logger.error(f" Full traceback:")
            import traceback
            traceback.print_exc()
        
        # Load tool prompts from database
        logger.debug(f" Loading tool prompts from database...")
        try:
            tool_prompts = config_manager.get_tool_prompts(ecosystem_id)
            settings.tool_prompts = tool_prompts
            logger.info(f"SUCCESS: Loaded {len(tool_prompts)} tool prompts")
        except Exception as e:
            logger.error(f"ERROR: Error loading tool prompts: {e}")
            settings.tool_prompts = {}
        
        # Final verification
        logger.debug(f" Final verification of built settings...")
        logger.debug(f" Final settings.providers count: {len(settings.providers)}")
        logger.debug(f" Final settings.providers_config count: {len(settings.providers_config)}")
        
        if settings.providers:
            logger.info(f"SUCCESS: Settings object has provider configurations")
            logger.info(f"Provider names: {list(settings.providers.keys())}")
        else:
            logger.warning(f"WARNING: Settings object has NO provider configurations")
        
        return settings
        
    except Exception as e:
        logger.error(f"ERROR: ERROR in build_settings_from_database: {e}")
        logger.error(f" Full traceback:")
        import traceback
        traceback.print_exc()
        
        # Return minimal settings with errors
        return SettingsWithErrors(
            default_agent="1",
            llm_provider=None,
            default_model_text_generation=None,
            default_model_embedding=None,
            default_model_image_gen=None,
            default_model_multimodal_input=None,
            default_model_reasoning=None,
            default_model_image_analysis=None,
            default_model_audio_gen=None,
            default_model_audio_transcription=None,
            default_model_video_gen=None,
            default_model_video_analysis=None,
            default_model_code_gen=None,
            local_dev=LocalDevConfigDTO(
                enabled=False,
                provider=None,
                endpoint="http://localhost:11434"
            ),
            providers={},
            available_models={},
            providers_config={},
            vector_store="chroma",
            vector_store_config={},
            database=DatabaseConfigDTO(
                url="sqlite:///./laborforge.db",
                echo=False
            ),
            api=APISettingsDTO(
                host="0.0.0.0",
                port=8000,
                reload=False,
                timeout_s=30
            ),
            content=ContentSettingsDTO(
                allowed_extensions=[".txt", ".md", ".pdf", ".docx"],
                max_size_mb=10
            ),
            approval_required_actions=[],
            tasks=TasksConfigDTO(
                default_poll_interval=5,
                require_approval_by_default=False,
                approval_threshold=0.8
            ),
            agents=AgentDefaultsDTO(
                default_confidence=0.85,
                default_memory_scope="all"
            ),
            ui=UIConfigDTO(
                page_size=20,
                theme="light",
                language="en"
            ),
            logging=LoggingConfigDTO(
                level="INFO",
                langchain_tracing=False
            ),
            features=FeaturesConfigDTO(
                enable_debates=False,
                enable_rlhf=False
            ),
            tool_prompts={},
            system_prompt=None,
            ecosystem_prompt=None,
            model_errors={"database_error": str(e)}
        )


def debug_settings_object(settings: Settings, logger) -> None:
    """Debug helper to log the contents of the settings object."""
    try:
        logger.debug("=== Settings Object Contents ===")
        logger.info(f"default_agent: {type(settings.default_agent)} = {settings.default_agent}")
        logger.info(f"llm_provider: {type(settings.llm_provider)} = {settings.llm_provider}")
        logger.info(f"providers: {type(settings.providers)} = {len(settings.providers)} items")
        logger.info(f"available_models: {type(settings.available_models)} = {len(settings.available_models)} items")
        logger.info(f"providers_config: {type(settings.providers_config)} = {len(settings.providers_config)} items")
        logger.info(f"ui: {type(settings.ui)} = {settings.ui}")
        logger.info(f"logging: {type(settings.logging)} = {settings.logging}")
        logger.info(f"features: {type(settings.features)} = {settings.features}")
        logger.info(f"local_dev: {type(settings.local_dev)} = {settings.local_dev}")
        logger.info(f"database: {type(settings.database)} = {settings.database}")
        logger.info(f"api: {type(settings.api)} = {settings.api}")
        logger.info(f"content: {type(settings.content)} = {settings.content}")
        logger.info(f"tasks: {type(settings.tasks)} = {settings.tasks}")
        logger.info(f"agents: {type(settings.agents)} = {settings.agents}")
        logger.info(f"tool_prompts: {type(settings.tool_prompts)} = {len(settings.tool_prompts)} items")
        logger.debug("=== End Settings Contents ===")
    except Exception as e:
        logger.error(f"Error in debug logging: {e}")


@router.get("/agent/{agent_id}", response_model=Settings)
@performance_logger("get_agent_settings")
def get_agent_settings(
    agent_id: int,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """Get settings for a specific agent with agent-level overrides."""
    logger = logging.getLogger("api.settings.get_agent_settings")
    
    try:
        # Get agent from database
        from modules.models import Agent
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")
        
        # Get ecosystem settings first
        ecosystem_settings = build_settings_from_database(agent.ecosystem_id or ADMIN_ECOSYSTEM_ID, db)
        
        # Apply agent-level overrides
        if agent.settings and isinstance(agent.settings, dict):
            # Typing indicator overrides
            agent_typing_style = agent.settings.get("ui", {}).get("chat", {}).get("typing_indicator", {}).get("style")
            if agent_typing_style:
                ecosystem_settings.ui.typing_indicator_style = agent_typing_style
                ecosystem_settings.ui.typing_indicator_source = "agent"
            
            # Voice settings overrides - add to provider configs
            agent_voice_settings = agent.settings.get("voice", {})
            if agent_voice_settings:
                # Ensure provider_configs structure exists
                if not hasattr(ecosystem_settings, 'providers_config'):
                    ecosystem_settings.providers_config = {}
                
                # Add voice settings to providers_config for frontend consumption
                if "elevenlabs" not in ecosystem_settings.providers_config:
                    ecosystem_settings.providers_config["elevenlabs"] = {}
                
                # Apply agent voice overrides to ecosystem voice settings
                ecosystem_voice_config = ecosystem_settings.providers_config.get("elevenlabs", {})
                
                # Override with agent-specific settings
                if agent_voice_settings.get("voice_id"):
                    ecosystem_voice_config["default_voice_id"] = agent_voice_settings["voice_id"]
                if agent_voice_settings.get("voice_name"):
                    ecosystem_voice_config["default_voice_name"] = agent_voice_settings["voice_name"]
                if agent_voice_settings.get("model_id"):
                    ecosystem_voice_config["default_tts_model"] = agent_voice_settings["model_id"]
                if agent_voice_settings.get("voice_settings"):
                    ecosystem_voice_config["voice_settings"] = agent_voice_settings["voice_settings"]
                if agent_voice_settings.get("enabled") is not None:
                    ecosystem_voice_config["enabled"] = agent_voice_settings["enabled"]
                
                ecosystem_settings.providers_config["elevenlabs"] = ecosystem_voice_config
        
        return ecosystem_settings
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in get_agent_settings: {e}")
        raise HTTPException(status_code=500, detail="Failed to get agent settings")


@router.get("", response_model=SettingsWithErrors)
@performance_logger("get_settings")
def get_settings(user: User = Depends(current_active_user)):
    """Get all settings for the current user's ecosystem."""
    logger = logging.getLogger("api.settings.get_settings")
    
    try:
        logger.info("Starting get_settings function")
        
        # Get ecosystem ID from user's membership
        db = SessionLocal()
        try:
            from modules.models import UserEcosystemMembership
            membership = db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.user_id == user.id
            ).first()
            
            if not membership:
                # If no membership, use admin ecosystem as fallback
                ecosystem_id = ADMIN_ECOSYSTEM_ID
                logger.warning(f"WARNING: User {user.id} has no ecosystem membership, using admin ecosystem")
            else:
                ecosystem_id = membership.ecosystem_id
                logger.info(f"INFO: Retrieved ecosystem_id: {ecosystem_id} from user membership")
        finally:
            db.close()
        
        # Build settings from database
        logger.info("INFO: Building settings from database...")
        config_manager = CascadingConfigManager()
        
        try:
            settings = build_settings_from_database(config_manager, ecosystem_id)
            logger.info("SUCCESS: Successfully built settings from database")
        except Exception as e:
            logger.error(f"ERROR: Failed to build settings from database: {e}")
            logger.error(f"TRACE: Full traceback:")
            import traceback
            traceback.print_exc()
            raise HTTPException(status_code=500, detail="Failed to build settings")
        finally:
            config_manager.db.close()
        
        # Show what we actually have (for debugging)
        logger.debug("=== Settings Object Contents ===")
        logger.info(f"default_agent: {type(settings.default_agent)} = {settings.default_agent}")
        logger.info(f"llm_provider: {type(settings.llm_provider)} = {settings.llm_provider}")
        logger.info(f"providers: {type(settings.providers)} = {len(settings.providers)} items")
        logger.info(f"available_models: {type(settings.available_models)} = {len(settings.available_models)} items")
        logger.info(f"providers_config: {type(settings.providers_config)} = {len(settings.providers_config)} items")
        logger.info(f"ui: {type(settings.ui)} = {settings.ui}")
        logger.info(f"logging: {type(settings.logging)} = {settings.logging}")
        logger.info(f"features: {type(settings.features)} = {settings.features}")
        logger.info(f"local_dev: {type(settings.local_dev)} = {settings.local_dev}")
        logger.info(f"database: {type(settings.database)} = {settings.database}")
        logger.info(f"api: {type(settings.api)} = {settings.api}")
        logger.info(f"content: {type(settings.content)} = {settings.content}")
        logger.info(f"tasks: {type(settings.tasks)} = {settings.tasks}")
        logger.info(f"agents: {type(settings.agents)} = {settings.agents}")
        logger.info(f"tool_prompts: {type(settings.tool_prompts)} = {len(settings.tool_prompts)} items")
        logger.debug("=== End Settings Contents ===")
        
        # Verify provider configurations are present
        if not settings.providers:
            logger.warning("WARNING: Settings object has NO provider configurations!")
            logger.warning("This will cause provider-related API calls to fail!")
        else:
            logger.info(f"SUCCESS: Settings object has {len(settings.providers)} provider configurations")
            logger.info(f"Provider names: {list(settings.providers.keys())}")
        
        # Serialize to dict
        try:
            settings_dict = settings.model_dump()
            logger.info("Settings object successfully serialized to dict")
            return settings_dict
        except Exception as e:
            logger.error(f"ERROR: Failed to serialize settings to dict: {e}")
            raise HTTPException(status_code=500, detail="Failed to serialize settings")
            
    except Exception as e:
        logger.error(f"ERROR: ERROR in get_settings: {e}")
        logger.error(f"TRACE: Full traceback:")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Settings error")


@router.put("", response_model=Settings)
async def update_settings(payload: Settings, request: Request, user: User = Depends(current_active_user)):
    """Update application settings."""
    logger = logging.getLogger("api.settings.update_settings")
    logger.info("SETTINGS: Starting update_settings for user %s", user.id)
    
    # NO MORE save_config() - Use database only
    
    # Convert to dict for processing
    data = payload.model_dump()
    # Avoid dumping full settings payload (may contain endpoints or other sensitive config).
    logger.info("SETTINGS: Received update_settings payload (keys=%s)", list(data.keys()))
    
    # Update the database instead of YAML file
    try:
        logger.info("SETTINGS: Importing CascadingConfigManager")
        from modules.cascading_config import CascadingConfigManager
        config_manager = CascadingConfigManager()
        logger.info("SETTINGS: CascadingConfigManager created")
        
        # Get current ecosystem ID
        logger.info("SETTINGS: Getting current ecosystem ID")
        from modules.api.agents import get_current_ecosystem_id
        ecosystem_id = await get_current_ecosystem_id(request)
        logger.info("SETTINGS: Using ecosystem_id: %s", ecosystem_id)
        
        # Update ecosystem settings in database
        logger.info("SETTINGS: Creating database session")
        db = SessionLocal()
        try:
            logger.info("SETTINGS: Importing Ecosystem model")
            from modules.models import Ecosystem
            logger.info("SETTINGS: Querying ecosystem with ID %s", ecosystem_id)
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem:
                logger.info("SETTINGS: Found ecosystem: %s - %s", ecosystem.id, ecosystem.name)
                # Update ecosystem settings
                current_settings = ecosystem.settings or {}
                logger.info("SETTINGS: Current settings keys: %s", list(current_settings.keys()))
                
                # Map Settings fields to database fields
                if payload.default_agent is not None:
                    logger.info("SETTINGS: Updating default_agent to: %s", payload.default_agent)
                    current_settings["default_agent"] = payload.default_agent
                if payload.llm_provider is not None:
                    logger.info("SETTINGS: Updating llm_provider to: %s", payload.llm_provider)
                    current_settings["llm_provider"] = payload.llm_provider
                
                # Map all model fields to capability_models format
                if any([
                    payload.default_model_text_generation,
                    payload.default_model_embedding,
                    payload.default_model_image_gen,
                    payload.default_model_multimodal_input,
                    payload.default_model_reasoning,
                    payload.default_model_image_analysis,
                    payload.default_model_audio_gen,
                    payload.default_model_audio_transcription,
                    payload.default_model_video_gen,
                    payload.default_model_video_analysis,
                    payload.default_model_code_gen
                ]):
                    if "capability_models" not in current_settings:
                        current_settings["capability_models"] = {}
                    
                    if payload.default_model_text_generation is not None:
                        current_settings["capability_models"]["text_generation"] = payload.default_model_text_generation
                    if payload.default_model_embedding is not None:
                        current_settings["capability_models"]["embedding"] = payload.default_model_embedding
                    if payload.default_model_image_gen is not None:
                        current_settings["capability_models"]["image_generation"] = payload.default_model_image_gen
                    if payload.default_model_multimodal_input is not None:
                        current_settings["capability_models"]["multimodal"] = payload.default_model_multimodal_input
                    if payload.default_model_reasoning is not None:
                        current_settings["capability_models"]["reasoning"] = payload.default_model_reasoning
                    if payload.default_model_image_analysis is not None:
                        current_settings["capability_models"]["image_analysis"] = payload.default_model_image_analysis
                    if payload.default_model_audio_gen is not None:
                        current_settings["capability_models"]["audio_generation"] = payload.default_model_audio_gen
                    if payload.default_model_audio_transcription is not None:
                        current_settings["capability_models"]["audio_transcription"] = payload.default_model_audio_transcription
                    if payload.default_model_video_gen is not None:
                        current_settings["capability_models"]["video_generation"] = payload.default_model_video_gen
                    if payload.default_model_video_analysis is not None:
                        current_settings["capability_models"]["video_analysis"] = payload.default_model_video_analysis
                    if payload.default_model_code_gen is not None:
                        current_settings["capability_models"]["code_generation"] = payload.default_model_code_gen
                
                # Map other settings fields
                if payload.vector_store is not None:
                    current_settings["vector_store"] = payload.vector_store
                if payload.vector_store_config is not None:
                    current_settings["vector_store_config"] = payload.vector_store_config
                if payload.database is not None:
                    current_settings["database"] = payload.database.model_dump() if hasattr(payload.database, 'model_dump') else payload.database
                if payload.api is not None:
                    current_settings["api"] = payload.api.model_dump() if hasattr(payload.api, 'model_dump') else payload.api
                if payload.ui is not None:
                    current_settings["ui"] = payload.ui.model_dump() if hasattr(payload.ui, 'model_dump') else payload.ui
                if payload.logging is not None:
                    current_settings["logging"] = payload.logging.model_dump() if hasattr(payload.logging, 'model_dump') else payload.logging
                if payload.features is not None:
                    current_settings["features"] = payload.features.model_dump() if hasattr(payload.features, 'model_dump') else payload.features
                if payload.local_dev is not None:
                    current_settings["local_dev"] = payload.local_dev.model_dump() if hasattr(payload.local_dev, 'model_dump') else payload.local_dev
                if payload.content is not None:
                    current_settings["content"] = payload.content.model_dump() if hasattr(payload.content, 'model_dump') else payload.content
                if payload.tasks is not None:
                    current_settings["tasks"] = payload.tasks.model_dump() if hasattr(payload.tasks, 'model_dump') else payload.tasks
                if payload.agents is not None:
                    current_settings["agents"] = payload.agents.model_dump() if hasattr(payload.agents, 'model_dump') else payload.agents
                if payload.tool_prompts is not None:
                    current_settings["tool_prompts"] = payload.tool_prompts
                
                logger.info("SETTINGS: About to update ecosystem.settings (keys=%s)", list(current_settings.keys()))
                ecosystem.settings = current_settings
                logger.info("SETTINGS: About to commit database transaction")
                
                # Check if agent_checkin settings changed (before commit)
                old_checkin_config = (ecosystem.settings or {}).get("agent_checkin", {})
                new_checkin_config = current_settings.get("agent_checkin", {})
                checkin_config_changed = old_checkin_config != new_checkin_config
                
                db.commit()
                logger.info("SETTINGS: Database transaction committed successfully")

                # Auto-versioning: Create version snapshot for ecosystem settings change
                try:
                    from modules.services.auto_versioning import version_after_update
                    changed_keys = [k for k in data.keys() if k not in ('id', 'updated_at', 'created_at')]
                    await version_after_update(
                        db=db,
                        entity_type="ecosystem",
                        entity_id=ecosystem_id,
                        update_data={"settings": current_settings},
                        user_id=user.id,
                        change_summary=f"Ecosystem settings updated: {', '.join(changed_keys[:5])}" +
                                       (f" (+{len(changed_keys)-5} more)" if len(changed_keys) > 5 else ""),
                    )
                except Exception as version_err:
                    logger.warning(f"Auto-versioning skipped for ecosystem {ecosystem_id}: {version_err}")

                # Invalidate cached provider data since ecosystem settings changed
                try:
                    _invalidate_provider_cache(ecosystem_id=ecosystem_id)
                    logger.info("SETTINGS: Invalidated provider cache for ecosystem %s", ecosystem_id)
                except Exception as cache_error:
                    logger.warning("SETTINGS: Failed to invalidate cache: %s", cache_error)

                # Sync check-in tasks if agent_checkin config changed
                if checkin_config_changed:
                    try:
                        from modules.scheduler.agent_checkin_manager import sync_checkin_tasks_for_ecosystem
                        logger.info(f"Agent check-in config changed, syncing check-in tasks for ecosystem {ecosystem_id}")
                        sync_result = sync_checkin_tasks_for_ecosystem(ecosystem_id, db)
                        logger.info(
                            f"Check-in sync complete: created={sync_result.get('tasks_created', 0)}, "
                            f"updated={sync_result.get('tasks_updated', 0)}, "
                            f"paused={sync_result.get('tasks_paused', 0)}"
                        )
                    except Exception as sync_error:
                        # Don't fail settings update if check-in sync fails
                        logger.warning(f"Failed to sync check-in tasks after settings update: {sync_error}")

                logger.info(f"Updated ecosystem {ecosystem_id} settings in database")
            else:
                logger.error("SETTINGS: Ecosystem not found for ID %s", ecosystem_id)
                raise HTTPException(status_code=404, detail="Ecosystem not found")
        finally:
            logger.info("SETTINGS: Closing database session")
            db.close()
        
        logger.info("SETTINGS: Settings updated in database successfully")
        
    except Exception as e:
        logger.error("SETTINGS: Error updating settings in database: %s", e)
        import traceback
        logger.error("SETTINGS: Traceback: %s", traceback.format_exc())
        raise HTTPException(status_code=500, detail="Failed to update settings")
    
    # Save ecosystem prompt to database if provided
    if payload.ecosystem_prompt is not None:
        logger.info(f"Updating ecosystem prompt for ecosystem {ecosystem_id}")
        db = SessionLocal()
        try:
            from modules.models import Ecosystem
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem:
                ecosystem.ecosystem_prompt = payload.ecosystem_prompt
                db.commit()
                logger.info("Ecosystem prompt updated in database")
            else:
                logger.warning("Ecosystem not found, cannot update ecosystem prompt")
        except Exception as e:
            logger.error(f"Error updating ecosystem prompt: {e}")
            db.rollback()
        finally:
            db.close()
    
    return payload


@router.post("/providers/{provider}/models/{model:path}/test")
def test_model_endpoint(provider: str, model: str, body: dict = Body(...), user: User = Depends(current_active_user)):
    logger = logging.getLogger("api.settings.test_model_endpoint")
    prompt = body.get("prompt", "Hello, model!")
    logger.info(f"Test model request: provider={provider}, model={model}, prompt={prompt}")
    
    # NO MORE load_config() - Use database only
    from modules.cascading_config import CascadingConfigManager
    from modules.providers.factory import get_llm_client
    
    try:
        # Get provider configuration from database
        config_manager = CascadingConfigManager()
        provider_config = config_manager.get_provider_config(1, provider)  # Use system ecosystem
        
        # Create a config dict that matches what get_llm_client expects
        cfg = {
            "providers": {
                provider: {
                    "client_class": provider_config.get("client_class"),
                    "chat_model": provider_config.get("default_chat_model"),
                    "embedding_model": provider_config.get("default_embedding_model"),
                    "reasoning_model": provider_config.get("default_reasoning_model"),
                    "model": model,
                }
            }
        }
        
        # Use admin ecosystem (ecosystem 1) for system operations
        client = get_llm_client(provider, cfg, ecosystem_id=ADMIN_ECOSYSTEM_ID)
        logger.info(f"Got LLM client for provider={provider}, model={model}")

        # System-level model probe: wrap explicitly in call_context against
        # the admin ecosystem so the cost row is attributed unambiguously
        # (default context fallback is also admin, but pinning it makes
        # the path explicit and survives future call_context defaults).
        # `operation` tags the row for the attribution-quality check.
        from modules.providers.litellm_cost_callback import call_context
        with call_context(
            ecosystem_id=ADMIN_ECOSYSTEM_ID,
            operation="admin.test_model",
        ):
            if hasattr(client, "chat"):
                messages = [{"role": "user", "content": prompt}]
                logger.info(f"Sending chat to model {model} via provider {provider}")
                result = client.chat(messages)
            elif hasattr(client, "complete"):
                logger.info(f"Sending complete to model {model} via provider {provider}")
                result = client.complete(prompt, model=model)
            else:
                logger.error("Provider does not support chat or complete.")
                raise Exception("Provider does not support chat or complete.")

        logger.info(f"Model {model} replied: {result}")
        return {"result": result}
        
    except Exception as e:
        logger.error(f"Test model error: {e}", exc_info=True)
        return {"error": "Model test failed"}


@router.post("/providers/{provider}/models/{model:path}/test/stream")
def test_model_stream_endpoint(provider: str, model: str, body: dict = Body(...), user: User = Depends(current_active_user)):
    logger = logging.getLogger("api.settings.test_model_stream_endpoint")
    prompt = body.get("prompt", "Hello, model!")
    logger.info(f"Test model stream request: provider={provider}, model={model}, prompt={prompt}")
    
    # NO MORE load_config() - Use database only
    from modules.cascading_config import CascadingConfigManager
    from modules.providers.factory import get_llm_client
    
    try:
        # Get provider configuration from database
        config_manager = CascadingConfigManager()
        provider_config = config_manager.get_provider_config(1, provider)  # Use system ecosystem
        
        # Create a config dict that matches what get_llm_client expects
        cfg = {
            "providers": {
                provider: {
                    "client_class": provider_config.get("client_class"),
                    "chat_model": provider_config.get("default_chat_model"),
                    "embedding_model": provider_config.get("default_embedding_model"),
                    "reasoning_model": provider_config.get("default_reasoning_model"),
                    "model": model,
                }
            }
        }
    
        def generate_stream():
            try:
                # Use admin ecosystem (ecosystem 1) for system operations
                client = get_llm_client(provider, cfg, ecosystem_id=ADMIN_ECOSYSTEM_ID)
                logger.info(f"Got LLM client for provider={provider}, model={model}")
                
                # Try streaming chat interface
                if hasattr(client, "chat_stream"):
                    messages = [{"role": "user", "content": prompt}]
                    logger.info(f"Sending streaming chat to model {model} via provider {provider}")
                    for chunk in client.chat_stream(messages, model=model):
                        if chunk:
                            # Parse SSE format from Ollama
                            if chunk.startswith('data: '):
                                try:
                                    data = json.loads(chunk[6:])
                                    if 'choices' in data and data['choices']:
                                        choice = data['choices'][0]
                                        if 'delta' in choice and 'content' in choice['delta']:
                                            content = choice['delta']['content']
                                            if content:
                                                yield f"data: {json.dumps({'content': content, 'type': 'content'})}\n\n"
                                except json.JSONDecodeError:
                                    # Skip malformed JSON
                                    continue
                            else:
                                # Direct content chunk
                                yield f"data: {json.dumps({'content': chunk, 'type': 'content'})}\n\n"
                elif hasattr(client, "complete_stream"):
                    logger.info(f"Sending streaming complete to model {model} via provider {provider}")
                    for chunk in client.complete_stream(prompt, model=model):
                        if chunk:
                            yield f"data: {json.dumps({'content': chunk, 'type': 'content'})}\n\n"
                else:
                    # Fallback to non-streaming with timeout
                    logger.info(f"Provider doesn't support streaming, using regular chat with timeout")
                    if hasattr(client, "chat"):
                        messages = [{"role": "user", "content": prompt}]
                        result = client.chat(messages, model=model)
                    elif hasattr(client, "complete"):
                        result = client.complete(prompt, model=model)
                    else:
                        raise Exception("Provider does not support chat or complete.")
                    
                    # Stream the result character by character to simulate streaming
                    for char in result:
                        yield f"data: {json.dumps({'content': char, 'type': 'content'})}\n\n"
                        import time
                        time.sleep(0.01)  # Small delay to simulate streaming
                
                # Send end marker
                yield f"data: {json.dumps({'type': 'end'})}\n\n"
                
            except Exception as e:
                logger.error(f"Test model stream error: {e}", exc_info=True)
                yield f"data: {json.dumps({'error': str(e), 'type': 'error'})}\n\n"
        
        return StreamingResponse(
            generate_stream(),
            media_type="text/plain",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "Content-Type": "text/event-stream",
            }
        )
        
    except Exception as e:
        logger.error(f"Error setting up provider configuration: {e}")
        raise HTTPException(status_code=500, detail="Provider configuration error")


@router.post("/providers/{provider}/test-connection")
def test_provider_connection(provider: str, user: User = Depends(current_active_user)):
    """
    Test if a provider is properly configured and can connect.
    """
    logger = logging.getLogger("api.settings.test_provider_connection")
    logger.info(f"Testing provider connection: {provider}")
    
    # NO MORE load_config() - Use database only
    from modules.cascading_config import CascadingConfigManager
    from modules.providers.factory import get_llm_client
    from modules.ecosystem_api_keys import ecosystem_api_key_manager
    from modules.database import SessionLocal
    
    try:
        # Get provider configuration from database
        config_manager = CascadingConfigManager()
        provider_config = config_manager.get_provider_config(1, provider)  # Use system ecosystem
        
        # Check if API key is set in admin ecosystem
        db = SessionLocal()
        try:
            api_key = ecosystem_api_key_manager.get_api_key(db, 1, provider)
        finally:
            db.close()
        
        if not api_key:
            return {
                "success": False,
                "error": f"API key not set for provider {provider} in admin ecosystem"
            }
        
        # Try to create client and test connection
        try:
            # Create a config dict that matches what get_llm_client expects
            cfg = {
                "providers": {
                    provider: {
                        "client_class": provider_config.get("client_class"),
                        "chat_model": provider_config.get("chat_model"),
                        "embedding_model": provider_config.get("embedding_model"),
                        "reasoning_model": provider_config.get("reasoning_model")
                    }
                }
            }
            
            # Use admin ecosystem (ecosystem 1) for system operations
            client = get_llm_client(provider, cfg, ecosystem_id=ADMIN_ECOSYSTEM_ID)
            
            # Test with a simple operation
            if hasattr(client, "list_models"):
                models = client.list_models()
                return {
                    "success": True,
                    "message": f"Successfully connected to {provider}",
                    "models_count": len(models) if models else 0
                }
            else:
                return {
                    "success": True,
                    "message": f"Successfully connected to {provider} (no model list available)"
                }
                
        except Exception as e:
            return {
                "success": False,
                "error": f"Failed to connect to {provider}: {str(e)}"
            }
            
    except Exception as e:
        return {
            "success": False,
            "error": f"Error testing provider connection: {str(e)}"
        }


# Add these new endpoints to the existing settings.py file

@router.get("/providers", response_model=Dict[str, Dict[str, Any]])
@performance_logger("get_providers")
def get_providers(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    force_refresh: bool = False  # Optional query parameter to bypass cache
):
    """Get all available providers with their configuration and API key status."""
    logger = logging.getLogger("api.settings.get_providers")
    logger.info(f"🔍 get_providers endpoint called with ecosystem_id: {ecosystem_id} (type: {type(ecosystem_id)}), force_refresh: {force_refresh}")
    
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    cached_result = None
    
    # Try Redis cache first (providers change very infrequently) unless force_refresh
    if not force_refresh:
        try:
            cache_key = _k_providers(ecosystem_id)
            
            cached_result = cache_manager.get_json(cache_key)
            if cached_result:
                logger.info(f"🔍 get_providers returning cached data for ecosystem {ecosystem_id}")
                return cached_result

            # Backward-compatible read
            legacy_key = _legacy_providers_key(ecosystem_id)
            cached_legacy = cache_manager.get_json(legacy_key)
            if cached_legacy:
                cache_manager.set_json(cache_key, cached_legacy, ttl=3600)
                logger.info(f"🔍 get_providers returning legacy cached data for ecosystem {ecosystem_id} (migrated key)")
                return cached_legacy
        except Exception as e:
            logger.warning(f"Redis cache check failed: {e}")
    else:
        logger.info(f"🔍 get_providers force_refresh=True, bypassing cache")
    
    # If not in cache or force_refresh, fetch from database
    from modules.providers.factory import get_available_providers
    result = get_available_providers(ecosystem_id)
    
    # Cache the result for 1 hour (3600 seconds) since provider data changes rarely
    try:
        cache_key = _k_providers(ecosystem_id)
        cache_manager.set_json(cache_key, result, ttl=3600)
        # Also write legacy key for backward compatibility (can be removed later)
        cache_manager.set_json(_legacy_providers_key(ecosystem_id), result, ttl=3600)
        logger.info(f"🔍 get_providers cached data for ecosystem {ecosystem_id}")
    except Exception as e:
        logger.warning(f"Failed to cache providers data: {e}")
    
    logger.info(f"🔍 get_providers endpoint returning: {result}")

    # Opportunistic, DB-only cache preheat (best-effort, non-blocking).
    try:
        from modules.cache_preheater import preheat_settings_caches

        threading.Thread(
            target=preheat_settings_caches,
            args=(ecosystem_id,),
            kwargs={"marker_ttl_seconds": 900},
            daemon=True,
        ).start()
    except Exception:
        pass

    return result

@router.post("/providers/clear-cache")
@performance_logger("clear_providers_cache")
def clear_providers_cache(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Clear the providers cache for the current ecosystem (debugging endpoint)."""
    logger = logging.getLogger("api.settings.clear_providers_cache")
    logger.info(f"🔍 clear_providers_cache called for ecosystem {ecosystem_id}")
    
    try:
        cache_manager.delete(_k_providers(ecosystem_id))
        cache_manager.delete(_legacy_providers_key(ecosystem_id))
        logger.info(f"✓ Cleared providers cache for ecosystem {ecosystem_id}")
        return {"message": "Cache cleared successfully", "ecosystem_id": ecosystem_id}
    except Exception as e:
        logger.error(f"Failed to clear cache: {e}")
        raise HTTPException(status_code=500, detail="Failed to clear cache")

@router.get("/providers/{provider_name}/config")
@performance_logger("get_provider_config")
def get_provider_config(
    provider_name: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Get detailed configuration for a specific provider."""
    from modules.ecosystem_api_keys import ecosystem_api_key_manager
    
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    return ecosystem_api_key_manager.get_provider_configuration(provider_name)

@router.get("/providers/{provider_name}/full-config")
@performance_logger("get_provider_full_config")
def get_provider_full_config(
    provider_name: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """Get full configuration for a specific provider including API key (masked) and custom settings."""
    # Avoid direct prints and non-ASCII characters (Windows-safe logging).
    logger.info("FULL-CONFIG: FUNCTION ENTERED for provider=%s", provider_name)
    logger.info("FULL-CONFIG: Endpoint called for provider=%s, ecosystem_id=%s", provider_name, ecosystem_id)
    
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    # Try Redis cache first (provider configs change very infrequently)
    try:
        cache_key = _k_provider_full_config(ecosystem_id, provider_name)
        
        cached_result = cache_manager.get_json(cache_key)
        if cached_result:
            logger.info("FULL-CONFIG: returning cached data for %s in ecosystem %s", provider_name, ecosystem_id)
            return cached_result

        # Backward-compatible read
        legacy_key = _legacy_provider_full_config_key(ecosystem_id, provider_name)
        cached_legacy = cache_manager.get_json(legacy_key)
        if cached_legacy:
            cache_manager.set_json(cache_key, cached_legacy, ttl=3600)
            logger.info(
                "FULL-CONFIG: returning legacy cached data for %s in ecosystem %s (migrated key)",
                provider_name,
                ecosystem_id,
            )
            return cached_legacy
    except Exception as e:
        logger.warning(f"Redis cache check failed: {e}")
    
    # If not in cache, fetch from database
    from modules.ecosystem_api_keys import ecosystem_api_key_manager
    
    logger.info("FULL-CONFIG: About to call ecosystem_api_key_manager.get_provider_full_configuration")
    
    try:
        result = ecosystem_api_key_manager.get_provider_full_configuration(db, ecosystem_id, provider_name)
        # Avoid dumping full provider configuration to logs (may include masked secrets and verbose blobs).
        logger.info(
            "FULL-CONFIG: Result received (keys=%s)",
            list(result.keys()) if isinstance(result, dict) else type(result),
        )
        
        if not result:
            logger.warning("FULL-CONFIG: No configuration returned for %s, returning 404", provider_name)
            raise HTTPException(status_code=404, detail=f"Provider {provider_name} not found")
        
        # Cache the result for 1 hour (3600 seconds) since provider configs change rarely
        try:
            cache_manager.set_json(cache_key, result, ttl=3600)
            cache_manager.set_json(_legacy_provider_full_config_key(ecosystem_id, provider_name), result, ttl=3600)
            logger.info("FULL-CONFIG: cached data for %s in ecosystem %s", provider_name, ecosystem_id)
        except Exception as e:
            logger.warning(f"Failed to cache provider full config: {e}")
        
        logger.info("FULL-CONFIG: Successfully returning result for %s", provider_name)
        return result
        
    except HTTPException:
        logger.info("FULL-CONFIG: Re-raising HTTPException")
        raise
    except Exception as e:
        logger.error("FULL-CONFIG: Unexpected error for %s: %s", provider_name, e)
        import traceback
        logger.error("FULL-CONFIG: Full traceback: %s", traceback.format_exc())
        raise HTTPException(status_code=500, detail="Internal server error")

class ProviderConfigUpdate(BaseModel):
    """Schema for provider config updates"""
    connection_config: Optional[Dict[str, Any]] = None
    voice_settings: Optional[Dict[str, Any]] = None
    audio_settings: Optional[Dict[str, Any]] = None
    video_settings: Optional[Dict[str, Any]] = None
    rate_limits: Optional[Dict[str, Any]] = None
    capabilities: Optional[Dict[str, Any]] = None
    is_enabled: Optional[bool] = None
    is_default: Optional[bool] = None

@router.patch("/providers/{provider_name}/config")
@performance_logger("update_provider_config")
def update_provider_config(
    provider_name: str,
    config_update: ProviderConfigUpdate,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """
    Update provider-specific configuration.
    
    This endpoint handles ALL provider types:
    - LLM providers (OpenAI, Anthropic, Gemini, etc.)
    - Voice providers (ElevenLabs, Deepgram, etc.)
    - Video providers (HeyGen, Runway, etc.)
    - Email providers (SendGrid, Mailgun, etc.)
    - Storage providers (S3, Azure, GCS, etc.)
    
    The config is stored in:
    ecosystem.settings.provider_configs.{provider_name}
    
    Usage:
    PATCH /api/settings/providers/elevenlabs/config
    {
      "connection_config": {
        "default_voice_id": "Eric",
        "default_tts_model": "eleven_v3"
      }
    }
    """
    try:
        # Verify ecosystem exists
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        if not ecosystem:
            raise HTTPException(status_code=404, detail="Ecosystem not found")
        
        # Initialize settings structure if needed
        if not ecosystem.settings:
            ecosystem.settings = {}
        if "provider_configs" not in ecosystem.settings:
            ecosystem.settings["provider_configs"] = {}
        if provider_name not in ecosystem.settings["provider_configs"]:
            ecosystem.settings["provider_configs"][provider_name] = {}
        
        # Get current provider config
        provider_config = ecosystem.settings["provider_configs"][provider_name]
        
        # Deep merge updates (only update provided fields)
        update_dict = config_update.dict(exclude_unset=True)
        
        for key, value in update_dict.items():
            if isinstance(value, dict) and key in provider_config and isinstance(provider_config[key], dict):
                # Deep merge nested dicts (e.g., connection_config)
                provider_config[key] = {**provider_config[key], **value}
            else:
                # Direct update for non-dict values
                provider_config[key] = value
        
        # Update the provider config
        ecosystem.settings["provider_configs"][provider_name] = provider_config
        
        # Mark as modified for JSONB tracking
        from sqlalchemy.orm.attributes import flag_modified
        flag_modified(ecosystem, "settings")
        
        db.commit()
        
        # Invalidate cached provider data
        _invalidate_provider_cache(provider_name, ecosystem_id)
        
        logger.info(f"Updated {provider_name} config for ecosystem {ecosystem_id}: {list(update_dict.keys())}")
        
        return {
            "message": f"Provider {provider_name} configuration updated successfully",
            "provider": provider_name,
            "ecosystem_id": ecosystem_id,
            "updated_fields": list(update_dict.keys())
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating provider {provider_name} config: {e}", exc_info=True)
        db.rollback()
        raise HTTPException(
            status_code=500, 
            detail="Failed to update provider configuration"
        )

@router.post("/providers/{provider_name}/validate")
@performance_logger("validate_provider")
def validate_provider(
    provider_name: str,
    api_key: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Validate an API key for a specific provider."""
    from modules.ecosystem_api_keys import ecosystem_api_key_manager
    
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    return ecosystem_api_key_manager.validate_api_key(provider_name, api_key)

class SetApiKeyRequest(BaseModel):
    api_key: str
    custom_endpoint: Optional[str] = None
    custom_config: Optional[Dict[str, Any]] = None

@router.post("/providers/{provider_name}/api-key")
@performance_logger("set_provider_api_key")
def set_provider_api_key(
    provider_name: str,
    request: SetApiKeyRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """Set API key for a specific provider in an ecosystem."""
    from modules.ecosystem_api_keys import ecosystem_api_key_manager
    
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    success = ecosystem_api_key_manager.set_api_key(
        db, ecosystem_id, provider_name, request.api_key, request.custom_endpoint, request.custom_config
    )
    
    if success:
        # Invalidate cached data since provider configuration changed
        _invalidate_provider_cache(provider_name, ecosystem_id)
        return {"message": f"API key for {provider_name} set successfully"}
    else:
        raise HTTPException(status_code=400, detail=f"Failed to set API key for {provider_name}")

@router.delete("/providers/{provider_name}/api-key")
@performance_logger("delete_provider_api_key")
def delete_provider_api_key(
    provider_name: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """Delete API key for a specific provider in an ecosystem."""
    from modules.ecosystem_api_keys import ecosystem_api_key_manager
    
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    success = ecosystem_api_key_manager.delete_api_key(db, ecosystem_id, provider_name)
    
    if success:
        # Invalidate cached data since provider configuration changed
        _invalidate_provider_cache(provider_name, ecosystem_id)
        return {"message": f"API key for {provider_name} deleted successfully"}
    else:
        raise HTTPException(status_code=400, detail=f"Failed to delete API key for {provider_name}")

@router.get("/providers/{provider_name}/test")
@performance_logger("test_provider")
def test_provider(
    provider_name: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Test a provider configuration."""
    from modules.providers.factory import validate_provider_setup
    
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    return validate_provider_setup(provider_name, ecosystem_id)

@router.get("/providers/{provider_name}/models")
@performance_logger("get_models_for_provider")
def get_models_for_provider(
    provider_name: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """Get available models for a specific provider (or MCP tools for MCP providers).

    LOGICAL SECTIONS (329 lines):
    1. Authorization Check (lines ~1834-1842)
    2. MCP Provider Handling (lines ~1844-1924) - returns tools instead of models
    3. Video Provider Handling (lines ~1926-2060) - returns avatars/voices
    4. Cache Check (lines ~2062-2072)
    5. Catalog/Snapshot Retrieval (lines ~2074-2093)
    6. Direct Client Fallback (lines ~2095-2155)
    """
    # =================================================================
    # SECTION 1: AUTHORIZATION CHECK
    # =================================================================
    logger.info("MODELS: Endpoint called provider=%s ecosystem_id=%s user_id=%s", provider_name, ecosystem_id, user.id)

    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        logger.info("MODELS: User %s is not superuser, checking ecosystem membership", user.id)
        require_ecosystem_membership(user, ecosystem_id)
        logger.info("MODELS: Ecosystem membership verified for user %s", user.id)
    else:
        logger.info("MODELS: User %s is superuser, skipping ecosystem membership check", user.id)

    # =============================================================
    # SECTION 2: MCP PROVIDER HANDLING
    # Returns tools (not models) for MCP-backed providers
    # =============================================================
    # CRITICAL: Check if this is an MCP provider first
    from modules.mcp.instance_manager import MCP_PROVIDER_MAPPING
    from modules.mcp.tenancy import resolve_runtime_instance_for_definition
    from modules.models import MCPServerDefinition
    
    mcp_definition_name = MCP_PROVIDER_MAPPING.get(provider_name.lower())
    if mcp_definition_name:
        logger.info("MODELS: Provider %s is MCP-backed (definition=%s), returning discovered tools instead of models", provider_name, mcp_definition_name)
        
        # Get MCP definition and instance
        mcp_definition = db.query(MCPServerDefinition).filter(
            MCPServerDefinition.name == mcp_definition_name
        ).first()
        
        if mcp_definition:
            instance = resolve_runtime_instance_for_definition(
                db,
                mcp_definition,
                ecosystem_id=ecosystem_id,
                require_enabled=True,
            )
            
            if instance:
                # Use existing tool discovery service to get tools
                try:
                    from modules.mcp.tool_discovery import get_tool_discovery_service
                    
                    discovery_service = get_tool_discovery_service()
                    tools = discovery_service.get_tools_for_server(instance.id, enabled_only=True)
                    
                    # Format tools as "models" for UI consistency
                    tool_models = []
                    for tool in tools:
                        tool_models.append({
                            "id": tool.get("tool_name", tool.get("name")),
                            "name": tool.get("tool_name", tool.get("name")),
                            "display_name": tool.get("tool_name", tool.get("name", "")).replace("_", " ").title(),
                            "description": tool.get("description", ""),
                            "type": "mcp_tool",
                            "capabilities": {
                                "mcp_tool": True,
                                "requires_params": len(tool.get("input_schema", {}).get("required", [])) > 0
                            },
                            "metadata": {
                                "input_schema": tool.get("input_schema"),
                                "last_discovered": tool.get("last_discovered")
                            }
                        })
                    
                    logger.info("MODELS: Returning %d MCP tools for %s", len(tool_models), provider_name)
                    return {
                        "provider": provider_name,
                        "models": tool_models,
                        "count": len(tool_models),
                        "cached": False,
                        "is_mcp": True,
                        "mcp_instance_id": instance.id,
                        "mcp_definition_id": mcp_definition.id,
                        "sync_endpoint": f"/api/mcp-servers/{instance.id}/sync"
                    }
                except Exception as e:
                    logger.error("MODELS: Error getting MCP tools for %s: %s", provider_name, str(e))
                    return {
                        "provider": provider_name,
                        "models": [],
                        "count": 0,
                        "cached": False,
                        "is_mcp": True,
                        "error": f"Failed to retrieve tools: {str(e)}",
                        "mcp_instance_id": instance.id,
                        "sync_endpoint": f"/api/mcp-servers/{instance.id}/sync"
                    }
            else:
                logger.warning("MODELS: MCP instance not found for %s in ecosystem %s", provider_name, ecosystem_id)
                return {
                    "provider": provider_name,
                    "models": [],
                    "count": 0,
                    "cached": False,
                    "is_mcp": True,
                    "error": "MCP instance not configured for this ecosystem"
                }
        else:
            logger.warning("MODELS: MCP definition not found for %s", provider_name)

    # =============================================================
    # SECTION 3: VIDEO PROVIDER HANDLING
    # Returns avatars/voices instead of models for video providers
    # =============================================================
    # Get provider configuration to check type
    from modules.cascading_config import CascadingConfigManager
    config_manager = CascadingConfigManager()
    provider_config = config_manager.get_provider_config(ecosystem_id, provider_name)
    
    # SPECIAL HANDLING: Video providers don't have traditional "models" - they have avatars and voices
    if provider_config and provider_config.get("provider_type") == "video":
        logger.info("MODELS: %s is a video provider, fetching avatars and voices dynamically", provider_name)
        
        try:
            # Dynamically fetch avatars and voices from the provider API
            if provider_name.lower() == "heygen":
                import asyncio
                from modules.video.heygen_provider import HeyGenVideoProvider
                from modules.ecosystem_api_keys import EcosystemAPIKeyManager
                
                # Get API key
                api_key = EcosystemAPIKeyManager.get_api_key(db, ecosystem_id, provider_name)
                if not api_key:
                    logger.warning("MODELS: No API key for %s, falling back to defaults", provider_name)
                    raise ValueError("No API key configured")
                
                # Create provider instance
                provider = HeyGenVideoProvider(
                    ecosystem_id=ecosystem_id,
                    api_key=api_key,
                    base_url=provider_config.get("connection_config", {}).get("base_url", "https://api.heygen.com")
                )
                
                # Fetch live data from HeyGen API
                logger.info("MODELS: Fetching avatars and voices from HeyGen API...")
                avatars = asyncio.run(provider.list_avatars())
                voices = asyncio.run(provider.list_voices())
                logger.info("MODELS: Fetched %d avatars and %d voices from HeyGen API", len(avatars), len(voices))
                
                # Format as models
                models = []
                
                # Add avatars
                for avatar in avatars:
                    models.append({
                        "id": avatar.avatar_id,
                        "name": avatar.name,
                        "display_name": avatar.name,
                        "description": avatar.description,
                        "type": "avatar",
                        "preview_url": avatar.preview_url,
                        "supports_emotions": avatar.supports_emotions,
                        "metadata": {
                            "avatar_id": avatar.avatar_id,
                            "type": avatar.type,
                            "available_poses": avatar.available_poses
                        }
                    })
                
                # Add voices
                for voice in voices:
                    models.append({
                        "id": voice.voice_id,
                        "name": voice.name,
                        "display_name": voice.name,
                        "description": f"{voice.language or ''} - {voice.gender or ''}".strip(" -"),
                        "type": "voice",
                        "language": voice.language,
                        "gender": voice.gender,
                        "preview_url": voice.preview_url,
                        "emotions_supported": voice.emotions_supported,
                        "metadata": {
                            "voice_id": voice.voice_id
                        }
                    })
                
                logger.info("MODELS: Returning %d dynamic avatars/voices for %s", len(models), provider_name)
                return {
                    "provider": provider_name,
                    "models": models,
                    "count": len(models),
                    "cached": False,
                    "is_video_provider": True,
                    "dynamic": True,
                    "avatar_count": len(avatars),
                    "voice_count": len(voices)
                }
            else:
                # For other video providers, fall back to config defaults
                logger.info("MODELS: Video provider %s doesn't support dynamic fetching, using defaults", provider_name)
                raise ValueError("Dynamic fetching not supported for this provider")
                
        except Exception as e:
            # Fall back to hardcoded defaults from YAML if dynamic fetch fails
            logger.warning("MODELS: Dynamic fetch failed for %s: %s, falling back to defaults", provider_name, str(e))
            
            avatars = provider_config.get("default_avatars", [])
            voices = provider_config.get("default_voices", [])
            
            # Format avatars as "models"
            models = []
            
            # Add avatars
            for avatar in avatars:
                models.append({
                    "id": avatar.get("id", ""),
                    "name": avatar.get("name", ""),
                    "display_name": avatar.get("name", ""),
                    "description": avatar.get("description", ""),
                    "type": "avatar",
                    "gender": avatar.get("gender", ""),
                    "metadata": avatar
                })
            
            # Add voices
            for voice in voices:
                models.append({
                    "id": voice.get("id", ""),
                    "name": voice.get("name", ""),
                    "display_name": voice.get("name", ""),
                    "description": f"{voice.get('language', '')} - {voice.get('gender', '')}".strip(" -"),
                    "type": "voice",
                    "language": voice.get("language", ""),
                    "gender": voice.get("gender", ""),
                    "metadata": voice
                })
            
            logger.info("MODELS: Returning %d fallback avatars/voices for %s", len(models), provider_name)
            return {
                "provider": provider_name,
                "models": models,
                "count": len(models),
                "cached": False,
                "is_video_provider": True,
                "dynamic": False,
                "fallback_reason": str(e),
                "avatar_count": len(avatars),
                "voice_count": len(voices)
            }

    # =============================================================
    # SECTION 4: CACHE CHECK
    # Return cached models if available and not expired
    # =============================================================
    # Check cache first for better performance (ecosystem-aware)
    cached_models = _get_cached_models(provider_name, ecosystem_id=ecosystem_id)
    if cached_models:
        logger.info("MODELS: Returning %d cached models for %s (ecosystem_id=%s)", len(cached_models), provider_name, ecosystem_id)
        return {
            "provider": provider_name,
            "models": cached_models,
            "count": len(cached_models),
            "cached": True,
            "using_fallback_models": False
        }

    # =============================================================
    # SECTION 5: CATALOG/SNAPSHOT RETRIEVAL
    # Use persisted discovery data for consistent model listing
    # =============================================================
    # Prefer persisted catalog+snapshot view for LLM providers
    try:
        from modules.services.model_discovery_service import get_model_discovery_service
        discovery = get_model_discovery_service(db)
        models = discovery.list_models_for_provider(ecosystem_id=ecosystem_id, provider=provider_name, include_unavailable=False)
        if not models:
            discovery.refresh_snapshots_for_provider(ecosystem_id=ecosystem_id, provider=provider_name)
            models = discovery.list_models_for_provider(ecosystem_id=ecosystem_id, provider=provider_name, include_unavailable=False)

        _cache_models(provider_name, models, ecosystem_id=ecosystem_id)
        return {
            "provider": provider_name,
            "models": models,
            "count": len(models),
            "cached": False,
            "using_fallback_models": False,
            "source": "catalog_snapshot"
        }
    except Exception as e:
        logger.warning("MODELS: Snapshot/catalog path failed for %s: %s (falling back to direct list_models)", provider_name, str(e))

    # =============================================================
    # SECTION 6: DIRECT CLIENT FALLBACK
    # Fall back to live API call via provider client
    # =============================================================
    try:
        # Get provider configuration from database (already fetched above, but keep for consistency)
        logger.info("MODELS: About to create CascadingConfigManager")
        config_manager = CascadingConfigManager()
        logger.info("MODELS: CascadingConfigManager created successfully")
        
        logger.info("MODELS: About to call config_manager.get_provider_config(%s, %s)", ecosystem_id, provider_name)
        provider_config = config_manager.get_provider_config(ecosystem_id, provider_name)
        logger.info("MODELS: config_manager.get_provider_config completed")
        
        if not provider_config:
            raise HTTPException(status_code=404, detail=f"Provider {provider_name} not configured")
        
        # Create provider client dynamically
        logger.info("MODELS: Importing get_provider_client")
        from modules.providers.factory import get_provider_client
        logger.info("MODELS: About to call get_provider_client for %s", provider_name)
        # Factory now constructs Deepgram/ElevenLabs clients with api_key, base_url, and custom_config (e.g., project_id)
        client = get_provider_client(provider_name, cfg=provider_config, ecosystem_id=ecosystem_id, use_litellm=False)
        logger.info("MODELS: get_provider_client completed, client_type=%s", type(client))
        
        # If provider client supports list_models, fetch
        if hasattr(client, 'list_models'):
            logger.info("MODELS: Client has list_models method, calling it")
            models = client.list_models()
            logger.info("MODELS: client.list_models() returned %d models", (len(models) if models else 0))
            using_fallback = False
            # Heuristic: Deepgram client returns curated fallback if API blocked; tag when all models lack metadata.source
            if provider_name == 'deepgram':
                using_fallback = all('metadata' in m and m['metadata'].get('source') is None for m in models) or not models
                logger.info("[DEEPGRAM] models_count=%d using_fallback_models=%s", len(models), using_fallback)
            # Cache and return
            _cache_models(provider_name, models, ecosystem_id=ecosystem_id)
            return {
                "provider": provider_name,
                "models": models,
                "count": len(models),
                "cached": False,
                "using_fallback_models": using_fallback
            }
        else:
            return {
                "provider": provider_name,
                "models": [],
                "count": 0,
                "cached": False,
                "using_fallback_models": False
            }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching models for {provider_name}: {e}")
        # Return an explicit fallback indicator to let UI show warning
        return {
            "provider": provider_name,
            "models": [],
            "count": 0,
            "cached": False,
            "using_fallback_models": True,
            "error": str(e)
        }


@router.post("/restore-providers")
@performance_logger("restore_providers")
def restore_providers(user: User = Depends(current_active_user)):
    """Restore provider configurations from YAML file to database."""
    logger = logging.getLogger("api.settings.restore_providers")
    
    try:
        # Only allow superusers to restore providers
        if not user.is_superuser:
            raise HTTPException(status_code=403, detail="Only superusers can restore providers")
        
        # Import the YAML provider importer
        from modules.yaml_provider_importer import YAMLProviderImporter
        
        # Create importer and run import
        importer = YAMLProviderImporter(config_dir="imports")
        results = importer.import_provider_configs()
        
        if results.get("success", False):
            logger.info("Successfully restored provider configurations")
            return {"status": "success", "message": "Provider configurations restored successfully", "results": results}
        else:
            logger.error(f"Failed to restore provider configurations: {results}")
            raise HTTPException(status_code=500, detail=f"Failed to restore providers: {results.get('error', 'Unknown error')}")
            
    except Exception as e:
        logger.error(f"Error restoring providers: {e}")
        raise HTTPException(status_code=500, detail="Failed to restore providers")

@router.get("/capabilities")
@performance_logger("get_capabilities")
def get_capabilities(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Get all available capabilities with their supported providers."""
    from modules.providers.registry import provider_registry
    from modules.cascading_config import CascadingConfigManager
    
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    # Define all capabilities
    capabilities = {
        "text_generation": {
            "name": "Text Generation",
            "description": "Generate text content, responses, and creative writing",
            "providers": []
        },
        "embedding": {
            "name": "Embedding",
            "description": "Convert text to vector embeddings for similarity search",
            "providers": []
        },
        "image_generation": {
            "name": "Image Generation",
            "description": "Generate images from text descriptions",
            "providers": []
        },
        "image_analysis": {
            "name": "Image Analysis",
            "description": "Analyze and understand image content",
            "providers": []
        },
        "audio_generation": {
            "name": "Audio Generation",
            "description": "Generate speech from text (TTS)",
            "providers": []
        },
        "audio_transcription": {
            "name": "Audio Transcription",
            "description": "Convert speech to text (STT)",
            "providers": []
        },
        "video_generation": {
            "name": "Video Generation",
            "description": "Generate cinematic videos from text descriptions (e.g. Runway, Pika)",
            "providers": []
        },
        "avatar_video_generation": {
            "name": "Avatar Video Generation",
            "description": "Generate talking head videos with digital avatars (e.g. HeyGen, D-ID)",
            "providers": []
        },
        "video_analysis": {
            "name": "Video Analysis",
            "description": "Analyze and understand video content",
            "providers": []
        },
        "reasoning": {
            "name": "Reasoning",
            "description": "Advanced reasoning and problem-solving",
            "providers": []
        },
        "code_generation": {
            "name": "Code Generation",
            "description": "Generate and analyze code",
            "providers": []
        },
        "multimodal": {
            "name": "Multimodal",
            "description": "Process multiple types of input (text, image, audio)",
            "providers": []
        }
    }

    # Capability visibility: hide experimental/stubby slots for non-admin ecosystems.
    # Controlled via cascading config from the admin ecosystem:
    # settings.model_capability_visibility.hidden_for_non_admin: [ ...capability keys... ]
    try:
        if ecosystem_id != ADMIN_ECOSYSTEM_ID:
            config_manager = CascadingConfigManager()
            visibility_cfg = config_manager.get_setting(ecosystem_id, "model_capability_visibility", default={}) or {}
            hidden_for_non_admin = visibility_cfg.get("hidden_for_non_admin") or []
            for cap_key in list(hidden_for_non_admin):
                if cap_key in capabilities:
                    capabilities.pop(cap_key, None)
    except Exception as e:
        logger.warning("Failed to apply model capability visibility rules: %s", e)
    
    # Get available providers and their capabilities
    available_providers = get_available_providers(ecosystem_id)
    
    for provider_name, provider_info in available_providers.items():
        if not provider_info.get("is_active", False):
            continue
            
        provider_config = provider_registry.get_provider_config(provider_name, ecosystem_id)
        if not provider_config:
            continue
        
        # DYNAMIC CAPABILITY DETECTION: Call the provider's list_models() to determine actual capabilities
        provider_capabilities = []
        
        # Check cache first to avoid repeated API calls
        cache_key = f"provider_capabilities:{provider_name}:{ecosystem_id}"
        try:
            cached_capabilities = cache_manager.get_json(cache_key)
            if cached_capabilities:
                provider_capabilities = cached_capabilities
                logger.info(f"Using cached capabilities for {provider_name}: {cached_capabilities}")
            else:
                raise ValueError("No cached capabilities found")
        except Exception:
            # Cache miss - use static configuration fallback
            # Dynamic detection (calling provider.list_models()) was disabled because:
            # 1. It opened a new DB connection per provider during request handling
            # 2. Combined with concurrent requests, this exhausted the connection pool
            # To re-enable: move capability detection to a Celery task that runs periodically
            # and populates the cache, rather than doing it during request handling.
            logger.debug(f"Using static capability fallback for {provider_name}")
            
            # Use static configuration as fallback - get capabilities from provider_info
            provider_capabilities_dict = provider_info.get("provider_info", {}).get("capabilities", {})
            logger.info(f"Static fallback for {provider_name}: provider_capabilities_dict = {provider_capabilities_dict}")
            
            # Text generation (default capability)
            if provider_capabilities_dict.get("supports_streaming", True):
                provider_capabilities.append("text_generation")
            
            # Embeddings
            if provider_capabilities_dict.get("supports_embeddings", False):
                provider_capabilities.append("embedding")
            
            # Vision/Image Analysis (understanding images)
            if provider_capabilities_dict.get("supports_vision", False):
                provider_capabilities.append("image_analysis")
                provider_capabilities.append("multimodal")
            
            # Image Generation (creating images) - SEPARATE from vision
            if provider_capabilities_dict.get("supports_image_generation", False) or provider_capabilities_dict.get("image_generation", False):
                if "image_generation" not in provider_capabilities:
                    provider_capabilities.append("image_generation")
            
            # Audio capabilities - be more specific
            if provider_capabilities_dict.get("supports_tts", False) or provider_capabilities_dict.get("text_to_speech", False):
                provider_capabilities.append("audio_generation")
            
            if provider_capabilities_dict.get("supports_stt", False) or provider_capabilities_dict.get("speech_to_text", False):
                provider_capabilities.append("audio_transcription")
            
            # Cache the static fallback results
            logger.info(f"Static fallback for {provider_name}: final provider_capabilities = {provider_capabilities}")
            cache_manager.set_json(cache_key, provider_capabilities, ttl=300)
            
        # Add provider to each capability it supports
        for capability in provider_capabilities:
            if capability in capabilities:
                capabilities[capability]["providers"].append({
                    "name": provider_name,
                    "display_name": provider_info.get("display_name", provider_name.title()),
                    "type": provider_info.get("type", "cloud"),
                    "is_active": provider_info.get("is_active", False)
                })
    
    return capabilities


@router.get("/capabilities/{capability}/providers")
@performance_logger("get_capability_providers")
def get_capability_providers(
    capability: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Get providers that support a specific capability."""
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    # Get all capabilities first
    all_capabilities = get_capabilities(ecosystem_id, user)
    
    if capability not in all_capabilities:
        raise HTTPException(status_code=404, detail=f"Capability '{capability}' not found")
    
    return {
        "capability": capability,
        "capability_info": all_capabilities[capability],
        "providers": all_capabilities[capability]["providers"]
    }


# Capability metadata registry - defines extra fields per capability/provider
CAPABILITY_EXTRA_FIELDS = {
    "audio_generation": {
        "default_extra_fields": [
            {
                "key": "voice_id",
                "label": "Voice",
                "type": "select",
                "options_endpoint": "/api/settings/providers/{provider}/voices",
                "required": False,
                "description": "Default voice for text-to-speech"
            }
        ],
        "provider_specific": {
            "elevenlabs": [
                {
                    "key": "voice_id",
                    "label": "Voice",
                    "type": "select",
                    "options_endpoint": "/api/settings/providers/elevenlabs/voices",
                    "required": False
                },
                {
                    "key": "stability",
                    "label": "Stability",
                    "type": "slider",
                    "min": 0,
                    "max": 1,
                    "step": 0.05,
                    "default": 0.5,
                    "required": False,
                    "description": "Voice stability (higher = more consistent)"
                },
                {
                    "key": "similarity_boost",
                    "label": "Clarity + Similarity",
                    "type": "slider",
                    "min": 0,
                    "max": 1,
                    "step": 0.05,
                    "default": 0.75,
                    "required": False,
                    "description": "Voice clarity enhancement"
                }
            ]
        }
    },
    "audio_transcription": {
        "default_extra_fields": [],
        "provider_specific": {}
    },
    "avatar_video_generation": {
        "default_extra_fields": [
            {
                "key": "avatar_id",
                "label": "Avatar",
                "type": "select",
                "options_endpoint": "/api/video/avatars?provider={provider}",
                "required": False,
                "description": "Default avatar for video generation"
            },
            {
                "key": "voice_id",
                "label": "Voice",
                "type": "select",
                "options_endpoint": "/api/video/voices?provider={provider}",
                "required": False,
                "description": "Default voice for avatar videos"
            }
        ],
        "provider_specific": {
            "heygen": [
                {
                    "key": "avatar_id",
                    "label": "Avatar",
                    "type": "select",
                    "options_endpoint": "/api/video/avatars?provider=heygen",
                    "required": False
                },
                {
                    "key": "voice_id",
                    "label": "Voice",
                    "type": "select",
                    "options_endpoint": "/api/video/voices?provider=heygen",
                    "required": False
                },
                {
                    "key": "emotion",
                    "label": "Emotion",
                    "type": "select",
                    "options": ["Excited", "Friendly", "Serious", "Soothing", "Broadcaster"],
                    "default": "Friendly",
                    "required": False
                }
            ]
        }
    },
    "video_generation": {
        "default_extra_fields": [],
        "provider_specific": {
            "runway": [
                {
                    "key": "duration",
                    "label": "Duration (seconds)",
                    "type": "select",
                    "options": [4, 8, 16],
                    "default": 4,
                    "required": False
                },
                {
                    "key": "aspect_ratio",
                    "label": "Aspect Ratio",
                    "type": "select",
                    "options": ["16:9", "9:16", "1:1"],
                    "default": "16:9",
                    "required": False
                }
            ]
        }
    }
}


@router.get("/capabilities/{capability}/metadata")
@performance_logger("get_capability_metadata")
def get_capability_metadata(
    capability: str,
    provider: Optional[str] = None,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """
    Get metadata for a capability including extra configuration fields.
    
    Returns information about what additional fields are needed when configuring
    this capability (e.g., voice selection for audio, avatar for video).
    """
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    # Get capability-specific metadata
    capability_meta = CAPABILITY_EXTRA_FIELDS.get(capability, {
        "default_extra_fields": [],
        "provider_specific": {}
    })
    
    # If provider specified, merge provider-specific fields
    extra_fields = capability_meta.get("default_extra_fields", []).copy()
    
    if provider and provider in capability_meta.get("provider_specific", {}):
        # Provider-specific fields override defaults
        extra_fields = capability_meta["provider_specific"][provider]
    
    # Replace {provider} placeholder in endpoints
    if provider:
        for field in extra_fields:
            if "options_endpoint" in field:
                field["options_endpoint"] = field["options_endpoint"].replace("{provider}", provider)
    
    return {
        "capability": capability,
        "has_extra_fields": len(extra_fields) > 0,
        "extra_fields": extra_fields,
        "provider_specific_available": list(capability_meta.get("provider_specific", {}).keys())
    }


class PushModelToAgentsRequest(BaseModel):
    """Request to push a model configuration to all agents."""
    capability: str = "text_generation"
    provider: str
    model: str
    overwrite_existing: bool = False  # If True, overwrite agents that have custom models
    include_platform_agents: bool = False  # If True, also update system agents


class PushModelToAgentsResponse(BaseModel):
    """Response from pushing model to agents."""
    success: bool
    updated_count: int
    skipped_count: int
    platform_agents_count: int  # Number of system agents excluded
    agents_updated: List[str]
    agents_skipped: List[str]
    message: str


@router.post("/push-model-to-agents", response_model=PushModelToAgentsResponse)
@performance_logger("push_model_to_agents")
def push_model_to_agents(
    request: PushModelToAgentsRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """
    Push a model configuration to all agents in the ecosystem.
    
    By default, only updates agents that don't have a custom model set.
    Set overwrite_existing=True to update all agents including those with custom models.
    Set include_platform_agents=True to also update system agents (superuser only).
    """
    from modules.models import Agent
    from sqlalchemy.orm.attributes import flag_modified
    from modules.constants import ADMIN_ECOSYSTEM_ID, is_admin_ecosystem
    
    # Scope hardening:
    # - Superusers can always manage within an ecosystem.
    # - Non-superusers must be ecosystem admins (not just members).
    if not user.is_superuser:
        membership = (
            db.query(UserEcosystemMembership)
            .filter(
                UserEcosystemMembership.user_id == user.id,
                UserEcosystemMembership.ecosystem_id == ecosystem_id,
            )
            .first()
        )
        if not membership or membership.role not in UserEcosystemRole.admin_roles():
            raise HTTPException(status_code=403, detail="Ecosystem admin role required")
    
    # Only text_generation is supported for now
    if request.capability != "text_generation":
        raise HTTPException(
            status_code=400,
            detail=f"Only 'text_generation' capability is supported for push. Got: {request.capability}"
        )
    
    # Only superusers can update system agents
    # And only from ecosystem 1 (superadmin in admin ecosystem) because this is a high-impact change.
    if request.include_platform_agents:
        if not user.is_superuser:
            raise HTTPException(status_code=403, detail="Only superusers can update system agents")
        if not is_admin_ecosystem(ecosystem_id=ecosystem_id):
            raise HTTPException(
                status_code=403,
                detail=f"Updating system agents requires admin ecosystem (ID: {ADMIN_ECOSYSTEM_ID})",
            )
    
    try:
        # Count system agents for reporting
        platform_agents_count = db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem_id,
            Agent.is_platform_agent == True
        ).count()
        
        # Get agents based on include_platform_agents flag
        query = db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id)
        if not request.include_platform_agents:
            query = query.filter(Agent.is_platform_agent == False)
        
        agents = query.all()
        
        updated = []
        skipped = []
        
        for agent in agents:
            # Check if agent has a custom model (non-empty provider and model)
            has_custom_model = bool(agent.provider and agent.model)
            
            if has_custom_model and not request.overwrite_existing:
                # Skip agents with custom models unless overwrite is requested
                skipped.append(agent.name)
                continue
            
            # Update agent's model
            agent.provider = request.provider
            agent.model = request.model
            flag_modified(agent, 'provider')
            flag_modified(agent, 'model')
            updated.append(agent.name)
        
        db.commit()
        
        # Build informative message
        message_parts = [f"Updated {len(updated)} agents with {request.provider}:{request.model}"]
        if not request.include_platform_agents and platform_agents_count > 0:
            message_parts.append(f"({platform_agents_count} system agents excluded)")
        if len(skipped) > 0:
            message_parts.append(f"({len(skipped)} agents with custom models skipped)")
        
        return PushModelToAgentsResponse(
            success=True,
            updated_count=len(updated),
            skipped_count=len(skipped),
            platform_agents_count=platform_agents_count if not request.include_platform_agents else 0,
            agents_updated=updated,
            agents_skipped=skipped,
            message=" ".join(message_parts)
        )
        
    except Exception as e:
        db.rollback()
        logger.error(f"Failed to push model to agents: {e}")
        raise HTTPException(status_code=500, detail="Failed to push model to agents")


@router.post("/push-model-to-all-agents", response_model=PushModelToAgentsResponse)
@performance_logger("push_model_to_all_agents")
def push_model_to_all_agents(
    request: PushModelToAgentsRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Push a model configuration to all agents across the platform (superuser only, from admin ecosystem).

    Notes:
    - This updates Agent.provider + Agent.model (agent-level explicit configuration).
    - By default, agents with an existing provider+model are considered "custom" and are skipped
      unless overwrite_existing=True. (This matches push-model-to-agents behavior.)
    - System agents are excluded unless include_platform_agents=True.
    """
    from modules.constants import ADMIN_ECOSYSTEM_ID, is_admin_ecosystem
    from modules.models import Agent
    from sqlalchemy.orm.attributes import flag_modified

    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Only superusers can push models to all agents")

    if not is_admin_ecosystem(ecosystem_id=ecosystem_id):
        raise HTTPException(
            status_code=403,
            detail=f"This action can only be performed from the admin ecosystem (ID: {ADMIN_ECOSYSTEM_ID})",
        )

    # Only text_generation is supported for now (matches existing endpoint behavior).
    if request.capability != "text_generation":
        raise HTTPException(
            status_code=400,
            detail=f"Only 'text_generation' capability is supported for push. Got: {request.capability}",
        )

    try:
        platform_agents_count = db.query(Agent).filter(Agent.is_platform_agent == True).count()

        query = db.query(Agent)
        if not request.include_platform_agents:
            query = query.filter(Agent.is_platform_agent == False)

        agents = query.all()

        updated: List[str] = []
        skipped: List[str] = []

        for agent in agents:
            has_custom_model = bool(agent.provider and agent.model)
            if has_custom_model and not request.overwrite_existing:
                skipped.append(agent.name)
                continue

            agent.provider = request.provider
            agent.model = request.model
            flag_modified(agent, "provider")
            flag_modified(agent, "model")
            updated.append(agent.name)

        db.commit()

        message_parts = [f"Updated {len(updated)} agents with {request.provider}:{request.model}"]
        if not request.include_platform_agents and platform_agents_count > 0:
            message_parts.append(f"({platform_agents_count} system agents excluded)")
        if len(skipped) > 0:
            message_parts.append(f"({len(skipped)} agents with custom models skipped)")

        return PushModelToAgentsResponse(
            success=True,
            updated_count=len(updated),
            skipped_count=len(skipped),
            platform_agents_count=platform_agents_count if not request.include_platform_agents else 0,
            agents_updated=updated,
            agents_skipped=skipped,
            message=" ".join(message_parts),
        )
    except Exception as e:
        db.rollback()
        logger.error("Failed to push model to all agents: %s", e)
        raise HTTPException(status_code=500, detail="Failed to push model to all agents")


class PushModelToAllEcosystemsRequest(BaseModel):
    """Request to push a model configuration to all ecosystems."""
    capability: str = "text_generation"
    provider: str
    model: str


class PushModelToAllEcosystemsResponse(BaseModel):
    """Response from pushing model to all ecosystems."""
    success: bool
    updated_count: int
    ecosystems_updated: List[str]
    message: str


@router.post("/push-model-to-all-ecosystems", response_model=PushModelToAllEcosystemsResponse)
@performance_logger("push_model_to_all_ecosystems")
def push_model_to_all_ecosystems(
    request: PushModelToAllEcosystemsRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """
    Push a model configuration to all ecosystems (superuser only, from admin ecosystem).
    Updates the ecosystem's default model for the specified capability.
    """
    from sqlalchemy.orm.attributes import flag_modified
    from modules.constants import ADMIN_ECOSYSTEM_ID, is_admin_ecosystem
    
    # Only superusers in admin ecosystem can push to all ecosystems
    if not user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="Only superusers can push models to all ecosystems"
        )
    
    if not is_admin_ecosystem(ecosystem_id=ecosystem_id):
        raise HTTPException(
            status_code=403,
            detail=f"This action can only be performed from the admin ecosystem (ID: {ADMIN_ECOSYSTEM_ID})"
        )


class PushModelToPlatformEcosystemsRequest(BaseModel):
    """Request to push a model configuration to system ecosystems only."""
    capability: str = "text_generation"
    provider: str
    model: str


class PushModelToPlatformEcosystemsResponse(BaseModel):
    success: bool
    updated_count: int
    ecosystems_updated: List[str]
    message: str


@router.post("/push-model-to-platform-ecosystems", response_model=PushModelToPlatformEcosystemsResponse)
@performance_logger("push_model_to_platform_ecosystems")
def push_model_to_platform_ecosystems(
    request: PushModelToPlatformEcosystemsRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Push a model configuration to all platform ecosystems only (ecosystems.is_platform == True).

    Permissions:
    - Only superusers
    - Must be invoked from ecosystem 1 (admin ecosystem)
    """
    from sqlalchemy.orm.attributes import flag_modified
    from modules.constants import ADMIN_ECOSYSTEM_ID, is_admin_ecosystem

    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Only superusers can push models to system ecosystems")
    if not is_admin_ecosystem(ecosystem_id=ecosystem_id):
        raise HTTPException(
            status_code=403,
            detail=f"This action can only be performed from the admin ecosystem (ID: {ADMIN_ECOSYSTEM_ID})",
        )

    capability_to_key = {
        "text_generation": "text_generation",
        "embedding": "embedding",
        "image_generation": "image_generation",
        "image_analysis": "image_analysis",
        "audio_generation": "audio_generation",
        "audio_transcription": "audio_transcription",
        "video_generation": "video_generation",
        "avatar_video_generation": "avatar_video_generation",
        "video_analysis": "video_analysis",
        "reasoning": "reasoning",
        "code_generation": "code_generation",
        "multimodal": "multimodal",
    }
    if request.capability not in capability_to_key:
        raise HTTPException(status_code=400, detail=f"Unknown capability: {request.capability}")

    try:
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_platform == True).all()  # noqa: E712
        updated: List[str] = []
        model_value = f"{request.provider}:{request.model}"

        for ecosystem in ecosystems:
            if ecosystem.settings is None:
                ecosystem.settings = {}
            if "capability_models" not in ecosystem.settings:
                ecosystem.settings["capability_models"] = {}
            if "model_config" not in ecosystem.settings:
                ecosystem.settings["model_config"] = {}

            ecosystem.settings["capability_models"][request.capability] = model_value
            ecosystem.settings["model_config"][request.capability] = {"provider": request.provider, "model": request.model}
            flag_modified(ecosystem, "settings")
            updated.append(ecosystem.name)

        db.commit()
        for ecosystem in ecosystems:
            try:
                _invalidate_provider_cache(ecosystem_id=ecosystem.id)
            except Exception:
                pass

        return PushModelToPlatformEcosystemsResponse(
            success=True,
            updated_count=len(updated),
            ecosystems_updated=updated,
            message=f"Updated {request.capability} model to {model_value} in {len(updated)} system ecosystems",
        )
    except Exception as e:
        db.rollback()
        logger.error("Failed to push model to system ecosystems: %s", e)
        raise HTTPException(status_code=500, detail="Failed to push model to system ecosystems")


@router.post("/push-model-to-platform-agents", response_model=PushModelToAgentsResponse)
@performance_logger("push_model_to_platform_agents")
def push_model_to_platform_agents(
    request: PushModelToAgentsRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Push a model configuration to system agents across all ecosystems (Agent.is_platform_agent == True).

    Permissions:
    - Only superusers
    - Must be invoked from ecosystem 1 (admin ecosystem)
    """
    from modules.constants import ADMIN_ECOSYSTEM_ID, is_admin_ecosystem
    from modules.models import Agent
    from sqlalchemy.orm.attributes import flag_modified

    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Only superusers can push models to system agents")
    if not is_admin_ecosystem(ecosystem_id=ecosystem_id):
        raise HTTPException(
            status_code=403,
            detail=f"This action can only be performed from the admin ecosystem (ID: {ADMIN_ECOSYSTEM_ID})",
        )

    if request.capability != "text_generation":
        raise HTTPException(
            status_code=400,
            detail=f"Only 'text_generation' capability is supported for push. Got: {request.capability}",
        )

    try:
        agents = db.query(Agent).filter(Agent.is_platform_agent == True).all()  # noqa: E712
        updated: List[str] = []
        skipped: List[str] = []

        for agent in agents:
            has_custom_model = bool(agent.provider and agent.model)
            if has_custom_model and not request.overwrite_existing:
                skipped.append(agent.name)
                continue

            agent.provider = request.provider
            agent.model = request.model
            flag_modified(agent, "provider")
            flag_modified(agent, "model")
            updated.append(agent.name)

        db.commit()

        msg = f"Updated {len(updated)} system agents with {request.provider}:{request.model}"
        if skipped:
            msg += f" ({len(skipped)} system agents with custom models skipped)"

        return PushModelToAgentsResponse(
            success=True,
            updated_count=len(updated),
            skipped_count=len(skipped),
            platform_agents_count=0,
            agents_updated=updated,
            agents_skipped=skipped,
            message=msg,
        )
    except Exception as e:
        db.rollback()
        logger.error("Failed to push model to system agents: %s", e)
        raise HTTPException(status_code=500, detail="Failed to push model to system agents")
    
    # Map capability to settings key
    capability_to_key = {
        "text_generation": "text_generation",
        "embedding": "embedding",
        "image_generation": "image_generation",
        "image_analysis": "image_analysis",
        "audio_generation": "audio_generation",
        "audio_transcription": "audio_transcription",
        "video_generation": "video_generation",
        "avatar_video_generation": "avatar_video_generation",
        "video_analysis": "video_analysis",
        "reasoning": "reasoning",
        "code_generation": "code_generation",
        "multimodal": "multimodal",
    }
    
    if request.capability not in capability_to_key:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown capability: {request.capability}"
        )
    
    try:
        # Get all ecosystems
        ecosystems = db.query(Ecosystem).all()
        
        updated = []
        model_value = f"{request.provider}:{request.model}"
        
        for ecosystem in ecosystems:
            # Update ecosystem settings
            if ecosystem.settings is None:
                ecosystem.settings = {}
            
            if "capability_models" not in ecosystem.settings:
                ecosystem.settings["capability_models"] = {}
            
            # Also update model_config for consistency
            if "model_config" not in ecosystem.settings:
                ecosystem.settings["model_config"] = {}
            
            ecosystem.settings["capability_models"][request.capability] = model_value
            ecosystem.settings["model_config"][request.capability] = {
                "provider": request.provider,
                "model": request.model
            }
            
            flag_modified(ecosystem, 'settings')
            updated.append(ecosystem.name)
        
        db.commit()
        
        # Invalidate caches for all ecosystems
        for ecosystem in ecosystems:
            try:
                _invalidate_provider_cache(ecosystem_id=ecosystem.id)
            except:
                pass
        
        return PushModelToAllEcosystemsResponse(
            success=True,
            updated_count=len(updated),
            ecosystems_updated=updated,
            message=f"Updated {request.capability} model to {model_value} in {len(updated)} ecosystems"
        )
        
    except Exception as e:
        db.rollback()
        logger.error(f"Failed to push model to all ecosystems: {e}")
        raise HTTPException(status_code=500, detail="Failed to push model to all ecosystems")


@router.get("/capabilities/{capability}/providers/{provider_name}/models")
@performance_logger("get_capability_provider_models")
def get_capability_provider_models(
    capability: str,
    provider_name: str,
    sort_by: Optional[str] = Query(None, description="Sort models by: name, cost_asc, cost_desc, context_desc"),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Get models for a specific provider that support a given capability.

    Args:
        capability: The capability to filter models by (e.g., text_generation, embedding)
        provider_name: The provider name (e.g., openrouter, ollama)
        sort_by: Optional sort order - name, cost_asc, cost_desc, context_desc

    LOGICAL SECTIONS (525 lines):
    1. Authorization & Configuration (lines ~3056-3072)
    2. Fast Path - Catalog Snapshot (lines ~3075-3223) - for LLM providers
    3. Fallback Path - Live Provider Listing (lines ~3225-3296)
    4. Capability Filtering (lines ~3298-3408)
    5. Embedding Fallback Logic (lines ~3411-3461)
    6. Model Enrichment from Database (lines ~3463-3519)
    7. Sorting & Response (lines ~3521-3566)
    """
    # =================================================================
    # SECTION 1: AUTHORIZATION & CONFIGURATION
    # =================================================================
    logger = logging.getLogger("api.settings.get_capability_provider_models")
    logger.info(
        "CAPABILITY_MODELS: start capability=%s provider=%s ecosystem_id=%s user_id=%s",
        capability,
        provider_name,
        ecosystem_id,
        user.id,
    )
    
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    try:
        # NOTE: this import must be unconditional. If it's only imported in a conditional
        # branch (e.g., capability != "embedding"), Python will treat SessionLocal as a
        # local variable and raise UnboundLocalError when the other branch runs.
        from modules.database import SessionLocal

        # =============================================================
        # SECTION 2: FAST PATH - CATALOG SNAPSHOT (for LLM providers)
        # Uses persisted snapshot+catalog view for wide coverage
        # =============================================================
        # Fast path: for LLM providers, use the persisted snapshot+catalog view as the
        # base list (wide coverage) and keep the response format the selector already expects.
        #
        # For capability=embedding we do NOT use this path because ProviderModel currently does
        # not have an embedding capability flag (and many embedding providers are non-LiteLLM).
        if capability != "embedding":
            try:
                from modules.cascading_config import CascadingConfigManager
                from modules.services.model_discovery_service import get_model_discovery_service
                from modules.models import ProviderModel

                cfg_mgr = CascadingConfigManager()
                provider_cfg = cfg_mgr.get_provider_config(ecosystem_id, provider_name) or {}
                provider_type = (provider_cfg.get("provider_type") or "").lower()

                # Only use this fast path for LLM-like providers. Otherwise fall back to the existing
                # provider client logic below.
                if provider_type in ("", "llm", "chat", "text"):
                    db2 = SessionLocal()
                    try:
                        discovery = get_model_discovery_service(db2)
                        discovered = discovery.list_models_for_provider(
                            ecosystem_id=ecosystem_id,
                            provider=provider_name,
                            include_unavailable=False,
                            limit=1000,
                        )

                        model_names = [m.get("name") for m in discovered if m.get("name")]
                        catalog_rows = []
                        if model_names:
                            catalog_rows = (
                                db2.query(ProviderModel)
                                .filter(
                                    ProviderModel.provider == provider_name,
                                    ProviderModel.model_name.in_(model_names),
                                )
                                .all()
                            )
                        catalog_by_name = {r.model_name: r for r in catalog_rows}

                        def _supports_cap(model_dict: Dict[str, Any], cap: str) -> bool:
                            row = catalog_by_name.get(model_dict.get("name", ""))
                            if cap in ("function_calling", "tool_calling", "tools"):
                                if row is not None:
                                    return bool(row.supports_function_calling)
                                return "function_calling" in (model_dict.get("capabilities") or [])
                            if cap in ("vision", "image_analysis", "multimodal"):
                                if row is not None:
                                    return bool(row.supports_vision)
                                return "vision" in (model_dict.get("capabilities") or [])
                            if cap in ("image_generation", "text_to_image"):
                                if row is not None:
                                    return bool(row.supports_image_generation)
                                return "image_generation" in (model_dict.get("capabilities") or [])
                            if cap in ("audio_generation", "tts", "audio_output"):
                                if row is not None:
                                    return bool(row.supports_audio_output)
                                return "audio_output" in (model_dict.get("capabilities") or [])
                            if cap in ("audio_transcription", "stt", "audio_input"):
                                if row is not None:
                                    return bool(row.supports_audio_input)
                                return "audio_input" in (model_dict.get("capabilities") or [])
                            if cap in ("video_generation", "video_output"):
                                if row is not None:
                                    return bool(row.supports_video_output)
                                return "video_output" in (model_dict.get("capabilities") or [])
                            if cap in ("video_analysis", "video_input"):
                                if row is not None:
                                    return bool(row.supports_video_input)
                                return "video_input" in (model_dict.get("capabilities") or [])
                            return True

                        # Filter by capability using normalized flags when available
                        filtered = []
                        for m in discovered:
                            if not _supports_cap(m, capability):
                                continue

                            row = catalog_by_name.get(m.get("name", ""))
                            caps = m.get("capabilities") or []
                            out = {
                                "name": m.get("name"),
                                "display_name": m.get("display_name") or m.get("name"),
                                "provider": provider_name,
                                "capabilities": caps,
                                "pricing": m.get("pricing"),
                                "context_length": m.get("context_window"),
                                "supports_function_calling": ("function_calling" in caps),
                                "supports_vision": ("vision" in caps),
                                "supports_streaming": ("streaming" in caps),
                                "is_deprecated": bool(getattr(row, "is_deprecated", False)) if row is not None else False,
                                "is_beta": bool(getattr(row, "is_beta", False)) if row is not None else False,
                                "avg_latency_ms": getattr(row, "avg_latency_ms", None) if row is not None else None,
                                "underlying_vendor": getattr(row, "model_family", None) if row is not None else None,
                                "model_size": None,
                            }

                            # Prefer catalog-derived capability flags when present
                            if row is not None:
                                out["supports_function_calling"] = bool(row.supports_function_calling)
                                out["supports_vision"] = bool(row.supports_vision)
                                out["supports_streaming"] = bool(row.supports_streaming)
                                if row.context_window is not None:
                                    out["context_length"] = row.context_window
                                if row.input_price_per_1m_tokens is not None or row.output_price_per_1m_tokens is not None:
                                    out["pricing"] = {
                                        "input_per_1m": float(row.input_price_per_1m_tokens) if row.input_price_per_1m_tokens else None,
                                        "output_per_1m": float(row.output_price_per_1m_tokens) if row.output_price_per_1m_tokens else None,
                                        "currency": row.currency or "USD",
                                    }

                            filtered.append(out)

                        # Apply sorting (same semantics as existing endpoint)
                        if sort_by:
                            def get_sort_key(model):
                                if sort_by == "name":
                                    return (model.get("display_name") or model.get("name") or "").lower()
                                if sort_by == "cost_asc":
                                    pricing = model.get("pricing", {}) or {}
                                    cost = pricing.get("input_per_1m")
                                    return (0 if cost is not None else 1, cost or float("inf"))
                                if sort_by == "cost_desc":
                                    pricing = model.get("pricing", {}) or {}
                                    cost = pricing.get("input_per_1m")
                                    return (0 if cost is not None else 1, -(cost or 0))
                                if sort_by == "context_desc":
                                    ctx = model.get("context_length")
                                    return (0 if ctx is not None else 1, -(ctx or 0))
                                return model.get("name", "")

                            try:
                                filtered.sort(key=get_sort_key)
                            except Exception as sort_error:
                                logger.warning("CAPABILITY_MODELS: sort failed: %s", str(sort_error))

                        return {
                            "capability": capability,
                            "provider": provider_name,
                            "models": filtered,
                            "count": len(filtered),
                            "sort_by": sort_by,
                            "source": "catalog_snapshot_overlay",
                        }
                    finally:
                        db2.close()
            except Exception as discovery_error:
                logger.warning("CAPABILITY_MODELS: snapshot+catalog path unavailable: %s", str(discovery_error))

        # =============================================================
        # SECTION 3: FALLBACK PATH - LIVE PROVIDER LISTING
        # Uses live API call to provider when snapshot unavailable
        # =============================================================
        # Fallback path: use live provider listing + enrichment (keeps current behavior)
        from modules.providers.factory import get_llm_client
        from modules.cascading_config import CascadingConfigManager
        
        # Get provider configuration from database
        logger.info("CAPABILITY_MODELS: Getting provider configuration for %s...", provider_name)
        config_manager = CascadingConfigManager()
        provider_config = config_manager.get_provider_config(ecosystem_id, provider_name)
        logger.info("CAPABILITY_MODELS: Provider config retrieved for %s", provider_name)
        
        # Create a config dict that matches what get_llm_client expects
        cfg = {
            "providers": {
                provider_name: {
                    "client_class": provider_config.get("client_class"),
                    "chat_model": provider_config.get("default_chat_model"),
                    "embedding_model": provider_config.get("default_embedding_model"),
                    "reasoning_model": provider_config.get("default_reasoning_model")
                }
            },
            "providers_config": {
                provider_name: {
                    "enabled": provider_config.get("is_enabled", True),
                    "endpoint": provider_config.get("config_data", {}).get("base_url"),
                    "custom_config": provider_config.get("config_data", {})
                }
            }
        }
        logger.info("CAPABILITY_MODELS: Creating LLM client for %s", provider_name)
        try:
            # IMPORTANT:
            # This endpoint is used for UI model pickers and must list models using the
            # ecosystem-scoped credentials/endpoints. The LiteLLM unified provider's
            # list_models() currently uses system-ecosystem discovery, which can produce
            # empty results for capabilities like embeddings even when credentials exist.
            #
            # For model enumeration, prefer the original provider implementation.
            client = get_llm_client(provider_name, cfg, ecosystem_id, agent_id=None, use_litellm=False)
            logger.info("CAPABILITY_MODELS: LLM client created successfully: %s", str(type(client)))
        except Exception as client_error:
            logger.error("CAPABILITY_MODELS: Failed to create LLM client: %s", str(client_error))
            import traceback
            logger.error("CAPABILITY_MODELS: Client creation traceback: %s", traceback.format_exc())
            raise
        
        if not hasattr(client, 'list_models'):
            logger.debug(f" Client {type(client)} does not have list_models method")
            return {
                "capability": capability,
                "provider": provider_name,
                "models": [],
                "count": 0,
                "error": f"Provider {provider_name} does not support model listing"
            }
        
        logger.info("CAPABILITY_MODELS: Calling client.list_models()...")
        try:
            all_models = client.list_models()
            logger.info("CAPABILITY_MODELS: list_models returned %s models", (len(all_models) if all_models else 0))
            if all_models:
                logger.debug("CAPABILITY_MODELS: sample model structure: %s", all_models[0] if len(all_models) > 0 else "None")
        except Exception as list_models_error:
            logger.error("CAPABILITY_MODELS: list_models failed: %s", str(list_models_error))
            import traceback
            logger.error("CAPABILITY_MODELS: list_models traceback: %s", traceback.format_exc())
            return {
                "capability": capability,
                "provider": provider_name,
                "models": [],
                "count": 0,
                "error": f"list_models failed: {str(list_models_error)}"
            }

        # =============================================================
        # SECTION 4: CAPABILITY FILTERING
        # Map capabilities to model capabilities with provider-agnostic logic
        # =============================================================
        # Filter models by capability
        logger.debug(f" Filtering models for capability: {capability}")
        capability_models = []
        # Normalize capability values across providers (list vs dict vs string)
        def _coerce_cap_list(val: Any) -> List[str]:
            if isinstance(val, list):
                return [str(x) for x in val if isinstance(x, (str, int, float))]
            if isinstance(val, dict):
                # Treat truthy keys as enabled capabilities
                out: List[str] = []
                for k, v in val.items():
                    if not k:
                        continue
                    if isinstance(v, bool) and v:
                        out.append(str(k))
                    elif isinstance(v, (int, float)) and v != 0:
                        out.append(str(k))
                    elif isinstance(v, str) and v.strip() and v.strip().lower() not in ("false", "0", "no", "off", "placeholder"):
                        out.append(str(k))
                return out
            if isinstance(val, str) and val.strip():
                return [val.strip()]
            return []

        def _looks_like_embedding_model_name(model_name: str) -> bool:
            n = (model_name or "").lower()
            # Provider-agnostic heuristics (avoid hardcoding specific vendors/models)
            # Keep this conservative: match common embedding naming conventions across ecosystems.
            markers = [
                "embedding",
                "embed",
                "text-embedding",
                "sentence-transform",
                "sentence_similarity",
                "sentence-similarity",
                "e5",
                "bge",
                "gte",
                "nomic",
                "jina",
                "voyage",
            ]
            return any(m in n for m in markers)

        for model in all_models:
            model_capabilities = _coerce_cap_list(model.get("capabilities", []))
            
            # Map capability names to model capabilities
            capability_mapping = {
                "text_generation": ["text-generation", "chat-completion", "text_generation", "chat", "generateContent"],
                "chat": ["chat", "chat-completion", "text-generation", "generateContent"],
                "embedding": ["embeddings", "embedding", "sentence-similarity", "countTokens"],
                "image_generation": ["image-generation", "text-to-image", "image_generation"],
                "image_analysis": ["vision", "image-analysis", "image-understanding"],
                "audio_generation": ["text-to-speech", "tts", "audio-generation", "text_to_speech", "audio_generation"],
                "audio_transcription": ["speech-to-text", "stt", "audio-transcription", "speech_to_text", "audio_transcription"],
                "video_generation": ["video-generation", "text-to-video"],
                "video_analysis": ["video-analysis", "video-understanding"],
                "code_generation": ["code-generation", "text-generation", "generateContent"],
                "reasoning": ["reasoning", "logic", "problem-solving", "generateContent"],
                "function_calling": ["function-calling", "tools", "functions"],
                "multimodal": ["multimodal", "vision", "image-generation", "image-analysis", "text_to_speech", "speech_to_text"]
            }
            
            # Check if model supports the requested capability
            supported_capabilities = capability_mapping.get(capability, [])
            
            # Check if model supports the requested capability
            matches = []
            for cap in supported_capabilities:
                for model_cap in model_capabilities:
                    if cap == model_cap:
                        matches.append(f"{cap} == {model_cap}")
                        break
            
            if matches:
                capability_models.append(model)
                logger.debug(f"Model {model.get('name', 'Unknown')} supports capability {capability} via direct match")
            else:
                # Additional check: if capability is text-based and model has generateContent, consider it supported
                if capability in ["text_generation", "reasoning", "chat"] and "generateContent" in model_capabilities:
                    capability_models.append(model)
                    logger.debug(f"Model {model.get('name', 'Unknown')} supports capability {capability} via generateContent")
                # Additional check: if capability is embedding and model has countTokens, consider it supported
                elif capability == "embedding" and "countTokens" in model_capabilities:
                    capability_models.append(model)
                    logger.debug(f"Model {model.get('name', 'Unknown')} supports capability {capability} via countTokens")
                # Additional check: if capability is image_generation, look for specific model patterns
                elif capability == "image_generation":
                    model_name = model.get('name', '').lower()
                    provider_name_lower = provider_name.lower()
                    
                    # OpenAI DALL-E models explicitly support image generation
                    if provider_name_lower == "openai" and 'dall-e' in model_name:
                        capability_models.append(model)
                        logger.debug(f"Model {model.get('name', 'Unknown')} supports capability {capability} via DALL-E model")
                    # OpenRouter models with specific image generation model names
                    elif provider_name_lower == "openrouter" and any(term in model_name for term in ['dall-e', 'midjourney', 'stable-diffusion', 'imagen']):
                        capability_models.append(model)
                        logger.debug(f"Model {model.get('name', 'Unknown')} supports capability {capability} via image generation model")

                # Final fallback: embedding capability is notorious for inconsistent labeling.
                # If capability=embedding and provider did not explicitly label capabilities,
                # use conservative name heuristics.
                elif capability == "embedding" and _looks_like_embedding_model_name(model.get("name", "")):
                    capability_models.append(model)
                    logger.debug(
                        "Model %s treated as embedding-capable via name heuristic",
                        model.get("name", "Unknown"),
                    )
        
        logger.debug(f" Found {len(capability_models)} models supporting capability {capability}")

        # =============================================================
        # SECTION 5: EMBEDDING FALLBACK LOGIC
        # Ensure embedding models are available even with sparse provider data
        # =============================================================
        # If embedding models are still empty, include the configured default embedding model
        # so the UI is never “provider present but no models” (common when providers can't enumerate
        # or when API keys are missing for live discovery).
        if capability == "embedding" and not capability_models:
            try:
                default_emb: Optional[str] = None

                # Prefer the ecosystem-scoped provider config if it includes defaults.
                if isinstance(provider_config, dict):
                    default_emb = (
                        provider_config.get("default_embedding_model")
                        or provider_config.get("embedding_model")
                        or provider_config.get("provider_defaults", {}).get("default_embedding_model")  # defensive
                    )

                # Fallback to registry/system defaults (imports/system/provider_configs.yaml),
                # since ecosystem-scoped configs may omit default_* fields.
                if not default_emb:
                    try:
                        from modules.providers.registry import provider_registry

                        reg = provider_registry.get_provider_config(provider_name, ecosystem_id)
                        if isinstance(reg, dict):
                            default_emb = reg.get("default_embedding_model")
                    except Exception:
                        default_emb = default_emb

                if isinstance(default_emb, str) and default_emb and default_emb != "placeholder":
                    capability_models.append(
                        {
                            "name": default_emb,
                            "display_name": default_emb,
                            "capabilities": ["embeddings"],
                            "provider": provider_name,
                            "metadata": {"source": "provider_default_fallback"},
                        }
                    )
                    logger.info(
                        "CAPABILITY_MODELS: embedding fallback added default_embedding_model=%s for provider=%s",
                        default_emb,
                        provider_name,
                    )
            except Exception as _e:
                pass
        
        # Debug: Show the actual models being returned
        if capability_models:
            logger.debug(f" First model structure: {capability_models[0]}")
            logger.debug(f" Model names: {[m.get('name', 'Unknown') for m in capability_models[:5]]}")
        else:
            logger.debug(f" No models found for capability {capability}")

        # =============================================================
        # SECTION 6: MODEL ENRICHMENT FROM DATABASE
        # Add pricing, capabilities, and status from ProviderModel catalog
        # =============================================================
        # Enrich models with ProviderModel database data (pricing, capabilities, etc.)
        from modules.providers.model_metadata import get_model_by_provider_and_name
        db = SessionLocal()
        try:
            for model in capability_models:
                model_name = model.get('name', '')
                
                # Skip if pricing already present from provider API (e.g., OpenRouter)
                if model.get('pricing'):
                    # Normalize OpenRouter pricing format to our standard format
                    pricing = model['pricing']
                    if isinstance(pricing, dict) and 'prompt' in pricing:
                        # OpenRouter format: pricing.prompt/completion are per-token strings
                        try:
                            prompt_cost = float(pricing.get('prompt', 0))
                            completion_cost = float(pricing.get('completion', 0))
                            model['pricing'] = {
                                'input_per_1m': prompt_cost * 1_000_000 if prompt_cost else None,
                                'output_per_1m': completion_cost * 1_000_000 if completion_cost else None,
                                'currency': 'USD'
                            }
                        except (ValueError, TypeError):
                            pass
                    continue
                
                # Try to enrich from ProviderModel database
                db_model = get_model_by_provider_and_name(db, provider_name, model_name)
                if db_model:
                    # Add pricing if available
                    if db_model.input_price_per_1m_tokens or db_model.output_price_per_1m_tokens:
                        model['pricing'] = {
                            'input_per_1m': float(db_model.input_price_per_1m_tokens) if db_model.input_price_per_1m_tokens else None,
                            'output_per_1m': float(db_model.output_price_per_1m_tokens) if db_model.output_price_per_1m_tokens else None,
                            'currency': db_model.currency or 'USD'
                        }
                    
                    # Add context window if not already present
                    if not model.get('context_length') and db_model.context_window:
                        model['context_length'] = db_model.context_window
                    
                    # Add capability flags
                    if db_model.supports_function_calling is not None:
                        model['supports_function_calling'] = db_model.supports_function_calling
                    if db_model.supports_vision is not None:
                        model['supports_vision'] = db_model.supports_vision
                    
                    # Add status flags
                    model['is_deprecated'] = db_model.is_deprecated or False
                    model['is_beta'] = db_model.is_beta or False
                    
                    # Add performance metrics if available
                    if db_model.avg_latency_ms:
                        model['avg_latency_ms'] = db_model.avg_latency_ms
        except Exception as enrich_error:
            logger.warning(f"Failed to enrich models from database: {enrich_error}")
        finally:
            db.close()

        # =============================================================
        # SECTION 7: SORTING & RESPONSE
        # Apply requested sort order and build final response
        # =============================================================
        # Apply sorting if requested
        if sort_by:
            def get_sort_key(model):
                if sort_by == 'name':
                    return (model.get('display_name') or model.get('name') or '').lower()
                elif sort_by == 'cost_asc':
                    # Sort by input cost ascending, None values go to end
                    pricing = model.get('pricing', {}) or {}
                    cost = pricing.get('input_per_1m')
                    return (0 if cost is not None else 1, cost or float('inf'))
                elif sort_by == 'cost_desc':
                    # Sort by input cost descending, None values go to end
                    pricing = model.get('pricing', {}) or {}
                    cost = pricing.get('input_per_1m')
                    return (0 if cost is not None else 1, -(cost or 0))
                elif sort_by == 'context_desc':
                    # Sort by context window descending, None values go to end
                    ctx = model.get('context_length')
                    return (0 if ctx is not None else 1, -(ctx or 0))
                return model.get('name', '')
            
            try:
                capability_models.sort(key=get_sort_key)
            except Exception as sort_error:
                logger.warning(f"Failed to sort models: {sort_error}")
        
        return {
            "capability": capability,
            "provider": provider_name,
            "models": capability_models,
            "count": len(capability_models),
            "sort_by": sort_by
        }
        
    except Exception as e:
        logger.error(f"Error getting models for capability {capability} and provider {provider_name}: {e}")
        # Show full traceback for debugging
        import traceback
        logger.error(f" Full traceback: {traceback.format_exc()}")
        return {
            "capability": capability,
            "provider": provider_name,
            "models": [],
            "count": 0,
            "error": str(e)
        }


@router.get("/default-models")
@performance_logger("get_default_models")
def get_default_models(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Get current default models for all capabilities."""
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    try:
        # Use CascadingConfigManager so non-admin ecosystems correctly show inherited admin defaults.
        # We still use a fresh session to avoid session isolation issues.
        db = SessionLocal()
        try:
            from modules.cascading_config import CascadingConfigManager
            from modules.models import Ecosystem

            logger.debug(" get_default_models - Looking for ecosystem_id: %s", ecosystem_id)
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
            logger.debug(" get_default_models - Found ecosystem: %s - %s", ecosystem.id, ecosystem.name)

            cfg = CascadingConfigManager(db)
            capability_models = cfg.get_setting(ecosystem_id, "capability_models", {}) or {}
            default_models = cfg.get_setting(ecosystem_id, "default_models", {}) or {}

            logger.debug(" Cascaded capability_models: %s", capability_models)
            logger.debug(" Cascaded default_models: %s", default_models)
        finally:
            db.close()
        
        # If capability_models is empty, try to extract from default_models
        if not capability_models and default_models:
            # Convert legacy default_models format to capability format
            capability_models = {
                "text_generation": default_models.get("chat"),
                "embedding": default_models.get("embedding"),
                "reasoning": default_models.get("reasoning")
            }

        result = {
            "text_generation": capability_models.get("text_generation"),
            "embedding": capability_models.get("embedding"),
            "image_generation": capability_models.get("image_generation"),
            "image_analysis": capability_models.get("image_analysis"),
            "audio_generation": capability_models.get("audio_generation"),
            "audio_transcription": capability_models.get("audio_transcription"),
            "video_generation": capability_models.get("video_generation"),
            "video_analysis": capability_models.get("video_analysis"),
            "reasoning": capability_models.get("reasoning"),
            "code_generation": capability_models.get("code_generation"),
            "multimodal": capability_models.get("multimodal")
        }
        
        logger.debug(f" get_default_models - Final result being returned: {result}")
        logger.debug(f" get_default_models - text_generation value: {result.get('text_generation')}")
        
        return result
    except Exception as e:
        logger.error(f"Error getting default models: {e}")
        raise HTTPException(status_code=500, detail="Failed to get default models")


class DefaultModelsRequest(BaseModel):
    text_generation: str | None = None
    embedding: str | None = None
    image_generation: str | None = None
    image_analysis: str | None = None
    audio_generation: str | None = None
    audio_transcription: str | None = None
    video_generation: str | None = None
    video_analysis: str | None = None
    reasoning: str | None = None
    code_generation: str | None = None
    multimodal: str | None = None

    model_config = ConfigDict(from_attributes=True)


@router.post("/default-models")
@performance_logger("update_default_models")
def update_default_models(
    request: DefaultModelsRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Update default models for capabilities."""
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    try:
        logger.info(f"Received default models update request: {request.model_dump()}")
        
        # Use single database session to avoid transaction isolation issues
        db = SessionLocal()
        try:
            from modules.models import Ecosystem
            logger.debug(f" update_default_models - Looking for ecosystem_id: {ecosystem_id}")
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                raise HTTPException(status_code=404, detail="Ecosystem not found")
            
            logger.debug(f" update_default_models - Found ecosystem: {ecosystem.id} - {ecosystem.name}")
            
            # Get current capability models directly from ecosystem settings
            ecosystem_settings = ecosystem.settings or {}
            current_capability_models = ecosystem_settings.get("capability_models", {})
            logger.info(f"Loaded current capability models from database: {current_capability_models}")
            
            # Update capability models (normalize to provider-native model id only)
            # ALSO track which provider each capability should use
            updated_models = {}
            updated_providers = {}  # NEW: Track provider for each capability
            
            for capability, model in request.model_dump().items():
                if model:  # Only update if model is provided
                    try:
                        # Use ProviderDetector to detect the correct hosting provider
                        from modules.providers.provider_detector import ProviderDetector
                        from modules.services.model_name_parser import ModelNameParser
                        
                        # Detect hosting provider and normalize model
                        hosting_provider, normalized_model = ProviderDetector.detect_hosting_provider(
                            model,
                            ecosystem_settings,
                            capability
                        )
                        
                        if hosting_provider and normalized_model:
                            # Use detected hosting provider and normalized model
                            provider = hosting_provider
                            clean_model = normalized_model
                            
                            logger.info(
                                f"Detected hosting provider '{provider}' for {capability} model '{model}'. "
                                f"Normalized to: {clean_model}"
                            )
                        else:
                            # Fallback to simple parsing if detector fails
                            provider, clean_model = ModelNameParser.parse_provider_model(model)
                            
                            if not provider:
                                logger.warning(
                                    f"ProviderDetector failed and no provider extracted from '{model}' for {capability}"
                                )
                        
                        # Strip Google's 'models/' prefix if present
                        if isinstance(clean_model, str) and clean_model.startswith('models/'):
                            clean_model = clean_model[7:]
                        # Lstrip accidental leading slashes
                        if isinstance(clean_model, str):
                            clean_model = clean_model.lstrip('/')
                        
                        # Validate provider name
                        if provider and not ModelNameParser.validate_provider_name(provider):
                            logger.warning(f"Invalid provider name '{provider}' extracted from '{model}', treating as model-only")
                            provider = None
                            clean_model = model
                        
                        # Store the full provider:model string in capability_models for frontend parsing
                        # This ensures the frontend can correctly parse and display the provider
                        if provider:
                            # Store as "provider:model" format for frontend compatibility
                            full_model_string = f"{provider}:{clean_model}"
                            current_capability_models[capability] = full_model_string
                            updated_models[capability] = full_model_string
                            updated_providers[capability] = provider
                            logger.info(f"Updated {capability} to full string='{full_model_string}', provider={provider}, model={clean_model}")
                        else:
                            # No provider found, store just the model
                            current_capability_models[capability] = clean_model
                            updated_models[capability] = clean_model
                            logger.warning(f"No provider extracted from '{model}' for {capability}, model saved without provider")
                        
                    except Exception as norm_err:
                        logger.warning(f"Capability model normalization failed for {capability}: {norm_err}; storing raw value")
                        current_capability_models[capability] = model
                        updated_models[capability] = model
            
            logger.info(f"Updated models: {updated_models}")
            logger.info(f"Updated providers: {updated_providers}")  # NEW
            
            # Update ecosystem settings with new capability models
            # CRITICAL: Preserve existing settings to avoid overwriting provider_configs
            current_settings = ecosystem.settings or {}
            logger.debug(f" Before update - current_settings: {current_settings}")
            
            # Check if provider_configs exists and preserve it
            existing_provider_configs = current_settings.get("provider_configs")
            if existing_provider_configs:
                logger.debug(f" Preserving existing provider_configs with {len(existing_provider_configs)} providers")
            else:
                logger.debug(f" No existing provider_configs found in current_settings")
            
            # Update only the capability models, preserving everything else
            current_settings["capability_models"] = current_capability_models
            
            # NEW: Update default_providers to track which provider to use for each capability
            if "default_providers" not in current_settings:
                current_settings["default_providers"] = {}
            
            for capability, provider in updated_providers.items():
                current_settings["default_providers"][capability] = provider
                logger.info(f"Set default provider for {capability}: {provider}")
            
            # Also update the legacy default_models section to prevent conflicts
            if "default_models" not in current_settings:
                current_settings["default_models"] = {}
            
            # Map capability models to legacy default_models format
            if "text_generation" in updated_models:
                current_settings["default_models"]["chat"] = updated_models["text_generation"]
            if "embedding" in updated_models:
                current_settings["default_models"]["embedding"] = updated_models["embedding"]
            if "reasoning" in updated_models:
                current_settings["default_models"]["reasoning"] = updated_models["reasoning"]
            
            logger.debug(f" Updated legacy default_models: {current_settings['default_models']}")
            
            # CRITICAL: Only update the specific fields, don't overwrite the entire settings object
            # This preserves provider_configs and other important settings
            ecosystem.settings = current_settings
            
            # CRITICAL FIX: SQLAlchemy doesn't detect in-place JSON modifications
            # Must explicitly flag the column as modified
            from sqlalchemy.orm.attributes import flag_modified
            flag_modified(ecosystem, "settings")
            
            logger.debug(f" After update - ecosystem.settings: {ecosystem.settings}")
            
            # Also update specific embedding model field if it was changed
            if "embedding" in updated_models:
                # Ecosystem.default_embedding_model column was removed; embedding defaults live in ecosystems.settings.model_config.embedding
                # and are resolved via CascadingConfigManager.get_vector_setting(..., "default_embedding_model", ...)
                pass
            
            # Commit the transaction with explicit flush to ensure data is persisted
            db.flush()  # Ensure all changes are written to database
            db.commit()
            logger.info(f"Updated ecosystem {ecosystem_id} default models in database")
            
            # Force a database refresh to get the latest data
            db.refresh(ecosystem)
            logger.debug(f" After commit and refresh - ecosystem.settings: {ecosystem.settings}")
            
            # Use a completely fresh database session to verify persistence
            verification_db = SessionLocal()
            try:
                verification_ecosystem = verification_db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
                if verification_ecosystem:
                    logger.debug(f" Fresh session verification - ecosystem.settings: {verification_ecosystem.settings}")
                    capability_models_check = verification_ecosystem.settings.get("capability_models", {}) if verification_ecosystem.settings else {}
                    logger.debug(f" Fresh session - capability_models: {capability_models_check}")
                    
                    # Additional verification: Check if the specific text_generation value is correct
                    text_gen_value = capability_models_check.get("text_generation")
                    logger.debug(f" Fresh session - text_generation value: {text_gen_value}")
                    
                    # If the value is still wrong, try to fix it directly
                    if text_gen_value != updated_models.get("text_generation"):
                        logger.error(f"ERROR: Fresh session verification failed! Expected: {updated_models.get('text_generation')}, Got: {text_gen_value}")
                        
                        # Attempt to fix the data directly in the fresh session
                        logger.info(f"ATTEMPTING DIRECT FIX: Setting text_generation to {updated_models.get('text_generation')}")
                        verification_ecosystem.settings["capability_models"]["text_generation"] = updated_models.get("text_generation")
                        
                        # Must flag as modified for SQLAlchemy to detect the change
                        from sqlalchemy.orm.attributes import flag_modified
                        flag_modified(verification_ecosystem, "settings")
                        
                        verification_db.commit()
                        logger.info(f"DIRECT FIX: Committed fix in fresh session")
                    else:
                        logger.info(f"SUCCESS: Fresh session verification passed! text_generation = {text_gen_value}")
            finally:
                verification_db.close()
        finally:
            db.close()
        
        logger.info("Settings saved successfully")
        
        # Invalidate any cached default models data to ensure fresh data on next request
        try:
            cache_manager.delete(f"default-models:ecosystem:{ecosystem_id}")
            logger.info(f"Invalidated cached default models for ecosystem {ecosystem_id}")
        except Exception as cache_error:
            logger.warning(f"Failed to invalidate default models cache: {cache_error}")
        
        return {"message": "Default models updated successfully", "updated_models": updated_models}
        
    except Exception as e:
        logger.error(f"Error updating default models: {e}")
        raise HTTPException(status_code=500, detail="Failed to update default models")


# Cache Management Endpoints
@router.get("/cache/stats")
@performance_logger("get_cache_stats")
def get_cache_stats(
    user: User = Depends(current_active_user)
):
    """Get Redis cache performance metrics."""
    try:
        stats = cache_manager.get_cache_stats()
        return stats
    except Exception as e:
        logger.error(f"Error getting cache stats: {e}")
        raise HTTPException(status_code=500, detail="Failed to get cache stats")


@router.post("/cache/clear/capabilities")
@performance_logger("clear_capability_cache")
def clear_capability_cache(
    provider: str = None,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Clear capability detection cache."""
    try:
        deleted_count = cache_manager.invalidate_capabilities(provider, ecosystem_id)
        return {
            "message": f"Cleared {deleted_count} capability cache entries",
            "deleted_count": deleted_count,
            "provider": provider,
            "ecosystem_id": ecosystem_id
        }
    except Exception as e:
        logger.error(f"Error clearing capability cache: {e}")
        raise HTTPException(status_code=500, detail="Failed to clear capability cache")


@router.post("/cache/clear/pricing")
@performance_logger("clear_pricing_cache")
def clear_pricing_cache(
    provider: str = None,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Clear provider pricing cache."""
    try:
        deleted_count = cache_manager.invalidate_pricing(provider, ecosystem_id)
        return {
            "message": f"Cleared {deleted_count} pricing cache entries",
            "deleted_count": deleted_count,
            "provider": provider,
            "ecosystem_id": ecosystem_id
        }
    except Exception as e:
        logger.error(f"Error clearing pricing cache: {e}")
        raise HTTPException(status_code=500, detail="Failed to clear pricing cache")


@router.get("/cache/health")
@performance_logger("get_cache_health")
def get_cache_health(
    user: User = Depends(current_active_user)
):
    """Check Redis cache health."""
    try:
        health = cache_manager.health_check()
        return health
    except Exception as e:
        logger.error(f"Error checking cache health: {e}")
        raise HTTPException(status_code=500, detail="Failed to check cache health")


@router.get("/cache/keys")
@performance_logger("get_cache_keys")
def get_cache_keys(
    pattern: str = "*",
    user: User = Depends(current_active_user)
):
    """Get cache keys matching pattern."""
    try:
        # Bounded listing to avoid huge responses / heavy scans.
        keys = cache_manager.get_cache_keys(pattern, limit=5000)
        return {
            "keys": keys,
            "count": len(keys),
            "pattern": pattern
        }
    except Exception as e:
        logger.error(f"Error getting cache keys: {e}")
        raise HTTPException(status_code=500, detail="Failed to get cache keys")


@router.get("/cache/debug")
@performance_logger("get_cache_debug")
def get_cache_debug(
    user: User = Depends(current_active_user),
):
    """
    Cache debug summary (bounded scans).

    Superuser-only: returns namespace key counts and warm markers with TTLs.
    """
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser privileges required")

    if cache_manager.redis_client is None:
        return {
            "status": "unavailable",
            "prefix": cache_manager.key_prefix,
            "message": "Redis connection not available",
        }

    # Namespace key counts (bounded)
    patterns = {
        "all_namespaced": f"{cache_manager.key_prefix}:*",
        "settings_providers": cache_manager.build_key("api", "providers", "v1", "*"),
        "settings_provider_full_config": cache_manager.build_key("api", "provider_full_config", "v1", "*"),
        "settings_models_snapshot": cache_manager.build_key("api", "models_snapshot", "v1", "*"),
        "tools_v1": cache_manager.build_key("tools", "v1", "*"),
        "analytics_v1": cache_manager.build_key("api", "analytics", "v1", "*"),
        "adp_v1": cache_manager.build_key("adp", "v1", "*"),
        "warm_markers": cache_manager.build_key("warm", "v1", "*"),
        # Legacy (for migration visibility)
        "legacy_tool_cache": "tool_cache:*",
        "legacy_providers": "providers:ecosystem:*",
        "legacy_provider_full_config": "provider_full_config:*",
        "legacy_models": "models:*",
    }

    counts = {name: cache_manager.count_keys(pat, limit=5000) for name, pat in patterns.items()}

    # Warm marker details (bounded)
    warm_keys = []
    try:
        pattern = cache_manager.build_key("warm", "v1", "*")
        for k in cache_manager.redis_client.scan_iter(match=pattern, count=200):
            ttl = None
            try:
                ttl = cache_manager.redis_client.ttl(k)
            except Exception:
                ttl = None
            warm_keys.append({"key": k, "ttl_seconds": ttl})
            if len(warm_keys) >= 200:
                break
    except Exception:
        warm_keys = []

    return {
        "status": "ok",
        "prefix": cache_manager.key_prefix,
        "counts": counts,
        "warm_markers": warm_keys,
    }


def _get_litellm_models(provider_name: str, ecosystem_id: int, db: Session) -> Dict[str, Any]:
    """Get models from LiteLLM for a provider."""
    try:
        from modules.providers.litellm_unified import LiteLLMUnifiedProvider
        from modules.cascading_config import CascadingConfigManager
        
        logger.info(f"🔍 LITELLM: Getting models for {provider_name} provider")
        
        # Get ecosystem configuration
        config_manager = CascadingConfigManager()
        cfg = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
        
        # Create LiteLLM unified provider
        client = LiteLLMUnifiedProvider(
            provider=provider_name,
            ecosystem_id=ecosystem_id,
            **cfg
        )
        
        # Get models
        models = client.list_models()
        
        if models:
            # Cache the models for future requests
            _cache_models(provider_name, models)
            
            return {
                "provider": provider_name,
                "models": models,
                "count": len(models),
                "cached": False,
                "source": "litellm"
            }
        else:
            return {
                "provider": provider_name,
                "models": [],
                "count": 0,
                "error": f"No models found for {provider_name}",
                "source": "litellm"
            }
            
    except Exception as e:
        logger.error(f"🔍 LITELLM: Error getting models for {provider_name}: {e}")
        return {
            "provider": provider_name,
            "models": [],
            "count": 0,
            "error": f"Failed to get models from LiteLLM: {str(e)}",
            "source": "litellm"
        }


@router.get("/models/{provider}/{model_name}/context-caps")
async def get_model_context_caps(
    provider: str,
    model_name: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Get context capabilities for a specific model using existing provider system."""
    try:
        # Check ecosystem membership
        require_ecosystem_membership(user, ecosystem_id)
        
        # Use existing provider system to get model metadata
        from modules.providers.factory import get_llm_client
        from modules.cascading_config import CascadingConfigManager
        
        # Get ecosystem configuration
        config_manager = CascadingConfigManager()
        ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
        
        # Create provider client using existing factory
        client = get_llm_client(provider, ecosystem_settings, ecosystem_id)
        
        # Get model metadata (which now includes context capabilities)
        metadata = client.get_model_metadata(model_name)
        
        # Extract context capabilities from metadata
        context_caps = metadata.get("context_caps", {})
        feature_restrictions = metadata.get("feature_restrictions", {})
        restriction_warnings = metadata.get("restriction_warnings", {})
        
        return {
            "provider": provider,
            "model_name": model_name,
            "context_caps": context_caps,
            "feature_restrictions": feature_restrictions,
            "restriction_warnings": restriction_warnings,
            "success": True
        }
        
    except Exception as e:
        logger.error(f"Failed to get context caps for {provider}/{model_name}: {e}")
        raise HTTPException(
            status_code=500,
            detail="Failed to get context capabilities"
        )


class ModelValidationRequest(BaseModel):
    """Request for model capability validation."""
    provider: str
    model: str
    required_capabilities: List[str] = []
    # Agent context for automatic capability detection
    has_tools: bool = False
    tool_count: int = 0


class ModelValidationResponse(BaseModel):
    """Response from model capability validation."""
    is_valid: bool
    model: str
    provider: str
    required_capabilities: List[str]
    missing_capabilities: List[str]
    warnings: List[str]
    source: str
    capabilities_summary: Optional[Dict[str, Any]] = None


@router.post("/models/validate-capabilities")
async def validate_model_capabilities_endpoint(
    request: ModelValidationRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
) -> ModelValidationResponse:
    """
    Validate that a model supports required capabilities before use.
    
    Use this endpoint to:
    - Check if a model supports tool/function calling before assigning to agent
    - Validate model capabilities before changing ecosystem defaults
    - Pre-flight check before starting a conversation
    
    Required capabilities can be:
    - "tools" / "function_calling" - for agents with tools
    - "streaming" - for streaming responses
    - "vision" - for image processing
    - "audio_input" / "audio_output" - for audio capabilities
    """
    from modules.providers.capability_validator import (
        validate_model_capabilities,
        validate_model_for_agent,
        get_model_capabilities_summary
    )
    
    try:
        require_ecosystem_membership(user, ecosystem_id)
        
        # If agent context provided, use agent-specific validation
        if request.has_tools or request.tool_count > 0:
            result = validate_model_for_agent(
                db=db,
                provider=request.provider,
                model=request.model,
                has_tools=request.has_tools,
                tool_count=request.tool_count
            )
        elif request.required_capabilities:
            result = validate_model_capabilities(
                db=db,
                provider=request.provider,
                model=request.model,
                required_capabilities=request.required_capabilities
            )
        else:
            # No specific requirements - just get capabilities summary
            result = validate_model_capabilities(
                db=db,
                provider=request.provider,
                model=request.model,
                required_capabilities=[]
            )
        
        # Get full capabilities summary for UI
        capabilities_summary = get_model_capabilities_summary(
            db=db,
            provider=request.provider,
            model=request.model
        )
        
        return ModelValidationResponse(
            is_valid=result.is_valid,
            model=result.model,
            provider=result.provider,
            required_capabilities=result.required_capabilities,
            missing_capabilities=result.missing_capabilities,
            warnings=result.warnings,
            source=result.source,
            capabilities_summary=capabilities_summary
        )
        
    except Exception as e:
        logger.error(f"Failed to validate model capabilities: {e}")
        raise HTTPException(
            status_code=500,
            detail="Failed to validate model capabilities"
        )


@router.get("/models/{provider}/{model_name}/capabilities")
async def get_model_capabilities_endpoint(
    provider: str,
    model_name: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
) -> Dict[str, Any]:
    """
    Get capability summary for a specific model.
    
    Returns all known capabilities for the model from:
    1. Local database (provider_models table)
    2. LiteLLM fallback if not in database
    """
    from modules.providers.capability_validator import get_model_capabilities_summary
    
    try:
        require_ecosystem_membership(user, ecosystem_id)
        
        return get_model_capabilities_summary(
            db=db,
            provider=provider,
            model=model_name
        )
        
    except Exception as e:
        logger.error(f"Failed to get model capabilities for {provider}/{model_name}: {e}")
        raise HTTPException(
            status_code=500,
            detail="Failed to get model capabilities"
        )


async def _get_local_piper_voices() -> dict:
    """Enumerate installed local Piper voices from LocalAI (the local TTS engine).

    A Piper voice *is* a LocalAI model, so there is no provider client with
    ``get_voices()`` — we query LocalAI's ``/v1/models`` directly and label the
    Piper entries. Returns the same shape as the ElevenLabs catalog so the editor
    voice picker works identically for the local provider.
    """
    import httpx
    from modules.local_models_overlay import get_voice_endpoint
    from modules.voice.piper_voices import is_piper_model, catalog_entry

    base = get_voice_endpoint().rstrip("/")
    url = f"{base}/models"
    try:
        async with httpx.AsyncClient(timeout=8.0) as http:
            resp = await http.get(url)
            resp.raise_for_status()
            payload = resp.json()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[VOICE] Local voice catalog unavailable at {url}: {e}")
        return {
            "voices": [],
            "provider": "openai_compatible",
            "supports_voice": True,
            "total_voices": 0,
            "message": (
                "Local voice engine (LocalAI) not reachable. Install voices with "
                "scripts/setup_local_voice.py and ensure the localai overlay is up."
            ),
        }

    data = payload.get("data", []) if isinstance(payload, dict) else []
    voices = [
        catalog_entry(m["id"])
        for m in data
        if isinstance(m, dict) and is_piper_model(m.get("id"))
    ]
    voices.sort(key=lambda v: v["name"])
    return {
        "voices": voices,
        "provider": "openai_compatible",
        "supports_voice": True,
        "total_voices": len(voices),
    }


@router.get("/providers/{provider}/voices")
async def get_provider_voices(
    provider: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user)
):
    """Get available voice IDs from a voice-capable provider."""
    try:
        # Check ecosystem membership
        require_ecosystem_membership(user, ecosystem_id)

        # Local Piper voices live on LocalAI (the model id IS the voice), not on a
        # provider client with get_voices() — enumerate installed models directly.
        if provider in ("openai_compatible", "localai", "piper"):
            return await _get_local_piper_voices()

        # Get provider capabilities to check if it supports voice
        from modules.providers.registry import get_provider_capabilities
        capabilities = get_provider_capabilities(ecosystem_id, provider)
        
        # Check if provider supports voice/TTS
        if not capabilities.get("supports_tts", False) and not capabilities.get("text_to_speech", False):
            return {
                "voices": [],
                "message": f"Provider '{provider}' does not support voice/TTS capabilities",
                "supports_voice": False
            }
        
        # Get provider client
        from modules.providers.factory import get_llm_client
        from modules.cascading_config import CascadingConfigManager
        
        config_manager = CascadingConfigManager()
        ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
        
        client = get_llm_client(provider, ecosystem_settings, ecosystem_id)
        
        # Check if client has get_voices method
        if not hasattr(client, 'get_voices'):
            return {
                "voices": [],
                "message": f"Provider '{provider}' does not support voice ID listing",
                "supports_voice": False
            }
        
        # Get voices from provider (must be real provider-side values; errors should surface)
        voices = client.get_voices()
        if not voices:
            return {
                "voices": [],
                "provider": provider,
                "supports_voice": True,
                "total_voices": 0,
                "message": (
                    "No voices returned from provider. "
                    "Verify the provider credentials and that the provider account has voices available."
                ),
            }
        
        # Format voices for frontend consumption
        formatted_voices = []
        for voice in voices:
            formatted_voices.append({
                "voice_id": voice.get("voice_id", ""),
                "name": voice.get("name", ""),
                "category": voice.get("category", ""),
                "description": voice.get("description", ""),
                "preview_url": voice.get("preview_url", ""),
                "free_users_allowed": voice.get("free_users_allowed", False)
            })
        
        return {
            "voices": formatted_voices,
            "provider": provider,
            "supports_voice": True,
            "total_voices": len(formatted_voices)
        }
        
    except Exception as e:
        logger.error(f"Failed to get voices from provider '{provider}': {e}")
        raise HTTPException(
            status_code=500,
            detail="Failed to get voices from provider"
        )

class DirectModelTestRequest(BaseModel):
    prompt: str
    temperature: Optional[float] = 0.7
    max_tokens: Optional[int] = None


@router.post("/providers/{provider}/models/{model:path}/test/stream")
@performance_logger("direct_model_test_stream")
def direct_model_test_stream(
    provider: str,
    model: str,
    payload: DirectModelTestRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Stream a simple prompt to a specific provider/model for the Settings Model Testing tab.
    Uses the same SSE chunk format as the conversation streaming.
    """
    # Only superusers or members of the ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)

    logger = logging.getLogger("api.settings.direct_model_test_stream")

    # Build provider client from cascading config
    try:
        config_manager = CascadingConfigManager()
        provider_config = config_manager.get_provider_config(ecosystem_id, provider)
        if not provider_config:
            raise HTTPException(status_code=404, detail=f"Provider '{provider}' not configured")

        cfg = {
            "providers": {
                provider: {
                    "client_class": provider_config.get("client_class"),
                    "chat_model": model,
                    "embedding_model": provider_config.get("default_embedding_model"),
                    "reasoning_model": provider_config.get("default_reasoning_model"),
                }
            },
            "providers_config": {
                provider: {
                    "enabled": provider_config.get("is_enabled", True),
                    "endpoint": provider_config.get("config_data", {}).get("base_url"),
                    "custom_config": provider_config.get("config_data", {}),
                }
            },
        }

        from modules.providers.factory import get_llm_client
        client = get_llm_client(provider, cfg, ecosystem_id)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to create provider client: {e}")
        raise HTTPException(status_code=500, detail="Failed to initialize provider client")

    def event_stream():
        try:
            messages = [
                {"role": "system", "content": "You are a helpful AI assistant."},
                {"role": "user", "content": payload.prompt},
            ]
            params = {}
            if payload.temperature is not None:
                params["temperature"] = float(payload.temperature)
            if payload.max_tokens is not None:
                params["max_tokens"] = int(payload.max_tokens)

            # Emit metadata first
            yield (
                "data: "
                + json.dumps(
                    {
                        "type": "streaming_metadata",
                        "provider": provider,
                        "model": model,
                        "streaming_type": "native",
                    }
                )
                + "\n\n"
            )

            chunk_count = 0
            if hasattr(client, "chat_stream"):
                for chunk in client.chat_stream(messages, **params):
                    if not chunk:
                        continue
                    chunk_count += 1
                    yield f"data: {json.dumps({'type': 'content', 'content': chunk})}\n\n"
            else:
                # Fallback to non-streaming if provider lacks streaming helper
                text = client.chat(messages)  # type: ignore[attr-defined]
                yield f"data: {json.dumps({'type': 'content', 'content': text})}\n\n"

            yield f"data: {json.dumps({'type': 'end'})}\n\n"
        except Exception as e:
            logger.error(f"Direct model test streaming failed: {e}")
            yield f"data: {json.dumps({'type': 'error', 'error': str(e)})}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


# =============================================================================
# Apex landing ecosystem selector (page-as-data — see DYNAMIC_PAGES.md)
# =============================================================================


class SetLandingEcosystemRequest(BaseModel):
    """Pick which platform ecosystem's landing serves the apex."""

    ecosystem_slug: str


@router.get("/platform/landing-ecosystem")
def get_platform_landing_ecosystem(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """List platform ecosystems and the current apex landing pointer.

    Superuser + admin-ecosystem only. The apex (laborforge.io) renders the
    landing of ``admin.settings.active_landing_ecosystem`` (default brand). Each
    option reports whether it has a saved landing composition, so the operator
    can pick a meaningful target.
    """
    from modules.constants import is_admin_ecosystem
    from modules.services.landing_page import extract_landing, resolve_active_landing_slug

    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Only superusers can view the apex landing pointer")
    if not is_admin_ecosystem(ecosystem_id=ecosystem_id):
        raise HTTPException(
            status_code=403,
            detail="This action can only be performed from the admin ecosystem",
        )

    admin = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
    active = resolve_active_landing_slug(admin.settings if admin else None)

    platform_ecos = (
        db.query(Ecosystem)
        .filter(Ecosystem.is_platform == True)  # noqa: E712
        .order_by(Ecosystem.id)
        .all()
    )
    options = [
        {
            "slug": e.slug,
            "name": e.name,
            "has_landing": extract_landing(e.settings) is not None,
        }
        for e in platform_ecos
    ]
    return {"active_ecosystem_slug": active, "options": options}


@router.put("/platform/landing-ecosystem")
def set_platform_landing_ecosystem(
    request: SetLandingEcosystemRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Set the apex landing pointer (``admin.settings.active_landing_ecosystem``).

    Superuser + admin-ecosystem only. The target must be a platform ecosystem;
    the apex resolver and frontend both fall back gracefully if it has no
    composition, but the selector only offers ecosystems that do.
    """
    from sqlalchemy.orm.attributes import flag_modified
    from modules.constants import is_admin_ecosystem

    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Only superusers can set the apex landing pointer")
    if not is_admin_ecosystem(ecosystem_id=ecosystem_id):
        raise HTTPException(
            status_code=403,
            detail="This action can only be performed from the admin ecosystem",
        )

    target = db.query(Ecosystem).filter(Ecosystem.slug == request.ecosystem_slug).first()
    if target is None:
        raise HTTPException(status_code=404, detail=f"Ecosystem '{request.ecosystem_slug}' not found")
    if not target.is_platform:
        raise HTTPException(status_code=400, detail="The apex landing must be a platform ecosystem")

    admin = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
    if admin is None:
        raise HTTPException(status_code=500, detail="Admin ecosystem not found")

    try:
        if admin.settings is None:
            admin.settings = {}
        admin.settings["active_landing_ecosystem"] = request.ecosystem_slug
        flag_modified(admin, "settings")
        db.commit()
    except Exception as e:
        db.rollback()
        logger.error("Failed to set apex landing ecosystem: %s", e)
        raise HTTPException(status_code=500, detail="Failed to set apex landing ecosystem")

    return {"success": True, "active_ecosystem_slug": request.ecosystem_slug}
