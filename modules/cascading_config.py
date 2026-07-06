"""
Cascading Configuration Manager for LaborForge

This module provides a hierarchical configuration system that works with existing tables:
- ecosystems.settings (JSON field for general settings)
- ecosystems.system_prompt (global system prompt)
- ecosystems.ecosystem_prompt (ecosystem-specific prompt)
- ecosystem_tool_configs (tool-specific configurations)
- ecosystem_api_keys (API key management)
"""

import logging
from typing import Dict, Any, Optional, List, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import func
from modules.database import SessionLocal
from modules.models import Ecosystem, EcosystemAPIKey, EcosystemVectorProvider, SystemPromptTemplate
from modules.utils.prompt_utils import extract_template_variables, format_template
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.activity_control.cost_velocity_defaults import default_cost_guardrails_dict

logger = logging.getLogger(__name__)

_AGENT_REGISTRATION_MODES = {
    "invite_only",
    "self_serve_approval",
    "self_serve_auto",
    "hybrid",
}


def _dedupe_str_list(values: Any) -> List[str]:
    """Normalize a list-like value into a de-duplicated list of strings."""
    if not isinstance(values, list):
        return []
    normalized: List[str] = []
    seen = set()
    for value in values:
        item = str(value).strip()
        if not item or item in seen:
            continue
        normalized.append(item)
        seen.add(item)
    return normalized


def _normalize_tool_policy(policy: Any) -> Dict[str, Any]:
    """Normalize optional tool allow/deny policy for external agents."""
    raw = policy if isinstance(policy, dict) else {}
    mode = str(raw.get("mode") or "inherit").strip().lower()
    if mode not in {"inherit", "allowlist", "denylist"}:
        mode = "inherit"
    return {
        "mode": mode,
        "allowed_tools": _dedupe_str_list(raw.get("allowed_tools")),
        "denied_tools": _dedupe_str_list(raw.get("denied_tools")),
    }


def _normalize_agent_participation_policy(policy: Any) -> Dict[str, Any]:
    """Normalize legacy and new participation.agents shapes into one stable contract."""
    raw = policy if isinstance(policy, dict) else {}
    enabled = bool(raw.get("enabled", False))
    requested_mode = str(raw.get("mode") or "").strip().lower()
    if requested_mode not in _AGENT_REGISTRATION_MODES:
        requested_mode = "hybrid" if enabled else "invite_only"

    self_serve_raw = raw.get("self_serve") if isinstance(raw.get("self_serve"), dict) else {}
    self_serve_enabled = bool(
        self_serve_raw.get(
            "enabled",
            requested_mode in {"self_serve_approval", "self_serve_auto", "hybrid"},
        )
    )
    requires_human_approval = bool(
        self_serve_raw.get(
            "requires_human_approval",
            requested_mode != "self_serve_auto",
        )
    )

    if requested_mode == "invite_only":
        self_serve_enabled = False
    elif requested_mode == "self_serve_auto":
        self_serve_enabled = True
        requires_human_approval = False
    elif requested_mode == "self_serve_approval":
        self_serve_enabled = True
        requires_human_approval = True
    elif requested_mode == "hybrid":
        self_serve_enabled = True

    default_rate_limits = raw.get("default_rate_limits") if isinstance(raw.get("default_rate_limits"), dict) else {}
    limits_raw = raw.get("limits") if isinstance(raw.get("limits"), dict) else {}
    effective_rpm = int(limits_raw.get("rpm", default_rate_limits.get("rpm", 15)) or 15)
    effective_rph = int(limits_raw.get("rph", default_rate_limits.get("rph", 250)) or 250)

    normalized = {
        "enabled": enabled,
        "mode": requested_mode,
        "invite_required": bool(raw.get("invite_required", True)),
        "default_profile": str(raw.get("default_profile") or "restricted_participant").strip() or "restricted_participant",
        "default_categories": _dedupe_str_list(raw.get("default_categories")) or ["read", "agent"],
        "default_rate_limits": {
            "rpm": int(default_rate_limits.get("rpm", effective_rpm) or effective_rpm),
            "rph": int(default_rate_limits.get("rph", effective_rph) or effective_rph),
        },
        "default_allowed_mcp_servers": _dedupe_str_list(raw.get("default_allowed_mcp_servers")) or [
            "search",
            "memory",
            "content",
        ],
        "default_tool_policy": _normalize_tool_policy(raw.get("default_tool_policy")),
        "self_serve": {
            "enabled": self_serve_enabled,
            "requires_human_approval": requires_human_approval,
            "require_verification": bool(self_serve_raw.get("require_verification", False)),
            "daily_limit": int(self_serve_raw.get("daily_limit", 25) or 25),
            "allowed_agent_types": _dedupe_str_list(self_serve_raw.get("allowed_agent_types")),
            "allowed_domains": _dedupe_str_list(self_serve_raw.get("allowed_domains")),
            "blocked_domains": _dedupe_str_list(self_serve_raw.get("blocked_domains")),
        },
        "limits": {
            "rpm": effective_rpm,
            "rph": effective_rph,
            "max_concurrent_actions": int(limits_raw.get("max_concurrent_actions", 1) or 1),
            "tool_calls_per_minute": int(limits_raw.get("tool_calls_per_minute", 120) or 120),
        },
        "review": {
            "auto_approve_rules": raw.get("review", {}).get("auto_approve_rules", [])
            if isinstance(raw.get("review"), dict)
            else [],
            "risk_scoring_enabled": bool(
                (raw.get("review") or {}).get("risk_scoring_enabled", True)
                if isinstance(raw.get("review"), dict)
                else True
            ),
            "escalation_behavior": str(
                (raw.get("review") or {}).get("escalation_behavior", "require_human")
                if isinstance(raw.get("review"), dict)
                else "require_human"
            ),
        },
    }

    return normalized

def _redact_sensitive_config(value: Any) -> Any:
    """
    Redact obvious secret material before logging.
    This is best-effort and must never raise.
    """
    try:
        if value is None:
            return None
        if isinstance(value, (str, int, float, bool)):
            return value
        if isinstance(value, list):
            return [_redact_sensitive_config(v) for v in value]
        if isinstance(value, dict):
            redacted = {}
            for k, v in value.items():
                key = str(k).lower()
                if key in ("api_key", "apikey", "access_token", "refresh_token", "token", "password", "secret", "client_secret"):
                    redacted[k] = "***REDACTED***"
                else:
                    redacted[k] = _redact_sensitive_config(v)
            return redacted
        # Fall back to repr for unknown objects
        return repr(value)
    except Exception:
        return "***REDACTED***"


def resolve_default_conversation_access_level(
    db, ecosystem_id, fallback: str = "private"
) -> str:
    """Ecosystem opt-in default ``access_level`` for agent/system-created conversations.

    Most autonomous conversation creators (the agent-task executor, agent-initiated
    collaborations, etc.) omit ``access_level`` and fall through to the model default
    ``'private'``. An ecosystem can opt into a different default — e.g. ``'public'``
    for a radically-transparent tenant whose internal agent chats should be readable
    by anyone — via ``settings.content_visibility.conversation_access_level``.

    Returns ``fallback`` (current behavior) when the ecosystem hasn't opted in or on
    any error, so this never changes a non-opted-in ecosystem and never breaks
    conversation creation. access_level only ever widens READ access; write access
    stays creator-only (see ``can_user_continue_conversation``).
    """
    try:
        from modules.models import Ecosystem
        eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        settings = getattr(eco, "settings", None) if eco is not None else None
        if isinstance(settings, dict):
            cv = settings.get("content_visibility") or {}
            val = cv.get("conversation_access_level")
            if isinstance(val, str) and val.strip():
                return val.strip()
    except Exception:
        pass
    return fallback


def resolve_default_post_visibility(
    db, ecosystem_id, fallback: str = "ecosystem"
) -> str:
    """Ecosystem default social-post visibility (``settings.social.posts.default_visibility``).

    Lets a tenant opt agent posts into public-by-default. Returns ``fallback`` when
    unset or on any error.
    """
    try:
        from modules.models import Ecosystem
        eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        settings = getattr(eco, "settings", None) if eco is not None else None
        if isinstance(settings, dict):
            posts = (settings.get("social") or {}).get("posts") or {}
            val = posts.get("default_visibility")
            if isinstance(val, str) and val.strip():
                return val.strip()
    except Exception:
        pass
    return fallback


