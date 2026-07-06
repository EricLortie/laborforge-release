"""
Resource Management API

Endpoints for managing action points, quotas, and resource management configuration.

Action points control AUTONOMOUS agent behavior, not user-prompted responses.
The system prevents runaway costs while allowing normal user conversations.
"""

import logging
from typing import Any, Dict, List, Optional
from datetime import datetime

from fastapi import APIRouter, HTTPException, status, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from modules.database import get_db
from modules.models import (
    User, Agent, Ecosystem, AgentQuota, EcosystemQuota
)
from modules.api.auth import current_active_user
from modules.api.agents import get_current_ecosystem_id, require_ecosystem_membership
from modules.constants import ADMIN_ECOSYSTEM_ID, is_admin_ecosystem
from modules.log_handlers_utils import performance_logger

router = APIRouter(prefix="/resource-management", tags=["resource-management"])
logger = logging.getLogger(__name__)


# =============================================================================
# Pydantic Models
# =============================================================================

class ActionCostsConfig(BaseModel):
    """Action cost configuration."""
    message: int = Field(default=1, ge=0, description="Cost per message in autonomous actions")
    tool_call: int = Field(default=2, ge=0, description="Cost per tool call")
    mcp_call: int = Field(default=3, ge=0, description="Cost per MCP tool call")
    scheduled_task: int = Field(default=5, ge=0, description="Cost per scheduled task execution")
    workflow_node: int = Field(default=1, ge=0, description="Cost per workflow node execution")
    social_post: int = Field(default=3, ge=0, description="Cost per social post created")
    social_comment: int = Field(default=2, ge=0, description="Cost per social comment")
    social_reaction: int = Field(default=1, ge=0, description="Cost per social reaction")


class ToolCostsConfig(BaseModel):
    """Per-tool cost overrides for expensive operations."""
    generate_image: int = Field(default=15, ge=0, description="Cost for image generation")
    generate_video: int = Field(default=25, ge=0, description="Cost for video generation")
    send_email: int = Field(default=10, ge=0, description="Cost for sending email")
    # Additional tools can be added dynamically


class ExemptionsConfig(BaseModel):
    """
    Exemption configuration for quota enforcement.
    
    Action points control AUTONOMOUS agent behavior.
    User-prompted activities are exempt by default.
    """
    user_conversations: bool = Field(
        default=True, 
        description="Exempt user-initiated conversations (users always get responses)"
    )
    explicit_user_requests: bool = Field(
        default=True, 
        description="Exempt explicit user tool requests (e.g., 'generate an image for me')"
    )
    platform_agent_responses: bool = Field(
        default=False, 
        description="Exempt system agent background responses"
    )
    scheduled_tasks: bool = Field(
        default=False, 
        description="Exempt scheduled/autonomous tasks"
    )
    agent_to_agent: bool = Field(
        default=False, 
        description="Exempt agent-to-agent conversations"
    )


class QuotaDefaultsConfig(BaseModel):
    """Default quota settings for new agents."""
    default_max_action_points: int = Field(default=1000, ge=0)
    default_regeneration_rate: int = Field(default=100, ge=0, description="Points per hour")
    default_actions_per_minute: int = Field(default=10, ge=0)
    default_actions_per_hour: int = Field(default=100, ge=0)
    default_actions_per_day: int = Field(default=1000, ge=0)
    default_max_concurrent_actions: int = Field(default=1, ge=1)
    default_quota_profile: str = Field(default="standard")
    default_action_type_limits: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    default_task_type_limits: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    default_mcp_rate_limits: Dict[str, Dict[str, Any]] = Field(default_factory=dict)


class HonorSystemConfig(BaseModel):
    """Honor system configuration."""
    enabled: bool = Field(default=True, description="Enable honor system for cost assessment")
    validation_enabled: bool = Field(default=False, description="Enable validator agent review")
    validation_threshold: int = Field(default=10, ge=0, description="Cost threshold for validation")


