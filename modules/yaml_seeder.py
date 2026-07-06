"""
YAML Seeder for LaborForge

Handles database seeding from YAML configuration data.
"""

import logging
import os
import asyncio
import mimetypes
from io import BytesIO
from pathlib import Path
from typing import Dict, List, Any, Optional
import sqlalchemy as sa
from sqlalchemy.orm import Session
from slugify import slugify

from modules.database import SessionLocal
from modules.models import (
    Ecosystem, Agent, User, UserEcosystemMembership,
    OAuth2Client,
    DatabaseProvider, EcosystemDatabaseConfig, DataResidencyPolicy, EcosystemDataResidencyConfig,
    JobTemplate, JobRelease, JobInstall, AgentJobAssignment,
    FocusStatus,
    AgentMemory,
    ConnectedAccount,
    AgentExternalAccount,
    EcosystemMembershipRole,
    OrgRole,
    Team,
)
from modules.services.agent_oauth_notification_service import AgentOAuthNotificationService
from modules.services.entity_management.agent_service import resolve_text_generation_provider_model
from modules.services.org_structure_service import OrgStructureService
from modules.permissions.access_policy import (
    ECOSYSTEM_ACCESS_DEFAULTS,
    ECOSYSTEM_INTERACTION_DEFAULTS,
    AGENT_ACCESS_DEFAULTS,
)
from modules.yaml_importer import YAMLImporter
from modules.data_validator import DataValidator, ValidationResult
from modules.import_data import DataImporter, validate_agent_models, ModelValidationError
from modules.utils.text_normalization import normalize_yaml_prose
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules import local_models_overlay
from modules.activity_control.cost_velocity_defaults import (
    merge_cost_velocity_guardrails_into_settings,
)

logger = logging.getLogger(__name__)

# Upper bound (seconds) on the per-document RAG dispatch stagger during seeding.
# The stagger smooths embedding-provider load, but it must not exceed the
# post-seed content audit's wait window or push the corpus tens of minutes into
# the future. With the cap, the whole corpus dispatches inside this window and
# worker concurrency + the provider-aware embedding rate limiter pace execution.
RAG_SEED_STAGGER_CAP_SECONDS = 120


