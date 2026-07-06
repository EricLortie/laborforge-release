"""
Agent Service - Unified CRUD operations for agents.

Provides a single entry point for agent creation, updates, and deletion
that can be used by YAML seeding, API endpoints, and MCP tools.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from slugify import slugify
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from modules.models import Agent, Ecosystem
from modules.permissions.access_policy import AGENT_ACCESS_DEFAULTS
from modules.services.entity_management.base import BaseEntityService
from modules.services.entity_management.types import (
    CallerContext,
    EntityResult,
    UpdateMode,
    MergeMode,
)
from modules.services.entity_management.settings_merge import (
    deep_merge_dicts,
    apply_settings_patch,
    merge_list_fields,
)
from modules.utils.text_normalization import normalize_yaml_prose

logger = logging.getLogger(__name__)


# Fields that trigger versioning when changed
SIGNIFICANT_FIELDS = [
    "persona", "instructions", "model", "provider",
    "capabilities", "tools", "memory_scope",
    "access_level", "chat_policy", "enabled",
]

# Fields ignored in change detection (updated automatically)
IGNORE_FIELDS = ["updated_at", "avatar_url"]


def resolve_text_generation_provider_model(
    text_gen_config: Optional[Dict[str, Any]],
) -> Tuple[Optional[str], Optional[str]]:
    """Return ``(provider, model)`` from a ``text_generation`` config dict.

    Handles both the legacy flat shape::

        text_generation:
          provider: openrouter
          model: deepseek/deepseek-v4-pro

    and the cascade shape introduced by PR #408::

        text_generation:
          primary:
            provider: openrouter
            model: deepseek/deepseek-v4-pro
          fallbacks:
            - {provider: openrouter, model: google/gemini-3.1-flash-lite}
            - ...

    Returns the **primary** (provider, model) pair; fallbacks are
    intentionally ignored at the seed/persistence layer — they're
    consumed at runtime by
    ``modules.providers.unified_model_resolver.resolve_with_fallbacks``,
    while the seeder only pins the primary on the agent row.

    Returns ``(None, None)`` for missing/unparseable inputs so callers
    can chain into a higher-priority source (per-agent override →
    ecosystem default).

    Pre-existing bug this closes
    ----------------------------
    Before this helper, ``agent_service.create()`` and the
    ``yaml_seeder`` fallback both did
    ``text_gen_config.get("provider")`` directly. After PR #408 moved
    every ecosystem and every per-agent override from the flat shape
    to the ``primary``/``fallbacks`` cascade, those lookups silently
    returned ``None``. Combined with SEED-mode upsert preserving
    falsy field values, ten admin agents (Curator, Ethicist,
    Ontologist, Toolbox, Mem, Philosopher, Robopsychologist,
    Summarizer, Bot, Alpha) stayed pinned to the legacy
    ``inclusionai/ling-2.6-flash`` rather than picking up their Tier 0
    (Sonnet 4.6) or Tier 2 (DeepSeek V4-flash) targets. Live
    confirmed on the 2026-05-23 reset.
    """
    if not isinstance(text_gen_config, dict):
        return None, None
    primary = text_gen_config.get("primary")
    if isinstance(primary, dict):
        provider = primary.get("provider") or None
        model = primary.get("model") or None
        return provider, model
    # Legacy flat shape — kept for backward compat with packages that
    # haven't been migrated to the cascade form. Both yaml_seeder and
    # this module previously assumed this shape exclusively, hence the
    # silent breakage when PR #408 nested everything under `primary`.
    provider = text_gen_config.get("provider") or None
    model = text_gen_config.get("model") or None
    return provider, model


class AgentService(BaseEntityService):
    """
    Service for agent CRUD operations.

    Provides unified methods for creating, updating, and deleting agents
    that work consistently across YAML seeding, API, and MCP code paths.
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        user_id: Optional[int] = None,
        skip_versioning: bool = False,
        skip_lifecycle_hooks: bool = False,
        auto_commit: bool = True,
        caller: Optional[CallerContext] = None,
        system_bootstrap: bool = False,
    ):
        """
        Initialize the agent service.

        Args:
            db: SQLAlchemy database session
            ecosystem_id: Target ecosystem ID (required for agent operations)
            user_id: User ID for audit trail
            skip_versioning: Skip version creation (for seeding)
            skip_lifecycle_hooks: Skip lifecycle hooks (consent workflow)
            auto_commit: Automatically commit transactions
            caller: Identity of the principal driving the write. When
                provided, the service refuses cross-tenant writes from
                non-system / non-superuser callers.
            system_bootstrap: Trusted-bootstrap exemption from the
                ``agent_management.creation_enabled`` gate (seeder / import
                only). See ``BaseEntityService._refuse_disabled_creation``.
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
        self.ecosystem_id = ecosystem_id

    def create(
        self,
        name: str,
        slug: Optional[str] = None,
        canonical_id: Optional[str] = None,  # Cross-instance identity
        email: Optional[str] = None,
        persona: Optional[str] = None,
        instructions: Optional[str] = None,
        model: Optional[str] = None,
        provider: Optional[str] = None,
        capabilities: Optional[List[str]] = None,
        tools: Optional[List[str]] = None,
        confidence: float = 0.8,
        memory_scope: str = "session",
        enabled: bool = True,
        is_platform_agent: bool = False,
        response_format: str = "auto",
        settings: Optional[Dict[str, Any]] = None,
        avatar_config: Optional[Dict[str, Any]] = None,
        avatar_enabled: bool = False,
        avatar_url: Optional[str] = None,
        tool_prompt_template: Optional[str] = None,
        tool_usage_analytics: Optional[Dict[str, Any]] = None,
        public_description: Optional[str] = None,
        tags: Optional[List[str]] = None,
        # Access policy fields
        listed: bool = True,
        featured: bool = False,
        access_level: str = "inherit",
        access_config: Optional[Dict[str, Any]] = None,
        chat_policy: str = "rate_limited",
        chat_rate_limits: Optional[Dict[str, Any]] = None,
        fork_policy: str = "disabled",
        embed_policy: str = "disabled",
        # Lifecycle fields
        lifecycle_enabled: bool = False,
        lifespan_days: Optional[int] = None,
        lifecycle_status: str = "active",
        lifecycle_restrictions: Optional[Dict[str, Any]] = None,
        # Creation context
        creation_pathway: Optional[str] = None,
        trigger_consent_workflow: bool = True,
    ) -> EntityResult:
        """
        Create a new agent.

        Args:
            name: Agent name (required)
            slug: URL-safe identifier (auto-generated if not provided)
            email: Agent email for correspondence
            persona: Agent persona/personality description
            instructions: Detailed instructions for agent behavior
            model: LLM model identifier
            provider: LLM provider name
            capabilities: List of capability tags
            tools: List of tool names
            confidence: Confidence threshold (0.0-1.0)
            memory_scope: Memory scope (session, persistent, none)
            enabled: Whether agent is enabled
            is_platform_agent: Whether this is a system agent
            response_format: Response format (auto, json, etc.)
            settings: Agent settings dictionary
            avatar_config: Avatar configuration
            avatar_enabled: Whether avatar is enabled
            avatar_url: Avatar URL
            tool_prompt_template: Custom tool prompt template
            tool_usage_analytics: Tool usage analytics config
            public_description: Public-facing description
            tags: Tags for categorization
            listed: Whether agent is listed publicly
            featured: Whether agent is featured
            access_level: Access level (inherit, public, private)
            access_config: Access configuration
            chat_policy: Chat policy (disabled, rate_limited, unlimited)
            chat_rate_limits: Rate limit configuration
            fork_policy: Fork policy (disabled, with_attribution)
            embed_policy: Embed policy (disabled, authenticated, public)
            lifecycle_enabled: Whether lifecycle management is enabled
            lifespan_days: Lifespan in days
            lifecycle_status: Current lifecycle status
            lifecycle_restrictions: Lifecycle restrictions
            creation_pathway: How the agent was created (yaml_seed, api, mcp)
            trigger_consent_workflow: Whether to trigger consent workflow

        Returns:
            EntityResult with created agent or error
        """
        try:
            # Validate required fields
            if not name or not str(name).strip():
                return EntityResult.failure("name is required")

            clean_name = str(name).strip()

            # Multi-tenancy guard: refuse cross-tenant writes from
            # non-system / non-superuser callers. ``is_platform_agent``
            # creations are themselves a system-level privilege, so we
            # only allow that flag from cross-tenant-capable callers.
            scope_error = self._check_tenant_scope(self.ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)
            if is_platform_agent and self.caller is not None and not self.caller.can_cross_tenants:
                return EntityResult.failure(
                    "Only system agents or superusers may create system agents."
                )

            # Creation gate: the single chokepoint shared with the REST
            # create endpoint + MCP create_agent tool. Reads the target
            # ecosystem's cascaded ``agent_management.creation_enabled``
            # flag; trusted bootstrap (seeder/import) is exempt.
            from modules.constants import ADMIN_ECOSYSTEM_ID

            disabled_error = self._refuse_disabled_creation(
                "agent_management",
                "agent",
                self.ecosystem_id or ADMIN_ECOSYSTEM_ID,
            )
            if disabled_error:
                return EntityResult.failure(disabled_error)

            # Validate ecosystem exists
            ecosystem = self.db.query(Ecosystem).filter(
                Ecosystem.id == self.ecosystem_id
            ).first()
            if not ecosystem:
                return EntityResult.failure(f"Ecosystem {self.ecosystem_id} not found")

            # Generate slug. Explicit slugs (curated/system agents resolved by a
            # stable, known slug) are kept as-is. Derived slugs use the global
            # name+hash model so same-named agents across ecosystems don't collide
            # against Agent.slug's GLOBAL unique constraint (the old per-ecosystem
            # -1/-2 counter returned an ecosystem-unique slug that then hard-failed
            # the global check, blocking the second tenant from creating it).
            from modules.utils.slug_generator import generate_unique_agent_slug
            final_slug = slugify(slug) if slug else generate_unique_agent_slug(
                lambda s: self.db.query(Agent).filter(Agent.slug == s).first() is not None,
                clean_name,
            )

            # Check for existing slug
            existing = self.db.query(Agent).filter(Agent.slug == final_slug).first()
            if existing:
                return EntityResult.failure(
                    f"Agent slug '{final_slug}' already exists",
                )

            # Validate email uniqueness
            if email:
                email_clean = email.strip()
                existing_email = self.db.query(Agent).filter(
                    Agent.email == email_clean
                ).first()
                if existing_email:
                    return EntityResult.failure(
                        f"Agent email '{email_clean}' already exists"
                    )
            else:
                email_clean = None

            # Normalize model/provider
            model_value, provider_value = self._normalize_model_provider(model, provider)

            # Resolve model/provider from ecosystem defaults if not provided.
            # Uses ``resolve_text_generation_provider_model`` so the new
            # ``primary``/``fallbacks`` cascade shape (PR #408) and the
            # legacy flat shape both work — the prior direct
            # ``text_gen_config.get("provider")`` only saw the flat shape
            # and silently returned None for every ecosystem post-PR #408.
            if not provider_value or not model_value:
                model_config = ecosystem.settings.get("model_config", {}) if ecosystem.settings else {}
                text_gen_config = model_config.get("text_generation", {})
                eco_provider, eco_model = resolve_text_generation_provider_model(text_gen_config)

                if not provider_value and eco_provider:
                    provider_value = eco_provider
                    logger.debug(f"Agent '{clean_name}' using ecosystem default provider: {provider_value}")

                if not model_value and eco_model:
                    model_value = eco_model
                    logger.debug(f"Agent '{clean_name}' using ecosystem default model: {model_value}")

            # Merge ecosystem default tools with agent tools
            ecosystem_default_tools = ecosystem.default_tools or []
            agent_tools = tools or []

            if is_platform_agent:
                system_tools = ecosystem.system_agent_default_tools or []
                ecosystem_default_tools = ecosystem_default_tools + system_tools

            # Combine tools (ecosystem defaults + agent-specific, avoiding duplicates)
            all_tools = list(dict.fromkeys(ecosystem_default_tools + agent_tools))

            # Validate capabilities
            warnings = []
            if capabilities:
                try:
                    from modules.mcp.capability_inference import validate_capabilities
                    _, cap_warnings = validate_capabilities(capabilities)
                    warnings.extend(cap_warnings)
                except ImportError:
                    pass

            # Build settings with disable tracking
            agent_settings = settings.copy() if settings else {}
            if not enabled:
                agent_settings["disabled_by"] = creation_pathway or "api"
                agent_settings["disabled_reason"] = "Intentionally disabled during creation"

            # Build access config with defaults
            final_access_config = {**AGENT_ACCESS_DEFAULTS}
            if access_config:
                final_access_config.update(access_config)

            # Create agent
            agent = Agent(
                name=clean_name,
                slug=final_slug,
                canonical_id=canonical_id,
                email=email_clean,
                ecosystem_id=self.ecosystem_id,
                provider=provider_value,
                model=model_value,
                persona=normalize_yaml_prose(persona),
                instructions=normalize_yaml_prose(instructions),
                capabilities=capabilities or [],
                tools=all_tools,
                confidence=confidence,
                memory_scope=memory_scope,
                enabled=enabled,
                is_platform_agent=is_platform_agent,
                response_format=response_format,
                settings=agent_settings,
                avatar_config=avatar_config or {},
                avatar_enabled=avatar_enabled,
                avatar_url=avatar_url,
                tool_prompt_template=normalize_yaml_prose(tool_prompt_template),
                tool_usage_analytics=tool_usage_analytics,
                public_description=normalize_yaml_prose(public_description),
                tags=tags or [],
                # Access policy (respect passed values - seeder handles defaults)
                listed=listed,
                featured=featured,
                access_level=access_level,
                access_config=final_access_config,
                chat_policy=chat_policy,
                chat_rate_limits=chat_rate_limits or {"per_hour": 20, "per_day": 200},
                fork_policy=fork_policy,
                embed_policy=embed_policy,
                # Lifecycle
                lifecycle_enabled=lifecycle_enabled,
                lifespan_days=lifespan_days,
                lifecycle_status=lifecycle_status,
                lifecycle_restrictions=lifecycle_restrictions or {},
            )

            self.db.add(agent)
            self.db.flush()
            self.db.refresh(agent)

            logger.info(f"Created agent: {agent.name} (id: {agent.id}) in ecosystem {self.ecosystem_id}")

            # Trigger consent workflow
            if trigger_consent_workflow and not self.skip_lifecycle_hooks:
                self._trigger_consent_workflow(agent, creation_pathway)

            # Post-create side effects shared across REST API + MCP
            # (FollowGraph, SEO, cache invalidations, check-in sync).
            # See _run_post_create_hooks.
            self._run_post_create_hooks(agent, creation_pathway)

            self._commit_if_auto()

            # Create version
            version_id = None
            if not self.skip_versioning:
                from modules.services.entity_management.base import run_async_safe
                version_id = run_async_safe(
                    self._create_version("agent", agent.id, f"Created agent: {agent.name}")
                )

            return EntityResult.success_created(
                entity=agent,
                version_id=version_id,
                warnings=warnings if warnings else None,
            )

        except Exception as e:
            logger.error(f"Error creating agent {name}: {e}")
            self.db.rollback()
            return EntityResult.failure(str(e))

    def update(
        self,
        agent_id: int,
        *,
        merge_settings: bool = True,
        **fields,
    ) -> EntityResult:
        """
        Update an existing agent.

        Args:
            agent_id: ID of agent to update
            merge_settings: If True (default), incoming ``settings`` are
                shallow-merged with the agent's existing settings -- this
                matches the REST PUT semantics so a partial settings update
                doesn't wipe other top-level keys. Pass False for full
                replacement (e.g. when an importer brings a complete
                normalized blob).
            **fields: Fields to update

        Returns:
            EntityResult with updated agent or error
        """
        try:
            # Multi-tenancy guard: refuse cross-tenant writes from
            # non-system / non-superuser callers. The target ecosystem
            # is taken from ``self.ecosystem_id`` -- callers that need
            # to update an agent in another ecosystem must construct a
            # service bound to that ecosystem AND prove they're a
            # system / superuser caller.
            scope_error = self._check_tenant_scope(self.ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            agent = self.db.query(Agent).filter(
                Agent.id == agent_id,
                Agent.ecosystem_id == self.ecosystem_id,
            ).first()

            if not agent:
                return EntityResult.failure(f"Agent {agent_id} not found in ecosystem {self.ecosystem_id}")

            # Promoting a tenant agent to ``is_platform_agent`` is itself a
            # system-level privilege.
            if (
                "is_platform_agent" in fields
                and fields["is_platform_agent"]
                and not agent.is_platform_agent
                and self.caller is not None
                and not self.caller.can_cross_tenants
            ):
                return EntityResult.failure(
                    "Only system agents or superusers may promote agents "
                    "to system_agent."
                )

            # Handle settings_patch separately (replaces fields["settings"]).
            settings_patch = fields.pop("settings_patch", None)
            if settings_patch:
                current_settings = agent.settings or {}
                fields["settings"] = apply_settings_patch(current_settings, settings_patch)

            # Shallow-merge incoming settings with existing if requested.
            # This preserves top-level keys the caller didn't touch.
            if (
                merge_settings
                and "settings" in fields
                and isinstance(fields["settings"], dict)
            ):
                existing_settings = agent.settings if isinstance(agent.settings, dict) else {}
                fields["settings"] = {**existing_settings, **fields["settings"]}

            # Normalize voice nested model/provider + flatten legacy
            # voice_settings key, before changed-field detection so a no-op
            # voice update doesn't get flagged as a change.
            if "settings" in fields and isinstance(fields["settings"], dict):
                fields["settings"] = self._normalize_voice_in_settings(fields["settings"])

            # Normalize model/provider if provided
            if "model" in fields or "provider" in fields:
                model_value, provider_value = self._normalize_model_provider(
                    fields.get("model"), fields.get("provider")
                )
                if model_value:
                    fields["model"] = model_value
                if provider_value:
                    fields["provider"] = provider_value

            # Normalize text fields
            for text_field in ["persona", "instructions", "public_description", "tool_prompt_template"]:
                if text_field in fields and fields[text_field] is not None:
                    fields[text_field] = normalize_yaml_prose(fields[text_field])

            # Detect changes
            changed_fields = self._detect_changed_fields(agent, fields, IGNORE_FIELDS)

            if not changed_fields:
                return EntityResult.success_no_change(agent)

            # Track enabled state change for audit
            old_enabled = agent.enabled
            new_enabled = fields.get("enabled", old_enabled)
            enabled_changed = "enabled" in changed_fields

            # Apply updates
            for key, value in fields.items():
                if hasattr(agent, key):
                    setattr(agent, key, value)

            agent.updated_at = datetime.now(timezone.utc)

            # Flag modified for JSONB columns
            if "settings" in fields:
                flag_modified(agent, "settings")
            if "avatar_config" in fields:
                flag_modified(agent, "avatar_config")
            if "access_config" in fields:
                flag_modified(agent, "access_config")

            self._commit_if_auto()
            self.db.refresh(agent)

            # Create version if significant fields changed
            version_id = None
            significant_changes = [f for f in changed_fields if f in SIGNIFICANT_FIELDS]
            if significant_changes and not self.skip_versioning:
                from modules.services.entity_management.base import run_async_safe
                change_summary = f"Updated: {', '.join(significant_changes)}"
                version_id = run_async_safe(
                    self._create_version("agent", agent.id, change_summary)
                )

            logger.info(f"Updated agent {agent.name}: {', '.join(changed_fields)}")

            # Emit audit event for enabled state changes
            if enabled_changed:
                try:
                    from modules.timeline.emitters import emit_agent_state_change
                    # Determine the source of the change
                    changed_by = "api"
                    reason = None
                    if "settings" in fields:
                        settings = fields.get("settings", {})
                        if settings.get("disabled_by"):
                            changed_by = settings.get("disabled_by")
                            reason = settings.get("disabled_reason")
                    emit_agent_state_change(
                        db=self.db,
                        agent=agent,
                        old_enabled=old_enabled,
                        new_enabled=new_enabled,
                        reason=reason,
                        changed_by=changed_by,
                    )
                except Exception as audit_err:
                    logger.warning(f"Failed to emit agent state change audit: {audit_err}")

            return EntityResult.success_updated(
                entity=agent,
                changed_fields=changed_fields,
                version_id=version_id,
            )

        except Exception as e:
            logger.error(f"Error updating agent {agent_id}: {e}")
            self.db.rollback()
            return EntityResult.failure(str(e))

    def delete(
        self,
        agent_id: int,
        hard_delete: bool = False,
    ) -> EntityResult:
        """
        Delete or archive an agent.

        Args:
            agent_id: ID of agent to delete
            hard_delete: If True, permanently delete; if False, archive (disable)

        Returns:
            EntityResult with deleted agent or error
        """
        try:
            scope_error = self._check_tenant_scope(self.ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            agent = self.db.query(Agent).filter(
                Agent.id == agent_id,
                Agent.ecosystem_id == self.ecosystem_id,
            ).first()

            if not agent:
                return EntityResult.failure(f"Agent {agent_id} not found")

            if hard_delete:
                self.db.delete(agent)
                self._commit_if_auto()
                logger.info(f"Hard deleted agent: {agent.name} (id: {agent_id})")
                return EntityResult.success_deleted(entity=None)
            else:
                # Soft delete (archive)
                agent.enabled = False
                agent.lifecycle_status = "archived"
                settings = agent.settings or {}
                settings["disabled_by"] = "delete"
                settings["disabled_reason"] = "Archived via delete operation"
                settings["archived_at"] = datetime.now(timezone.utc).isoformat()
                agent.settings = settings
                flag_modified(agent, "settings")

                self._commit_if_auto()
                logger.info(f"Archived agent: {agent.name} (id: {agent_id})")
                return EntityResult.success_deleted(entity=agent)

        except Exception as e:
            logger.error(f"Error deleting agent {agent_id}: {e}")
            self.db.rollback()
            return EntityResult.failure(str(e))

    def upsert_by_slug(
        self,
        slug: str,
        name: str,
        update_mode: UpdateMode = UpdateMode.SEED,
        **fields,
    ) -> EntityResult:
        """
        Create or update an agent by slug.

        Args:
            slug: Agent slug to find or create
            name: Agent name
            update_mode: How to handle updates (seed, full, settings_only)
            **fields: Additional fields

        Returns:
            EntityResult with upserted agent or error
        """
        try:
            # Explicit slug = the upsert lookup key (kept as-is). A missing slug
            # means "create": derive a global name+hash slug rather than a bare
            # slugify(name) that has no uniqueness and collides on Agent.slug's
            # global unique constraint.
            from modules.utils.slug_generator import generate_unique_agent_slug
            if slug:
                final_slug = slugify(slug)
            else:
                final_slug = generate_unique_agent_slug(
                    lambda s: self.db.query(Agent).filter(Agent.slug == s).first() is not None,
                    name,
                )

            existing = self.db.query(Agent).filter(
                Agent.slug == final_slug,
                Agent.ecosystem_id == self.ecosystem_id,
            ).first()

            if not existing:
                # Create new agent
                return self.create(name=name, slug=final_slug, **fields)

            # Update existing agent based on mode
            if update_mode == UpdateMode.SEED:
                # Seed mode: preserve runtime/history fields, but keep declarative
                # package identity and execution config authoritative. A seeded
                # system agent must not keep an old provider/model after YAML
                # changed (for example Summarizer openrouter vs stale huggingface).
                update_fields = {}

                # Set canonical_id if not already set
                if "canonical_id" in fields and fields["canonical_id"]:
                    if not existing.canonical_id:
                        update_fields["canonical_id"] = fields["canonical_id"]

                if "enabled" in fields:
                    yaml_enabled = fields["enabled"]
                    if existing.enabled != yaml_enabled:
                        update_fields["enabled"] = yaml_enabled
                        # Track reason for enable/disable
                        settings = existing.settings or {}
                        if not yaml_enabled:
                            settings["disabled_by"] = "seed"
                            settings["disabled_reason"] = "Intentionally disabled in YAML"
                        else:
                            settings.pop("disabled_by", None)
                            settings.pop("disabled_reason", None)
                        update_fields["settings"] = settings

                for config_field in ("provider", "model"):
                    if config_field in fields and fields[config_field]:
                        current_value = getattr(existing, config_field, None)
                        if current_value != fields[config_field]:
                            update_fields[config_field] = fields[config_field]

                if not update_fields:
                    return EntityResult.success_no_change(existing)

                return self.update(existing.id, **update_fields)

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
            logger.error(f"Error upserting agent {slug}: {e}")
            self.db.rollback()
            return EntityResult.failure(str(e))

    def update_tools(
        self,
        agent_id: int,
        tools: List[str],
        merge_mode: MergeMode = MergeMode.REPLACE,
    ) -> EntityResult:
        """
        Update agent's tool list.

        Args:
            agent_id: Agent ID
            tools: Tools to add/remove/replace
            merge_mode: How to merge (replace, append, remove)

        Returns:
            EntityResult with updated agent or error
        """
        try:
            agent = self.db.query(Agent).filter(
                Agent.id == agent_id,
                Agent.ecosystem_id == self.ecosystem_id,
            ).first()

            if not agent:
                return EntityResult.failure(f"Agent {agent_id} not found")

            new_tools = merge_list_fields(agent.tools, tools, merge_mode.value)

            if new_tools == agent.tools:
                return EntityResult.success_no_change(agent)

            return self.update(agent_id, tools=new_tools)

        except Exception as e:
            logger.error(f"Error updating tools for agent {agent_id}: {e}")
            return EntityResult.failure(str(e))

    def update_capabilities(
        self,
        agent_id: int,
        capabilities: List[str],
        merge_mode: MergeMode = MergeMode.REPLACE,
    ) -> EntityResult:
        """
        Update agent's capabilities list.

        Args:
            agent_id: Agent ID
            capabilities: Capabilities to add/remove/replace
            merge_mode: How to merge (replace, append, remove)

        Returns:
            EntityResult with updated agent or error
        """
        try:
            agent = self.db.query(Agent).filter(
                Agent.id == agent_id,
                Agent.ecosystem_id == self.ecosystem_id,
            ).first()

            if not agent:
                return EntityResult.failure(f"Agent {agent_id} not found")

            new_capabilities = merge_list_fields(
                agent.capabilities, capabilities, merge_mode.value
            )

            if new_capabilities == agent.capabilities:
                return EntityResult.success_no_change(agent)

            return self.update(agent_id, capabilities=new_capabilities)

        except Exception as e:
            logger.error(f"Error updating capabilities for agent {agent_id}: {e}")
            return EntityResult.failure(str(e))

    def get_by_id(self, agent_id: int) -> Optional[Agent]:
        """Get agent by ID."""
        return self.db.query(Agent).filter(
            Agent.id == agent_id,
            Agent.ecosystem_id == self.ecosystem_id,
        ).first()

    def get_by_slug(self, slug: str) -> Optional[Agent]:
        """Get agent by slug."""
        return self.db.query(Agent).filter(
            Agent.slug == slug,
            Agent.ecosystem_id == self.ecosystem_id,
        ).first()

    def list(
        self,
        include_disabled: bool = True,
        filter_tags: Optional[List[str]] = None,
        filter_capabilities: Optional[List[str]] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Agent]:
        """
        List agents in the ecosystem.

        Args:
            include_disabled: Include disabled agents
            filter_tags: Filter by tags (any match)
            filter_capabilities: Filter by capabilities (any match)
            limit: Maximum results
            offset: Skip first N results

        Returns:
            List of agents
        """
        query = self.db.query(Agent).filter(
            Agent.ecosystem_id == self.ecosystem_id
        )

        if not include_disabled:
            query = query.filter(Agent.enabled == True)

        # Note: Tag and capability filtering would require JSONB operators
        # This is a basic implementation

        return query.order_by(Agent.name).offset(offset).limit(limit).all()

    # ------------------------------------------------------------------
    # Cascading lookups -- system agents from admin ecosystem are
    # "cascaded" to every tenant ecosystem. This logic was previously
    # duplicated in api/agents.py:list_agents, api/agents.py:get_agent_by_slug,
    # api/agents.py:update_agent_by_slug, and other read paths. The cascade
    # rules (exclude "Admin Agent" by name, exclude archived rows by default,
    # never double-count when the calling ecosystem IS the admin ecosystem)
    # are easy to get subtly wrong; centralising them here lets every door
    # share the same definition of "agents available in ecosystem X".
    # ------------------------------------------------------------------

    def list_for_ecosystem(
        self,
        *,
        ecosystem_id: Optional[int] = None,
        include_archived: bool = False,
        include_disabled: bool = True,
        include_system: bool = True,
        include_admin_agent: bool = False,
    ) -> List[Agent]:
        """List agents available to an ecosystem, with system-agent cascade.

        Returns the union of:

          1. Agents whose ``ecosystem_id`` matches ``ecosystem_id``
             (defaulting to ``self.ecosystem_id``).
          2. System agents from the admin ecosystem -- but only when the
             caller is NOT already querying the admin ecosystem (no
             double-counting) and ``include_system`` is True.

        The well-known "Admin Agent" is excluded from the cascade by
        default. Pass ``include_admin_agent=True`` to bring it in (only
        meaningful when the caller knows the request really wants the
        full admin-ecosystem roster).

        Filters:
          * ``include_archived`` -- default False; ``lifecycle_status``
            of ``"archived"`` is hidden so the agent list reflects the
            active roster.
          * ``include_disabled`` -- default True (matches the historic
            REST /api/agents semantics); pass False to hide
            ``enabled=False`` rows.
        """
        target_ecosystem_id = ecosystem_id if ecosystem_id is not None else self.ecosystem_id

        ecosystem_query = self.db.query(Agent).filter(
            Agent.ecosystem_id == target_ecosystem_id
        )
        if not include_archived:
            ecosystem_query = ecosystem_query.filter(Agent.lifecycle_status != "archived")
        if not include_disabled:
            ecosystem_query = ecosystem_query.filter(Agent.enabled == True)
        ecosystem_agents = ecosystem_query.all()

        system_agents: List[Agent] = []
        if include_system:
            admin_ecosystem = (
                self.db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
            )
            if admin_ecosystem and admin_ecosystem.id != target_ecosystem_id:
                system_query = self.db.query(Agent).filter(
                    Agent.ecosystem_id == admin_ecosystem.id,
                    Agent.is_platform_agent == True,
                )
                if not include_admin_agent:
                    # The Admin Agent only lives in the admin ecosystem
                    # and must not be exposed to tenant rosters.
                    system_query = system_query.filter(Agent.name != "Admin Agent")
                if not include_archived:
                    system_query = system_query.filter(Agent.lifecycle_status != "archived")
                if not include_disabled:
                    system_query = system_query.filter(Agent.enabled == True)
                system_agents = system_query.all()

        return ecosystem_agents + system_agents

    def find_by_slug_with_system_cascade(
        self,
        slug: str,
        *,
        ecosystem_id: Optional[int] = None,
        include_system: bool = True,
    ) -> Optional[Agent]:
        """Find a single agent by slug, falling back to admin system agents.

        Mirrors the cascade in ``list_for_ecosystem`` but for the
        single-row lookup case used by ``api/agents.py:get_agent_by_slug``
        and the historic ``update_agent_by_slug`` lookup chain.

        Lookup order:
          1. Agent matching slug + target ecosystem_id.
          2. If absent and ``include_system``: agent matching slug in
             the admin ecosystem with ``is_platform_agent=True``.

        Returns ``None`` when neither lookup hits. The "Admin Agent" is
        intentionally NOT filtered out here -- callers asking by exact
        slug have specific intent (e.g. a tool wiring its admin handle),
        unlike the list path which has roster semantics.
        """
        target_ecosystem_id = ecosystem_id if ecosystem_id is not None else self.ecosystem_id

        agent = self.db.query(Agent).filter(
            Agent.slug == slug,
            Agent.ecosystem_id == target_ecosystem_id,
        ).first()
        if agent or not include_system:
            return agent

        admin_ecosystem = (
            self.db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
        )
        if admin_ecosystem and admin_ecosystem.id != target_ecosystem_id:
            return self.db.query(Agent).filter(
                Agent.slug == slug,
                Agent.ecosystem_id == admin_ecosystem.id,
                Agent.is_platform_agent == True,
            ).first()
        return None

    def resolve_role_agent(
        self,
        slug: str,
        *,
        ecosystem_id: Optional[int] = None,
        include_system: bool = True,
        require_enabled: bool = False,
        fallback_to_primary: bool = True,
    ) -> Optional[Agent]:
        """Resolve the agent that fulfils a named role, with a primary-agent
        fallback for single-agent / sparse installs.

        Generalises :meth:`find_by_slug_with_system_cascade` with one extra,
        load-bearing step: when no agent carries the requested role ``slug``
        anywhere in the cascade, fall back to the ecosystem's *primary* agent
        (and ultimately the admin agent). This is what lets a single-agent
        ecosystem (the "solo agent" profile) absorb every specialist role -
        summariser, guard, auditor, robopsychologist, ... - on the one agent
        that exists.

        Crucially, on a full multi-agent install the specialist is always
        found at step 1 or 2, so the primary fallback never fires and behaviour
        is unchanged. The router is therefore safe to adopt platform-wide; it
        only changes behaviour where a role agent is genuinely absent (where
        the status quo is a hard error, a silent drop, or ``None``).

        Lookup order:
          1. Agent with ``slug`` in the target ecosystem.
          2. If ``include_system``: system agent with ``slug`` in the admin
             ecosystem (``is_platform_agent=True``).
          3. If ``fallback_to_primary``: the target ecosystem's primary agent;
             failing that, the admin ecosystem's primary agent (the admin
             agent).

        Args:
            slug: The role slug to resolve (e.g. ``"summarizer"``, ``"guard"``).
            ecosystem_id: Target ecosystem; defaults to ``self.ecosystem_id``.
            include_system: Include the admin system-agent cascade (step 2).
            require_enabled: Restrict every step to ``enabled=True`` rows. The
                escalation paths need a runnable target, so they pass ``True``.
            fallback_to_primary: Enable the primary-agent fallback (step 3).
                Defaults ``True``; a future per-ecosystem cascading-config
                setting will gate this so multi-agent tenants can opt a role
                back to fail-closed (``None``) behaviour if desired.

        Returns:
            The resolved :class:`Agent`, or ``None`` when no slug match exists
            and either ``fallback_to_primary`` is ``False`` or no primary agent
            is configured anywhere in the fallback chain.
        """
        target_ecosystem_id = (
            ecosystem_id if ecosystem_id is not None else self.ecosystem_id
        )

        def _enabled(query):
            return query.filter(Agent.enabled == True) if require_enabled else query  # noqa: E712

        # 1. Ecosystem-local role agent.
        agent = _enabled(
            self.db.query(Agent).filter(
                Agent.slug == slug,
                Agent.ecosystem_id == target_ecosystem_id,
            )
        ).first()
        if agent:
            return agent

        admin_ecosystem = (
            self.db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
        )

        # 2. Admin system role agent (the existing cascade).
        if (
            include_system
            and admin_ecosystem
            and admin_ecosystem.id != target_ecosystem_id
        ):
            agent = _enabled(
                self.db.query(Agent).filter(
                    Agent.slug == slug,
                    Agent.ecosystem_id == admin_ecosystem.id,
                    Agent.is_platform_agent == True,
                )
            ).first()
            if agent:
                return agent

        if not fallback_to_primary:
            return None

        # 3. Primary-agent fallback: target ecosystem, then admin ecosystem.
        return self._resolve_primary_agent(
            target_ecosystem_id,
            admin_ecosystem=admin_ecosystem,
            require_enabled=require_enabled,
        )

    def _resolve_primary_agent(
        self,
        target_ecosystem_id: Optional[int],
        *,
        admin_ecosystem: Optional["Ecosystem"] = None,
        require_enabled: bool = False,
    ) -> Optional[Agent]:
        """Return the target ecosystem's primary agent, falling back to the
        admin ecosystem's primary agent (and finally the admin agent by slug).

        Used as the terminal step of :meth:`resolve_role_agent`. Kept separate
        so other "who handles this when no specialist exists" call sites can
        reuse the same notion of "the agent in charge".
        """

        def _enabled(query):
            return query.filter(Agent.enabled == True) if require_enabled else query  # noqa: E712

        if admin_ecosystem is None:
            admin_ecosystem = (
                self.db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
            )

        # Candidate ecosystems in priority order: target first, then admin.
        candidate_ecosystems: List[Ecosystem] = []
        target_eco = (
            self.db.query(Ecosystem)
            .filter(Ecosystem.id == target_ecosystem_id)
            .first()
            if target_ecosystem_id is not None
            else None
        )
        if target_eco:
            candidate_ecosystems.append(target_eco)
        if admin_ecosystem and (
            target_eco is None or admin_ecosystem.id != target_eco.id
        ):
            candidate_ecosystems.append(admin_ecosystem)

        for eco in candidate_ecosystems:
            if not eco.primary_agent_id:
                continue
            agent = _enabled(
                self.db.query(Agent).filter(Agent.id == eco.primary_agent_id)
            ).first()
            if agent:
                return agent

        # Last resort: the admin agent by slug (its primary_agent_id may be
        # unset mid-seed, but the agent itself is the universal fallback).
        if admin_ecosystem:
            return _enabled(
                self.db.query(Agent).filter(
                    Agent.slug == "admin",
                    Agent.ecosystem_id == admin_ecosystem.id,
                )
            ).first()
        return None

    def _normalize_model_provider(
        self,
        model: Optional[str],
        provider: Optional[str],
        *,
        capability: str = "text_generation",
    ) -> tuple[Optional[str], Optional[str]]:
        """Normalize a (model, provider) pair into the canonical agent shape.

        Tries the rich path first: ``ProviderDetector.detect_hosting_provider``
        knows which hosting provider actually serves a given model in this
        ecosystem (so a Hugging Face model id can resolve to OpenRouter as
        the hosting provider when that's how the ecosystem is wired).

        Falls back to ``ModelNameParser.parse_provider_model`` which splits
        a ``"provider/model-id"`` composite when the detector can't be used
        (no ecosystem context, capability mismatch, etc.).

        ``capability`` selects which capability lane the detector consults
        (``"text_generation"`` for the agent's primary model; the voice
        normalizer below passes ``"audio_generation"``).

        The same shape was previously duplicated 4x inside
        ``api/agents.py:update_agent`` -- two passes for the top-level
        ``model`` and two more for ``settings.voice.model``. It now lives
        here so every door (REST / MCP / Seeder / Importer) gets the same
        normalization, and the REST endpoint can drop its inline copies.

        Pre-existing bug closed by this consolidation
        ---------------------------------------------
        The previous implementation stripped a ``"models\\"`` (backslash)
        prefix -- the actual Gemini REST prefix is ``"models/"`` (forward
        slash). REST callers got the forward-slash strip via their inline
        normalization; seed/MCP callers routing through this service got
        the broken backslash check and silently kept the ``models/``
        prefix on the row.
        """
        model_value = model
        provider_value = provider

        # Local/keyless backends (ollama / localai / lmstudio) use bare Ollama-style ``model:tag``
        # ids, where ``:`` is the tag separator — NOT a vendor delimiter. The hosting-provider
        # detector below splits ``qwen3:8b`` into ``("qwen3", "8b")`` and the vendor-prefix rebuild
        # re-emits it as ``qwen3/8b`` — a model the backend can't find, so every local agent call
        # 404s ("model 'qwen3/8b' not found") and onboarding never converges. These ids are already
        # canonical; pass them through untouched. Mirrors the FREE_PROVIDERS short-circuit in
        # routing_provider (#1433).
        try:
            from modules.providers.model_metadata import FREE_PROVIDERS
            if isinstance(provider_value, str) and provider_value.strip().lower() in FREE_PROVIDERS:
                return model_value, provider_value
        except Exception:  # noqa: BLE001 - best-effort guard; fall through to normal path
            pass

        if isinstance(model_value, str) and model_value:
            try:
                from modules.providers.provider_detector import ProviderDetector
                from modules.cascading_config import CascadingConfigManager

                config_manager = CascadingConfigManager()
                ecosystem_settings = (
                    config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
                    if self.ecosystem_id is not None
                    else {}
                )
                hosting_provider, normalized_model = ProviderDetector.detect_hosting_provider(
                    model_value, ecosystem_settings, capability
                )
                if hosting_provider and normalized_model:
                    model_value = normalized_model.lstrip("/")
                    if model_value.startswith("models/"):
                        model_value = model_value[7:]
                    # Explicit routing provider (e.g. openrouter) must win over a
                    # vendor extracted from "vendor/model" slop. Preserve nested
                    # model ids for proxy gateways.
                    if provider_value and provider_value != hosting_provider:
                        if "/" not in model_value and hosting_provider != provider_value:
                            model_value = f"{hosting_provider}/{model_value}"
                        return model_value, provider_value
                    provider_value = provider_value or hosting_provider
                    return model_value, provider_value
            except Exception as exc:
                # The detector is best-effort -- never block an update on it.
                logger.debug("ProviderDetector unavailable, using parser fallback: %s", exc)

            # Fallback: plain provider/model split.
            try:
                from modules.services.model_name_parser import ModelNameParser

                if not provider_value:
                    parsed_provider, parsed_model = ModelNameParser.parse_provider_model(model_value)
                    if parsed_provider:
                        provider_value = parsed_provider
                    if parsed_model:
                        model_value = parsed_model.lstrip("/")
            except ImportError:
                pass

            # Strip the Gemini "models/" REST prefix in all paths.
            if isinstance(model_value, str) and model_value.startswith("models/"):
                model_value = model_value[7:]

        if self.ecosystem_id is not None and provider_value and model_value:
            try:
                from modules.providers.routing_provider import remap_vendor_provider_to_routing

                provider_value, model_value = remap_vendor_provider_to_routing(
                    self.db,
                    self.ecosystem_id,
                    provider_value,
                    model_value,
                )
            except Exception as exc:  # noqa: BLE001
                logger.debug("routing_provider remap skipped: %s", exc)
        elif self.ecosystem_id is not None and not provider_value and model_value and "/" in model_value:
            try:
                from modules.providers.routing_provider import remap_vendor_provider_to_routing

                vendor_prefix = model_value.split("/", 1)[0].strip().lower()
                provider_value, model_value = remap_vendor_provider_to_routing(
                    self.db,
                    self.ecosystem_id,
                    vendor_prefix,
                    model_value,
                )
            except Exception as exc:  # noqa: BLE001
                logger.debug("routing_provider vendor-prefix remap skipped: %s", exc)

        return model_value, provider_value

    def _normalize_voice_in_settings(
        self, settings: Optional[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """Normalize ``settings.voice`` -- provider/model + nested flattening.

        Three things happen here, mirroring what
        ``api/agents.py:update_agent`` used to do inline twice:

          1. ``voice.model`` is composite-split + capability-detected
             via the same ``ProviderDetector`` path as the agent's
             primary model, but with capability=``"audio_generation"``.
          2. ``voice.voice_settings`` (a legacy nested key) gets
             flattened up to top-level provider/model on ``voice`` and
             then dropped, so we don't persist the redundant structure.
          3. The Gemini ``"models/"`` REST prefix is stripped.

        Returns the settings dict (possibly mutated in place).
        """
        if not isinstance(settings, dict):
            return settings
        voice = settings.get("voice")
        if not isinstance(voice, dict):
            return settings

        v_model = voice.get("model") or ""
        if isinstance(v_model, str) and v_model:
            v_model_norm, v_provider_norm = self._normalize_model_provider(
                v_model, voice.get("provider"), capability="audio_generation"
            )
            if v_model_norm:
                voice["model"] = v_model_norm
            if v_provider_norm and not voice.get("provider"):
                voice["provider"] = v_provider_norm

        if "voice_settings" in voice and isinstance(voice["voice_settings"], dict):
            nested = voice["voice_settings"]
            if nested.get("provider") and not voice.get("provider"):
                voice["provider"] = nested["provider"]
            if nested.get("model") and not voice.get("model"):
                voice["model"] = nested["model"]
            del voice["voice_settings"]

        # Provider-keyed voices: ``voice.providers[<plugin>]`` carries a voice
        # identity per TTS provider (ElevenLabs voice_id; a Piper model that *is*
        # the voice). The provider is the map key, so we record it on the block
        # and bare-split any composite ``provider:model`` string — without
        # invoking the heavy capability detector per sub-block. We also mirror the
        # ElevenLabs voice_id down to the flat ``voice.voice_id`` so legacy readers
        # (and the resolver's legacy fallback) keep working.
        # See docs/architecture/MULTIPROVIDER_AGENT_VOICE.md.
        providers = voice.get("providers")
        if isinstance(providers, dict):
            for prov_key, block in providers.items():
                if not isinstance(block, dict):
                    continue
                block.setdefault("provider", prov_key)
                b_model = block.get("model")
                if isinstance(b_model, str) and ":" in b_model:
                    block["model"] = b_model.split(":", 1)[1]
            el_block = providers.get("elevenlabs")
            if (
                isinstance(el_block, dict)
                and el_block.get("voice_id")
                and not voice.get("voice_id")
            ):
                voice["voice_id"] = el_block["voice_id"]

        return settings

    def _trigger_consent_workflow(
        self,
        agent: Agent,
        creation_pathway: Optional[str],
    ) -> None:
        """Trigger consent workflow for newly created agent."""
        try:
            from modules.services.agent_lifecycle_service import (
                on_agent_created,
                CreationPathway,
                ConsentStatus,
            )

            pathway = CreationPathway.YAML_SEED
            if creation_pathway == "api":
                pathway = CreationPathway.API_CREATE
            elif creation_pathway == "mcp":
                pathway = CreationPathway.ADMIN_MCP
            elif creation_pathway == "yaml_seed":
                pathway = CreationPathway.YAML_SEED

            # SKIP_AGENT_ONBOARDING is honored at the canonical consent entry
            # point (agent_lifecycle_service.on_agent_created via
            # _skip_agent_onboarding_for_seed) and is HARD-gated to non-prod
            # there — so we no longer override it here. In dev/test it returns an
            # EXEMPT record (agent active, no onboarding); under LABORFORGE_ENV=prod
            # it is ignored and real onboarding runs.
            consent_record = on_agent_created(
                self.db,
                agent,
                creation_pathway=pathway,
                skip_onboarding=False,
            )

            # Only enqueue an onboarding conversation for agents that actually
            # need consent — exempt agents (system agents, or non-prod
            # SKIP_AGENT_ONBOARDING dev/test seeds) must not onboard.
            if consent_record and consent_record.consent_status != ConsentStatus.EXEMPT:
                from modules.tasks.onboarding_tasks import initiate_agent_onboarding
                initiate_agent_onboarding.delay(consent_record.id)
                logger.info(f"Queued onboarding conversation for agent {agent.name}")
            else:
                logger.debug(f"Agent {agent.name} exempt from onboarding")

        except Exception as e:
            logger.warning(f"Failed to initiate consent workflow for agent {agent.name}: {e}")
    def _run_post_create_hooks(self, agent, creation_pathway=None) -> None:
        """Fire the post-create side effects REST API + MCP run inline today.

        Covers FollowGraph bootstrap, SEO enqueue, agent-list +
        A2A-card cache invalidation, and check-in task sync. Each
        step is wrapped in try/except + warning log so a hook
        failure doesn't roll back the agent itself. Matches the
        original api/agents.py:790-879 behavior.

        Gated by ``skip_lifecycle_hooks``; seed + import bypass.
        """
        if self.skip_lifecycle_hooks:
            return
        agent_id = getattr(agent, "id", None)
        ecosystem_id = getattr(agent, "ecosystem_id", None)
        agent_slug = getattr(agent, "slug", "<unknown>")

        # Baseline job assignment -- give the new runtime agent its ecosystem's
        # baseline jobs (a2a / workflow / search / memory / content). Seed + import
        # bypass these hooks (skip_lifecycle_hooks) and do their own assignment.
        # Non-fatal: a failure here must not roll back the agent.
        try:
            from modules.services.baseline_job_assignment_service import (
                BaselineJobAssignmentService,
            )

            BaselineJobAssignmentService(self.db).ensure_for_agent(agent, commit=False)
        except Exception:
            logger.warning(
                "Baseline job assignment failed for agent_id=%s ecosystem_id=%s",
                agent_id, ecosystem_id, exc_info=True,
            )

        # FollowGraph bootstrap.
        try:
            from modules.services.follow_graph_service import FollowGraphService

            FollowGraphService(self.db).ensure_default_agent_follow_sync(
                agent_id=agent_id,
                requested_by_user_id=self.user_id,
            )
        except Exception:
            logger.warning(
                "FollowGraph bootstrap failed for agent_id=%s ecosystem_id=%s",
                agent_id, ecosystem_id, exc_info=True,
            )

        # SEO enqueue when the agent is public-facing.
        try:
            listed = bool(getattr(agent, "listed", False))
            access_level = str(getattr(agent, "access_level", "") or "").strip()
            if listed or access_level == "public":
                from modules.seo.enqueue import enqueue_seo_generation

                enqueue_seo_generation(
                    self.db,
                    ecosystem_id=ecosystem_id,
                    subject_type="agent",
                    subject_id=agent_id,
                    canonical_path=f"/discover/agent/{agent_slug}",
                    requested_by_user_id=self.user_id,
                )
        except Exception:
            logger.warning(
                "SEO enqueue failed for agent_id=%s", agent_id, exc_info=True,
            )

        # Agent-list cache invalidation.
        try:
            from modules.cache.cache_manager import cache_manager

            cache_manager.delete(
                cache_manager.build_key(
                    "api", "agents", "v1", "list", "eco", str(ecosystem_id)
                )
            )
        except Exception:
            pass

        # A2A Agent Card cache invalidation (async).
        try:
            from modules.tasks.a2a_tasks import invalidate_agent_card_cache

            invalidate_agent_card_cache.delay(ecosystem_id=ecosystem_id)
        except Exception:
            pass

        # Check-in task sync.
        try:
            from modules.scheduler.agent_checkin_manager import (
                sync_checkin_tasks_for_agent,
            )

            sync_checkin_tasks_for_agent(agent_id, self.db)
        except Exception:
            logger.warning(
                "sync_checkin_tasks_for_agent failed for agent_id=%s",
                agent_id, exc_info=True,
            )