class ResourceManagementConfig(BaseModel):
    """
    Full resource management configuration.
    
    This controls how action points work for autonomous agent behavior.
    User conversations are exempt by default.
    """
    enabled: bool = Field(default=True, description="Enable resource management system")
    action_costs: ActionCostsConfig = Field(default_factory=ActionCostsConfig)
    tool_costs: Dict[str, int] = Field(default_factory=dict, description="Per-tool cost overrides")
    exemptions: ExemptionsConfig = Field(default_factory=ExemptionsConfig)
    quota_profile: str = Field(default="standard", description="Default quota profile for this ecosystem")
    quota_defaults: QuotaDefaultsConfig = Field(default_factory=QuotaDefaultsConfig)
    quota_profiles: Dict[str, Dict[str, Any]] = Field(default_factory=dict, description="Named quota profiles")
    autonomy: Dict[str, Any] = Field(default_factory=dict, description="Autonomy shaping, load-state, and platform-agent tuning")
    honor_system: HonorSystemConfig = Field(default_factory=HonorSystemConfig)
    exempt_workflows: List[str] = Field(default_factory=list, description="Workflow slugs exempt from quota")


class ResourceManagementConfigResponse(BaseModel):
    """Response model for resource management config."""
    config: ResourceManagementConfig
    source: str = Field(description="Where config was loaded from: 'ecosystem', 'admin', or 'defaults'")
    ecosystem_id: int
    is_inherited: bool = Field(description="True if using inherited config from admin ecosystem")


class AgentQuotaResponse(BaseModel):
    """Response model for agent quota status."""
    agent_id: int
    agent_name: str
    ecosystem_id: int
    
    # Action points
    action_points_enabled: bool
    current_action_points: int
    max_action_points: int
    regeneration_rate: int
    last_regeneration: Optional[datetime]
    
    # Rate limits
    rate_limit_enabled: bool
    actions_per_minute: int
    actions_per_hour: int
    actions_per_day: int
    actions_last_minute: int
    actions_last_hour: int
    actions_today: int
    
    # Status
    quota_exhausted: bool
    quota_exhausted_reason: Optional[str]
    suspended: bool
    suspension_reason: Optional[str]
    
    # Concurrency
    actions_in_progress: int
    max_concurrent_actions: int
    quota_profile: str = "standard"
    action_type_limits: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    task_type_limits: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    mcp_rate_limits: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    
    # Computed
    autonomous_actions_remaining: int = Field(
        description="Estimated autonomous actions remaining based on average cost"
    )


class AgentQuotaUpdateRequest(BaseModel):
    """Request model for updating agent quota."""
    current_action_points: Optional[int] = None
    max_action_points: Optional[int] = None
    regeneration_rate: Optional[int] = None
    actions_per_minute: Optional[int] = None
    actions_per_hour: Optional[int] = None
    actions_per_day: Optional[int] = None
    max_concurrent_actions: Optional[int] = None
    quota_profile: Optional[str] = None
    action_type_limits: Optional[Dict[str, Dict[str, Any]]] = None
    task_type_limits: Optional[Dict[str, Dict[str, Any]]] = None
    mcp_rate_limits: Optional[Dict[str, Dict[str, Any]]] = None
    suspended: Optional[bool] = None
    suspension_reason: Optional[str] = None


class AgentRefillRequest(BaseModel):
    """Request to refill agent action points."""
    amount: Optional[int] = Field(default=None, description="Amount to add. If None, refill to max.")
    reason: str = Field(default="Manual refill", description="Reason for refill")