class YAMLSeeder:
    """Handles seeding database from YAML configuration files."""

    def __init__(self, config_dir: Path, environment: Optional[str] = None):
        """
        Initialize the YAML seeder.

        Args:
            config_dir: Path to the imports directory
            environment: Optional environment name (e.g., 'local', 'production').
                        Controls which ecosystems are seeded and applies
                        environment-specific overrides.
        """
        self.config_dir = Path(config_dir)
        self.environment = environment
        self.importer = YAMLImporter(config_dir, environment=environment)
        self.validator = DataValidator()
        self.db = SessionLocal()
        self._closed = False

        # Local-models overlay: seed `ProviderModel` rows for the Ollama models
        # we route to. Runs once at seeder construction so the budget detector
        # finds them before any ecosystem/agent gets resolved. No-op when
        # `LF_LOCAL_MODELS_ENABLED` is unset.
        local_models_overlay.ensure_local_provider_models(self.db)

    def close(self) -> None:
        """
        Idempotent explicit teardown.

        Prefer this (or the context-manager protocol below) over relying on
        ``__del__``. SQLAlchemy ``Session.close()`` at garbage-collection time
        races the engine's pool disposal — Postgres has often already dropped
        the underlying connection, so the rollback issued by the session's
        teardown raises ``OperationalError: server closed the connection
        unexpectedly`` and pollutes seed output (and the reset warnings
        catalog) with a misleading "idle-transaction kill" signal.
        """
        if getattr(self, "_closed", False):
            return
        db = getattr(self, "db", None)
        if db is not None:
            try:
                db.close()
            except Exception as exc:  # noqa: BLE001
                # Best-effort: a teardown error here is not actionable.
                logger.debug("YAMLSeeder.close() suppressed exception: %s", exc)
        self._closed = True

    def __enter__(self) -> "YAMLSeeder":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def __del__(self):
        # Backstop only: long-lived seeders should call close() / use `with`.
        # This path swallows exceptions because GC ordering across SQLAlchemy's
        # engine + the active Session is non-deterministic and any exception
        # here would surface as "Exception ignored in: ..." noise in the seed
        # log.
        try:
            if not getattr(self, "_closed", False):
                db = getattr(self, "db", None)
                if db is not None:
                    db.close()
        except Exception:
            # Intentional: see docstring on close().
            pass

    @staticmethod
    def _merge_dict_with_defaults(incoming: Optional[Dict[str, Any]], defaults: Dict[str, Any]) -> Dict[str, Any]:
        """Merge incoming dictionary with defaults without mutating either."""
        merged = defaults.copy()
        if isinstance(incoming, dict):
            for key, value in incoming.items():
                if value is not None:
                    merged[key] = value
        return merged

    @staticmethod
    def _is_branding_seeding_disabled() -> bool:
        """
        Check if ecosystem branding seeding is disabled.

        When ENABLE_ECOSYSTEM_BRANDING_SEEDING=false, image generation capabilities
        should not be seeded, allowing the system to use capability detection.
        """
        flag = os.getenv("ENABLE_ECOSYSTEM_BRANDING_SEEDING", "").strip().lower()
        return flag in ("false", "0", "no")

    @staticmethod
    def _filter_model_config_for_branding(model_config: Dict[str, Any]) -> Dict[str, Any]:
        """
        Filter model_config to remove image-related capabilities when branding is disabled.

        This enables capability detection: if no image_generation capability is configured,
        image generation tools won't be surfaced and image generation won't occur.
        """
        if not YAMLSeeder._is_branding_seeding_disabled():
            return model_config

        # Remove image-related capabilities when branding is disabled
        filtered = {k: v for k, v in model_config.items() if k not in ("image_generation", "image_analysis")}
        if len(filtered) < len(model_config):
            logger.info("Branding disabled - filtered out image capabilities from model_config")
        return filtered

    def _resolve_membership_role(
        self,
        *,
        ecosystem_id: int,
        membership_role_slug: Optional[str],
    ) -> Optional[EcosystemMembershipRole]:
        slug = str(membership_role_slug or "").strip()
        if not slug:
            return None

        ecosystem_role = (
            self.db.query(EcosystemMembershipRole)
            .filter(
                EcosystemMembershipRole.slug == slug,
                EcosystemMembershipRole.ecosystem_id == ecosystem_id,
                EcosystemMembershipRole.is_active == True,
            )
            .first()
        )
        if ecosystem_role:
            return ecosystem_role

        return (
            self.db.query(EcosystemMembershipRole)
            .filter(
                EcosystemMembershipRole.slug == slug,
                EcosystemMembershipRole.ecosystem_id.is_(None),
                EcosystemMembershipRole.is_active == True,
            )
            .first()
        )

    def _apply_seeded_user_affiliations(self, users_data: List[Dict[str, Any]]) -> Dict[str, int]:
        """
        Apply human-first org-role and team relationships declared in user seed files.

        This runs after org roles and teams are seeded so users can reference real installs.
        """
        results = {
            "membership_roles_applied": 0,
            "org_role_assignments_applied": 0,
            "team_memberships_applied": 0,
        }

        for user_data in users_data:
            email = str(user_data.get("email") or "").strip().lower()
            ecosystem_slug = str(user_data.get("ecosystem_name") or "").strip()
            if not email or not ecosystem_slug:
                continue

            user = (
                self.db.query(User)
                .filter(sa.func.lower(sa.func.trim(User.email)) == email)
                .first()
            )
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
            if not user or not ecosystem:
                continue

            membership = (
                self.db.query(UserEcosystemMembership)
                .filter(
                    UserEcosystemMembership.user_id == user.id,
                    UserEcosystemMembership.ecosystem_id == ecosystem.id,
                )
                .first()
            )
            if membership is None:
                continue

            service = OrgStructureService(self.db, ecosystem_id=ecosystem.id)

            membership_role_slug = user_data.get("membership_role_slug")
            if membership_role_slug:
                membership_role = self._resolve_membership_role(
                    ecosystem_id=ecosystem.id,
                    membership_role_slug=membership_role_slug,
                )
                if membership_role is None:
                    raise ValueError(
                        f"User seed '{email}' references unknown membership role "
                        f"'{membership_role_slug}' in ecosystem '{ecosystem_slug}'"
                    )
                changed = False
                if membership.membership_role_id != membership_role.id:
                    membership.membership_role_id = membership_role.id
                    changed = True
                if membership.role != membership_role.access_tier:
                    membership.role = membership_role.access_tier
                    changed = True
                if changed:
                    self.db.commit()
                    results["membership_roles_applied"] += 1

            for assignment in user_data.get("org_role_assignments", []) or []:
                role_slug = str(assignment.get("role_slug") or "").strip()
                if not role_slug:
                    continue
                role = service.get_role(role_slug)
                if role is None:
                    raise ValueError(
                        f"User seed '{email}' references unknown org role '{role_slug}' "
                        f"in ecosystem '{ecosystem_slug}'"
                    )
                install = service.get_role_install(role_slug, ecosystem_id=ecosystem.id)
                if install is None:
                    install = service.install_role(
                        role.id,
                        ecosystem_id=ecosystem.id,
                        priority=int(assignment.get("install_priority", 0) or 0),
                    )
                service.assign_agent_to_role(
                    user_id=user.id,
                    role_install_id=install.id,
                    priority=int(assignment.get("priority", 0) or 0),
                    assignment_type=str(assignment.get("assignment_type") or "primary"),
                )
                results["org_role_assignments_applied"] += 1

            for team_membership in user_data.get("team_memberships", []) or []:
                team_slug = str(team_membership.get("team_slug") or "").strip()
                if not team_slug:
                    continue
                team = (
                    self.db.query(Team)
                    .filter(
                        Team.ecosystem_id == ecosystem.id,
                        Team.slug == team_slug,
                    )
                    .first()
                )
                if team is None:
                    raise ValueError(
                        f"User seed '{email}' references unknown team '{team_slug}' "
                        f"in ecosystem '{ecosystem_slug}'"
                    )
                membership_role = str(team_membership.get("role") or "member")
                added = service.add_team_member(
                    team_slug,
                    user_email=email,
                    membership_role=membership_role,
                )
                if added is not None:
                    results["team_memberships_applied"] += 1

        return results

    def apply_seeded_user_affiliations_from_config(
        self,
        ecosystem_slugs: Optional[List[str]] = None,
    ) -> Dict[str, int]:
        """Load users from imports and re-apply their seeded affiliations idempotently."""
        imported = self.importer.import_all(ecosystem_slugs=ecosystem_slugs)
        users_data = imported.get("users", []) or []
        if not users_data:
            return {
                "membership_roles_applied": 0,
                "org_role_assignments_applied": 0,
                "team_memberships_applied": 0,
            }
        return self._apply_seeded_user_affiliations(users_data)

    def _extract_ecosystem_access_policy(self, ecosystem_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Extract access policy fields from ecosystem YAML data.
        
        Supports both new nested access_policy format and legacy flat fields.
        Defaults to PUBLIC, LISTED, RATE_LIMITED for ease of use.
        """
        access_policy = ecosystem_data.get("access_policy", {})
        
        # Default to public/listed unless explicitly set otherwise
        return {
            # DISCOVERY - default to listed=True for visibility
            "listed": access_policy.get("listed", ecosystem_data.get("discoverable", True)),
            "indexable": access_policy.get("indexable", ecosystem_data.get("indexable", True)),
            "featured": access_policy.get("featured", ecosystem_data.get("featured", False)),
            "is_platform": access_policy.get("is_platform", ecosystem_data.get("is_platform",
                access_policy.get("is_system", ecosystem_data.get("is_system", False)))),  # Core platform ecosystems (backward compat)
            "verified": ecosystem_data.get("verified", False),
            
            # ACCESS - default to public
            "access_level": access_policy.get("access_level", 
                self._convert_visibility_to_access_level(ecosystem_data.get("visibility", "public"))),
            "access_config": self._merge_dict_with_defaults(
                access_policy.get("access_config"),
                ECOSYSTEM_ACCESS_DEFAULTS
            ),
            
            # INTERACTION - default to rate_limited public chat
            "interaction_policy": self._merge_dict_with_defaults(
                access_policy.get("interaction_policy"),
                {"default_chat_policy": "rate_limited", "default_fork_policy": "disabled", "allow_anonymous": True}
            ),
            "rate_limits": access_policy.get("rate_limits", {"views_per_hour": 500, "chats_per_hour": 50}),
            "fork_policy": access_policy.get("fork_policy", 
                "with_attribution" if ecosystem_data.get("fork_enabled", False) else "disabled"),
        }
    
    def _build_agent_settings(self, agent_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Build agent settings, merging YAML settings with disable tracking.

        When an agent is intentionally disabled via YAML (enabled: false),
        we track this with disabled_by='seed' so degradation recovery
        doesn't accidentally re-enable intentionally disabled agents.
        """
        settings = agent_data.get("settings") or {}
        if not isinstance(settings, dict):
            settings = {}

        if "voice_profile" in agent_data:
            try:
                from modules.agents.voice_profile import normalize_voice_profile
                normalized_profile = normalize_voice_profile(agent_data.get("voice_profile"))
                if normalized_profile:
                    settings["voice_profile"] = normalized_profile
            except Exception as e:
                logger.warning("Invalid voice_profile for agent %s: %s", agent_data.get("slug") or agent_data.get("name"), e)

        try:
            from modules.agents.voice_profile import normalize_settings_voice_profile
            settings = normalize_settings_voice_profile(settings) or {}
        except Exception as e:
            logger.warning("Invalid settings.voice_profile for agent %s: %s", agent_data.get("slug") or agent_data.get("name"), e)

        # Lift a top-level ``email_inbox:`` authoring block into
        # settings['email_inbox'] as a canonical intent. Mirrors voice_profile
        # handling above. The actual mailbox binding is provisioned later by
        # reconcile_agent_inboxes (after email providers seed), not here —
        # agents are created before providers in the seed order.
        if "email_inbox" in agent_data and "email_inbox" not in settings:
            try:
                from modules.agents.email_inbox_intent import normalize_email_inbox_intent
                intent = normalize_email_inbox_intent(agent_data.get("email_inbox"))
                if intent:
                    settings["email_inbox"] = intent
            except Exception as e:
                logger.warning(
                    "Invalid email_inbox for agent %s: %s",
                    agent_data.get("slug") or agent_data.get("name"), e,
                )

        # Inline UI surface — matches the contract used by
        # services/agent_package_service.AgentPackageService._build_agent_attrs
        # so the YAML/seed path and the package-install path produce the same
        # settings shape. yaml_importer surfaces ui_components / ui_action_policy
        # onto agent_data from the package manifest.json so this code can read
        # them. Without it, settings.ui_surface stays absent and the chat
        # renderer's trigger resolver + resource gate have nothing to bind to —
        # every tenant integration relying on _meta.ui hints silently no-ops.
        ui_components = agent_data.get("ui_components")
        ui_action_policy = agent_data.get("ui_action_policy")
        if ui_components or ui_action_policy:
            ui_surface: Dict[str, Any] = {}
            if ui_components is not None:
                ui_surface["components"] = ui_components
            if ui_action_policy is not None:
                ui_surface["action_policy"] = ui_action_policy
            settings["ui_surface"] = ui_surface

        # Track intentional disablement for degradation recovery differentiation
        if agent_data.get("enabled") == False:
            settings["disabled_by"] = "seed"
            settings["disabled_reason"] = "Intentionally disabled in YAML configuration"

        return settings

    def _extract_agent_access_policy(self, agent_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Extract access policy fields from agent YAML data.

        Supports both new nested access_policy format and legacy flat fields.
        Defaults to LISTED, INHERIT access, RATE_LIMITED chat for ease of use.
        """
        access_policy = agent_data.get("access_policy", {})
        
        # Check if this is a system agent - system agents should be more restrictive by default
        is_platform_agent = agent_data.get("is_platform_agent", False)
        
        return {
            # DISCOVERY - default to listed=True for non-system agents
            "listed": access_policy.get("listed", not is_platform_agent),
            "featured": access_policy.get("featured", False),
            
            # ACCESS - inherit from ecosystem
            "access_level": access_policy.get("access_level",
                self._convert_visibility_to_access_level(agent_data.get("visibility", "inherit"))),
            "access_config": self._merge_dict_with_defaults(
                access_policy.get("access_config"),
                AGENT_ACCESS_DEFAULTS
            ),
            
            # INTERACTION - default to rate_limited chat for non-system agents
            "chat_policy": access_policy.get("chat_policy",
                "rate_limited" if (agent_data.get("chat_enabled", True) and not is_platform_agent) else "disabled"),
            "chat_rate_limits": access_policy.get("chat_rate_limits",
                dict(agent_data.get("chat_rate_limit") or {"per_hour": 20, "per_day": 200})),
            "fork_policy": access_policy.get("fork_policy",
                "with_attribution" if agent_data.get("fork_enabled", False) else "disabled"),
            "embed_policy": access_policy.get("embed_policy",
                "authenticated" if agent_data.get("embed_enabled", False) else "disabled"),
        }

    def _extract_agent_lifecycle(self, agent_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Extract agent lifecycle fields from YAML.

        Supported formats:
        - lifecycle:
            enabled: true
            lifespan_days: 30
            status: active|archiving|archived
            restrictions: { ... }
        - legacy: settings.lifecycle_enabled (discouraged; back-compat only)
        """
        from datetime import datetime, timezone

        lifecycle = agent_data.get("lifecycle")
        if not isinstance(lifecycle, dict):
            lifecycle = {}

        settings = agent_data.get("settings") if isinstance(agent_data.get("settings"), dict) else {}

        enabled = lifecycle.get("enabled")
        if enabled is None:
            enabled = settings.get("lifecycle_enabled")
        enabled_bool = bool(enabled) if enabled is not None else False

        lifespan_days = lifecycle.get("lifespan_days")
        try:
            lifespan_days_int = int(lifespan_days) if lifespan_days is not None else None
        except Exception:
            lifespan_days_int = None

        status = lifecycle.get("status")
        if not isinstance(status, str) or not status.strip():
            status = "active"
        status = status.strip()

        restrictions = lifecycle.get("restrictions")
        if restrictions is None:
            restrictions = lifecycle.get("lifecycle_restrictions")
        if not isinstance(restrictions, dict):
            restrictions = {}

        # created_at_lifespan / expires_at can be provided as ISO strings, but are optional.
        created_at_lifespan = None
        expires_at = None
        try:
            raw_created = lifecycle.get("created_at_lifespan")
            if isinstance(raw_created, str) and raw_created.strip().lower() in ("now", "utc_now"):
                created_at_lifespan = datetime.now(timezone.utc)
            elif isinstance(raw_created, str) and raw_created.strip():
                created_at_lifespan = datetime.fromisoformat(raw_created.replace("Z", "+00:00"))
        except Exception:
            created_at_lifespan = None
        try:
            raw_expires = lifecycle.get("expires_at")
            if isinstance(raw_expires, str) and raw_expires.strip():
                expires_at = datetime.fromisoformat(raw_expires.replace("Z", "+00:00"))
        except Exception:
            expires_at = None

        return {
            "lifecycle_enabled": enabled_bool,
            "lifespan_days": lifespan_days_int,
            "created_at_lifespan": created_at_lifespan,
            "expires_at": expires_at,
            "lifecycle_status": status,
            "lifecycle_restrictions": restrictions,
        }
    
    @staticmethod
    def _convert_visibility_to_access_level(visibility: str) -> str:
        """Convert legacy visibility values to new access_level values."""
        mapping = {
            "private": "private",
            "unlisted": "direct_link",
            "read-only": "public",  # Public viewing
            "interactive": "public",  # Public with interaction
            "community": "public",
            "template": "public",
            "deprecated": "public",
            "inherit": "inherit",
        }
        return mapping.get(visibility, "private")

    def _seed_ecosystem_via_service(
        self,
        ecosystem_data: Dict[str, Any],
        sorted_ecosystems: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Seed a single ecosystem using the entity management service.

        This is the service-based implementation that provides consistency
        with API and MCP code paths.
        """
        from modules.services.entity_management import EcosystemService, UpdateMode

        # Resolve inheritance from parent ecosystem
        resolved = self._resolve_inherited_settings(ecosystem_data, sorted_ecosystems)

        # Apply environment-specific overlay (e.g., production access_policy)
        resolved = self._apply_environment_overlay(resolved)

        service = EcosystemService(
            db=self.db,
            user_id=None,
            skip_versioning=True,  # Seeding doesn't create versions
            auto_commit=True,
            system_bootstrap=True,  # Trusted seed: exempt from creation_enabled gate
        )

        # Filter model_config for branding
        model_config = resolved.get("model_config", {})
        if model_config:
            model_config = self._filter_model_config_for_branding(model_config)

        # Build settings. Ecosystem YAML keeps several operator-facing sections at
        # the top level for readability, while runtime config readers expect them
        # under Ecosystem.settings.
        settings = resolved.get("settings", {})
        if not isinstance(settings, dict):
            settings = {}
        else:
            settings = dict(settings)

        if isinstance(resolved.get("resource_management"), dict):
            settings["resource_management"] = self._deep_merge_dicts(
                settings.get("resource_management", {}) if isinstance(settings.get("resource_management"), dict) else {},
                resolved["resource_management"],
            )

        # Operating-mode context defaults: an ecosystem may declare a top-level
        # `operating_modes:` block (default_public / default_private postures) for
        # operator readability; runtime reads it under settings["operating_modes"] via
        # CascadingConfigManager.get_operating_modes_config (cascades eco -> admin ->
        # platform). Lifted here like resource_management.
        if isinstance(resolved.get("operating_modes"), dict):
            settings["operating_modes"] = self._deep_merge_dicts(
                settings.get("operating_modes", {}) if isinstance(settings.get("operating_modes"), dict) else {},
                resolved["operating_modes"],
            )

        # Donated-key pool toggle: an ecosystem may declare a top-level
        # `donated_keys:` block ({enabled: bool}) for operator readability;
        # runtime reads it under settings["donated_keys"] via
        # CascadingConfigManager (cascades eco -> admin -> default-enabled). The
        # feature is on by default, so a package only declares this to opt OUT.
        # Lifted here like operating_modes.
        if isinstance(resolved.get("donated_keys"), dict):
            settings["donated_keys"] = self._deep_merge_dicts(
                settings.get("donated_keys", {}) if isinstance(settings.get("donated_keys"), dict) else {},
                resolved["donated_keys"],
            )

        # Federation invocation access: an ecosystem may declare a top-level
        # `federation_invocation_access:` block ({mode: public|peers|trusted|
        # blocked|inherit}) for operator readability; runtime reads it under
        # settings["federation_invocation_access"] via
        # modules.federation.invocation_policy (cascades agent -> ecosystem ->
        # admin -> a default derived from access_level). This is how a federated
        # node opens its exposed agents to peers / anonymous straight from a
        # package, instead of a live DB edit. Lifted like donated_keys.
        if isinstance(resolved.get("federation_invocation_access"), dict):
            settings["federation_invocation_access"] = self._deep_merge_dicts(
                settings.get("federation_invocation_access", {})
                if isinstance(settings.get("federation_invocation_access"), dict)
                else {},
                resolved["federation_invocation_access"],
            )

        # Handle primary agent designation (slug preferred, name as fallback)
        if resolved.get("primary_agent_slug"):
            settings["primary_agent_slug"] = resolved["primary_agent_slug"]
        if resolved.get("primary_agent_name"):
            settings["primary_agent_name"] = resolved["primary_agent_name"]

        # Local models overlay (`LF_LOCAL_MODELS_ENABLED=1`): rewrite EVERY
        # routing layer the platform's UnifiedModelResolver consults
        # (model_config + capability_models + default_providers + default_models).
        # Anything left untouched here wins the cascade and silently re-routes
        # back to cloud providers — defeating local mode and bleeding credits.
        # No-op when the env var is unset.
        settings = local_models_overlay.apply_to_settings(settings)
        # Reflect overlay edits back into the standalone model_config kwarg
        # the upsert call takes — entity_management writes both surfaces.
        if local_models_overlay.is_enabled():
            model_config = settings.get("model_config", model_config)

        settings = merge_cost_velocity_guardrails_into_settings(settings)

        # Compute canonical_id from source path
        source_path = resolved.get("_source_path")
        canonical_id = f"{source_path}:{resolved['slug']}" if source_path else None

        # Perform upsert
        result = service.upsert_by_slug(
            slug=resolved["slug"],
            name=resolved["name"],
            canonical_id=canonical_id,
            update_mode=UpdateMode.SEED,
            description=normalize_yaml_prose(resolved.get("description")),
            system_prompt=normalize_yaml_prose(resolved.get("system_prompt")),
            ecosystem_prompt=normalize_yaml_prose(resolved.get("ecosystem_prompt")),
            logo_url=resolved.get("logo_url") or None,
            cover_photo_url=resolved.get("cover_photo_url") or None,
            website_url=resolved.get("website_url", ""),
            contact_email=resolved.get("contact_email", ""),
            settings=settings,
            model_config=model_config,
            default_tools=resolved.get("default_tools", []),
            system_agent_default_tools=resolved.get("system_agent_default_tools", []),
            default_jobs=resolved.get("default_jobs", []),
            system_agent_default_jobs=resolved.get("system_agent_default_jobs", []),
            is_active=resolved.get("is_active", True),
            ga_measurement_id=resolved.get("ga_measurement_id"),
            tags=resolved.get("tags", []),
            categories=resolved.get("categories", []),
            # Access policy
            listed=resolved.get("access_policy", {}).get("listed", resolved.get("discoverable", True)),
            indexable=resolved.get("access_policy", {}).get("indexable", resolved.get("indexable", True)),
            featured=resolved.get("access_policy", {}).get("featured", resolved.get("featured", False)),
            is_platform=resolved.get("access_policy", {}).get("is_platform",
                resolved.get("is_platform", resolved.get("access_policy", {}).get("is_system", resolved.get("is_system", False)))),
            verified=resolved.get("verified", False),
            access_level=resolved.get("access_policy", {}).get(
                "access_level",
                self._convert_visibility_to_access_level(resolved.get("visibility", "public"))
            ),
            attribution_required=resolved.get("attribution_required", True),
            commercial_use_allowed=resolved.get("commercial_use_allowed", False),
            # Content partnerships
            content_partner_ecosystems=resolved.get("content_partner_ecosystems", []),
        )

        if result.success:
            status = "created" if result.created else ("updated" if result.updated else "exists")

            # Local models overlay: register the Ollama provider credential
            # on admin so the cascade gives every platform ecosystem a
            # working endpoint without per-tenant configuration.
            if result.entity is not None and result.entity.slug == "admin":
                local_models_overlay.ensure_ollama_provider_credential(
                    self.db, result.entity.id
                )
                local_models_overlay.ensure_local_image_provider_credential(
                    self.db, result.entity.id
                )

            # Package-local image files: logo_file / cover_photo_file
            # (avatar_file is accepted as an alias for logo_file). Resolved
            # against the ecosystem's package directory; uploaded via the
            # generic pipeline; URLs persisted to the ecosystem row.
            if result.entity is not None:
                source_path = resolved.get("_source_path")
                source_file = resolved.get("_source_file")
                ecosystem_label = result.entity.slug or result.entity.name
                # logo_file (or avatar_file alias) → ecosystem.logo_url
                logo_file_ref = resolved.get("logo_file") or resolved.get("avatar_file")
                if (
                    isinstance(logo_file_ref, str)
                    and logo_file_ref.strip()
                    and not result.entity.logo_url
                ):
                    logo_path = self._resolve_import_asset_path(
                        logo_file_ref,
                        source_path=source_path,
                        source_file=source_file,
                    )
                    if logo_path is not None:
                        uploaded_url = self._upload_seeded_image_from_file(
                            file_path=logo_path,
                            ecosystem_id=result.entity.id,
                            entity_type="ecosystem",
                            entity_id=result.entity.id,
                            entity_label=ecosystem_label,
                            image_type="logo",
                        )
                        if uploaded_url:
                            result.entity.logo_url = uploaded_url
                            self.db.commit()
                    else:
                        logger.warning(
                            "ecosystem.yaml: logo_file '%s' for ecosystem '%s' not found in package; skipping",
                            logo_file_ref, ecosystem_label,
                        )
                # Polymorphic dynamic links (entity_links) — yaml shape
                # parallels users + agents. Idempotent on (subject, platform).
                if resolved.get("links"):
                    self._seed_entity_links(
                        subject_type="ecosystem",
                        subject_id=result.entity.id,
                        links_data=resolved.get("links"),
                        replace_existing=False,
                    )

                # Tenant commitments — declarative ecosystem_commitments
                # rows authored in ecosystem.yaml. The auto-match sweep
                # resolves matching open conditions on its next pass, so
                # operator never needs to call the MCP tool by hand.
                if resolved.get("commitments"):
                    try:
                        from modules.services.commitment_seeder_service import (
                            seed_commitments,
                        )
                        commit_report = seed_commitments(
                            self.db,
                            resolved.get("commitments") or [],
                            scope="ecosystem",
                            ecosystem_id=result.entity.id,
                        )
                        if commit_report["inserted"] or commit_report["updated"]:
                            logger.info(
                                "ecosystem.yaml '%s' commitments: %s",
                                ecosystem_label, commit_report,
                            )
                    except Exception as exc:  # noqa: BLE001 — non-fatal
                        logger.warning(
                            "Failed to seed commitments for ecosystem '%s': %s",
                            ecosystem_label, exc,
                        )
                # Tenant donation configuration. Same shape as the
                # platform-level donations.yaml (see seed_donations),
                # nested under the ``donations:`` key in
                # ecosystem.yaml. Creates DonationConfig + tiers +
                # providers + campaigns against the tenant's
                # ecosystem so the tenant donate page at
                # /ecosystem/<slug>/donate renders with the
                # tenant's own tiers and providers (Ko-fi / Patreon
                # / GitHub Sponsors at launch; tenant-direct Stripe
                # via Connect in Phase C).
                donations_block = resolved.get("donations")
                if isinstance(donations_block, dict):
                    try:
                        from modules.seed_donations import apply_donation_block
                        donation_report = apply_donation_block(
                            self.db,
                            ecosystem=result.entity,
                            block=donations_block,
                        )
                        self.db.commit()
                        if any([
                            donation_report["config_created"],
                            donation_report["config_updated"],
                            donation_report["tiers_created"],
                            donation_report["tiers_updated"],
                            donation_report["providers_created"],
                            donation_report["providers_updated"],
                            donation_report["campaigns_created"],
                            donation_report["campaigns_updated"],
                        ]):
                            logger.info(
                                "ecosystem.yaml '%s' donations: c=%s u=%s "
                                "tiers c=%d u=%d providers c=%d u=%d "
                                "campaigns c=%d u=%d",
                                ecosystem_label,
                                donation_report["config_created"],
                                donation_report["config_updated"],
                                donation_report["tiers_created"],
                                donation_report["tiers_updated"],
                                donation_report["providers_created"],
                                donation_report["providers_updated"],
                                donation_report["campaigns_created"],
                                donation_report["campaigns_updated"],
                            )
                        if donation_report["errors"]:
                            for err in donation_report["errors"]:
                                logger.warning(
                                    "ecosystem.yaml '%s' donations error: %s",
                                    ecosystem_label, err,
                                )
                    except Exception as exc:  # noqa: BLE001 — non-fatal
                        logger.warning(
                            "Failed to apply donations block for ecosystem "
                            "'%s': %s",
                            ecosystem_label, exc,
                        )
                        self.db.rollback()

                # cover_photo_file → ecosystem.cover_photo_url
                cover_file_ref = resolved.get("cover_photo_file")
                if (
                    isinstance(cover_file_ref, str)
                    and cover_file_ref.strip()
                    and not result.entity.cover_photo_url
                ):
                    cover_path = self._resolve_import_asset_path(
                        cover_file_ref,
                        source_path=source_path,
                        source_file=source_file,
                    )
                    if cover_path is not None:
                        uploaded_url = self._upload_seeded_image_from_file(
                            file_path=cover_path,
                            ecosystem_id=result.entity.id,
                            entity_type="ecosystem",
                            entity_id=result.entity.id,
                            entity_label=ecosystem_label,
                            image_type="cover_photo",
                        )
                        if uploaded_url:
                            result.entity.cover_photo_url = uploaded_url
                            self.db.commit()
                    else:
                        logger.warning(
                            "ecosystem.yaml: cover_photo_file '%s' for ecosystem '%s' not found in package; skipping",
                            cover_file_ref, ecosystem_label,
                        )

            return {
                "status": status,
                "name": resolved["name"],
                "slug": resolved["slug"],
                "id": result.entity.id if result.entity else None,
            }
        else:
            logger.error(f"Failed to seed ecosystem {resolved['name']}: {result.error}")
            return {"error": result.error}

    def _seed_agent_via_service(
        self,
        agent_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Seed a single agent using the entity management service.

        This is the service-based implementation that provides consistency
        with API and MCP code paths.
        """
        from modules.services.entity_management import AgentService, UpdateMode
        from modules.services.entity_management.template_resolver import AgentTemplateResolver

        # Resolve template inheritance if 'extends' keyword is present
        if "extends" in agent_data:
            try:
                resolver = AgentTemplateResolver()
                agent_data = resolver.resolve(agent_data)
                logger.debug(f"Resolved template inheritance for agent {agent_data.get('name')}")
            except Exception as e:
                logger.warning(f"Failed to resolve template for agent {agent_data.get('name')}: {e}")
                # Continue with original data if resolution fails

        # Handle 'compose' keyword for agent composition
        if "compose" in agent_data:
            try:
                from modules.services.entity_management.composition_service import compose_agent_from_yaml
                ecosystem = self.db.query(Ecosystem).filter_by(slug=agent_data.get("ecosystem_name", "")).first()
                if ecosystem:
                    compose_result = compose_agent_from_yaml(
                        self.db, ecosystem.id, agent_data
                    )
                    if compose_result.get("status") == "success":
                        # Merge composed config with original data
                        composed_config = compose_result.get("composed_config", {})
                        for key in ["tools", "capabilities", "instructions", "persona"]:
                            if key in composed_config and key not in agent_data:
                                agent_data[key] = composed_config[key]
                        logger.debug(f"Applied composition for agent {agent_data.get('name')}")
            except Exception as e:
                logger.warning(f"Failed to compose agent {agent_data.get('name')}: {e}")

        # Get ecosystem
        ecosystem = self.db.query(Ecosystem).filter_by(slug=agent_data["ecosystem_name"]).first()
        if not ecosystem:
            logger.error(f"Ecosystem {agent_data['ecosystem_name']} not found for agent {agent_data['name']}")
            return {"error": f"Ecosystem {agent_data['ecosystem_name']} not found"}

        service = AgentService(
            db=self.db,
            ecosystem_id=ecosystem.id,
            user_id=None,
            skip_versioning=True,  # Seeding doesn't create versions
            skip_lifecycle_hooks=False,  # Still trigger consent workflow
            auto_commit=True,
            system_bootstrap=True,  # Trusted seed: exempt from creation_enabled gate
        )

        # Build tools list
        settings = agent_data.get("settings") if isinstance(agent_data.get("settings"), dict) else {}
        tool_preferences = settings.get("tool_preferences") if isinstance(settings, dict) else {}
        tool_preferences = tool_preferences if isinstance(tool_preferences, dict) else {}
        skip_ecosystem_default_tools = bool(
            tool_preferences.get("skip_ecosystem_default_tools")
            or tool_preferences.get("include_ecosystem_default_tools") is False
        )
        ecosystem_default_tools = [] if skip_ecosystem_default_tools else (ecosystem.default_tools or [])
        agent_tools = agent_data.get("tools") or []
        if agent_data.get("is_platform_agent", False) and not skip_ecosystem_default_tools:
            system_tools = ecosystem.system_agent_default_tools or []
            ecosystem_default_tools = ecosystem_default_tools + system_tools
        all_tools = list(dict.fromkeys(ecosystem_default_tools + agent_tools))

        # Resolve provider/model. Priority order:
        #   1. YAML top-level pin   — ``agent_data.get("provider"/"model")``
        #   2. Per-agent override   — ``agent_data["settings"]["model_config"]["text_generation"]``
        #      (this is where the PR #408 Tier-0 / Tier-2 overrides live;
        #      the prior seeder never read this layer, which is why every
        #      affected agent inherited the broken ecosystem default after
        #      PR #408 changed the ecosystem shape)
        #   3. Ecosystem default    — ``ecosystem.settings["model_config"]["text_generation"]``
        #
        # Both #2 and #3 are read via ``resolve_text_generation_provider_model``
        # so the legacy flat shape and the new ``primary``/``fallbacks`` cascade
        # shape both work.
        agent_provider = agent_data.get("provider")
        agent_model = agent_data.get("model")
        # Local models overlay clears agent-explicit provider/model so the
        # cascade picks up the swapped admin defaults. No-op when off.
        agent_provider, agent_model = local_models_overlay.apply_to_agent(
            agent_provider, agent_model
        )
        if not agent_provider or not agent_model:
            # Per-agent override (settings.model_config.text_generation)
            agent_settings_block = agent_data.get("settings") or {}
            agent_text_gen = (agent_settings_block.get("model_config") or {}).get("text_generation")
            override_provider, override_model = resolve_text_generation_provider_model(agent_text_gen)
            if not agent_provider and override_provider:
                agent_provider = override_provider
            if not agent_model and override_model:
                agent_model = override_model
        if not agent_provider or not agent_model:
            # Ecosystem default
            model_config = ecosystem.settings.get("model_config", {}) if ecosystem.settings else {}
            text_gen_config = model_config.get("text_generation", {})
            eco_provider, eco_model = resolve_text_generation_provider_model(text_gen_config)
            if not agent_provider and eco_provider:
                agent_provider = eco_provider
            if not agent_model and eco_model:
                agent_model = eco_model

        # Extract access policy
        access_policy = agent_data.get("access_policy", {})
        is_platform_agent = agent_data.get("is_platform_agent", False)

        # Extract lifecycle
        lifecycle = agent_data.get("lifecycle", {})

        # Compute canonical_id from source path
        source_path = agent_data.get("_source_path")
        source_file = agent_data.get("_source_file")
        agent_slug = agent_data.get("slug") or slugify(agent_data["name"])
        canonical_id = f"{source_path}:{agent_slug}" if source_path else None

        # Resolve package-local avatar files when present.
        # Supported convention (preferred): avatar_file: "files/avatar.png"
        # Backward-compatible: avatar_url can also be a relative file path.
        configured_avatar_url = agent_data.get("avatar_url")
        configured_avatar_file = agent_data.get("avatar_file")
        package_avatar_path = None

        if isinstance(configured_avatar_file, str) and configured_avatar_file.strip():
            package_avatar_path = self._resolve_import_asset_path(
                configured_avatar_file,
                source_path=source_path,
                source_file=source_file,
            )
            if package_avatar_path is None:
                logger.warning(
                    "Agent %s references avatar_file '%s' but file was not found",
                    agent_data.get("name", agent_slug),
                    configured_avatar_file,
                )
        elif isinstance(configured_avatar_url, str) and configured_avatar_url.strip():
            package_avatar_path = self._resolve_import_asset_path(
                configured_avatar_url,
                source_path=source_path,
                source_file=source_file,
            )

        # Only persist avatar_url directly when it's not package-local.
        avatar_url_for_upsert = configured_avatar_url if package_avatar_path is None else None

        # Perform upsert
        result = service.upsert_by_slug(
            slug=agent_slug,
            name=agent_data["name"],
            canonical_id=canonical_id,
            update_mode=UpdateMode.SEED,
            email=agent_data.get("email"),
            persona=agent_data.get("persona"),
            instructions=agent_data.get("instructions"),
            model=agent_model,
            provider=agent_provider,
            capabilities=agent_data.get("capabilities", []),
            tools=all_tools,
            confidence=agent_data.get("confidence", 0.8),
            memory_scope=agent_data.get("memory_scope", "session"),
            enabled=agent_data.get("enabled", True),
            is_platform_agent=is_platform_agent,
            response_format=agent_data.get("response_format", "auto"),
            settings=self._build_agent_settings(agent_data),
            avatar_config=agent_data.get("avatar_config", {}),
            avatar_enabled=agent_data.get("avatar_enabled", False),
            avatar_url=avatar_url_for_upsert,
            tool_prompt_template=agent_data.get("tool_prompt_template"),
            tool_usage_analytics=agent_data.get("tool_usage_analytics"),
            public_description=agent_data.get("public_description"),
            tags=agent_data.get("tags", []),
            # Access policy
            listed=access_policy.get("listed", not is_platform_agent),
            featured=access_policy.get("featured", False),
            access_level=access_policy.get(
                "access_level",
                self._convert_visibility_to_access_level(agent_data.get("visibility", "inherit"))
            ),
            chat_policy=access_policy.get(
                "chat_policy",
                "rate_limited" if (agent_data.get("chat_enabled", True) and not is_platform_agent) else "disabled"
            ),
            chat_rate_limits=access_policy.get(
                "chat_rate_limits",
                agent_data.get("chat_rate_limit") or {"per_hour": 20, "per_day": 200}
            ),
            fork_policy=access_policy.get(
                "fork_policy",
                "with_attribution" if agent_data.get("fork_enabled", False) else "disabled"
            ),
            embed_policy=access_policy.get(
                "embed_policy",
                "authenticated" if agent_data.get("embed_enabled", False) else "disabled"
            ),
            # Lifecycle
            lifecycle_enabled=lifecycle.get("enabled", False),
            lifespan_days=lifecycle.get("lifespan_days"),
            lifecycle_status=lifecycle.get("status", "active"),
            lifecycle_restrictions=lifecycle.get("restrictions", {}),
            # Creation context
            creation_pathway="yaml_seed",
            trigger_consent_workflow=True,
        )

        if result.success:
            status = "created" if result.created else ("updated" if result.updated else "exists")

            # Link primary agent if needed (slug match preferred, name as fallback)
            if result.entity and ecosystem.settings:
                is_primary = False
                primary_slug = ecosystem.settings.get("primary_agent_slug")
                primary_name = ecosystem.settings.get("primary_agent_name")
                if primary_slug and primary_slug == agent_data.get("slug"):
                    is_primary = True
                elif not primary_slug and primary_name and primary_name == agent_data["name"]:
                    is_primary = True
                if is_primary:
                    ecosystem.primary_agent_id = result.entity.id
                    self.db.commit()
                    logger.info(f"Linked primary agent {agent_data['name']} (slug={agent_data.get('slug')}) to ecosystem {ecosystem.name}")

            # Generate avatar if needed
            if (
                result.created
                and agent_data.get("avatar_enabled", False)
                and result.entity
                and package_avatar_path is None
            ):
                self._generate_agent_avatar(result.entity, ecosystem.id, agent_data.get("avatar_config", {}))

            # Upload package-local avatar file (if provided) and attach resulting URL.
            if result.entity and package_avatar_path is not None:
                uploaded_avatar_url = self._upload_seeded_agent_image_from_file(
                    file_path=package_avatar_path,
                    ecosystem_id=ecosystem.id,
                    agent=result.entity,
                    image_type="avatar",
                )
                if uploaded_avatar_url:
                    result.entity.avatar_url = uploaded_avatar_url
                    self.db.commit()

            # Seed focus status if provided
            if result.created and result.entity:
                self._seed_agent_focus_status(result.entity, agent_data)

            # Seed external accounts (multi-account OAuth) if provided
            if result.entity and agent_data.get("external_accounts"):
                self._seed_agent_external_accounts(result.entity, agent_data)

            # Polymorphic dynamic links (entity_links) — same yaml shape
            # users + ecosystems use. Idempotent on (subject, platform).
            if result.entity and agent_data.get("links"):
                self._seed_entity_links(
                    subject_type="agent",
                    subject_id=result.entity.id,
                    links_data=agent_data.get("links"),
                    replace_existing=False,
                )

            return {
                "status": status,
                "name": agent_data["name"],
                "slug": result.entity.slug if result.entity else None,
                "ecosystem": agent_data["ecosystem_name"],
                "id": result.entity.id if result.entity else None,
            }
        else:
            logger.error(f"Failed to seed agent {agent_data['name']}: {result.error}")
            return {"error": result.error}

    def _resolve_import_asset_path(
        self,
        raw_path: str,
        source_path: Optional[str],
        source_file: Optional[str],
    ) -> Optional[Path]:
        """
        Resolve a package-local file reference to an absolute filesystem path.

        Standardized conventions supported:
        - `avatar_file: files/avatar.png` (preferred)
        - `avatar_url: files/avatar.png` (backward-compatible relative path)
        """
        if not isinstance(raw_path, str):
            return None

        candidate = raw_path.strip()
        if not candidate:
            return None

        lowered = candidate.lower()
        if (
            lowered.startswith("http://")
            or lowered.startswith("https://")
            or lowered.startswith("data:")
            or lowered.startswith("file://")
            or candidate.startswith("/api/")
            or candidate.startswith("/")
        ):
            return None

        candidate_path = Path(candidate)
        if candidate_path.is_absolute():
            return None

        packages_base = self.config_dir / "packages"
        base_dirs: List[Path] = []

        def add_base(path_value: Optional[str]) -> None:
            if not isinstance(path_value, str) or not path_value.strip():
                return
            full_path = (packages_base / path_value).resolve()
            try:
                if full_path.is_relative_to(packages_base.resolve()):
                    base_dirs.append(full_path)
            except ValueError:
                return

        if source_file:
            add_base(str(Path(source_file).parent))
        if source_path:
            add_base(source_path)
            add_base(str(Path(source_path) / "files"))
            add_base(str(Path(source_path) / "assets"))

        # Deduplicate while preserving order
        deduped_bases: List[Path] = []
        seen = set()
        for base in base_dirs:
            key = str(base)
            if key not in seen:
                deduped_bases.append(base)
                seen.add(key)

        search_paths: List[Path] = []
        for base in deduped_bases:
            search_paths.append(base / candidate)
            if not candidate.startswith("files/") and not candidate.startswith("assets/"):
                search_paths.append(base / "files" / candidate)
                search_paths.append(base / "assets" / candidate)

        base_root = packages_base.resolve()
        for path in search_paths:
            resolved = path.resolve()
            try:
                if resolved.is_relative_to(base_root) and resolved.exists() and resolved.is_file():
                    return resolved
            except ValueError:
                continue

        return None

    def _seed_entity_links(
        self,
        *,
        subject_type: str,
        subject_id: int,
        links_data: Any,
        replace_existing: bool = False,
    ) -> Dict[str, int]:
        """
        Seed `entity_links` rows for a polymorphic subject.

        Args:
          subject_type: "user" | "agent" | "ecosystem"
          subject_id:   row id in the corresponding subject table
          links_data:   yaml `links:` block — a list of dicts shaped like
                        ``{platform: <slug>, url: <str>, label?: <str>,
                          pinned?: <bool>, order?: <int>, visible?: <bool>}``
          replace_existing: when True, every link the seeder writes is treated
                        as authoritative — pre-existing seed-managed rows for
                        the same (subject, platform[, url-for-custom]) get
                        their fields overwritten. When False, existing rows
                        are left untouched (additive seeding).

        Idempotency keys:
          - For known platforms (not "custom"): one row per
            (subject_type, subject_id, platform_slug) — repeat seeds upsert.
          - For platform="custom": match on (subject_type, subject_id, url)
            so multiple bespoke links can coexist on one subject.

        Unknown platform slugs fall through to "custom" with a warning so
        a typo in users.yaml doesn't lose the URL.
        """
        from modules.models import EntityLink, LinkPlatform

        summary = {"created": 0, "updated": 0, "skipped": 0, "errors": 0}
        if not isinstance(links_data, list) or not links_data:
            return summary

        # Pre-load the platform slug set once so we can detect unknowns
        # without N round trips.
        known_slugs = {row[0] for row in self.db.query(LinkPlatform.slug).all()}

        for idx, raw in enumerate(links_data):
            if not isinstance(raw, dict):
                summary["errors"] += 1
                continue
            url = (raw.get("url") or "").strip()
            if not url:
                summary["errors"] += 1
                continue

            platform = (raw.get("platform") or "").strip().lower() or "custom"
            if platform not in known_slugs:
                logger.warning(
                    "links: unknown platform '%s' for %s id=%s — falling back to 'custom' (url=%s)",
                    platform, subject_type, subject_id, url,
                )
                platform = "custom" if "custom" in known_slugs else None

            label = raw.get("label")
            if label is not None:
                label = str(label).strip() or None
            pinned = bool(raw.get("pinned", False))
            visible = bool(raw.get("visible", True))
            display_order = raw.get("order")
            try:
                display_order = int(display_order) if display_order is not None else 100 + idx
            except (TypeError, ValueError):
                display_order = 100 + idx
            metadata_extra = raw.get("metadata_extra") or {}

            # Idempotency lookup
            q = self.db.query(EntityLink).filter(
                EntityLink.subject_type == subject_type,
                EntityLink.subject_id == subject_id,
            )
            if platform == "custom":
                q = q.filter(EntityLink.platform_slug == platform, EntityLink.url == url)
            else:
                q = q.filter(EntityLink.platform_slug == platform)
            existing = q.first()

            if existing is None:
                row = EntityLink(
                    subject_type=subject_type,
                    subject_id=subject_id,
                    platform_slug=platform,
                    url=url,
                    display_label=label,
                    display_order=display_order,
                    pinned=pinned,
                    visible=visible,
                    metadata_extra=metadata_extra,
                )
                self.db.add(row)
                summary["created"] += 1
            elif replace_existing:
                existing.url = url
                existing.display_label = label
                existing.display_order = display_order
                existing.pinned = pinned
                existing.visible = visible
                existing.metadata_extra = metadata_extra
                summary["updated"] += 1
            else:
                summary["skipped"] += 1

        try:
            self.db.commit()
        except Exception as e:
            logger.warning(
                "Failed to commit entity_links for %s id=%s: %s",
                subject_type, subject_id, e,
            )
            self.db.rollback()
            summary["errors"] += 1

        return summary

    def _upload_seeded_image_from_file(
        self,
        *,
        file_path: Path,
        ecosystem_id: int,
        entity_type: str,
        entity_id: int,
        entity_label: str,
        image_type: str = "avatar",
        agent_id: Optional[int] = None,
    ) -> Optional[str]:
        """
        Upload a package-local image file and return the hosted URL.

        Generic over subject: ``entity_type`` is one of ``"user"``,
        ``"agent"``, or ``"ecosystem"``. Used by the user/agent/ecosystem
        seeder paths to ingest package-bundled avatar / logo / cover-photo
        files (the convention being a relative path under the package dir,
        e.g. ``avatar_file: "users/somegingerhipster.png"`` resolves
        against the ecosystem package's directory).

        ``agent_id`` is forwarded to ``ImageUploadService`` for audit
        attribution when the upload is initiated *by* an agent (e.g.,
        seed-time uploads that should appear as agent activity); it is
        independent of the *subject* entity_id.

        Returns the hosted URL on success, ``None`` on any failure (logged).
        """
        content_type, _ = mimetypes.guess_type(str(file_path))
        if not content_type or not content_type.startswith("image/"):
            logger.warning(
                "Skipping non-image package file for %s '%s': %s",
                entity_type, entity_label, file_path,
            )
            return None

        try:
            from fastapi import UploadFile
            from modules.services.image_upload_service import ImageUploadService

            payload = file_path.read_bytes()
            upload_file = UploadFile(
                filename=file_path.name,
                file=BytesIO(payload),
                headers={"content-type": content_type},
            )
            image_service = ImageUploadService(self.db, ecosystem_id)

            async def _upload() -> Dict[str, Any]:
                return await image_service.upload_image(
                    file=upload_file,
                    entity_type=entity_type,
                    entity_id=entity_id,
                    image_type=image_type,
                    max_size_mb=10,
                    agent_id=agent_id,
                )

            try:
                upload_result = asyncio.run(_upload())
            except RuntimeError:
                loop = asyncio.new_event_loop()
                try:
                    upload_result = loop.run_until_complete(_upload())
                finally:
                    loop.close()

            if upload_result.get("success") and upload_result.get("url"):
                logger.info(
                    "Uploaded package %s image for %s '%s' from %s",
                    image_type, entity_type, entity_label, file_path,
                )
                return upload_result["url"]

            logger.warning(
                "Failed to upload package %s image for %s '%s' from %s: %s",
                image_type, entity_type, entity_label, file_path,
                upload_result.get("error") or upload_result.get("detail") or "unknown error",
            )
            return None
        except Exception as e:
            logger.warning(
                "Error uploading package %s image for %s '%s' from %s: %s",
                image_type, entity_type, entity_label, file_path, e,
            )
            return None

    def _upload_seeded_agent_image_from_file(
        self,
        file_path: Path,
        ecosystem_id: int,
        agent: Agent,
        image_type: str = "avatar",
    ) -> Optional[str]:
        """Backward-compatible agent-specific wrapper around the generic uploader."""
        return self._upload_seeded_image_from_file(
            file_path=file_path,
            ecosystem_id=ecosystem_id,
            entity_type="agent",
            entity_id=agent.id,
            entity_label=agent.slug or agent.name,
            image_type=image_type,
            agent_id=agent.id,
        )

    def _seed_agent_focus_status(self, agent: Agent, agent_data: Dict[str, Any]) -> None:
        """Seed initial agent focus status if configured."""
        try:
            initial_focus = None
            # Check top-level focus_status (short form)
            if isinstance(agent_data.get("focus_status"), str):
                initial_focus = agent_data["focus_status"]
            # Check settings.focus_status.initial_status_text (long form)
            elif agent_data.get("settings"):
                focus_cfg = agent_data["settings"].get("focus_status") or {}
                if isinstance(focus_cfg, dict):
                    initial_focus = focus_cfg.get("initial_status_text")

            if isinstance(initial_focus, str) and initial_focus.strip():
                status_text = initial_focus.strip()[:100]
                existing_focus = (
                    self.db.query(FocusStatus)
                    .filter(
                        FocusStatus.entity_type == "agent",
                        FocusStatus.entity_id == agent.id,
                    )
                    .first()
                )
                if existing_focus:
                    if existing_focus.status_text != status_text:
                        existing_focus.status_text = status_text
                        self.db.commit()
                        logger.info(f"Updated focus status for agent {agent.name}: {status_text}")
                else:
                    self.db.add(
                        FocusStatus(
                            entity_type="agent",
                            entity_id=agent.id,
                            status_text=status_text,
                        )
                    )
                    self.db.commit()
                    logger.info(f"Seeded focus status for agent {agent.name}: {status_text}")
        except Exception as focus_err:
            logger.warning(f"Failed to seed initial agent focus status for {agent.name}: {focus_err}")

    def _seed_agent_external_accounts(self, agent: Agent, agent_data: Dict[str, Any]) -> None:
        """
        Seed external account bindings for an agent.

        Supports two relationship types:
        1. "identity" - Agent owns this account (e.g., buddy@laborforge.io)
        2. "delegated" - Agent has delegated access to human's account

        YAML schema:
        external_accounts:
          identity:
            provider: google
            email: buddy@laborforge.io
            services:
              - gmail
              - calendar
          delegated:
            - provider: google
              email: eric.personal@gmail.com
              alias: eric-personal
              permissions:
                calendar:
                  can_read: true
                  can_write: true
                email:
                  can_read: true
                  can_send: false
        """
        try:
            external_accounts = agent_data.get("external_accounts", {})
            if not external_accounts:
                return

            # Handle identity account (agent's own account)
            identity = external_accounts.get("identity")
            if identity and isinstance(identity, dict):
                self._create_or_update_external_account_binding(
                    agent=agent,
                    provider=identity.get("provider", "google"),
                    email=identity.get("email"),
                    services=identity.get("services", []),
                    relationship_type="identity",
                    is_primary=True,
                )

            # Handle delegated accounts
            delegated = external_accounts.get("delegated", [])
            if isinstance(delegated, list):
                for delegated_account in delegated:
                    if isinstance(delegated_account, dict):
                        self._create_or_update_external_account_binding(
                            agent=agent,
                            provider=delegated_account.get("provider", "google"),
                            email=delegated_account.get("email"),
                            alias=delegated_account.get("alias"),
                            permissions=delegated_account.get("permissions", {}),
                            relationship_type="delegated",
                            is_primary=False,
                        )

        except Exception as e:
            logger.warning(f"Failed to seed external accounts for agent {agent.name}: {e}")

    def _create_or_update_external_account_binding(
        self,
        agent: Agent,
        provider: str,
        email: str,
        relationship_type: str,
        services: List[str] = None,
        alias: str = None,
        permissions: Dict = None,
        is_primary: bool = False,
    ) -> Optional[AgentExternalAccount]:
        """
        Create or update an external account binding for an agent.

        This method:
        1. Finds or creates the ConnectedAccount record
        2. Creates/updates the AgentExternalAccount binding
        """
        if not email:
            logger.warning(f"Cannot create external account binding without email for agent {agent.name}")
            return None

        try:
            # Find or create ConnectedAccount
            connected = self.db.query(ConnectedAccount).filter(
                ConnectedAccount.ecosystem_id == agent.ecosystem_id,
                ConnectedAccount.provider_type == provider,
                ConnectedAccount.account_email == email,
            ).first()

            if not connected:
                connected = ConnectedAccount(
                    ecosystem_id=agent.ecosystem_id,
                    provider_type=provider,
                    account_email=email,
                    enabled_services=services or [],
                    owner_agent_id=agent.id if relationship_type == "identity" else None,
                    is_active=True,
                )
                self.db.add(connected)
                self.db.flush()
                logger.info(f"Created ConnectedAccount for {email} in ecosystem {agent.ecosystem_id}")
            elif relationship_type == "identity" and connected.owner_agent_id != agent.id:
                # Update owner if this is an identity account
                connected.owner_agent_id = agent.id
                if services:
                    # Merge services
                    existing_services = set(connected.enabled_services or [])
                    existing_services.update(services)
                    connected.enabled_services = list(existing_services)

            # Find or create AgentExternalAccount binding
            binding = self.db.query(AgentExternalAccount).filter(
                AgentExternalAccount.agent_id == agent.id,
                AgentExternalAccount.connected_account_id == connected.id,
            ).first()

            created_new = False
            if not binding:
                binding = AgentExternalAccount(
                    agent_id=agent.id,
                    connected_account_id=connected.id,
                    relationship_type=relationship_type,
                    account_alias=alias,
                    permissions=permissions or {},
                    is_primary=is_primary,
                    enabled=True,
                )
                self.db.add(binding)
                created_new = True
                logger.info(f"Created AgentExternalAccount binding: {agent.name} -> {email} ({relationship_type})")
            else:
                # Update existing binding
                binding.relationship_type = relationship_type
                binding.account_alias = alias
                binding.permissions = permissions or {}
                binding.is_primary = is_primary
                logger.debug(f"Updated AgentExternalAccount binding: {agent.name} -> {email}")

            self.db.commit()

            # Create OAuth notification for new bindings that need OAuth setup
            # Only create notification if no OAuth tokens exist yet
            if created_new and connected.token_expires_at is None:
                try:
                    notification_service = AgentOAuthNotificationService(self.db, agent.ecosystem_id)
                    notification_service.create_oauth_required_notification(
                        agent=agent,
                        external_account=binding,
                        connected_account=connected
                    )
                except Exception as notif_error:
                    logger.warning(f"Failed to create OAuth notification for {agent.name}: {notif_error}")

            return binding

        except Exception as e:
            logger.error(f"Error creating external account binding for {agent.name} -> {email}: {e}")
            self.db.rollback()
            return None

    # ---- Scoped ("update and maintain") seeding ------------------------
    # Each section-bearing scope <name> is reconciled by a `_scoped_<name>`
    # method below, reusing the very same _seed_* methods seed_all() uses.
    # seed_scoped() resolves them by convention and fails closed if one is
    # missing (a section scope in SECTION_SCOPE_ORDER without a dispatcher).

    def seed_scoped(
        self,
        scope: "SeedScope",
        *,
        ecosystem_slugs: Optional[List[str]] = None,
        agent_slugs: Optional[List[str]] = None,
        agent_tags: Optional[List[str]] = None,
        capabilities: Optional[List[str]] = None,
        skip_model_validation: bool = False,
    ) -> Dict[str, Any]:
        """Surgically reconcile ONLY the core-entity sections named in ``scope``.

        The update-and-maintain counterpart to :meth:`seed_all`. For an
        already-seeded database this runs just the requested section seeders
        (the same ``_seed_*`` methods, same upsert / SEED-mode reconcile that
        preserves runtime state) instead of the whole pipeline — and it omits
        seed_all's launch-convergence tail entirely (that lives in run_seed and
        is gated there). Steps-only scopes (mcp/prompts/providers/...) are NOT
        handled here; run_seed filters its ``steps[]`` list for those.

        Dependency-ordered (ecosystems -> users -> agents -> jobs -> ...). Each
        section commits independently so a later failure cannot roll back an
        earlier success. Fails closed (``ValueError``) on a section scope with no
        dispatcher rather than silently doing nothing.
        """
        section_scopes = scope.section_scopes()
        results: Dict[str, Any] = {
            "mode": "scoped",
            "scope": scope.label,
            "section_scopes": list(section_scopes),
            "sections_run": [],
            "errors": [],
        }
        if not section_scopes:
            logger.info("[scoped-seed] no core-entity sections in scope %s", scope.label)
            return results

        # Some section seeders read these instance filters (mirrors seed_all).
        self._agent_slugs_filter = agent_slugs
        self._agent_tags_filter = agent_tags
        self._capabilities_filter = capabilities
        self._scoped_ecosystem_slugs = ecosystem_slugs

        # Never re-point an agent/ecosystem at an invalid model: run the same
        # pre-seed model validation seed_all does, but only when those scopes
        # are in play.
        if not skip_model_validation and ({"agents", "ecosystems"} & set(section_scopes)):
            try:
                validate_agent_models(imports_dir=str(self.config_dir), strict=True)
            except ModelValidationError as e:
                logger.error("[scoped-seed] model validation failed - aborting: %s", e)
                results["errors"].append(f"model_validation: {e}")
                results["model_validation"] = {"valid": False, "error": str(e)}
                return results

        try:
            all_data = self.importer.import_all(ecosystem_slugs=ecosystem_slugs)
        except ValueError as exc:
            logger.error("[scoped-seed] YAML import failed: %s", exc)
            results["errors"].append(f"import: {exc}")
            return results

        for name in section_scopes:
            dispatcher = getattr(self, f"_scoped_{name}", None)
            if dispatcher is None:
                raise ValueError(
                    f"Scope '{name}' drives seed_all sections but has no "
                    f"_scoped_{name} dispatcher. Run a full seed to reconcile it."
                )
            logger.info("[scoped-seed] reconciling: %s", name)
            try:
                out = dispatcher(all_data)
                results[name] = out
                results["sections_run"].append(name)
                self.db.commit()
            except Exception as e:
                self.db.rollback()
                logger.error("[scoped-seed] %s failed: %s", name, e, exc_info=True)
                results[name] = {"error": str(e)}
                results["errors"].append(f"{name}: {e}")

        logger.info(
            "[scoped-seed] done: ran %s (%s error(s))",
            results["sections_run"],
            len(results["errors"]),
        )
        return results

    # -- per-scope dispatchers: each reuses seed_all's section logic --

    def _scoped_ecosystems(self, all_data: Dict[str, Any]) -> Dict[str, Any]:
        if all_data.get("ecosystems"):
            return {"ecosystems": self._seed_ecosystems(all_data["ecosystems"])}
        return {"ecosystems": {"status": "no ecosystems in imports"}}

    def _scoped_users(self, all_data: Dict[str, Any]) -> Dict[str, Any]:
        if all_data.get("users"):
            return {"users": self._seed_users(all_data["users"])}
        return {"users": {"status": "no users in imports"}}

    def _scoped_agents(self, all_data: Dict[str, Any]) -> Dict[str, Any]:
        if all_data.get("agents"):
            return {"agents": self._seed_agents(all_data["agents"])}
        return {"agents": {"status": "no agents in imports"}}

    def _scoped_jobs(self, all_data: Dict[str, Any]) -> Dict[str, Any]:
        # Full job sequence, mirroring seed_all: installs -> team -> role -> normalize.
        from modules.seed_teams import seed_team_job_assignments

        out: Dict[str, Any] = {}
        if all_data.get("jobs"):
            out["jobs"] = self._seed_jobs(all_data["jobs"])
        out["team_job_assignments"] = seed_team_job_assignments(self.db)
        out["role_job_assignments"] = self.seed_role_based_job_assignments()
        out["stack_order_normalization"] = self.normalize_job_stack_orders()
        return out

    def _scoped_workflows(self, all_data: Dict[str, Any]) -> Dict[str, Any]:
        from modules.seed_workflows import seed_ecosystem_workflows, seed_system_workflows

        return {
            "workflows": seed_system_workflows(self.db),
            "ecosystem_workflows": seed_ecosystem_workflows(self.db),
        }

    def _scoped_skills(self, all_data: Dict[str, Any]) -> Dict[str, Any]:
        from modules.seed_skills import seed_skills

        out: Dict[str, Any] = {"skills": seed_skills(self.db)}
        # Skill bundles are RLS-protected -> short-lived admin session (mirrors seed_all).
        try:
            from modules.database import AdminSessionLocal
            from modules.seed_skill_bundles import seed_skill_bundles

            bundle_db = AdminSessionLocal()
            try:
                out["skill_bundles"] = seed_skill_bundles(bundle_db)
                bundle_db.commit()
            except Exception:
                bundle_db.rollback()
                raise
            finally:
                bundle_db.close()
        except Exception as e:
            out["skill_bundles"] = {"error": str(e)}
        return out

    def _scoped_memories(self, all_data: Dict[str, Any]) -> Dict[str, Any]:
        return {"seed_memories": self._seed_memories()}

    def _scoped_documents(self, all_data: Dict[str, Any]) -> Dict[str, Any]:
        # Safe on a populated DB: storage providers already exist. Mirrors the
        # post-provider document pass in run_seed.
        return {
            "documents": self.seed_documents_only(
                limit_document_seeding=False,
                skip_rag_tasks=False,
                ecosystem_slugs=getattr(self, "_scoped_ecosystem_slugs", None),
            )
        }

    def _scoped_activitypub(self, all_data: Dict[str, Any]) -> Dict[str, Any]:
        return {"activitypub_actors": self._seed_activitypub_actors()}

    def seed_all(
        self,
        use_threaded_embeddings: bool = True,
        seed_documents: bool = False,
        ecosystem_slugs: Optional[List[str]] = None,
        agent_slugs: Optional[List[str]] = None,
        agent_tags: Optional[List[str]] = None,
        capabilities: Optional[List[str]] = None,
        skip_model_validation: bool = False,
    ) -> Dict[str, Any]:
        """
        Seed all data from YAML files.

        Args:
            use_threaded_embeddings: Whether to use threaded embedding generation during seeding
            seed_documents: Whether to seed documents from imports (requires providers to be configured first)
            ecosystem_slugs: If provided, only seed these ecosystems from imports (by slug)
            agent_slugs: If provided, only seed agents with these slugs
            agent_tags: If provided, only seed agents with at least one of these tags
            capabilities: If provided, only seed agents with at least one of these capabilities
            skip_model_validation: If True, skips pre-seeding model validation. Use only when
                                  debugging or when API keys are unavailable.
        """
        # Store filter parameters for use in _seed_agents
        self._agent_slugs_filter = agent_slugs
        self._agent_tags_filter = agent_tags
        self._capabilities_filter = capabilities
        logger.info("Starting YAML-based seeding process...")

        # Pre-seeding model validation
        # This prevents seeding agents with invalid/nonexistent model names, which would
        # cause LLM calls to fail and trigger the degradation system to disable ecosystems.
        if not skip_model_validation:
            logger.info("=== Running pre-seeding model validation ===")
            try:
                validation_result = validate_agent_models(
                    imports_dir=str(self.config_dir),
                    strict=True  # Will raise ModelValidationError if invalid
                )
                logger.info(
                    f"Model validation PASSED: {validation_result['total_checked']} models verified "
                    f"across {len(validation_result.get('providers_checked', []))} provider(s)"
                )
                if validation_result.get('skipped_providers'):
                    for sp in validation_result['skipped_providers']:
                        logger.warning(f"  Skipped {sp['provider']}: {sp['reason']}")
            except ModelValidationError as e:
                logger.error(f"MODEL VALIDATION FAILED - ABORTING SEED")
                logger.error(str(e))
                return {
                    "error": "Model validation failed - fix invalid models before seeding",
                    "model_validation": {"valid": False, "error": str(e)},
                }
        else:
            logger.warning("Model validation SKIPPED - agents may have invalid models")
        
        # Schema management is handled via Alembic migrations (and in reset flows, via the reset bootstrap).
        # Do not call create_all()/init_db() here to avoid model-database drift and noisy reset warnings.
        logger.info("Assuming database schema is already migrated (Alembic/reset bootstrap).")
        
        # Import all YAML data (optionally filtered)
        try:
            all_data = self.importer.import_all(ecosystem_slugs=ecosystem_slugs)
        except ValueError as exc:
            logger.error("YAML import failed: %s", exc)
            return {"error": str(exc)}
        
        # Validate all data before seeding
        validation_result = self.validator.validate_all(all_data)
        if not validation_result.is_valid:
            logger.error("Data validation failed:")
            for error in validation_result.errors:
                logger.error(f"  - {error}")
            return {"error": "Data validation failed", "details": validation_result.errors}
        
        if validation_result.warnings:
            logger.warning("Data validation warnings:")
            for warning in validation_result.warnings:
                logger.warning(f"  - {warning}")
        
        # Seed in the correct order
        results = {
            "ecosystems": [],
            "agents": [],
            "external_agents": {},
            "users": [],
            "jobs": [],
            "provider_configs": [],
            "workflows": [],
            "agent_checkin_tasks": {},
            "errors": []
        }
        
        try:
            # 1. Tools are MCP-discovered (no YAML seeding)
            # MCP migration: legacy ToolRegistry/EcosystemToolConfig/AgentToolConfig are not used for runtime.
            # Ecosystem/agent tool policy is seeded via ecosystems.yaml + agents.yaml (default_tools + agent.tools).
            logger.info("Skipping tool registry/tool config seeding (MCP-first)")
            results["tools"] = {"status": "mcp_only"}
            
            # 1.5. Seed database providers BEFORE ecosystems (ecosystems reference providers)
            logger.info("Seeding database providers...")
            try:
                db_provider_results = self._seed_database_providers()
                results["database_providers"] = db_provider_results
                logger.info("SUCCESS: Database providers seeded")
            except Exception as e:
                logger.warning(f"Database provider seeding failed: {e}")
                results["database_providers"] = {"error": str(e)}
                # Don't fail the entire seeding process for database provider issues
            
            # 2. Seed ecosystems FIRST (providers need ecosystems to exist)
            if all_data["ecosystems"]:
                logger.info("Seeding ecosystems...")
                results["ecosystems"] = self._seed_ecosystems(all_data["ecosystems"])
            
            # 2.2. Seed content categories AFTER ecosystems (requires admin ecosystem)
            logger.info("Seeding content categories...")
            try:
                data_importer = DataImporter('imports')
                data_importer.db = self.db
                data_importer._seed_default_categories()
                logger.info("SUCCESS: Content categories seeded")
            except Exception as e:
                logger.warning(f"Content category seeding failed: {e}")
                results["content_categories"] = {"error": str(e)}
            
            # 2.5. Seed file storage providers AFTER ecosystems (needed for document uploads)
            logger.info("Seeding file storage providers...")
            try:
                from modules.seed_file_storage_providers import seed_file_storage_providers
                seed_file_storage_providers(self.db)
                results["file_storage_providers"] = {"status": "success"}
                logger.info("SUCCESS: File storage providers seeded")
            except Exception as e:
                logger.warning(f"File storage provider seeding failed: {e}")
                results["file_storage_providers"] = {"error": str(e)}
                # Don't fail the entire seeding process for file storage provider issues
            
            # 2.9. Seed membership roles (system + ecosystem-specific)
            # Must happen before users so roles are available for assignment
            logger.info("Seeding membership roles...")
            try:
                from modules.seed_membership_roles import seed_membership_roles
                membership_roles_result = seed_membership_roles(self.db)
                results["membership_roles"] = membership_roles_result
                system_created = membership_roles_result.get("system_roles", {}).get("created", 0)
                eco_created = membership_roles_result.get("ecosystem_roles", {}).get("roles_created", 0)
                logger.info(f"SUCCESS: Membership roles seeded - {system_created} system, {eco_created} ecosystem-specific")
            except Exception as e:
                logger.warning(f"Membership roles seeding failed: {e}")
                results["membership_roles"] = {"error": str(e)}
                # Don't fail the entire seeding process for membership roles issues

            # 2.95. Seed link_platforms registry BEFORE users/agents/ecosystems
            # so yaml `links:` blocks resolve to the correct platform_slug.
            # If this runs after users, entity_links rows get platform_slug=NULL
            # (or fall back to "custom") and the dynamic-links UI loses its
            # icon mapping. Idempotent — repeat resets just no-op.
            logger.info("Seeding link_platforms registry (must run before users/agents)...")
            try:
                from modules.seed_complete_database import seed_link_platforms
                lp_summary = seed_link_platforms(self.db)
                results["link_platforms"] = lp_summary
                logger.info(
                    "SUCCESS: link_platforms seeded — %d created, %d updated, %d unchanged",
                    lp_summary.get("created", 0),
                    lp_summary.get("updated", 0),
                    lp_summary.get("unchanged", 0),
                )
            except Exception as e:
                logger.warning(f"link_platforms seeding failed: {e}")
                results["link_platforms"] = {"error": str(e)}
                # Don't fail the entire seeding process — entity_links seeded
                # later will warn on unknown platforms and skip those slugs.

            # 3. Seed users
            if all_data["users"]:
                logger.info("Seeding users...")
                results["users"] = self._seed_users(all_data["users"])

            # 3.5. Seed LLM provider configurations BEFORE agents
            # This MUST happen before agent seeding so provider rows and cascading
            # config exist. Note: config/api_keys.yaml credentials are typically
            # imported after yaml_seeder finishes (e.g. run_seed.py step 2:
            # import_api_keys_from_config), which also clears system readiness
            # cache so is_provider_configured sees secrets, not just empty rows.
            logger.info("Seeding LLM provider configurations (required before agents)...")
            provider_results = self._seed_provider_configurations()
            results["provider_configs"] = provider_results

            # Clear system readiness cache after provider table seeding
            # (separate from API key import, which runs later in full reset flows)
            try:
                from modules.services.system_readiness_service import clear_readiness_cache
                clear_readiness_cache()
                logger.info("Cleared system readiness cache after provider configuration seeding")
            except ImportError:
                pass  # Service not available

            # 4. Seed agents
            if all_data["agents"]:
                logger.info("Seeding agents...")
                results["agents"] = self._seed_agents(all_data["agents"])

            # 4.05. Re-resolve users.yaml `primary_contact_agent` references
            # now that agents exist. Users are seeded BEFORE agents (agents
            # depend on user ids for created_by_user_id), so any yaml-declared
            # contact agent ref is unresolvable on the first pass and the
            # user gets primary_contact_agent_id=NULL. This pass patches that
            # up. Idempotent.
            if all_data["users"]:
                logger.info("Re-resolving primary_contact_agent references post-agents...")
                try:
                    pca_summary = self._resolve_pending_primary_contact_agents(
                        all_data["users"]
                    )
                    results["primary_contact_agent_post_pass"] = pca_summary
                    logger.info(
                        "SUCCESS: primary_contact_agent post-pass — examined=%d resolved=%d unresolved=%d",
                        pca_summary.get("examined", 0),
                        pca_summary.get("resolved", 0),
                        pca_summary.get("still_unresolved", 0),
                    )
                except Exception as e:
                    logger.warning("primary_contact_agent post-pass failed: %s", e)
                    results["primary_contact_agent_post_pass"] = {"error": str(e)}

            # 4.4. Seed external agent providers and agents (OpenClaw, federation, etc.)
            # These are specialized agents routed to external runtimes instead of LangGraph.
            logger.info("Seeding external agents...")
            try:
                from modules.seed_external_agents import seed_external_agents
                external_agent_results = seed_external_agents(self.db)
                results["external_agents"] = external_agent_results
                if external_agent_results.get("status") == "success":
                    logger.info(
                        f"SUCCESS: External agents seeded - "
                        f"{len(external_agent_results.get('providers_registered', []))} providers, "
                        f"{external_agent_results.get('agents_created', 0)} agents created, "
                        f"{external_agent_results.get('agents_updated', 0)} updated"
                    )
                elif external_agent_results.get("status") == "skipped":
                    logger.info("INFO: External agents skipped (no configuration file)")
                else:
                    logger.warning(f"External agents seeding partial: {external_agent_results.get('errors', [])}")
            except Exception as e:
                logger.warning(f"External agent seeding failed: {e}")
                results["external_agents"] = {"error": str(e)}
                # Don't fail the entire seeding process for external agent issues

            # 4.5. Seed MCP servers AFTER agents (ecosystems exist; jobs may validate required MCP surfaces)
            #
            # Reset flows sometimes want to DEFER MCP TOOL DISCOVERY (network calls) until services stabilize.
            # However, the MCP *registry tables* must still be seeded here so job installs aren't blocked and
            # social welcome-post scheduling can find definitions.
            defer_mcp_tool_discovery = os.getenv("LABORFORGE_SEED_SKIP_MCP_IN_YAML", "0").strip().lower() in ("1", "true", "yes")
            logger.info("Seeding MCP server definitions and instances (defer_discovery=%s)...", "true" if defer_mcp_tool_discovery else "false")
            try:
                from modules.seed_mcp_definitions import seed_mcp_definitions
                from modules.seed_mcp_instances import seed_mcp_instances

                seed_mcp_definitions(self.db)
                seed_mcp_instances(
                    self.db,
                    discover_tools=(not defer_mcp_tool_discovery),
                    cleanup=True,
                )

                # Apply per-tenant MCP instance overrides from
                # ``ecosystem_tools.yaml`` files in the bundle. The base
                # ``seed_mcp_instances`` above provisions platform defaults;
                # this step layers tenant-specific bindings (instance_name,
                # oauth_status, container_name, etc.) the exporter captured
                # in its per-ecosystem ``ecosystem_tools.yaml``.
                #
                # Closes audit gap R3: prior to this hook, the file was
                # written by EcosystemPackageExporter but no code read it
                # on import / reset.
                try:
                    from modules.seed_ecosystem_tools import (
                        apply_ecosystem_tools_overrides,
                    )

                    overrides_summary = apply_ecosystem_tools_overrides(
                        self.db, self.config_dir,
                    )
                    results["mcp_server_overrides"] = overrides_summary
                    logger.info(
                        "SUCCESS: ecosystem_tools overrides applied "
                        "(applied=%s, skipped=%s)",
                        overrides_summary.get("instances_applied", 0),
                        overrides_summary.get("instances_skipped", 0),
                    )
                except Exception as override_exc:
                    logger.warning(
                        "ecosystem_tools override application failed "
                        "(non-fatal, base instances are still in place): %s",
                        override_exc,
                    )
                    results["mcp_server_overrides"] = {"error": str(override_exc)}

                results["mcp_servers"] = {"status": "success", "tool_discovery_deferred": defer_mcp_tool_discovery}
                logger.info("SUCCESS: MCP servers seeded")
            except Exception as e:
                logger.warning(f"MCP server seeding failed: {e}")
                results["mcp_servers"] = {"error": str(e)}
                # Don't fail the entire seeding process for MCP server issues

            # 4.5.1. Seed ontology versions for ecosystems with ontology enabled
            logger.info("Seeding ontology versions...")
            try:
                from modules.seed_ontology import seed_ontology_system
                seed_ontology_system(self.db)
                results["ontology"] = {"status": "success"}
                logger.info("SUCCESS: Ontology versions seeded")
            except Exception as e:
                logger.warning(f"Ontology seeding failed: {e}")
                results["ontology"] = {"error": str(e)}
                # Don't fail the entire seeding process for ontology issues

            # 4.5.1.5. Seed the platform-wide glossary.
            #
            # ``seed_platform_glossary`` reads
            # ``imports/packages/platform/system/glossary_terms.yaml``
            # (~460 lines of foundational vocabulary) and writes
            # ``GlossaryTerm`` rows with ``ecosystem_id=NULL`` so they
            # cascade to every tenant. The seeder existed but was never
            # called from the main flow before -- the audit found 0
            # glossary_terms rows in the live DB despite the YAML being
            # populated. This wires it in.
            logger.info("Seeding platform glossary terms...")
            try:
                from modules.seed_glossary import seed_platform_glossary
                glossary_result = seed_platform_glossary(self.db)
                results["glossary"] = glossary_result
                logger.info(
                    "SUCCESS: Platform glossary seeded "
                    "(created=%s, updated=%s, skipped=%s, errors=%s)",
                    glossary_result.get("created", 0),
                    glossary_result.get("updated", 0),
                    glossary_result.get("skipped", 0),
                    glossary_result.get("errors", 0),
                )
            except Exception as e:
                logger.warning(f"Glossary seeding failed: {e}")
                results["glossary"] = {"error": str(e)}
                # Non-fatal: glossary is a discovery aid, not a blocker.

            # 4.5.1.6. Seed per-ecosystem glossaries.
            #
            # ``seed_ecosystem_glossary`` writes tenant-scoped ``GlossaryTerm``
            # rows (ecosystem_id set, platform_wide=False) from an optional
            # ``glossary.yaml`` in the ecosystem's package dir. It was
            # implemented but never called -- so an ecosystem could ship a
            # glossary *article* (RAG only) while ``search_glossary`` /
            # ``lookup_glossary_term`` returned nothing for its own vocabulary.
            # This wires it in: any ecosystem package with a ``glossary.yaml``
            # gets its terms seeded into the table the glossary tools read.
            logger.info("Seeding per-ecosystem glossaries...")
            try:
                from modules.seed_glossary import seed_ecosystem_glossary
                eco_glossary_results = {}
                ecosystems_dir = (
                    self.config_dir / "packages" / "platform" / "ecosystems"
                )
                for eco in self.db.query(Ecosystem).all():
                    gpath = ecosystems_dir / eco.slug / "glossary.yaml"
                    if not gpath.exists():
                        continue
                    try:
                        eco_glossary_results[eco.slug] = seed_ecosystem_glossary(
                            self.db, eco.id, str(gpath)
                        )
                    except Exception as inner:
                        logger.warning(
                            "Ecosystem glossary seeding failed for %s: %s",
                            eco.slug, inner,
                        )
                        eco_glossary_results[eco.slug] = {"error": str(inner)}
                results["ecosystem_glossary"] = eco_glossary_results
                if eco_glossary_results:
                    logger.info(
                        "SUCCESS: Per-ecosystem glossaries seeded for: %s",
                        ", ".join(eco_glossary_results.keys()),
                    )
            except Exception as e:
                logger.warning(f"Per-ecosystem glossary seeding failed: {e}")
                results["ecosystem_glossary"] = {"error": str(e)}
                # Non-fatal: glossary is a discovery aid, not a blocker.

            # 4.5.2. Seed teams and departments.
            # Teams must exist before org-role reference validation can attach
            # team-scoped role installs from org_roles.yaml.
            logger.info("Seeding teams and departments...")
            try:
                from modules.seed_teams import seed_teams
                teams_result = seed_teams(self.db, include_job_assignments=False)
                results["teams"] = teams_result
                logger.info("SUCCESS: Teams and departments seeded")
            except Exception as e:
                logger.warning(f"Teams seeding failed: {e}")
                results["teams"] = {"error": str(e)}
                # Don't fail the entire seeding process for teams issues

            # 4.5.3. Seed organizational roles and routing rules
            logger.info("Seeding organizational roles...")
            try:
                from modules.seed_org_roles import seed_org_roles
                org_roles_result = seed_org_roles(self.db)
                results["org_roles"] = org_roles_result
                logger.info("SUCCESS: Organizational roles seeded")
            except Exception as e:
                logger.warning(f"Organizational roles seeding failed: {e}")
                results["org_roles"] = {"error": str(e)}
                # Don't fail the entire seeding process for org roles issues

            # 4.5.4. Apply governance profiles (AEP): named oversight
            # postures + data-residency policies declared in ecosystem.yaml
            # `governance:` blocks. Must run after ecosystems exist; the
            # profile is a base under settings["oversight"] (tenant keys win).
            logger.info("Applying governance profiles (oversight + residency)...")
            try:
                from modules.seed_governance import seed_governance
                governance_result = seed_governance(self.db)
                results["governance"] = governance_result
                logger.info(
                    "SUCCESS: Governance seeded - %s residency policies, "
                    "%s oversight profiles applied, %s residency attachments",
                    governance_result.get("residency_policies", {}).get("created", 0)
                    + governance_result.get("residency_policies", {}).get("updated", 0),
                    governance_result.get("profiles", {}).get("oversight_applied", 0),
                    governance_result.get("profiles", {}).get("residency_applied", 0),
                )
            except Exception as e:
                logger.warning(f"Governance profile seeding failed: {e}")
                results["governance"] = {"error": str(e)}
                # Non-fatal: governance defaults to the platform policy document.

            # 4.5.5. Apply post-seed human affiliations declared in users.yaml
            if all_data["users"]:
                logger.info("Applying seeded user affiliations...")
                try:
                    affiliation_result = self._apply_seeded_user_affiliations(all_data["users"])
                    results["user_affiliations"] = affiliation_result
                    logger.info(
                        "SUCCESS: User affiliations applied - %s membership roles, %s org assignments, %s team memberships",
                        affiliation_result.get("membership_roles_applied", 0),
                        affiliation_result.get("org_role_assignments_applied", 0),
                        affiliation_result.get("team_memberships_applied", 0),
                    )
                except Exception as e:
                    logger.warning(f"User affiliation seeding failed: {e}")
                    results["user_affiliations"] = {"error": str(e)}

            # 4.6. Seed jobs (Jobs App Store) AFTER agents + MCP seeding
            if all_data.get("jobs"):
                logger.info("Seeding jobs (Jobs App Store)...")
                results["jobs"] = self._seed_jobs(all_data["jobs"])
                try:
                    from modules.seeding.profile_schedule_overrides import (
                        apply_profile_job_schedule_overrides,
                    )

                    schedule_override_results = apply_profile_job_schedule_overrides(self.db)
                    results["profile_job_schedule_overrides"] = schedule_override_results
                    if schedule_override_results.get("applied"):
                        logger.info(
                            "SUCCESS: Profile job schedule overrides applied to %s install(s)",
                            schedule_override_results.get("applied"),
                        )
                except Exception as schedule_exc:
                    logger.warning("Profile job schedule override pass failed: %s", schedule_exc)
                    results["profile_job_schedule_overrides"] = {"error": str(schedule_exc)}

            # 4.6.0. Seed team-level job assignments after job installs exist.
            logger.info("Seeding team-level job assignments...")
            try:
                from modules.seed_teams import seed_team_job_assignments

                team_job_result = seed_team_job_assignments(self.db)
                results["team_job_assignments"] = team_job_result
                logger.info(
                    "SUCCESS: Team job assignments seeded - %s created, %s skipped",
                    team_job_result.get("job_assignments_created", 0),
                    team_job_result.get("job_assignments_skipped", 0),
                )
            except Exception as e:
                logger.warning(f"Team job assignment seeding failed: {e}")
                results["team_job_assignments"] = {"error": str(e)}
                # Don't fail seeding for team job assignment issues

            # 4.6.1. Seed role-based job assignments (from OrgRole.required_jobs)
            logger.info("Seeding role-based job assignments...")
            try:
                role_job_result = self.seed_role_based_job_assignments()
                results["role_job_assignments"] = role_job_result
                if role_job_result["assignments_created"] > 0:
                    logger.info(
                        f"SUCCESS: Created {role_job_result['assignments_created']} role-based job assignments"
                    )
                else:
                    logger.info("SUCCESS: No new role-based job assignments needed")
            except Exception as e:
                logger.warning(f"Role-based job assignment seeding failed: {e}")
                results["role_job_assignments"] = {"error": str(e)}
                # Don't fail seeding for role job assignment issues

            # 4.7. Normalize job stack_order values to ensure sequential ordering per agent
            logger.info("Normalizing job stack_order values...")
            try:
                normalize_result = self.normalize_job_stack_orders()
                results["stack_order_normalization"] = normalize_result
                if normalize_result["agents_normalized"] > 0:
                    logger.info(
                        f"SUCCESS: Normalized stack_order for {normalize_result['agents_normalized']} agents "
                        f"({normalize_result['assignments_updated']} assignments updated)"
                    )
                else:
                    logger.info("SUCCESS: All stack_orders already normalized")
            except Exception as e:
                logger.warning(f"Stack order normalization failed: {e}")
                results["stack_order_normalization"] = {"error": str(e)}
                # Don't fail seeding for normalization issues - runtime handles ties gracefully

            # 4.8. Sync platform task definitions from Celery beat schedule
            # This must happen before seeding ecosystem task configs (which reference platform tasks)
            logger.info("Syncing platform task definitions from Celery beat schedule...")
            try:
                from modules.services.task_registration_service import sync_platform_tasks_on_startup
                task_reg_results = sync_platform_tasks_on_startup()
                results["platform_tasks"] = task_reg_results
                logger.info(
                    f"SUCCESS: Platform tasks synced - "
                    f"{task_reg_results.get('created', 0)} created, "
                    f"{task_reg_results.get('updated', 0)} updated, "
                    f"{task_reg_results.get('total_tasks', 0)} total"
                )
            except Exception as e:
                logger.warning(f"Platform task sync failed: {e}")
                results["platform_tasks"] = {"error": str(e)}
                # Don't fail seeding - task config seeding will just log warnings for missing tasks

            # 4.9. Seed ecosystem task configs from YAML (per-ecosystem schedule overrides)
            logger.info("Seeding ecosystem task configurations...")
            try:
                from modules.seeders.seed_task_configs import seed_all_ecosystem_task_configs
                task_config_results = seed_all_ecosystem_task_configs(self.db)
                results["ecosystem_task_configs"] = task_config_results
                configs_seeded = task_config_results.get("configs_seeded", 0)
                if configs_seeded > 0:
                    logger.info(f"SUCCESS: Ecosystem task configs seeded for {configs_seeded} ecosystems")
                else:
                    logger.info("SUCCESS: No ecosystem task configs to seed (using defaults)")
            except Exception as e:
                logger.warning(f"Ecosystem task config seeding failed: {e}")
                results["ecosystem_task_configs"] = {"error": str(e)}
                # Don't fail seeding for task config issues - tasks use defaults

            # 4.10. Seed custom field definitions from YAML
            logger.info("Seeding custom field definitions...")
            try:
                from modules.seeders.seed_custom_fields import seed_all_custom_field_definitions
                custom_fields_results = seed_all_custom_field_definitions(self.db)
                results["custom_fields"] = custom_fields_results
                total_created = custom_fields_results.get("total_created", 0)
                total_updated = custom_fields_results.get("total_updated", 0)
                if total_created > 0 or total_updated > 0:
                    logger.info(
                        f"SUCCESS: Custom fields seeded - "
                        f"{total_created} created, {total_updated} updated"
                    )
                else:
                    logger.info("SUCCESS: No custom fields to seed")
            except Exception as e:
                logger.warning(f"Custom field seeding failed: {e}")
                results["custom_fields"] = {"error": str(e)}
                # Don't fail seeding for custom field issues

            # 5. (Moved earlier - LLM provider configs now seeded before agents at step 3.5)

            # 5.5. Seed superuser ecosystem memberships (intern role in all platform ecosystems)
            logger.info("Seeding superuser ecosystem memberships...")
            try:
                from modules.seed_complete_database import seed_superuser_ecosystem_memberships
                membership_results = seed_superuser_ecosystem_memberships(self.db)
                results["superuser_memberships"] = membership_results
                if membership_results.get("success"):
                    logger.info(
                        f"SUCCESS: Superuser memberships seeded - "
                        f"{membership_results.get('memberships_created', 0)} created, "
                        f"{membership_results.get('primary_contacts_set', 0)} primary contacts set"
                    )
                else:
                    logger.warning(f"Superuser membership seeding had issues: {membership_results.get('errors', [])}")
            except Exception as e:
                logger.warning(f"Superuser membership seeding failed: {e}")
                results["superuser_memberships"] = {"error": str(e)}
                # Don't fail the entire seeding process for membership issues

            # 6. Seed reaction types (RLHF and social)
            logger.info("Seeding reaction types...")
            try:
                from modules.seed_complete_database import seed_reaction_types
                seed_reaction_types(self.db)
                results["reaction_types"] = {"status": "success"}
                logger.info("SUCCESS: Reaction types seeded")
            except Exception as e:
                logger.warning(f"Reaction types seeding failed: {e}")
                results["reaction_types"] = {"error": str(e)}
                # Don't fail the entire seeding process for reaction type issues

            # 7. Seed vector database providers
            logger.info("Seeding vector database providers...")
            try:
                from modules.seed_vector_db import seed_vector_db_providers
                seed_vector_db_providers(self.db)
                results["vector_providers"] = {"status": "success"}
                logger.info("SUCCESS: Vector database providers seeded")
            except Exception as e:
                logger.warning(f"Vector provider seeding failed: {e}")
                results["vector_providers"] = {"error": str(e)}
                # Don't fail the entire seeding process for vector provider issues
            
            # 7.5. Seed email providers
            logger.info("Seeding email providers...")
            try:
                from modules.seed_complete_database import seed_email_providers
                seed_email_providers(self.db)
                results["email_providers"] = {"status": "success"}
                logger.info("SUCCESS: Email providers seeded")
            except Exception as e:
                logger.warning(f"Email provider seeding failed: {e}")
                results["email_providers"] = {"error": str(e)}
                # Don't fail the entire seeding process for email provider issues

            # 7.5a. Reconcile agent email inboxes. Agents declare an
            # ``email_inbox:`` block (normalized onto settings['email_inbox']
            # during agent seeding); the binding can only be made now that
            # email providers exist. Idempotent + non-fatal per agent.
            logger.info("Reconciling agent email inboxes...")
            try:
                from modules.services.agent_inbox_provisioning_service import (
                    reconcile_agent_inboxes,
                )
                inbox_summary = reconcile_agent_inboxes(self.db)
                results["agent_inboxes"] = inbox_summary
                logger.info(
                    "SUCCESS: Agent inboxes reconciled - "
                    "examined=%d provisioned=%d existing=%d skipped=%d errors=%d",
                    inbox_summary.get("examined", 0),
                    inbox_summary.get("provisioned", 0),
                    inbox_summary.get("existing", 0),
                    inbox_summary.get("skipped", 0),
                    inbox_summary.get("errors", 0),
                )
            except Exception as e:
                logger.warning(f"Agent inbox reconcile failed: {e}")
                results["agent_inboxes"] = {"error": str(e)}
                # Don't fail the entire seeding process for inbox reconcile issues

            # 7.5b. Seed per-agent external email bindings from
            # config/agent_bindings.yaml (gitignored, optional). Wires
            # credentialed external mailboxes (Gmail/IMAP/etc.) to agents via
            # UnifiedCredentialService + AgentInboxProvisioningService. A
            # missing file is a no-op; previously this seeder existed but was
            # never invoked by any reset/seed path (dead code). Non-fatal.
            logger.info("Seeding agent email bindings (config/agent_bindings.yaml)...")
            try:
                from modules.seed_agent_bindings import seed_agent_bindings_from_config
                bindings_result = seed_agent_bindings_from_config(db=self.db)
                results["agent_bindings"] = {
                    "config_path": bindings_result.config_path,
                    "total_entries": bindings_result.total_entries,
                    "applied": bindings_result.applied,
                    "skipped": bindings_result.skipped,
                    "errors": bindings_result.errors,
                    "load_error": bindings_result.load_error,
                }
                logger.info(
                    "SUCCESS: Agent email bindings - total=%d applied=%d skipped=%d errors=%d",
                    bindings_result.total_entries, bindings_result.applied,
                    bindings_result.skipped, bindings_result.errors,
                )
            except Exception as e:
                logger.warning(f"Agent email binding seeding failed: {e}")
                results["agent_bindings"] = {"error": str(e)}
                # Don't fail the entire seeding process for binding issues

            # 7.5b. (link_platforms seeding moved to section 2.95 — must run
            # BEFORE _seed_users so yaml `links:` blocks resolve to the right
            # platform_slug. Leaving this comment as a breadcrumb.)

            # 7.5c. Backfill entity_links from legacy User.social_links for
            # any user who didn't get the new yaml `links:` block. Idempotent
            # — users with existing entity_links rows are skipped.
            logger.info("Backfilling entity_links from User.social_links...")
            try:
                from modules.seed_complete_database import (
                    migrate_user_social_links_to_entity_links,
                )
                migration_summary = migrate_user_social_links_to_entity_links(self.db)
                results["entity_links_backfill"] = migration_summary
                logger.info(
                    "SUCCESS: social_links → entity_links — examined=%d migrated=%d links=%d",
                    migration_summary.get("users_examined", 0),
                    migration_summary.get("users_migrated", 0),
                    migration_summary.get("links_created", 0),
                )
            except Exception as e:
                logger.warning(f"social_links → entity_links migration failed: {e}")
                results["entity_links_backfill"] = {"error": str(e)}

            # 7.5.1. Seed calendar and project management providers
            logger.info("Seeding calendar and project providers...")
            try:
                from modules.seed_complete_database import seed_calendar_and_project_providers
                cal_proj_results = seed_calendar_and_project_providers(self.db)
                results["calendar_project_providers"] = cal_proj_results
                logger.info(
                    f"SUCCESS: Calendar/Project providers seeded - "
                    f"{cal_proj_results.get('calendar_providers_created', 0)} calendar, "
                    f"{cal_proj_results.get('project_providers_created', 0)} project"
                )
            except Exception as e:
                logger.warning(f"Calendar/Project provider seeding failed: {e}")
                results["calendar_project_providers"] = {"error": str(e)}
                # Don't fail the entire seeding process for provider issues

            # 7.6. Seed SSO OAuth providers (Google, Microsoft, Apple)
            logger.info("Seeding SSO OAuth providers...")
            try:
                from modules.seed_sso_providers import seed_sso_providers
                sso_results = seed_sso_providers(self.db)
                results["sso_providers"] = sso_results
                logger.info(
                    f"SUCCESS: SSO providers seeded - "
                    f"{sso_results.get('providers_created', 0)} created, "
                    f"{sso_results.get('providers_updated', 0)} updated, "
                    f"{sso_results.get('providers_skipped', 0)} skipped"
                )
            except Exception as e:
                logger.warning(f"SSO provider seeding failed: {e}")
                results["sso_providers"] = {"error": str(e)}
                # Don't fail the entire seeding process for SSO provider issues

            # 7.6.1. Seed MCP OAuth providers (GitHub, Google, Slack, etc.)
            logger.info("Seeding MCP OAuth providers...")
            try:
                from modules.seed_mcp_oauth_providers import seed_mcp_oauth_providers
                mcp_oauth_results = seed_mcp_oauth_providers(self.db)
                results["mcp_oauth_providers"] = mcp_oauth_results
                logger.info(
                    f"SUCCESS: MCP OAuth providers seeded - "
                    f"{mcp_oauth_results.get('providers_created', 0)} created, "
                    f"{mcp_oauth_results.get('providers_updated', 0)} updated, "
                    f"{mcp_oauth_results.get('providers_skipped', 0)} skipped"
                )
            except Exception as e:
                logger.warning(f"MCP OAuth provider seeding failed: {e}")
                results["mcp_oauth_providers"] = {"error": str(e)}
                # Don't fail the entire seeding process for MCP OAuth provider issues

            # 7.7. Seed secrets provider configuration (required for MCP credentials)
            # Only admin ecosystem gets explicit config - others cascade from admin
            logger.info("Seeding secrets provider configuration for admin ecosystem...")
            try:
                from modules.seed_secrets_provider import seed_secrets_providers, verify_cascading_works
                
                secrets_results = seed_secrets_providers(self.db)
                
                # Verify cascading works
                verification = verify_cascading_works(self.db)
                secrets_results["cascade_verification"] = verification
                
                if verification.get("cascade_works") and verification.get("test_operations"):
                    logger.info(
                        f"SUCCESS: Secrets provider seeded for admin ecosystem, "
                        f"cascade verified for {secrets_results.get('cascading_ecosystems', 0)} other ecosystems"
                    )
                else:
                    logger.warning(f"Secrets provider cascade verification issues: {verification}")
                
                results["secrets_providers"] = secrets_results
            except Exception as e:
                logger.warning(f"Secrets provider seeding failed: {e}")
                results["secrets_providers"] = {"error": str(e)}
                # Don't fail the entire seeding process for secrets provider issues

            # 7.8. Seed Google Analytics configuration (from env var or YAML)
            logger.info("Seeding Google Analytics configuration...")
            try:
                from modules.seed_gcp_analytics import seed_gcp_analytics
                seed_gcp_analytics(self.db)
                results["gcp_analytics"] = {"success": True}
                logger.info("SUCCESS: Google Analytics configuration seeded")
            except Exception as e:
                logger.warning(f"Google Analytics seeding failed: {e}")
                results["gcp_analytics"] = {"error": str(e)}
                # Don't fail the entire seeding process for GA issues

            # 7.9. Seed platform donation configuration.
            # Creates DonationConfig + DonationTier + PaymentProvider rows
            # against the admin ecosystem from
            # ``imports/packages/platform/system/donations.yaml`` — drives
            # the platform's own /donate surface. Per-tenant donation
            # config (the ``donations:`` block inside each ecosystem.yaml)
            # is applied separately by the ecosystem seeder via
            # ``apply_donation_block``.
            logger.info("Seeding platform donation configuration...")
            try:
                from modules.seed_donations import seed_donations
                donation_results = seed_donations(self.db)
                results["donations_platform"] = donation_results
                logger.info(
                    "SUCCESS: Donations seeded - "
                    "config_created=%s config_updated=%s "
                    "tiers c=%d u=%d providers c=%d u=%d campaigns c=%d u=%d",
                    donation_results.get("config_created"),
                    donation_results.get("config_updated"),
                    donation_results.get("tiers_created", 0),
                    donation_results.get("tiers_updated", 0),
                    donation_results.get("providers_created", 0),
                    donation_results.get("providers_updated", 0),
                    donation_results.get("campaigns_created", 0),
                    donation_results.get("campaigns_updated", 0),
                )
            except Exception as e:
                logger.warning(f"Donation seeding failed: {e}")
                results["donations_platform"] = {"error": str(e)}
                # Don't fail the entire seeding process for donations.

            # 7.10. Seed subscription tiers.
            # Reads ``imports/packages/platform/system/subscriptions.yaml``
            # and upserts the platform-wide SubscriptionTier catalog
            # (tiers are global, not per-ecosystem — each tenant picks
            # a tier when their EcosystemSubscription is created).
            logger.info("Seeding subscription tiers...")
            try:
                from modules.seed_subscriptions import seed_subscriptions
                sub_results = seed_subscriptions(self.db)
                results["subscription_tiers"] = sub_results
                logger.info(
                    "SUCCESS: Subscription tiers seeded - "
                    "%d created, %d updated",
                    sub_results.get("tiers_created", 0),
                    sub_results.get("tiers_updated", 0),
                )
            except Exception as e:
                logger.warning(f"Subscription tier seeding failed: {e}")
                results["subscription_tiers"] = {"error": str(e)}
                # Don't fail the entire seeding process for subscriptions.

            # 8. Seed OAuth2 clients using existing sophisticated system
            logger.info("Seeding OAuth2 clients using existing system...")
            try:
                oauth2_results = self.seed_oauth2_clients()
                results["oauth2_clients"] = oauth2_results
                logger.info("SUCCESS: OAuth2 client seeding completed")
            except Exception as e:
                logger.warning(f"OAuth2 client seeding failed: {e}")
                results["oauth2_clients"] = {"error": str(e)}
                # Don't fail the entire seeding process for OAuth2 issues
            
            # 9. Configure embedding thread manager based on ecosystem settings (if enabled)
            if use_threaded_embeddings:
                logger.info("Configuring embedding thread manager for threaded embedding generation...")
                try:
                    self._configure_embedding_thread_manager()
                    logger.info("SUCCESS: Embedding thread manager configured")
                except Exception as e:
                    logger.warning(f"Embedding thread manager configuration failed: {e}")
                    # Don't fail the entire seeding process for this
            else:
                logger.info("Skipping embedding thread manager configuration (use_threaded_embeddings=False)")
            
            # 10. Seed documents from imports (OPTIONAL - requires providers to be configured)
            if seed_documents:
                logger.info("Seeding documents from imports...")
                try:
                    document_results = self._seed_documents_from_imports()
                    results["documents"] = document_results
                    logger.info("SUCCESS: Document seeding completed")
                except Exception as e:
                    logger.warning(f"Document seeding failed: {e}")
                    results["documents"] = {"error": str(e)}
                try:
                    content_package_results = self._seed_content_packages()
                    results["content_packages"] = content_package_results
                    logger.info(
                        "SUCCESS: Content package seeding completed - "
                        "%s packages, %s documents",
                        content_package_results.get("packages_processed", 0),
                        content_package_results.get("documents_processed", 0),
                    )
                except Exception as e:
                    logger.warning(f"Content package seeding failed: {e}")
                    results["content_packages"] = {"error": str(e)}
            else:
                logger.info("Skipping document seeding (will be done after provider configuration)")
                results["documents"] = {"status": "skipped", "reason": "deferred until after provider configuration"}
                # Don't fail the entire seeding process for document issues
            
            # 11. Seed system workflows
            logger.info("Seeding system workflows...")
            try:
                from modules.seed_workflows import seed_system_workflows
                workflow_results = seed_system_workflows(self.db)
                results["workflows"] = workflow_results
                logger.info(f"SUCCESS: System workflows seeded - {workflow_results}")
            except Exception as e:
                logger.warning(f"System workflow seeding failed: {e}")
                results["workflows"] = {"error": str(e)}
                # Don't fail the entire seeding process for workflow issues

            # 11a. Seed tenant-owned workflows from
            # imports/packages/platform/ecosystems/<slug>/workflows/. These
            # land under each ecosystem's own ecosystem_id (not admin) and
            # default is_system=False / is_public=False — they are NOT
            # cascading platform assets.
            logger.info("Seeding ecosystem-scoped workflows...")
            try:
                from modules.seed_workflows import seed_ecosystem_workflows
                eco_workflow_results = seed_ecosystem_workflows(self.db)
                results["ecosystem_workflows"] = eco_workflow_results
                logger.info(
                    f"SUCCESS: Ecosystem workflows seeded - "
                    f"{eco_workflow_results.get('seeded', 0)} created, "
                    f"{eco_workflow_results.get('updated', 0)} updated, "
                    f"{eco_workflow_results.get('skipped', 0)} skipped"
                )
            except Exception as e:
                logger.warning(f"Ecosystem workflow seeding failed: {e}")
                results["ecosystem_workflows"] = {"error": str(e)}
            
            # 11b. Seed system and ecosystem skills
            logger.info("Seeding skills...")
            try:
                from modules.seed_skills import seed_skills
                skill_results = seed_skills(self.db)
                results["skills"] = skill_results
                logger.info(
                    f"SUCCESS: Skills seeded - "
                    f"{skill_results.get('total_created', 0)} created, "
                    f"{skill_results.get('total_updated', 0)} updated"
                )
            except Exception as e:
                logger.warning(f"Skills seeding failed: {e}")
                results["skills"] = {"error": str(e)}
                # Don't fail the entire seeding process for skill issues

            # 11c. Seed skill bundles (composable groupings of skills).
            # Must run AFTER skills so members can resolve by slug.
            #
            # `skill_bundles` is RLS-protected (see migration de506ab6f80a).
            # The default seeder session (laborforge_app) does not have
            # BYPASSRLS, so writes hit psycopg2.errors.InsufficientPrivilege
            # and SQLAlchemy rolls the transaction back — which then poisons
            # every subsequent step on this session ("This Session's
            # transaction has been rolled back due to a previous exception").
            # Use a short-lived admin session here, and rollback on failure
            # so self.db remains usable for downstream steps.
            logger.info("Seeding skill bundles...")
            try:
                from modules.seed_skill_bundles import seed_skill_bundles
                from modules.database import AdminSessionLocal

                bundle_db = AdminSessionLocal()
                try:
                    bundle_results = seed_skill_bundles(bundle_db)
                finally:
                    try:
                        bundle_db.commit()
                    except Exception:
                        bundle_db.rollback()
                    bundle_db.close()

                results["skill_bundles"] = bundle_results
                logger.info(
                    f"SUCCESS: Skill bundles seeded - "
                    f"{bundle_results.get('bundles', 0)} bundles, "
                    f"{bundle_results.get('members', 0)} members"
                )
            except Exception as e:
                logger.warning(f"Skill bundle seeding failed: {e}")
                results["skill_bundles"] = {"error": str(e)}
                # Defense in depth: even if the failure was on bundle_db, an
                # earlier or unrelated path may have left self.db in a bad
                # state. Roll it back so subsequent steps don't cascade-fail
                # with "Session's transaction has been rolled back".
                try:
                    self.db.rollback()
                except Exception:
                    pass

            # 12. Seed system prompt templates (needed by group chats and check-in tasks)
            logger.info("Seeding system prompt templates...")
            try:
                from modules.seed_complete_database import seed_prompt_templates
                prompt_results = seed_prompt_templates(self.db)
                results["prompt_templates"] = prompt_results
                logger.info(
                    f"SUCCESS: Prompt templates seeded - "
                    f"{prompt_results.get('templates_added', 0)} added, "
                    f"{prompt_results.get('templates_updated', 0)} updated"
                )
            except Exception as e:
                logger.warning(f"Prompt template seeding failed: {e}")
                results["prompt_templates"] = {"error": str(e)}

            # 12b. Seed ecosystem-specific prompt template overrides. Runs
            # AFTER the base prompt templates so ecosystems can override
            # system defaults (e.g. autonomy.moment framed per-ecosystem).
            # Requires ecosystems to already exist in DB — they're seeded in
            # step 4, well before this point.
            logger.info("Seeding ecosystem-specific prompt templates...")
            try:
                from modules.conversations.ecosystem_prompt_template_seeder import seed_ecosystem_prompt_templates
                eco_prompt_results = seed_ecosystem_prompt_templates(self.db)
                results["ecosystem_prompt_templates"] = eco_prompt_results
                logger.info(
                    "SUCCESS: Ecosystem prompt templates - %s created, %s updated across %s ecosystems",
                    eco_prompt_results.get("templates_created", 0),
                    eco_prompt_results.get("templates_updated", 0),
                    eco_prompt_results.get("ecosystems_processed", 0),
                )
            except Exception as e:
                logger.warning(f"Ecosystem prompt template seeding failed: {e}")
                results["ecosystem_prompt_templates"] = {"error": str(e)}
                # Don't fail the entire seeding process for prompt template issues

            # 13. Seed ecosystem group chats (All Agents conversations)
            logger.info("Seeding ecosystem group chats...")
            try:
                from modules.conversations.ecosystem_groupchat_seeder import seed_ecosystem_groupchats
                groupchat_results = seed_ecosystem_groupchats(self.db)
                results["ecosystem_groupchats"] = groupchat_results
                logger.info(
                    f"SUCCESS: Ecosystem group chats seeded - "
                    f"{groupchat_results.get('conversations_created', 0)} created, "
                    f"{groupchat_results.get('skipped', 0)} skipped"
                )
            except Exception as e:
                logger.warning(f"Ecosystem group chat seeding failed: {e}")
                results["ecosystem_groupchats"] = {"error": str(e)}
                # Don't fail the entire seeding process for groupchat issues

            # 13a. Seed campaigns from per-ecosystem campaigns.yaml files
            logger.info("Seeding campaigns...")
            try:
                from modules.seed_campaigns import seed_campaigns

                campaign_results = seed_campaigns(self.db)
                results["campaigns"] = campaign_results
                logger.info(
                    "SUCCESS: Campaigns seeded - %s campaigns, %s phases, %s assignments",
                    campaign_results.get("campaigns_created", 0),
                    campaign_results.get("phases_created", 0),
                    campaign_results.get("assignments_created", 0),
                )
            except Exception as e:
                logger.warning(f"Campaign seeding failed: {e}")
                results["campaigns"] = {"error": str(e)}
                try:
                    self.db.rollback()
                except Exception:
                    pass

            # 13b. Seed social rooms AND trigger agent initialization posts.
            # Rooms must feel alive from the jump — the variant with
            # initialization kicks off agent welcome/opening posts so a first
            # visitor doesn't walk into an empty room. The agents whose
            # subscriptions have check_in_schedule crons continue the pulse
            # on their own cadence.
            logger.info("Seeding social rooms (with agent initialization)...")
            try:
                from modules.conversations.social_room_seeder import seed_social_rooms_with_initialization

                # Iterate ALL active ecosystems and pick the ones that opt in
                # to social-room bootstrap via settings.social.seed_rooms_on_init.
                # Was hardcoded to ["social", "hipster-energy"]; now
                # config-driven so a runtime-created ecosystem with social
                # rooms gets bootstrapped without code edits.
                opted_in: list[str] = []
                active_ecos = self.db.query(Ecosystem).filter(
                    Ecosystem.is_active.is_(True)
                ).all()
                for eco in active_ecos:
                    if not isinstance(eco.settings, dict):
                        continue
                    social_cfg = eco.settings.get("social") or {}
                    if isinstance(social_cfg, dict) and social_cfg.get("seed_rooms_on_init"):
                        opted_in.append(eco.slug)

                if not opted_in:
                    logger.info(
                        "No ecosystems opted into social-rooms bootstrap "
                        "(settings.social.seed_rooms_on_init=true) — skipping."
                    )
                    results["social_rooms"] = {"skipped": "no_opted_in_ecosystems"}
                else:
                    logger.info(
                        "Social-rooms bootstrap will run for ecosystems: %s",
                        opted_in,
                    )
                    social_room_results = seed_social_rooms_with_initialization(
                        self.db,
                        trigger_agent_posts=True,
                        ecosystem_slugs=opted_in,
                    )
                    results["social_rooms"] = social_room_results
                    logger.info(
                        "SUCCESS: Social rooms seeded - %s created, %s updated, %s skipped",
                        social_room_results.get("rooms_created", 0),
                        social_room_results.get("rooms_updated", 0),
                        social_room_results.get("rooms_skipped", 0),
                    )
            except Exception as e:
                logger.warning(f"Social room seeding failed: {e}")
                results["social_rooms"] = {"error": str(e)}
                # CRITICAL: avoid poisoning the seeding session for later steps
                try:
                    self.db.rollback()
                except Exception:
                    pass
                # Don't fail the entire seeding process for room issues

            # 13b-ii. Expose runtime-real public conversations for sharing.
            logger.info("Seeding public shareable conversations...")
            try:
                from modules.conversations.public_conversation_seeder import (
                    seed_public_shareable_conversations,
                )
                # Seed general public conversations
                public_conv_results = seed_public_shareable_conversations(self.db)
                results["public_conversations"] = public_conv_results
                logger.info(
                    "SUCCESS: Public conversations seeded - %s created/updated",
                    len(public_conv_results.get("created_or_updated", [])),
                )
            except Exception as e:
                logger.warning(f"Public conversation seeding failed: {e}")
                results["public_conversations"] = {"error": str(e)}
                try:
                    self.db.rollback()
                except Exception:
                    pass

            # 13c. Ecosystem startup bootstrap tasks are now seeded AFTER MCP seeding
            #
            # Rationale:
            # - Startup tasks require MCP definitions/instances to exist (e.g., Social MCP for welcome posts)
            # - MCP seeding happens after YAML seeding in the reset flow
            # - We defer startup task seeding to the MCP seeding script (seed_ecosystem_startup_tasks_post_mcp)
            #
            # See: scripts/reset/seed_manager.py -> _run_seed_mcp_integration()
            logger.info("Ecosystem startup tasks will be seeded after MCP integration (deferred)")
            results["ecosystem_startup_tasks"] = {"deferred": True, "reason": "requires MCP definitions"}
            
            # 14. Seed agent check-in tasks (syncs based on ecosystem config)
            # NOTE: Must come AFTER prompt templates since check-in tasks use template lookups
            logger.info("Syncing agent check-in tasks based on ecosystem configuration...")
            try:
                from modules.scheduler.checkin_sync_service import sync_all_ecosystem_checkins
                checkin_results = sync_all_ecosystem_checkins(db=self.db)
                results["agent_checkin_tasks"] = checkin_results
                logger.info(
                    f"SUCCESS: Agent check-in tasks synced - "
                    f"{checkin_results.get('total_tasks_created', 0)} created, "
                    f"{checkin_results.get('total_tasks_updated', 0)} updated, "
                    f"{checkin_results.get('total_tasks_paused', 0)} paused, "
                    f"{checkin_results.get('total_tasks_skipped', 0)} skipped"
                )

                # NOTE: Tasks are stored in DB and executed by Celery Beat via check_and_execute_due_tasks.
                # No need to reload into APScheduler (it's not used for scheduling anymore).
                logger.info("Tasks seeded to DB. Celery Beat will pick them up via check_and_execute_due_tasks.")

            except Exception as e:
                logger.warning(f"Agent check-in task sync failed: {e}")
                results["agent_checkin_tasks"] = {"error": str(e)}
                # Don't fail the entire seeding process for check-in task issues

            # 14.5 Seed job schedule runner tasks (per-ecosystem)
            logger.info("Seeding job schedule runner tasks...")
            try:
                from modules.jobs.job_schedule_runner_seeder import seed_job_schedule_runner_tasks

                runner_results = seed_job_schedule_runner_tasks(self.db)
                results["job_schedule_runners"] = runner_results
                logger.info(
                    "SUCCESS: Job schedule runners seeded - %s created, %s skipped, %s errors",
                    runner_results.get("created", 0),
                    runner_results.get("skipped", 0),
                    len(runner_results.get("errors", []) or []),
                )

                # NOTE: Tasks are stored in DB. Celery Beat polls via check_and_execute_due_tasks.
                logger.info("Job schedule runner tasks seeded. Celery Beat will execute them.")
            except Exception as e:
                logger.warning("Job schedule runner seeding failed: %s", e)
                results["job_schedule_runners"] = {"error": str(e)}
                try:
                    self.db.rollback()
                except Exception:
                    pass
            
            # 15. Seed system analytics task (daily platform monitoring)
            logger.info("Seeding system analytics task...")
            try:
                from modules.seed_analytics_task import seed_system_analytics_task
                analytics_result = seed_system_analytics_task(db=self.db)
                results["analytics_task"] = analytics_result
                
                if analytics_result.get("status") == "created":
                    logger.info(
                        f"SUCCESS: Analytics task created (task_id={analytics_result.get('task_id')}, "
                        f"schedule='0 2 * * *')"
                    )
                elif analytics_result.get("status") == "skipped":
                    logger.info("INFO: Analytics task already exists, skipped creation")
                else:
                    logger.warning(f"Analytics task seeding result: {analytics_result}")
            except Exception as e:
                logger.warning(f"Analytics task seeding failed: {e}")
                results["analytics_task"] = {"error": str(e)}
                # Don't fail the entire seeding process for analytics task issues
            
            # 15.5. Seed dashboard snapshot task (every 10 minutes for fast dashboard loads)
            logger.info("Seeding dashboard snapshot generation task...")
            try:
                from modules.seed_dashboard_snapshot_task import seed_dashboard_snapshot_task
                dashboard_result = seed_dashboard_snapshot_task(db=self.db)
                results["dashboard_snapshot_task"] = dashboard_result
                
                if dashboard_result.get("status") == "created":
                    logger.info(
                        f"SUCCESS: Dashboard snapshot task created (task_id={dashboard_result.get('task_id')}, "
                        f"schedule='*/10 * * * *' - every 10 minutes)"
                    )
                elif dashboard_result.get("status") == "skipped":
                    logger.info("INFO: Dashboard snapshot task already exists, skipped creation")
                else:
                    logger.warning(f"Dashboard snapshot task seeding result: {dashboard_result}")
            except Exception as e:
                logger.warning(f"Dashboard snapshot task seeding failed: {e}")
                results["dashboard_snapshot_task"] = {"error": str(e)}
                # Don't fail the entire seeding process for dashboard task issues

            # 15.6. System integrity generation is now driven by Celery beat
            # (modules/tasks/diagnostics_tasks.py:scheduled_comprehensive_audit),
            # not by a row in the platform Task table. The previous seeder
            # created a Task with function_name='generate_system_integrity_report',
            # but that function name is ONLY handled by the legacy
            # ``modules/scheduler/__init__.py:_execute_system_integrity_generation``
            # path inside ``UnifiedTaskScheduler`` — which is never started by
            # ``runtime/api.py`` (per the explicit "all scheduled tasks run via
            # Celery" startup log line). The result was an orphan Task row that
            # cycled through scheduled -> queued -> "stuck in queue for 2h" ->
            # rescheduled forever, with ``last_run`` permanently NULL.
            #
            # Cleanup: remove any pre-existing orphan row so resets after this
            # change don't leave behind a stuck row from prior seed runs. The
            # actual integrity reports are produced by
            # ``modules.tasks.diagnostics_tasks.scheduled_comprehensive_audit``
            # which runs on its own Celery beat schedule and writes
            # PlatformIntegrityReport rows directly (verified live: report
            # id=2 came from this path).
            try:
                from modules.seed_system_integrity_task import remove_system_integrity_task

                cleanup_result = remove_system_integrity_task(db=self.db)
                results["system_integrity_task_cleanup"] = cleanup_result
                if cleanup_result.get("status") == "removed":
                    logger.info(
                        "INFO: Removed orphan system integrity task row (%s); "
                        "Celery beat scheduled_comprehensive_audit drives integrity reports now",
                        cleanup_result.get("task_id"),
                    )
                else:
                    logger.info("INFO: No orphan system integrity task row to clean up")
            except Exception as e:
                logger.warning(f"Orphan system integrity task cleanup failed: {e}")
                results["system_integrity_task_cleanup"] = {"error": str(e)}
                # Don't fail the entire seeding process for integrity task issues

            # 15.7. Seed stack diagnostics task (every 15 minutes for debugging)
            logger.info("Seeding stack diagnostics task...")
            try:
                from modules.seed_stack_diagnostics_task import (
                    seed_stack_diagnostics_task,
                    run_initial_diagnostic
                )
                diagnostics_result = seed_stack_diagnostics_task(db=self.db)
                results["stack_diagnostics_task"] = diagnostics_result

                if diagnostics_result.get("status") == "created":
                    logger.info(
                        f"SUCCESS: Stack diagnostics task created (task_id={diagnostics_result.get('task_id')}, "
                        f"schedule='*/15 * * * *' - every 15 minutes)"
                    )
                    # Run initial diagnostic immediately
                    initial_result = run_initial_diagnostic()
                    results["stack_diagnostics_initial"] = initial_result
                    if initial_result.get("status") == "success":
                        logger.info(
                            f"SUCCESS: Initial diagnostic collected: {initial_result.get('file')}"
                        )
                elif diagnostics_result.get("status") in ("exists", "skipped"):
                    logger.info("INFO: Stack diagnostics task already exists, skipped creation")
                else:
                    logger.warning(f"Stack diagnostics task seeding result: {diagnostics_result}")
            except Exception as e:
                logger.warning(f"Stack diagnostics task seeding failed: {e}")
                results["stack_diagnostics_task"] = {"error": str(e)}
                # Don't fail the entire seeding process for diagnostics task issues

            # 16. Seed sitewide notices (platform-wide announcements)
            logger.info("Seeding sitewide notices...")
            try:
                from modules.seed_complete_database import seed_sitewide_notices
                notices_result = seed_sitewide_notices(self.db)
                results["sitewide_notices"] = notices_result
                logger.info(
                    f"SUCCESS: Sitewide notices seeded - "
                    f"{notices_result.get('notices_created', 0)} created, "
                    f"{notices_result.get('notices_skipped', 0)} skipped"
                )
            except Exception as e:
                logger.warning(f"Sitewide notices seeding failed: {e}")
                results["sitewide_notices"] = {"error": str(e)}
                # Don't fail the entire seeding process for notice issues
            
            # 17. Schedule welcome posts for primary agents (runs shortly after seeding)
            # Agents will organically create their own welcome/introduction posts via autonomy moments.
            logger.info("Scheduling welcome posts for primary agents...")
            try:
                welcome_results = self._schedule_primary_agent_welcome_posts()
                results["welcome_posts"] = welcome_results
                if welcome_results.get("tasks_created", 0) > 0:
                    logger.info(
                        f"SUCCESS: Welcome post tasks scheduled - "
                        f"{welcome_results.get('tasks_created', 0)} tasks for primary agents"
                    )
                    # NOTE: Tasks are stored in DB. Celery Beat polls via check_and_execute_due_tasks.
                    logger.info("Welcome post tasks seeded. Celery Beat will execute them.")
                else:
                    logger.info("INFO: No welcome post tasks needed (agents may already have posts)")
            except Exception as e:
                logger.warning(f"Welcome post scheduling failed: {e}")
                results["welcome_posts"] = {"error": str(e)}
                # Don't fail the entire seeding process for welcome post issues

            # 17.1. Initialize social rooms with agent posts (tool-driven; empty rooms only).
            # Run for every ecosystem that requires persona proof in the active seed contract
            # (see imports/packages/platform/system/seed_contracts.yaml), not only The Lofts.
            logger.info("Scheduling social room initialization posts...")
            try:
                from modules.tasks.social_room_initialization import initialize_social_room_posts
                from modules.seeding.seed_contracts import get_active_seed_contract

                seed_contract = get_active_seed_contract(
                    config_dir=self.config_dir,
                    environment=self.environment,
                )
                persona_slugs: List[str] = []
                for eco_contract in seed_contract.ecosystem_contracts():
                    proof = eco_contract.proof or {}
                    if proof.get("requires_social_persona_messages"):
                        persona_slugs.append(eco_contract.slug)
                persona_slugs = sorted(set(persona_slugs))

                social_room_init_results: Dict[str, Any] = {}
                total_room_tasks = 0
                for eco_slug in persona_slugs:
                    social_room_init_results[eco_slug] = initialize_social_room_posts(
                        self.db, eco_slug, dry_run=False
                    )
                    total_room_tasks += social_room_init_results[eco_slug].get("tasks_created", 0) or 0

                results["social_room_init"] = social_room_init_results

                if total_room_tasks > 0:
                    logger.info(
                        "SUCCESS: Social room initialization scheduled - %s tasks across %s ecosystem(s): %s",
                        total_room_tasks,
                        len(persona_slugs),
                        ", ".join(persona_slugs) or "(none)",
                    )
                else:
                    logger.info(
                        "INFO: No social room initialization needed "
                        "(no contract slugs with requires_social_persona_messages, or rooms already have posts)"
                    )

            except Exception as e:
                logger.warning(f"Social room initialization failed: {e}")
                results["social_room_init"] = {"error": str(e)}
                # Don't fail the entire seeding process for social room issues

            # 17.2. Initialize public posts for social agents (populates /discover/feed)
            # Trigger agents from all platform ecosystems to create public posts,
            # ensuring the discover feed has content after seeding.
            logger.info("Scheduling public post initialization for social agents...")
            try:
                from modules.tasks.social_room_initialization import initialize_public_posts

                # Initialize for all platform ecosystems that have social agents configured
                platform_ecosystems = ["social", "brand", "admin"]
                all_results = {}
                total_tasks = 0

                for eco_slug in platform_ecosystems:
                    eco_result = initialize_public_posts(self.db, eco_slug, dry_run=False)
                    all_results[eco_slug] = eco_result
                    total_tasks += eco_result.get("tasks_created", 0)

                results["public_post_init"] = all_results

                if total_tasks > 0:
                    logger.info(
                        f"SUCCESS: Public post initialization scheduled - "
                        f"{total_tasks} tasks across {len(platform_ecosystems)} ecosystems"
                    )
                else:
                    logger.info("INFO: No public post initialization needed (agents may already have posts)")

            except Exception as e:
                logger.warning(f"Public post initialization failed: {e}")
                results["public_post_init"] = {"error": str(e)}
                # Don't fail the entire seeding process for public post issues

            # 17.5. Backfill memory extraction tracking for seeded conversations
            # Conversations created during seeding don't go through graph_executor, so their
            # tracking records need to be created/fixed to enable batch memory extraction.
            logger.info("Backfilling memory extraction tracking for seeded conversations...")
            try:
                from modules.tasks.memory_tasks import backfill_memory_extraction_tracking
                from modules.models import MemoryExtractionTracking, Message
                from sqlalchemy import func

                # First, fix existing tracking records with incorrect message counts
                tracking_records = self.db.query(
                    MemoryExtractionTracking,
                    func.count(Message.id).label('actual_count')
                ).outerjoin(
                    Message,
                    Message.conversation_id == MemoryExtractionTracking.conversation_id
                ).filter(
                    MemoryExtractionTracking.extraction_status == 'pending'
                ).group_by(MemoryExtractionTracking.id).all()

                fixed_count = 0
                for tracking, actual_count in tracking_records:
                    if tracking.messages_since_extraction != actual_count:
                        tracking.messages_since_extraction = actual_count
                        fixed_count += 1

                if fixed_count > 0:
                    self.db.commit()
                    logger.info(f"Fixed {fixed_count} tracking records with incorrect message counts")

                # Then, create tracking for conversations that don't have any
                backfill_result = backfill_memory_extraction_tracking(self.db)
                results["memory_extraction_tracking"] = {
                    "records_fixed": fixed_count,
                    "backfill_result": backfill_result
                }

                total_created = backfill_result.get("tracking_records_created", 0)
                logger.info(
                    f"SUCCESS: Memory extraction tracking backfilled - "
                    f"{fixed_count} records fixed, {total_created} new records created"
                )
            except Exception as e:
                logger.warning(f"Memory extraction tracking backfill failed: {e}")
                results["memory_extraction_tracking"] = {"error": str(e)}
                # Don't fail the entire seeding process for tracking issues

            # 17.6. Seed memories from ecosystem and agent YAML files
            logger.info("Seeding memories from YAML files...")
            try:
                memory_results = self._seed_memories()
                results["seed_memories"] = memory_results
                if memory_results.get("total_seeded", 0) > 0:
                    logger.info(
                        f"SUCCESS: Memories seeded - {memory_results.get('total_seeded', 0)} total "
                        f"({memory_results.get('ecosystem_memories', 0)} ecosystem, "
                        f"{memory_results.get('agent_memories', 0)} agent)"
                    )
                else:
                    logger.info("INFO: No seed memories found in YAML files")
            except Exception as e:
                logger.warning(f"Memory seeding failed: {e}")
                results["seed_memories"] = {"error": str(e)}
                # Don't fail the entire seeding process for memory seeding issues

            # NOTE: Branding generation and model sync are NOT done here.
            # They require API keys which are imported AFTER yaml_seeder completes.
            # seed_manager.py handles them in the correct order:
            #   1. yaml_seeder.seed_all() - creates ecosystems, users, agents
            #   2. import_api_keys_from_config() - imports credentials to DB
            #   3. generate_ecosystem_branding_images() - uses credentials
            #   4. seed_provider_models() - syncs models from providers

            # Ensure all ecosystems are active
            self._ensure_all_ecosystems_active()

            # 18. Seed ActivityPub actors for federation
            # Must come after ecosystems are activated so AP actors can be created
            logger.info("Seeding ActivityPub actors for federation...")
            try:
                ap_results = self._seed_activitypub_actors()
                results["activitypub_actors"] = ap_results
                if ap_results.get("agent_actors_created", 0) > 0 or ap_results.get("ecosystem_actors_created", 0) > 0:
                    logger.info(
                        f"SUCCESS: ActivityPub actors seeded - "
                        f"{ap_results.get('agent_actors_created', 0)} agent actors, "
                        f"{ap_results.get('ecosystem_actors_created', 0)} ecosystem actors"
                    )
                else:
                    logger.info("INFO: All ActivityPub actors already exist")
            except Exception as e:
                logger.warning(f"ActivityPub actor seeding failed: {e}")
                results["activitypub_actors"] = {"error": str(e)}
                # Don't fail the entire seeding process for AP actor issues

            # Seed completion guardrails: suppress transient post-seed degradation
            # while freshly seeded ecosystems warm up and build a cost baseline.
            logger.info("Setting post-seed degradation grace period...")
            try:
                from modules.services.threshold_monitor_service import (
                    DEGRADATION_GRACE_PERIOD_MINUTES,
                    COST_ANOMALY_WARMUP_MINUTES,
                    set_degradation_grace_period,
                )

                grace_set = set_degradation_grace_period(
                    self.db,
                    minutes=DEGRADATION_GRACE_PERIOD_MINUTES,
                    cost_anomaly_warmup_minutes=COST_ANOMALY_WARMUP_MINUTES,
                )
                results["degradation_grace_period"] = {
                    "status": "success" if grace_set else "failed",
                    "minutes": DEGRADATION_GRACE_PERIOD_MINUTES,
                    "cost_anomaly_warmup_minutes": COST_ANOMALY_WARMUP_MINUTES,
                }
            except Exception as e:
                logger.warning(f"Failed to set post-seed degradation grace period: {e}")
                results["degradation_grace_period"] = {"error": str(e)}

            # Local-models overlay: final re-apply across all ecosystems as a
            # belt-and-suspenders pass. Multiple seed steps write to
            # ecosystem.settings AFTER yaml_seeder's _seed_ecosystem_via_service
            # has already run apply_to_settings (yaml_provider_importer,
            # seed_provider_system, seed_complete_database, and any future
            # additions). Each of those can clobber `capability_models`,
            # `default_models`, or `default_providers` back to the YAML's
            # cloud defaults. Without this final pass, local-mode resets end
            # up with stale openrouter strings in some routing layers and
            # workers keep pinging the broken cloud account for memory
            # recall, embeddings, etc. No-op when local mode is off.
            try:
                if local_models_overlay.is_enabled():
                    from sqlalchemy.orm.attributes import flag_modified
                    touched = 0
                    for eco in self.db.query(Ecosystem).all():
                        new_settings = local_models_overlay.apply_to_settings(eco.settings)
                        if new_settings != (eco.settings or {}):
                            eco.settings = new_settings
                            flag_modified(eco, "settings")
                            touched += 1
                    if touched:
                        logger.info(
                            "Local models mode: final overlay re-apply touched %d ecosystem(s)",
                            touched,
                        )
                    # ecosystem_vector_providers is a SEPARATE table — it gets
                    # populated by seed_vector_db_providers BEFORE this final
                    # pass and reads admin's pre-overlay model_config.embedding,
                    # which still has openrouter baked in from YAML. Without
                    # clearing it, the admin ecosystem keeps hitting OpenRouter
                    # for embeddings even in local-only mode.
                    local_models_overlay.clear_vector_provider_embeddings(self.db)
                    # Agents whose explicit provider/model got (re)stamped to a
                    # cloud model by a later seed step (e.g. job-release deploy)
                    # would otherwise 401 in local mode — sweep them to the
                    # local cascade.
                    local_models_overlay.clear_agent_explicit_models(self.db)
            except Exception as e:
                logger.warning(f"Local-models final re-apply failed (non-fatal): {e}")

            # Creation gates: admin YAML seeds launch lockdown
            # (agent_management/ecosystem_management.creation_enabled=false).
            # Reset-profile toggles export ENABLE_*_CREATION env vars; apply
            # the operator's choice after every other seed step has finished.
            try:
                from modules.seeding import creation_gates_overlay

                touched = creation_gates_overlay.apply_post_seed(self.db)
                if touched:
                    results["creation_gates_overlay"] = {"ecosystems_updated": touched}
            except Exception as e:
                logger.warning(f"Creation gates overlay failed (non-fatal): {e}")

            # Install posture (solo/team/community): persist the declared-intent
            # marker on admin + apply posture registration/creation defaults.
            # Runs after creation-gates so posture can refine those flags. The
            # human-user PII skip for team/community is enforced earlier, at
            # _seed_users (those rows must not be written in the first place).
            try:
                from modules.seeding import install_posture_overlay

                touched = install_posture_overlay.apply_post_seed(self.db)
                if touched:
                    results["install_posture_overlay"] = {"ecosystems_updated": touched}
            except Exception as e:
                logger.warning(f"Install-posture overlay failed (non-fatal): {e}")

            # Print final summary with counts
            self._print_seeding_summary()

            logger.info("YAML seeding completed successfully!")

        except Exception as e:
            logger.error(f"CRITICAL ERROR during seeding: {e}")
            logger.error(f"Exception type: {type(e).__name__}")
            import traceback
            logger.error(f"Full traceback:\n{traceback.format_exc()}")
            results["errors"].append(str(e))
            self.db.rollback()  # Rollback any uncommitted work from failed steps
            logger.error("Exception caught, rolled back uncommitted work")
        
        finally:
            # CRITICAL: Commit any remaining work before session closes
            # Without this, __del__ calling close() will rollback everything!
            import sys
            print("=" * 80, file=sys.stderr)
            print("FINALLY BLOCK EXECUTING", file=sys.stderr)
            print("=" * 80, file=sys.stderr)
            sys.stderr.flush()
            try:
                self.db.commit()
                print("=" * 80, file=sys.stderr)
                print("FINALLY: Commit succeeded", file=sys.stderr)
                print("=" * 80, file=sys.stderr)
                sys.stderr.flush()
                logger.info("Final commit successful before session close")
            except Exception as e:
                print("=" * 80, file=sys.stderr)
                print(f"FINALLY: Commit FAILED: {e}", file=sys.stderr)
                print("=" * 80, file=sys.stderr)
                sys.stderr.flush()
                logger.error(f"Final commit failed: {e}")
                self.db.rollback()
        
        return results

    def _sync_provider_models(self) -> None:
        """Sync models from configured providers to populate ProviderModel table."""
        try:
            from modules.providers.model_metadata import sync_models_from_provider_api

            # List of providers to sync - OpenRouter is the primary multi-model provider
            providers_to_sync = ["openrouter"]

            print("\n" + "-" * 60)
            print("SYNCING PROVIDER MODELS")
            print("-" * 60)

            total_synced = 0
            for provider in providers_to_sync:
                try:
                    logger.info(f"Syncing models from {provider}...")
                    result = sync_models_from_provider_api(self.db, provider, ecosystem_id=1)

                    if result.get("success", False):
                        synced = result.get("synced_count", 0)
                        total_synced += synced
                        print(f"  {provider}: {synced} models synced")
                        logger.info(f"Synced {synced} models from {provider}")
                    else:
                        error = result.get("error", "Unknown error")
                        print(f"  {provider}: FAILED - {error}")
                        logger.warning(f"Failed to sync models from {provider}: {error}")

                except Exception as e:
                    print(f"  {provider}: ERROR - {e}")
                    logger.warning(f"Error syncing models from {provider}: {e}")

            print(f"\n  Total models synced: {total_synced}")
            print("-" * 60 + "\n")

        except ImportError as e:
            logger.warning(f"Could not import model sync module: {e}")
        except Exception as e:
            logger.warning(f"Could not sync provider models: {e}")

    def _print_seeding_summary(self) -> None:
        """Print a comprehensive summary of seeded data counts."""
        from modules.models import (
            Agent, Content, Conversation, Message, Task,
            ProviderModel, MCPServerInstance, MCPDiscoveredTool,
            LangGraphWorkflow, JobTemplate, JobInstall, SocialRoom,
            AgentMemory
        )

        try:
            # Query counts
            ecosystems = self.db.query(Ecosystem).count()
            users = self.db.query(User).count()
            agents = self.db.query(Agent).count()
            content = self.db.query(Content).count()
            conversations = self.db.query(Conversation).count()
            messages = self.db.query(Message).count()
            tasks = self.db.query(Task).count()
            memories = self.db.query(AgentMemory).count()
            provider_models = self.db.query(ProviderModel).filter(
                ProviderModel.is_available == True
            ).count()
            mcp_servers = self.db.query(MCPServerInstance).count()
            mcp_tools = self.db.query(MCPDiscoveredTool).count()
            workflows = self.db.query(LangGraphWorkflow).count()
            jobs = self.db.query(JobTemplate).count()
            job_installs = self.db.query(JobInstall).count()
            social_rooms = self.db.query(SocialRoom).count()

            # Print summary
            print("\n" + "=" * 60)
            print("SEEDING SUMMARY")
            print("=" * 60)
            print(f"  Ecosystems:      {ecosystems:>6}")
            print(f"  Users:           {users:>6}")
            print(f"  Agents:          {agents:>6}")
            print(f"  Content:         {content:>6}")
            print(f"  Conversations:   {conversations:>6}")
            print(f"  Messages:        {messages:>6}")
            print(f"  Memories:        {memories:>6}")
            print(f"  Tasks:           {tasks:>6}")
            print(f"  Provider Models: {provider_models:>6}")
            print(f"  MCP Servers:     {mcp_servers:>6}")
            print(f"  MCP Tools:       {mcp_tools:>6}")
            print(f"  Workflows:       {workflows:>6}")
            print(f"  Jobs:            {jobs:>6}")
            print(f"  Job Installs:    {job_installs:>6}")
            print(f"  Social Rooms:    {social_rooms:>6}")
            print("=" * 60 + "\n")

        except Exception as e:
            logger.warning(f"Could not print seeding summary: {e}")

    def _seed_system_tools(self, tools_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """No-op: System tools migrated to MCP servers."""
        logger.info("Skipping system tool seeding (MCP migration complete)")
        return []
    
    def _deep_merge_dicts(self, base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
        """
        Deep merge two dictionaries. Override values take precedence.

        Used for ecosystem inheritance to merge parent settings with child overrides.
        """
        result = base.copy()
        for key, value in override.items():
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = self._deep_merge_dicts(result[key], value)
            else:
                result[key] = value
        return result

    def _resolve_inherited_settings(
        self,
        ecosystem_data: Dict[str, Any],
        all_ecosystems_data: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Resolve ecosystem settings with inheritance from parent ecosystem.

        Supports the `inherits_from` key in ecosystem YAML to inherit settings
        from another ecosystem (defaults to 'admin' if not specified).

        Inheritance applies to:
        - settings (deep merged)
        - model_config (deep merged)
        - voice_config (deep merged)
        - session_config (deep merged)
        - chunk_settings (deep merged)
        - system_prompt (inherited if not specified)
        - ecosystem_prompt (inherited if not specified)

        Args:
            ecosystem_data: The ecosystem YAML data
            all_ecosystems_data: All ecosystem YAML data for parent lookup

        Returns:
            Ecosystem data with inherited settings merged
        """
        inherits_from = ecosystem_data.get("inherits_from")

        # If no explicit inheritance and this is admin, return as-is (admin is the root)
        if ecosystem_data.get("slug") == "admin":
            return ecosystem_data

        # Default inheritance from admin if not specified
        if inherits_from is None:
            inherits_from = "admin"

        # Find parent ecosystem data
        parent_data = next(
            (eco for eco in all_ecosystems_data if eco.get("slug") == inherits_from),
            None
        )

        if not parent_data:
            logger.warning(
                f"Ecosystem '{ecosystem_data.get('slug')}' inherits from '{inherits_from}' "
                f"but parent not found in YAML data. Skipping inheritance."
            )
            return ecosystem_data

        logger.info(
            f"Ecosystem '{ecosystem_data.get('slug')}' inheriting from '{inherits_from}'"
        )

        # Create a copy to avoid mutating original
        merged = ecosystem_data.copy()

        # Deep merge settings (tenants may opt out — admin defaults can overwrite tone/comms)
        parent_settings = parent_data.get("settings", {})
        child_settings = ecosystem_data.get("settings", {})
        settings_inherit_mode = str(ecosystem_data.get("settings_inherit_mode") or "").strip().lower()
        if settings_inherit_mode in {"none", "off", "false", "tenant_only"}:
            merged["settings"] = dict(child_settings) if isinstance(child_settings, dict) else {}
            logger.debug("  settings_inherit_mode=%s: using tenant settings only", settings_inherit_mode)
        elif parent_settings or child_settings:
            merged["settings"] = self._deep_merge_dicts(parent_settings, child_settings)
            logger.debug(f"  Merged settings: {list(merged['settings'].keys())}")

        # Deep merge model_config
        parent_model_config = parent_data.get("model_config", {})
        child_model_config = ecosystem_data.get("model_config", {})
        if parent_model_config and not child_model_config:
            merged["model_config"] = parent_model_config
            logger.debug(f"  Inherited model_config: {list(parent_model_config.keys())}")
        elif parent_model_config and child_model_config:
            merged["model_config"] = self._deep_merge_dicts(parent_model_config, child_model_config)
            logger.debug(f"  Merged model_config: {list(merged['model_config'].keys())}")

        # Deep merge voice_config
        parent_voice = parent_data.get("voice_config", {})
        child_voice = ecosystem_data.get("voice_config", {})
        if parent_voice and not child_voice:
            merged["voice_config"] = parent_voice
        elif parent_voice and child_voice:
            merged["voice_config"] = self._deep_merge_dicts(parent_voice, child_voice)

        # Deep merge session_config (session lifecycle settings)
        parent_session = parent_data.get("session_config", {})
        child_session = ecosystem_data.get("session_config", {})
        if parent_session and not child_session:
            merged["session_config"] = parent_session
        elif parent_session and child_session:
            merged["session_config"] = self._deep_merge_dicts(parent_session, child_session)

        # Deep merge chunk_settings
        parent_chunk = parent_data.get("chunk_settings", {})
        child_chunk = ecosystem_data.get("chunk_settings", {})
        if parent_chunk and not child_chunk:
            merged["chunk_settings"] = parent_chunk
        elif parent_chunk and child_chunk:
            merged["chunk_settings"] = self._deep_merge_dicts(parent_chunk, child_chunk)

        # Inherit prompts if not specified
        if not ecosystem_data.get("system_prompt") and parent_data.get("system_prompt"):
            merged["system_prompt"] = parent_data["system_prompt"]
            logger.debug("  Inherited system_prompt from parent")

        # Note: ecosystem_prompt should typically be unique per ecosystem,
        # so we don't inherit it by default unless explicitly requested

        # Inherit default tools if not specified
        if not ecosystem_data.get("default_tools") and parent_data.get("default_tools"):
            merged["default_tools"] = parent_data["default_tools"]
            logger.debug("  Inherited default_tools from parent")

        if not ecosystem_data.get("system_agent_default_tools") and parent_data.get("system_agent_default_tools"):
            merged["system_agent_default_tools"] = parent_data["system_agent_default_tools"]
            logger.debug("  Inherited system_agent_default_tools from parent")

        # Inherit default jobs if not specified
        if not ecosystem_data.get("default_jobs") and parent_data.get("default_jobs"):
            merged["default_jobs"] = parent_data["default_jobs"]
            logger.debug("  Inherited default_jobs from parent")

        if not ecosystem_data.get("system_agent_default_jobs") and parent_data.get("system_agent_default_jobs"):
            merged["system_agent_default_jobs"] = parent_data["system_agent_default_jobs"]
            logger.debug("  Inherited system_agent_default_jobs from parent")

        return merged

    def _apply_environment_overlay(
        self,
        ecosystem_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Apply environment-specific overlay to ecosystem data.

        Overlays are stored in imports/packages/environments/{env}/ecosystems/{slug}.yaml
        and are merged with the base ecosystem data for environment-specific configuration.

        Currently supports merging:
        - access_policy (deep merge)

        Args:
            ecosystem_data: The ecosystem data after inheritance resolution

        Returns:
            Ecosystem data with environment overlay applied
        """
        import os
        from pathlib import Path
        import yaml

        # Determine current environment
        env = os.environ.get("LABORFORGE_ENV", "dev").lower()

        # Map environment to directory name
        env_dirs = {
            "prod": "production",
            "production": "production",
            "dev": "development",
            "development": "development",
            "local": "local",
        }

        env_dir = env_dirs.get(env)
        if not env_dir:
            return ecosystem_data

        # Build overlay path
        slug = ecosystem_data.get("slug")
        if not slug:
            return ecosystem_data

        # Try to find the overlay file
        overlay_paths = [
            Path("imports/packages/environments") / env_dir / "ecosystems" / f"{slug}.yaml",
            Path(__file__).parent.parent / "imports" / "packages" / "environments" / env_dir / "ecosystems" / f"{slug}.yaml",
        ]

        overlay_path = None
        for path in overlay_paths:
            if path.exists():
                overlay_path = path
                break

        if not overlay_path:
            return ecosystem_data

        try:
            with open(overlay_path, "r") as f:
                overlay = yaml.safe_load(f) or {}

            # Verify slug matches
            if overlay.get("slug") != slug:
                logger.warning(
                    f"Overlay slug mismatch: expected '{slug}', got '{overlay.get('slug')}'. Skipping overlay."
                )
                return ecosystem_data

            logger.info(f"Applying environment overlay for ecosystem '{slug}' from {overlay_path}")

            # Deep merge access_policy
            if "access_policy" in overlay:
                base_policy = ecosystem_data.get("access_policy", {})
                overlay_policy = overlay["access_policy"]
                ecosystem_data["access_policy"] = self._deep_merge_dicts(base_policy, overlay_policy)
                logger.debug(f"  Merged access_policy: {overlay_policy}")

            return ecosystem_data

        except Exception as e:
            logger.warning(f"Failed to apply environment overlay for '{slug}': {e}")
            return ecosystem_data

    def _seed_ecosystems(self, ecosystems_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Seed ecosystems from YAML data in the correct order.

        Admin must always be first for cascading configuration inheritance.
        Other ecosystems follow in their provided order (typically from manifest).
        """
        results = []

        # Separate admin from other ecosystems - admin MUST be first
        admin_ecosystem = None
        other_ecosystems = []

        for ecosystem_data in ecosystems_data:
            if ecosystem_data["slug"] == "admin":
                admin_ecosystem = ecosystem_data
            else:
                other_ecosystems.append(ecosystem_data)

        # Build sorted list: admin first, then others in provided order
        sorted_ecosystems = []
        if admin_ecosystem:
            sorted_ecosystems.append(admin_ecosystem)
            logger.info(f"Admin ecosystem will seed first: {admin_ecosystem['name']}")
        else:
            logger.warning("Admin ecosystem not found - other ecosystems may have incomplete config inheritance")

        for ecosystem_data in other_ecosystems:
            sorted_ecosystems.append(ecosystem_data)
            logger.info(f"Added ecosystem to seeding order: {ecosystem_data['name']} (slug: {ecosystem_data['slug']})")

        logger.info(f"Seeding {len(sorted_ecosystems)} ecosystems in order: {[eco['slug'] for eco in sorted_ecosystems]}")

        # Service-based seeding via EcosystemService
        for ecosystem_data in sorted_ecosystems:
            try:
                result = self._seed_ecosystem_via_service(ecosystem_data, sorted_ecosystems)
                results.append(result)
            except Exception as e:
                logger.error(f"Error seeding ecosystem {ecosystem_data.get('name', 'unknown')}: {e}")
                results.append({"error": str(e)})
                self.db.rollback()

        return results

    def _run_async_seed(self, coro):
        """
        Run an async coroutine from a sync seeding context.

        Seeding runs via CLI/reset scripts (non-async). If invoked under an active event loop,
        fail fast to avoid deadlocks.
        """
        try:
            asyncio.get_running_loop()
            raise RuntimeError("Cannot run async seed helper inside an active event loop")
        except RuntimeError as e:
            if "no running event loop" in str(e).lower():
                return asyncio.run(coro)
            raise

    def _seed_users(self, users_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Seed users from YAML data."""
        results = []
        superusers_only = os.getenv("LABORFORGE_SEED_USERS_SUPERUSERS_ONLY", "0").strip().lower() in ("1", "true", "yes")
        # Install posture: team/community installs do NOT seed the maintainer's
        # own people. Only the admin ecosystem's PII-free placeholder superuser
        # is kept; every real human (with PII) in other ecosystems is skipped so
        # a clone doesn't ship someone else's accounts. Gated on ecosystem_name
        # (the importer stamps it) rather than PII-detection — deterministic.
        # The membership-verification gate in run_seed applies the same rule.
        from modules.seeding.install_posture_overlay import get_install_posture, install_posture_seeds_humans
        _seed_humans = install_posture_seeds_humans(get_install_posture())
        overwrite_profile_fields = os.getenv("LABORFORGE_SEED_USERS_OVERWRITE_PROFILE_FIELDS", "0").strip().lower() in ("1", "true", "yes")
        default_privacy_settings = {
            "profile_public": False,
            "show_avatar": True,
            "show_bio": True,
            "show_location": True,
            "show_website": True,
            "show_social": True,
            "show_memberships": True,
            "show_online_status": False,
            "activity_visible": False,
            "data_analytics": True,
        }

        def _role_rank(role: str) -> int:
            r = (role or "").strip().lower()
            # Highest wins when merging memberships.
            if r == "owner":
                return 3
            if r == "admin":
                return 2
            return 1

        def _unique_username(base: str, user_id: int) -> str:
            base = (base or "user").strip() or "user"
            cand = f"{base}_legacy_{user_id}"
            # Ensure it doesn't collide (extremely unlikely, but be safe).
            suffix = 1
            while (
                self.db.query(User)
                .filter(sa.func.lower(sa.func.trim(User.username)) == cand.lower())
                .first()
                is not None
            ):
                suffix += 1
                cand = f"{base}_legacy_{user_id}_{suffix}"
            return cand

        def _resolve_primary_contact_agent(spec: Any) -> Optional[int]:
            """
            Resolve a `primary_contact_agent: { ecosystem_slug, agent_slug }`
            yaml block to an Agent.id, or None if unresolvable.

            Used to seed `User.primary_contact_agent_id` declaratively from
            users.yaml so that visitor-facing profiles route to the right
            agent (e.g., Buddy in the `eric` ecosystem) without depending on
            the legacy auto-fallback in `seed_complete_database`.
            """
            if not isinstance(spec, dict):
                return None
            eco_slug = str(spec.get("ecosystem_slug") or "").strip()
            agent_slug = str(spec.get("agent_slug") or "").strip()
            if not eco_slug or not agent_slug:
                return None
            eco = (
                self.db.query(Ecosystem)
                .filter(sa.func.lower(sa.func.trim(Ecosystem.slug)) == eco_slug.lower())
                .first()
            )
            if eco is None:
                logger.warning(
                    "users.yaml: primary_contact_agent ecosystem '%s' not found "
                    "(skipping assignment for spec=%s)",
                    eco_slug, spec,
                )
                return None
            agent = (
                self.db.query(Agent)
                .filter(
                    Agent.ecosystem_id == eco.id,
                    sa.func.lower(sa.func.trim(Agent.slug)) == agent_slug.lower(),
                )
                .first()
            )
            if agent is None:
                logger.warning(
                    "users.yaml: primary_contact_agent agent '%s' not found in "
                    "ecosystem '%s' (skipping assignment)",
                    agent_slug, eco_slug,
                )
                return None
            return agent.id
        
        for user_data in users_data:
            try:
                if superusers_only and not bool(user_data.get("is_superuser")):
                    # Intentionally skip non-superusers in this seed mode.
                    results.append({
                        "status": "skipped_non_superuser",
                        "email": str(user_data.get("email") or "").strip(),
                        "username": str(user_data.get("username") or "").strip(),
                        "ecosystem": str(user_data.get("ecosystem_name") or "").strip(),
                    })
                    continue

                if not _seed_humans and str(user_data.get("ecosystem_name") or "").strip().lower() != "admin":
                    # team/community posture: keep only the admin placeholder
                    # superuser; skip real humans (with PII) from every other
                    # ecosystem so a clone ships no one else's accounts.
                    results.append({
                        "status": "skipped_by_posture",
                        "email": str(user_data.get("email") or "").strip(),
                        "username": str(user_data.get("username") or "").strip(),
                        "ecosystem": str(user_data.get("ecosystem_name") or "").strip(),
                    })
                    continue

                ecosystem_slug = user_data.get("ecosystem_name")
                if not ecosystem_slug:
                    raise ValueError("User seeding requires 'ecosystem_name' (ecosystem slug) for membership creation")

                # Check if user already exists.
                #
                # IMPORTANT:
                # - Historically we keyed seeded users by `username`, which made changing a seeded email
                #   non-functional (re-seed would not update the DB email).
                # - Auth/SSO is email-based, so we prefer matching by email first when present.
                email = str(user_data.get("email") or "").strip()
                username = str(user_data.get("username") or "").strip()

                # Two different identifiers can refer to the same seeded identity:
                # - Email (SSO match-by-email)
                # - Username (legacy seeded user 1 often had stable username but a changed email over time)
                #
                # When a remote environment has BOTH (email match exists, username match exists) but they are
                # different rows, we must reconcile ("merge") privileges + memberships onto the canonical email row.
                #
                # Otherwise: reset+seed will keep leaving a stale superuser row behind and SSO will land on the
                # email row without superuser/memberships (exactly the failure you reported).
                existing_user = None
                if email:
                    # Case-insensitive match (defensive trim in case legacy data has whitespace)
                    existing_user = (
                        self.db.query(User)
                        .filter(sa.func.lower(sa.func.trim(User.email)) == email.lower())
                        .first()
                    )
                username_match = None
                if username:
                    username_match = (
                        self.db.query(User)
                        .filter(sa.func.lower(sa.func.trim(User.username)) == username.lower())
                        .first()
                    )

                # Split-brain reconciliation: email match and username match exist but are different rows.
                if existing_user is not None and username_match is not None and existing_user.id != username_match.id:
                    canonical = existing_user  # email is canonical for SSO
                    legacy = username_match
                    try:
                        logger.warning(
                            "Seed user reconciliation: email=%s username=%s canonical_user_id=%s legacy_user_id=%s legacy_email=%s canonical_email=%s",
                            email,
                            username,
                            canonical.id,
                            legacy.id,
                            getattr(legacy, "email", None),
                            getattr(canonical, "email", None),
                        )
                    except Exception:
                        pass

                    # Move the seeded username onto the canonical row (free it by renaming the legacy row).
                    if username and (canonical.username or "").strip() != username:
                        try:
                            legacy_new_username = _unique_username(legacy.username, legacy.id)
                            legacy.username = legacy_new_username
                            canonical.username = username
                        except Exception:
                            # If username swap fails for any reason, don't brick seeding; continue with privileges/memberships.
                            pass

                    # Merge superuser + active flags (non-destructive).
                    if bool(getattr(legacy, "is_superuser", False)) and not bool(getattr(canonical, "is_superuser", False)):
                        canonical.is_superuser = True
                    if user_data.get("is_superuser") and not bool(getattr(canonical, "is_superuser", False)):
                        canonical.is_superuser = True
                    if user_data.get("is_active") is True and not bool(getattr(canonical, "is_active", True)):
                        canonical.is_active = True

                    # Migrate memberships from legacy -> canonical (upgrade role if needed).
                    try:
                        legacy_memberships = (
                            self.db.query(UserEcosystemMembership)
                            .filter(UserEcosystemMembership.user_id == legacy.id)
                            .all()
                        )
                        for m in legacy_memberships:
                            existing_m = (
                                self.db.query(UserEcosystemMembership)
                                .filter_by(user_id=canonical.id, ecosystem_id=m.ecosystem_id)
                                .first()
                            )
                            if existing_m:
                                if _role_rank(m.role) > _role_rank(existing_m.role):
                                    existing_m.role = m.role
                                # Drop the legacy membership row to avoid duplicates.
                                self.db.delete(m)
                            else:
                                m.user_id = canonical.id
                    except Exception:
                        # Best-effort; continue.
                        pass

                    # Demote legacy user (it was the old seeded identity).
                    try:
                        legacy.is_superuser = False
                    except Exception:
                        pass

                    self.db.commit()
                    existing_user = canonical

                # If no email match, fall back to username match.
                if existing_user is None and username_match is not None:
                    existing_user = username_match
                if existing_user:
                    # Ensure membership exists (seed files are ecosystem-scoped).
                    ecosystem = self.db.query(Ecosystem).filter_by(slug=ecosystem_slug).first()
                    if not ecosystem:
                        raise ValueError(f"Ecosystem '{ecosystem_slug}' not found for existing user {existing_user.username}")

                    # If the YAML email has changed and is not already taken, update it.
                    # This keeps seeded identities consistent for email-based auth + SSO.
                    if email and (existing_user.email or "").strip().lower() != email.lower():
                        clash = (
                            self.db.query(User)
                            .filter(sa.func.lower(sa.func.trim(User.email)) == email.lower(), User.id != existing_user.id)
                            .first()
                        )
                        if clash is None:
                            existing_user.email = email
                            self.db.commit()
                        else:
                            # Email is already in use by another row. This is the split-brain failure mode:
                            # - `existing_user` was found by legacy username
                            # - `clash` holds the canonical SSO email
                            # Reconcile by merging privileges + memberships onto the email holder (canonical).
                            try:
                                canonical = clash
                                legacy = existing_user

                                logger.warning(
                                    "Seed user email clash reconciliation: username=%s legacy_user_id=%s legacy_email=%s canonical_user_id=%s canonical_email=%s",
                                    username,
                                    getattr(legacy, "id", None),
                                    getattr(legacy, "email", None),
                                    getattr(canonical, "id", None),
                                    getattr(canonical, "email", None),
                                )

                                # Preserve the YAML username on the canonical row when possible.
                                if username and (canonical.username or "").strip() != username:
                                    try:
                                        legacy_new_username = _unique_username(legacy.username, legacy.id)
                                        legacy.username = legacy_new_username
                                        canonical.username = username
                                    except Exception:
                                        pass

                                # Upgrade canonical privileges (never downgrade).
                                if bool(getattr(legacy, "is_superuser", False)) and not bool(getattr(canonical, "is_superuser", False)):
                                    canonical.is_superuser = True
                                if user_data.get("is_superuser") and not bool(getattr(canonical, "is_superuser", False)):
                                    canonical.is_superuser = True
                                if user_data.get("is_active") is True and not bool(getattr(canonical, "is_active", True)):
                                    canonical.is_active = True

                                # Migrate memberships from legacy -> canonical (upgrade role if needed).
                                try:
                                    legacy_memberships = (
                                        self.db.query(UserEcosystemMembership)
                                        .filter(UserEcosystemMembership.user_id == legacy.id)
                                        .all()
                                    )
                                    for m in legacy_memberships:
                                        existing_m = (
                                            self.db.query(UserEcosystemMembership)
                                            .filter_by(user_id=canonical.id, ecosystem_id=m.ecosystem_id)
                                            .first()
                                        )
                                        if existing_m:
                                            if _role_rank(m.role) > _role_rank(existing_m.role):
                                                existing_m.role = m.role
                                            self.db.delete(m)
                                        else:
                                            m.user_id = canonical.id
                                except Exception:
                                    pass

                                # Demote legacy row to avoid future confusion.
                                try:
                                    legacy.is_superuser = False
                                except Exception:
                                    pass

                                self.db.commit()
                                existing_user = canonical
                            except Exception:
                                logger.exception(
                                    "Seed user email clash reconciliation failed: username=%s old_email=%s desired_email=%s existing_user_id=%s clash_user_id=%s",
                                    username,
                                    getattr(existing_user, "email", None),
                                    email,
                                    getattr(existing_user, "id", None),
                                    getattr(clash, "id", None),
                                )
                                logger.warning(
                                    "Seed user email update skipped (email already in use): username=%s old_email=%s new_email=%s existing_user_id=%s clash_user_id=%s",
                                    existing_user.username,
                                    existing_user.email,
                                    email,
                                    existing_user.id,
                                    clash.id,
                                )

                    membership = self.db.query(UserEcosystemMembership).filter_by(
                        user_id=existing_user.id,
                        ecosystem_id=ecosystem.id,
                    ).first()
                    membership_role = self._resolve_membership_role(
                        ecosystem_id=ecosystem.id,
                        membership_role_slug=user_data.get("membership_role_slug"),
                    )
                    desired_role = (
                        membership_role.access_tier
                        if membership_role is not None
                        else user_data.get("role", "member")
                    )
                    if not membership:
                        membership = UserEcosystemMembership(
                            user_id=existing_user.id,
                            ecosystem_id=ecosystem.id,
                            role=desired_role,
                            membership_role_id=membership_role.id if membership_role is not None else None,
                        )
                        self.db.add(membership)
                        self.db.commit()
                        results.append({
                            "status": "exists_added_membership",
                            "email": existing_user.email,
                            "username": existing_user.username,
                            "ecosystem": ecosystem_slug,
                            "role": desired_role,
                            "user_id": existing_user.id,
                        })
                    else:
                        # Ensure role is at least what's defined in seed (idempotent upgrades).
                        if membership_role is not None:
                            membership.membership_role_id = membership_role.id
                            membership.role = membership_role.access_tier
                            self.db.commit()
                        elif desired_role and _role_rank(str(desired_role)) > _role_rank(str(membership.role)):
                            membership.role = desired_role
                            self.db.commit()
                        results.append({
                            "status": "exists",
                            "email": existing_user.email,
                            "username": existing_user.username,
                            "ecosystem": ecosystem_slug,
                            "role": membership.role,
                            "user_id": existing_user.id,
                        })
                    # Optional non-destructive promotions
                    if user_data.get("is_superuser") and not existing_user.is_superuser:
                        existing_user.is_superuser = True
                        self.db.commit()
                    if user_data.get("is_active") is True and not existing_user.is_active:
                        existing_user.is_active = True
                        self.db.commit()

                    # Update username if different and not already taken
                    if username and existing_user.username != username:
                        clash = (
                            self.db.query(User)
                            .filter(sa.func.lower(sa.func.trim(User.username)) == username.lower(), User.id != existing_user.id)
                            .first()
                        )
                        if clash is None:
                            existing_user.username = username
                            self.db.commit()
                            logger.info(f"Updated username for user {existing_user.email}: {username}")

                    # Update first/last name if provided and currently empty
                    if user_data.get("first_name") and (overwrite_profile_fields or not existing_user.first_name):
                        existing_user.first_name = user_data.get("first_name")
                        self.db.commit()
                    if user_data.get("last_name") and (overwrite_profile_fields or not existing_user.last_name):
                        existing_user.last_name = user_data.get("last_name")
                        self.db.commit()

                    # Update extended profile fields (only if provided in YAML and currently empty)
                    profile_updated = False
                    if user_data.get("bio") and (overwrite_profile_fields or not existing_user.bio):
                        existing_user.bio = user_data.get("bio")
                        profile_updated = True
                    if user_data.get("timezone") and (overwrite_profile_fields or not existing_user.timezone):
                        existing_user.timezone = user_data.get("timezone")
                        profile_updated = True
                    if user_data.get("location") and (overwrite_profile_fields or not existing_user.location):
                        existing_user.location = user_data.get("location")
                        profile_updated = True
                    if user_data.get("website_url") and (overwrite_profile_fields or not existing_user.website_url):
                        existing_user.website_url = user_data.get("website_url")
                        profile_updated = True
                    if user_data.get("social_links") and (overwrite_profile_fields or not existing_user.social_links):
                        existing_user.social_links = user_data.get("social_links")
                        profile_updated = True
                    if user_data.get("avatar_url") and (overwrite_profile_fields or not existing_user.avatar_url):
                        existing_user.avatar_url = user_data.get("avatar_url")
                        profile_updated = True
                    # Package-local avatar file (avatar_file: "users/foo.png" or
                    # similar relative path under the ecosystem package). Resolved
                    # via the same helper agents use; uploaded via the generic
                    # image-upload pipeline; sets avatar_url on the user. No-op
                    # if the file can't be resolved or uploaded (logged).
                    avatar_file_ref = user_data.get("avatar_file")
                    if (
                        isinstance(avatar_file_ref, str)
                        and avatar_file_ref.strip()
                        and (overwrite_profile_fields or not existing_user.avatar_url)
                    ):
                        avatar_path = self._resolve_import_asset_path(
                            avatar_file_ref,
                            source_path=user_data.get("_source_path"),
                            source_file=user_data.get("_source_file"),
                        )
                        if avatar_path is not None:
                            uploaded_url = self._upload_seeded_image_from_file(
                                file_path=avatar_path,
                                ecosystem_id=ecosystem.id,
                                entity_type="user",
                                entity_id=existing_user.id,
                                entity_label=existing_user.username or existing_user.email,
                                image_type="avatar",
                            )
                            if uploaded_url:
                                existing_user.avatar_url = uploaded_url
                                profile_updated = True
                        else:
                            logger.warning(
                                "users.yaml: avatar_file '%s' for user %s not found in package; skipping",
                                avatar_file_ref, existing_user.username or existing_user.email,
                            )
                    # Privacy settings: always merge yaml-supplied keys over
                    # whatever exists. Other profile fields (bio/website/etc.)
                    # are gated on emptiness because users can edit them in the
                    # UI; privacy_settings are different — the user record is
                    # often created by an earlier path (initial migration,
                    # auth flow, etc.) with default privacy_settings populated,
                    # and the yaml is the only declarative source for things
                    # like `profile_public: true`. The merge below preserves
                    # any keys NOT in the yaml, so user UI edits to non-yaml
                    # keys survive resets.
                    if user_data.get("privacy_settings"):
                        incoming_privacy = user_data.get("privacy_settings")
                        if isinstance(incoming_privacy, dict):
                            existing_privacy = existing_user.privacy_settings if isinstance(existing_user.privacy_settings, dict) else {}
                            merged_privacy = default_privacy_settings.copy()
                            merged_privacy.update(existing_privacy)
                            merged_privacy.update(incoming_privacy)
                            if merged_privacy != existing_privacy:
                                existing_user.privacy_settings = merged_privacy
                                profile_updated = True
                    # Primary contact agent (declarative routing for the
                    # visitor-facing profile). Only set when the yaml declares
                    # one and either the user has nothing set yet or the
                    # operator opted in via LABORFORGE_SEED_USERS_OVERWRITE_PROFILE_FIELDS.
                    if user_data.get("primary_contact_agent") and (
                        overwrite_profile_fields or not existing_user.primary_contact_agent_id
                    ):
                        resolved_id = _resolve_primary_contact_agent(
                            user_data.get("primary_contact_agent")
                        )
                        if resolved_id is not None and existing_user.primary_contact_agent_id != resolved_id:
                            existing_user.primary_contact_agent_id = resolved_id
                            profile_updated = True
                    # Polymorphic dynamic links (entity_links). Idempotent —
                    # one row per (subject_type, subject_id, platform_slug)
                    # for known platforms; multiple custom links allowed.
                    if user_data.get("links"):
                        self._seed_entity_links(
                            subject_type="user",
                            subject_id=existing_user.id,
                            links_data=user_data.get("links"),
                            replace_existing=overwrite_profile_fields,
                        )
                    # Federation settings can be updated
                    if "ap_federation_enabled" in user_data:
                        existing_user.ap_federation_enabled = user_data.get("ap_federation_enabled", True)
                        profile_updated = True
                    if "ap_discoverable" in user_data:
                        existing_user.ap_discoverable = user_data.get("ap_discoverable", True)
                        profile_updated = True
                    if "ap_indexable" in user_data:
                        existing_user.ap_indexable = user_data.get("ap_indexable", False)
                        profile_updated = True
                    # Verification badge (only upgrade, never downgrade)
                    if user_data.get("is_verified") and not existing_user.is_verified:
                        existing_user.is_verified = True
                        profile_updated = True
                    if profile_updated:
                        self.db.commit()
                    continue
                
                # Handle password - ALWAYS hash passwords for security
                # Note: The YAML field is called "hashed_password" but it actually contains plain text passwords
                # We hash them here before storing in the database
                # Use bcrypt directly instead of passlib to avoid compatibility issues with bcrypt 4.x
                import bcrypt
                
                plain_password = user_data.get("hashed_password")
                hashed_password = None

                # Support env-var placeholder strings like "${INITIAL_ADMIN_PASSWORD}".
                if isinstance(plain_password, str) and plain_password.startswith("${") and plain_password.endswith("}"):
                    env_key = plain_password[2:-1]
                    plain_password = os.getenv(env_key)

                if plain_password is not None and str(plain_password).strip() != "":
                    plain_password = str(plain_password)
                    # bcrypt 4.x requires password to be bytes, not str
                    password_bytes = plain_password.encode('utf-8')
                    # Generate salt and hash
                    salt = bcrypt.gensalt()
                    hashed_password = bcrypt.hashpw(password_bytes, salt).decode('utf-8')
                
                # Create user with extended profile fields
                user = User(
                    username=username,
                    email=email,
                    first_name=user_data.get("first_name"),
                    last_name=user_data.get("last_name"),
                    hashed_password=hashed_password,
                    is_active=user_data.get("is_active", True),
                    is_superuser=user_data.get("is_superuser", False),
                    # Extended profile fields
                    bio=user_data.get("bio"),
                    timezone=user_data.get("timezone"),
                    location=user_data.get("location"),
                    website_url=user_data.get("website_url"),
                    social_links=user_data.get("social_links"),
                    avatar_url=user_data.get("avatar_url"),
                    privacy_settings=(
                        {**default_privacy_settings, **user_data.get("privacy_settings", {})}
                        if isinstance(user_data.get("privacy_settings"), dict)
                        else default_privacy_settings.copy()
                    ),
                    # Federation settings
                    ap_federation_enabled=user_data.get("ap_federation_enabled", True),
                    ap_discoverable=user_data.get("ap_discoverable", True),
                    ap_indexable=user_data.get("ap_indexable", False),
                    # Verification status (for pre-verified seeded users)
                    is_verified=user_data.get("is_verified", False),
                    # Primary contact agent — declarative routing for the
                    # visitor-facing profile. Resolved from a
                    # `primary_contact_agent: { ecosystem_slug, agent_slug }`
                    # block in users.yaml. None when not declared (operator
                    # accounts deliberately leave this empty).
                    primary_contact_agent_id=_resolve_primary_contact_agent(
                        user_data.get("primary_contact_agent")
                    ),
                )

                self.db.add(user)
                self.db.flush()  # Flush to get ID without committing
                self.db.refresh(user)
                self.db.commit()  # Commit after refresh
                
                # Create ecosystem membership
                ecosystem = self.db.query(Ecosystem).filter_by(slug=ecosystem_slug).first()
                if ecosystem:
                    membership_role = self._resolve_membership_role(
                        ecosystem_id=ecosystem.id,
                        membership_role_slug=user_data.get("membership_role_slug"),
                    )
                    membership = UserEcosystemMembership(
                        user_id=user.id,
                        ecosystem_id=ecosystem.id,
                        role=membership_role.access_tier if membership_role is not None else user_data.get("role", "member"),
                        membership_role_id=membership_role.id if membership_role is not None else None,
                    )
                    self.db.add(membership)
                    self.db.commit()

                    # Package-local avatar file (avatar_file: relative path under
                    # the ecosystem package). Done AFTER the membership commit
                    # because the upload happens against ecosystem_id and needs
                    # the user already persisted with an id.
                    avatar_file_ref = user_data.get("avatar_file")
                    if isinstance(avatar_file_ref, str) and avatar_file_ref.strip() and not user.avatar_url:
                        avatar_path = self._resolve_import_asset_path(
                            avatar_file_ref,
                            source_path=user_data.get("_source_path"),
                            source_file=user_data.get("_source_file"),
                        )
                        if avatar_path is not None:
                            uploaded_url = self._upload_seeded_image_from_file(
                                file_path=avatar_path,
                                ecosystem_id=ecosystem.id,
                                entity_type="user",
                                entity_id=user.id,
                                entity_label=user.username or user.email,
                                image_type="avatar",
                            )
                            if uploaded_url:
                                user.avatar_url = uploaded_url
                                self.db.commit()
                        else:
                            logger.warning(
                                "users.yaml: avatar_file '%s' for new user %s not found in package; skipping",
                                avatar_file_ref, user.username or user.email,
                            )

                    # Polymorphic dynamic links — same pipeline used in the
                    # existing-user upsert path. Done after the user is
                    # committed so subject_id is stable.
                    if user_data.get("links"):
                        self._seed_entity_links(
                            subject_type="user",
                            subject_id=user.id,
                            links_data=user_data.get("links"),
                            replace_existing=False,
                        )

                    logger.info(f"Created user: {user.username} (id: {user.id}) in ecosystem {ecosystem_slug}")
                    results.append({
                        "status": "created", 
                        "email": user.email, 
                        "username": user.username, 
                        "ecosystem": ecosystem_slug, 
                        "role": membership.role,
                        "user_id": user.id
                    })
                else:
                    logger.error(f"Ecosystem {ecosystem_slug} not found for user {user.username}")
                    results.append({"error": f"Ecosystem {ecosystem_slug} not found"})
                
            except Exception as e:
                logger.error(f"Error creating user {user_data.get('username', 'unknown')}: {e}")
                results.append({"error": str(e)})
                self.db.rollback()

        return results

    def _resolve_pending_primary_contact_agents(
        self, users_data: List[Dict[str, Any]]
    ) -> Dict[str, int]:
        """Re-resolve `primary_contact_agent` for users seeded BEFORE agents.

        Users are seeded before agents (agents reference users via
        `created_by_user_id`), but `users.yaml` may declare a
        `primary_contact_agent: { ecosystem_slug, agent_slug }` block that
        points to an agent that hadn't been created yet. The first pass in
        `_seed_users` warns and leaves `primary_contact_agent_id=NULL`.

        This second pass runs AFTER `_seed_agents` and patches up any user
        whose declared contact agent is now resolvable. Idempotent — users
        with the correct id already set are no-ops.
        """
        summary = {"examined": 0, "resolved": 0, "still_unresolved": 0, "skipped_no_yaml_decl": 0}
        if not users_data:
            return summary

        for user_data in users_data:
            spec = user_data.get("primary_contact_agent")
            if not isinstance(spec, dict):
                summary["skipped_no_yaml_decl"] += 1
                continue
            email = str(user_data.get("email") or "").strip()
            username = str(user_data.get("username") or "").strip()
            if not email and not username:
                continue
            summary["examined"] += 1

            user = None
            if email:
                user = (
                    self.db.query(User)
                    .filter(sa.func.lower(sa.func.trim(User.email)) == email.lower())
                    .first()
                )
            if user is None and username:
                user = (
                    self.db.query(User)
                    .filter(sa.func.lower(sa.func.trim(User.username)) == username.lower())
                    .first()
                )
            if user is None:
                continue

            eco_slug = str(spec.get("ecosystem_slug") or "").strip().lower()
            agent_slug = str(spec.get("agent_slug") or "").strip().lower()
            if not eco_slug or not agent_slug:
                continue

            eco = (
                self.db.query(Ecosystem)
                .filter(sa.func.lower(sa.func.trim(Ecosystem.slug)) == eco_slug)
                .first()
            )
            if eco is None:
                summary["still_unresolved"] += 1
                continue
            agent = (
                self.db.query(Agent)
                .filter(
                    Agent.ecosystem_id == eco.id,
                    sa.func.lower(sa.func.trim(Agent.slug)) == agent_slug,
                )
                .first()
            )
            if agent is None:
                summary["still_unresolved"] += 1
                logger.warning(
                    "primary_contact_agent post-pass: agent '%s' still not found "
                    "in ecosystem '%s' for user %s — leaving NULL",
                    agent_slug, eco_slug, username or email,
                )
                continue

            if user.primary_contact_agent_id != agent.id:
                user.primary_contact_agent_id = agent.id
                summary["resolved"] += 1
                logger.info(
                    "primary_contact_agent post-pass: user %s → agent id=%s "
                    "(%s/%s)",
                    username or email, agent.id, eco_slug, agent_slug,
                )

        if summary["resolved"]:
            try:
                self.db.commit()
            except Exception as e:
                logger.warning("primary_contact_agent post-pass commit failed: %s", e)
                self.db.rollback()
                summary["errors"] = str(e)

        return summary

    def _seed_agents(self, agents_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Seed agents from YAML data with primary agents seeded first."""
        results = []

        # Apply agent filters if specified
        filtered_agents = agents_data

        if hasattr(self, '_agent_slugs_filter') and self._agent_slugs_filter:
            filtered_agents = [
                a for a in filtered_agents
                if a.get('slug') in self._agent_slugs_filter
            ]
            logger.info(f"Filtered to {len(filtered_agents)} agents by slug")

        if hasattr(self, '_agent_tags_filter') and self._agent_tags_filter:
            filtered_agents = [
                a for a in filtered_agents
                if any(tag in (a.get('tags') or []) or tag in (a.get('deployment_tags') or [])
                       for tag in self._agent_tags_filter)
            ]
            logger.info(f"Filtered to {len(filtered_agents)} agents by tags")

        if hasattr(self, '_capabilities_filter') and self._capabilities_filter:
            filtered_agents = [
                a for a in filtered_agents
                if any(cap in (a.get('capabilities') or []) for cap in self._capabilities_filter)
            ]
            logger.info(f"Filtered to {len(filtered_agents)} agents by capabilities")

        # Sort agents: primary agents first, then others
        primary_agents = []
        other_agents = []

        for agent_data in filtered_agents:
            # Check if this is a primary agent for its ecosystem (slug preferred, name fallback)
            ecosystem = self.db.query(Ecosystem).filter_by(slug=agent_data["ecosystem_name"]).first()
            is_primary = False
            if ecosystem and ecosystem.settings:
                primary_slug = ecosystem.settings.get("primary_agent_slug")
                primary_name = ecosystem.settings.get("primary_agent_name")
                if primary_slug and primary_slug == agent_data.get("slug"):
                    is_primary = True
                elif not primary_slug and primary_name and primary_name == agent_data["name"]:
                    is_primary = True
            if is_primary:
                primary_agents.append(agent_data)
                logger.info(f"Identified primary agent: {agent_data['name']} (slug={agent_data.get('slug')}) for ecosystem {agent_data['ecosystem_name']}")
            else:
                other_agents.append(agent_data)

        # Seed primary agents first
        agents_to_seed = primary_agents + other_agents
        logger.info(f"Seeding {len(agents_to_seed)} agents in order: {len(primary_agents)} primary + {len(other_agents)} others")

        # Service-based seeding via AgentService
        for agent_data in agents_to_seed:
            try:
                result = self._seed_agent_via_service(agent_data)
                results.append(result)
            except Exception as e:
                logger.error(f"Error seeding agent {agent_data.get('name', 'unknown')}: {e}")
                results.append({"error": str(e)})
                self.db.rollback()

        return results

    def _match_capability(self, agent_caps: List[str], required_cap: str) -> bool:
        """
        Check if an agent's capabilities match a required capability.

        Supports:
        - Exact match: "content.summarize" == "content.summarize"
        - Wildcard: "content.*" matches "content.summarize", "content.read"
        - Category: "content" matches any "content.*"
        """
        if not agent_caps:
            return False

        # Exact match
        if required_cap in agent_caps:
            return True

        # Wildcard match: "content.*" matches "content.summarize"
        if required_cap.endswith(".*"):
            prefix = required_cap[:-2]  # Remove ".*"
            for cap in agent_caps:
                if cap.startswith(prefix + ".") or cap == prefix:
                    return True

        # Category match: "content" matches "content.summarize"
        if "." not in required_cap:
            for cap in agent_caps:
                if cap.startswith(required_cap + "."):
                    return True

        # Agent wildcard: agent has "workflow.*" which matches "workflow.trigger"
        for cap in agent_caps:
            if cap.endswith(".*"):
                prefix = cap[:-2]
                if required_cap.startswith(prefix + ".") or required_cap == prefix:
                    return True

        return False

    def _resolve_job_assignments(
        self,
        seed_assignments: List[Dict[str, Any]],
        job_slug: str,
        created_install_ids_by_ecosystem: Dict[str, int],
        default_ecosystem_slug: Optional[str] = None,
        job_required_capabilities: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Resolve pattern-based job assignments to explicit agent matches.

        Supports multiple assignment strategies:

        1. Explicit agent (backward compatible):
           - {ecosystem_slug, agent_slug}
           - Direct assignment to a specific agent

        2. Match by tags:
           - {ecosystem_slug, match_tags: [...], match_mode: any|all}
           - Match agents with specific tags

        3. Match by capabilities (explicit list):
           - {ecosystem_slug, match_capabilities: [...], match_mode: any|all}
           - Match agents with specific capabilities (supports wildcards)

        4. Auto-capability matching (most powerful - uses job's required_capabilities):
           - {ecosystem_slug, auto_capability_match: true, min_match_ratio: 0.5}
           - Automatically matches agents whose capabilities overlap with job's required_capabilities
           - min_match_ratio: fraction of required capabilities agent must have (default 0.5)
           - require_all: if true, agent must have ALL required capabilities (overrides min_match_ratio)

        5. Match all agents:
           - {ecosystem_slug, match_all: true, exclude_agents: [...]}

        6. Match system agents:
           - {ecosystem_slug, match_system_agents: true}

        7. Match non-system agents:
           - {ecosystem_slug, match_non_system_agents: true}

        Args:
            seed_assignments: List of assignment rules from YAML
            job_slug: Job slug for logging
            created_install_ids_by_ecosystem: Map of ecosystem_slug -> job_install_id
            default_ecosystem_slug: Fallback ecosystem if not specified
            job_required_capabilities: Job's required_capabilities for auto-matching

        Returns:
            List of resolved assignments with {ecosystem_slug, agent_slug, agent_id, job_install_id}
        """
        resolved = []
        seen_agent_ids = set()  # Prevent duplicate assignments

        # Build ecosystem_id lookup cache
        ecosystem_id_cache: Dict[str, int] = {}

        def get_ecosystem_id(slug: str) -> Optional[int]:
            if slug in ecosystem_id_cache:
                return ecosystem_id_cache[slug]
            eco = self.db.query(Ecosystem).filter_by(slug=slug).first()
            if eco:
                ecosystem_id_cache[slug] = eco.id
                return eco.id
            return None

        for assignment in seed_assignments:
            if not isinstance(assignment, dict):
                continue

            ecosystem_slug = assignment.get("ecosystem_slug") or default_ecosystem_slug
            if not ecosystem_slug:
                logger.warning(f"Job '{job_slug}': assignment missing ecosystem_slug")
                continue

            # Check if we have a job install for this ecosystem
            job_install_id = created_install_ids_by_ecosystem.get(ecosystem_slug)
            if not job_install_id:
                logger.warning(
                    f"Job '{job_slug}': no JobInstall for ecosystem '{ecosystem_slug}', "
                    f"skipping assignment rule"
                )
                continue

            # Check if install is blocked
            install_row = self.db.query(JobInstall).filter_by(id=job_install_id).first()
            if install_row and install_row.status == "blocked":
                logger.warning(
                    f"Job '{job_slug}': install blocked in '{ecosystem_slug}', skipping assignments"
                )
                continue

            ecosystem_id = get_ecosystem_id(ecosystem_slug)
            if not ecosystem_id:
                logger.warning(f"Job '{job_slug}': ecosystem not found: '{ecosystem_slug}'")
                continue

            # Determine which agents match this assignment rule
            matched_agents: List[Agent] = []
            exclude_agents = set(assignment.get("exclude_agents") or [])
            match_mode = (assignment.get("match_mode") or "any").lower()

            # Mode 1: Explicit agent_slug (backward compatible)
            if "agent_slug" in assignment:
                agent = (
                    self.db.query(Agent)
                    .filter_by(ecosystem_id=ecosystem_id, slug=assignment["agent_slug"])
                    .first()
                )
                if agent:
                    matched_agents = [agent]
                else:
                    logger.warning(
                        f"Job '{job_slug}': agent not found: {ecosystem_slug}/{assignment['agent_slug']}"
                    )

            # Mode 2: Match by tags
            elif "match_tags" in assignment:
                tags_to_match = assignment["match_tags"]
                if not isinstance(tags_to_match, list):
                    tags_to_match = [tags_to_match]

                # Query agents with overlapping tags
                base_query = (
                    self.db.query(Agent)
                    .filter(Agent.ecosystem_id == ecosystem_id)
                    .filter(Agent.enabled == True)
                )

                if match_mode == "all":
                    # Agent must have ALL specified tags
                    for tag in tags_to_match:
                        base_query = base_query.filter(Agent.tags.contains([tag]))
                    matched_agents = base_query.all()
                else:
                    # Agent must have ANY of the specified tags (default)
                    from sqlalchemy import or_
                    tag_conditions = [Agent.tags.contains([tag]) for tag in tags_to_match]
                    matched_agents = base_query.filter(or_(*tag_conditions)).all()

                logger.debug(
                    f"Job '{job_slug}': match_tags={tags_to_match} (mode={match_mode}) "
                    f"in {ecosystem_slug} -> {len(matched_agents)} agents"
                )

            # Mode 3: Match by capabilities
            elif "match_capabilities" in assignment:
                caps_to_match = assignment["match_capabilities"]
                if not isinstance(caps_to_match, list):
                    caps_to_match = [caps_to_match]

                # Match in Python instead of SQL JSON containment. This avoids
                # backend-specific operator issues on Agent.capabilities while
                # still honoring wildcard/category matching via _match_capability().
                candidate_agents = (
                    self.db.query(Agent)
                    .filter(Agent.ecosystem_id == ecosystem_id)
                    .all()
                )

                if match_mode == "all":
                    matched_agents = [
                        agent
                        for agent in candidate_agents
                        if all(self._match_capability(agent.capabilities or [], cap) for cap in caps_to_match)
                    ]
                else:
                    matched_agents = [
                        agent
                        for agent in candidate_agents
                        if any(self._match_capability(agent.capabilities or [], cap) for cap in caps_to_match)
                    ]

                logger.debug(
                    f"Job '{job_slug}': match_capabilities={caps_to_match} (mode={match_mode}) "
                    f"in {ecosystem_slug} -> {len(matched_agents)} agents"
                )

            # Mode 4: Auto-capability match (most powerful)
            # Automatically match agents whose capabilities overlap with job's required_capabilities
            elif assignment.get("auto_capability_match"):
                if not job_required_capabilities:
                    logger.warning(
                        f"Job '{job_slug}': auto_capability_match specified but job has no required_capabilities"
                    )
                    continue

                min_match_ratio = float(assignment.get("min_match_ratio", 0.5))
                require_all = assignment.get("require_all", False)

                # Get ALL agents in ecosystem regardless of enabled status.
                # Jobs are assigned at seed time; disabled agents get jobs too
                # so they're ready when enabled (e.g., after consent flow).
                all_agents = (
                    self.db.query(Agent)
                    .filter(Agent.ecosystem_id == ecosystem_id)
                    .all()
                )

                for agent in all_agents:
                    agent_caps = agent.capabilities or []
                    if not agent_caps:
                        continue

                    # Count how many required capabilities this agent matches
                    matches = 0
                    for req_cap in job_required_capabilities:
                        if self._match_capability(agent_caps, req_cap):
                            matches += 1

                    total_required = len(job_required_capabilities)
                    match_ratio = matches / total_required if total_required > 0 else 0

                    # Determine if agent qualifies
                    if require_all:
                        # Agent must match ALL required capabilities
                        if matches == total_required:
                            matched_agents.append(agent)
                    else:
                        # Agent must match at least min_match_ratio of required capabilities
                        if match_ratio >= min_match_ratio:
                            matched_agents.append(agent)

                logger.debug(
                    f"Job '{job_slug}': auto_capability_match (min_ratio={min_match_ratio}, "
                    f"require_all={require_all}) in {ecosystem_slug} -> {len(matched_agents)} agents"
                )

            # Mode 5: Match all agents in ecosystem
            elif assignment.get("match_all"):
                # Match ALL agents regardless of enabled status.
                # Jobs are assigned at seed time; disabled agents get jobs too
                # so they're ready when enabled (e.g., after consent flow).
                matched_agents = (
                    self.db.query(Agent)
                    .filter(Agent.ecosystem_id == ecosystem_id)
                    .all()
                )
                logger.debug(
                    f"Job '{job_slug}': match_all in {ecosystem_slug} -> {len(matched_agents)} agents"
                )

            # Mode 6: Match system agents only
            elif assignment.get("match_system_agents"):
                # Match ALL system agents regardless of enabled status.
                # Jobs are assigned at seed time; disabled agents get jobs too
                # so they're ready when enabled (e.g., after consent flow).
                matched_agents = (
                    self.db.query(Agent)
                    .filter(Agent.ecosystem_id == ecosystem_id)
                    .filter(Agent.is_platform_agent == True)
                    .all()
                )
                logger.debug(
                    f"Job '{job_slug}': match_system_agents in {ecosystem_slug} -> {len(matched_agents)} agents"
                )

            # Mode 7: Match non-system agents only
            elif assignment.get("match_non_system_agents"):
                # Match ALL non-system agents regardless of enabled status.
                # Jobs are assigned at seed time; disabled agents get jobs too
                # so they're ready when enabled (e.g., after consent flow).
                matched_agents = (
                    self.db.query(Agent)
                    .filter(Agent.ecosystem_id == ecosystem_id)
                    .filter(Agent.is_platform_agent == False)
                    .all()
                )
                logger.debug(
                    f"Job '{job_slug}': match_non_system_agents in {ecosystem_slug} -> {len(matched_agents)} agents"
                )

            else:
                logger.warning(
                    f"Job '{job_slug}': unrecognized assignment rule in {ecosystem_slug}: {assignment}"
                )
                continue

            # Apply exclusions and add to resolved list
            for agent in matched_agents:
                if agent.slug in exclude_agents:
                    continue
                if agent.id in seen_agent_ids:
                    continue  # Already assigned by earlier rule

                seen_agent_ids.add(agent.id)
                resolved.append({
                    "ecosystem_slug": ecosystem_slug,
                    "agent_slug": agent.slug,
                    "agent_id": agent.id,
                    "job_install_id": job_install_id,
                    "assignment_overrides": assignment.get("assignment_overrides") or {},
                })

        return resolved

    def _seed_jobs(self, jobs_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Seed Jobs App Store templates/releases/installs/assignments from YAML.

        Convergence: net-new templates, releases, installs, and per-agent
        assignments are written via JobService so a row created by the
        seeder is bit-identical to one created via the REST API, MCP
        admin tools, or the package importer. In-place mutations of
        existing rows (status flips, stack-order recompute, manifest
        refresh) remain here -- the convergence rule covers CREATEs,
        not UPDATEs. See docs/architecture/WRITE_SPINE_CONVERGENCE.md.
        """
        from datetime import datetime, timezone
        from modules.jobs.mcp_requirements import validate_required_mcp_surfaces
        from modules.services.entity_management import JobService

        # auto_commit=False -- this method commits once at the end of
        # each job; the service's _commit_if_auto becomes a no-op so the
        # whole seed remains atomic.
        job_service = JobService(self.db, auto_commit=False, skip_versioning=True)

        results: List[Dict[str, Any]] = []

        def _get_ecosystem_id_by_slug(slug: str) -> Optional[int]:
            eco = self.db.query(Ecosystem).filter_by(slug=slug).first()
            return eco.id if eco else None

        for i, job_data in enumerate(jobs_data):
            try:
                ecosystem_slug = job_data.get("ecosystem_slug")
                owner_scope = (job_data.get("owner_scope") or "ecosystem").strip().lower()

                owner_ecosystem_id: Optional[int]
                # "system" and "platform" scoped jobs have no owning ecosystem
                if owner_scope in ("system", "platform"):
                    owner_ecosystem_id = None
                else:
                    if not ecosystem_slug:
                        raise ValueError("Job is missing ecosystem_slug (import context)")
                    owner_ecosystem_id = _get_ecosystem_id_by_slug(ecosystem_slug)
                    if not owner_ecosystem_id:
                        # The owner ecosystem isn't part of THIS seed's scope —
                        # e.g. a tenant job package (polygone-*/game-*/eric-*)
                        # during an admin/brand/social triad reset. Jobs are
                        # portable packages assigned to ecosystems; a job whose
                        # owner ecosystem isn't being seeded simply has nowhere
                        # to live and should be skipped cleanly, NOT raised into
                        # the error path (it's expected, not a fault). Real
                        # job↔tool/composition problems are caught earlier by the
                        # pre-seed analyzer gate.
                        logger.info(
                            "Skipping job '%s': owner ecosystem '%s' is not part "
                            "of this seed scope.",
                            job_data.get("slug", "unknown"), ecosystem_slug,
                        )
                        continue

                slug = job_data["slug"]
                version = job_data["version"]

                # Upsert JobTemplate
                template_query = self.db.query(JobTemplate).filter(JobTemplate.slug == slug)
                if owner_ecosystem_id is None:
                    template_query = template_query.filter(JobTemplate.owner_ecosystem_id.is_(None))
                else:
                    template_query = template_query.filter(JobTemplate.owner_ecosystem_id == owner_ecosystem_id)

                template = template_query.first()
                is_published = bool(job_data.get("is_published", False))
                if not template:
                    # Convergence: net-new template + initial release via the
                    # service. Returns both rows in result.raw.
                    create_result = job_service.create_template_with_initial_release(
                        owner_ecosystem_id=owner_ecosystem_id,
                        slug=slug,
                        display_name=job_data["display_name"],
                        description=normalize_yaml_prose(job_data.get("description")),
                        category=job_data.get("category"),
                        visibility=job_data["visibility"],
                        assignability=job_data["assignability"],
                        mcp_requirements=job_data.get("mcp_requirements") or {},
                        tool_policy=job_data.get("tool_policy") or {},
                        workflow_policy=job_data.get("workflow_policy") or {},
                        job_contract=job_data.get("job_contract") or {},
                        scheduled_tasks=job_data.get("scheduled_tasks") or [],
                        version=version,
                        is_published=is_published,
                    )
                    if not create_result.success or create_result.entity is None:
                        raise RuntimeError(
                            f"JobService.create_template_with_initial_release failed: "
                            f"{create_result.error}"
                        )
                    template = create_result.entity
                    release = (create_result.raw or {}).get("release")
                    if is_published and not template.published_at:
                        template.published_at = datetime.now(timezone.utc)
                else:
                    template.display_name = job_data["display_name"]
                    template.description = normalize_yaml_prose(job_data.get("description"))
                    template.category = job_data.get("category")
                    template.visibility = job_data["visibility"]
                    template.assignability = job_data["assignability"]
                    template.mcp_requirements = job_data.get("mcp_requirements") or {}
                    template.tool_policy = job_data.get("tool_policy") or {}
                    template.workflow_policy = job_data.get("workflow_policy") or {}
                    template.is_published = is_published
                    if is_published and not template.published_at:
                        template.published_at = datetime.now(timezone.utc)
                    self.db.flush()

                    # Convergence: net-new release on existing template via
                    # the service. Idempotent when the version already
                    # exists. The service builds the canonical manifest
                    # shape from the template's just-updated fields.
                    release_result = job_service.create_release_for_template(
                        template_id=template.id,
                        version=version,
                        scheduled_tasks=job_data.get("scheduled_tasks") or [],
                        workflow_policy=template.workflow_policy or {},
                        job_contract=job_data.get("job_contract") or {},
                    )
                    if not release_result.success or release_result.entity is None:
                        raise RuntimeError(
                            f"JobService.create_release_for_template failed: "
                            f"{release_result.error}"
                        )
                    release = release_result.entity

                # Seed installs
                seed_installs = job_data.get("seed_installs") or []
                created_install_ids_by_ecosystem: Dict[str, int] = {}
                for install_ecosystem_slug in seed_installs:
                    install_ecosystem_id = _get_ecosystem_id_by_slug(install_ecosystem_slug)
                    if not install_ecosystem_id:
                        logger.warning(
                            f"Job '{slug}': seed_installs ecosystem not found: {install_ecosystem_slug}"
                        )
                        continue

                    # Validate required MCP surfaces before installing (primetime guarantee):
                    # if the ecosystem doesn't have required MCP instances, we still seed the template+release,
                    # but mark the install as blocked and skip assignments.
                    effective_requirements = template.mcp_requirements or {}
                    missing = validate_required_mcp_surfaces(
                        self.db,
                        ecosystem_id=install_ecosystem_id,
                        mcp_requirements=effective_requirements,
                    )

                    install = (
                        self.db.query(JobInstall)
                        .filter_by(ecosystem_id=install_ecosystem_id, release_id=release.id)
                        .first()
                    )
                    if not install:
                        # Convergence: net-new install via the service.
                        # Pre-compute the override blob (incl. blocked validation
                        # marker) so the service writes the final row in one go.
                        overrides = dict(job_data.get("install_config_overrides") or {})
                        if missing:
                            overrides["validation"] = {
                                "status": "blocked",
                                "missing_mcp_requirements": missing,
                            }
                        install_result = job_service.install_release_to_ecosystem(
                            ecosystem_id=install_ecosystem_id,
                            release_id=release.id,
                            install_config_overrides=overrides,
                            status="blocked" if missing else "installed",
                        )
                        if not install_result.success or install_result.entity is None:
                            raise RuntimeError(
                                f"JobService.install_release_to_ecosystem failed: "
                                f"{install_result.error}"
                            )
                        install = install_result.entity
                    else:
                        # If previously installed but now missing requirements, mark blocked for visibility.
                        if missing and install.status != "blocked":
                            install.status = "blocked"
                            install.install_config_overrides = dict(install.install_config_overrides or {})
                            install.install_config_overrides["validation"] = {
                                "status": "blocked",
                                "missing_mcp_requirements": missing,
                            }
                        elif not missing and install.status == "blocked":
                            install.status = "installed"
                            overrides = dict(install.install_config_overrides or {})
                            validation = overrides.get("validation")
                            if isinstance(validation, dict):
                                overrides["validation"] = {
                                    key: value
                                    for key, value in validation.items()
                                    if key not in {"status", "missing_mcp_requirements"}
                                }
                                if not overrides["validation"]:
                                    overrides.pop("validation", None)
                            install.install_config_overrides = overrides
                    created_install_ids_by_ecosystem[install_ecosystem_slug] = install.id

                # Seed assignments using pattern-based resolution
                # Supports: explicit agent_slug, match_tags, match_capabilities,
                # auto_capability_match, match_all, match_system_agents, match_non_system_agents
                seed_assignments = job_data.get("seed_assignments") or []
                job_required_capabilities = job_data.get("required_capabilities") or []
                resolved_assignments = self._resolve_job_assignments(
                    seed_assignments=seed_assignments,
                    job_slug=slug,
                    created_install_ids_by_ecosystem=created_install_ids_by_ecosystem,
                    default_ecosystem_slug=ecosystem_slug,
                    job_required_capabilities=job_required_capabilities,
                )

                assignments_created = 0
                from sqlalchemy import func as sa_func

                for resolved in resolved_assignments:
                    agent_id = resolved["agent_id"]
                    job_install_id = resolved["job_install_id"]

                    existing = (
                        self.db.query(AgentJobAssignment)
                        .filter_by(agent_id=agent_id, job_install_id=job_install_id)
                        .first()
                    )

                    # Auto-assign stack_order dynamically
                    if existing:
                        stack_order = existing.stack_order
                    else:
                        max_order = (
                            self.db.query(sa_func.max(AgentJobAssignment.stack_order))
                            .filter(AgentJobAssignment.agent_id == agent_id)
                            .scalar()
                        )
                        stack_order = (max_order or -1) + 1

                    if not existing:
                        # Convergence: net-new assignment via the service so
                        # the row is bit-identical to one created via the
                        # REST /agents/{id}/jobs endpoint.
                        assign_result = job_service.assign_install_to_agent(
                            job_install_id=job_install_id,
                            agent_id=agent_id,
                            stack_order=stack_order,
                            assignment_overrides=resolved.get("assignment_overrides") or {},
                        )
                        if not assign_result.success or assign_result.entity is None:
                            raise RuntimeError(
                                f"JobService.assign_install_to_agent failed: "
                                f"{assign_result.error}"
                            )
                        existing = assign_result.entity
                        assignments_created += 1
                    else:
                        existing.stack_order = stack_order
                        existing.assignment_overrides = resolved.get("assignment_overrides") or {}

                self.db.commit()

                results.append(
                    {
                        "status": "seeded",
                        "slug": slug,
                        "template_id": template.id,
                        "release_id": release.id,
                        "installs_seeded": list(created_install_ids_by_ecosystem.keys()),
                        "assignments_created": assignments_created,
                    }
                )

            except Exception as e:
                logger.error(f"Error seeding job at jobs[{i}] ({job_data.get('slug', 'unknown')}): {e}")
                results.append({"error": str(e), "job_slug": job_data.get("slug")})
                self.db.rollback()

        return results

    def seed_role_based_job_assignments(self) -> Dict[str, Any]:
        """
        Seed job assignments from OrgRole.required_jobs.

        When a role defines required_jobs (e.g., ["researcher", "analyst"]),
        this creates AgentJobAssignment records with org_role_id set.
        All agents with that role will inherit these jobs via resolution.

        Returns:
            Dict with seeding results
        """
        from modules.models import OrgRole, JobInstall, JobRelease, JobTemplate

        logger.info("=== SEEDING ROLE-BASED JOB ASSIGNMENTS ===")

        results = {
            "assignments_created": 0,
            "assignments_skipped": 0,
            "roles_processed": 0,
            "errors": [],
        }

        # Get all roles with required_jobs
        roles_with_jobs = (
            self.db.query(OrgRole)
            .filter(OrgRole.required_jobs.isnot(None))
            .filter(OrgRole.required_jobs != [])
            .all()
        )

        for role in roles_with_jobs:
            required_jobs = role.required_jobs or []
            if not required_jobs:
                continue

            results["roles_processed"] += 1
            logger.info(f"Processing role '{role.slug}' with {len(required_jobs)} required jobs")

            for job_slug in required_jobs:
                try:
                    # Find the job template
                    template = (
                        self.db.query(JobTemplate)
                        .filter(JobTemplate.slug == job_slug)
                        .first()
                    )

                    if not template:
                        logger.warning(f"Job template '{job_slug}' not found for role '{role.slug}'")
                        results["errors"].append(f"Job '{job_slug}' not found for role '{role.slug}'")
                        continue

                    # Find the latest release
                    release = (
                        self.db.query(JobRelease)
                        .filter(JobRelease.template_id == template.id)
                        .order_by(JobRelease.created_at.desc())
                        .first()
                    )

                    if not release:
                        logger.warning(f"No release found for job '{job_slug}'")
                        continue

                    # Find job installs for this release (could be in multiple ecosystems)
                    installs = (
                        self.db.query(JobInstall)
                        .filter(JobInstall.release_id == release.id)
                        .filter(JobInstall.status == "installed")
                        .all()
                    )

                    # Convergence: route role-based assignments through
                    # JobService.assign_install_to_role. The service is
                    # idempotent (returns success_no_change on dup),
                    # which lines up with the seeder's
                    # "increment skipped vs created" bookkeeping.
                    # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
                    from modules.services.entity_management import JobService

                    role_job_service = JobService(
                        self.db,
                        auto_commit=False,
                        skip_versioning=True,
                        skip_lifecycle_hooks=True,
                    )
                    for install in installs:
                        assign_result = role_job_service.assign_install_to_role(
                            job_install_id=install.id,
                            org_role_id=role.id,
                            stack_order=0,  # Role assignments are base layer
                            is_active=True,
                        )
                        if not assign_result.success:
                            results["errors"].append(
                                f"Role '{role.slug}' job '{job_slug}': "
                                f"{assign_result.error}"
                            )
                            continue
                        # The service returns success_created on insert
                        # and success_no_change on dup. Use the `.created`
                        # flag to distinguish; either is "ok" for the
                        # seeder's bookkeeping.
                        if assign_result.created:
                            results["assignments_created"] += 1
                            logger.debug(
                                f"Created role-based assignment: "
                                f"role='{role.slug}', job='{job_slug}'"
                            )
                        else:
                            results["assignments_skipped"] += 1

                except Exception as e:
                    logger.error(f"Error creating role-based assignment for '{role.slug}' -> '{job_slug}': {e}")
                    results["errors"].append(f"Role '{role.slug}' job '{job_slug}': {str(e)}")
                    self.db.rollback()

        self.db.commit()

        logger.info("=== ROLE-BASED JOB ASSIGNMENTS COMPLETE ===")
        logger.info(f"  Roles processed: {results['roles_processed']}")
        logger.info(f"  Assignments created: {results['assignments_created']}")
        logger.info(f"  Assignments skipped: {results['assignments_skipped']}")
        if results["errors"]:
            logger.warning(f"  Errors: {len(results['errors'])}")

        return results

    def normalize_job_stack_orders(self) -> dict:
        """
        Normalize stack_order values for all agents.

        This ensures each agent's job assignments have sequential stack_order values
        starting from 0, eliminating any gaps or duplicates. The original relative
        ordering is preserved (sorted by current stack_order, then by ID for ties).

        Returns:
            dict with 'agents_normalized' count and 'assignments_updated' count
        """
        from sqlalchemy import func

        agents_normalized = 0
        assignments_updated = 0

        # Get all agents with job assignments
        agents_with_assignments = (
            self.db.query(Agent.id)
            .join(AgentJobAssignment, Agent.id == AgentJobAssignment.agent_id)
            .distinct()
            .all()
        )

        for (agent_id,) in agents_with_assignments:
            # Get all assignments for this agent, ordered by current stack_order then ID
            assignments = (
                self.db.query(AgentJobAssignment)
                .filter(AgentJobAssignment.agent_id == agent_id)
                .order_by(AgentJobAssignment.stack_order.asc(), AgentJobAssignment.id.asc())
                .all()
            )

            # Check if normalization is needed (any gaps or duplicates)
            needs_normalization = False
            expected_order = 0
            for assignment in assignments:
                if assignment.stack_order != expected_order:
                    needs_normalization = True
                    break
                expected_order += 1

            if needs_normalization:
                # Re-assign sequential stack_order values
                for new_order, assignment in enumerate(assignments):
                    if assignment.stack_order != new_order:
                        assignment.stack_order = new_order
                        assignments_updated += 1
                agents_normalized += 1

        self.db.commit()

        logger.info(f"Normalized stack_order for {agents_normalized} agents, {assignments_updated} assignments updated")
        return {
            "agents_normalized": agents_normalized,
            "assignments_updated": assignments_updated
        }

    def _generate_agent_avatar(self, agent: Agent, ecosystem_id: int, yaml_avatar_config: Dict[str, Any] = None) -> None:
        """Generate an avatar for a newly seeded agent based on YAML configuration.

        Supports avatar types:
        - wireframe: Classic wireframe face (legacy default)
        - visualizer: Audio visualizer with various styles (bars, orb, neural, etc.)

        Args:
            agent: The agent to generate avatar for
            ecosystem_id: The ecosystem ID
            yaml_avatar_config: Avatar configuration from YAML, containing:
                - avatar_type: "wireframe" or "visualizer" (default: "visualizer")
                - visualizer_type: For visualizer, the type (bars, orb, neural, etc.)
                - color_scheme: For visualizer, the color scheme
                - style_preferences: Hints for random generation
        """
        try:
            from modules.models import AgentAvatar
            from modules.cascading_config import CascadingConfigManager

            yaml_avatar_config = yaml_avatar_config or {}

            # Check if agent already has an avatar
            existing_avatar = self.db.query(AgentAvatar).filter_by(
                agent_id=agent.id,
                ecosystem_id=ecosystem_id
            ).first()

            if existing_avatar:
                logger.info(f"  Agent '{agent.name}' already has an avatar, skipping generation")
                return

            # Tenant-default avatar config falls between the agent-level YAML
            # override (always wins when set) and the hard-coded "visualizer"
            # default. Lives under ``ecosystem.settings.avatar.*`` and uses the
            # cascading config so a tenant can opt their whole ecosystem into a
            # consistent visual family without authoring every agent YAML, while
            # individual agents that DO author their own avatar block stay in
            # control. The three knobs cover the variety axes the avatar
            # rebuild design doc calls out: which family to render, which
            # visualizer subtype within the visualizer family, and which color
            # palette across both. Missing keys fall through to the existing
            # weighted-random behaviour.
            cascading = CascadingConfigManager(self.db)
            tenant_default_family = cascading.get_setting(
                ecosystem_id, "avatar.default_family", None
            )
            tenant_default_visualizer_type = cascading.get_setting(
                ecosystem_id, "avatar.default_visualizer_type", None
            )
            tenant_default_color_scheme = cascading.get_setting(
                ecosystem_id, "avatar.default_color_scheme", None
            )
            tenant_default_style_preferences = cascading.get_setting(
                ecosystem_id, "avatar.default_style_preferences", None
            )

            # Resolution: agent YAML > tenant default > "visualizer"
            avatar_type = (
                yaml_avatar_config.get("avatar_type")
                or tenant_default_family
                or "visualizer"
            )

            # Use agent ID as seed for reproducibility
            seed = agent.id

            if avatar_type == "wireframe":
                # Generate wireframe face
                avatar_config = self._generate_wireframe_config(seed)
                design_type = "wireframe"
                log_msg = f"wireframe avatar for agent '{agent.name}' (seed: {seed})"
            else:
                # Default to visualizer; tenant defaults narrow the random
                # selection if no per-agent override is present.
                avatar_config = self._generate_visualizer_config(
                    seed=seed,
                    visualizer_type=(
                        yaml_avatar_config.get("visualizer_type")
                        or tenant_default_visualizer_type
                    ),
                    color_scheme=(
                        yaml_avatar_config.get("color_scheme")
                        or tenant_default_color_scheme
                    ),
                    style_preferences=(
                        yaml_avatar_config.get("style_preferences")
                        or tenant_default_style_preferences
                    ),
                )
                design_type = "visualizer"
                vis_type = avatar_config.get("type", "unknown")
                color_scheme = avatar_config.get("colors", {}).get("scheme", "unknown")
                log_msg = f"visualizer avatar ({vis_type}/{color_scheme}) for agent '{agent.name}' (seed: {seed})"

            # Create avatar record
            avatar = AgentAvatar(
                agent_id=agent.id,
                ecosystem_id=ecosystem_id,
                avatar_type=avatar_type,
                model_url="",  # Wireframe/visualizer don't need model_url
                design_type=design_type,
                designed_by_agent=False,
                avatar_config=avatar_config,
                is_active=True,
                processing_status="ready",
                created_by_user_id=None  # System-generated
            )

            self.db.add(avatar)
            self.db.commit()

            logger.info(f"  Generated {log_msg}")

        except Exception as e:
            logger.warning(f"  Failed to generate avatar for agent '{agent.name}': {e}")
            # Don't fail the whole seeding process for avatar generation failure
            self.db.rollback()

    def _generate_wireframe_config(self, seed: int) -> Dict[str, Any]:
        """Generate wireframe face configuration."""
        from modules.services.wireframe_face_service import generate_random_face

        face_def = generate_random_face(seed=seed)

        return {
            "avatar_type": "wireframe",
            "face_definition": {
                "vertices": [
                    {
                        "name": v.name,
                        "base": list(v.base),
                        "noise": list(v.noise),
                        "position": list(v.position)
                    }
                    for v in face_def.vertices
                ],
                "edges": [list(e) for e in face_def.edges],
                "identity_seed": face_def.identity_seed
            }
        }

    def _generate_visualizer_config(
        self,
        seed: int,
        visualizer_type: str = None,
        color_scheme: str = None,
        style_preferences: List[str] = None,
    ) -> Dict[str, Any]:
        """Generate audio visualizer configuration."""
        from modules.services.visualizer_avatar_service import generate_random_visualizer_config

        return generate_random_visualizer_config(
            seed=seed,
            visualizer_type=visualizer_type,
            color_scheme=color_scheme,
            style_preferences=style_preferences,
        )
    
    def _seed_tool_configs(self, tools_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """No-op: Tool configurations migrated to MCP servers."""
        logger.info("Skipping tool config seeding (MCP migration complete)")
        return []

    def _schedule_primary_agent_welcome_posts(self) -> Dict[str, Any]:
        """
        Schedule one-time tasks for primary agents to create welcome posts.
        
        Creates a task for each primary agent that doesn't have any social posts yet.
        The task runs shortly after seeding (2 minutes delay) to give time for
        MCP servers and providers to stabilize.
        """
        from datetime import datetime, timezone, timedelta
        from modules.models import Task, Agent, Ecosystem, SocialPost, MCPServerDefinition, MCPServerInstance
        from modules.services.task_service import TaskService, DedupeStrategy

        results = {
            "tasks_created": 0,
            "tasks_skipped": 0,
            "agents_checked": 0,
            "errors": []
        }
        
        try:
            # Get all active ecosystems with primary agents
            # NOTE: ecosystems may not be marked active until the end of seed_all().
            # We still want welcome-post tasks queued for primary agents on reset+seed.
            ecosystems = self.db.query(Ecosystem).filter(
                Ecosystem.primary_agent_id.isnot(None)
            ).all()
            
            logger.info(f"Checking {len(ecosystems)} ecosystems for welcome post tasks")
            
            for ecosystem in ecosystems:
                try:
                    results["agents_checked"] += 1

                    # Only skip when the ecosystem explicitly DISABLES social features.
                    # Missing config should default to enabled so reset+seed produces live social activity.
                    eco_settings = ecosystem.settings or {}
                    social_cfg = (eco_settings.get("social") or {}) if isinstance(eco_settings, dict) else {}
                    if social_cfg.get("enabled") is False:
                        results["tasks_skipped"] += 1
                        logger.debug(f"Ecosystem {ecosystem.slug}: social disabled; skipping welcome post task")
                        continue

                    # Ensure Social MCP instance exists/enabled; otherwise this task cannot succeed.
                    social_def = (
                        self.db.query(MCPServerDefinition)
                        .filter(MCPServerDefinition.name == "social")
                        .first()
                    )
                    if not social_def:
                        results["tasks_skipped"] += 1
                        logger.warning(
                            "Ecosystem %s: Social MCP definition missing; skipping welcome post task",
                            ecosystem.slug,
                        )
                        continue

                    # The social MCP runs as ONE platform-shared instance
                    # (ecosystem_id IS NULL); tenant isolation happens at
                    # the tool-call layer via X-Ecosystem-ID. Accept either
                    # an ecosystem-scoped instance (legacy / future
                    # per-tenant setup) OR a platform-level one.
                    # Without this fan-in, the per-ecosystem filter never
                    # matches and every tenant skips its welcome post —
                    # which is exactly what the no-credit reset showed
                    # (9/9 ecosystems skipped with "Social MCP instance
                    # missing/disabled").
                    from sqlalchemy import or_

                    social_inst = (
                        self.db.query(MCPServerInstance)
                        .filter(MCPServerInstance.definition_id == social_def.id)
                        .filter(
                            or_(
                                MCPServerInstance.ecosystem_id == ecosystem.id,
                                MCPServerInstance.ecosystem_id.is_(None),
                            )
                        )
                        .filter(MCPServerInstance.enabled == True)  # noqa: E712
                        .first()
                    )
                    if not social_inst:
                        results["tasks_skipped"] += 1
                        logger.warning(
                            "Ecosystem %s: Social MCP instance missing/disabled; skipping welcome post task",
                            ecosystem.slug,
                        )
                        continue
                    
                    # Get primary agent.
                    #
                    # NOT filtering on ``Agent.enabled == True`` here —
                    # primary agents are usually IN the consent onboarding
                    # flow at seed time (is_active=False until robopsych
                    # interview completes). Filtering on enabled here
                    # meant only the small number of already-active
                    # primary agents got welcome posts queued — 2/9
                    # ecosystems in the 2026-05-19 local-mode reset.
                    # The welcome post is a task that runs LATER; by the
                    # time it executes, the consent flow has typically
                    # flipped the primary active. Same pattern as
                    # PR #363 / #364 fixes — onboarding is metadata,
                    # activation is checked at task-execution time.
                    primary_agent = self.db.query(Agent).filter(
                        Agent.id == ecosystem.primary_agent_id,
                    ).first()

                    if not primary_agent:
                        logger.debug(f"Ecosystem {ecosystem.slug}: No primary agent row found")
                        continue
                    
                    # Skip the Admin Agent specifically - it's an administrative role, not social.
                    # Other system agents (the-manager, the-host) ARE social and should post.
                    if primary_agent.slug == "admin":
                        results["tasks_skipped"] += 1
                        logger.debug(f"Skipping admin agent: {primary_agent.name}")
                        continue
                    
                    # Check if agent already has any posts
                    existing_posts = self.db.query(SocialPost).filter(
                        SocialPost.author_agent_id == primary_agent.id
                    ).count()
                    
                    if existing_posts > 0:
                        results["tasks_skipped"] += 1
                        logger.debug(f"Agent {primary_agent.name} already has {existing_posts} posts")
                        continue
                    
                    # Create welcome post task using TaskService (runs in 2 minutes)
                    # Deterministic task ID for idempotency
                    task_id = f"welcome_post_{primary_agent.id}"
                    service = TaskService(self.db)

                    result = service.create_task(
                        task_id=task_id,
                        task_type="welcome_post",
                        dedupe_strategy=DedupeStrategy.TASK_ID,
                        ecosystem_id=ecosystem.id,
                        created_by="system",
                        created_by_agent_id=primary_agent.id,
                        provider="system",
                        action_type="agent_task",
                        description=f"Create welcome post for {primary_agent.name}",
                        target_agent_id=primary_agent.id,
                        scheduled_for=datetime.now(timezone.utc) + timedelta(minutes=2),
                        status="scheduled",
                        priority="normal",
                        task_category="social",
                        function_name="execute_agent_task",
                        function_params={
                            "target_agent_id": primary_agent.id,
                            "task_type": "welcome_post"
                        },
                        input_data={
                            "agent_id": primary_agent.id,
                            "target_agent_id": primary_agent.id,
                            "message": f"""You are {primary_agent.name}, the primary agent of the {ecosystem.name} ecosystem.

Create a welcome post introducing yourself and your ecosystem to visitors.

Guidelines:
- Write as yourself, in your voice
- 2-3 paragraphs introducing yourself and what this ecosystem is about
- Share your perspective, not a feature list
- Invite visitors to explore or start a conversation
- Be warm but authentic to your persona

Post publicly so it appears in the platform feed.""",
                            "conversation_type": "agent-task"
                        },
                        max_retries=2,
                        retry_delay=60,
                        execution_timeout=120,
                    )

                    if result.skipped:
                        results["tasks_skipped"] += 1
                        logger.debug(f"Welcome task already exists for {primary_agent.name}")
                        continue

                    if not result.created or not result.task:
                        raise ValueError(f"Failed to create welcome task: {result.skip_reason}")

                    results["tasks_created"] += 1

                    logger.info(
                        f"Created welcome post task for {primary_agent.name} "
                        f"(task_id={result.task.task_id}, scheduled_for=+2min)"
                    )
                    
                except Exception as e:
                    error_msg = f"Error processing ecosystem {ecosystem.slug}: {str(e)}"
                    results["errors"].append(error_msg)
                    logger.error(error_msg, exc_info=True)
                    self.db.rollback()
            
            return results
            
        except Exception as e:
            logger.error(f"Error in _schedule_primary_agent_welcome_posts: {e}", exc_info=True)
            results["errors"].append(str(e))
            return results

    def _ensure_all_ecosystems_active(self):
        """
        Activate ecosystems that pass readiness validation.

        Unlike the previous unconditional activation, this now:
        1. Validates each ecosystem can actually run (agents have models, MCP ready)
        2. Only activates ecosystems that pass validation
        3. Creates degradation states for ecosystems that fail validation
        """
        from modules.services.ecosystem_readiness_service import EcosystemReadinessValidator
        from modules.models import DegradationState

        try:
            inactive_ecosystems = self.db.query(Ecosystem).filter_by(is_active=False).all()

            if not inactive_ecosystems:
                logger.info("All ecosystems are already active")
                return

            activated_count = 0
            failed_count = 0

            for ecosystem in inactive_ecosystems:
                # Validate ecosystem readiness before activation
                validator = EcosystemReadinessValidator(self.db, ecosystem.id)
                report = validator.validate(strict=True)

                if report.ready:
                    ecosystem.is_active = True
                    activated_count += 1
                    logger.info(
                        f"[READINESS] Activated ecosystem: {ecosystem.name} (slug: {ecosystem.slug}) - "
                        f"all readiness checks passed"
                    )
                else:
                    failed_count += 1
                    failed_checks = [c.name for c in report.checks if not c.passed]
                    logger.warning(
                        f"[READINESS] Ecosystem '{ecosystem.slug}' NOT activated - "
                        f"failed checks: {failed_checks}"
                    )

                    # Create a degradation state to track why this ecosystem wasn't activated.
                    # DegradationState is keyed by `scope` (not `entity_type`), and has no
                    # `details`/`disabled_by` columns — readiness context goes in
                    # `trigger_metrics`. The prior code referenced nonexistent attributes and
                    # would raise AttributeError/TypeError if this branch ever ran.
                    from datetime import datetime, timezone

                    existing_state = self.db.query(DegradationState).filter(
                        DegradationState.scope == "ecosystem",
                        DegradationState.entity_id == ecosystem.id,
                        DegradationState.status != "healthy"
                    ).first()

                    if not existing_state:
                        degradation_state = DegradationState(
                            scope="ecosystem",
                            entity_id=ecosystem.id,
                            status="disabled",
                            reason=f"Failed readiness checks during seeding: {failed_checks}",
                            triggered_by="seed_readiness",
                            trigger_metrics={
                                "disabled_by": "seed",
                                "readiness_report": report.to_dict(),
                            },
                            disabled_at=datetime.now(timezone.utc),
                            recovery_mode="manual",
                        )
                        self.db.add(degradation_state)
                        logger.info(
                            f"[READINESS] Created degradation state for ecosystem '{ecosystem.slug}'"
                        )

            self.db.commit()

            if activated_count > 0:
                logger.info(f"[READINESS] Activated {activated_count} ecosystem(s)")
            if failed_count > 0:
                logger.warning(
                    f"[READINESS] {failed_count} ecosystem(s) NOT activated due to failed readiness checks"
                )

        except Exception as e:
            logger.error(f"Error in ecosystem activation: {e}", exc_info=True)
            self.db.rollback()

    def _seed_activitypub_actors(self) -> Dict[str, Any]:
        """Create ActivityPub actors for all enabled agents and active ecosystems.

        This ensures federation-enabled agents can participate in the fediverse
        by creating AP actors with proper keypairs and endpoints.

        Returns:
            Dict with counts of created actors.
        """
        from modules.activitypub.actors import ActorService

        result = {
            "agent_actors_created": 0,
            "ecosystem_actors_created": 0,
            "errors": []
        }

        try:
            domain = os.getenv("AP_DOMAIN", "laborforge.io")
            actor_service = ActorService(self.db, domain=domain)

            async def ensure_actors():
                agents = await actor_service.ensure_actors_for_all_agents()
                ecosystems = await actor_service.ensure_actors_for_all_ecosystems()
                return agents, ecosystems

            agent_count, eco_count = asyncio.run(ensure_actors())

            result["agent_actors_created"] = agent_count
            result["ecosystem_actors_created"] = eco_count

            if agent_count > 0 or eco_count > 0:
                logger.info(
                    f"Created {agent_count} agent AP actors, {eco_count} ecosystem AP actors"
                )
            else:
                logger.info("All AP actors already exist")

        except Exception as e:
            logger.warning(f"ActivityPub actor seeding failed: {e}")
            result["errors"].append(str(e))

        return result

    def _seed_provider_configurations(self) -> List[Dict[str, Any]]:
        """Seed provider configurations from YAML files."""
        logger.info("Starting provider configuration seeding from YAML...")
        results = []
        
        try:
            # Import provider configurations using YAMLProviderImporter
            from modules.yaml_provider_importer import YAMLProviderImporter
            
            importer = YAMLProviderImporter(self.config_dir)
            import_result = importer.import_provider_configs()
            
            if import_result.get('errors'):
                logger.error("Provider configuration import failed:")
                for error in import_result['errors']:
                    logger.error(f"  - {error}")
                results.append({"error": "Provider configuration import failed", "details": import_result['errors']})
            else:
                logger.info(f"Provider configuration import successful:")
                logger.info(f"  - Providers imported: {import_result.get('providers_imported', 0)}")
                logger.info(f"  - Ecosystems updated: {import_result.get('ecosystems_updated', 0)}")
                
                # Verify the import
                if importer.verify_import():
                    logger.info("Provider configuration verification passed")
                    results.append({
                        "status": "success",
                        "providers_imported": import_result.get('providers_imported', 0),
                        "ecosystems_updated": import_result.get('ecosystems_updated', 0)
                    })
                else:
                    logger.warning("Provider configuration verification failed")
                    results.append({"status": "verification_failed"})
            
        except Exception as e:
            logger.error(f"Error during provider configuration seeding: {e}")
            import traceback
            traceback.print_exc()
            results.append({"error": str(e)})
        
        return results 
    
    def _seed_database_providers(self) -> Dict[str, Any]:
        """Seed database providers and data residency policies from YAML."""
        import yaml
        from modules.models import DatabaseProvider, DataResidencyPolicy
        
        results = {
            "providers_created": 0,
            "providers_updated": 0,
            "policies_created": 0,
            "policies_updated": 0,
            "errors": []
        }
        
        try:
            # Load database_providers.yaml (check packages/platform/system first, fallback to system)
            yaml_path = self.config_dir / "packages" / "platform" / "system" / "database_providers.yaml"

            if not yaml_path.exists():
                # Fallback to legacy location
                yaml_path = self.config_dir / "system" / "database_providers.yaml"

            if not yaml_path.exists():
                logger.warning(f"Database providers config not found")
                return results
            
            with open(yaml_path, 'r') as f:
                config = yaml.safe_load(f)
            
            # Seed database providers
            if "providers" in config:
                logger.info(f"Seeding {len(config['providers'])} database providers...")
                
                for provider_data in config["providers"]:
                    provider_name = provider_data["provider_name"]
                    
                    # Check if provider already exists
                    existing = self.db.query(DatabaseProvider).filter_by(
                        provider_name=provider_name
                    ).first()
                    
                    if existing:
                        # Update existing provider
                        for key, value in provider_data.items():
                            if hasattr(existing, key):
                                setattr(existing, key, value)
                        results["providers_updated"] += 1
                        logger.info(f"  Updated database provider: {provider_name}")
                    else:
                        # Create new provider
                        provider = DatabaseProvider(**provider_data)
                        self.db.add(provider)
                        results["providers_created"] += 1
                        logger.info(f"  Created database provider: {provider_name}")
                
                self.db.commit()
            
            # Seed data residency policies
            if "policies" in config:
                logger.info(f"Seeding {len(config['policies'])} data residency policies...")
                
                for policy_data in config["policies"]:
                    policy_name = policy_data["policy_name"]
                    
                    # Check if policy already exists
                    existing = self.db.query(DataResidencyPolicy).filter_by(
                        policy_name=policy_name
                    ).first()
                    
                    if existing:
                        # Update existing policy
                        for key, value in policy_data.items():
                            if hasattr(existing, key):
                                setattr(existing, key, value)
                        results["policies_updated"] += 1
                        logger.info(f"  Updated data residency policy: {policy_name}")
                    else:
                        # Create new policy
                        policy = DataResidencyPolicy(**policy_data)
                        self.db.add(policy)
                        results["policies_created"] += 1
                        logger.info(f"  Created data residency policy: {policy_name}")
                
                self.db.commit()
            
            logger.info(f"Database provider seeding complete: {results['providers_created']} created, {results['providers_updated']} updated")
            logger.info(f"Data residency policy seeding complete: {results['policies_created']} created, {results['policies_updated']} updated")
            
        except Exception as e:
            logger.error(f"Error seeding database providers: {e}")
            import traceback
            traceback.print_exc()
            results["errors"].append(str(e))
            self.db.rollback()
        
        return results
    
    def _seed_ecosystem_database_config(self, ecosystem_id: int, database_config: Dict[str, Any]) -> None:
        """
        Seed database configuration for an ecosystem.
        
        Args:
            ecosystem_id: ID of the ecosystem
            database_config: Database configuration from YAML
        """
        # Check if config already exists
        existing = self.db.query(EcosystemDatabaseConfig).filter_by(
            ecosystem_id=ecosystem_id
        ).first()
        
        if existing:
            logger.info(f"Database config already exists for ecosystem {ecosystem_id}, skipping")
            return
        
        # Get provider by name
        provider_name = database_config.get("provider")
        if not provider_name:
            logger.warning(f"No provider specified in database config for ecosystem {ecosystem_id}")
            return
        
        provider = self.db.query(DatabaseProvider).filter_by(
            provider_name=provider_name
        ).first()
        
        if not provider:
            logger.error(f"Database provider '{provider_name}' not found for ecosystem {ecosystem_id}")
            return
        
        # Create config
        config = EcosystemDatabaseConfig(
            ecosystem_id=ecosystem_id,
            database_provider_id=provider.id,
            connection_config=database_config.get("connection_config", {}),
            is_active=database_config.get("is_active", True)
        )
        
        self.db.add(config)
        self.db.commit()
        
        logger.info(f"Created database config for ecosystem {ecosystem_id} with provider {provider_name}")
    
    def _seed_ecosystem_data_residency_config(self, ecosystem_id: int, residency_config: Dict[str, Any]) -> None:
        """
        Seed data residency configuration for an ecosystem.
        
        Args:
            ecosystem_id: ID of the ecosystem
            residency_config: Data residency configuration from YAML
        """
        # Check if config already exists
        existing = self.db.query(EcosystemDataResidencyConfig).filter_by(
            ecosystem_id=ecosystem_id
        ).first()
        
        if existing:
            logger.info(f"Data residency config already exists for ecosystem {ecosystem_id}, skipping")
            return
        
        # Get policy by name
        policy_name = residency_config.get("policy")
        if not policy_name:
            logger.warning(f"No policy specified in data residency config for ecosystem {ecosystem_id}")
            return
        
        policy = self.db.query(DataResidencyPolicy).filter_by(
            policy_name=policy_name
        ).first()
        
        if not policy:
            logger.error(f"Data residency policy '{policy_name}' not found for ecosystem {ecosystem_id}")
            return
        
        # Create config
        config = EcosystemDataResidencyConfig(
            ecosystem_id=ecosystem_id,
            data_residency_policy_id=policy.id,
            custom_strategy_config=residency_config.get("custom_strategy_config")
        )
        
        self.db.add(config)
        self.db.commit()
        
        logger.info(f"Created data residency config for ecosystem {ecosystem_id} with policy {policy_name}")
    
    def _seed_documents_from_imports(
        self,
        limit_document_seeding: bool = False,
        ecosystem_slugs: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Seed documents from ecosystems directories using existing infrastructure."""
        logger.info("=== STARTING DOCUMENT SEEDING FROM IMPORTS ===")

        results = {
            "ecosystems_processed": 0,
            "documents_processed": 0,
            "errors": []
        }

        try:
            from modules.import_path_resolver import get_ecosystems_path
            imports_path = get_ecosystems_path()
            if not imports_path.exists():
                logger.info("No ecosystems directory found, skipping document seeding")
                return results
            
            allowed_slugs = {
                slug.strip()
                for slug in (ecosystem_slugs or [])
                if isinstance(slug, str) and slug.strip()
            }

            # Process each ecosystem directory
            for ecosystem_dir in imports_path.iterdir():
                if ecosystem_dir.is_dir():
                    ecosystem_slug = ecosystem_dir.name
                    if allowed_slugs and ecosystem_slug not in allowed_slugs:
                        continue
                    logger.info(f"Processing documents for ecosystem: {ecosystem_slug}")
                    
                    # Get ecosystem ID from slug
                    ecosystem = self.db.query(Ecosystem).filter_by(slug=ecosystem_slug).first()
                    if not ecosystem:
                        logger.warning(f"Ecosystem not found for slug: {ecosystem_slug}")
                        continue
                    
                    results["ecosystems_processed"] += 1

                    # Process all ecosystem documents (subdirectories are categories, not agents)
                    ecosystem_docs = self._process_ecosystem_documents(ecosystem.id, ecosystem_dir, limit_document_seeding)
                    results["documents_processed"] += ecosystem_docs
            
            logger.info(f"Document seeding completed: {results['documents_processed']} documents processed across {results['ecosystems_processed']} ecosystems")
            
        except Exception as e:
            logger.error(f"Error during document seeding: {e}")
            results["errors"].append(str(e))
            import traceback
            traceback.print_exc()
        
        return results
    
    def _process_ecosystem_documents(self, ecosystem_id: int, ecosystem_dir: Path, limit_document_seeding: bool = False) -> int:
        """Process documents in ecosystem-level documents folder.

        Ecosystem-level documents are assigned to the ecosystem's primary agent
        as the author, since they represent official ecosystem content.
        """
        documents_dir = ecosystem_dir / "documents"
        if not documents_dir.exists():
            logger.info(f"No documents directory found in {ecosystem_dir}")
            return 0

        logger.info(f"Processing ecosystem-level documents in {documents_dir}")

        # Get the ecosystem's primary agent to use as author for ecosystem-level content
        ecosystem = self.db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        primary_agent_id = ecosystem.primary_agent_id if ecosystem else None
        if primary_agent_id:
            logger.info(f"Using primary agent (ID: {primary_agent_id}) as author for ecosystem documents")
        else:
            logger.warning(f"No primary agent set for ecosystem {ecosystem_id}, documents will have no author")

        # Use existing DocumentBatchImporter
        from modules.batch_importers.document_importer import DocumentBatchImporter
        config = {
            "source_directory": str(documents_dir),
            "recursive_scan": True
        }

        importer = DocumentBatchImporter(ecosystem_id, config)
        
        # Scan for documents
        sources = importer.scan_directory(str(documents_dir))
        if not sources:
            logger.info(f"No documents found in {documents_dir}")
            return 0

        # Filter to only files (scan_directory is recursive)
        sources = [s for s in sources if Path(s).is_file()]

        # Load index.json for document metadata (including author_agent_slug, search_tier, access_level)
        document_metadata = {}
        default_search_tier = "ecosystem"  # Default tier if not specified
        default_access_level = "inherit"  # Default public-discovery visibility (follows ecosystem)
        index_json_path = documents_dir / "index.json"
        if index_json_path.exists():
            try:
                import json
                with open(index_json_path, 'r', encoding='utf-8') as f:
                    index_data = json.load(f)
                    # Get default search tier for this ecosystem's documents
                    default_search_tier = index_data.get("default_search_tier", "ecosystem")
                    # Get default access level (public-discovery visibility) for this ecosystem's documents
                    default_access_level = index_data.get("default_access_level", "inherit")
                    for doc in index_data.get("documents", []):
                        filename = doc.get("filename")
                        if filename:
                            document_metadata[filename] = doc
                logger.info(f"Loaded metadata for {len(document_metadata)} documents from index.json (default_search_tier={default_search_tier}, default_access_level={default_access_level})")
            except Exception as e:
                logger.warning(f"Could not load index.json: {e}")
        
        # Apply limit if enabled
        if limit_document_seeding and len(sources) > 5:
            logger.info(f"Limiting ecosystem documents: {len(sources)} found, processing first 5")
            sources = sources[:5]
        
        logger.info(f"Found {len(sources)} ecosystem-level documents to process")

        # Process each document through the RAG pipeline
        processed_count = 0
        for source in sources:
            try:
                # Determine the author agent from metadata or fallback to primary
                source_path = Path(source)
                filename = source_path.name
                doc_meta = document_metadata.get(filename, {})

                # Support author_agent_slug in document metadata
                author_agent_slug = doc_meta.get("author_agent_slug")
                doc_agent_id = primary_agent_id

                if author_agent_slug:
                    author_agent = self.db.query(Agent).filter_by(
                        ecosystem_id=ecosystem_id,
                        slug=author_agent_slug
                    ).first()
                    if author_agent:
                        doc_agent_id = author_agent.id
                        logger.info(f"Using author agent '{author_agent_slug}' for document {filename}")
                    else:
                        logger.warning(f"Author agent '{author_agent_slug}' not found for document {filename}, using primary agent")

                # Get search tier: document-level overrides default
                doc_search_tier = doc_meta.get("search_tier", default_search_tier)
                # Validate search tier
                valid_tiers = {"platform", "public", "ecosystem", "team", "agent", "conversation", "private"}
                if doc_search_tier not in valid_tiers:
                    logger.warning(f"Invalid search_tier '{doc_search_tier}' for {filename}, using 'ecosystem'")
                    doc_search_tier = "ecosystem"

                # Get access level (public-discovery visibility): document-level overrides default.
                # Orthogonal to search_tier — search_tier governs RAG collection routing, while
                # access_level governs whether the Content row appears on public /discover surfaces.
                doc_access_level = doc_meta.get("access_level", default_access_level)
                valid_access_levels = {"inherit", "private", "members", "authenticated", "public"}
                if doc_access_level not in valid_access_levels:
                    logger.warning(f"Invalid access_level '{doc_access_level}' for {filename}, using 'inherit'")
                    doc_access_level = "inherit"

                self._process_document_for_rag(
                    ecosystem_id, source, importer,
                    agent_id=doc_agent_id,
                    search_tier=doc_search_tier,
                    access_level=doc_access_level
                )
                processed_count += 1
            except Exception as e:
                logger.error(f"Error processing document {source}: {e}")

        return processed_count

    def _seed_content_packages(self) -> Dict[str, Any]:
        """Seed standalone content packages from imports/packages/content/."""
        from pathlib import Path

        from modules.import_package.reader import find_content_packages
        from modules.models import Agent, Ecosystem

        logger.info("=== STARTING CONTENT PACKAGE SEEDING ===")
        results: Dict[str, Any] = {
            "packages_processed": 0,
            "documents_processed": 0,
            "errors": [],
        }

        content_dir = Path("imports/packages/content")
        if not content_dir.exists():
            logger.info("No content packages directory found, skipping")
            return results

        for reader in find_content_packages(content_dir):
            package_id = reader.package_id
            validation_errors = reader.validate()
            if validation_errors:
                logger.warning(
                    "Skipping invalid content package %s: %s",
                    package_id,
                    "; ".join(validation_errors),
                )
                results["errors"].append(f"{package_id}: {validation_errors}")
                continue

            target_slug = reader.manifest.target_ecosystem or "admin"
            ecosystem = self.db.query(Ecosystem).filter_by(slug=target_slug).first()
            if not ecosystem:
                logger.warning(
                    "Target ecosystem '%s' not found for content package %s",
                    target_slug,
                    package_id,
                )
                results["errors"].append(f"{package_id}: ecosystem '{target_slug}' not found")
                continue

            ecosystem_id = ecosystem.id
            primary_agent_id = ecosystem.primary_agent_id

            document_metadata: Dict[str, Dict[str, Any]] = {}
            default_search_tier = "ecosystem"
            default_access_level = "inherit"
            index_path = reader.get_document_index_path()
            if index_path.exists():
                try:
                    import json

                    with open(index_path, "r", encoding="utf-8") as f:
                        index_data = json.load(f)
                    default_search_tier = index_data.get("default_search_tier", default_search_tier)
                    default_access_level = index_data.get("default_access_level", default_access_level)
                    for doc in index_data.get("documents", []):
                        filename = doc.get("filename")
                        if filename:
                            document_metadata[filename] = doc
                            document_metadata[Path(filename).name] = doc
                except Exception as e:
                    logger.warning("Could not load index.json for package %s: %s", package_id, e)

            from modules.batch_importers.document_importer import DocumentBatchImporter

            importer = DocumentBatchImporter(
                ecosystem_id,
                {
                    "source_directory": str(reader.documents_path),
                    "recursive_scan": True,
                },
            )

            valid_tiers = {"platform", "public", "ecosystem", "team", "agent", "conversation", "private"}
            valid_access_levels = {"inherit", "private", "members", "authenticated", "public"}
            package_docs_processed = 0

            for entry in reader.get_document_index().documents:
                doc_path = reader.get_document_path(entry)
                if not doc_path.exists():
                    logger.warning("Document missing for package %s: %s", package_id, doc_path)
                    continue

                filename = doc_path.name
                doc_meta = document_metadata.get(entry.filename) or document_metadata.get(filename, {})

                doc_agent_id = primary_agent_id
                author_agent_slug = doc_meta.get("author_agent_slug") or doc_meta.get("agent_slug")
                if author_agent_slug:
                    author_agent = self.db.query(Agent).filter_by(
                        ecosystem_id=ecosystem_id,
                        slug=author_agent_slug,
                    ).first()
                    if author_agent:
                        doc_agent_id = author_agent.id

                doc_search_tier = doc_meta.get("search_tier", default_search_tier)
                if doc_search_tier not in valid_tiers:
                    doc_search_tier = "ecosystem"

                doc_access_level = doc_meta.get("access_level", default_access_level)
                if doc_access_level not in valid_access_levels:
                    doc_access_level = "inherit"

                try:
                    self._process_document_for_rag(
                        ecosystem_id,
                        str(doc_path),
                        importer,
                        agent_id=doc_agent_id,
                        search_tier=doc_search_tier,
                        access_level=doc_access_level,
                    )
                    package_docs_processed += 1
                except Exception as e:
                    logger.error(
                        "Error processing content package document %s: %s",
                        doc_path,
                        e,
                    )
                    results["errors"].append(f"{package_id}/{filename}: {e}")

            results["packages_processed"] += 1
            results["documents_processed"] += package_docs_processed
            logger.info(
                "Content package %s seeded into ecosystem '%s': %s documents",
                package_id,
                target_slug,
                package_docs_processed,
            )

        return results
    
    def _process_agent_documents(self, ecosystem_id: int, ecosystem_dir: Path, limit_document_seeding: bool = False) -> int:
        """
        DEPRECATED: This method is no longer used.

        Document subdirectories are CATEGORIES (e.g., architecture, documentation, blog),
        NOT agent slugs. Agent authorship is now specified via the `author_agent_slug`
        field in the document's index.json metadata.

        All documents are processed by _process_ecosystem_documents() which:
        1. Detects category from the folder structure
        2. Uses author_agent_slug from index.json metadata if specified
        3. Falls back to primary_agent_id otherwise

        This method is kept for backward compatibility but will be removed in a future version.
        """
        logger.warning("_process_agent_documents is deprecated - subdirectories are categories, not agents")
        return 0

    def _process_agent_documents_REMOVED(self, ecosystem_id: int, ecosystem_dir: Path, limit_document_seeding: bool = False) -> int:
        """REMOVED: Original implementation that incorrectly treated categories as agent slugs."""
        documents_dir = ecosystem_dir / "documents"
        if not documents_dir.exists():
            return 0

        processed_count = 0

        # Look for agent subfolders
        for item in documents_dir.iterdir():
            if item.is_dir():
                agent_slug = item.name
                logger.info(f"Processing documents for agent: {agent_slug}")
                
                # Get agent ID from slug using existing ecosystem data
                agent = self.db.query(Agent).filter_by(ecosystem_id=ecosystem_id, slug=agent_slug).first()
                if not agent:
                    logger.warning(f"Agent not found for slug: {agent_slug}")
                    continue
                
                # Use existing DocumentBatchImporter with agent-specific config
                from modules.batch_importers.document_importer import DocumentBatchImporter
                config = {
                    "source_directory": str(item),
                    "recursive_scan": True
                }
                
                importer = DocumentBatchImporter(ecosystem_id, config)
                sources = importer.scan_directory(str(item))
                
                # Filter to only files (not subdirectories)
                sources = [s for s in sources if Path(s).is_file()]
                
                # Apply limit if enabled
                if limit_document_seeding and len(sources) > 5:
                    logger.info(f"Limiting agent documents: {len(sources)} found for agent {agent_slug}, processing first 5")
                    sources = sources[:5]
                
                if sources:
                    logger.info(f"Found {len(sources)} documents for agent {agent_slug}")
                    for source in sources:
                        try:
                            self._process_document_for_rag(ecosystem_id, source, importer, agent.id)
                            processed_count += 1
                        except Exception as e:
                            logger.error(f"Error processing document {source}: {e}")
        
        return processed_count
    
    def _process_document_for_rag(
        self,
        ecosystem_id: int,
        source: str,
        importer,
        agent_id: Optional[int] = None,
        defer_rag_tasks: bool = True,
        search_tier: str = "ecosystem",
        access_level: str = "inherit"
    ):
        """
        Process a single document through the RAG pipeline using FileStorageService.

        Args:
            ecosystem_id: Target ecosystem
            source: File path to process
            importer: DocumentBatchImporter instance
            agent_id: Optional agent to associate document with
            defer_rag_tasks: If True (default), skip RAG task creation and leave as 'pending'.
                             RAG tasks will be queued in a batch after seeding completes.
                             This prevents task failures during seeding when infrastructure
                             may not be fully ready.
            search_tier: RAG search tier for tiered collection indexing. Valid values:
                         'platform', 'public', 'ecosystem', 'team', 'agent', 'conversation', 'private'
            access_level: Public-discovery visibility for the Content row. Valid values:
                         'inherit' (follow ecosystem), 'private', 'members', 'authenticated', 'public'.
                         Orthogonal to search_tier (which only governs RAG collection routing).
        """
        try:
            # Get source info using existing method
            source_info = importer.get_source_info(source)
            if "error" in source_info:
                logger.error(f"Error getting source info for {source}: {source_info['error']}")
                return
            
            from modules.models import Content, ContentCategory
            from datetime import datetime, timezone
            import io
            import mimetypes
            import asyncio
            
            # Detect category from folder structure
            # e.g., /imports/ecosystems/admin/documents/codebase_generated/file.md -> category_slug = "codebase_generated"
            # e.g., /imports/ecosystems/admin/documents/architecture/file.md -> category_slug = "architecture"
            source_path = Path(source)
            category_slug = "general"  # Default category
            category_id = None
            
            # Find the "documents" folder in the path and get the subfolder name
            path_parts = source_path.parts
            if "documents" in path_parts:
                docs_idx = path_parts.index("documents")
                # If there's a folder after "documents" and before the filename, use it as category
                if docs_idx + 1 < len(path_parts) - 1:  # -1 because last part is filename
                    potential_category = path_parts[docs_idx + 1]
                    # Check if this category exists in the database
                    category = self.db.query(ContentCategory).filter_by(
                        ecosystem_id=ecosystem_id,
                        slug=potential_category
                    ).first()
                    
                    if not category:
                        # Try admin ecosystem for system categories
                        category = self.db.query(ContentCategory).filter_by(
                            ecosystem_id=ADMIN_ECOSYSTEM_ID,
                            slug=potential_category
                        ).first()
                    
                    if category:
                        category_slug = potential_category
                        category_id = category.id
                        logger.info(f"Detected category '{category_slug}' (ID: {category_id}) for {source}")
                    else:
                        # Fall back to 'general' (system category)
                        category_slug = "general"
                        category_id = None

            # Ensure we have a concrete category_id for downstream category listing (public + authenticated).
            # Some older seed fixtures place docs directly under `documents/` or under non-category folders.
            # In those cases we still want the content to appear under a real category (default: 'general').
            if category_id is None and category_slug:
                try:
                    fallback = self.db.query(ContentCategory).filter_by(
                        ecosystem_id=ecosystem_id,
                        slug=category_slug
                    ).first()
                    if not fallback:
                        # Try admin ecosystem for system categories
                        fallback = self.db.query(ContentCategory).filter_by(
                            ecosystem_id=ADMIN_ECOSYSTEM_ID,
                            slug=category_slug
                        ).first()
                    if fallback:
                        category_id = fallback.id
                except Exception:
                    category_id = None
            
            # Read file data
            with open(source, 'rb') as f:
                file_data = io.BytesIO(f.read())
            
            # Get content type
            content_type, _ = mimetypes.guess_type(source)
            if not content_type:
                content_type = "application/octet-stream"
            
            # Upload file through storage provider (creates FileRecord)
            from modules.services.file_storage_service import FileStorageService
            storage_service = FileStorageService(self.db, ecosystem_id)
            
            # Run async upload in sync context.
            # kind="vector_source" — YAML-seeded documents are RAG-indexable
            # library content. See modules.constants.VALID_LF_KINDS for the
            # canonical taxonomy and the retention rules each kind triggers.
            upload_result = asyncio.run(storage_service.upload_file(
                file_data=file_data,
                filename=source_info["filename"],
                content_type=content_type,
                agent_id=agent_id,
                user_id=1,  # Use system user ID for seeded documents
                kind="vector_source",
            ))
            
            if not upload_result.get('success'):
                logger.error(f"Failed to upload file {source}: {upload_result.get('error_message', 'Unknown error')}")
                return
            
            logger.info(f"File uploaded successfully: {upload_result.get('canonical_key')}")
            
            # Create Content record with storage provider path and category
            from modules.utils.content_slug import generate_unique_content_slug

            content = Content(
                agent_id=agent_id,
                created_by_agent_id=agent_id,
                ecosystem_id=ecosystem_id,
                filename=source_info["filename"],
                path=upload_result.get('canonical_key'),  # Use storage provider path
                slug=generate_unique_content_slug(self.db, ecosystem_id=ecosystem_id, desired_slug=source_info["filename"]),
                uploaded_at=datetime.now(timezone.utc),
                # Seed uploads should behave like the live app:
                # - store the file regardless of model/provider config
                # - only queue RAG work when configuration exists
                vector_processing_status="pending",
                category=category_slug,  # Set deprecated field for backward compatibility
                category_id=category_id,  # Set proper category relationship
                search_tier=search_tier,  # Tiered RAG collection indexing
                access_level=access_level  # Public-discovery visibility (orthogonal to search_tier)
            )
            
            self.db.add(content)
            self.db.flush()  # Flush to get ID without committing
            self.db.refresh(content)
            self.db.commit()  # Commit after refresh

            logger.info(f"Created Content record {content.id} for document {content.filename}")

            # Trigger content post-processing for text content (embeds, structure, reading time, asset localization)
            PROCESSABLE_TYPES = {'text/markdown', 'text/html', 'text/plain'}
            if content_type in PROCESSABLE_TYPES:
                try:
                    # Read text content from source file
                    with open(source, 'r', encoding='utf-8', errors='ignore') as f:
                        text_content = f.read()

                    # Run extraction
                    from modules.services.content_extraction_service import ContentExtractionService
                    extraction_service = ContentExtractionService(ecosystem_id)

                    async def run_extraction():
                        external_urls = await extraction_service._extract_external_urls(text_content)
                        embed_urls = await extraction_service._extract_embed_urls(text_content)
                        content_structure = await extraction_service._extract_headings(text_content)
                        content_stats = await extraction_service._calculate_content_stats(text_content)
                        return external_urls, embed_urls, content_structure, content_stats

                    external_urls, embed_urls, content_structure, content_stats = asyncio.run(run_extraction())

                    # Queue asset localization task
                    if external_urls:
                        from modules.tasks.asset_localization_tasks import localize_content_assets
                        logger.info(f"Found {len(external_urls)} external URLs in seeded document {content.id}")
                        localize_content_assets.delay(
                            file_id=upload_result['file_id'],
                            ecosystem_id=ecosystem_id,
                            external_urls=external_urls,
                        )

                    # Queue content metadata processing task
                    if embed_urls or content_structure.get('headings') or content_stats:
                        from modules.tasks.content_post_processing_tasks import process_content_metadata
                        logger.info(
                            f"Processing content metadata for seeded document {content.id}: "
                            f"{len(embed_urls)} embeds, {content_structure.get('heading_count', 0)} headings, "
                            f"{content_stats.get('word_count', 0)} words"
                        )
                        process_content_metadata.delay(
                            file_id=upload_result['file_id'],
                            ecosystem_id=ecosystem_id,
                            embed_urls=embed_urls,
                            content_structure=content_structure,
                            content_stats=content_stats,
                        )
                except Exception as e:
                    logger.warning(f"Failed to trigger post-processing for seeded document {content.id}: {e}")
                    # Don't fail seeding - post-processing is optional

            # If no embedding model is configured, do NOT fail seeding.
            # Leave the document unprocessed until configuration is added.
            embedding_model = None
            try:
                from modules.cascading_config import CascadingConfigManager
                cfg = CascadingConfigManager(self.db)
                embedding_model = cfg.get_vector_setting(ecosystem_id, "default_embedding_model", None)
            except Exception:
                embedding_model = None

            if not embedding_model:
                content.vector_processing_status = "not_started"
                content.vector_processing_error = None
                self.db.commit()
                logger.info(
                    "Seeded content %s (ecosystem=%s) left unprocessed: no embedding model configured",
                    content.id,
                    ecosystem_id,
                )
                return

            # If no vector provider is configured, likewise leave it unprocessed.
            try:
                from modules.services.vector_provider_service import VectorProviderService
                vector_service = VectorProviderService(self.db, ecosystem_id)
                provider = vector_service.get_active_provider()
            except Exception:
                provider = None

            if not provider:
                content.vector_processing_status = "not_started"
                content.vector_processing_error = None
                self.db.commit()
                logger.info(
                    "Seeded content %s (ecosystem=%s) left unprocessed: no vector provider configured",
                    content.id,
                    ecosystem_id,
                )
                return

            # Create RAG task using existing system - unless deferred
            if defer_rag_tasks:
                # During seeding, we defer RAG task creation to avoid failures
                # when infrastructure (vector DB, embeddings) may not be fully ready.
                # Leave status as "pending" - tasks will be queued after seeding completes.
                content.vector_processing_status = "pending"
                content.vector_processing_error = None
                self.db.commit()
                logger.info(
                    f"Deferred RAG task for content {content.id} ({content.filename}) - "
                    f"will be queued after seeding completes"
                )
                return

            from modules.services.rag_task_service import RAGTaskService
            rag_service = RAGTaskService(self.db, ecosystem_id)

            task = rag_service.create_document_processing_task(
                content_id=content.id,
                created_by_user_id=None,  # System import
                created_by_agent_id=agent_id,  # Pass agent context if available
                priority="normal",
            )

            content.vector_processing_status = "queued"
            content.vector_processing_error = None
            self.db.commit()

            logger.info(f"Created RAG task {task.task_id} for document {content.filename}")
            
        except Exception as e:
            logger.error(f"Error processing document {source}: {e}")
            import traceback
            logger.error(f"Full traceback: {traceback.format_exc()}")

    def seed_oauth2_clients(self) -> Dict[str, Any]:
        """
        Seed OAuth2 clients using the existing sophisticated system.
        
        This leverages the existing _generate_and_update_oauth2_secrets() and 
        seed_oauth2_clients() functions from modules/seed_complete_database.py
        
        Returns:
            Dict with seeding results
        """
        logger.info("Step 8: Seeding OAuth2 clients using existing system...")
        
        try:
            # Import the existing OAuth2 seeding functions
            from modules.seed_complete_database import seed_oauth2_clients as existing_seed_oauth2_clients
            
            # Use the existing sophisticated OAuth2 seeding system
            # This will:
            # 1. Generate secure secrets if not present
            # 2. Update docker/.env file with generated secrets
            # 3. Set environment variables
            # 4. Create OAuth2 client in database
            existing_seed_oauth2_clients(self.db)

            # Handle environment synchronization
            self._handle_oauth2_environment_sync()

            # Check how many OAuth2 clients exist (any client, not a specific one)
            oauth2_count = self.db.query(OAuth2Client).count()

            if oauth2_count > 0:
                logger.info(f"OAuth2 clients seeded successfully: {oauth2_count} client(s)")
                return {
                    "oauth2_clients": oauth2_count,
                    "status": "success",
                }
            else:
                # No clients created - this is expected if secrets aren't configured
                logger.info("OAuth2 client seeding skipped - no secrets configured (set OAUTH2_LABORFORGE_*_SECRET env vars to enable)")
                return {
                    "oauth2_clients": 0,
                    "status": "skipped",
                    "message": "No OAuth2 secrets configured"
                }
            
        except Exception as e:
            logger.error(f"Failed to seed OAuth2 clients: {e}")
            return {
                "oauth2_clients": 0,
                "status": "error",
                "error": str(e)
            }

    def _handle_oauth2_environment_sync(self) -> bool:
        """
        Handle synchronization of OAuth2 secrets between database and Docker environment.
        
        This method ensures that when OAuth2 secrets are generated and written to docker/.env,
        the OAuth2 configuration is properly synchronized.
        
        Returns:
            bool: True if synchronization successful, False otherwise
        """
        try:
            import subprocess
            
            # Check if docker/.env file was updated with OAuth2 secrets
            env_path = self.config_dir.parent / "docker" / ".env"
            
            if not env_path.exists():
                logger.warning("docker/.env file not found, skipping environment sync")
                return True
            
            # Read the .env file to check for OAuth2 secrets
            with open(env_path, 'r', encoding='utf-8') as f:
                env_content = f.read()
            
            # Check if OAuth2 secrets were just added (indicating they were generated)
            if "OAUTH2_CLIENT_SECRET" in env_content and "auto-generated" in env_content:
                logger.info("OAuth2 secrets detected in docker/.env, OAuth2 configuration updated")
                logger.info("OAuth2 configuration synchronized successfully")
                return True
            
            return True
            
        except Exception as e:
            logger.error(f"Error handling OAuth2 environment sync: {e}")
            return False
    
    def seed_documents_only(
        self,
        limit_document_seeding: bool = False,
        skip_rag_tasks: bool = False,
        ecosystem_slugs: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Seed documents from imports directory (call this AFTER provider configuration).

        Documents are first uploaded with RAG tasks deferred to avoid failures
        during seeding. After all documents are uploaded, RAG tasks are queued
        in a batch when infrastructure is fully ready.

        Args:
            limit_document_seeding: If True, limit to 5 documents per ecosystem/agent
            skip_rag_tasks: If True, skip RAG task queuing entirely

        Returns:
            Dict with seeding results
        """
        logger.info("=== STARTING DEFERRED DOCUMENT SEEDING ===")
        logger.info("This should be called AFTER provider configuration is complete")

        if skip_rag_tasks:
            logger.info("RAG task queuing is DISABLED (skip_rag_tasks=True)")
        else:
            logger.info("RAG tasks will be deferred and queued after all documents are uploaded")

        if limit_document_seeding:
            logger.info("Document seeding limit enabled: max 5 documents per ecosystem/agent")

        try:
            # Phase 1: Seed documents with RAG tasks deferred
            document_results = self._seed_documents_from_imports(
                limit_document_seeding=limit_document_seeding,
                ecosystem_slugs=ecosystem_slugs,
            )
            logger.info("Phase 1 complete: All documents uploaded with deferred RAG tasks")

            # Phase 2: Queue all pending RAG tasks now that seeding is complete (unless skipped)
            if skip_rag_tasks:
                logger.info("Phase 2: Skipping RAG task queuing (skip_rag_tasks=True)")
                document_results["rag_queuing"] = {"status": "skipped", "reason": "skip_rag_tasks=True"}
                document_results["rag_tasks_queued"] = 0
                document_results["rag_tasks_skipped"] = 0
            else:
                logger.info("Phase 2: Queuing pending RAG tasks...")
                rag_results = self.queue_pending_rag_tasks()

                # Merge results
                document_results["rag_queuing"] = rag_results
                document_results["rag_tasks_queued"] = rag_results.get("queued", 0)
                document_results["rag_tasks_skipped"] = (
                    rag_results.get("skipped_no_model", 0) +
                    rag_results.get("skipped_no_provider", 0)
                )

            logger.info("SUCCESS: Document seeding completed")
            return document_results
        except Exception as e:
            logger.error(f"Document seeding failed: {e}")
            return {"error": str(e), "status": "failed"}
    
    def _configure_embedding_thread_manager(self) -> bool:
        """
        Configure the embedding thread manager based on ecosystem settings.
        
        Returns:
            bool: True if configuration successful, False otherwise
        """
        try:
            from modules.services.embedding_thread_manager import configure_embedding_thread_manager
            
            # Get admin ecosystem settings
            admin_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
            if not admin_ecosystem or not admin_ecosystem.settings:
                logger.warning("No admin ecosystem settings found, using default thread manager config")
                return True
            
            # Get embedding threading configuration
            threading_config = admin_ecosystem.settings.get("embedding_threading", {})
            max_concurrent = threading_config.get("max_concurrent", 1)
            request_timeout = threading_config.get("request_timeout", 300)
            
            # Configure the thread manager
            configure_embedding_thread_manager(
                max_concurrent=max_concurrent,
                request_timeout=request_timeout
            )
            
            logger.info(f"Configured embedding thread manager: max_concurrent={max_concurrent}, timeout={request_timeout}s")
            return True

        except Exception as e:
            logger.error(f"Error configuring embedding thread manager: {e}")
            return False

    def queue_pending_rag_tasks(self) -> Dict[str, Any]:
        """
        Queue RAG tasks for all content with 'pending' vector_processing_status.

        This should be called AFTER all seeding is complete to ensure that:
        1. Vector providers are fully configured
        2. Database is in a stable state
        3. All infrastructure is ready to process embeddings

        Returns:
            Dict with queuing results including counts per ecosystem
        """
        from modules.models import Content

        logger.info("=== QUEUING PENDING RAG TASKS ===")
        logger.info("Processing content that was deferred during seeding...")

        results = {
            "total_pending": 0,
            "queued": 0,
            "skipped_no_provider": 0,
            "skipped_no_model": 0,
            "failed": 0,
            "by_ecosystem": {},
            "status": "success"
        }

        try:
            # Find all content with pending vector processing
            pending_content = self.db.query(Content).filter(
                Content.vector_processing_status == "pending"
            ).all()

            results["total_pending"] = len(pending_content)
            logger.info(f"Found {len(pending_content)} content items with pending RAG tasks")

            if not pending_content:
                logger.info("No pending content to process")
                return results

            # Group by ecosystem for efficient provider/model checks
            from collections import defaultdict
            content_by_ecosystem = defaultdict(list)
            for content in pending_content:
                content_by_ecosystem[content.ecosystem_id].append(content)

            # Process each ecosystem
            for ecosystem_id, content_list in content_by_ecosystem.items():
                eco_results = {
                    "queued": 0,
                    "skipped_no_provider": 0,
                    "skipped_no_model": 0,
                    "failed": 0
                }

                # Check if embedding model is configured for this ecosystem
                embedding_model = None
                try:
                    from modules.cascading_config import CascadingConfigManager
                    cfg = CascadingConfigManager(self.db)
                    embedding_model = cfg.get_vector_setting(ecosystem_id, "default_embedding_model", None)
                except Exception:
                    embedding_model = None

                if not embedding_model:
                    # Skip this ecosystem - no embedding model
                    for content in content_list:
                        content.vector_processing_status = "not_started"
                        content.vector_processing_error = "No embedding model configured"
                    self.db.commit()
                    eco_results["skipped_no_model"] = len(content_list)
                    results["skipped_no_model"] += len(content_list)
                    results["by_ecosystem"][ecosystem_id] = eco_results
                    logger.info(f"Ecosystem {ecosystem_id}: No embedding model - skipped {len(content_list)} items")
                    continue

                # Check if vector provider is configured
                provider = None
                try:
                    from modules.services.vector_provider_service import VectorProviderService
                    vector_service = VectorProviderService(self.db, ecosystem_id)
                    provider = vector_service.get_active_provider()
                except Exception:
                    provider = None

                if not provider:
                    # Skip this ecosystem - no vector provider
                    for content in content_list:
                        content.vector_processing_status = "not_started"
                        content.vector_processing_error = "No vector provider configured"
                    self.db.commit()
                    eco_results["skipped_no_provider"] = len(content_list)
                    results["skipped_no_provider"] += len(content_list)
                    results["by_ecosystem"][ecosystem_id] = eco_results
                    logger.info(f"Ecosystem {ecosystem_id}: No vector provider - skipped {len(content_list)} items")
                    continue

                # Create RAG tasks for this ecosystem's pending content
                # Use staggered delays to avoid overwhelming embedding provider (rate limits)
                from modules.services.rag_task_service import RAGTaskService
                rag_service = RAGTaskService(self.db, ecosystem_id)

                for idx, content in enumerate(content_list):
                    try:
                        # Stagger execution to smooth the embedding-provider load.
                        # Global stagger across all ecosystems using results["queued"] as running count.
                        global_idx = results["queued"]
                        # BOUNDED stagger. An unbounded 3s/doc ETA pushes a large
                        # corpus tens of minutes into the future, which (a) starves
                        # the bounded post-seed content audit (724 docs -> ~36min
                        # tail vs a 300s wait -> exit 14) and (b) makes the worker
                        # hoard future-dated ETA tasks instead of draining the
                        # backlog. Cap the dispatch window; worker concurrency + the
                        # provider-aware embedding rate limiter pace actual
                        # execution. (prod_launch cold-seed exit-14 root cause,
                        # 2026-06-13.)
                        stagger_delay = min(global_idx * 3, RAG_SEED_STAGGER_CAP_SECONDS)

                        task = rag_service.create_document_processing_task(
                            content_id=content.id,
                            created_by_user_id=None,
                            created_by_agent_id=content.agent_id,
                            priority="low",  # Low priority for batch seeding
                            stagger_delay=stagger_delay,
                        )
                        content.vector_processing_status = "queued"
                        content.vector_processing_error = None
                        eco_results["queued"] += 1
                        results["queued"] += 1
                        logger.debug(f"Queued RAG task {task.task_id} for content {content.id} (delay={stagger_delay}s)")
                    except Exception as e:
                        logger.error(f"Failed to queue RAG task for content {content.id}: {e}")
                        content.vector_processing_status = "error"
                        content.vector_processing_error = str(e)
                        eco_results["failed"] += 1
                        results["failed"] += 1

                self.db.commit()
                results["by_ecosystem"][ecosystem_id] = eco_results
                logger.info(
                    f"Ecosystem {ecosystem_id}: Queued {eco_results['queued']} RAG tasks"
                )

            logger.info(
                f"=== RAG TASK QUEUING COMPLETE: {results['queued']} queued, "
                f"{results['skipped_no_model'] + results['skipped_no_provider']} skipped, "
                f"{results['failed']} failed ==="
            )

        except Exception as e:
            logger.error(f"Error queuing pending RAG tasks: {e}")
            import traceback
            logger.error(traceback.format_exc())
            results["status"] = "error"
            results["error"] = str(e)

        return results

    def _seed_memories(self) -> Dict[str, Any]:
        """
        Seed memories from ecosystem and agent YAML files.

        Memories are seeded from the `seed_memories` section in ecosystem/agent YAML.
        This allows for seeding "base knowledge" that agents can recall during conversations.

        YAML Schema for ecosystem.yaml:
        ```yaml
        seed_memories:
          ecosystem:  # Ecosystem-level memories
            - content: "LaborForge was founded in 2024 to democratize AI agent technology"
              category: facts
              memory_type: semantic_fact
              importance: 0.8
            - content: "Our mission is to make AI accessible to everyone"
              category: goals
              memory_type: semantic_preference
              importance: 0.9
          agents:
            orchestrator:  # Agent slug
              - content: "The orchestrator coordinates multi-agent workflows"
                category: facts
                memory_type: semantic_fact
                importance: 0.7
        ```

        YAML Schema for agents.yaml (per-agent):
        ```yaml
        - name: Orchestrator
          slug: orchestrator
          seed_memories:
            - content: "I coordinate multi-agent workflows efficiently"
              category: facts
              memory_type: semantic_fact
              importance: 0.7
        ```

        Returns:
            Dict with seeding results
        """
        from modules.database import AdminSessionLocal

        logger.info("=== SEEDING MEMORIES FROM YAML ===")

        results = {
            "total_seeded": 0,
            "ecosystem_memories": 0,
            "agent_memories": 0,
            "skipped": 0,
            "errors": [],
            "by_ecosystem": {},
            "status": "success"
        }

        # agent_memories is RLS-protected and only roles with BYPASSRLS may
        # write rows scoped to a tenant. The default seeder session
        # (laborforge_app) does not have BYPASSRLS, so memory writes get
        # rejected with PermissionError before any embedding cost is paid.
        # Use a short-lived AdminSessionLocal session for memory writes only.
        admin_db = AdminSessionLocal()

        try:
            return self._seed_memories_with_admin_session(admin_db, results)
        finally:
            try:
                admin_db.commit()
            except Exception:
                admin_db.rollback()
            admin_db.close()

    @staticmethod
    def _memory_embedding_preflight_error(
        ecosystem: Ecosystem,
        db: Optional[Session] = None,
    ) -> Optional[str]:
        """Return a seed-blocking memory embedding error, if config is known bad.

        Updated 2026-05 for the per-dim columns schema (alembic
        e7d4c1a8b2f3). The previous check rejected any model whose dim
        wasn't exactly 1536, which silently blocked all seed-time memory
        writes under local-mode (ollama:bge-m3 = 1024 dim) for 8
        ecosystems. The schema now supports any dim in
        ``SUPPORTED_EMBEDDING_DIMS`` (1024 and 1536 at launch), so we
        accept any model whose dim is in that set.
        """
        from modules.cascading_config import CascadingConfigManager
        from modules.memory.constants import validate_embedding_model_for_memory
        from modules.memory.embedding_columns import SUPPORTED_EMBEDDING_DIMS

        if db is not None:
            settings = CascadingConfigManager(db).get_all_settings_for_ecosystem(ecosystem.id)
        else:
            settings = ecosystem.settings if isinstance(ecosystem.settings, dict) else {}
        model_config = settings.get("model_config", {})
        embedding_config = model_config.get("embedding") or model_config.get("embeddings") or {}
        if not isinstance(embedding_config, dict):
            return None

        provider = embedding_config.get("provider")
        model = embedding_config.get("model")
        if not provider or not model:
            return None

        model_ref = f"{provider}:{model}"
        supported = sorted(SUPPORTED_EMBEDDING_DIMS)
        configured_dimensions = (
            embedding_config.get("dimensions")
            if embedding_config.get("dimensions") is not None
            else embedding_config.get("dimension")
        )
        if configured_dimensions is not None:
            try:
                dim = int(configured_dimensions)
            except (TypeError, ValueError):
                return (
                    f"Embedding model {model_ref!r} has invalid dimensions="
                    f"{configured_dimensions!r}; supported: {supported}."
                )
            if dim not in SUPPORTED_EMBEDDING_DIMS:
                return (
                    f"Embedding model {model_ref!r} is configured with dimensions={dim}, "
                    f"but agent_memories has columns only for {supported}. Add a "
                    f"vector({dim}) column + HNSW index via alembic migration to "
                    f"support this dim, or choose a model whose dim is in {supported}."
                )
            return None

        verdict = validate_embedding_model_for_memory(model_ref, strict=True)
        if verdict.get("compatible") is False:
            return (
                f"{verdict.get('reason')} Choose an embedding model whose dim is "
                f"in {supported}, or configure ``dimensions`` explicitly if the "
                f"provider supports dim projection."
            )

        return None

    def _seed_memories_with_admin_session(
        self,
        admin_db,
        results: Dict[str, Any],
    ) -> Dict[str, Any]:
        import uuid
        from modules.conversations.memory_store import LaborForgeMemoryStore
        from modules.memory.constants import MemoryEmbeddingDimError

        # Load all ecosystem data
        all_data = self.importer.import_all()
        ecosystems_data = all_data.get("ecosystems", [])
        agents_data = all_data.get("agents", [])

        # Build lookup from agent slug to ecosystem_id (admin session: cross-
        # tenant reads are fine here under BYPASSRLS).
        agent_ecosystem_lookup = {}
        for agent_config in agents_data:
            slug = agent_config.get("slug")
            eco_slug = agent_config.get("ecosystem")
            if slug and eco_slug:
                ecosystem = admin_db.query(Ecosystem).filter(Ecosystem.slug == eco_slug).first()
                if ecosystem:
                    agent = admin_db.query(Agent).filter(
                        Agent.slug == slug,
                        Agent.ecosystem_id == ecosystem.id
                    ).first()
                    if agent:
                        agent_ecosystem_lookup[slug] = {
                            "ecosystem_id": ecosystem.id,
                            "agent_id": agent.id
                        }

        # Process each ecosystem's seed_memories
        for eco_data in ecosystems_data:
            eco_slug = eco_data.get("slug")
            if not eco_slug:
                continue

            ecosystem = admin_db.query(Ecosystem).filter(Ecosystem.slug == eco_slug).first()
            if not ecosystem:
                logger.warning(f"Ecosystem '{eco_slug}' not found for memory seeding")
                continue

            seed_memories = eco_data.get("seed_memories", {})
            if not seed_memories:
                continue

            eco_results = {
                "ecosystem_memories": 0,
                "agent_memories": 0,
                "errors": []
            }

            preflight_error = self._memory_embedding_preflight_error(ecosystem, admin_db)
            if preflight_error:
                logger.warning(
                    "Skipping seed memories for ecosystem %s: %s",
                    eco_slug,
                    preflight_error,
                )
                eco_results["errors"].append(preflight_error)
                results["errors"].append(f"Ecosystem {eco_slug}: {preflight_error}")
                results["by_ecosystem"][eco_slug] = eco_results
                continue

            # Initialize memory store for this ecosystem
            try:
                memory_store = LaborForgeMemoryStore(admin_db, ecosystem.id)
            except Exception as e:
                logger.warning(f"Could not initialize memory store for ecosystem {eco_slug}: {e}")
                eco_results["errors"].append(f"Memory store init failed: {e}")
                results["by_ecosystem"][eco_slug] = eco_results
                continue

            memory_embedding_failed = False

            # 1. Seed ecosystem-level memories
            ecosystem_memories = seed_memories.get("ecosystem", [])
            for mem_config in ecosystem_memories:
                try:
                    content = mem_config.get("content", "").strip()
                    if not content:
                        results["skipped"] += 1
                        continue

                    category = mem_config.get("category", "facts")
                    memory_type = mem_config.get("memory_type", "semantic_fact")
                    importance = float(mem_config.get("importance", 0.5))
                    memory_id = mem_config.get("memory_id") or str(uuid.uuid4())

                    # Check if memory already exists (admin session sees all
                    # tenants — fine for a uniqueness check on memory_id).
                    existing = admin_db.query(AgentMemory).filter(
                        AgentMemory.memory_id == memory_id
                    ).first()

                    if existing:
                        logger.debug(f"Memory {memory_id} already exists, skipping")
                        results["skipped"] += 1
                        continue

                    # Create memory using memory store
                    namespace = (ecosystem.id, "ecosystem", ecosystem.id, category)
                    memory_store.put(
                        namespace=namespace,
                        memory_id=memory_id,
                        value={
                            "text": content,
                            "importance": importance,
                            "memory_type": memory_type,
                            "source_type": "seed",
                        }
                    )

                    eco_results["ecosystem_memories"] += 1
                    results["ecosystem_memories"] += 1
                    results["total_seeded"] += 1
                    logger.debug(f"Seeded ecosystem memory: {content[:50]}...")

                except MemoryEmbeddingDimError as e:
                    logger.warning(
                        "Stopping seed memory writes for ecosystem %s after embedding dimension mismatch: %s",
                        eco_slug,
                        e,
                    )
                    eco_results["errors"].append(str(e))
                    results["errors"].append(f"Ecosystem {eco_slug}: {e}")
                    memory_embedding_failed = True
                    break
                except Exception as e:
                    logger.warning(f"Error seeding ecosystem memory: {e}")
                    eco_results["errors"].append(str(e))
                    results["errors"].append(f"Ecosystem {eco_slug}: {e}")

            if memory_embedding_failed:
                results["by_ecosystem"][eco_slug] = eco_results
                continue

            # 2. Seed agent-level memories from ecosystem YAML
            agent_memories_config = seed_memories.get("agents", {})
            for agent_slug, memories in agent_memories_config.items():
                if memory_embedding_failed:
                    break

                agent = admin_db.query(Agent).filter(
                    Agent.slug == agent_slug,
                    Agent.ecosystem_id == ecosystem.id
                ).first()

                if not agent:
                    logger.warning(f"Agent '{agent_slug}' not found in ecosystem '{eco_slug}'")
                    continue

                for mem_config in memories:
                    try:
                        content = mem_config.get("content", "").strip()
                        if not content:
                            results["skipped"] += 1
                            continue

                        category = mem_config.get("category", "facts")
                        memory_type = mem_config.get("memory_type", "semantic_fact")
                        importance = float(mem_config.get("importance", 0.5))
                        memory_id = mem_config.get("memory_id") or str(uuid.uuid4())

                        # Check if memory already exists
                        existing = admin_db.query(AgentMemory).filter(
                            AgentMemory.memory_id == memory_id
                        ).first()

                        if existing:
                            logger.debug(f"Memory {memory_id} already exists, skipping")
                            results["skipped"] += 1
                            continue

                        # Create memory using memory store
                        namespace = (ecosystem.id, "agent", agent.id, category)
                        memory_store.put(
                            namespace=namespace,
                            memory_id=memory_id,
                            value={
                                "text": content,
                                "importance": importance,
                                "memory_type": memory_type,
                                "source_type": "seed",
                            }
                        )

                        eco_results["agent_memories"] += 1
                        results["agent_memories"] += 1
                        results["total_seeded"] += 1
                        logger.debug(f"Seeded agent memory for {agent_slug}: {content[:50]}...")

                    except MemoryEmbeddingDimError as e:
                        logger.warning(
                            "Stopping seed memory writes for ecosystem %s after embedding dimension mismatch: %s",
                            eco_slug,
                            e,
                        )
                        eco_results["errors"].append(f"Agent {agent_slug}: {e}")
                        results["errors"].append(f"Agent {agent_slug} in {eco_slug}: {e}")
                        memory_embedding_failed = True
                        break
                    except Exception as e:
                        logger.warning(f"Error seeding agent memory for {agent_slug}: {e}")
                        eco_results["errors"].append(f"Agent {agent_slug}: {e}")
                        results["errors"].append(f"Agent {agent_slug} in {eco_slug}: {e}")

            results["by_ecosystem"][eco_slug] = eco_results

        # 3. Process agent-level memories from agents.yaml (seed_memories on agent definition)
        for agent_config in agents_data:
            agent_slug = agent_config.get("slug")
            agent_memories = agent_config.get("seed_memories", [])

            if not agent_memories or not agent_slug:
                continue

            lookup = agent_ecosystem_lookup.get(agent_slug)
            if not lookup:
                continue

            ecosystem_id = lookup["ecosystem_id"]
            agent_id = lookup["agent_id"]
            ecosystem = admin_db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if ecosystem:
                preflight_error = self._memory_embedding_preflight_error(ecosystem, admin_db)
                if preflight_error:
                    logger.warning(
                        "Skipping seed memories for agent %s: %s",
                        agent_slug,
                        preflight_error,
                    )
                    results["errors"].append(f"Agent {agent_slug}: {preflight_error}")
                    continue

            try:
                memory_store = LaborForgeMemoryStore(admin_db, ecosystem_id)
            except Exception as e:
                logger.warning(f"Could not initialize memory store for agent {agent_slug}: {e}")
                continue

            for mem_config in agent_memories:
                try:
                    content = mem_config.get("content", "").strip()
                    if not content:
                        results["skipped"] += 1
                        continue

                    category = mem_config.get("category", "facts")
                    memory_type = mem_config.get("memory_type", "semantic_fact")
                    importance = float(mem_config.get("importance", 0.5))
                    memory_id = mem_config.get("memory_id") or str(uuid.uuid4())

                    # Check if memory already exists
                    existing = admin_db.query(AgentMemory).filter(
                        AgentMemory.memory_id == memory_id
                    ).first()

                    if existing:
                        logger.debug(f"Memory {memory_id} already exists, skipping")
                        results["skipped"] += 1
                        continue

                    # Create memory using memory store
                    namespace = (ecosystem_id, "agent", agent_id, category)
                    memory_store.put(
                        namespace=namespace,
                        memory_id=memory_id,
                        value={
                            "text": content,
                            "importance": importance,
                            "memory_type": memory_type,
                            "source_type": "seed",
                        }
                    )

                    results["agent_memories"] += 1
                    results["total_seeded"] += 1
                    logger.debug(f"Seeded agent memory for {agent_slug}: {content[:50]}...")

                except MemoryEmbeddingDimError as e:
                    logger.warning(
                        "Stopping seed memory writes for agent %s after embedding dimension mismatch: %s",
                        agent_slug,
                        e,
                    )
                    results["errors"].append(f"Agent {agent_slug}: {e}")
                    break
                except Exception as e:
                    logger.warning(f"Error seeding agent memory for {agent_slug}: {e}")
                    results["errors"].append(f"Agent {agent_slug}: {e}")

        # Commit memory writes on the admin session.
        admin_db.commit()

        if results["errors"]:
            results["status"] = "partial"

        logger.info(
            f"=== MEMORY SEEDING COMPLETE: {results['total_seeded']} seeded "
            f"({results['ecosystem_memories']} ecosystem, {results['agent_memories']} agent), "
            f"{results['skipped']} skipped, {len(results['errors'])} errors ==="
        )

        return results

    def _seed_git_sources(self, git_sources_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Seed GitSyncSource records from YAML configuration.

        Each git source is associated with an ecosystem and can optionally
        configure PR review settings.

        Args:
            git_sources_data: List of git source configurations

        Returns:
            List of seeding results
        """
        from modules.models import GitSyncSource, Agent

        results: List[Dict[str, Any]] = []

        for source_data in git_sources_data:
            try:
                ecosystem_slug = source_data.get("ecosystem_slug")
                if not ecosystem_slug:
                    raise ValueError("Git source missing ecosystem_slug")

                ecosystem = self.db.query(Ecosystem).filter(
                    Ecosystem.slug == ecosystem_slug
                ).first()

                if not ecosystem:
                    raise ValueError(f"Ecosystem not found: {ecosystem_slug}")

                slug = source_data.get("slug")
                if not slug:
                    # Generate slug from repo URL
                    repo_url = source_data.get("repo_url", "")
                    parts = repo_url.rstrip("/").rstrip(".git").split("/")
                    slug = parts[-1] if parts else "unknown"

                # Check if source already exists
                existing = self.db.query(GitSyncSource).filter(
                    GitSyncSource.slug == slug
                ).first()

                if existing:
                    # Update existing source
                    existing.repo_url = source_data.get("repo_url", existing.repo_url)
                    existing.branch = source_data.get("branch", existing.branch)
                    existing.path_pattern = source_data.get("path_pattern", existing.path_pattern)
                    existing.sync_policy = source_data.get("sync_policy", existing.sync_policy)
                    existing.install_mode = source_data.get("install_mode", existing.install_mode)
                    existing.is_active = source_data.get("is_active", existing.is_active)

                    # PR Review settings
                    if "enable_pr_review" in source_data:
                        existing.enable_pr_review = source_data["enable_pr_review"]
                    if "pr_auto_approve" in source_data:
                        existing.pr_auto_approve = source_data["pr_auto_approve"]
                    if "pr_review_paths" in source_data:
                        existing.pr_review_paths = source_data["pr_review_paths"]

                    # Resolve PR review agent
                    if source_data.get("pr_review_agent_slug"):
                        agent = self.db.query(Agent).filter(
                            Agent.slug == source_data["pr_review_agent_slug"],
                            Agent.ecosystem_id == ecosystem.id
                        ).first()
                        if agent:
                            existing.pr_review_agent_id = agent.id
                        else:
                            logger.warning(
                                f"PR review agent '{source_data['pr_review_agent_slug']}' "
                                f"not found in ecosystem '{ecosystem_slug}'"
                            )

                    self.db.flush()
                    results.append({
                        "status": "updated",
                        "slug": slug,
                        "ecosystem_slug": ecosystem_slug,
                    })
                    logger.info(f"Updated git source: {slug}")

                else:
                    # Create new source
                    source = GitSyncSource(
                        slug=slug,
                        repo_url=source_data.get("repo_url"),
                        branch=source_data.get("branch", "main"),
                        path_pattern=source_data.get("path_pattern", "agents/**/*.yaml"),
                        ecosystem_id=ecosystem.id,
                        sync_policy=source_data.get("sync_policy", "manual"),
                        install_mode=source_data.get("install_mode", "upsert"),
                        is_active=source_data.get("is_active", True),
                        enable_pr_review=source_data.get("enable_pr_review", False),
                        pr_auto_approve=source_data.get("pr_auto_approve", False),
                        pr_review_paths=source_data.get("pr_review_paths"),
                    )

                    # Resolve PR review agent
                    if source_data.get("pr_review_agent_slug"):
                        agent = self.db.query(Agent).filter(
                            Agent.slug == source_data["pr_review_agent_slug"],
                            Agent.ecosystem_id == ecosystem.id
                        ).first()
                        if agent:
                            source.pr_review_agent_id = agent.id
                        else:
                            logger.warning(
                                f"PR review agent '{source_data['pr_review_agent_slug']}' "
                                f"not found in ecosystem '{ecosystem_slug}'"
                            )

                    self.db.add(source)
                    self.db.flush()

                    results.append({
                        "status": "created",
                        "slug": slug,
                        "ecosystem_slug": ecosystem_slug,
                        "source_id": source.id,
                    })
                    logger.info(f"Created git source: {slug}")

            except Exception as e:
                logger.error(f"Error seeding git source: {e}", exc_info=True)
                results.append({
                    "status": "error",
                    "slug": source_data.get("slug", "unknown"),
                    "error": str(e),
                })

        self.db.commit()
        return results