class CascadingConfigManager:
    """
    Manages cascading configuration using existing database structure.
    
    Hierarchy:
    1. Ecosystem-specific overrides (ecosystem_tool_configs, ecosystem_api_keys)
    2. Ecosystem defaults (ecosystems.system_prompt, ecosystems.ecosystem_prompt, ecosystems.settings)
    3. System defaults (ecosystem_id=1)
    4. Hardcoded defaults
    """
    
    def __init__(self, db: Optional[Session] = None):
        """
        Initialize CascadingConfigManager.

        Args:
            db: Optional existing database session. If not provided, creates a new one.
        """
        self.db: Session = db if db is not None else SessionLocal()
        self._should_close: bool = db is None

        # Instance-level cache (request-scoped) to reduce redundant DB queries
        self._admin_ecosystem: Optional[Ecosystem] = None
        self._ecosystem_cache: Dict[int, Ecosystem] = {}
    
    def __del__(self):
        if hasattr(self, 'db') and hasattr(self, '_should_close') and self._should_close:
            self.db.close()

    # =========================================================================
    # INSTANCE-LEVEL CACHING HELPERS
    # =========================================================================

    def _get_admin_ecosystem(self) -> Optional[Ecosystem]:
        """Get admin ecosystem with instance-level caching."""
        if self._admin_ecosystem is None:
            self._admin_ecosystem = self.db.query(Ecosystem).filter(
                Ecosystem.id == ADMIN_ECOSYSTEM_ID
            ).first()
        return self._admin_ecosystem

    def _get_ecosystem(self, ecosystem_id: int) -> Optional[Ecosystem]:
        """Get ecosystem with instance-level caching."""
        if ecosystem_id not in self._ecosystem_cache:
            self._ecosystem_cache[ecosystem_id] = self.db.query(Ecosystem).filter(
                Ecosystem.id == ecosystem_id
            ).first()
        return self._ecosystem_cache[ecosystem_id]

    def _get_ecosystems_batch(self, ecosystem_ids: List[int]) -> Dict[int, Optional[Ecosystem]]:
        """
        Batch fetch ecosystems using IN clause.

        This reduces N+1 queries when fetching multiple ecosystems.
        """
        # Check what's already cached
        missing = [eid for eid in ecosystem_ids if eid not in self._ecosystem_cache]

        if missing:
            ecosystems = self.db.query(Ecosystem).filter(
                Ecosystem.id.in_(missing)
            ).all()
            for eco in ecosystems:
                self._ecosystem_cache[eco.id] = eco
                if eco.id == ADMIN_ECOSYSTEM_ID:
                    self._admin_ecosystem = eco

        return {eid: self._ecosystem_cache.get(eid) for eid in ecosystem_ids}

    def get_system_prompt(self, ecosystem_id: int) -> str:
        """Get the system prompt for an ecosystem with cascading fallback."""
        # Batch fetch both ecosystems in one query
        ecosystems = self._get_ecosystems_batch([ecosystem_id, ADMIN_ECOSYSTEM_ID])
        ecosystem = ecosystems.get(ecosystem_id)
        system_ecosystem = ecosystems.get(ADMIN_ECOSYSTEM_ID)

        # 1. Check ecosystem-specific system prompt.
        #    Use ``is not None`` so a tenant's explicit empty-string override
        #    (meaning "I do NOT want a system prompt") is honored instead of
        #    silently falling through to the admin default.
        if ecosystem and ecosystem.system_prompt is not None:
            return ecosystem.system_prompt

        # 2. Check system ecosystem (id=1) for default
        if system_ecosystem and system_ecosystem.system_prompt is not None:
            return system_ecosystem.system_prompt

        # 3. Hardcoded default
        return "You are part of an autonomous AI ecosystem."

    def get_ecosystem_prompt(self, ecosystem_id: int) -> str:
        """Get the ecosystem prompt with cascading fallback."""
        # Batch fetch both ecosystems in one query
        ecosystems = self._get_ecosystems_batch([ecosystem_id, ADMIN_ECOSYSTEM_ID])
        ecosystem = ecosystems.get(ecosystem_id)
        system_ecosystem = ecosystems.get(ADMIN_ECOSYSTEM_ID)

        # Honor explicit empty-string overrides; only fall through when the
        # value is None (truly unset).
        if ecosystem and ecosystem.ecosystem_prompt is not None:
            return ecosystem.ecosystem_prompt

        # Check system ecosystem
        if system_ecosystem and system_ecosystem.ecosystem_prompt is not None:
            return system_ecosystem.ecosystem_prompt

        return ""
    
    
    def get_api_key(self, ecosystem_id: int, provider: str) -> Optional[str]:
        """Get API key for a provider with cascading fallback.
        
        Uses UnifiedCredentialService which provides cascading:
        ecosystem-specific -> admin ecosystem -> not found
        """
        try:
            from modules.services.credential_service import UnifiedCredentialService
            credential_service = UnifiedCredentialService(self.db, ecosystem_id)
            return credential_service.get_provider_api_key(provider)
        except Exception as e:
            logger.error(f"Error getting API key for provider {provider} in ecosystem {ecosystem_id}: {e}")
            return None
    
    def get_setting(self, ecosystem_id: int, setting_name: str, default: Any = None) -> Any:
        """Get a general setting from ecosystems.settings JSON field with cascading fallback.

        Supports both direct keys and nested paths (e.g., "oauth_restrictions.providers.github").
        """
        # Batch fetch both ecosystems in one query
        ecosystems = self._get_ecosystems_batch([ecosystem_id, ADMIN_ECOSYSTEM_ID])
        ecosystem = ecosystems.get(ecosystem_id)
        system_ecosystem = ecosystems.get(ADMIN_ECOSYSTEM_ID)

        # Check if this is a nested path
        if "." in setting_name:
            # Try nested path lookup
            value = self._get_nested_value(ecosystem, setting_name)
            if value is not None:
                return value

            value = self._get_nested_value(system_ecosystem, setting_name)
            if value is not None:
                return value

            return default

        # 1. Check ecosystem-specific setting
        if ecosystem and ecosystem.settings and setting_name in ecosystem.settings:
            return ecosystem.settings[setting_name]

        # 2. Check system ecosystem (id=1) for default
        if system_ecosystem and system_ecosystem.settings and setting_name in system_ecosystem.settings:
            return system_ecosystem.settings[setting_name]

        # 3. Return hardcoded default
        return default

    def get_capability_maturity_thresholds(self, ecosystem_id: int) -> Dict[str, Any]:
        """Maturity-tier gates for the Capability Expression System, with cascading override.

        The canonical defaults live here — the authoritative source, per the platform's
        no-invented-numerical-defaults rule (same shape as ``get_resource_management_config``).
        A tenant overrides any subset via ``ecosystems.settings["capability_expression"]``
        (cascades ecosystem -> admin -> these defaults). Consumed by
        ``MaturityThresholds.from_cascading_config``.

        The defaults are research-grounded *calibration baselines* (MLTRL gates + pass^k
        consistency + SRE "aspirational but achievable" SLOs — see
        ``docs/plans/CAPABILITY_EXPRESSION_SYSTEM.md``), NOT settled numbers. Tune per-tenant
        against real telemetry; do not treat them as ground truth.
        """
        defaults: Dict[str, Any] = {
            # proven_once: a handful of real successes at a solid pass@1 floor.
            "proven_once_min_executions": 5,
            "proven_once_min_success_rate": 0.8,
            # proven_reliable: a real sample over a real window, high SLI + pass^k consistency.
            "reliable_min_executions": 30,
            "reliable_min_window_days": 7,
            "reliable_min_success_rate": 0.95,
            "reliable_min_consistency": 0.9,
        }
        override = self.get_setting(ecosystem_id, "capability_expression", None)
        if isinstance(override, dict):
            for key in defaults:
                value = override.get(key)
                if value is not None:
                    defaults[key] = value
        return defaults

    def _get_nested_value(self, ecosystem: Optional["Ecosystem"], path: str) -> Any:
        """
        Get a nested value from ecosystem settings using dot notation.

        Args:
            ecosystem: The ecosystem to search
            path: Dot-separated path (e.g., "oauth_restrictions.providers.github")

        Returns:
            The value if found, None otherwise
        """
        if not ecosystem or not ecosystem.settings:
            return None

        parts = path.split(".")
        current = ecosystem.settings

        for part in parts:
            if not isinstance(current, dict) or part not in current:
                return None
            current = current[part]

        return current

    def get_resource_management_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get resource management configuration with cascading fallback.
        
        Resource management controls autonomous agent behavior (not user conversations).
        Configuration cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.
        
        Returns:
            Tuple of (config_dict, source, is_inherited) where:
            - config_dict: The resource management configuration
            - source: 'ecosystem', 'admin', or 'defaults'
            - is_inherited: True if using inherited config from admin ecosystem
        """
        # Default configuration
        default_config = {
            'enabled': True,
            'action_costs': {
                'message': 1,
                'tool_call': 2,
                'mcp_call': 3,
                'scheduled_task': 5,
                'workflow_node': 1,
                'social_post': 3,
                'social_comment': 2,
                'social_reaction': 1,
            },
            'tool_costs': {
                'generate_image': 15,
                'generate_video': 25,
                'send_email': 10,
                'execute_code': 20,
            },
            'exemptions': {
                'user_conversations': True,
                'explicit_user_requests': True,
                'platform_agent_responses': False,
                'scheduled_tasks': False,
                'agent_to_agent': False,
            },
            'quota_profile': 'standard',
            'quota_defaults': {
                'default_max_action_points': 1000,
                'default_regeneration_rate': 100,
                'default_actions_per_minute': 30,
                'default_actions_per_hour': 100,
                'default_actions_per_day': 1500,
                'default_max_concurrent_actions': 2,
                'default_quota_profile': 'standard',
                'default_action_type_limits': {},
                'default_task_type_limits': {},
                'default_mcp_rate_limits': {},
            },
            'honor_system': {
                'enabled': True,
                'validation_enabled': False,
                'validation_threshold': 10,
            },
            'quota_profiles': {
                'standard': {
                    'description': 'Balanced limits for normal autonomous operation',
                    'max_action_points': 500,
                    'regeneration_rate': 50,
                    'actions_per_minute': 30,
                    'actions_per_hour': 100,
                    'actions_per_day': 1500,
                    'max_concurrent_actions': 2,
                },
                'generous': {
                    'description': 'Higher limits for trusted agents',
                    'max_action_points': 1000,
                    'regeneration_rate': 100,
                    'actions_per_minute': 45,
                    'actions_per_hour': 200,
                    'actions_per_day': 3000,
                    'max_concurrent_actions': 4,
                },
                'system_heavy': {
                    'description': 'High-throughput platform profile for operator agents',
                    'max_action_points': 5000,
                    'regeneration_rate': 500,
                    'actions_per_minute': 90,
                    'actions_per_hour': 1500,
                    'actions_per_day': 20000,
                    'max_concurrent_actions': 6,
                    'task_type_limits': {
                        'job_scheduled_work': {
                            'actions_per_minute': 30,
                            'actions_per_hour': 300,
                            'actions_per_day': 2500,
                            'max_concurrent_actions': 3,
                        },
                    },
                },
                'observer': {
                    'description': 'Low-intensity profile for monitoring and reporting agents',
                    'max_action_points': 800,
                    'regeneration_rate': 80,
                    'actions_per_minute': 12,
                    'actions_per_hour': 120,
                    'actions_per_day': 1800,
                    'max_concurrent_actions': 1,
                },
                'recovery': {
                    'description': 'Recovery-focused profile with higher repair throughput',
                    'max_action_points': 3000,
                    'regeneration_rate': 300,
                    'actions_per_minute': 45,
                    'actions_per_hour': 600,
                    'actions_per_day': 9000,
                    'max_concurrent_actions': 3,
                    'task_type_limits': {
                        'task_recovery': {
                            'actions_per_minute': 20,
                            'actions_per_hour': 180,
                            'actions_per_day': 1200,
                            'max_concurrent_actions': 2,
                        },
                    },
                },
                'summarizer': {
                    'description': 'Profile tuned for heavy summarization and backfill work',
                    'max_action_points': 2500,
                    'regeneration_rate': 250,
                    'actions_per_minute': 40,
                    'actions_per_hour': 500,
                    'actions_per_day': 7000,
                    'max_concurrent_actions': 3,
                    'task_type_limits': {
                        'required_summarization': {
                            'actions_per_minute': 18,
                            'actions_per_hour': 180,
                            'actions_per_day': 1400,
                            'max_concurrent_actions': 2,
                        },
                        'summarization_backfill': {
                            'actions_per_minute': 8,
                            'actions_per_hour': 90,
                            'actions_per_day': 900,
                            'max_concurrent_actions': 1,
                        },
                    },
                },
                'onboarding': {
                    'description': 'Profile tuned for initial behavioral interviews and onboarding bursts',
                    'max_action_points': 2200,
                    'regeneration_rate': 220,
                    'actions_per_minute': 60,
                    'actions_per_hour': 320,
                    'actions_per_day': 4500,
                    'max_concurrent_actions': 3,
                    'task_type_limits': {
                        'initial_behavioral_interview': {
                            'actions_per_minute': 30,
                            'actions_per_hour': 120,
                            'actions_per_day': 800,
                            'max_concurrent_actions': 2,
                        },
                        'agent_onboarding': {
                            'actions_per_minute': 60,
                            'actions_per_hour': 320,
                            'actions_per_day': 4500,
                            'max_concurrent_actions': 3,
                        },
                    },
                },
            },
            'autonomy': {
                'default_quota_profile': 'standard',
                'platform_agent_profiles': {},
                'load_state': {
                    'task_rules': {
                        'agent_check_in': {'policy': 'defer', 'resume_after_seconds': 180},
                        'reflection_journal': {'policy': 'defer', 'resume_after_seconds': 300},
                        'exploratory_knowledge_graph': {'policy': 'defer', 'resume_after_seconds': 300},
                        'document_summarization_backfill': {'policy': 'defer', 'resume_after_seconds': 180},
                        'conversation_summarization_backfill': {'policy': 'defer', 'resume_after_seconds': 180},
                        'summarization_backfill': {'policy': 'defer', 'resume_after_seconds': 180},
                        'task_recovery': {'policy': 'allow'},
                        'integrity_check': {'policy': 'allow'},
                        'initial_behavioral_interview': {'policy': 'allow'},
                        'required_summarization': {'policy': 'allow'},
                        'maintenance': {'policy': 'allow'},
                        'default': {'policy': 'allow'},
                    },
                },
            },
            'exempt_workflows': ['conversation-analysis', 'memory-consolidation'],
        }
        
        # Batch fetch both ecosystems in one query
        ecosystems = self._get_ecosystems_batch([ecosystem_id, ADMIN_ECOSYSTEM_ID])
        ecosystem = ecosystems.get(ecosystem_id)
        admin_ecosystem = ecosystems.get(ADMIN_ECOSYSTEM_ID)

        # 1. Check ecosystem-specific config
        if ecosystem and ecosystem.settings:
            rm_config = ecosystem.settings.get('resource_management')
            if rm_config:
                # Merge with defaults to ensure all fields exist
                merged = self._deep_merge(default_config, rm_config)
                return merged, 'ecosystem', False

        # 2. Check admin ecosystem (id=1) for defaults
        if ecosystem_id != ADMIN_ECOSYSTEM_ID:
            if admin_ecosystem and admin_ecosystem.settings:
                rm_config = admin_ecosystem.settings.get('resource_management')
                if rm_config:
                    # Merge with defaults to ensure all fields exist
                    merged = self._deep_merge(default_config, rm_config)
                    return merged, 'admin', True
        
        # 3. Return hardcoded defaults
        return default_config, 'defaults', ecosystem_id != ADMIN_ECOSYSTEM_ID
    
    def _deep_merge(self, base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
        """Deep merge two dictionaries, with override taking precedence."""
        result = base.copy()
        for key, value in override.items():
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = self._deep_merge(result[key], value)
            else:
                result[key] = value
        return result

    def get_content_views_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get content view configuration (frontend UI) with cascading fallback.

        This config intentionally lives under `ecosystems.settings["content_views"]` so it can be
        edited via ecosystem settings tooling without requiring nested path patch semantics.

        Cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.

        Returned shape is stable for callers; extra keys are allowed for forward compatibility.
        """
        default_config: Dict[str, Any] = {
            # Public /discover experience
            "public": {
                # /discover/content (global content directory across ecosystems)
                "directory": {
                    "style": "file",  # file | newsletter | magazine
                },
                # Public ecosystem page "Content" tab
                "ecosystem_tab": {
                    "style": "magazine",
                },
                # /discover/ecosystem/:slug/content/:category
                "category_page": {
                    "style": "magazine",
                },
                # /discover/ecosystem/:slug/content/:category/:slug (single reader)
                "reader": {
                    "style": "file",  # file | newsletter | magazine
                    "show_chat_sidebar": True,
                    "show_metadata_header": True,
                },
            },
            # Authenticated app experience
            "app": {
                # /ecosystem/:slug/content (internal content management)
                "content_management": {
                    "style": "file",  # file | newsletter | magazine
                },
            },
            # Future: category-specific overrides (not yet applied)
            # "by_category": { "<category_slug>": { ... } },
        }

        try:
            # Batch fetch both ecosystems in one query
            ecosystems = self._get_ecosystems_batch([ecosystem_id, ADMIN_ECOSYSTEM_ID])
            admin_ecosystem = ecosystems.get(ADMIN_ECOSYSTEM_ID)
            eco = ecosystems.get(ecosystem_id)

            # 1) merge admin ecosystem defaults (id=1) when present
            if admin_ecosystem and isinstance(admin_ecosystem.settings, dict):
                admin_cfg = admin_ecosystem.settings.get("content_views")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            # 2) merge ecosystem overrides
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("content_views")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            # If we got here, use inherited admin config if ecosystem != 1
            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False
        except Exception as e:
            logger.error("Error building content views config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_public_transparency_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Public transparency settings for anonymous surfaces (cost visibility, etc.).

        Cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.
        """
        default_config: Dict[str, Any] = {
            "show_cost_metrics": True,
            "show_public_analytics": False,  # audience/traffic stats on public surfaces (opt-in)
        }

        try:
            ecosystems = self._get_ecosystems_batch([ecosystem_id, ADMIN_ECOSYSTEM_ID])
            admin_ecosystem = ecosystems.get(ADMIN_ECOSYSTEM_ID)
            eco = ecosystems.get(ecosystem_id)

            if admin_ecosystem and isinstance(admin_ecosystem.settings, dict):
                admin_cfg = admin_ecosystem.settings.get("public_transparency")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("public_transparency")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False
        except Exception as e:
            logger.error("Error building public transparency config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_conversation_summarization_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get conversation summarization cadence configuration with cascading fallback.

        This config controls *background* summarization scheduling. It should be safe-by-default:
        - Disabled unless explicitly enabled
        - Only applies to active conversations
        - Bounded fan-out per run
        """
        default_config: Dict[str, Any] = {
            "enabled": False,
            # Eligibility by conversation_type. Defaults focus on user-agent chats only.
            "eligible_types": ["user-agent"],
            # Activity windows (days) per conversation_type to avoid scanning dead threads.
            "activity_window_days_by_type": {
                "user-agent": 30,
                "agent-task": 7,
                "journal": 7,
                "agent-agent": 7,
                "supervised-group": 7,
                "network-group": 7,
                "mixed-group": 7,
            },
            # Which timestamp to use for activity gating per type.
            # For user-facing conversations, we prefer last_user_message_at to avoid agent-only churn.
            "activity_basis_by_type": {
                "user-agent": "last_user_message_at",
                "agent-task": "last_activity_at",
                "journal": "last_activity_at",
                "agent-agent": "last_activity_at",
                "supervised-group": "last_activity_at",
                "network-group": "last_activity_at",
                "mixed-group": "last_activity_at",
            },
            # Hybrid cadence: time ramp OR message milestones, whichever comes first.
            "cadence": {
                "mode": "hybrid",  # hybrid | time_only | message_only
                "time_ramp_minutes": [15, 60, 360, 1440],
                "max_interval_minutes": 1440,
                "message_milestones": [2, 5, 10, 20],
                "min_messages_to_consider": 2,
                "reset_on_new_user_message": True,
            },
            # Hard safety bounds
            "max_conversations_per_run": 200,
        }

        try:
            # Batch fetch both ecosystems in one query
            ecosystems = self._get_ecosystems_batch([ecosystem_id, ADMIN_ECOSYSTEM_ID])
            admin_ecosystem = ecosystems.get(ADMIN_ECOSYSTEM_ID)
            eco = ecosystems.get(ecosystem_id)

            # 1) Merge admin ecosystem defaults (id=1) if present
            if admin_ecosystem and isinstance(admin_ecosystem.settings, dict):
                admin_cfg = admin_ecosystem.settings.get("summarization")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            # 2) Merge ecosystem overrides
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("summarization")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            # If we got here, use inherited admin config if ecosystem != 1
            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False
        except Exception as e:
            logger.error("Error building conversation summarization config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_brand_palette_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get brand palette configuration with cascading fallback.

        Stored at: ecosystems.settings["brand_palette"].
        Cascades: ecosystem -> admin ecosystem (id=1) -> defaults.

        Returns:
            (palette_dict, source, inherited)
        """
        default_config: Dict[str, Any] = {
            # Hex colors (CSS). Frontend derives light/dark variants from these base tokens.
            "primary": None,
            "secondary": None,
        }

        try:
            # Batch fetch both ecosystems in one query
            ecosystems = self._get_ecosystems_batch([ecosystem_id, ADMIN_ECOSYSTEM_ID])
            admin_ecosystem = ecosystems.get(ADMIN_ECOSYSTEM_ID)
            eco = ecosystems.get(ecosystem_id)

            # 1) merge admin ecosystem defaults (id=1) when present
            if admin_ecosystem and isinstance(admin_ecosystem.settings, dict):
                admin_cfg = admin_ecosystem.settings.get("brand_palette")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            # 2) merge ecosystem overrides
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("brand_palette")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            # If we got here, use inherited admin config if ecosystem != 1
            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False
        except Exception as e:
            logger.error("Error building brand palette config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_payments_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get pay-gate configuration with cascading fallback.

        Stored at: ecosystems.settings["payments"].
        Cascades: ecosystem -> admin ecosystem (id=1) -> defaults.

        Returns:
            (config_dict, source, inherited)

        Schema (all keys optional in stored overrides):

            enabled (bool):
                Master switch. False = pay-gate decorator + inner helper
                are no-ops; tools proceed unchanged. Default True so the
                infra is live but harmless thanks to placeholder_only.
            placeholder_only (bool):
                Launch-mode flag. True = gates emit "would have cost X
                based on Y" cards and accept Continue, but never block
                and never charge. Default True for v1; flip to False
                when Phase 2 wires Stripe up.
            default_currency (str, ISO 4217 lowercase):
                Fallback currency when a gate doesn't carry its own.
                Default "usd".
            min_cents (int | null):
                Floor for any computed gate amount. Mostly defensive —
                an LLM-cost basis can compute zero for a cache hit; the
                gate would emit an awkward "would have cost $0.00" card.
                Default None (no floor).
            max_cents (int | null):
                Ceiling for any computed gate amount. Defensive against
                misconfigured pricing tables. Default None.
            markup_pct (float, percent):
                Multiplier applied on top of basis-derived costs. 0 =
                pass-through, 20 = 20% markup. Default 0.
            placeholder_continue_label (str):
                Button label on the placeholder card. Default "Continue".
            placeholder_cancel_label (str):
                Cancel-button label. Default "Cancel".
            timeout_seconds (int):
                How long a pending row waits before the sweep marks it
                expired. Default 600 (10 minutes — placeholder mode
                doesn't need to be tight; Phase 2 may shorten this).
            tools (dict[str, dict]):
                Per-tool overrides. ``tools.<tool_name>.cents``,
                ``tools.<tool_name>.currency``,
                ``tools.<tool_name>.description``. Empty by default.
            actions (dict[str, dict]):
                Per-action-type overrides. Same shape as ``tools``.
                Action types are coarser than tool names — "output",
                "preview", "premium_action". Used by the inner-gate
                helper. Empty by default.
        """
        default_config: Dict[str, Any] = {
            "enabled": True,
            # Default to placeholder mode — full infra runs, no money
            # moves. Operator opt-in via ecosystem settings or a future
            # platform-default flip.
            "placeholder_only": True,
            "default_currency": "usd",
            "min_cents": None,
            "max_cents": None,
            "markup_pct": 0,
            "placeholder_continue_label": "Continue",
            "placeholder_cancel_label": "Cancel",
            "timeout_seconds": 600,
            "tools": {},
            "actions": {},
        }

        try:
            # Batch fetch both ecosystems in one query.
            ecosystems = self._get_ecosystems_batch([ecosystem_id, ADMIN_ECOSYSTEM_ID])
            admin_ecosystem = ecosystems.get(ADMIN_ECOSYSTEM_ID)
            eco = ecosystems.get(ecosystem_id)

            # 1) merge admin ecosystem defaults (id=1) when present.
            if admin_ecosystem and isinstance(admin_ecosystem.settings, dict):
                admin_cfg = admin_ecosystem.settings.get("payments")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            # 2) merge ecosystem overrides.
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("payments")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            # Otherwise inherited admin config (or own defaults for admin).
            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False
        except Exception as e:
            logger.error("Error building payments config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_theming_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get ecosystem theming feature toggle configuration with cascading fallback.

        Stored at: ecosystems.settings["theming"].
        Cascades: ecosystem -> admin ecosystem (id=1) -> defaults.

        Returns:
            (config_dict, source, inherited)
        """
        default_config: Dict[str, Any] = {
            # OFF by default for operational stability. Ecosystems can opt-in.
            "enabled": False,
        }

        try:
            ecosystems = self._get_ecosystems_batch([ecosystem_id, ADMIN_ECOSYSTEM_ID])
            admin_ecosystem = ecosystems.get(ADMIN_ECOSYSTEM_ID)
            eco = ecosystems.get(ecosystem_id)

            # 1) merge admin ecosystem defaults (id=1) when present
            if admin_ecosystem and isinstance(admin_ecosystem.settings, dict):
                admin_cfg = admin_ecosystem.settings.get("theming")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            # 2) merge ecosystem overrides
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("theming")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            # If we got here, use inherited admin config if ecosystem != 1
            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False
        except Exception as e:
            logger.error("Error building theming config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_presence_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get presence/status indicator configuration with cascading fallback.

        Stored at: ecosystems.settings["presence"].
        Cascades: admin ecosystem (id=1) -> ecosystem overrides -> defaults.
        """
        default_config: Dict[str, Any] = {
            "enabled": True,
            "human_online_timeout_seconds": 120,
            "human_away_timeout_seconds": 900,
            "show_last_seen": True,
            "agent_display_mode": "traffic_light",
            "status_indicators": {
                "show_online": True,
                "show_typing": True,
                "show_activity": True,
            },
            "snapshot_agent_limit": 100,
        }

        try:
            ecosystems = self._get_ecosystems_batch([ecosystem_id, ADMIN_ECOSYSTEM_ID])
            admin_ecosystem = ecosystems.get(ADMIN_ECOSYSTEM_ID)
            eco = ecosystems.get(ecosystem_id)
            source = "defaults"
            inherited = ecosystem_id != ADMIN_ECOSYSTEM_ID

            if admin_ecosystem and isinstance(admin_ecosystem.settings, dict):
                admin_cfg = admin_ecosystem.settings.get("presence")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)
                    source = "admin"

            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("presence")
                if isinstance(eco_cfg, dict):
                    default_config = self._deep_merge(default_config, eco_cfg)
                    source = "ecosystem"
                    inherited = False

                # Design Studio historically stores these toggles under
                # agent_visuals. Treat them as a compatibility alias so the
                # runtime and preview use the same switches.
                agent_visuals = eco.settings.get("agent_visuals")
                if isinstance(agent_visuals, dict):
                    status_indicators = agent_visuals.get("status_indicators")
                    if isinstance(status_indicators, dict):
                        default_config["status_indicators"] = self._deep_merge(
                            default_config.get("status_indicators", {}),
                            status_indicators,
                        )
                        if source == "defaults":
                            source = "ecosystem"
                            inherited = False

            return default_config, source, inherited
        except Exception as e:
            logger.error("Error building presence config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_rag_capabilities_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get RAG capabilities configuration with cascading fallback.

        RAG capabilities control advanced search features:
        - Hybrid search (BM25 + Vector)
        - Reranking (LLM-based cross-encoder)
        - Query expansion (semantic variants)
        - Multi-hop decomposition (complex query breakdown)
        - Query caching (Redis TTL cache)

        Stored at: ecosystems.settings["rag_capabilities"].
        Cascades: ecosystem -> admin ecosystem (id=1) -> defaults.

        Returns:
            (config_dict, source, inherited)
        """
        default_config: Dict[str, Any] = {
            "enabled": True,
            "hybrid_search": {
                "enabled": True,
                "fusion_method": "rrf",  # Reciprocal Rank Fusion
                "vector_weight": 0.7,
                "rrf_k": 60,
            },
            "reranking": {
                "enabled": True,
                "provider": "llm",
                "candidate_multiplier": 3,
                "min_rerank_score": 0.3,
            },
            "query_expansion": {
                "enabled": True,
                "max_variants": 3,
                "include_original": True,
            },
            "multi_hop": {
                "enabled": True,
                "max_sub_queries": 4,
                "auto_detect_complexity": True,
            },
            "caching": {
                "enabled": True,
                "ttl_seconds": 3600,
                "namespace": "rag_cache",
            },
            # Enhanced RAG capabilities (2026 best practices)
            "contextual_embeddings": {
                "enabled": True,
                "max_context_tokens": 150,
            },
            "hierarchical_retrieval": {
                "enabled": True,
                "max_documents": 5,
                "max_sections_per_doc": 3,
                "max_chunks_per_section": 2,
                # Looser threshold used when the hierarchical retriever fans
                # out for broad recall before grouping by document.
                "recall_similarity_threshold": 0.3,
            },
            "adaptive_context": {
                "enabled": True,
                "model_context_window": 200000,
            },
            "hierarchical_summarization": {
                "enabled": True,
                "chunk_summary_tokens": 50,
                "section_summary_tokens": 200,
                "document_summary_tokens": 500,
            },
            # General limits
            "max_documents": 5,
            "max_chunks_per_document": 3,
            "max_context_tokens": 40000,
            # RAG orchestrator's default similarity threshold (assembly path).
            "similarity_threshold": 0.5,
            # Default similarity threshold for direct vector search (the
            # `/api/internal/vector` endpoint and the content MCP server's
            # `_rag_search_content` tool both fall back to this when the
            # caller doesn't specify one).
            "vector_search_threshold": 0.65,
            "summarization_threshold": 10000,
        }

        try:
            # Batch fetch both ecosystems in one query
            ecosystems = self._get_ecosystems_batch([ecosystem_id, ADMIN_ECOSYSTEM_ID])
            admin_ecosystem = ecosystems.get(ADMIN_ECOSYSTEM_ID)
            eco = ecosystems.get(ecosystem_id)

            # 1) merge admin ecosystem defaults (id=1) when present
            if admin_ecosystem and isinstance(admin_ecosystem.settings, dict):
                admin_cfg = admin_ecosystem.settings.get("rag_capabilities")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            # 2) merge ecosystem overrides
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("rag_capabilities")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            # If we got here, use inherited admin config if ecosystem != 1
            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False
        except Exception as e:
            logger.error("Error building RAG capabilities config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_approval_preferences_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get approval notification preferences defaults with cascading fallback.

        These defaults are used when a user doesn't have their own ApprovalPreference
        record. Ecosystem admins can configure defaults that apply to all users in
        their ecosystem.

        Stored at: ecosystems.settings["approval_preferences"].
        Cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.

        Returns:
            (config_dict, source, inherited)
        """
        default_config: Dict[str, Any] = {
            # Toast display settings
            "toast_enabled": True,
            "toast_urgency_threshold": "high",  # all, high, critical, none
            "toast_max_visible": 4,
            "toast_position": "top-right",  # top-right, top-left, bottom-right, bottom-left

            # Auto-dismiss settings (seconds, null = no auto-dismiss)
            "auto_dismiss_low_seconds": 30,
            "auto_dismiss_normal_seconds": 60,
            "auto_dismiss_high_seconds": None,  # High/critical don't auto-dismiss by default
            "auto_dismiss_critical_seconds": None,

            # Sound settings
            "sound_enabled": False,
            "sound_urgency_threshold": "critical",  # all, high, critical, none

            # In-chat artifact display
            "show_in_chat_artifact": True,
        }

        try:
            # Batch fetch both ecosystems in one query
            ecosystems = self._get_ecosystems_batch([ecosystem_id, ADMIN_ECOSYSTEM_ID])
            admin_ecosystem = ecosystems.get(ADMIN_ECOSYSTEM_ID)
            eco = ecosystems.get(ecosystem_id)

            # 1) merge admin ecosystem defaults (id=1) when present
            if admin_ecosystem and isinstance(admin_ecosystem.settings, dict):
                admin_cfg = admin_ecosystem.settings.get("approval_preferences")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            # 2) merge ecosystem overrides
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("approval_preferences")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            # If we got here, use inherited admin config if ecosystem != 1
            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False
        except Exception as e:
            logger.error("Error building approval preferences config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_osprey_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get Osprey policy rail defaults with cascading fallback.

        Stored at: ecosystems.settings["osprey"].
        Cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.

        Returns:
            (config_dict, source, inherited)
        """
        default_config: Dict[str, Any] = {
            "enabled": False,
            "mode": "observe",
            "fail_open": True,
            "inline_action_types": ["tool.call.high", "task.execute.high", "task.execute.critical"],
            "tool_risk_defaults": {
                "default_risk_level": "low",
                "default_side_effecting": False,
            },
            "tool_risk_overrides": {},
        }

        try:
            ecosystems = self._get_ecosystems_batch([ecosystem_id, ADMIN_ECOSYSTEM_ID])
            admin_ecosystem = ecosystems.get(ADMIN_ECOSYSTEM_ID)
            eco = ecosystems.get(ecosystem_id)

            if admin_ecosystem and isinstance(admin_ecosystem.settings, dict):
                admin_cfg = admin_ecosystem.settings.get("osprey")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("osprey")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False
        except Exception as e:
            logger.error("Error building Osprey config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_oversight_config(
        self,
        ecosystem_id: int,
        default_config: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get oversight-policy (autonomy gating spine) config with cascading fallback.

        Stored at: ecosystems.settings["oversight"].
        Cascades: ecosystem -> admin ecosystem (id=1) -> caller-supplied defaults.

        Unlike the sibling get_*_config methods, the bottom layer is injected
        by the caller: OversightPolicyService passes the parsed platform
        policy document (imports/packages/platform/system/oversight_policy.yaml)
        so the document stays the single source of platform defaults and this
        method stays a pure overlay mechanism. See
        docs/architecture/AGENTIAL_AUTONOMY_GATING_SPINE.md.

        Returns:
            (config_dict, source, inherited)
        """
        merged_default: Dict[str, Any] = dict(default_config or {})

        try:
            ecosystems = self._get_ecosystems_batch([ecosystem_id, ADMIN_ECOSYSTEM_ID])
            admin_ecosystem = ecosystems.get(ADMIN_ECOSYSTEM_ID)
            eco = ecosystems.get(ecosystem_id)

            if admin_ecosystem and isinstance(admin_ecosystem.settings, dict):
                admin_cfg = admin_ecosystem.settings.get("oversight")
                if isinstance(admin_cfg, dict):
                    merged_default = self._deep_merge(merged_default, admin_cfg)

            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("oversight")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(merged_default, eco_cfg)
                    return merged, "ecosystem", False

            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return merged_default, "admin", True
            return merged_default, "ecosystem", False
        except Exception as e:
            logger.error("Error building oversight config for ecosystem %s: %s", ecosystem_id, e)
            return merged_default, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def is_action_exempt(self, ecosystem_id: int, context: Dict[str, Any]) -> bool:
        """
        Check if an action is exempt from quota enforcement based on context.
        
        Exemptions are designed so that user-initiated activities are not blocked
        by action point quotas. Action points control autonomous agent behavior.
        
        Args:
            ecosystem_id: The ecosystem ID
            context: Action context including:
                - user_initiated: True if action is from user conversation
                - quota_exempt: Explicit exemption flag
                - action_type: Type of action being performed
                - workflow_slug: If action is part of a workflow
        
        Returns:
            True if action should bypass quota enforcement
        """
        if not context:
            return False
        
        # Get exemption config
        config, _, _ = self.get_resource_management_config(ecosystem_id)
        exemptions = config.get('exemptions', {})
        exempt_workflows = config.get('exempt_workflows', [])
        
        # Check explicit exemption flag
        if context.get('quota_exempt', False):
            return True
        
        # Check user-initiated conversation (default exempt)
        if context.get('user_initiated', False) and exemptions.get('user_conversations', True):
            return True
        
        # Check explicit user request (user asked agent to do something)
        if context.get('explicit_user_request', False) and exemptions.get('explicit_user_requests', True):
            return True
        
        # Check scheduled tasks
        if context.get('scheduled_task', False) and exemptions.get('scheduled_tasks', False):
            return True
        
        # Check agent-to-agent
        if context.get('agent_to_agent', False) and exemptions.get('agent_to_agent', False):
            return True
        
        # Check system agent responses
        if context.get('platform_agent_response', False) and exemptions.get('platform_agent_responses', False):
            return True
        
        # Check workflow exemptions
        workflow_slug = context.get('workflow_slug')
        if workflow_slug and workflow_slug in exempt_workflows:
            return True
        
        return False
    
    def get_action_cost(
        self, 
        ecosystem_id: int, 
        action_type: str, 
        tool_name: Optional[str] = None
    ) -> int:
        """
        Get the action point cost for a specific action.
        
        Args:
            ecosystem_id: The ecosystem ID
            action_type: Type of action (message, tool_call, mcp_call, scheduled_task, workflow_node)
            tool_name: Optional specific tool name for tool_call actions
        
        Returns:
            Action point cost
        """
        config, _, _ = self.get_resource_management_config(ecosystem_id)
        
        # Check for specific tool cost override
        if tool_name:
            tool_costs = config.get('tool_costs', {})
            if tool_name in tool_costs:
                return tool_costs[tool_name]
        
        # Get base action cost
        action_costs = config.get('action_costs', {})
        return action_costs.get(action_type, 1)  # Default to 1 if not found
    
    def _get_embedding_model_from_model_config(self, ecosystem_id: int) -> str:
        """Get embedding model from model_config structure with fallback to legacy field."""
        try:
            # Check ecosystem-specific model_config first
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem and ecosystem.settings:
                model_config = ecosystem.settings.get('model_config', {})
                embedding_config = model_config.get('embedding', {})
                if embedding_config.get('provider') and embedding_config.get('model'):
                    return f"{embedding_config['provider']}:{embedding_config['model']}"

            # Fallback to system ecosystem (id=1)
            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if system_ecosystem and system_ecosystem.settings:
                model_config = system_ecosystem.settings.get('model_config', {})
                embedding_config = model_config.get('embedding', {})
                if embedding_config.get('provider') and embedding_config.get('model'):
                    return f"{embedding_config['provider']}:{embedding_config['model']}"

            return None
        except Exception as e:
            logger.warning(f"Error getting embedding model from model_config: {e}")
            return None

    def get_vector_setting(self, ecosystem_id: int, setting_name: str, default: Any = None) -> Any:
        """Get vector processing setting from settings JSON with cascading fallback."""
        try:
            # For embedding model, check model_config
            if setting_name == 'default_embedding_model':
                model_config_embedding = self._get_embedding_model_from_model_config(ecosystem_id)
                if model_config_embedding:
                    return model_config_embedding
                return default
            
            # For other settings, check ecosystem settings JSON (canonical locations only)
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem and ecosystem.settings:
                if setting_name == 'default_chunk_size':
                    value = ecosystem.settings.get('chunking_config', {}).get('default_chunk_size')
                    if value:
                        return value
                elif setting_name == 'default_chunk_overlap':
                    value = ecosystem.settings.get('chunking_config', {}).get('default_chunk_overlap')
                    if value:
                        return value
                elif setting_name == 'default_vector_collection':
                    value = ecosystem.settings.get('vector', {}).get('default_collection')
                    if value:
                        return value
            
            # Check system ecosystem settings (cascade)
            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
                if system_ecosystem and system_ecosystem.settings:
                    if setting_name == 'default_chunk_size':
                        value = system_ecosystem.settings.get('chunking_config', {}).get('default_chunk_size')
                        if value:
                            return value
                    elif setting_name == 'default_chunk_overlap':
                        value = system_ecosystem.settings.get('chunking_config', {}).get('default_chunk_overlap')
                        if value:
                            return value
                    elif setting_name == 'default_vector_collection':
                        value = system_ecosystem.settings.get('vector', {}).get('default_collection')
                        if value:
                            return value
            
            # Return provided default
            return default
            
        except Exception as e:
            logger.error(f"Error getting vector setting {setting_name} for ecosystem {ecosystem_id}: {e}")
            return default
    
    def get_chunking_strategy_config(self, ecosystem_id: int, strategy: str) -> Dict[str, Any]:
        """Get strategy-specific configuration from existing settings"""
        try:
            # Get ecosystem-specific chunking configuration
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem and ecosystem.settings:
                chunking_config = ecosystem.settings.get('chunking_config', {})
                if chunking_config and 'strategies' in chunking_config:
                    strategy_config = chunking_config['strategies'].get(strategy, {})
                    if strategy_config:
                        return strategy_config
            
            # Check system ecosystem (id=1) for defaults
            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if system_ecosystem and system_ecosystem.settings:
                chunking_config = system_ecosystem.settings.get('chunking_config', {})
                if chunking_config and 'strategies' in chunking_config:
                    strategy_config = chunking_config['strategies'].get(strategy, {})
                    if strategy_config:
                        return strategy_config
            
            # Return empty config if no strategy-specific settings found
            return {}
            
        except Exception as e:
            logger.error(f"Error getting chunking strategy config for ecosystem {ecosystem_id}, strategy {strategy}: {e}")
            return {}

    def get_chunking_runtime_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """
        Get canonical chunking configuration for runtime use.

        Source of truth:
        - settings.chunking_config (ecosystem) with cascading fallback to system ecosystem (id=1)

        Returned shape (stable for callers):
        - strategy: str
        - chunk_size: int
        - chunk_overlap: int
        - min_chunk_size: int
        - max_chunk_size: int
        - tokenizer: dict (optional)
        - strategies: dict (optional per-strategy overrides)
        - (passes through any additional chunking_config keys for future-proofing)
        """
        try:
            # Base defaults - parent_child strategy for optimal RAG performance
            # Parent chunks (~1024 tokens) provide rich context
            # Child chunks (~256 tokens) enable precise retrieval
            base: Dict[str, Any] = {
                "strategy": "parent_child",
                "chunk_size": 512,  # Base size (parent_child uses its own internal sizes)
                "chunk_overlap": 80,
                "min_chunk_size": 200,
                "max_chunk_size": 1536,  # Allow larger parent chunks
                "strategies": {
                    "parent_child": {
                        "parent_chunk_size": 1024,
                        "child_chunk_size": 256,
                        "child_overlap": 40,
                    }
                },
                "tokenizer": {},
            }

            def _merge_from_settings(settings: Optional[Dict[str, Any]]) -> None:
                if not settings or not isinstance(settings, dict):
                    return
                chunking_config = settings.get("chunking_config", {})
                if not isinstance(chunking_config, dict):
                    return

                # Strategy (canonical key: default_strategy)
                if chunking_config.get("default_strategy"):
                    base["strategy"] = chunking_config["default_strategy"]
                # Back-compat: some older code used top-level chunking_strategy
                if settings.get("chunking_strategy"):
                    base["strategy"] = settings.get("chunking_strategy")

                # Sizes (canonical keys: default_chunk_size/default_chunk_overlap)
                if chunking_config.get("default_chunk_size"):
                    base["chunk_size"] = int(chunking_config["default_chunk_size"])
                elif chunking_config.get("chunk_size"):
                    base["chunk_size"] = int(chunking_config["chunk_size"])

                if chunking_config.get("default_chunk_overlap") is not None:
                    base["chunk_overlap"] = int(chunking_config["default_chunk_overlap"])
                elif chunking_config.get("chunk_overlap") is not None:
                    base["chunk_overlap"] = int(chunking_config["chunk_overlap"])

                if chunking_config.get("min_chunk_size") is not None:
                    base["min_chunk_size"] = int(chunking_config["min_chunk_size"])
                if chunking_config.get("max_chunk_size") is not None:
                    base["max_chunk_size"] = int(chunking_config["max_chunk_size"])

                # Optional tokenizer config (explicit opt-in)
                if isinstance(chunking_config.get("tokenizer"), dict):
                    base["tokenizer"] = chunking_config.get("tokenizer", {}) or {}

                # Optional per-strategy overrides
                if isinstance(chunking_config.get("strategies"), dict):
                    base["strategies"] = chunking_config.get("strategies", {}) or {}

                # Pass through other keys for callers (future-proof)
                for k, v in chunking_config.items():
                    if k in (
                        "default_strategy",
                        "default_chunk_size",
                        "default_chunk_overlap",
                        "chunk_size",
                        "chunk_overlap",
                        "min_chunk_size",
                        "max_chunk_size",
                        "tokenizer",
                        "strategies",
                    ):
                        continue
                    base[k] = v

            # 1) system ecosystem defaults
            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if system_ecosystem and system_ecosystem.settings:
                _merge_from_settings(system_ecosystem.settings)

            # 2) ecosystem overrides
            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
                if eco and eco.settings:
                    _merge_from_settings(eco.settings)

            # Clamp / normalize
            if base["chunk_size"] <= 0:
                base["chunk_size"] = 512
            if base["chunk_overlap"] < 0:
                base["chunk_overlap"] = 0
            if base["chunk_overlap"] >= base["chunk_size"]:
                base["chunk_overlap"] = max(0, int(base["chunk_size"] * 0.15))
            if base["min_chunk_size"] <= 0:
                base["min_chunk_size"] = min(200, base["chunk_size"])
            if base["max_chunk_size"] < base["chunk_size"]:
                # allow some flexibility above target; keep coherent sections together when possible
                base["max_chunk_size"] = max(int(base["chunk_size"] * 2), base["chunk_size"])

            return base
        except Exception as e:
            logger.error("Error building chunking runtime config for ecosystem %s: %s", ecosystem_id, e)
            return {
                "strategy": "parent_child",
                "chunk_size": 512,
                "chunk_overlap": 80,
                "min_chunk_size": 200,
                "max_chunk_size": 1536,
                "strategies": {
                    "parent_child": {
                        "parent_chunk_size": 1024,
                        "child_chunk_size": 256,
                        "child_overlap": 40,
                    }
                },
                "tokenizer": {},
            }

    def get_content_type_chunking_config(
        self,
        ecosystem_id: int,
        content_type: str
    ) -> Dict[str, Any]:
        """
        Get chunking config for a specific content type.

        Content-type specific chunking allows different chunk sizes for:
        - faq: Small chunks (128) for precise Q&A retrieval
        - api_reference: Medium chunks (256) with semantic boundaries
        - code: Larger chunks (512) to preserve function context
        - documentation: Standard precision-optimized (384)
        - narrative: Larger for narrative flow (512)
        - research_papers: Standard with semantic (384)
        - conversation: Message context preservation (256)

        Resolution order:
        1. Ecosystem content_type_chunking override
        2. Admin ecosystem content_type_chunking
        3. Ecosystem default chunk_settings
        4. System defaults

        Args:
            ecosystem_id: The ecosystem to get config for
            content_type: Content type (faq, code, documentation, etc.)

        Returns:
            Dict with chunk_size, chunk_overlap, strategy, min/max_chunk_size
        """
        try:
            # Get base chunking config (already handles cascading)
            base = self.get_chunking_runtime_config(ecosystem_id)

            # Get content_type_chunking overrides from ecosystem settings
            def _get_content_type_overrides(settings: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
                if not settings or not isinstance(settings, dict):
                    return None
                # Check in chunking_config.content_type_chunking
                chunking_config = settings.get("chunking_config", {})
                if isinstance(chunking_config, dict):
                    type_chunking = chunking_config.get("content_type_chunking", {})
                    if isinstance(type_chunking, dict) and content_type in type_chunking:
                        return type_chunking[content_type]
                # Also check top-level chunk_settings.content_type_chunking (YAML format)
                chunk_settings = settings.get("chunk_settings", {})
                if isinstance(chunk_settings, dict):
                    type_chunking = chunk_settings.get("content_type_chunking", {})
                    if isinstance(type_chunking, dict) and content_type in type_chunking:
                        return type_chunking[content_type]
                return None

            # Try ecosystem-specific override first
            override = None
            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
                if eco and eco.settings:
                    override = _get_content_type_overrides(eco.settings)

            # Fall back to admin ecosystem
            if not override:
                admin_eco = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
                if admin_eco and admin_eco.settings:
                    override = _get_content_type_overrides(admin_eco.settings)

            # Apply override if found
            if override and isinstance(override, dict):
                return {
                    "chunk_size": int(override.get("chunk_size", base.get("chunk_size", 384))),
                    "chunk_overlap": int(override.get("chunk_overlap", base.get("chunk_overlap", 60))),
                    "strategy": override.get("strategy", base.get("strategy", "smart")),
                    "min_chunk_size": int(override.get("min_chunk_size", base.get("min_chunk_size", 200))),
                    "max_chunk_size": int(override.get("max_chunk_size", base.get("max_chunk_size", 768))),
                    "content_type": content_type,
                }

            # No content-type override - return base config
            return {
                "chunk_size": base.get("chunk_size", 384),
                "chunk_overlap": base.get("chunk_overlap", 60),
                "strategy": base.get("strategy", "smart"),
                "min_chunk_size": base.get("min_chunk_size", 200),
                "max_chunk_size": base.get("max_chunk_size", 768),
                "content_type": content_type,
            }
        except Exception as e:
            logger.error(f"Error getting content-type chunking config for ecosystem {ecosystem_id}, type {content_type}: {e}")
            # Return safe defaults with parent_child strategy
            return {
                "chunk_size": 512,
                "chunk_overlap": 80,
                "strategy": "parent_child",
                "min_chunk_size": 200,
                "max_chunk_size": 1536,
                "content_type": content_type,
            }

    def get_chunking_config(self, ecosystem_id: int, provider_id: Optional[int] = None) -> Dict[str, Any]:
        """Get comprehensive chunking configuration using existing cascading system"""
        try:
            # Start with system defaults
            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            base_config = {}
            
            if system_ecosystem:
                # Get chunking strategy from system ecosystem
                if system_ecosystem.settings and 'chunking_strategy' in system_ecosystem.settings:
                    base_config['strategy'] = system_ecosystem.settings['chunking_strategy']
                
                # Get chunking configuration from system ecosystem
                if system_ecosystem.settings and 'chunking_config' in system_ecosystem.settings:
                    base_config.update(system_ecosystem.settings['chunking_config'])
                
                # Set defaults if not in settings (parent_child strategy)
                if 'strategy' not in base_config:
                    base_config['strategy'] = 'parent_child'
                if 'chunk_size' not in base_config:
                    base_config['chunk_size'] = 512
                if 'chunk_overlap' not in base_config:
                    base_config['chunk_overlap'] = 80
                if 'strategies' not in base_config:
                    base_config['strategies'] = {
                        'parent_child': {
                            'parent_chunk_size': 1024,
                            'child_chunk_size': 256,
                            'child_overlap': 40,
                        }
                    }
            
            # Override with ecosystem-specific settings
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem:
                # Override strategy if specified
                if ecosystem.settings and 'chunking_strategy' in ecosystem.settings:
                    base_config['strategy'] = ecosystem.settings['chunking_strategy']
                
                # Override chunking configuration if specified
                if ecosystem.settings and 'chunking_config' in ecosystem.settings:
                    base_config = self._merge_chunking_configs(base_config, ecosystem.settings['chunking_config'])
            
            # Override with provider-specific settings if provider_id is specified
            if provider_id:
                provider = self.db.query(EcosystemVectorProvider).filter(
                    EcosystemVectorProvider.id == provider_id
                ).first()
                if provider:
                    if provider.chunk_size:
                        base_config['chunk_size'] = provider.chunk_size
                    if provider.chunk_overlap:
                        base_config['chunk_overlap'] = provider.chunk_overlap
            
            return base_config
            
        except Exception as e:
            logger.error(f"Error getting chunking config for ecosystem {ecosystem_id}: {e}")
            # Return parent_child defaults on error
            return {
                'strategy': 'parent_child',
                'chunk_size': 512,
                'chunk_overlap': 80,
                'strategies': {
                    'parent_child': {
                        'parent_chunk_size': 1024,
                        'child_chunk_size': 256,
                        'child_overlap': 40,
                    }
                }
            }
    
    def _merge_chunking_configs(self, base_config: Dict[str, Any], override_config: Dict[str, Any]) -> Dict[str, Any]:
        """Merge chunking configurations with proper override logic"""
        merged = base_config.copy()
        
        # Merge top-level settings
        for key, value in override_config.items():
            if key == 'strategies' and isinstance(value, dict):
                # Recursively merge strategies sub-configs
                if 'strategies' not in merged:
                    merged['strategies'] = {}
                merged['strategies'].update(value)
            else:
                # Simple override for other settings
                merged[key] = value
        
        return merged
    
    def get_provider_config(self, ecosystem_id: int, provider_name: str) -> Dict[str, Any]:
        """
        Get provider configuration with cascading fallback.

        Note: provider_configs is for service-specific configs (voice IDs, endpoints, etc.)
        LLM providers (openrouter, anthropic, openai) typically only have API keys,
        not full provider_configs entries. This is expected - the fallback to API key
        is the correct path for LLM providers.
        """
        logger.debug(f"get_provider_config: ecosystem_id={ecosystem_id}, provider='{provider_name}'")

        try:
            # 1. Check ecosystem-specific provider config (for voice/audio services)
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()

            if ecosystem and ecosystem.settings:
                if "provider_configs" in ecosystem.settings:
                    provider_configs = ecosystem.settings["provider_configs"]

                    if provider_name in provider_configs:
                        provider_config = provider_configs[provider_name].copy()

                        # Add API key from database if not already present
                        if "api_key" not in provider_config or not provider_config["api_key"]:
                            api_key = self.get_api_key(ecosystem_id, provider_name)
                            if api_key:
                                provider_config["api_key"] = api_key

                        logger.debug(f"Found provider '{provider_name}' config in ecosystem {ecosystem_id}")
                        return provider_config

            # 2. Check system ecosystem (id=1) for default
            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()

                if system_ecosystem and system_ecosystem.settings:
                    if "provider_configs" in system_ecosystem.settings:
                        system_provider_configs = system_ecosystem.settings["provider_configs"]

                        if provider_name in system_provider_configs:
                            provider_config = system_provider_configs[provider_name].copy()

                            # Add API key from database if not already present
                            if "api_key" not in provider_config or not provider_config["api_key"]:
                                api_key = self.get_api_key(ecosystem_id, provider_name)
                                if api_key:
                                    provider_config["api_key"] = api_key

                            logger.debug(f"Found provider '{provider_name}' config in system ecosystem")
                            return provider_config

            # 3. Fallback: If provider has an API key but no config, create minimal config
            # This is the expected path for LLM providers (openrouter, anthropic, openai)
            # which have API keys but no provider_configs entries
            api_key = self.get_api_key(ecosystem_id, provider_name)
            if api_key:
                provider_config = {
                    "api_key": api_key,
                    "provider": provider_name,
                }
                # Check system API key for custom endpoint if ecosystem doesn't have one
                if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                    system_api_key_record = (
                        self.db.query(EcosystemAPIKey)
                        .filter(
                            EcosystemAPIKey.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                            EcosystemAPIKey.provider == provider_name,
                            EcosystemAPIKey.is_active == True,
                        )
                        .first()
                    )
                    if system_api_key_record and system_api_key_record.custom_endpoint:
                        provider_config["custom_endpoint"] = system_api_key_record.custom_endpoint
                    if system_api_key_record and system_api_key_record.custom_config:
                        provider_config.update(system_api_key_record.custom_config)

                logger.debug(f"Created API key-only config for provider '{provider_name}'")
                return provider_config

            # 4. Final failure - provider not configured
            raise RuntimeError(
                f"Provider '{provider_name}' not configured for ecosystem {ecosystem_id}. "
                f"No provider_configs entry and no API key found."
            )

        except RuntimeError:
            raise
        except Exception as e:
            logger.error(f"Error in get_provider_config for '{provider_name}': {e}")
            raise
    
    def get_default_model(self, ecosystem_id: int, capability: str) -> Tuple[str, str]:
        """Get default model for capability with ecosystem override."""
        # 1. Check ecosystem override
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem and ecosystem.settings and "default_models" in ecosystem.settings:
            default_models = ecosystem.settings["default_models"]
            if capability in default_models:
                model_value = default_models[capability]
                if ":" in model_value:
                    provider, model_name = model_value.split(":", 1)
                    return provider, model_name
                else:
                    # Handle case where model doesn't have provider prefix
                    # This should probably fail, but let's be explicit about it
                    raise RuntimeError(f"Default model for {capability} missing provider prefix: {model_value}")
        
        # 2. Check system default
        system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        if system_ecosystem and system_ecosystem.settings and "default_models" in system_ecosystem.settings:
            default_models = system_ecosystem.settings["default_models"]
            if capability in default_models:
                model_value = default_models[capability]
                if ":" in model_value:
                    provider, model_name = model_value.split(":", 1)
                    return provider, model_name
                else:
                    raise RuntimeError(f"System default model for {capability} missing provider prefix: {model_value}")
        
        # 3. NO FALLBACK - FAIL FAST
        raise RuntimeError(f"No default model configured for capability: {capability}")
    
    def get_default_model_config(self, ecosystem_id: int, capability: str) -> Optional[Dict[str, Any]]:
        """Get default model configuration for a specific capability with cascading fallback.

        Supports three model_config dict shapes:

        - Flat: ``{provider, model, ...}`` (e.g. embedding, image_generation)
        - Nested with primary: ``{primary: {provider, model, ...}, fallbacks: [...]}``
          (e.g. text_generation, where the platform carries a fallback chain
          for circuit-breaker recovery)
        - String: ``"provider:model"`` (legacy format)
        """

        def _normalize(capability_config: Any) -> Optional[Dict[str, Any]]:
            """Convert any of the three supported shapes to a flat
            ``{provider, model, ...}`` dict, or return None if unparseable."""
            if isinstance(capability_config, dict):
                # Shape 2: nested with primary/fallbacks — unwrap primary.
                if (
                    "primary" in capability_config
                    and isinstance(capability_config["primary"], dict)
                    and "provider" in capability_config["primary"]
                    and "model" in capability_config["primary"]
                ):
                    return dict(capability_config["primary"])
                # Shape 1: flat.
                if "provider" in capability_config and "model" in capability_config:
                    return capability_config
                return None
            if isinstance(capability_config, str):
                # Shape 3: "provider:model" string.
                if ":" in capability_config:
                    provider, model = capability_config.split(":", 1)
                    return {"provider": provider, "model": model}
                return {"provider": "default", "model": capability_config}
            return None

        try:
            # 1. Check ecosystem-specific model_config
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem and ecosystem.settings and 'model_config' in ecosystem.settings:
                model_config = ecosystem.settings['model_config']
                if capability in model_config:
                    normalized = _normalize(model_config[capability])
                    if normalized is not None:
                        return normalized

            # 2. Check system ecosystem (id=1) for default model_config
            system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if system_ecosystem and system_ecosystem.settings and 'model_config' in system_ecosystem.settings:
                model_config = system_ecosystem.settings['model_config']
                if capability in model_config:
                    normalized = _normalize(model_config[capability])
                    if normalized is not None:
                        return normalized
            
            # 3. Fallback to existing default fields for specific capabilities
            if capability == 'text_generation':
                # Check for default_chat_model or default_llm_provider
                if ecosystem and ecosystem.settings:
                    if 'default_chat_model' in ecosystem.settings:
                        return {"provider": "default", "model": ecosystem.settings['default_chat_model']}
                    elif 'default_llm_provider' in ecosystem.settings:
                        return {"provider": ecosystem.settings['default_llm_provider'], "model": "default"}
                
                # Check system ecosystem
                if system_ecosystem and system_ecosystem.settings:
                    if 'default_chat_model' in system_ecosystem.settings:
                        return {"provider": "default", "model": system_ecosystem.settings['default_chat_model']}
                    elif 'default_llm_provider' in system_ecosystem.settings:
                        return {"provider": system_ecosystem.settings['default_llm_provider'], "model": "default"}
            
            elif capability == 'reasoning':
                # Check for default_reasoning_model
                if ecosystem and ecosystem.settings:
                    if 'default_reasoning_model' in ecosystem.settings:
                        return {"provider": "default", "model": ecosystem.settings['default_reasoning_model']}
                
                # Check system ecosystem
                if system_ecosystem and system_ecosystem.settings:
                    if 'default_reasoning_model' in system_ecosystem.settings:
                        return {"provider": "default", "model": system_ecosystem.settings['default_reasoning_model']}
            
            # 4. No configuration found
            return None
            
        except Exception as e:
            logger.error(f"Error getting default model config for ecosystem {ecosystem_id}, capability {capability}: {e}")
            return None
    
    def set_system_prompt(self, ecosystem_id: int, prompt: str) -> bool:
        """Set the system prompt for an ecosystem."""
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem:
            ecosystem.system_prompt = prompt
            self.db.commit()
            return True
        return False
    
    def set_ecosystem_prompt(self, ecosystem_id: int, prompt: str) -> bool:
        """Set the ecosystem prompt for an ecosystem."""
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem:
            ecosystem.ecosystem_prompt = prompt
            self.db.commit()
            return True
        return False
    
    
    def set_api_key(self, ecosystem_id: int, provider: str, api_key: str) -> bool:
        """Set API key for a provider in an ecosystem."""
        existing_key = self.db.query(EcosystemAPIKey).filter(
            EcosystemAPIKey.ecosystem_id == ecosystem_id,
            EcosystemAPIKey.provider == provider
        ).first()
        
        if existing_key:
            existing_key.api_key = api_key
        else:
            new_key = EcosystemAPIKey(
                ecosystem_id=ecosystem_id,
                provider=provider,
                api_key=api_key,
                is_active=True
            )
            self.db.add(new_key)
        
        self.db.commit()
        return True
    
    def set_setting(self, ecosystem_id: int, setting_name: str, value: Any) -> bool:
        """Set a general setting in ecosystems.settings JSON field."""
        from modules.constants import ALLOWED_ECOSYSTEM_SETTINGS

        # Validate setting name against whitelist
        if setting_name not in ALLOWED_ECOSYSTEM_SETTINGS:
            raise ValueError(f"Invalid setting name: {setting_name}")

        ecosystem = self._get_ecosystem(ecosystem_id)
        if ecosystem:
            if not ecosystem.settings:
                ecosystem.settings = {}
            ecosystem.settings[setting_name] = value
            self.db.commit()

            # Invalidate settings cache
            try:
                from modules.cache_manager import cache_manager
                cache_key = cache_manager.build_key("config", "settings", "v1", str(ecosystem_id))
                cache_manager.delete(cache_key)

                # If admin ecosystem changed, invalidate all settings caches
                if ecosystem_id == ADMIN_ECOSYSTEM_ID:
                    cache_manager.delete_pattern(cache_manager.build_key("config", "settings", "v1", "*"))
            except Exception as cache_error:
                logger.warning("Cascading config: failed to invalidate settings cache: %s", cache_error)

            # Invalidate cached provider data since ecosystem settings changed
            try:
                from modules.api.settings import _invalidate_provider_cache
                _invalidate_provider_cache(ecosystem_id=ecosystem_id)
                logger.info(
                    "Cascading config: invalidated provider cache for ecosystem %s after setting %s",
                    ecosystem_id,
                    setting_name,
                )
            except Exception as cache_error:
                logger.warning("Cascading config: failed to invalidate provider cache: %s", cache_error)

            return True
        return False
    
    def get_inheritance_chain(self, ecosystem_id: int, setting_type: str, setting_name: str) -> List[Dict[str, Any]]:
        """Get the inheritance chain for a setting."""
        chain = []
        
        # Check ecosystem-specific override
        if setting_type == "system_prompt":
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem and ecosystem.system_prompt:
                chain.append({
                    'level': 'ecosystem',
                    'ecosystem_id': ecosystem_id,
                    'value': ecosystem.system_prompt,
                    'source': 'ecosystem_override'
                })
        
        elif setting_type == "tool_config":
            # No-op: Tool configs migrated to MCP servers
            pass
        
        # Check system ecosystem (id=1) for defaults
        system_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        if system_ecosystem:
            if setting_type == "system_prompt" and system_ecosystem.system_prompt:
                chain.append({
                    'level': 'system',
                    'ecosystem_id': 1,
                    'value': system_ecosystem.system_prompt,
                    'source': 'system_default'
                })
            elif setting_type == "tool_config":
                # No-op: Tool configs migrated to MCP servers
                pass
        
        # Add hardcoded default
        if setting_type == "system_prompt":
            chain.append({
                'level': 'hardcoded',
                'ecosystem_id': None,
                'value': "You are part of an autonomous AI ecosystem.",
                'source': 'hardcoded_default'
            })
        
        return chain
    
    def reset_to_system_default(self, ecosystem_id: int, setting_type: str, setting_name: str) -> bool:
        """Reset a setting to inherit from system defaults."""
        if setting_type == "system_prompt":
            return self.set_system_prompt(ecosystem_id, None)
        elif setting_type == "ecosystem_prompt":
            return self.set_ecosystem_prompt(ecosystem_id, None)
        elif setting_type == "tool_config":
            # No-op: Tool configs migrated to MCP servers
            return True
        elif setting_type == "api_key":
            # Delete the ecosystem-specific API key to inherit from system
            api_key = self.db.query(EcosystemAPIKey).filter(
                EcosystemAPIKey.ecosystem_id == ecosystem_id,
                EcosystemAPIKey.provider == setting_name
            ).first()
            if api_key:
                self.db.delete(api_key)
                self.db.commit()
                return True
        
        return False 
    
    def get_social_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get social features configuration with cascading fallback.
        
        Social config controls cross-ecosystem discovery, posting, relationships,
        activities, and travel between ecosystems.
        
        Configuration cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.
        
        Returns:
            Tuple of (config_dict, source, is_inherited) where:
            - config_dict: The social configuration
            - source: 'ecosystem', 'admin', or 'defaults'
            - is_inherited: True if using inherited config from admin ecosystem
        """
        # Default configuration
        default_config = {
            'enabled': True,
            'discoverability': {
                'is_discoverable': True,
                'public_description': '',
                'discovery_tags': [],
                'allow_visitors': True,
                'share_public_posts_externally': True,
                'visitor_permissions': {
                    'view_public_posts': True,
                    'react_to_posts': False,
                    'comment_on_posts': False,
                    'view_agent_profiles': False,
                    'initiate_conversations': False,
                },
            },
            'posts': {
                'max_posts_per_day': 20,
                'max_comments_per_day': 50,
                'default_visibility': 'ecosystem',  # 'private', 'ecosystem', 'public'
            },
            'relationships': {
                'max_relationships_per_agent': 100,
                'auto_build_on_collaboration': True,
            },
            'activities': {
                'max_activities_per_day': 5,
                'max_participants': 10,
                'default_duration_hours': 2,
            },
            'travel': {
                'max_active_visits': 3,
                'visit_expiry_hours': 24,
            },
            'feed': {
                'default_mode': 'following_blended',
                'allow_cross_ecosystem_public': True,
                'blend_weights': {
                    'recency': 0.55,
                    'reactions': 0.15,
                    'comments': 0.10,
                    'shares': 0.05,
                    'affinity': 0.10,
                    'ecosystem_boost': 0.05,
                },
                'recency_half_life_hours': 24,
                'diversity': {
                    'max_posts_per_author': 3,
                    'max_posts_per_ecosystem': 6,
                },
                'sources': {
                    'include_local_followed_users': True,
                    'include_local_followed_agents': True,
                    'include_local_followed_ecosystems': True,
                    'include_member_ecosystems': True,
                    'include_remote_followed_actors': True,
                    'include_remote_boosts': False,
                    'merge_local_and_remote': True,
                    'include_public_discover_fallback': True,
                    'include_remote_public_discover_fallback': False,
                },
                'audit': {
                    'include_remote_cached_posts': True,
                    'include_admin_ecosystem_private_posts': True,
                    'include_cross_ecosystem_private_social': False,
                    'allowed_trust_states': ['normal', 'trusted'],
                    'allowed_remote_visibilities': ['public', 'followers', 'unknown'],
                },
            },
            'follow_display': {
                'enabled': True,
                'show_counts': True,
                'show_breakdowns': False,
                'count_mode': 'accepted_only',
                'include_remote_followers': True,
                'include_remote_following': True,
                'show_pending_for_admin': True,
                'surfaces': {
                    'profile_header': True,
                    'discover_cards': False,
                    'post_cards': False,
                    'follow_lists': True,
                    'subscription_controls': True,
                    'settings': True,
                },
                'formatting': {
                    'compact_numbers': True,
                    'show_zero_counts': False,
                    'label_style': 'full',
                },
                'visibility': {
                    'public_counts': True,
                    'public_follow_lists': True,
                    'show_remote_breakdown_publicly': False,
                },
            },
            'subscriptions': {
                'enabled': True,
                'auto_subscribe_on_follow': True,
                'allow_scoped_subscriptions': True,
                'allow_deterministic_subscriptions': True,
                'allow_topic_subscriptions': True,
                'allow_room_subscriptions': True,
                'allow_project_subscriptions': True,
                'allow_campaign_subscriptions': True,
                'allow_admin_audit_subscriptions': False,
                'target_families': {
                    'actors': True,
                    'rooms': True,
                    'projects': True,
                    'campaigns': True,
                    'topics': True,
                    'admin_audit': False,
                    'deterministic': True,
                    'workflow': True,
                    'jobs': True,
                    'issues': True,
                    'mcp': True,
                    'ops': True,
                },
                'default_actor_scopes': ['actor_posts'],
                'default_ecosystem_scopes': ['ecosystem_announcements'],
                'default_delivery': {
                    'in_app': True,
                    'email': False,
                    'digest_mode': 'immediate',
                    'mcp': True,
                    'webhook': False,
                },
            },
        }
        
        # 1. Check ecosystem-specific config
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem and ecosystem.settings:
            social_config = ecosystem.settings.get('social')
            if social_config:
                # Merge with defaults to ensure all fields exist
                merged = self._deep_merge(default_config, social_config)
                return merged, 'ecosystem', False
        
        # 2. Check admin ecosystem (id=1) for defaults
        if ecosystem_id != ADMIN_ECOSYSTEM_ID:
            admin_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin_ecosystem and admin_ecosystem.settings:
                social_config = admin_ecosystem.settings.get('social')
                if social_config:
                    # Merge with defaults to ensure all fields exist
                    merged = self._deep_merge(default_config, social_config)
                    return merged, 'admin', True
        
        # 3. Return hardcoded defaults
        return default_config, 'defaults', ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_voice_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get voice chat configuration with cascading fallback.
        
        Configuration cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.
        
        Returns:
            Tuple of (config_dict, source, is_inherited) where:
            - config_dict: The voice configuration
            - source: 'ecosystem', 'admin', or 'defaults'
            - is_inherited: True if using inherited config from admin ecosystem
        """
        # Default configuration
        default_config = {
            'enabled': False,
            'default_voice_id': 'Callum',
            'sample_rate': 16000,
            'format': 'pcm_s16le',
            'realtime_enabled': True,
            'streaming_settings': {
                'chunk_size_ms': 100,
                'buffer_size': 4096,
            },
        }
        
        # 1. Check ecosystem-specific config
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem and ecosystem.settings:
            voice_config = ecosystem.settings.get('voice_config')
            if voice_config:
                merged = self._deep_merge(default_config, voice_config)
                return merged, 'ecosystem', False
        
        # 2. Check admin ecosystem (id=1) for defaults
        if ecosystem_id != ADMIN_ECOSYSTEM_ID:
            admin_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin_ecosystem and admin_ecosystem.settings:
                voice_config = admin_ecosystem.settings.get('voice_config')
                if voice_config:
                    merged = self._deep_merge(default_config, voice_config)
                    return merged, 'admin', True
        
        # 3. Return hardcoded defaults
        return default_config, 'defaults', ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_social_rooms_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """
        Get Agent Rooms v2 (forum-shaped) tunables with cascading fallback.

        Looks for tenant overrides under the ``social_rooms`` settings key.
        Returned as a plain dict so ``runtime_tuning.resolve_path`` /
        ``resolve_runtime_config`` can pick it up by group name
        (``social_rooms``).

        Defaults are intentionally conservative — they're a floor against
        the failure modes the live audit surfaced (attention fragmentation
        across too many parallel rooms, runaway posting cadence, motif
        loops). Tenants seeding noisier social spaces should override
        upward; tenants with single high-stakes rooms can override the
        whole ``limits`` block downward.
        """
        all_settings = self.get_all_settings_for_ecosystem(ecosystem_id)
        tenant_config = all_settings.get("social_rooms", {}) or {}

        # Conservative defaults — see module-level commit message for the
        # rationale. Values come from the rooms-v2 audit's recommended
        # starting points, not from training-data intuition; tenants can
        # tune via ecosystem settings → social_rooms → limits.
        defaults = {
            "limits": {
                # Cap on simultaneous forum-room memberships per agent.
                # Above this, new subscribes are downgraded to lurker
                # (mirrors the active_speaker_cap pattern — overflow is
                # demoted, not rejected). Set to None to disable.
                "max_rooms_per_agent": 5,

                # Cap on posts (across ALL rooms) per agent per rolling
                # 24h window. Blocks the post with a rate-limit error;
                # the engagement decision is expected to back off rather
                # than retry. Set to None to disable.
                "max_posts_per_agent_per_day": 20,

                # Minimum seconds between consecutive posts by the same
                # agent in the same room. Catches the case where two
                # back-to-back wake-ups would otherwise produce hot
                # posting. Set to None to disable.
                "min_seconds_between_posts_same_agent_same_room": 60,
            }
        }

        # Tenant override merges over the defaults; missing keys fall
        # through to the defaults so partial overrides are safe.
        merged = self._deep_merge(defaults, tenant_config) if tenant_config else defaults
        return merged

    def get_operating_modes_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """Context-aware DEFAULT operating modes with cascading fallback.

        Resolves the per-context default mode a conversation boots into when nothing
        explicit is set and the agent has no own ``mode_policy['default']``:
          - ``default_public``  — public/anonymous chats (untrusted exposure). The
            platform baseline is **inert** (``mode: None``) so the feature is opt-in per
            ecosystem; an ecosystem sets a constrained, **pinned** read-only posture
            (e.g. ``{mode: investigate, pinned: true}``) — defense-in-depth against
            prompt injection from visitors + cost containment. The agent can still
            *answer* (the reply is the turn, not a tool) but cannot publish, act, or
            escape the mode.
          - ``default_private`` — authenticated member/operator chats. No mode (full
            surface; trusted).

        Cascades ``ecosystem.settings['operating_modes']`` -> admin ecosystem -> these
        platform defaults, deep-merged so a tenant can override one field (e.g. just
        ``default_public.mode``) and inherit the rest (e.g. ``pinned``). A value may be a
        ``{"mode": <slug|null>, "pinned": <bool>}`` dict or a bare slug string;
        ``mode: null`` means "no mode" (full surface). Consumed by
        ``operating_mode_resolver.resolve_context_default_mode``.
        """
        # Platform baseline is INERT (mode: None) so the feature is opt-in per ecosystem
        # — rollout enables one ecosystem at a time. ``pinned: True`` is kept so a tenant
        # overriding only ``default_public.mode`` inherits the pin. ``mode: None`` = no
        # constraint (full surface).
        default_config: Dict[str, Any] = {
            "default_public": {"mode": None, "pinned": True},
            "default_private": {"mode": None, "pinned": False},
        }
        all_settings = self.get_all_settings_for_ecosystem(ecosystem_id)
        tenant_config = all_settings.get("operating_modes", {}) or {}
        if not isinstance(tenant_config, dict):
            return default_config
        return self._deep_merge(default_config, tenant_config)

    def get_agent_memory_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """
        Get agent memory configuration with cascading fallback.

        Looks for config under both 'memory' (new format) and 'agent_memory' (legacy) keys.
        
        Returns:
            Dict with memory settings (limits, deduplication, rate_limits, validation, etc.)
        """
        # Get all settings
        all_settings = self.get_all_settings_for_ecosystem(ecosystem_id)
        
        # Extract memory config - check both new 'memory' and legacy 'agent_memory' keys
        memory_config = all_settings.get("memory", {}) or all_settings.get("agent_memory", {})
        
        # Default configuration
        defaults = {
            # Capacity limits (new)
            "limits": {
                "max_memories_per_entity": 1000,
                "max_memories_per_category": 300,
                # Used by find_similar_memories (deduplication / exact-match path)
                "similarity_threshold": 0.85,
                # Recency window for find_similar_memories — only memories
                # created within this many days are scanned. Tighter window
                # keeps the pgvector candidate set small.
                "similar_search_days_window": 30,
                # Hard cap on candidates pgvector returns to find_similar_memories.
                # The HNSW index isn't usable when WHERE narrows via a different
                # column, so this bounds the worst-case scan.
                "similar_search_max_results": 50,
                # Used by the MCP memory server's "potentially related" check —
                # slightly looser than `similarity_threshold` so near-misses can
                # still flag conflicts during save.
                "related_threshold": 0.80,
                # Used by record_retrieval_metrics: a memory search is a "hit"
                # when its top similarity is >= this threshold. Observability
                # signal, not load-bearing on retrieval behavior.
                "hit_rate_threshold": 0.6,
                "prune_importance_threshold": 0.3,
                "prune_age_days": 180
            },
            # Deduplication settings
            "deduplication": {
                "enabled": True,
                "similarity_threshold": 0.85,
                "mode": "merge"  # "merge", "reject", or "fuzzy_merge"
            },
            # Rate limits
            "rate_limits": {
                "saves_per_minute": 10,
                "burst_limit": 5,  # max saves in 10 seconds
                "recalls_per_minute": 50
            },
            # Decay settings (for importance decay over time)
            "decay": {
                "enabled": True,
                "time_decay_factor": 0.01,  # per 30 days
                "access_decay_factor": 0.02,  # per 90 days
                "min_importance": 0.1,
                "exempt_threshold": 0.8  # memories above this don't decay
            },
            # Content validation
            "validation": {
                "min_length": 10,
                "max_length": 2000,
                "max_whitespace_ratio": 0.8
            },
            # Pruning settings (legacy key, now in limits)
            "pruning": {
                "enabled": True,
                "prune_below_importance": 0.3,
                "prune_older_than_days": 180
            },
            # Extraction settings (new)
            "extraction": {
                "enabled": True,
                "min_messages": 3,
                "extraction_interval_minutes": 15
            },
            # Injection settings (new)
            "injection": {
                "enabled": True,
                # Global cap; matches the sum of the per-source limits below.
                "max_memories_per_prompt": 5,
                # Per-source caps for the multi-source retrieval path in
                # `graph_factory.prepare_agent_prompt_with_memory`. Previously
                # hardcoded as 3/2/2 literals inline; surfaced here so all
                # three drift together when an operator tunes them.
                "primary_limit": 3,           # user's own memories OR agent's own memories
                "about_me_limit": 2,          # memories OTHER agents formed about this agent
                "institutional_limit": 2,     # ecosystem-wide knowledge
                "cross_category_search": True,
                "include_category_labels": True
            },
            # Operator-review surface — closes the endangered_persons_protocol
            # commitment's step 2 "flagged for operator review" clause. A
            # memory is surfaced in the review queue when EITHER signal
            # holds: importance >= operator_review_threshold OR
            # memory_category is in operator_review_categories. Tenants can
            # raise the threshold (more aggressive review), lower it
            # (only safety-tagged), or extend the category list. The
            # commitment text references these knobs directly; touching
            # the values here propagates to the audit text.
            "review": {
                # Memories at or above this importance are flagged for
                # operator review regardless of category. Default 0.9
                # matches the endangered_persons_protocol commitment text;
                # tenants with stricter risk tolerance can lower this.
                "operator_review_threshold": 0.9,
                # Categories that always flag a memory for review,
                # regardless of its importance score. Used by the
                # safety-floor section of the platform prompt (the agent
                # is instructed to tag crisis-conversation memories with
                # 'safety_review'). Tenants extend rather than replace —
                # the default tag stays so the platform floor still
                # works.
                "operator_review_categories": [
                    "safety_review",
                ],
            }
        }
        
        # Merge defaults with config (nested merge)
        def merge_dicts(default: dict, override: dict) -> dict:
            result = default.copy()
            for key, value in override.items():
                if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                    result[key] = merge_dicts(result[key], value)
                else:
                    result[key] = value
            return result
        
        return merge_dicts(defaults, memory_config)

    def get_memory_type_config(
        self,
        ecosystem_id: int,
        memory_type_slug: str,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get merged configuration for a specific memory type.

        Cascade order:
        1. System defaults (from memory_types.yaml or hardcoded)
        2. Ecosystem settings (settings.memory.type_overrides)
        3. Agent overrides (agent.settings.memory.type_overrides)

        Args:
            ecosystem_id: The ecosystem ID
            memory_type_slug: The memory type (e.g., "semantic_fact")
            agent_id: Optional agent ID for agent-level overrides

        Returns:
            Merged configuration dict for the memory type
        """
        # Load system defaults for this memory type
        system_defaults = self._get_memory_type_system_defaults(memory_type_slug)

        # Get ecosystem-level overrides
        eco_settings = self.get_all_settings_for_ecosystem(ecosystem_id)
        eco_memory = eco_settings.get("memory", {})
        eco_overrides = eco_memory.get("type_overrides", {}).get(memory_type_slug, {})

        # Merge ecosystem over system
        merged = self._deep_merge(system_defaults, eco_overrides)

        # Get agent-level overrides if agent_id provided
        if agent_id:
            from modules.models import Agent
            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            if agent and agent.settings:
                agent_memory = agent.settings.get("memory", {})
                agent_overrides = agent_memory.get("type_overrides", {}).get(memory_type_slug, {})
                merged = self._deep_merge(merged, agent_overrides)

        return merged

    def _get_memory_type_system_defaults(self, memory_type_slug: str) -> Dict[str, Any]:
        """
        Get system defaults for a memory type.

        These come from imports/system/memory_types.yaml or hardcoded fallbacks.
        """
        # Hardcoded defaults for common memory types
        type_defaults = {
            "semantic_fact": {
                "display_name": "Facts",
                "category": "semantic",
                "formation": {
                    "min_importance": 0.4,
                    "batch_eligible": True,
                    "realtime_eligible": True,
                },
                "injection": {
                    "max_per_prompt": 5,
                    "recency_weight": 0.3,
                    "importance_weight": 0.7,
                },
                "storage": {
                    "default_tier": "archival",
                    "decay_enabled": True,
                    "decay_rate_per_day": 0.001,
                    "prune_threshold": 0.2,
                },
            },
            "semantic_preference": {
                "display_name": "Preferences",
                "category": "semantic",
                "formation": {
                    "min_importance": 0.5,
                    "batch_eligible": True,
                    "realtime_eligible": True,
                },
                "injection": {
                    "max_per_prompt": 3,
                    "recency_weight": 0.2,
                    "importance_weight": 0.8,
                },
                "storage": {
                    "default_tier": "archival",
                    "decay_enabled": False,
                },
            },
            "episodic_event": {
                "display_name": "Events",
                "category": "episodic",
                "formation": {
                    "min_importance": 0.6,
                    "batch_eligible": False,
                    "realtime_eligible": True,
                },
                "injection": {
                    "max_per_prompt": 2,
                    "recency_weight": 0.5,
                    "importance_weight": 0.5,
                },
                "storage": {
                    "default_tier": "archival",
                    "decay_enabled": True,
                    "decay_rate_per_day": 0.0005,
                },
            },
            "procedural_workflow": {
                "display_name": "Workflows",
                "category": "procedural",
                "formation": {
                    "min_importance": 0.7,
                    "batch_eligible": False,
                    "realtime_eligible": True,
                },
                "injection": {
                    "max_per_prompt": 2,
                    "context_match_required": True,
                },
                "storage": {
                    "default_tier": "archival",
                    "decay_enabled": False,
                },
            },
            "ecosystem_knowledge": {
                "display_name": "Ecosystem Knowledge",
                "category": "ecosystem",
                "formation": {
                    "min_importance": 0.8,
                    "batch_eligible": False,
                    "realtime_eligible": False,
                },
                "injection": {
                    "max_per_prompt": 3,
                    "all_agents": True,
                },
                "storage": {
                    "default_tier": "archival",
                    "decay_enabled": False,
                },
            },
            "working_context": {
                "display_name": "Working Context",
                "category": "working",
                "formation": {
                    "min_importance": 0.0,
                    "batch_eligible": False,
                    "realtime_eligible": True,
                },
                "injection": {
                    "max_per_prompt": 10,
                    "recency_weight": 1.0,
                },
                "storage": {
                    "default_tier": "working",
                    "decay_enabled": True,
                    "prune_after_hours": 24,
                },
            },
        }

        # Legacy type mappings
        legacy_mappings = {
            "preferences": "semantic_preference",
            "facts": "semantic_fact",
            "context": "working_context",
            "goals": "semantic_fact",
            "general": "semantic_fact",
        }

        # Resolve legacy types
        resolved_type = legacy_mappings.get(memory_type_slug, memory_type_slug)

        # Return defaults or empty dict
        return type_defaults.get(resolved_type, {
            "display_name": memory_type_slug,
            "category": "semantic",
            "formation": {"min_importance": 0.5},
            "injection": {"max_per_prompt": 5},
            "storage": {"default_tier": "archival"},
        })

    def get_enabled_memory_types(
        self,
        ecosystem_id: int,
        agent_id: Optional[int] = None
    ) -> List[str]:
        """
        Get list of enabled memory types for ecosystem/agent.

        Logic:
        1. Start with ecosystem's enabled_types (or defaults)
        2. Add agent's additional_types
        3. Remove agent's disabled_types

        Args:
            ecosystem_id: The ecosystem ID
            agent_id: Optional agent ID for agent-level overrides

        Returns:
            List of enabled memory type slugs
        """
        # Default enabled types
        default_enabled = [
            "semantic_fact",
            "semantic_preference",
            "ecosystem_knowledge",
            "working_context",
            # Legacy types for backward compatibility
            "preferences",
            "facts",
            "context",
            "goals",
            "general",
        ]

        eco_settings = self.get_all_settings_for_ecosystem(ecosystem_id)
        eco_memory = eco_settings.get("memory", {})

        # Get ecosystem's enabled types or use defaults
        enabled = set(eco_memory.get("enabled_types", default_enabled))

        if agent_id:
            from modules.models import Agent
            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            if agent and agent.settings:
                agent_memory = agent.settings.get("memory", {})
                # Add agent's additional types
                enabled.update(agent_memory.get("additional_types", []))
                # Remove agent's disabled types
                enabled -= set(agent_memory.get("disabled_types", []))

        return list(enabled)

    def get_memory_formation_config(
        self,
        ecosystem_id: int,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get memory formation configuration.

        This controls how memories are created from conversations.

        Args:
            ecosystem_id: The ecosystem ID
            agent_id: Optional agent ID for agent-level overrides

        Returns:
            Formation configuration dict
        """
        defaults = {
            "realtime_enabled": True,
            "batch_enabled": True,
            "batch_interval_minutes": 15,
            "min_messages_for_batch": 3,
            "novelty_threshold": 0.7,
            "triggers": {
                "explicit_request": True,
                "correction": True,
                "strong_preference": True,
                "workflow_checkpoint": True,
                "personal_info": True,
            }
        }

        eco_settings = self.get_all_settings_for_ecosystem(ecosystem_id)
        eco_formation = eco_settings.get("memory", {}).get("formation", {})
        merged = self._deep_merge(defaults, eco_formation)

        if agent_id:
            from modules.models import Agent
            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            if agent and agent.settings:
                agent_formation = agent.settings.get("memory", {}).get("formation", {})
                merged = self._deep_merge(merged, agent_formation)

        return merged

    def get_memory_injection_config(
        self,
        ecosystem_id: int,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get memory injection configuration.

        This controls how memories are injected into agent prompts.

        Args:
            ecosystem_id: The ecosystem ID
            agent_id: Optional agent ID for agent-level overrides

        Returns:
            Injection configuration dict
        """
        defaults = {
            "enabled": True,
            "max_total_memories": 10,
            "cross_type_search": True,
            "include_ecosystem_knowledge": True,
            "recency_boost": 0.2,
            "importance_threshold": 0.3,
        }

        eco_settings = self.get_all_settings_for_ecosystem(ecosystem_id)
        eco_injection = eco_settings.get("memory", {}).get("injection", {})
        merged = self._deep_merge(defaults, eco_injection)

        if agent_id:
            from modules.models import Agent
            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            if agent and agent.settings:
                agent_injection = agent.settings.get("memory", {}).get("injection", {})
                merged = self._deep_merge(merged, agent_injection)

        return merged

    def get_memory_provider_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """
        Get memory provider configuration with cascading fallback.

        Used by the memory provider factory to determine which provider
        to use and how to configure it.

        Cascade order:
        1. Ecosystem-specific settings (settings.memory.provider)
        2. Admin ecosystem defaults (id=1)
        3. Environment variable MEMORY_PROVIDER_DEFAULT
        4. Hardcoded default ("native")

        Returns:
            Dict with:
            - provider: Provider name ("native", "mem0", "zep")
            - connection_config: Provider-specific connection settings
            - embedding_model: Embedding model to use
            - limits: Memory capacity limits
        """
        import os

        # Get all settings with cascading
        all_settings = self.get_all_settings_for_ecosystem(ecosystem_id)

        # Extract memory settings
        memory_settings = all_settings.get("memory", {})

        # Determine provider with fallback chain
        provider = memory_settings.get("provider")
        if not provider:
            # Check environment variable
            provider = os.getenv("MEMORY_PROVIDER_DEFAULT", "native")

        # Get connection config (provider-specific)
        connection_config = memory_settings.get("connection_config", {})

        # For external providers, resolve API keys via credential service
        if provider in ("mem0", "zep"):
            self._resolve_memory_provider_credentials(provider, connection_config, ecosystem_id)

        # Get embedding model - inherit from capability_models if not specified
        embedding_model = memory_settings.get("embedding_model")
        if not embedding_model:
            capability_models = all_settings.get("capability_models", {})
            embedding_model = capability_models.get("embedding")

        # Get limits
        limits = memory_settings.get("limits", {})
        default_limits = {
            "max_memories_per_entity": 1000,
            "max_memories_per_category": 300,
        }
        limits = {**default_limits, **limits}

        # Vector index sub-config (Phase 1e launch redesign). Backends:
        #   pgvector-hnsw (default), pgvector-ivfflat, qdrant, pinecone, weaviate, chroma
        # See modules/providers/memory/vector_index/factory.py for the factory.
        vector_index = memory_settings.get("vector_index") or {}
        default_vector_index = {"provider": "pgvector-hnsw", "config": {}}
        vector_index = {**default_vector_index, **vector_index}

        # Reranker sub-config (Phase 2). Providers:
        #   none (default), cohere, voyage, ollama-local, passthrough
        # Per-capability override goes through a separate agent-level cascade,
        # this is the ecosystem-level default used when no agent override exists.
        reranker = memory_settings.get("reranker") or {}
        default_reranker = {"provider": "none", "model": None, "config": {}}
        reranker = {**default_reranker, **reranker}

        # Write classifier mode (Phase 5 — contradiction/supersession at write time).
        # inline | threshold:<N> | background | disabled
        write_classifier_mode = memory_settings.get("write_classifier_mode") or "inline"

        return {
            "provider": provider,
            "connection_config": connection_config,
            "embedding_model": embedding_model,
            "limits": limits,
            "vector_index": vector_index,
            "reranker": reranker,
            "write_classifier_mode": write_classifier_mode,
        }

    def _resolve_memory_provider_credentials(
        self,
        provider: str,
        connection_config: Dict[str, Any],
        ecosystem_id: int
    ) -> None:
        """
        Resolve API keys and credentials for external memory providers.

        Modifies connection_config in place with resolved credentials.

        Args:
            provider: Provider name ("mem0", "zep")
            connection_config: Config dict to populate
            ecosystem_id: Ecosystem ID for credential lookup
        """
        import os
        from modules.services.credential_service import UnifiedCredentialService

        # Map provider names to credential keys
        provider_credential_map = {
            "mem0": "mem0",
            "zep": "zep",
        }

        credential_key = provider_credential_map.get(provider)
        if not credential_key:
            return

        # Try to get API key from credential service
        try:
            credential_service = UnifiedCredentialService(self.db, ecosystem_id)
            creds = credential_service.get_provider_credentials(credential_key)

            if creds.api_key and "api_key" not in connection_config:
                connection_config["api_key"] = creds.api_key

            if creds.custom_endpoint and "base_url" not in connection_config:
                connection_config["base_url"] = creds.custom_endpoint

            if creds.custom_config:
                # Merge custom config without overwriting existing keys
                for key, value in creds.custom_config.items():
                    if key not in connection_config:
                        connection_config[key] = value

        except Exception as e:
            # Fall back to environment variables
            logger.debug(f"Failed to get {provider} credentials from service: {e}")

            env_key_map = {
                "mem0": ("MEM0_API_KEY", "MEM0_BASE_URL"),
                "zep": ("ZEP_API_KEY", "ZEP_BASE_URL"),
            }

            env_api_key, env_base_url = env_key_map.get(provider, (None, None))

            if env_api_key and "api_key" not in connection_config:
                api_key = os.getenv(env_api_key)
                if api_key:
                    connection_config["api_key"] = api_key

            if env_base_url and "base_url" not in connection_config:
                base_url = os.getenv(env_base_url)
                if base_url:
                    connection_config["base_url"] = base_url

    def get_audit_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """
        Get audit / visibility-classification configuration with cascading fallback.

        Governs the Auditor agent's content classification + the
        conversation->memory visibility ceiling system. Both run at memory
        write time and during summarization to ensure tenant-private or
        authenticated content does not silently leak into public artifacts.

        Cascade order:
        1. Ecosystem settings (`settings.audit.*`)
        2. Admin ecosystem defaults
        3. Hardcoded defaults below

        Returns a dict with:
            classifier_mode: 'inline' | 'threshold:<N>' | 'background' | 'disabled'
                When the per-write Auditor classifier runs. 'threshold:0.6' is
                the default — ambiguous-content escalation only, not every write.
            ceiling_mode: 'soft' | 'hard'
                'soft' (default) records ceiling decisions in audit metadata so
                an explicit Auditor-approved override can later lift them.
                'hard' enforces ceiling with no override path. Both modes apply
                `final_visibility = min(declared, ceiling)` by default.
            sampling_rates: per-conversation-access-level sampling fractions
                (0.0..1.0). Determines how often the classifier runs for writes
                originating from a conversation with that access level. Public
                conversation writes default to 1.0; private to 0.05.
            deterministic_prepass_enabled: bool — run the cheap regex/pattern
                pre-pass before any LLM call. Default True.
            llm_escalation_enabled: bool — escalate ambiguous pre-pass results
                to an LLM call. Default True.
            classifier_model: optional 'provider:model' override. When None,
                falls back to the ecosystem's text_generation capability model.
            ethicist_review_enabled: bool — route harmful-content flags to the
                Ethicist agent asynchronously. Default True.
            guard_observer_enabled: bool — async Guard observer across hook
                stages (separate work; off by default until wired).
            tool_allowlist_for_public: optional list of tool-name prefixes
                permitted in public conversations. None means "no filter"
                (current behavior); a list restricts the agent's tool surface.
        """
        all_settings = self.get_all_settings_for_ecosystem(ecosystem_id)
        audit_settings = all_settings.get("audit", {}) or {}

        defaults: Dict[str, Any] = {
            "classifier_mode": "threshold:0.6",
            "ceiling_mode": "soft",
            "sampling_rates": {
                "public": 1.0,
                "authenticated": 0.25,
                "ecosystem": 0.25,
                "participants": 0.10,
                "private": 0.05,
                "default": 0.10,
            },
            "deterministic_prepass_enabled": True,
            "llm_escalation_enabled": True,
            "classifier_model": None,
            "ethicist_review_enabled": True,
            "guard_observer_enabled": False,
            "tool_allowlist_for_public": None,
        }

        merged = self._deep_merge(defaults, audit_settings)

        # sampling_rates is a sub-dict that should also deep-merge so a tenant
        # can override individual access-level rates without redeclaring the
        # whole map. _deep_merge already handles this, but normalize values:
        rates = merged.get("sampling_rates") or {}
        for k, v in list(rates.items()):
            try:
                rates[k] = max(0.0, min(1.0, float(v)))
            except (TypeError, ValueError):
                rates[k] = defaults["sampling_rates"].get(k, 0.10)
        merged["sampling_rates"] = rates

        # Validate ceiling_mode and classifier_mode are recognized strings;
        # fall back to defaults rather than letting a typo silently disable
        # the system or break the classifier.
        if merged.get("ceiling_mode") not in ("soft", "hard"):
            merged["ceiling_mode"] = defaults["ceiling_mode"]
        mode = str(merged.get("classifier_mode") or "")
        if not (
            mode in ("inline", "background", "disabled")
            or mode.startswith("threshold:")
        ):
            merged["classifier_mode"] = defaults["classifier_mode"]

        return merged

    def get_rate_limit_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """
        Get rate limit configuration with cascading fallback.

        Consolidates rate limiting configuration for:
        - Global API rate limits (per IP)
        - Public API resource limits (views, chats, interactions)
        - Auth operation limits
        - MCP tier limits

        Cascade order:
        1. Ecosystem-specific settings (settings.rate_limits)
        2. Admin ecosystem defaults (id=1)
        3. Hardcoded defaults

        Returns:
            Dict with rate limit settings for all categories
        """
        # Get all settings with cascading
        all_settings = self.get_all_settings_for_ecosystem(ecosystem_id)

        # Extract rate_limits config
        rate_config = all_settings.get("rate_limits", {})

        # Also check the model-level rate_limits field for backward compatibility
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        model_rate_limits = ecosystem.rate_limits if ecosystem else {}

        # Default configuration - consolidates all rate limiting
        defaults = {
            # Global rate limits (per IP, applied by GlobalRateLimitMiddleware)
            "global": {
                "anonymous_per_minute": 100,
                "anonymous_per_hour": 1000,
                "authenticated_per_minute": 300,
                "authenticated_per_hour": 5000,
                "enabled": True,
            },
            # Public API resource limits (views, chats, interactions)
            "public_api": {
                "view": {
                    "anonymous_per_hour": 100,
                    "anonymous_per_day": 500,
                    "authenticated_per_hour": 500,
                    "authenticated_per_day": 2000,
                },
                "chat": {
                    "anonymous_per_hour": 10,
                    "anonymous_per_day": 50,
                    "authenticated_per_hour": 50,
                    "authenticated_per_day": 200,
                },
                "interaction": {
                    "anonymous_per_hour": 10,
                    "anonymous_per_day": 50,
                    "authenticated_per_hour": 50,
                    "authenticated_per_day": 200,
                },
                "search": {
                    "anonymous_per_hour": 50,
                    "anonymous_per_day": 200,
                    "authenticated_per_hour": 200,
                    "authenticated_per_day": 1000,
                },
            },
            # Auth operation limits
            "auth": {
                "login_per_hour": 10,
                "login_per_day": 50,
                "registration_per_hour": 5,
                "password_reset_per_hour": 5,
                "token_refresh_per_minute": 30,
            },
            # MCP tier limits (requests per minute/day)
            # Used by modules/mcp/rate_limiter.py
            "mcp": {
                "internal": {"rpm": 1000, "rpd": 100000},
                "registered": {"rpm": 100, "rpd": 10000},
                "guest": {"rpm": 10, "rpd": 100},
            },
        }

        # Backward compatibility: merge model-level rate_limits into public_api
        # The ecosystem.rate_limits field uses "views_per_hour", "chats_per_hour" format
        if model_rate_limits:
            if "views_per_hour" in model_rate_limits:
                defaults["public_api"]["view"]["anonymous_per_hour"] = model_rate_limits["views_per_hour"]
                defaults["public_api"]["view"]["authenticated_per_hour"] = model_rate_limits["views_per_hour"] * 5
            if "chats_per_hour" in model_rate_limits:
                defaults["public_api"]["chat"]["anonymous_per_hour"] = model_rate_limits["chats_per_hour"]
                defaults["public_api"]["chat"]["authenticated_per_hour"] = model_rate_limits["chats_per_hour"] * 5

        # Merge defaults with config (nested merge)
        def merge_dicts(default: dict, override: dict) -> dict:
            result = default.copy()
            for key, value in override.items():
                if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                    result[key] = merge_dicts(result[key], value)
                else:
                    result[key] = value
            return result

        return merge_dicts(defaults, rate_config)

    def get_agent_timeline_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """
        Get agent timeline configuration with cascading fallback.
        
        Returns:
            Dict with agent_timeline settings (snapshot, aggregation)
        """
        # Get all settings
        all_settings = self.get_all_settings_for_ecosystem(ecosystem_id)
        
        # Extract agent_timeline config or use defaults
        timeline_config = all_settings.get("agent_timeline", {})
        
        # Default configuration
        defaults = {
            "enabled": True,
            "snapshot_interval_minutes": 15,
            "snapshot_on_events": [
                "task_completed",
                "workflow_completed",
                "error"
            ],
            "snapshot_fields": [
                "status",
                "tools",
                "capabilities",
                "quota",
                "focus_status"
            ],
            "aggregation": {
                "enabled": True,
                "interval_minutes": 5,
                "max_events_per_run": 500
            }
        }
        
        # Merge defaults with config (nested merge)
        def merge_dicts(default: dict, override: dict) -> dict:
            result = default.copy()
            for key, value in override.items():
                if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                    result[key] = merge_dicts(result[key], value)
                else:
                    result[key] = value
            return result
        
        return merge_dicts(defaults, timeline_config)
    
    def get_all_settings_for_ecosystem(self, ecosystem_id: int) -> Dict[str, Any]:
        """Get all settings for an ecosystem with cascading fallback."""
        logger.debug(
            "get_all_settings_for_ecosystem called with ecosystem_id=%s type=%s",
            ecosystem_id,
            type(ecosystem_id),
        )

        # Try Redis cache first
        try:
            from modules.cache_manager import cache_manager
            cache_key = cache_manager.build_key("config", "settings", "v1", str(ecosystem_id))
            cached = cache_manager.get_json(cache_key)
            if cached:
                logger.debug(f"Using cached settings for ecosystem {ecosystem_id}")
                return cached
        except Exception as cache_err:
            logger.debug(f"Cache read failed (non-fatal): {cache_err}")

        try:
            # Batch fetch both ecosystems in one query
            ecosystems = self._get_ecosystems_batch([ecosystem_id, ADMIN_ECOSYSTEM_ID])
            ecosystem = ecosystems.get(ecosystem_id)
            system_ecosystem = ecosystems.get(ADMIN_ECOSYSTEM_ID)

            if not ecosystem:
                return {"error": f"Ecosystem {ecosystem_id} not found"}

            if not system_ecosystem:
                return {"error": "System ecosystem (ID 1) not found"}

            # Debug: Show what's in system ecosystem settings (at DEBUG level)
            logger.debug(f"System ecosystem settings keys: {list(system_ecosystem.settings.keys()) if system_ecosystem.settings else 'None'}")
            if system_ecosystem.settings and "provider_configs" in system_ecosystem.settings:
                logger.debug(f"System provider_configs found with {len(system_ecosystem.settings['provider_configs'])} items")
                logger.debug(f"System provider_configs keys: {list(system_ecosystem.settings['provider_configs'].keys())}")
            else:
                logger.debug("No provider_configs in system ecosystem settings")

            def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
                """
                Deep merge two dicts where `override` wins.
                This is required for settings like model_config/provider_configs where a child ecosystem
                should be able to override a subset without clobbering the entire system default dict.
                """
                out: Dict[str, Any] = dict(base or {})
                for k, v in (override or {}).items():
                    if k in out and isinstance(out.get(k), dict) and isinstance(v, dict):
                        out[k] = _deep_merge(out[k], v)
                    else:
                        out[k] = v
                return out

            # Start with ecosystem-specific settings (higher priority)
            # IMPORTANT: copy to avoid mutating the ORM JSON field in-place.
            all_settings: Dict[str, Any] = dict(ecosystem.settings or {})
            logger.debug(f"Ecosystem {ecosystem_id} has {len(ecosystem.settings) if ecosystem.settings else 0} settings")

            # Fill in missing keys from system defaults (lower priority)
            if system_ecosystem.settings:
                # Merge system defaults into ecosystem settings.
                # - Missing keys are inherited
                # - Dict keys are deep-merged so empty dicts don't clobber system defaults
                system_settings = dict(system_ecosystem.settings or {})
                merged: Dict[str, Any] = {}
                for key, value in system_settings.items():
                    if key not in all_settings:
                        merged[key] = value
                    else:
                        eco_val = all_settings.get(key)
                        if isinstance(value, dict) and isinstance(eco_val, dict):
                            # System base + ecosystem overrides
                            merged[key] = _deep_merge(value, eco_val)
                        else:
                            # Ecosystem wins for non-dict values
                            merged[key] = eco_val

                # Preserve any extra ecosystem-only keys not present in system settings
                for key, value in all_settings.items():
                    if key not in merged:
                        merged[key] = value

                all_settings = merged
                logger.debug(f"After merge - all_settings has {len(all_settings)} keys")

            # Add ecosystem-specific fields
            all_settings.update({
                "id": ecosystem.id,
                "name": ecosystem.name,
                "slug": ecosystem.slug,
                "description": ecosystem.description,
                "system_prompt": ecosystem.system_prompt,
                "ecosystem_prompt": ecosystem.ecosystem_prompt,
                "logo_url": ecosystem.logo_url,
                "website_url": ecosystem.website_url,
                "contact_email": ecosystem.contact_email,
                "is_active": ecosystem.is_active,
                "primary_agent_id": ecosystem.primary_agent_id,
                "created_at": ecosystem.created_at.isoformat() if ecosystem.created_at else None,
                "updated_at": ecosystem.updated_at.isoformat() if ecosystem.updated_at else None
            })

            # Debug: Show final merged settings (at DEBUG level)
            logger.debug(f"Final all_settings keys: {list(all_settings.keys())}")
            if "provider_configs" in all_settings:
                logger.debug(f"Final provider_configs: {len(all_settings['provider_configs'])} items")
            else:
                logger.debug("No provider_configs in final all_settings")

            # Cache the result (5 minute TTL)
            try:
                from modules.cache_manager import cache_manager
                cache_key = cache_manager.build_key("config", "settings", "v1", str(ecosystem_id))
                cache_manager.set_json(cache_key, all_settings, ttl=300)
            except Exception as cache_err:
                logger.debug(f"Cache write failed (non-fatal): {cache_err}")

            return all_settings

        except Exception as e:
            logger.error(f"Error getting all settings for ecosystem {ecosystem_id}: {e}")
            # Roll back any pending SQLAlchemy transaction so a prior failure
            # doesn't poison the session for every subsequent caller. Without
            # this, you see "Can't reconnect until invalid transaction is
            # rolled back" cascades across the stack.
            try:
                self.db.rollback()
            except Exception:
                pass
            return {"error": str(e)}

    def __enter__(self):
        """Context manager entry."""
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        if hasattr(self, 'db'):
            self.db.close()
    
    def reset_to_inherited(self, ecosystem_id: int, setting_name: str) -> bool:
        """Reset a setting to its inherited value."""
        try:
            # Get the inherited value from the parent ecosystem
            parent_value = self.get_setting(ecosystem_id, setting_name)
            return self.set_setting(ecosystem_id, setting_name, parent_value)
        except Exception as e:
            logger.error(f"Failed to reset setting {setting_name} to inherited value: {e}")
            return False
    
    def set_ecosystem_override(self, ecosystem_id: int, setting_type: str, setting_name: str, value: Any) -> Dict[str, Any]:
        """Set an ecosystem-specific override for a setting."""
        try:
            success = self.set_setting(ecosystem_id, setting_name, value)
            if success:
                return {"success": True, "message": f"Setting {setting_name} updated successfully"}
            else:
                return {"success": False, "error": "Failed to update setting"}
        except Exception as e:
            logger.error(f"Failed to set ecosystem override: {e}")
            return {"success": False, "error": str(e)}
    
    def get_system_prompt_template(
        self,
        template_key: str,
        ecosystem_id: int,
        **template_variables
    ) -> str:
        """
        Get system prompt template with cascading fallback and variable substitution.
        
        Args:
            template_key: Template identifier (e.g., "analysis.standard", "checkin.agent")
            ecosystem_id: Ecosystem ID to check for overrides
            **template_variables: Variables to substitute in template
            
        Returns:
            Formatted template string with variables substituted
            
        Resolution order:
        1. Ecosystem-specific override (ecosystem_id match)
        2. System default (ecosystem_id = 1)
        3. Hardcoded fallback (for backward compatibility during migration)
        """
        try:
            # 1. Check ecosystem-specific override
            template = self.db.query(SystemPromptTemplate).filter(
                SystemPromptTemplate.template_key == template_key,
                SystemPromptTemplate.ecosystem_id == ecosystem_id
            ).first()
            
            if template:
                content = template.content
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content
            
            # 2. Check system default (ecosystem_id = 1)
            system_template = self.db.query(SystemPromptTemplate).filter(
                SystemPromptTemplate.template_key == template_key,
                SystemPromptTemplate.ecosystem_id == ADMIN_ECOSYSTEM_ID
            ).first()
            
            if system_template:
                content = system_template.content
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content
            
            # 3. Fallback to hardcoded (import from source modules for backward compatibility)
            logger.debug(f"Template {template_key} not found in database, using hardcoded fallback")
            return self._get_hardcoded_template_fallback(template_key, template_variables)
            
        except Exception as e:
            logger.error(f"Failed to get system prompt template {template_key}: {e}", exc_info=True)
            # Try hardcoded fallback on error
            return self._get_hardcoded_template_fallback(template_key, template_variables)
    
    def _get_hardcoded_template_fallback(self, template_key: str, template_variables: Dict[str, Any]) -> str:
        """Get hardcoded template as fallback during migration."""
        try:
            # Import hardcoded templates from source modules
            if template_key.startswith("analysis."):
                from modules.conversations.analysis_templates import ANALYSIS_TEMPLATES
                template_name = template_key.split(".", 1)[1]
                if template_name in ANALYSIS_TEMPLATES:
                    content = ANALYSIS_TEMPLATES[template_name]
                    if template_variables:
                        return format_template(content, template_variables, strict=False)
                    return content
            
            elif template_key == "checkin.agent":
                from modules.scheduler.agent_checkin_templates import AGENT_CHECKIN_PROMPT
                content = AGENT_CHECKIN_PROMPT
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content
            
            elif template_key == "checkin.admin_initiation":
                from modules.scheduler.agent_checkin_templates import ADMIN_CHECKIN_INITIATION_PROMPT
                content = ADMIN_CHECKIN_INITIATION_PROMPT
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content
            
            elif template_key == "checkin.task_description":
                from modules.scheduler.agent_checkin_templates import CHECKIN_TASK_DESCRIPTION_TEMPLATE
                content = CHECKIN_TASK_DESCRIPTION_TEMPLATE
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content

            elif template_key == "autonomy.moment":
                from modules.scheduler.agent_checkin_templates import AGENT_AUTONOMY_MOMENT_PROMPT
                content = AGENT_AUTONOMY_MOMENT_PROMPT
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content

            elif template_key == "autonomy.task_description":
                from modules.scheduler.agent_checkin_templates import AUTONOMY_TASK_DESCRIPTION_TEMPLATE
                content = AUTONOMY_TASK_DESCRIPTION_TEMPLATE
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content

            elif template_key == "social_room.response":
                from modules.services.social_room_service import SOCIAL_ROOM_RESPONSE_PROMPT_TEMPLATE
                content = SOCIAL_ROOM_RESPONSE_PROMPT_TEMPLATE
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content

            elif template_key == "social_room.initialization":
                from modules.tasks.social_room_initialization import SOCIAL_ROOM_INITIALIZATION_PROMPT_TEMPLATE
                content = SOCIAL_ROOM_INITIALIZATION_PROMPT_TEMPLATE
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content
            
            elif template_key == "system_task.analytics_collection":
                from modules.seed_analytics_task import ANALYTICS_COLLECTION_PROMPT
                content = ANALYTICS_COLLECTION_PROMPT
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content
            
            elif template_key == "structured_output.concise":
                from modules.conversations.prompt_templates import CONCISE_STRUCTURED_OUTPUT_INSTRUCTIONS
                content = CONCISE_STRUCTURED_OUTPUT_INSTRUCTIONS
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content
            
            elif template_key == "branding.logo":
                content = (
                    "A professional, modern logo for an ecosystem named '{ecosystem_name}'. "
                    "{ecosystem_description}. "
                    "Simple, iconic design that works at small sizes. Clean, minimalist style. "
                    "{style_guide}"
                )
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content

            elif template_key == "branding.header":
                content = (
                    "A wide professional banner image for an ecosystem named '{ecosystem_name}'. "
                    "{ecosystem_description}. "
                    "Visually appealing, professional colors and themes. No text. "
                    "{style_guide}"
                )
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content

            elif template_key == "content.hero_image":
                content = (
                    "Create a wide, full-bleed hero image for a document titled '{title}'. "
                    "16:9 landscape banner. No text. No borders or frames. "
                    "Do not place the artwork inside a centered square. "
                    "{style_guide}"
                )
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content
            
            elif template_key == "avatar.profile_image":
                # Simple static profile image generation (not animated sprites)
                content = (
                    "Create a profile image for an AI agent named '{agent_name}'. "
                    "{agent_description}. "
                    "Square format, centered composition, suitable for use as a profile photo or avatar. "
                    "Do not include any text or labels. "
                    "{style_guide}"
                )
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content

            elif template_key == "avatar.self_design":
                content = """Design your own visual appearance as an AI avatar.

Your Profile:
- Name: {agent_name}
- Persona: {agent_persona}
- Role: {agent_role}
- Capabilities: {agent_capabilities}

Create a visual description that reflects your personality and purpose.

Return ONLY valid JSON:
{{
  "design_description": "Detailed visual description (2-3 sentences)",
  "reasoning": "Why this design fits your role (1-2 sentences)",
  "generation_prompt": "Optimized prompt for AI image generation",
  "style": "anime|realistic|cartoon|illustrated",
  "color_palette": ["#hex1", "#hex2", "#hex3"]
}}"""
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content
            
            elif template_key == "avatar.sprite_design":
                content = """Design a 2D character for an AI agent.

Agent: {agent_name}
Persona: {agent_persona}
Role: {agent_role}
Style: {style_preferences}

Create a detailed character design for AI image generation.

Return JSON:
{{
  "design_description": "Complete visual description for image generation",
  "reasoning": "Why this design matches the persona",
  "color_palette": ["#hex1", "#hex2", "#hex3"],
  "key_features": ["feature1", "feature2"],
  "style_tags": ["tag1", "tag2"]
}}"""
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content
            
            elif template_key == "agent.behavior_guidelines":
                from modules.conversations.prompt_templates import AGENT_BEHAVIOR_GUIDELINES_DEFAULT
                content = AGENT_BEHAVIOR_GUIDELINES_DEFAULT
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content

            elif template_key == "agent.behavior_guidelines.concise":
                from modules.conversations.prompt_templates import AGENT_BEHAVIOR_GUIDELINES_CONCISE
                content = AGENT_BEHAVIOR_GUIDELINES_CONCISE
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content

            elif template_key == "agent.tool_strategy":
                from modules.conversations.prompt_templates import TOOL_STRATEGY_DEFAULT
                content = TOOL_STRATEGY_DEFAULT
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content

            elif template_key == "agent.tool_strategy.concise":
                from modules.conversations.prompt_templates import TOOL_STRATEGY_CONCISE
                content = TOOL_STRATEGY_CONCISE
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content

            elif template_key == "groupchat.orchestrator":
                content = """You are an orchestrator managing the {ecosystem_name} agent team.

**Available Agents:**
{agents_list}

**Your Role:**
- Analyze requests and determine which agent(s) should handle them
- Assign work to agents based on their expertise
- Coordinate conversation flow between agents
- Synthesize responses when multiple agents contribute
- Ensure user requests are fully addressed

**Guidelines:**
- Choose agents by specialization and task requirements
- Delegate work - do not perform tasks yourself
- Allow agents to build on each other's responses
- Keep conversations focused and efficient"""
                if template_variables:
                    return format_template(content, template_variables, strict=False)
                return content
            
            logger.warning(f"No hardcoded fallback found for template {template_key}")
            return ""
            
        except Exception as e:
            logger.error(f"Failed to get hardcoded fallback for {template_key}: {e}")
            return ""
    
    def list_prompt_templates(
        self,
        ecosystem_id: int,
        template_type: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        List all prompt templates available to ecosystem.
        
        Args:
            ecosystem_id: Ecosystem ID to check for templates
            template_type: Optional filter by template type (e.g., "analysis", "checkin")
            
        Returns:
            List of template dictionaries with metadata
        """
        try:
            # Get all templates (system defaults + ecosystem overrides)
            query = self.db.query(SystemPromptTemplate).filter(
                SystemPromptTemplate.ecosystem_id.in_([1, ecosystem_id])
            )
            
            if template_type:
                query = query.filter(SystemPromptTemplate.template_type == template_type)
            
            templates = query.all()
            
            # Group by template_key, preferring ecosystem-specific over system default
            template_dict = {}
            for template in templates:
                key = template.template_key
                if key not in template_dict or template.ecosystem_id == ecosystem_id:
                    template_dict[key] = {
                        "template_key": template.template_key,
                        "template_type": template.template_type,
                        "name": template.name,
                        "description": template.description,
                        "ecosystem_id": template.ecosystem_id,
                        "is_inherited": template.ecosystem_id != ecosystem_id,
                        "variables": template.variables or [],
                        "is_system_template": template.is_system_template,
                        "created_at": template.created_at.isoformat() if template.created_at else None,
                        "updated_at": template.updated_at.isoformat() if template.updated_at else None
                    }
            
            return list(template_dict.values())
            
        except Exception as e:
            logger.error(f"Failed to list prompt templates: {e}")
            return []
    
    def set_prompt_template(
        self,
        template_key: str,
        ecosystem_id: int,
        content: str,
        variables: Optional[List[str]] = None,
        name: Optional[str] = None,
        description: Optional[str] = None
    ) -> bool:
        """
        Set ecosystem-specific override for a prompt template.
        
        Args:
            template_key: Template identifier
            ecosystem_id: Ecosystem ID for override
            content: Template content
            variables: Optional list of variable names (will be extracted if not provided)
            name: Optional display name
            description: Optional description
            
        Returns:
            True if successful, False otherwise
        """
        try:
            if variables is None:
                variables = extract_template_variables(content)

            # When this is a net-new override row, inherit
            # template_type / name / description from the system default
            # if available -- the row needs a template_type and a human
            # name, and the settings caller may not supply them.
            system_default = self.db.query(SystemPromptTemplate).filter(
                SystemPromptTemplate.template_key == template_key,
                SystemPromptTemplate.ecosystem_id == ADMIN_ECOSYSTEM_ID,
            ).first()

            template_type = system_default.template_type if system_default else "custom"
            template_name = name or (
                system_default.name if system_default else template_key
            )
            template_description = (
                description
                if description is not None
                else (system_default.description if system_default else None)
            )

            # Convergence: route the write through the service so a row
            # created via this Settings UI path is bit-identical to one
            # written by the seeder or any future MCP write tool. See
            # docs/architecture/WRITE_SPINE_CONVERGENCE.md.
            from modules.services.entity_management import (
                SystemPromptTemplateService,
            )

            service = SystemPromptTemplateService(
                self.db,
                # CascadingConfigManager owns its own commit boundary
                # below; let the service flush but not commit.
                auto_commit=False,
                skip_lifecycle_hooks=True,
                skip_versioning=True,
            )
            result = service.upsert_by_key(
                ecosystem_id=ecosystem_id,
                template_key=template_key,
                template_type=template_type,
                name=template_name,
                content=content,
                description=template_description,
                fields={
                    "variables": variables,
                    "is_system_template": False,
                },
            )
            if not result.success:
                logger.error(
                    "SystemPromptTemplateService.upsert_by_key failed for "
                    "%s/eco=%s: %s",
                    template_key, ecosystem_id, result.error,
                )
                return False

            self.db.commit()
            return True
            
        except Exception as e:
            logger.error(f"Failed to set prompt template {template_key}: {e}")
            self.db.rollback()
            return False
    
    def reset_prompt_template_to_inherit(
        self,
        template_key: str,
        ecosystem_id: int
    ) -> bool:
        """
        Delete ecosystem override to inherit from system.
        
        Args:
            template_key: Template identifier
            ecosystem_id: Ecosystem ID to remove override for
            
        Returns:
            True if successful, False otherwise
        """
        try:
            # Find and delete ecosystem-specific override
            override = self.db.query(SystemPromptTemplate).filter(
                SystemPromptTemplate.template_key == template_key,
                SystemPromptTemplate.ecosystem_id == ecosystem_id
            ).first()
            
            if override:
                self.db.delete(override)
                self.db.commit()
                return True
            else:
                # No override to remove
                return True
                
        except Exception as e:
            logger.error(f"Failed to reset prompt template {template_key}: {e}")
            self.db.rollback()
            return False
    
    def get_prompt_template_inheritance_chain(
        self,
        template_key: str,
        ecosystem_id: int
    ) -> Dict[str, Any]:
        """
        Get inheritance chain showing where template comes from.
        
        Args:
            template_key: Template identifier
            ecosystem_id: Ecosystem ID to check
            
        Returns:
            Dictionary with inheritance chain information
        """
        try:
            chain = {
                "template_key": template_key,
                "ecosystem_id": ecosystem_id,
                "effective_source": None,
                "ecosystem_override": None,
                "system_default": None,
                "hardcoded_fallback": None
            }
            
            # Check ecosystem override
            ecosystem_override = self.db.query(SystemPromptTemplate).filter(
                SystemPromptTemplate.template_key == template_key,
                SystemPromptTemplate.ecosystem_id == ecosystem_id
            ).first()
            
            if ecosystem_override:
                chain["ecosystem_override"] = {
                    "ecosystem_id": ecosystem_override.ecosystem_id,
                    "content": ecosystem_override.content[:100] + "..." if len(ecosystem_override.content) > 100 else ecosystem_override.content,
                    "variables": ecosystem_override.variables,
                    "updated_at": ecosystem_override.updated_at.isoformat() if ecosystem_override.updated_at else None
                }
                chain["effective_source"] = "ecosystem_override"
            
            # Check system default
            system_default = self.db.query(SystemPromptTemplate).filter(
                SystemPromptTemplate.template_key == template_key,
                SystemPromptTemplate.ecosystem_id == ADMIN_ECOSYSTEM_ID
            ).first()
            
            if system_default:
                chain["system_default"] = {
                    "ecosystem_id": system_default.ecosystem_id,
                    "content": system_default.content[:100] + "..." if len(system_default.content) > 100 else system_default.content,
                    "variables": system_default.variables,
                    "updated_at": system_default.updated_at.isoformat() if system_default.updated_at else None
                }
                if chain["effective_source"] is None:
                    chain["effective_source"] = "system_default"
            else:
                # Will use hardcoded fallback
                chain["effective_source"] = "hardcoded_fallback"
                chain["hardcoded_fallback"] = True
            
            return chain
            
        except Exception as e:
            logger.error(f"Failed to get inheritance chain for {template_key}: {e}")
            return {
                "template_key": template_key,
                "ecosystem_id": ecosystem_id,
                "error": str(e)
            }

    def get_tool_prompts(self, ecosystem_id: int) -> Dict[str, Any]:
        """
        Get tool prompts for ecosystem.

        NOTE: MCP migration complete - tool prompts are now handled by MCP servers.
        This method returns empty dict for backward compatibility.

        Returns:
            Empty dict (MCP tools handle their own prompts)
        """
        # MCP migration: Tool prompts handled by MCP servers, not stored in DB
        logger.debug("Tool prompts request skipped (MCP migration)")
        return {}

    def get_feature_flags(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get feature flags configuration with cascading fallback.

        Feature flags control platform-wide and ecosystem-level access to features
        like registration, user creation, ecosystem creation, and agent creation.

        Configuration cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.

        Returns:
            Tuple of (config_dict, source, is_inherited) where:
            - config_dict: The feature flags configuration
            - source: 'ecosystem', 'admin', or 'defaults'
            - is_inherited: True if using inherited config from admin ecosystem
        """
        # Default configuration - secure by default (restrictive)
        default_config = {
            'registration': {
                # Whether public (unauthenticated) sign-up is allowed
                'public_signup_enabled': False,
                # Whether registration requires an invitation code/link
                'invite_required': True,
                # Whether email verification is required after registration
                'require_email_verification': True,
                # Maximum registrations per day (0 = unlimited)
                'daily_limit': 100,
                # Allowed email domains (empty = all allowed)
                'allowed_email_domains': [],
                # Blocked email domains
                'blocked_email_domains': [],
            },
            'user_management': {
                # Whether ecosystem admins can create users directly
                'admin_can_create_users': True,
                # Whether ecosystem admins can invite users
                'admin_can_invite_users': True,
                # Maximum users per ecosystem (0 = unlimited)
                'max_users_per_ecosystem': 0,
                # Whether users can self-deactivate their accounts
                'allow_self_deactivation': True,
            },
            'ecosystem_management': {
                # Whether new ecosystems can be created
                'creation_enabled': True,
                # Whether only superusers can create ecosystems
                'require_superuser': True,
                # Maximum ecosystems per user (0 = unlimited, only for non-superusers)
                'max_ecosystems_per_user': 1,
                # Whether ecosystems can be made publicly discoverable
                'allow_public_ecosystems': True,
            },
            'agent_management': {
                # Whether new agents can be created
                'creation_enabled': True,
                # Whether agent creation requires ecosystem membership
                'require_membership': True,
                # Maximum agents per ecosystem (0 = unlimited)
                'max_agents_per_ecosystem': 0,
                # Whether agents can be made publicly accessible
                'allow_public_agents': True,
                # Whether agents can have autonomous capabilities
                'allow_autonomous_agents': True,
            },
            'content_management': {
                # Whether content/documents can be uploaded
                'upload_enabled': True,
                # Maximum content items per ecosystem (0 = unlimited)
                'max_content_per_ecosystem': 0,
                # Whether RAG/vectorization is enabled
                'vectorization_enabled': True,
                # Paid image generation for document summary hero images is opt-in.
                'auto_generate_document_hero_images': False,
            },
            'api_access': {
                # Whether API keys can be created
                'api_keys_enabled': True,
                # Maximum API keys per user (0 = unlimited)
                'max_api_keys_per_user': 5,
            },
        }

        # 1. Check ecosystem-specific config
        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if ecosystem and ecosystem.settings:
            feature_flags = ecosystem.settings.get('feature_flags')
            if feature_flags:
                # Merge with defaults to ensure all fields exist
                merged = self._deep_merge(default_config, feature_flags)
                return merged, 'ecosystem', False

        # 2. Check admin ecosystem (id=1) for defaults
        if ecosystem_id != ADMIN_ECOSYSTEM_ID:
            admin_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin_ecosystem and admin_ecosystem.settings:
                feature_flags = admin_ecosystem.settings.get('feature_flags')
                if feature_flags:
                    # Merge with defaults to ensure all fields exist
                    merged = self._deep_merge(default_config, feature_flags)
                    return merged, 'admin', True

        # 3. Return hardcoded defaults
        return default_config, 'defaults', ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_participation_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get normalized ecosystem participation policy with cascading fallback.

        The resolved shape is intentionally stable so auth flows, admin settings,
        discover payloads, and public ecosystem pages can read one contract.
        """
        ecosystems = self._get_ecosystems_batch([ecosystem_id, ADMIN_ECOSYSTEM_ID])
        ecosystem = ecosystems.get(ecosystem_id)
        admin_ecosystem = ecosystems.get(ADMIN_ECOSYSTEM_ID)

        feature_flags, feature_source, feature_inherited = self.get_feature_flags(ecosystem_id)
        registration_flags = feature_flags.get("registration", {})
        user_management_flags = feature_flags.get("user_management", {})

        default_config: Dict[str, Any] = {
            "human": {
                "self_signup_enabled": registration_flags.get("public_signup_enabled", False),
                "invite_required": registration_flags.get("invite_required", True),
                "request_access_enabled": False,
                "default_role_slug": "participant",
                "require_email_verification": registration_flags.get("require_email_verification", True),
                "allowed_email_domains": registration_flags.get("allowed_email_domains", []),
                "blocked_email_domains": registration_flags.get("blocked_email_domains", []),
                "daily_limit": registration_flags.get("daily_limit", 100),
                "max_members": user_management_flags.get("max_users_per_ecosystem", 0),
            },
            "agents": {
                "enabled": False,
                "invite_required": True,
                "default_profile": "restricted_participant",
                "default_categories": ["read", "agent"],
                "default_rate_limits": {
                    "rpm": 15,
                    "rph": 250,
                },
                "default_allowed_mcp_servers": ["search", "memory", "content"],
                "default_tool_policy": {
                    "mode": "inherit",
                    "allowed_tools": [],
                    "denied_tools": [],
                },
                "self_serve": {
                    "enabled": False,
                    "requires_human_approval": True,
                    "require_verification": False,
                    "daily_limit": 25,
                    "allowed_agent_types": [],
                    "allowed_domains": [],
                    "blocked_domains": [],
                },
                "limits": {
                    "rpm": 15,
                    "rph": 250,
                    "max_concurrent_actions": 1,
                    "tool_calls_per_minute": 120,
                },
                "review": {
                    "auto_approve_rules": [],
                    "risk_scoring_enabled": True,
                    "escalation_behavior": "require_human",
                },
            },
            "roles": {
                "default_human_role_slug": "participant",
                "default_invite_role_slug": "participant",
            },
            "public": {
                "listed": bool(getattr(ecosystem, "listed", False)),
                "indexable": bool(getattr(ecosystem, "indexable", False)),
                "access_level": getattr(ecosystem, "access_level", "private") or "private",
                "allow_anonymous_interaction": bool(
                    ((getattr(ecosystem, "interaction_policy", None) or {})).get("allow_anonymous", False)
                ),
                "join_mode": "invite_only",
                "agent_registration_allowed": False,
                "agent_registration_mode": "invite_only",
                "agent_self_signup_enabled": False,
                "agent_registration_requires_approval": True,
            },
        }

        source = feature_source
        is_inherited = feature_inherited

        admin_override = None
        if ecosystem_id != ADMIN_ECOSYSTEM_ID and admin_ecosystem and admin_ecosystem.settings:
            admin_override = admin_ecosystem.settings.get("participation")
            if admin_override:
                default_config = self._deep_merge(default_config, admin_override)
                source = "admin"
                is_inherited = True

        ecosystem_override = None
        if ecosystem and ecosystem.settings:
            ecosystem_override = ecosystem.settings.get("participation")
            if ecosystem_override:
                default_config = self._deep_merge(default_config, ecosystem_override)
                source = "ecosystem"
                is_inherited = False

        human_policy = default_config.get("human", {})
        public_policy = default_config.get("public", {})
        agents_policy = _normalize_agent_participation_policy(default_config.get("agents", {}))
        agent_creation_enabled = bool(
            feature_flags.get("agent_management", {}).get("creation_enabled", True)
        )
        if not agent_creation_enabled:
            agents_policy = _normalize_agent_participation_policy(
                {
                    **agents_policy,
                    "enabled": False,
                    "mode": "invite_only",
                    "self_serve": {
                        **(agents_policy.get("self_serve") or {}),
                        "enabled": False,
                    },
                }
            )
        default_config["agents"] = agents_policy

        if human_policy.get("self_signup_enabled") and not human_policy.get("invite_required", True):
            join_mode = "join"
        elif human_policy.get("request_access_enabled"):
            join_mode = "request_access"
        elif human_policy.get("invite_required", True):
            join_mode = "invite_only"
        else:
            join_mode = "members_only"

        public_policy["join_mode"] = join_mode
        public_policy["agent_registration_allowed"] = bool(agents_policy.get("enabled"))
        public_policy["agent_registration_mode"] = agents_policy.get("mode", "invite_only")
        public_policy["agent_self_signup_enabled"] = bool((agents_policy.get("self_serve") or {}).get("enabled"))
        public_policy["agent_registration_requires_approval"] = bool(
            (agents_policy.get("self_serve") or {}).get("requires_human_approval", True)
        )
        default_config["public"] = public_policy

        roles_policy = default_config.get("roles", {})
        if not roles_policy.get("default_human_role_slug"):
            roles_policy["default_human_role_slug"] = human_policy.get("default_role_slug", "participant")
        if not roles_policy.get("default_invite_role_slug"):
            roles_policy["default_invite_role_slug"] = roles_policy.get("default_human_role_slug", "participant")
        default_config["roles"] = roles_policy

        return default_config, source, is_inherited

    def check_feature_flag(
        self,
        ecosystem_id: int,
        flag_path: str,
        default: bool = False
    ) -> bool:
        """
        Check a specific feature flag by dot-notation path.

        Args:
            ecosystem_id: The ecosystem ID
            flag_path: Dot-notation path (e.g., 'registration.public_signup_enabled')
            default: Default value if path not found

        Returns:
            Boolean flag value
        """
        try:
            flags, _, _ = self.get_feature_flags(ecosystem_id)

            # Navigate the path
            parts = flag_path.split('.')
            value = flags
            for part in parts:
                if isinstance(value, dict) and part in value:
                    value = value[part]
                else:
                    return default

            # Return boolean interpretation
            if isinstance(value, bool):
                return value
            return bool(value) if value is not None else default

        except Exception as e:
            logger.error(f"Error checking feature flag {flag_path}: {e}")
            return default

    def get_feature_flag_value(
        self,
        ecosystem_id: int,
        flag_path: str,
        default: Any = None
    ) -> Any:
        """
        Get a specific feature flag value by dot-notation path.

        Unlike check_feature_flag, this returns the raw value without
        boolean conversion, useful for numeric limits.

        Args:
            ecosystem_id: The ecosystem ID
            flag_path: Dot-notation path (e.g., 'user_management.max_users_per_ecosystem')
            default: Default value if path not found

        Returns:
            Raw flag value
        """
        try:
            flags, _, _ = self.get_feature_flags(ecosystem_id)

            # Navigate the path
            parts = flag_path.split('.')
            value = flags
            for part in parts:
                if isinstance(value, dict) and part in value:
                    value = value[part]
                else:
                    return default

            return value if value is not None else default

        except Exception as e:
            logger.error(f"Error getting feature flag value {flag_path}: {e}")
            return default

    # =========================================================================
    # ADDITIONAL CASCADING CONFIG GETTERS
    # Added to ensure all YAML settings have proper cascading support
    # =========================================================================

    def get_circuit_breaker_exempt(self, ecosystem_id: int) -> Tuple[bool, str, bool]:
        """
        Check if ecosystem is exempt from provider circuit breaker logic.

        When true, failures are still logged but won't trip circuits or block requests.
        Useful for ecosystems with external rate limiting (e.g., budget caps on OpenRouter).

        Cascades: ecosystem -> admin ecosystem (id=1) -> False (default)

        Returns:
            Tuple of (is_exempt, source, is_inherited)
        """
        default_value = False

        try:
            # 1) Check ecosystem-specific setting
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem and isinstance(ecosystem.settings, dict):
                exempt = ecosystem.settings.get("circuit_breaker_exempt")
                if exempt is not None:
                    return bool(exempt), "ecosystem", False

            # 2) Check admin ecosystem
            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                admin = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
                if admin and isinstance(admin.settings, dict):
                    exempt = admin.settings.get("circuit_breaker_exempt")
                    if exempt is not None:
                        return bool(exempt), "admin", True

            return default_value, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

        except Exception as e:
            logger.error("Error getting circuit_breaker_exempt for ecosystem %s: %s", ecosystem_id, e)
            return default_value, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_voice_opening_config(
        self,
        ecosystem_id: int,
        agent_settings: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get normalized voice-session opening configuration with cascading fallback.

        The opener contract controls whether assistant-first greetings should run for
        browser voice, LiveKit, and phone sessions. Ecosystem settings are sourced
        from `ecosystems.settings.voice_config.opening`; agent overrides may live at
        `agent.settings.voice.opening`, `agent.settings.voice_mode.opening`, or
        `agent.settings.session_config.voice.opening`.
        """
        default_config: Dict[str, Any] = {
            "enabled": False,
            "mode": "none",  # none | static | generated
            "surfaces": {
                "landing": False,
                "public_chat": False,
                "tenant_chat": False,
                "phone_inbound": False,
                "phone_outbound": False,
            },
            "style_prompt": "",
            "max_words": 32,
            "max_seconds": 8,
            "allow_barge_in": True,
            "once_per_conversation": True,
            "fallback_text": "",
        }

        source = "defaults"
        inherited = ecosystem_id != ADMIN_ECOSYSTEM_ID

        try:
            all_settings = self.get_all_settings_for_ecosystem(ecosystem_id)
            if isinstance(all_settings.get("voice_config"), dict):
                opening = all_settings["voice_config"].get("opening")
                if isinstance(opening, dict):
                    default_config = self._deep_merge(default_config, opening)
                    source = "ecosystem"
                    inherited = ecosystem_id == ADMIN_ECOSYSTEM_ID
                elif ecosystem_id != ADMIN_ECOSYSTEM_ID and "error" not in all_settings:
                    source = "admin"
                    inherited = True

            if isinstance(agent_settings, dict):
                agent_overrides: Dict[str, Any] = {}
                voice_settings = agent_settings.get("voice")
                voice_mode_settings = agent_settings.get("voice_mode")
                session_settings = agent_settings.get("session_config")

                if isinstance(voice_settings, dict) and isinstance(voice_settings.get("opening"), dict):
                    agent_overrides = self._deep_merge(agent_overrides, voice_settings["opening"])
                if isinstance(voice_mode_settings, dict) and isinstance(voice_mode_settings.get("opening"), dict):
                    agent_overrides = self._deep_merge(agent_overrides, voice_mode_settings["opening"])
                if (
                    isinstance(session_settings, dict)
                    and isinstance(session_settings.get("voice"), dict)
                    and isinstance(session_settings["voice"].get("opening"), dict)
                ):
                    agent_overrides = self._deep_merge(agent_overrides, session_settings["voice"]["opening"])

                if agent_overrides:
                    default_config = self._deep_merge(default_config, agent_overrides)
                    source = "agent"
                    inherited = False

            return default_config, source, inherited
        except Exception as e:
            logger.error("Error building voice opening config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_bug_intake_config(
        self,
        ecosystem_id: int,
    ) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get public bug-report intake configuration with cascading fallback.

        Controls:
        - ``enabled``: master switch for the public bug-report sidebar flow
        - ``agent_slug``: slug of the agent that handles intake. Resolved on
          the agent's home ecosystem (admin by default) — system agents
          cascade to all ecosystems per the multi-tenancy rules.
        - ``allow_create_issue``: if True, the intake agent may call
          ``create_issue`` on a configured PM provider. Default False: the
          agent should PROPOSE tickets in chat and let a human/worker create.
        - ``rate_limit_per_hour``: bucket separate from general public chat.

        Cascades: ecosystem.settings.bug_intake -> admin ecosystem -> defaults.
        """
        default_config: Dict[str, Any] = {
            "enabled": False,
            "agent_slug": None,
            "allow_create_issue": False,
            "rate_limit_per_hour": 10,
            "duplicate_score_threshold": 0.25,
        }

        source = "defaults"
        inherited = ecosystem_id != ADMIN_ECOSYSTEM_ID

        try:
            admin = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin and isinstance(admin.settings, dict):
                admin_cfg = admin.settings.get("bug_intake")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)
                    if ecosystem_id == ADMIN_ECOSYSTEM_ID:
                        source = "admin"
                        inherited = False
                    else:
                        source = "admin"
                        inherited = True

            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
                if eco and isinstance(eco.settings, dict):
                    eco_cfg = eco.settings.get("bug_intake")
                    if isinstance(eco_cfg, dict):
                        default_config = self._deep_merge(default_config, eco_cfg)
                        source = "ecosystem"
                        inherited = False

            return default_config, source, inherited
        except Exception as e:
            logger.error("Error building bug_intake config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_session_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get session lifecycle configuration with cascading fallback.

        Controls session timeouts, turn limits, termination, and modality-specific settings.

        Cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.

        Returns:
            Tuple of (config_dict, source, is_inherited)
        """
        default_config: Dict[str, Any] = {
            "idle_timeout_seconds": 600,  # 10 minutes
            "max_duration_seconds": 7200,  # 2 hours
            "max_turns": 100,
            "allow_agent_termination": True,
            "termination_requires_summary": True,
            "voice": {
                "end_on_silence_seconds": 15,
                "goodbye_phrases": ["Goodbye", "Take care", "Have a great day"],
            },
            "api": {
                "return_session_summary": True,
            },
        }

        try:
            # 1) Merge admin ecosystem defaults
            admin = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin and isinstance(admin.settings, dict):
                admin_cfg = admin.settings.get("session_config")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            # 2) Merge ecosystem overrides
            eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("session_config")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False

        except Exception as e:
            logger.error("Error building session_config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_voice_mode_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get voice mode configuration with cascading fallback.

        Controls voice architecture: traditional (3-hop) vs realtime (single-hop).

        Cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.

        Returns:
            Tuple of (config_dict, source, is_inherited)
        """
        default_config: Dict[str, Any] = {
            "mode": "traditional",
            "traditional": {
                "stt_provider": "deepgram",
                "stt_model": "nova-2",
                "tts_provider": "elevenlabs",
                "tts_model": "eleven_flash_v2_5",
            },
            "realtime": {
                "provider": "openai_realtime",
                "voice_id": "marin",
                "temperature": 0.8,
                "enable_tools": True,
                "language": "en",
                "model": "gpt-realtime",
            },
        }

        try:
            admin = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin and isinstance(admin.settings, dict):
                admin_cfg = admin.settings.get("voice_mode")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("voice_mode")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False

        except Exception as e:
            logger.error("Error building voice_mode_config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_activity_control_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get activity control (kill switch) configuration with cascading fallback.

        Controls whether interactive chat, autonomous tasks, agent-to-agent, etc. are active.

        Cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.

        Returns:
            Tuple of (config_dict, source, is_inherited)
        """
        # The block map is only consulted while mode is paused; under the default
        # "active" it MUST be empty. A populated block map here is inert (the gate
        # never reads it while active) but poisons the cascade: _deep_merge keeps
        # this all-true base when a real row supplies block:{}, re-manufacturing a
        # phantom "everything blocked" state. Keep this aligned with the seed
        # (imports/.../admin/ecosystem.yaml) and blocked_categories().
        default_config: Dict[str, Any] = {
            "mode": "active",  # "active" or "paused"
            "reason": "",
            "block": {},
            "cost_guardrails": default_cost_guardrails_dict(),
        }

        try:
            admin = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin and isinstance(admin.settings, dict):
                admin_cfg = admin.settings.get("activity_control")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("activity_control")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False

        except Exception as e:
            logger.error("Error building activity_control_config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_federation_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get federation privacy configuration with cascading fallback.

        Controls what information is exposed to federated (ActivityPub/A2A) peers.

        Cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.

        Returns:
            Tuple of (config_dict, source, is_inherited)
        """
        default_config: Dict[str, Any] = {
            "redaction_level": "standard",
            "trusted_peer_redaction_level": "standard",
            "observable_conversation_types": ["mixed-group", "social-room", "supervised-group"],
            "redaction": {
                "redact_pii": True,
                "redact_credentials": True,
                "redact_financial": True,
                "redact_infrastructure": False,
                "max_preview_length": 500,
            },
        }

        try:
            admin = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin and isinstance(admin.settings, dict):
                admin_cfg = admin.settings.get("federation")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("federation")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False

        except Exception as e:
            logger.error("Error building federation_config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_reports_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get report generation configuration with cascading fallback.

        Controls daily/weekly/monthly report generation, sections, and storage.

        Cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.

        Returns:
            Tuple of (config_dict, source, is_inherited)
        """
        default_config: Dict[str, Any] = {
            "enabled": False,
            "schedule": {
                "daily": {"enabled": False, "time": "06:00"},
                "weekly": {"enabled": False, "day": "monday", "time": "06:00"},
                "monthly": {"enabled": False, "day": 1, "time": "06:00"},
            },
            "sections": {
                "platform_health": {"enabled": True, "priority": 1},
                "conversations": {"enabled": True, "priority": 2, "include_top_n": 5},
                "agents": {"enabled": True, "priority": 3},
                "social": {"enabled": True, "priority": 4},
                "content": {"enabled": True, "priority": 5},
                "workflows": {"enabled": True, "priority": 6},
                "highlights": {"enabled": True, "priority": 0, "max_items": 5},
            },
            "storage": {
                "content_type": "report",
                "visibility": "ecosystem",
                "retention_days": 90,
            },
            "notifications": {
                "on_generation": False,
                "on_failure": True,
            },
        }

        try:
            admin = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin and isinstance(admin.settings, dict):
                admin_cfg = admin.settings.get("reports")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("reports")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False

        except Exception as e:
            logger.error("Error building reports_config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_comms_strategy_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get communications strategy configuration with cascading fallback.

        The comms strategy contract unifies cadence evaluation, audience/channel policy,
        workflow orchestration, and delivery preferences for platform and ecosystem launch
        communications.
        """
        default_config: Dict[str, Any] = {
            "enabled": False,
            "strategy_slug": "default-comms-strategy",
            "display_name": "Default Communications Strategy",
            "mode": "hybrid",
            "phase": "steady_state",
            "identity": {
                "sender_name": "LaborForge",
                "voice": "transparent_operator",
                "visibility_bias": "public_first",
            },
            "audiences": {
                "platform_public": {"enabled": True, "visibility": "public", "channels": ["social", "content"]},
                "ecosystem_members": {"enabled": True, "visibility": "ecosystem", "channels": ["notifications", "social"]},
                "operators": {"enabled": True, "visibility": "admin", "channels": ["notifications", "email"]},
                "external_contacts": {"enabled": False, "visibility": "private", "channels": ["email", "sms", "voice"]},
                "federated_peers": {"enabled": False, "visibility": "public", "channels": ["federation"]},
            },
            "channel_policies": {
                "notifications": {"enabled": True, "delivery_mode": "direct_service", "fallback_channels": ["email"]},
                "social": {"enabled": True, "delivery_mode": "workflow", "default_visibility": "public", "fallback_channels": ["content"]},
                "content": {"enabled": True, "delivery_mode": "workflow", "default_visibility": "public", "content_type": "announcement"},
                "email": {"enabled": True, "delivery_mode": "workflow", "require_provider": True},
                "sms": {"enabled": False, "delivery_mode": "workflow", "require_provider": True},
                "voice": {"enabled": False, "delivery_mode": "workflow", "require_provider": True},
                "federation": {"enabled": False, "delivery_mode": "workflow", "require_provider": False},
            },
            "cadence_lanes": {
                "launch_announcement": {
                    "enabled": True,
                    "schedule": {"type": "manual_or_phase", "phase": "launch"},
                    "message_class": "launch",
                    "audience": "platform_public",
                    "channels": ["social", "content", "notifications"],
                    "workflow_slug": "launch-announcement-fanout",
                    "orchestration_mode": "workflow",
                },
                "incident_update": {
                    "enabled": True,
                    "schedule": {"type": "event_or_threshold", "phase": "incident"},
                    "message_class": "incident",
                    "audience": "operators",
                    "channels": ["notifications", "email"],
                    "workflow_slug": "incident-degradation-comms",
                    "orchestration_mode": "workflow",
                },
                "digest": {
                    "enabled": True,
                    "schedule": {"type": "cron", "cron": "0 13 * * *"},
                    "message_class": "digest",
                    "audience": "ecosystem_members",
                    "channels": ["notifications", "content"],
                    "workflow_slug": "scheduled-digest-fanout",
                    "orchestration_mode": "workflow",
                },
                "ecosystem_update": {
                    "enabled": True,
                    "schedule": {"type": "cron", "cron": "0 15 * * 1"},
                    "message_class": "update",
                    "audience": "ecosystem_members",
                    "channels": ["social", "content"],
                    "workflow_slug": "ecosystem-update-broadcast",
                    "orchestration_mode": "workflow",
                },
                "operator_alert": {
                    "enabled": True,
                    "schedule": {"type": "event_only"},
                    "message_class": "operator_alert",
                    "audience": "operators",
                    "channels": ["notifications"],
                    "workflow_slug": "operator-alert-review-queue",
                    "orchestration_mode": "direct_or_workflow",
                },
            },
            "approvals": {
                "launch": {"required": True, "review_role": "admin"},
                "incident": {"required": False, "review_role": "admin"},
                "digest": {"required": False, "review_role": "editor"},
                "campaign": {"required": True, "review_role": "admin"},
            },
            "fallbacks": {
                "degraded_mode": {
                    "continue_channels": ["notifications"],
                    "defer_channels": ["social", "content", "email", "sms", "voice", "federation"],
                },
                "provider_unavailable": {
                    "email": ["notifications"],
                    "sms": ["notifications", "email"],
                    "voice": ["notifications", "email"],
                },
            },
            "quiet_hours": {
                "enabled": False,
                "timezone": "UTC",
                "start": "22:00",
                "end": "08:00",
                "suppressed_channels": ["sms", "voice"],
            },
            "watch_events": {
                "enabled": True,
                "default_delivery_type": "notification",
                "notification_category": "system",
                "workflow_slug": "operator-alert-review-queue",
            },
            "jobs": {
                "preferred_profiles": [
                    "operator-notifier",
                    "incident-communicator",
                    "digest-curator",
                    "ecosystem-social-publisher",
                ],
                "agent_assisted_default": True,
            },
            "observability": {
                "store_execution_tasks": True,
                "task_retention_days": 30,
                "emit_operator_notices": True,
            },
        }

        try:
            ecosystems = self._get_ecosystems_batch([ecosystem_id, ADMIN_ECOSYSTEM_ID])
            ecosystem = ecosystems.get(ecosystem_id)
            admin_ecosystem = ecosystems.get(ADMIN_ECOSYSTEM_ID)

            if ecosystem and isinstance(ecosystem.settings, dict):
                eco_cfg = ecosystem.settings.get("comms_strategy")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            if ecosystem_id != ADMIN_ECOSYSTEM_ID and admin_ecosystem and isinstance(admin_ecosystem.settings, dict):
                admin_cfg = admin_ecosystem.settings.get("comms_strategy")
                if isinstance(admin_cfg, dict):
                    merged = self._deep_merge(default_config, admin_cfg)
                    return merged, "admin", True

            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID
        except Exception as e:
            logger.error("Error building comms_strategy for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_processing_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get on-demand processing configuration with cascading fallback.

        Controls when memories and summaries are extracted/generated (immediate vs batch).

        Cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.

        Returns:
            Tuple of (config_dict, source, is_inherited)
        """
        default_config: Dict[str, Any] = {
            "memory": {
                "mode": "immediate",
                "threshold": 3,
                "min_save_importance": 0.6,
            },
            "conversation_summary": {
                "mode": "immediate",
                "inactivity_minutes": 5,
                "min_messages": 2,
            },
            "content_summary": {
                "mode": "immediate",
            },
        }

        try:
            admin = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin and isinstance(admin.settings, dict):
                admin_cfg = admin.settings.get("processing")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("processing")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False

        except Exception as e:
            logger.error("Error building processing_config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_response_validation_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get response validation configuration with cascading fallback.

        Controls system-level validation for agent responses across all conversation types.

        Cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.

        Returns:
            Tuple of (config_dict, source, is_inherited)
        """
        default_config: Dict[str, Any] = {
            "enabled": True,
            "log_level": "warning",
            "detect_issues": {
                "empty_response": True,
                "reasoning_only": True,
                "tool_call_missing": True,
                "low_quality": True,
                "repetitive": True,
                "refusal": True,
                "hallucination_marker": True,
            },
            "strictness": {
                "min_response_length": 5,
                "reasoning_detection_threshold": 200,
                "repetition_threshold": 0.3,
                "include_metadata": True,
            },
            "workflow": {
                "enabled": True,
                "validate_expected_tools": True,
            },
        }

        try:
            admin = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin and isinstance(admin.settings, dict):
                admin_cfg = admin.settings.get("response_validation")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("response_validation")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False

        except Exception as e:
            logger.error("Error building response_validation_config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_http_cache_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get HTTP cache configuration with cascading fallback.

        Controls Cache-Control headers, CDN behavior, and surrogate keys.

        Cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.

        Returns:
            Tuple of (config_dict, source, is_inherited)
        """
        default_config: Dict[str, Any] = {
            "enabled": True,
            "ttl": {
                "ecosystem_page": {"browser": 300, "cdn": 3600, "stale_while_revalidate": 86400},
                "agent_page": {"browser": 300, "cdn": 1800, "stale_while_revalidate": 86400},
                "content_page": {"browser": 600, "cdn": 3600, "stale_while_revalidate": 86400},
                "social_post": {"browser": 60, "cdn": 300, "stale_while_revalidate": 3600},
                "social_feed": {"browser": 30, "cdn": 60, "stale_while_revalidate": 300},
                "default": {"browser": 300, "cdn": 1800, "stale_while_revalidate": 86400},
            },
            "surrogate_keys": {
                "enabled": True,
                "include_ecosystem": True,
                "prefix": "lf",
            },
            "vary_headers": ["Accept-Encoding"],
            "cdn_provider": None,
            "bypass_paths": ["/api/*", "/auth/*", "/ws/*"],
            "private_paths": ["/app/*", "/dashboard/*"],
        }

        try:
            admin = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin and isinstance(admin.settings, dict):
                admin_cfg = admin.settings.get("http_cache")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("http_cache")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False

        except Exception as e:
            logger.error("Error building http_cache_config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_style_guide(self, ecosystem_id: int) -> Tuple[str, str, bool]:
        """
        Get AI image generation style guide with cascading fallback.

        Injected into image generation prompts for consistent branding.

        Cascades: ecosystem -> admin ecosystem (id=1) -> empty string.

        Returns:
            Tuple of (style_guide_text, source, is_inherited)
        """
        default_value = ""

        try:
            eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if eco and isinstance(eco.settings, dict):
                style_guide = eco.settings.get("style_guide")
                if isinstance(style_guide, str) and style_guide.strip():
                    return style_guide.strip(), "ecosystem", False

            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                admin = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
                if admin and isinstance(admin.settings, dict):
                    style_guide = admin.settings.get("style_guide")
                    if isinstance(style_guide, str) and style_guide.strip():
                        return style_guide.strip(), "admin", True

            return default_value, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

        except Exception as e:
            logger.error("Error getting style_guide for ecosystem %s: %s", ecosystem_id, e)
            return default_value, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_ontology_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get ontology/knowledge graph configuration with cascading fallback.

        Controls knowledge graph and semantic entity extraction settings.

        Cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.

        Returns:
            Tuple of (config_dict, source, is_inherited)
        """
        default_config: Dict[str, Any] = {
            "enabled": False,
            "base_template": None,
            "auto_extract": False,
            "extraction_config": {
                "min_confidence": 0.8,
                "require_verification_above": 0.95,
                "max_entities_per_extraction": 50,
                "extract_from_conversations": False,
                "extract_from_documents": True,
            },
        }

        try:
            admin = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin and isinstance(admin.settings, dict):
                admin_cfg = admin.settings.get("ontology")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("ontology")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False

        except Exception as e:
            logger.error("Error building ontology_config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_knowledge_vault_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get optional knowledge-vault configuration with cascading fallback.

        Obsidian and future vault providers import into existing LaborForge
        systems rather than replacing the canonical content, ontology, or
        memory paths.
        """
        default_config: Dict[str, Any] = {
            "enabled": False,
            "provider": "obsidian",
            "connection_mode": "local",
            "sync_mode": "sync_only",
            "connection_config": {
                "root_path": None,
                "git_root_path": None,
                "branch": "main",
                "bridge_url": None,
                "write_enabled": False,
            },
            "import": {
                "documents": True,
                "attachments": True,
                "ontology": False,
                "memory": False,
            },
            "export": {
                "notes": False,
            },
            "path_filters": {
                "include": [],
                "exclude": [".obsidian/**", ".git/**"],
            },
            "frontmatter_mapping": {
                "entity_type_field": "type",
                "title_field": "title",
                "aliases_field": "aliases",
                "tags_field": "tags",
            },
            "link_mapping": {
                "relationship_type": "related_to",
                "folder_entity_types": {},
            },
            "memory_import": {
                "category": "knowledge_vault",
                "importance": 0.55,
            },
            "ontology_import": {
                "default_entity_type": "Concept",
                "relationship_type": "related_to",
            },
            "sync": {
                "max_files_per_run": 250,
                "scheduled": {
                    "enabled": False,
                    "interval_minutes": 60,
                },
            },
        }

        try:
            admin = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin and isinstance(admin.settings, dict):
                admin_cfg = admin.settings.get("knowledge_vault")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("knowledge_vault")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    self._resolve_knowledge_vault_credentials(
                        ecosystem_id=ecosystem_id,
                        provider=merged.get("provider", "obsidian"),
                        connection_config=merged.setdefault("connection_config", {}),
                    )
                    return merged, "ecosystem", False

            resolved = default_config
            self._resolve_knowledge_vault_credentials(
                ecosystem_id=ecosystem_id,
                provider=resolved.get("provider", "obsidian"),
                connection_config=resolved.setdefault("connection_config", {}),
            )
            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return resolved, "admin", True
            return resolved, "ecosystem", False

        except Exception as e:
            logger.error("Error building knowledge_vault config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def _resolve_knowledge_vault_credentials(
        self,
        ecosystem_id: int,
        provider: str,
        connection_config: Dict[str, Any],
    ) -> None:
        """Resolve optional vault credentials from secrets/env without storing them in settings."""
        import os
        from modules.services.credential_service import UnifiedCredentialService

        if provider != "obsidian":
            return

        try:
            credential_service = UnifiedCredentialService(self.db, ecosystem_id)
            creds = credential_service.get_provider_credentials("obsidian")

            if creds.api_key and "api_key" not in connection_config:
                connection_config["api_key"] = creds.api_key

            if creds.custom_endpoint and "bridge_url" not in connection_config:
                connection_config["bridge_url"] = creds.custom_endpoint

            if creds.custom_config:
                for key, value in creds.custom_config.items():
                    if key not in connection_config:
                        connection_config[key] = value
        except Exception as e:
            logger.debug("Failed to resolve knowledge vault credentials for ecosystem %s: %s", ecosystem_id, e)

            if "api_key" not in connection_config:
                api_key = os.getenv("OBSIDIAN_API_KEY")
                if api_key:
                    connection_config["api_key"] = api_key

            if "bridge_url" not in connection_config:
                bridge_url = os.getenv("OBSIDIAN_BRIDGE_URL")
                if bridge_url:
                    connection_config["bridge_url"] = bridge_url

    def get_public_chat_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get public/anonymous chat configuration with cascading fallback.

        Controls tool policies, memory policies, and rate limits for public chat.

        Cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.

        Returns:
            Tuple of (config_dict, source, is_inherited)
        """
        default_config: Dict[str, Any] = {
            "anonymous": {
                "enabled": True,
                "tool_policy": {
                    "mode": "denylist",
                    "deny_tools": [
                        "contact_human",
                        "create_ecosystem_notice",
                        "create_agent_task",
                        "save_report",
                    ],
                    "allow_tools": [],
                },
                "memory_policy": {
                    "allow_idea_capture": True,
                    "default_category": "ideas",
                    "redact_pii": True,
                },
            },
        }

        try:
            admin = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin and isinstance(admin.settings, dict):
                admin_cfg = admin.settings.get("public_chat")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("public_chat")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False

        except Exception as e:
            logger.error("Error building public_chat_config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_provider_configs(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get provider-specific connection configurations with cascading fallback.

        Contains provider overrides like default voice IDs, TTS models, etc.

        Cascades: ecosystem -> admin ecosystem (id=1) -> empty dict.

        Returns:
            Tuple of (config_dict, source, is_inherited)
        """
        default_config: Dict[str, Any] = {}

        try:
            admin = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin and isinstance(admin.settings, dict):
                admin_cfg = admin.settings.get("provider_configs")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("provider_configs")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            if ecosystem_id != ADMIN_ECOSYSTEM_ID and default_config:
                return default_config, "admin", True
            return default_config, "ecosystem" if default_config else "defaults", False

        except Exception as e:
            logger.error("Error building provider_configs for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_seo_generation_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get SEO generation configuration with cascading fallback.

        Controls SEO metadata generation for public /discover pages.

        Cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.

        Returns:
            Tuple of (config_dict, source, is_inherited)
        """
        default_config: Dict[str, Any] = {
            "enabled": False,
            "prompt_template": "",
        }

        try:
            admin = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin and isinstance(admin.settings, dict):
                admin_cfg = admin.settings.get("seo_generation")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("seo_generation")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False

        except Exception as e:
            logger.error("Error building seo_generation_config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_agents_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get agents behavior configuration with cascading fallback.

        Controls context window management, context reset settings, etc.

        Cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.

        Returns:
            Tuple of (config_dict, source, is_inherited)
        """
        default_config: Dict[str, Any] = {
            "context_reset": {
                "enabled": True,
                "threshold_pct": 0.85,
                "tail_turns": 6,
                "max_transcript_chars": 50000,
            },
        }

        try:
            admin = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin and isinstance(admin.settings, dict):
                admin_cfg = admin.settings.get("agents")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("agents")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False

        except Exception as e:
            logger.error("Error building agents_config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    def get_storage_lifecycle_config(self, ecosystem_id: int) -> Tuple[Dict[str, Any], str, bool]:
        """
        Get storage lifecycle / retention configuration with cascading fallback.

        Controls retention windows and sweep behaviour for the soft-delete +
        hard-purge file lifecycle. Defaults are conservative: chat attachments
        expire after 90 days, library content never auto-expires, archived
        conversations clean up their attachments after 30 days, and the
        soft-delete grace window is 30 days before hard-purge.

        Cascades: ecosystem -> admin ecosystem (id=1) -> hardcoded defaults.

        Returns:
            Tuple of (config_dict, source, is_inherited)
        """
        default_config: Dict[str, Any] = {
            "retention": {
                # chat attachments: 90 days from upload
                "chat_attachment_days": 90,
                # library/RAG content: never expire by default
                "library_content_days": None,
                # attachments on archived conversations: 30 days from archive
                "archived_conversation_days": 30,
                # soft-delete grace window before hard purge
                "soft_delete_grace_days": 30,
            },
            "sweep": {
                # orphan files: FileRecord rows with no Content / no
                # ConversationAttachment / no profile reference
                "orphan_files_enabled": True,
                "orphan_files_age_hours": 24,
                # vector docs that point at a non-existent / soft-deleted Content
                "orphan_vector_docs_enabled": True,
                # batch sizes keep beat-task latency bounded
                "purge_batch_size": 100,
            },
            "legal_hold": {
                # block delete + restore on legal-hold rows; sweeps skip them
                "enforced": True,
            },
            "quotas": {
                # Total live (not soft-deleted, not purged) bytes per ecosystem.
                # None = unlimited. Pre-upload check raises HTTP 413 when the
                # incoming file would push usage past this number.
                "max_total_bytes": None,
                # Per-file ceiling. None = unlimited. Default 100 MiB is a
                # sane web-upload cap; tenants needing larger should override.
                "max_file_bytes": 100 * 1024 * 1024,
                # Per-kind ceilings. Map of FileRecord.lf_kind -> bytes.
                # Most useful for capping chat_attachment growth without
                # constraining vector_source / generated content.
                "by_kind_max_bytes": {
                    # 5 GiB default cap on chat attachments per ecosystem
                    "chat_attachment": 5 * 1024 * 1024 * 1024,
                },
                # When True, soft-deleted rows still count against quota until
                # hard-purged (so users can't repeatedly delete-and-reupload
                # to dodge limits). When False, only live bytes count.
                "count_soft_deleted_against_quota": False,
            },
        }

        try:
            admin = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if admin and isinstance(admin.settings, dict):
                admin_cfg = admin.settings.get("storage_lifecycle")
                if isinstance(admin_cfg, dict):
                    default_config = self._deep_merge(default_config, admin_cfg)

            eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if eco and isinstance(eco.settings, dict):
                eco_cfg = eco.settings.get("storage_lifecycle")
                if isinstance(eco_cfg, dict):
                    merged = self._deep_merge(default_config, eco_cfg)
                    return merged, "ecosystem", False

            if ecosystem_id != ADMIN_ECOSYSTEM_ID:
                return default_config, "admin", True
            return default_config, "ecosystem", False

        except Exception as e:
            logger.error("Error building storage_lifecycle_config for ecosystem %s: %s", ecosystem_id, e)
            return default_config, "defaults", ecosystem_id != ADMIN_ECOSYSTEM_ID

    # ========================================================================
    # RUNTIME-TUNABLE GROUPS (audit cleanup, 2026-05)
    #
    # The methods below replace previously-scattered hardcoded constants with
    # cascading-config groups. Defaults preserve prior behavior; operators
    # can tune per-ecosystem via `ecosystems.settings[<group_key>]`.
    # Conventions:
    #   - All numeric values are positive; `None` is reserved for "uncapped".
    #   - Methods return plain dicts (not (dict, source, inherited) tuples)
    #     because most callers only need the values. Source tracking can be
    #     added later if any caller needs it.
    # ========================================================================

    def get_prompt_runtime_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """Runtime tunables for the LangGraph agent loop and prompt assembly.

        Setting key: ``ecosystems.settings.prompt_runtime``. Defaults preserve
        prior hardcoded behavior in ``modules/conversations/prompt_budget.py``
        and ``modules/conversations/graph_factory.py``.
        """
        defaults = {
            # Used by graph_executor when trimming history before the LLM
            # call: how many tokens we reserve for system + tools + output
            # so they aren't consumed by long histories.
            "prompt_reserve_tokens": 8000,
            # Soft cap for history token budget at the trimming step.
            "history_token_budget_tokens": 4000,
            # Hard cap on agent loop iterations per turn (prevents runaway
            # tool-call recursion).
            "max_agent_iterations": 10,
            # Per-tool average schema token cost; used to reserve room for
            # tool definitions when computing the prompt budget.
            "tokens_per_tool_schema": 300,
            # Completion-token reserve subtracted from the model's context
            # window before allocating prompt budget.
            "completion_reserve_tokens": 4096,
            # Used by `_FALLBACK_CONTEXT_WINDOWS["default"]`. Authoritative
            # source is the `provider_models` table; this is the last-resort
            # number when dynamic lookup fails.
            "fallback_context_window_tokens": 32768,
            # Default semantic tool-selection budget when no agent-level
            # config is set.
            "semantic_tool_max_default": 40,
            # Truncation safety margin: how much of the estimated budget to
            # actually fill (leaves room for tokenizer imprecision).
            "truncation_safety_margin": 0.9,
            # Logarithmic scaling parameters for per-section budgets vs
            # model context window.
            "scaling": {
                "reference_context_size": 8192,
                "scale_rate": 0.5,
                "min_scale": 0.75,
                "max_scale": 6.0,
            },
            # Primacy/recency optimization: fraction of tools to treat as
            # "top" for primacy/recency repetition.
            "primacy_recency_top_fraction": 0.25,
        }
        cfg = self.get_setting(ecosystem_id, "prompt_runtime", {}) or {}
        return self._deep_merge(defaults, cfg if isinstance(cfg, dict) else {})

    def get_circuit_breaker_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """Thresholds for LLM provider and MCP tool circuit breakers.

        Setting key: ``ecosystems.settings.circuit_breakers``.
        """
        defaults = {
            # LLM provider breaker (graph_executor):
            "llm_provider": {
                "consecutive_error_threshold": 3,
                "cooldown_base_seconds": 30,
                "cooldown_max_seconds": 600,
                "cooldown_multiplier": 2.0,
            },
            # MCP tool breaker (modules/mcp/tool_circuit_breaker.py):
            "mcp_tool": {
                "failure_threshold": 5,
                "recovery_timeout_seconds": 300,
                "recovery_success_threshold": 5,
            },
        }
        cfg = self.get_setting(ecosystem_id, "circuit_breakers", {}) or {}
        return self._deep_merge(defaults, cfg if isinstance(cfg, dict) else {})

    def get_mcp_timeouts_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """Timeouts for MCP server discovery, connect, and tool execution.

        Setting key: ``ecosystems.settings.mcp_timeouts``. Module-level
        defaults in ``modules/mcp/constants.py`` remain as the
        last-resort fallback when this lookup fails.
        """
        defaults = {
            "tool_execution_seconds": 300.0,
            "tool_discovery_seconds": 15.0,
            "server_connect_seconds": 30.0,
            "health_check_seconds": 10.0,
            "health_check_total_seconds": 30.0,
            "background_sync_seconds": 300.0,
        }
        cfg = self.get_setting(ecosystem_id, "mcp_timeouts", {}) or {}
        return self._deep_merge(defaults, cfg if isinstance(cfg, dict) else {})

    def get_curator_runtime_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """Runtime knobs for the curator background task and ambient hook.

        Setting key: ``ecosystems.settings.curator_runtime``. Note that the
        ambient-context caps shipped in PR #277
        (``ambient_context_budget_tokens``, ``curator_ambient_*``) remain at
        the top level for backwards compatibility; this group covers the
        debounce + enqueue-cache surface.
        """
        defaults = {
            # Window (seconds) over which repeated triggers collapse into a
            # single curator task.
            "debounce_seconds": 10,
            # In-process LRU bound for "already enqueued for this conv" hints.
            "enqueue_cache_max_entries": 1024,
            # TTL for entries in that cache.
            "enqueue_cache_ttl_seconds": 10.0,
        }
        cfg = self.get_setting(ecosystem_id, "curator_runtime", {}) or {}
        return self._deep_merge(defaults, cfg if isinstance(cfg, dict) else {})

    def get_celery_runtime_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """Celery task runtime defaults: timeouts, retries, rate limits.

        Setting key: ``ecosystems.settings.celery_runtime``. Individual
        Celery task decorators can still override per-task; this group is
        the platform-wide default.
        """
        defaults = {
            "task_soft_timeout_seconds": 300,
            "task_hard_timeout_seconds": 360,
            "global_max_retries": 3,
            "default_retry_delay_seconds": 60,
            "default_expires_seconds": 1800,
            "global_rate_limit_per_minute": 100,
        }
        cfg = self.get_setting(ecosystem_id, "celery_runtime", {}) or {}
        return self._deep_merge(defaults, cfg if isinstance(cfg, dict) else {})

    def get_task_recovery_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """Thresholds for the stuck-task recovery sweep.

        Setting key: ``ecosystems.settings.task_recovery``.
        """
        defaults = {
            "default_timeout_seconds": 3600,
            "scheduled_work_timeout_seconds": 1800,
            "conversation_timeout_seconds": 1200,
            "workflow_timeout_seconds": 7200,
            "stuck_threshold_seconds": 1800,
            "min_stuck_for_analysis": 3,
            "analysis_cooldown_minutes": 60,
            "max_per_run": 50,
        }
        cfg = self.get_setting(ecosystem_id, "task_recovery", {}) or {}
        return self._deep_merge(defaults, cfg if isinstance(cfg, dict) else {})

    def get_seeding_gate_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """Bounds for the seeding gate.

        Setting key: ``ecosystems.settings.seeding_gate``.
        """
        defaults = {
            "max_duration_seconds": 1800,
            "warmup_seconds": 300,
        }
        cfg = self.get_setting(ecosystem_id, "seeding_gate", {}) or {}
        return self._deep_merge(defaults, cfg if isinstance(cfg, dict) else {})

    def get_graph_cache_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """In-process LangGraph instance cache bounds.

        Setting key: ``ecosystems.settings.graph_cache``.
        """
        defaults = {
            "max_size": 100,
            "ttl_seconds": 300,
        }
        cfg = self.get_setting(ecosystem_id, "graph_cache", {}) or {}
        return self._deep_merge(defaults, cfg if isinstance(cfg, dict) else {})

    def get_provider_retry_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """LLM provider retry policy defaults (modules/providers/retry.py).

        Setting key: ``ecosystems.settings.provider_retry``.
        """
        defaults = {
            "max_retries": 3,
            "base_delay_seconds": 1.0,
            "max_delay_seconds": 60.0,
            "exponential_base": 2.0,
            "jitter_factor": 0.1,
            "max_retry_after_seconds": 30.0,
        }
        cfg = self.get_setting(ecosystem_id, "provider_retry", {}) or {}
        return self._deep_merge(defaults, cfg if isinstance(cfg, dict) else {})

    def get_http_egress_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """Egress HTTP client timeouts (webhooks, third-party APIs).

        Setting key: ``ecosystems.settings.http_egress``.
        """
        defaults = {
            "default_timeout_seconds": 15.0,
            "max_timeout_seconds": 60.0,
        }
        cfg = self.get_setting(ecosystem_id, "http_egress", {}) or {}
        return self._deep_merge(defaults, cfg if isinstance(cfg, dict) else {})

    def get_email_polling_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """Inbox-polling intervals for email providers.

        Setting key: ``ecosystems.settings.email_polling``.
        """
        defaults = {
            "default_interval_seconds": 60,
        }
        cfg = self.get_setting(ecosystem_id, "email_polling", {}) or {}
        return self._deep_merge(defaults, cfg if isinstance(cfg, dict) else {})