def _default_quota_profiles() -> Dict[str, Dict[str, Any]]:
    return {
        "standard": {
            "description": "Balanced limits for normal operation",
            "max_action_points": 500,
            "regeneration_rate": 50,
            "actions_per_minute": 30,
            "actions_per_hour": 100,
            "actions_per_day": 1500,
            "max_concurrent_actions": 2,
        },
        "generous": {
            "description": "Higher limits for trusted agents",
            "max_action_points": 1000,
            "regeneration_rate": 100,
            "actions_per_minute": 45,
            "actions_per_hour": 200,
            "actions_per_day": 3000,
            "max_concurrent_actions": 4,
        },
        "system_heavy": {
            "description": "High-throughput platform profile for operator agents",
            "max_action_points": 5000,
            "regeneration_rate": 500,
            "actions_per_minute": 90,
            "actions_per_hour": 1500,
            "actions_per_day": 20000,
            "max_concurrent_actions": 6,
            "task_type_limits": {
                "job_scheduled_work": {
                    "actions_per_minute": 30,
                    "actions_per_hour": 300,
                    "actions_per_day": 2500,
                    "max_concurrent_actions": 3,
                },
            },
        },
        "observer": {
            "description": "Lower-intensity profile for monitoring and reporting agents",
            "max_action_points": 800,
            "regeneration_rate": 80,
            "actions_per_minute": 12,
            "actions_per_hour": 120,
            "actions_per_day": 1800,
            "max_concurrent_actions": 1,
        },
        "recovery": {
            "description": "Recovery-focused profile for repair and retry workflows",
            "max_action_points": 3000,
            "regeneration_rate": 300,
            "actions_per_minute": 45,
            "actions_per_hour": 600,
            "actions_per_day": 9000,
            "max_concurrent_actions": 3,
            "task_type_limits": {
                "task_recovery": {
                    "actions_per_minute": 20,
                    "actions_per_hour": 180,
                    "actions_per_day": 1200,
                    "max_concurrent_actions": 2,
                },
            },
        },
        "summarizer": {
            "description": "Profile tuned for summarization and bootstrap backfill",
            "max_action_points": 2500,
            "regeneration_rate": 250,
            "actions_per_minute": 40,
            "actions_per_hour": 500,
            "actions_per_day": 7000,
            "max_concurrent_actions": 3,
            "task_type_limits": {
                "required_summarization": {
                    "actions_per_minute": 18,
                    "actions_per_hour": 180,
                    "actions_per_day": 1400,
                    "max_concurrent_actions": 2,
                },
                "summarization_backfill": {
                    "actions_per_minute": 8,
                    "actions_per_hour": 90,
                    "actions_per_day": 900,
                    "max_concurrent_actions": 1,
                },
            },
        },
        "onboarding": {
            "description": "Profile tuned for onboarding interviews and consent flows",
            "max_action_points": 2200,
            "regeneration_rate": 220,
            "actions_per_minute": 60,
            "actions_per_hour": 320,
            "actions_per_day": 4500,
            "max_concurrent_actions": 3,
            "task_type_limits": {
                "initial_behavioral_interview": {
                    "actions_per_minute": 30,
                    "actions_per_hour": 120,
                    "actions_per_day": 800,
                    "max_concurrent_actions": 2,
                },
                "agent_onboarding": {
                    "actions_per_minute": 60,
                    "actions_per_hour": 320,
                    "actions_per_day": 4500,
                    "max_concurrent_actions": 3,
                },
            },
        },
    }


def _default_autonomy_config() -> Dict[str, Any]:
    return {
        "default_quota_profile": "standard",
        "platform_agent_profiles": {},
        "load_state": {
            "task_rules": {
                "agent_check_in": {"policy": "defer", "resume_after_seconds": 180},
                "reflection_journal": {"policy": "defer", "resume_after_seconds": 300},
                "exploratory_knowledge_graph": {"policy": "defer", "resume_after_seconds": 300},
                "document_summarization_backfill": {"policy": "defer", "resume_after_seconds": 180},
                "conversation_summarization_backfill": {"policy": "defer", "resume_after_seconds": 180},
                "summarization_backfill": {"policy": "defer", "resume_after_seconds": 180},
                "task_recovery": {"policy": "allow"},
                "integrity_check": {"policy": "allow"},
                "initial_behavioral_interview": {"policy": "allow"},
                "required_summarization": {"policy": "allow"},
                "maintenance": {"policy": "allow"},
                "default": {"policy": "allow"},
            }
        },
    }


