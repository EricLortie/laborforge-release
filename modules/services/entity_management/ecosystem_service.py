"""
Ecosystem Service - Unified CRUD operations for ecosystems.

Provides a single entry point for ecosystem creation, updates, and deletion
that can be used by YAML seeding, API endpoints, and MCP tools.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from slugify import slugify
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from modules.models import Ecosystem, Agent
from modules.permissions.access_policy import (
    ECOSYSTEM_ACCESS_DEFAULTS,
    ECOSYSTEM_INTERACTION_DEFAULTS,
)
from modules.services.entity_management.base import BaseEntityService
from modules.services.entity_management.types import (
    CallerContext,
    EntityResult,
    UpdateMode,
)
from modules.services.entity_management.settings_merge import (
    deep_merge_dicts,
    apply_settings_patch,
    merge_settings_from_yaml,
    SETTINGS_TO_SYNC,
    TOP_LEVEL_TO_SETTINGS,
)

logger = logging.getLogger(__name__)


# Fields that trigger versioning when changed
SIGNIFICANT_FIELDS = [
    "name", "system_prompt", "ecosystem_prompt",
    "access_level", "is_active", "settings",
    "interaction_policy", "a2a_enabled",
]

# Fields ignored in change detection
IGNORE_FIELDS = ["updated_at", "view_count", "interaction_count", "fork_count"]


class EcosystemService(BaseEntityService):
    """
    Service for ecosystem CRUD operations.

    Provides unified methods for creating, updating, and deleting ecosystems
    that work consistently across YAML seeding, API, and MCP code paths.
    """

    def __init__(
        self,
        db: Session,
        user_id: Optional[int] = None,
        skip_versioning: bool = False,
        skip_lifecycle_hooks: bool = False,
        auto_commit: bool = True,
        caller: Optional[CallerContext] = None,
        system_bootstrap: bool = False,
    ):
        """
        Initialize the ecosystem service.

        Args:
            db: SQLAlchemy database session
            user_id: User ID for audit trail
            skip_versioning: Skip version creation (for seeding)
            skip_lifecycle_hooks: Skip post-create/update hooks --
                summary trigger, baseline-job provisioning, provider
                cache invalidation. Import + seed paths pass True
                because the package/YAML already brings those side
                effects through its own seeding flow.
            auto_commit: Automatically commit transactions
            caller: Identity of the principal driving the write. When
                provided, ``create`` refuses non-system callers entirely
                (only system agents and superusers may create ecosystems)
                and ``update`` / ``delete`` refuse cross-tenant writes.
            system_bootstrap: Trusted-bootstrap exemption from the
                ``ecosystem_management.creation_enabled`` gate (seeder /
                import only). See
                ``BaseEntityService._refuse_disabled_creation``.
        """
        super().__init__(
            db=db,
            user_id=user_id,
            skip_versioning=skip_versioning,
            skip_lifecycle_hooks=skip_lifecycle_hooks,
            auto_commit=auto_commit,
            caller=caller,
            system_bootstrap=system_bootstrap,
        )

    def _run_post_create_hooks(self, ecosystem) -> None:
        """Fire the post-create side effects that REST API + MCP
        callers expect. Gated by ``skip_lifecycle_hooks``.

        Currently:
          - ``trigger_summary_if_needed`` -- auto-summarization queue
          - ``initialize_new_ecosystem`` -- baseline job provisioning

        Both are wrapped so that a hook failure WARNs but does not
        roll back the ecosystem itself. Matches the original
        api/admin.py:156-176 behavior exactly.
        """
        if self.skip_lifecycle_hooks:
            return
        try:
            from modules.services.summary_trigger_service import (
                trigger_summary_if_needed,
            )

            trigger_summary_if_needed(
                db=self.db,
                subject_type="ecosystem",
                subject_id=ecosystem.id,
                ecosystem_id=ecosystem.id,
                user_id=self.user_id,
                event="create",
            )
        except Exception as exc:
            logger.warning(
                "trigger_summary_if_needed failed for ecosystem %s: %s",
                ecosystem.id, exc,
            )
        try:
            from modules.services.ecosystem_initialization_service import (
                initialize_new_ecosystem,
            )

            init_result = initialize_new_ecosystem(self.db, ecosystem.id)
            logger.info("Ecosystem initialization: %s", init_result)
        except Exception as exc:
            logger.warning(
                "initialize_new_ecosystem failed for ecosystem %s: %s",
                ecosystem.id, exc,
            )
        try:
            from modules.conversations.bootstrap_orchestrator import (
                bootstrap_active_ecosystems,
            )

            bootstrap_active_ecosystems(self.db)
        except Exception as exc:
            logger.warning(
                "bootstrap_active_ecosystems failed after creating %s: %s",
                ecosystem.slug, exc,
            )

        # Activity-readiness parity with the seed: a runtime-created tenant starts
        # provisioning so ambient autonomous work stays gated until it converges
        # (executable + content vectorized + onboarding done); the beat sweep
        # flips it to active once ready. Marked AFTER the setup hooks above so
        # their synchronous bootstrap/init work runs unimpeded (no deadlock). The
        # admin control plane (id=1) is never provisioning. See
        # docs/architecture/ACTIVITY_READINESS_GATE.md.
        try:
            from modules.constants import ADMIN_ECOSYSTEM_ID
            from modules.services.activity_readiness import mark_ecosystem_provisioning

            if ecosystem.id != ADMIN_ECOSYSTEM_ID:
                mark_ecosystem_provisioning(
                    self.db, ecosystem.id, slug=ecosystem.slug, source="create"
                )
                logger.info(
                    "Ecosystem %s marked provisioning (activity-readiness gate)",
                    ecosystem.slug,
                )
                from modules.launch.lifecycle import mark_ecosystem_create_convergence

                mark_ecosystem_create_convergence(
                    self.db, ecosystem.id, slug=ecosystem.slug
                )
        except Exception as exc:
            logger.warning(
                "mark_ecosystem_provisioning failed for ecosystem %s: %s",
                ecosystem.id, exc,
            )

    def _run_post_update_hooks(
        self,
        ecosystem,
        changed_fields: List[str],
    ) -> None:
        """Fire the post-update side effects that REST API + MCP callers expect.

        Currently:
          - provider cache invalidation when ``settings`` changed
            (matches the inline _invalidate_provider_cache(ecosystem_id)
            call previously in api/admin.py:394-400)

        Gated by ``skip_lifecycle_hooks``; seed/import bypass.
        """
        if self.skip_lifecycle_hooks:
            return
        if "settings" in changed_fields or "model_config" in changed_fields:
            try:
                from modules.api.settings import _invalidate_provider_cache

                _invalidate_provider_cache(ecosystem_id=ecosystem.id)
            except Exception as exc:
                logger.warning(
                    "_invalidate_provider_cache failed for ecosystem %s: %s",
                    ecosystem.id, exc,
                )

    def create(
        self,
        name: str,
        slug: Optional[str] = None,
        canonical_id: Optional[str] = None,  # Cross-instance identity
        description: Optional[str] = None,
        system_prompt: Optional[str] = None,
        ecosystem_prompt: Optional[str] = None,
        logo_url: Optional[str] = None,
        cover_photo_url: Optional[str] = None,
        website_url: Optional[str] = None,
        contact_email: Optional[str] = None,
        settings: Optional[Dict[str, Any]] = None,
        model_config: Optional[Dict[str, Any]] = None,
        default_tools: Optional[List[str]] = None,
        system_agent_default_tools: Optional[List[str]] = None,
        default_jobs: Optional[List[str]] = None,
        system_agent_default_jobs: Optional[List[str]] = None,
        is_active: bool = True,
        primary_agent_id: Optional[int] = None,
        # Access policy fields
        listed: bool = False,
        indexable: bool = False,
        featured: bool = False,
        is_platform: bool = False,
        verified: bool = False,
        access_level: str = "private",
        access_config: Optional[Dict[str, Any]] = None,
        interaction_policy: Optional[Dict[str, Any]] = None,
        rate_limits: Optional[Dict[str, Any]] = None,
        # Forking
        fork_policy: str = "disabled",
        attribution_required: bool = True,
        commercial_use_allowed: bool = False,
        forked_from_id: Optional[int] = None,
        # Discovery
        tags: Optional[List[str]] = None,
        categories: Optional[List[str]] = None,
        # Analytics
        ga_measurement_id: Optional[str] = None,
        # A2A
        a2a_enabled: bool = True,
        a2a_public_discovery: bool = False,
        a2a_public_agent_ids: Optional[List[int]] = None,
        a2a_allowed_ecosystems: Optional[List[str]] = None,
        a2a_require_auth: bool = True,
        # Federation
        ap_federation_enabled: bool = True,
        ap_default_visibility: str = "public",
        # Content partnerships
        content_partner_ecosystems: Optional[List[str]] = None,
    ) -> EntityResult:
        """
        Create a new ecosystem.

        Args:
            name: Ecosystem name (required)
            slug: URL-safe identifier (auto-generated if not provided)
            description: Ecosystem description
            system_prompt: Global system prompt for all agents
            ecosystem_prompt: Default prompt for agents
            logo_url: URL to ecosystem logo
            cover_photo_url: URL to cover photo/banner
            website_url: Ecosystem website
            contact_email: Contact email
            settings: Ecosystem settings dictionary
            default_tools: Default tools for all agents
            system_agent_default_tools: Additional tools for system agents
            is_active: Whether ecosystem is active
            primary_agent_id: Primary agent ID
            listed: Appears in search/browse
            indexable: Allow search engine indexing
            featured: Highlighted in discovery
            is_system: Core platform ecosystem
            verified: Official/verified badge
            access_level: Access level (private, public, etc.)
            access_config: Access configuration
            interaction_policy: Interaction policy
            rate_limits: Rate limit configuration
            fork_policy: Fork policy (disabled, with_attribution, open)
            attribution_required: Whether attribution is required
            commercial_use_allowed: Whether commercial use is allowed
            forked_from_id: Source ecosystem ID if forked
            tags: Tags for categorization
            categories: Categories
            ga_measurement_id: Google Analytics ID
            a2a_enabled: Enable A2A agent discovery
            a2a_public_discovery: Allow cross-ecosystem discovery
            a2a_public_agent_ids: Publicly discoverable agent IDs
            a2a_allowed_ecosystems: Allowed ecosystem slugs for discovery
            a2a_require_auth: Require auth for discovery
            ap_federation_enabled: Enable ActivityPub federation
            ap_default_visibility: Default visibility

        Returns:
            EntityResult with created ecosystem or error
        """
        try:
            # Validate required fields
            if not name or not str(name).strip():
                return EntityResult.failure("name is required")

            clean_name = str(name).strip()

            # Multi-tenancy guard: ecosystem creation is platform-level.
            # Only system agents and superusers may create ecosystems --
            # tenant agents cannot spawn new tenants from chat. Trusted
            # internal paths (seeders, importers) pass ``caller=None``
            # and skip the check.
            refuse_error = self._refuse_platform_creation("ecosystem")
            if refuse_error:
                return EntityResult.failure(refuse_error)

            # Creation gate: the single chokepoint shared with the REST
            # create endpoints (api/auth.py, api/admin.py) + MCP
            # create_ecosystem tool. Ecosystem creation is platform-scoped,
            # so it reads the admin ecosystem's cascaded
            # ``ecosystem_management.creation_enabled``. Trusted bootstrap
            # (seeder/import) is exempt.
            from modules.constants import ADMIN_ECOSYSTEM_ID

            disabled_error = self._refuse_disabled_creation(
                "ecosystem_management", "ecosystem", ADMIN_ECOSYSTEM_ID
            )
            if disabled_error:
                return EntityResult.failure(disabled_error)

            # Generate slug
            final_slug = slugify(slug) if slug else self._generate_unique_slug(
                Ecosystem, clean_name, "ecosystem"
            )

            # Check for existing name
            existing_name = self.db.query(Ecosystem).filter(
                Ecosystem.name == clean_name
            ).first()
            if existing_name:
                return EntityResult.failure(
                    f"Ecosystem name '{clean_name}' already exists"
                )

            # Check for existing slug
            existing_slug = self.db.query(Ecosystem).filter(
                Ecosystem.slug == final_slug
            ).first()
            if existing_slug:
                return EntityResult.failure(
                    f"Ecosystem slug '{final_slug}' already exists"
                )

            # Validate primary agent exists
            if primary_agent_id is not None:
                primary_agent = self.db.query(Agent).filter(
                    Agent.id == primary_agent_id
                ).first()
                if not primary_agent:
                    return EntityResult.failure(
                        f"Primary agent {primary_agent_id} not found"
                    )

            # Validate forked_from exists
            if forked_from_id is not None:
                forked = self.db.query(Ecosystem).filter(
                    Ecosystem.id == forked_from_id
                ).first()
                if not forked:
                    return EntityResult.failure(
                        f"Fork source ecosystem {forked_from_id} not found"
                    )

            # Build settings with defaults
            ecosystem_settings = self._build_default_settings(settings)

            # Merge model_config into settings
            if model_config and isinstance(model_config, dict):
                # Local-mode capture: on a local-models stack, an incoming
                # model_config may carry raw cloud entries (YAML defaults, a
                # REST/MCP update). Overlay it BEFORE persisting and BEFORE
                # deriving capability_models, so no door can re-poison the
                # routing layers with cloud rows. Passthrough when not local.
                from modules import local_models_overlay

                model_config = local_models_overlay.capture_model_config_write(
                    self.db, model_config
                )
                ecosystem_settings["model_config"] = model_config

                # Transform to capability_models format (flat strings)
                capability_models = {}
                for capability, config in model_config.items():
                    if isinstance(config, dict):
                        provider = config.get("provider")
                        model = config.get("model")
                        if provider and model:
                            capability_models[capability] = f"{provider}:{model}"

                if capability_models:
                    ecosystem_settings["capability_models"] = capability_models

            # Build access config with defaults
            final_access_config = {**ECOSYSTEM_ACCESS_DEFAULTS}
            if access_config:
                final_access_config.update(access_config)

            # Build interaction policy with defaults
            final_interaction_policy = {**ECOSYSTEM_INTERACTION_DEFAULTS}
            if interaction_policy:
                final_interaction_policy.update(interaction_policy)

            # Create ecosystem
            ecosystem = Ecosystem(
                name=clean_name,
                slug=final_slug,
                canonical_id=canonical_id,
                description=description,
                system_prompt=system_prompt,
                ecosystem_prompt=ecosystem_prompt,
                logo_url=logo_url,
                cover_photo_url=cover_photo_url,
                website_url=website_url,
                contact_email=contact_email,
                settings=ecosystem_settings,
                default_tools=default_tools or [],
                system_agent_default_tools=system_agent_default_tools or [],
                default_jobs=default_jobs or [],
                system_agent_default_jobs=system_agent_default_jobs or [],
                is_active=is_active,
                primary_agent_id=primary_agent_id,
                # Access policy
                listed=listed,
                indexable=indexable,
                featured=featured,
                is_platform=is_platform,
                verified=verified,
                access_level=access_level,
                access_config=final_access_config,
                interaction_policy=final_interaction_policy,
                rate_limits=rate_limits or {"views_per_hour": 100, "chats_per_hour": 10},
                # Forking
                fork_policy=fork_policy,
                attribution_required=attribution_required,
                commercial_use_allowed=commercial_use_allowed,
                forked_from_id=forked_from_id,
                # Discovery
                tags=tags or [],
                categories=categories or [],
                # Analytics
                ga_measurement_id=ga_measurement_id,
                # A2A
                a2a_enabled=a2a_enabled,
                a2a_public_discovery=a2a_public_discovery,
                a2a_public_agent_ids=a2a_public_agent_ids or [],
                a2a_allowed_ecosystems=a2a_allowed_ecosystems or [],
                a2a_require_auth=a2a_require_auth,
                # Federation
                ap_federation_enabled=ap_federation_enabled,
                ap_default_visibility=ap_default_visibility,
                # Content partnerships
                content_partner_ecosystems=content_partner_ecosystems or [],
            )

            self.db.add(ecosystem)
            self.db.flush()
            self.db.refresh(ecosystem)

            logger.info(f"Created ecosystem: {ecosystem.name} (id: {ecosystem.id})")

            self._commit_if_auto()

            # Post-create side effects (summary trigger, baseline jobs).
            # See _run_post_create_hooks docstring -- gated by
            # skip_lifecycle_hooks so import/seed paths stay clean.
            self._run_post_create_hooks(ecosystem)

            # Create version
            version_id = None
            if not self.skip_versioning:
                from modules.services.entity_management.base import run_async_safe
                version_id = run_async_safe(
                    self._create_version("ecosystem", ecosystem.id, f"Created ecosystem: {ecosystem.name}")
                )

            return EntityResult.success_created(
                entity=ecosystem,
                version_id=version_id,
            )

        except Exception as e:
            logger.error(f"Error creating ecosystem {name}: {e}")
            self.db.rollback()
            return EntityResult.failure(str(e))

    def update(
        self,
        ecosystem_id: int,
        **fields,
    ) -> EntityResult:
        """
        Update an existing ecosystem.

        Args:
            ecosystem_id: ID of ecosystem to update
            **fields: Fields to update

        Returns:
            EntityResult with updated ecosystem or error
        """
        try:
            ecosystem = self.db.query(Ecosystem).filter(
                Ecosystem.id == ecosystem_id
            ).first()

            if not ecosystem:
                return EntityResult.failure(f"Ecosystem {ecosystem_id} not found")

            # Multi-tenancy guard: refuse cross-tenant ecosystem updates
            # from non-system callers. Tenants may update their own
            # ecosystem (e.g. primary agent editing the ecosystem's
            # display name or settings) but never another tenant's.
            scope_error = self._check_tenant_scope(ecosystem.id)
            if scope_error:
                return EntityResult.failure(scope_error)

            # Handle settings_patch separately
            settings_patch = fields.pop("settings_patch", None)
            if settings_patch:
                current_settings = ecosystem.settings or {}
                fields["settings"] = apply_settings_patch(current_settings, settings_patch)

            # Detect changes
            changed_fields = self._detect_changed_fields(ecosystem, fields, IGNORE_FIELDS)

            if not changed_fields:
                return EntityResult.success_no_change(ecosystem)

            # Apply updates
            for key, value in fields.items():
                if hasattr(ecosystem, key):
                    setattr(ecosystem, key, value)

            ecosystem.updated_at = datetime.now(timezone.utc)

            # Flag modified for JSONB columns
            if "settings" in fields:
                flag_modified(ecosystem, "settings")
            if "access_config" in fields:
                flag_modified(ecosystem, "access_config")
            if "interaction_policy" in fields:
                flag_modified(ecosystem, "interaction_policy")
            if "rate_limits" in fields:
                flag_modified(ecosystem, "rate_limits")

            self._commit_if_auto()
            self.db.refresh(ecosystem)

            # Create version if significant fields changed
            version_id = None
            significant_changes = [f for f in changed_fields if f in SIGNIFICANT_FIELDS]
            if significant_changes and not self.skip_versioning:
                from modules.services.entity_management.base import run_async_safe
                change_summary = f"Updated: {', '.join(significant_changes)}"
                version_id = run_async_safe(
                    self._create_version("ecosystem", ecosystem.id, change_summary)
                )

            logger.info(f"Updated ecosystem {ecosystem.name}: {', '.join(changed_fields)}")

            # Post-update side effects (provider cache invalidation, etc).
            # Gated by skip_lifecycle_hooks; see _run_post_update_hooks.
            self._run_post_update_hooks(ecosystem, changed_fields)

            return EntityResult.success_updated(
                entity=ecosystem,
                changed_fields=changed_fields,
                version_id=version_id,
            )

        except Exception as e:
            logger.error(f"Error updating ecosystem {ecosystem_id}: {e}")
            self.db.rollback()
            return EntityResult.failure(str(e))

    def delete(
        self,
        ecosystem_id: int,
        hard_delete: bool = False,
        cascade_agents: bool = False,
    ) -> EntityResult:
        """
        Delete or archive an ecosystem.

        Args:
            ecosystem_id: ID of ecosystem to delete
            hard_delete: If True, permanently delete; if False, archive (deactivate)
            cascade_agents: If True, also delete/archive agents

        Returns:
            EntityResult with deleted ecosystem or error
        """
        try:
            ecosystem = self.db.query(Ecosystem).filter(
                Ecosystem.id == ecosystem_id
            ).first()

            if not ecosystem:
                return EntityResult.failure(f"Ecosystem {ecosystem_id} not found")

            # Multi-tenancy guard: only system / superuser callers may
            # delete or archive an ecosystem. Tenants cannot delete
            # their own ecosystem from chat (that would be too easy a
            # foot-gun) -- a human admin must drive the deletion through
            # an authenticated REST path.
            refuse_error = self._refuse_platform_creation("ecosystem deletion")
            if refuse_error:
                return EntityResult.failure(refuse_error)

            warnings = []

            if cascade_agents:
                # Delete/archive all agents in the ecosystem
                agents = self.db.query(Agent).filter(
                    Agent.ecosystem_id == ecosystem_id
                ).all()

                for agent in agents:
                    if hard_delete:
                        self.db.delete(agent)
                    else:
                        agent.enabled = False
                        agent.lifecycle_status = "archived"
                        settings = agent.settings or {}
                        settings["disabled_by"] = "ecosystem_delete"
                        settings["disabled_reason"] = f"Ecosystem {ecosystem.name} was deleted"
                        agent.settings = settings
                        flag_modified(agent, "settings")

                warnings.append(f"{'Deleted' if hard_delete else 'Archived'} {len(agents)} agents")

            if hard_delete:
                self.db.delete(ecosystem)
                self._commit_if_auto()
                logger.info(f"Hard deleted ecosystem: {ecosystem.name} (id: {ecosystem_id})")
                return EntityResult.success_deleted(entity=None, warnings=warnings if warnings else None)
            else:
                # Soft delete (deactivate)
                ecosystem.is_active = False
                settings = ecosystem.settings or {}
                settings["deactivated_at"] = datetime.now(timezone.utc).isoformat()
                settings["deactivated_by"] = "delete"
                ecosystem.settings = settings
                flag_modified(ecosystem, "settings")

                self._commit_if_auto()
                logger.info(f"Deactivated ecosystem: {ecosystem.name} (id: {ecosystem_id})")
                return EntityResult.success_deleted(entity=ecosystem, warnings=warnings if warnings else None)

        except Exception as e:
            logger.error(f"Error deleting ecosystem {ecosystem_id}: {e}")
            self.db.rollback()
            return EntityResult.failure(str(e))

    def upsert_by_slug(
        self,
        slug: str,
        name: str,
        update_mode: UpdateMode = UpdateMode.SEED,
        settings_whitelist: Optional[List[str]] = None,
        **fields,
    ) -> EntityResult:
        """
        Create or update an ecosystem by slug.

        Args:
            slug: Ecosystem slug to find or create
            name: Ecosystem name
            update_mode: How to handle updates (seed, full, settings_only)
            settings_whitelist: Settings keys to sync (defaults to SETTINGS_TO_SYNC)
            **fields: Additional fields

        Returns:
            EntityResult with upserted ecosystem or error
        """
        try:
            final_slug = slugify(slug) if slug else slugify(name)

            existing = self.db.query(Ecosystem).filter(
                Ecosystem.slug == final_slug
            ).first()

            if not existing:
                # Create new ecosystem
                return self.create(name=name, slug=final_slug, **fields)

            # Update existing ecosystem based on mode
            if update_mode == UpdateMode.SEED:
                # Seed mode: update settings using whitelist
                update_fields = {}
                warnings = []

                # Set canonical_id if not already set
                if "canonical_id" in fields and fields["canonical_id"]:
                    if not existing.canonical_id:
                        existing.canonical_id = fields["canonical_id"]
                        update_fields["canonical_id"] = fields["canonical_id"]

                # Ensure settings exist
                if existing.settings is None:
                    existing.settings = {}

                # Handle model_config from fields
                model_config = fields.get("model_config")
                if model_config and isinstance(model_config, dict):
                    # Local-mode capture (same contract as the create path):
                    # overlay an incoming model_config before persisting and
                    # before deriving capability_models, so a post-seed update
                    # holding raw YAML/cloud config cannot re-poison the
                    # routing layers on a local stack. Root cause of the
                    # 2026-07-03 admin openrouter-embeddings incident.
                    from modules import local_models_overlay

                    model_config = local_models_overlay.capture_model_config_write(
                        self.db, model_config
                    )
                    existing.settings["model_config"] = model_config

                    # Transform to capability_models format
                    capability_models = {}
                    for capability, config in model_config.items():
                        if isinstance(config, dict):
                            provider = config.get("provider")
                            model = config.get("model")
                            if provider and model:
                                capability_models[capability] = f"{provider}:{model}"

                    if capability_models:
                        existing.settings["capability_models"] = capability_models

                    update_fields["settings"] = existing.settings

                # Handle yaml_settings using whitelist
                yaml_settings = fields.get("settings", {})
                if yaml_settings:
                    whitelist = settings_whitelist or SETTINGS_TO_SYNC
                    merged, updated_keys = merge_settings_from_yaml(
                        existing.settings, yaml_settings, whitelist
                    )
                    if updated_keys:
                        existing.settings = merged
                        update_fields["settings"] = existing.settings

                # Handle top-level to settings mappings
                for yaml_key, settings_key in TOP_LEVEL_TO_SETTINGS.items():
                    if yaml_key in fields and isinstance(fields[yaml_key], dict):
                        existing_value = existing.settings.get(settings_key, {})
                        if isinstance(existing_value, dict):
                            existing.settings[settings_key] = deep_merge_dicts(
                                existing_value, fields[yaml_key]
                            )
                        else:
                            existing.settings[settings_key] = fields[yaml_key]
                        update_fields["settings"] = existing.settings

                # Handle ga_measurement_id
                if "ga_measurement_id" in fields and fields["ga_measurement_id"]:
                    if existing.ga_measurement_id != fields["ga_measurement_id"]:
                        update_fields["ga_measurement_id"] = fields["ga_measurement_id"]

                # Sync is_platform flag (critical for credential cascading)
                if "is_platform" in fields:
                    if existing.is_platform != fields["is_platform"]:
                        existing.is_platform = fields["is_platform"]
                        update_fields["is_platform"] = fields["is_platform"]
                        logger.info(
                            f"Ecosystem {existing.slug}: is_platform -> {fields['is_platform']}"
                        )

                # Sync content_partner_ecosystems
                if "content_partner_ecosystems" in fields:
                    new_partners = fields["content_partner_ecosystems"] or []
                    current_partners = existing.content_partner_ecosystems or []
                    if new_partners != current_partners:
                        existing.content_partner_ecosystems = new_partners
                        update_fields["content_partner_ecosystems"] = new_partners
                        logger.info(
                            f"Ecosystem {existing.slug}: content_partner_ecosystems -> {new_partners}"
                        )

                if not update_fields:
                    return EntityResult.success_no_change(existing, warnings=warnings if warnings else None)

                # Apply updates
                for key, value in update_fields.items():
                    setattr(existing, key, value)

                if "settings" in update_fields:
                    flag_modified(existing, "settings")

                self._commit_if_auto()
                self.db.refresh(existing)

                return EntityResult.success_updated(
                    entity=existing,
                    changed_fields=list(update_fields.keys()),
                    warnings=warnings if warnings else None,
                )

            elif update_mode == UpdateMode.SETTINGS_ONLY:
                # Only update settings
                update_fields = {}
                if "settings" in fields:
                    update_fields["settings"] = fields["settings"]
                if "settings_patch" in fields:
                    update_fields["settings_patch"] = fields["settings_patch"]

                if not update_fields:
                    return EntityResult.success_no_change(existing)

                return self.update(existing.id, **update_fields)

            else:
                # Full mode: update all provided fields
                return self.update(existing.id, **fields)

        except Exception as e:
            logger.error(f"Error upserting ecosystem {slug}: {e}")
            self.db.rollback()
            return EntityResult.failure(str(e))

    def get_by_id(self, ecosystem_id: int) -> Optional[Ecosystem]:
        """Get ecosystem by ID."""
        return self.db.query(Ecosystem).filter(
            Ecosystem.id == ecosystem_id
        ).first()

    def get_by_slug(self, slug: str) -> Optional[Ecosystem]:
        """Get ecosystem by slug."""
        return self.db.query(Ecosystem).filter(
            Ecosystem.slug == slug
        ).first()

    def list(
        self,
        include_inactive: bool = False,
        include_system: bool = True,
        listed_only: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Ecosystem]:
        """
        List ecosystems.

        Args:
            include_inactive: Include inactive ecosystems
            include_system: Include system ecosystems
            listed_only: Only return listed ecosystems
            limit: Maximum results
            offset: Skip first N results

        Returns:
            List of ecosystems
        """
        query = self.db.query(Ecosystem)

        if not include_inactive:
            query = query.filter(Ecosystem.is_active == True)

        if not include_system:
            query = query.filter(Ecosystem.is_platform == False)

        if listed_only:
            query = query.filter(Ecosystem.listed == True)

        return query.order_by(Ecosystem.name).offset(offset).limit(limit).all()

    def _build_default_settings(
        self,
        settings: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Build ecosystem settings with defaults."""
        result = settings.copy() if settings else {}

        # Ensure typing indicator default
        try:
            ui = result.get("ui", {}) if isinstance(result.get("ui"), dict) else {}
            chat = ui.get("chat", {}) if isinstance(ui.get("chat"), dict) else {}
            typing = chat.get("typing_indicator", {}) if isinstance(chat.get("typing_indicator"), dict) else {}
            if "style" not in typing:
                typing["style"] = "dots_bubble"
            chat["typing_indicator"] = typing
            ui["chat"] = chat
            result["ui"] = ui
        except Exception:
            result["ui"] = {"chat": {"typing_indicator": {"style": "dots_bubble"}}}

        return result