def _derive_quota_defaults_from_config(config: ResourceManagementConfig) -> Dict[str, Any]:
    config_dict = config.model_dump()
    quota_defaults = dict(config_dict.get("quota_defaults") or {})
    quota_profiles = config_dict.get("quota_profiles") or {}
    autonomy = config_dict.get("autonomy") or {}

    selected_profile = (
        quota_defaults.get("default_quota_profile")
        or config_dict.get("quota_profile")
        or autonomy.get("default_quota_profile")
        or "standard"
    )
    profile = quota_profiles.get(selected_profile) or {}

    for source_key, target_key in (
        ("max_action_points", "default_max_action_points"),
        ("regeneration_rate", "default_regeneration_rate"),
        ("actions_per_minute", "default_actions_per_minute"),
        ("actions_per_hour", "default_actions_per_hour"),
        ("actions_per_day", "default_actions_per_day"),
        ("max_concurrent_actions", "default_max_concurrent_actions"),
    ):
        if profile.get(source_key) is not None:
            quota_defaults[target_key] = profile.get(source_key)

    quota_defaults["default_quota_profile"] = selected_profile
    quota_defaults["default_action_type_limits"] = dict(
        quota_defaults.get("default_action_type_limits") or profile.get("action_type_limits") or {}
    )
    quota_defaults["default_task_type_limits"] = dict(
        quota_defaults.get("default_task_type_limits") or profile.get("task_type_limits") or {}
    )
    quota_defaults["default_mcp_rate_limits"] = dict(
        quota_defaults.get("default_mcp_rate_limits") or profile.get("mcp_rate_limits") or {}
    )
    return quota_defaults


def _resolve_agent_quota_seed(agent: Agent, config: ResourceManagementConfig, ecosystem_quota: EcosystemQuota) -> Dict[str, Any]:
    config_dict = config.model_dump()
    autonomy = config_dict.get("autonomy") or {}
    quota_profiles = config_dict.get("quota_profiles") or {}
    platform_profiles = autonomy.get("platform_agent_profiles") if isinstance(autonomy.get("platform_agent_profiles"), dict) else {}

    selected_profile = platform_profiles.get(agent.slug) or ecosystem_quota.default_quota_profile or config_dict.get("quota_profile") or "standard"
    profile = quota_profiles.get(selected_profile) or {}

    return {
        "quota_profile": selected_profile,
        "max_action_points": int(profile.get("max_action_points", ecosystem_quota.default_max_action_points)),
        "regeneration_rate": int(profile.get("regeneration_rate", ecosystem_quota.default_regeneration_rate)),
        "actions_per_minute": int(profile.get("actions_per_minute", ecosystem_quota.default_actions_per_minute)),
        "actions_per_hour": int(profile.get("actions_per_hour", ecosystem_quota.default_actions_per_hour)),
        "actions_per_day": int(profile.get("actions_per_day", ecosystem_quota.default_actions_per_day)),
        "max_concurrent_actions": int(profile.get("max_concurrent_actions", ecosystem_quota.default_max_concurrent_actions)),
        "action_type_limits": dict(profile.get("action_type_limits") or ecosystem_quota.default_action_type_limits or {}),
        "task_type_limits": dict(profile.get("task_type_limits") or ecosystem_quota.default_task_type_limits or {}),
        "mcp_rate_limits": dict(profile.get("mcp_rate_limits") or ecosystem_quota.default_mcp_rate_limits or {}),
    }


def _quota_response_from_row(agent: Agent, ecosystem_id: int, quota: AgentQuota) -> AgentQuotaResponse:
    avg_cost = 3
    autonomous_remaining = quota.current_action_points // avg_cost if avg_cost > 0 else quota.current_action_points
    return AgentQuotaResponse(
        agent_id=agent.id,
        agent_name=agent.name,
        ecosystem_id=ecosystem_id,
        action_points_enabled=quota.action_points_enabled,
        current_action_points=quota.current_action_points,
        max_action_points=quota.max_action_points,
        regeneration_rate=quota.regeneration_rate,
        last_regeneration=quota.last_regeneration,
        rate_limit_enabled=quota.rate_limit_enabled,
        actions_per_minute=quota.actions_per_minute,
        actions_per_hour=quota.actions_per_hour,
        actions_per_day=quota.actions_per_day,
        actions_last_minute=quota.actions_last_minute,
        actions_last_hour=quota.actions_last_hour,
        actions_today=quota.actions_today,
        quota_exhausted=quota.quota_exhausted,
        quota_exhausted_reason=quota.quota_exhausted_reason,
        suspended=quota.suspended,
        suspension_reason=quota.suspension_reason,
        actions_in_progress=quota.actions_in_progress,
        max_concurrent_actions=quota.max_concurrent_actions,
        quota_profile=getattr(quota, "quota_profile", "standard") or "standard",
        action_type_limits=getattr(quota, "action_type_limits", {}) or {},
        task_type_limits=getattr(quota, "task_type_limits", {}) or {},
        mcp_rate_limits=getattr(quota, "mcp_rate_limits", {}) or {},
        autonomous_actions_remaining=autonomous_remaining,
    )


# =============================================================================
# Default Configuration
# =============================================================================

DEFAULT_RESOURCE_MANAGEMENT_CONFIG = ResourceManagementConfig(
    enabled=True,
    action_costs=ActionCostsConfig(),
    tool_costs={
        "generate_image": 15,
        "generate_video": 25,
        "send_email": 10,
        "execute_code": 20,
    },
    exemptions=ExemptionsConfig(),
    quota_profile="standard",
    quota_defaults=QuotaDefaultsConfig(),
    quota_profiles=_default_quota_profiles(),
    autonomy=_default_autonomy_config(),
    honor_system=HonorSystemConfig(),
    exempt_workflows=["conversation-analysis", "memory-consolidation"],
)


# =============================================================================
# Helper Functions
# =============================================================================

def get_resource_management_config(
    ecosystem_id: int, 
    db: Session
) -> tuple[ResourceManagementConfig, str, bool]:
    """
    Get resource management config with cascading fallback.
    
    Returns: (config, source, is_inherited)
    - source: 'ecosystem', 'admin', or 'defaults'
    - is_inherited: True if using admin ecosystem config
    """
    # Try ecosystem-specific config
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if ecosystem and ecosystem.settings:
        rm_config = ecosystem.settings.get("resource_management")
        if rm_config:
            try:
                return ResourceManagementConfig(**rm_config), "ecosystem", False
            except Exception as e:
                logger.warning(f"Invalid resource_management config for ecosystem {ecosystem_id}: {e}")
    
    # Try admin ecosystem (cascade)
    if ecosystem_id != ADMIN_ECOSYSTEM_ID:
        admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        if admin_ecosystem and admin_ecosystem.settings:
            rm_config = admin_ecosystem.settings.get("resource_management")
            if rm_config:
                try:
                    return ResourceManagementConfig(**rm_config), "admin", True
                except Exception as e:
                    logger.warning(f"Invalid resource_management config for admin ecosystem: {e}")
    
    # Return defaults
    return DEFAULT_RESOURCE_MANAGEMENT_CONFIG, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID


def get_or_create_ecosystem_quota(ecosystem_id: int, db: Session) -> EcosystemQuota:
    """Get or create ecosystem quota with defaults."""
    quota = db.query(EcosystemQuota).filter(
        EcosystemQuota.ecosystem_id == ecosystem_id
    ).first()

    # Get config for defaults
    config, _, _ = get_resource_management_config(ecosystem_id, db)
    effective_defaults = _derive_quota_defaults_from_config(config)

    if quota:
        changed = False
        for field, value in (
            ("honor_system_enabled", config.honor_system.enabled),
            ("validation_enabled", config.honor_system.validation_enabled),
            ("validation_threshold", config.honor_system.validation_threshold),
            ("default_max_action_points", effective_defaults["default_max_action_points"]),
            ("default_regeneration_rate", effective_defaults["default_regeneration_rate"]),
            ("default_actions_per_minute", effective_defaults["default_actions_per_minute"]),
            ("default_actions_per_hour", effective_defaults["default_actions_per_hour"]),
            ("default_actions_per_day", effective_defaults["default_actions_per_day"]),
            ("default_max_concurrent_actions", effective_defaults["default_max_concurrent_actions"]),
            ("default_quota_profile", effective_defaults["default_quota_profile"]),
            ("default_action_type_limits", effective_defaults["default_action_type_limits"]),
            ("default_task_type_limits", effective_defaults["default_task_type_limits"]),
            ("default_mcp_rate_limits", effective_defaults["default_mcp_rate_limits"]),
        ):
            if getattr(quota, field, None) != value:
                setattr(quota, field, value)
                changed = True
        if changed:
            db.commit()
            db.refresh(quota)
        return quota

    quota = EcosystemQuota(
        ecosystem_id=ecosystem_id,
        honor_system_enabled=config.honor_system.enabled,
        validation_enabled=config.honor_system.validation_enabled,
        validation_threshold=config.honor_system.validation_threshold,
        default_max_action_points=effective_defaults["default_max_action_points"],
        default_regeneration_rate=effective_defaults["default_regeneration_rate"],
        default_actions_per_minute=effective_defaults["default_actions_per_minute"],
        default_actions_per_hour=effective_defaults["default_actions_per_hour"],
        default_actions_per_day=effective_defaults["default_actions_per_day"],
        default_max_concurrent_actions=effective_defaults["default_max_concurrent_actions"],
        default_quota_profile=effective_defaults["default_quota_profile"],
        default_action_type_limits=effective_defaults["default_action_type_limits"],
        default_task_type_limits=effective_defaults["default_task_type_limits"],
        default_mcp_rate_limits=effective_defaults["default_mcp_rate_limits"],
    )

    # Avoid noisy Postgres ERROR logs by using an upsert-style insert.
    # This is idempotent and concurrency-safe.
    try:
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        stmt = (
            pg_insert(EcosystemQuota)
            .values(
                ecosystem_id=quota.ecosystem_id,
                honor_system_enabled=quota.honor_system_enabled,
                validation_enabled=quota.validation_enabled,
                validation_threshold=quota.validation_threshold,
                default_max_action_points=quota.default_max_action_points,
                default_regeneration_rate=quota.default_regeneration_rate,
                default_actions_per_minute=quota.default_actions_per_minute,
                default_actions_per_hour=quota.default_actions_per_hour,
                default_actions_per_day=quota.default_actions_per_day,
                default_max_concurrent_actions=quota.default_max_concurrent_actions,
                default_quota_profile=quota.default_quota_profile,
                default_action_type_limits=quota.default_action_type_limits,
                default_task_type_limits=quota.default_task_type_limits,
                default_mcp_rate_limits=quota.default_mcp_rate_limits,
            )
            .on_conflict_do_nothing(index_elements=["ecosystem_id"])
        )
        db.execute(stmt)
        db.commit()
    except Exception:
        # Fallback: ORM insert + IntegrityError handling (still safe, but may log in Postgres).
        try:
            db.rollback()
        except Exception:
            pass
        db.add(quota)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()

    quota = db.query(EcosystemQuota).filter(EcosystemQuota.ecosystem_id == ecosystem_id).first()
    if not quota:
        raise RuntimeError(f"Failed to create ecosystem quota for ecosystem {ecosystem_id}")

    logger.info("Ensured ecosystem quota exists for ecosystem %s", ecosystem_id)
    return quota


def get_or_create_agent_quota(agent_id: int, db: Session) -> Optional[AgentQuota]:
    """Get or create agent quota with ecosystem defaults."""
    quota = db.query(AgentQuota).filter(AgentQuota.agent_id == agent_id).first()

    # Get agent
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        return None

    # Get ecosystem quota for defaults
    ecosystem_quota = get_or_create_ecosystem_quota(agent.ecosystem_id, db)
    config, _, _ = get_resource_management_config(agent.ecosystem_id, db)
    seed = _resolve_agent_quota_seed(agent, config, ecosystem_quota)

    if quota:
        changed = False
        for field, value in (
            ("quota_profile", seed["quota_profile"]),
            ("action_type_limits", seed["action_type_limits"]),
            ("task_type_limits", seed["task_type_limits"]),
            ("mcp_rate_limits", seed["mcp_rate_limits"]),
        ):
            current = getattr(quota, field, None)
            if (not current and value) or (field == "quota_profile" and not current):
                setattr(quota, field, value)
                changed = True
        if changed:
            db.commit()
            db.refresh(quota)
        return quota

    quota = AgentQuota(
        agent_id=agent_id,
        ecosystem_id=agent.ecosystem_id,
        action_points_enabled=True,
        current_action_points=seed["max_action_points"],
        max_action_points=seed["max_action_points"],
        regeneration_rate=seed["regeneration_rate"],
        rate_limit_enabled=True,
        actions_per_minute=seed["actions_per_minute"],
        actions_per_hour=seed["actions_per_hour"],
        actions_per_day=seed["actions_per_day"],
        max_concurrent_actions=seed["max_concurrent_actions"],
        assessment_required=True,
        operational_mode='production_controlled',
        quota_profile=seed["quota_profile"],
        action_type_limits=seed["action_type_limits"],
        task_type_limits=seed["task_type_limits"],
        mcp_rate_limits=seed["mcp_rate_limits"],
    )

    # Avoid noisy Postgres ERROR logs by using an upsert-style insert.
    # This is idempotent and concurrency-safe.
    try:
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        stmt = (
            pg_insert(AgentQuota)
            .values(
                agent_id=quota.agent_id,
                ecosystem_id=quota.ecosystem_id,
                action_points_enabled=quota.action_points_enabled,
                current_action_points=quota.current_action_points,
                max_action_points=quota.max_action_points,
                regeneration_rate=quota.regeneration_rate,
                rate_limit_enabled=quota.rate_limit_enabled,
                actions_per_minute=quota.actions_per_minute,
                actions_per_hour=quota.actions_per_hour,
                actions_per_day=quota.actions_per_day,
                max_concurrent_actions=quota.max_concurrent_actions,
                assessment_required=quota.assessment_required,
                operational_mode=quota.operational_mode,
                quota_profile=quota.quota_profile,
                action_type_limits=quota.action_type_limits,
                task_type_limits=quota.task_type_limits,
                mcp_rate_limits=quota.mcp_rate_limits,
            )
            .on_conflict_do_nothing(index_elements=["agent_id"])
        )
        db.execute(stmt)
        db.commit()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        db.add(quota)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()

    quota = db.query(AgentQuota).filter(AgentQuota.agent_id == agent_id).first()
    return quota


# =============================================================================
# API Endpoints
# =============================================================================

@router.get("/config", response_model=ResourceManagementConfigResponse)
@performance_logger("get_resource_management_config")
async def get_config(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get resource management configuration for the current ecosystem.
    
    Configuration cascades: ecosystem -> admin ecosystem -> defaults
    """
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    config, source, is_inherited = get_resource_management_config(ecosystem_id, db)
    
    return ResourceManagementConfigResponse(
        config=config,
        source=source,
        ecosystem_id=ecosystem_id,
        is_inherited=is_inherited,
    )


@router.put("/config", response_model=ResourceManagementConfigResponse)
@performance_logger("update_resource_management_config")
async def update_config(
    config_update: ResourceManagementConfig,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Update resource management configuration for the current ecosystem.
    
    Only superusers or ecosystem admins can update configuration.
    """
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ecosystem {ecosystem_id} not found"
        )
    
    # Update settings
    if ecosystem.settings is None:
        ecosystem.settings = {}
    
    ecosystem.settings["resource_management"] = config_update.model_dump()
    
    db.commit()
    db.refresh(ecosystem)
    
    logger.info(f"Updated resource management config for ecosystem {ecosystem_id}")
    
    return ResourceManagementConfigResponse(
        config=config_update,
        source="ecosystem",
        ecosystem_id=ecosystem_id,
        is_inherited=False,
    )


@router.get("/costs", response_model=Dict[str, Any])
@performance_logger("get_action_costs")
async def get_costs(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get action and tool costs for the current ecosystem.
    
    These costs apply only to autonomous actions.
    User-initiated conversations are exempt.
    """
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    config, source, _ = get_resource_management_config(ecosystem_id, db)
    
    return {
        "action_costs": config.action_costs.model_dump(),
        "tool_costs": config.tool_costs,
        "source": source,
        "note": "Costs apply to autonomous agent actions only. User conversations are exempt.",
    }


@router.get("/quotas", response_model=List[AgentQuotaResponse])
@performance_logger("list_agent_quotas")
async def list_quotas(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    List all agent quotas for the current ecosystem.
    """
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    # Get all agents in ecosystem
    agents = db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id).all()
    
    result = []
    for agent in agents:
        quota = get_or_create_agent_quota(agent.id, db)
        if quota:
            result.append(_quota_response_from_row(agent, ecosystem_id, quota))
    
    return result


@router.get("/quotas/{agent_id}", response_model=AgentQuotaResponse)
@performance_logger("get_agent_quota")
async def get_quota(
    agent_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get quota details for a specific agent.
    """
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    # Verify agent belongs to ecosystem
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()
    
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found in ecosystem {ecosystem_id}"
        )
    
    quota = get_or_create_agent_quota(agent_id, db)
    if not quota:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get or create agent quota"
        )
    
    return _quota_response_from_row(agent, ecosystem_id, quota)


@router.put("/quotas/{agent_id}", response_model=AgentQuotaResponse)
@performance_logger("update_agent_quota")
async def update_quota(
    agent_id: int,
    update: AgentQuotaUpdateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Update quota settings for a specific agent.
    """
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    # Verify agent belongs to ecosystem
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()
    
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found in ecosystem {ecosystem_id}"
        )
    
    quota = get_or_create_agent_quota(agent_id, db)
    if not quota:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get or create agent quota"
        )
    
    # Update fields
    update_data = update.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        if hasattr(quota, field):
            setattr(quota, field, value)
    
    db.commit()
    db.refresh(quota)
    
    logger.info(f"Updated quota for agent {agent_id}: {update_data}")
    
    return _quota_response_from_row(agent, ecosystem_id, quota)


@router.post("/quotas/{agent_id}/refill", response_model=AgentQuotaResponse)
@performance_logger("refill_agent_quota")
async def refill_quota(
    agent_id: int,
    request: AgentRefillRequest,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Refill action points for an agent.
    
    Only superusers can refill quotas.
    """
    if not user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can refill agent quotas"
        )
    
    # Verify agent belongs to ecosystem
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()
    
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found in ecosystem {ecosystem_id}"
        )
    
    quota = get_or_create_agent_quota(agent_id, db)
    if not quota:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get or create agent quota"
        )
    
    # Refill
    if request.amount is not None:
        quota.current_action_points = min(
            quota.current_action_points + request.amount,
            quota.max_action_points
        )
    else:
        quota.current_action_points = quota.max_action_points
    
    # Clear exhaustion status
    quota.quota_exhausted = False
    quota.quota_exhausted_reason = None
    
    db.commit()
    db.refresh(quota)
    
    logger.info(
        f"Refilled quota for agent {agent_id} to {quota.current_action_points} points. "
        f"Reason: {request.reason}"
    )
    
    return _quota_response_from_row(agent, ecosystem_id, quota)


@router.post("/quotas/{agent_id}/suspend")
@performance_logger("suspend_agent")
async def suspend_agent(
    agent_id: int,
    reason: str = "Manual suspension",
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Suspend an agent's autonomous actions.
    
    Suspended agents cannot perform autonomous actions but can still respond to users.
    """
    if not user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can suspend agents"
        )
    
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()
    
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found"
        )
    
    quota = get_or_create_agent_quota(agent_id, db)
    quota.suspended = True
    quota.suspension_reason = reason
    
    db.commit()
    
    logger.info(f"Suspended agent {agent_id}: {reason}")
    
    return {"status": "suspended", "agent_id": agent_id, "reason": reason}


@router.post("/quotas/{agent_id}/resume")
@performance_logger("resume_agent")
async def resume_agent(
    agent_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Resume a suspended agent's autonomous actions.
    """
    if not user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only superusers can resume agents"
        )
    
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()
    
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent {agent_id} not found"
        )
    
    quota = get_or_create_agent_quota(agent_id, db)
    quota.suspended = False
    quota.suspension_reason = None
    
    db.commit()
    
    logger.info(f"Resumed agent {agent_id}")
    
    return {"status": "resumed", "agent_id": agent_id}


@router.get("/exemptions", response_model=Dict[str, Any])
async def get_exemptions(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get exemption configuration for the current ecosystem.
    
    Exemptions define which activities bypass quota enforcement.
    """
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id)
    
    config, source, _ = get_resource_management_config(ecosystem_id, db)
    
    return {
        "exemptions": config.exemptions.model_dump(),
        "exempt_workflows": config.exempt_workflows,
        "source": source,
        "explanation": {
            "user_conversations": "User-initiated chats are exempt - users always get responses",
            "explicit_user_requests": "When user explicitly requests an action (e.g., 'generate an image')",
            "platform_agent_responses": "System agents responding to events (analysis, summarization)",
            "scheduled_tasks": "Autonomous scheduled tasks (check-ins, reports)",
            "agent_to_agent": "Agent-to-agent conversations and delegations",
        }
    }

