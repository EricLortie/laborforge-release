"""
Ecosystem & Agent Management Tools Mixin

Provides MCP tools for ecosystem and agent CRUD operations.
Extracted from AdminServer for maintainability.
"""

import logging
from typing import Any, Dict, Optional, List
from datetime import datetime, timezone

from modules.mcp_servers._framework import mcp_tool

logger = logging.getLogger(__name__)


class EcosystemManagementMixin:
    """
    Mixin providing ecosystem and agent management tools.

    Tools:
        - create_ecosystem, update_ecosystem, delete_ecosystem, upsert_ecosystem
        - create_agent, update_agent, delete_agent, upsert_agent
        - update_agent_tools, update_agent_capabilities

    Multi-tenancy: every write builds a ``CallerContext`` from the
    injected ``agent_id``/``ecosystem_id`` so the service layer can
    refuse cross-tenant writes from non-system callers. Tenant agents
    omitting ``target_ecosystem_*`` get their own ecosystem as the
    target -- they don't need to know their own id.
    """

    # ========================================================================
    # ECOSYSTEM & AGENT MANAGEMENT TOOLS
    # ========================================================================

    @staticmethod
    def _build_caller_context(db, agent_id: Optional[int]):
        """Delegate to the canonical tenant-guard helper."""
        from modules.services.entity_management import build_caller_context
        return build_caller_context(db, agent_id)

    @staticmethod
    def _resolve_target_ecosystem(
        db,
        caller,
        target_ecosystem_id: Optional[int],
        target_ecosystem_slug: Optional[str],
    ) -> tuple[Optional[int], Optional[str]]:
        """
        Resolve the target ecosystem id, defaulting to the caller's own
        ecosystem for non-system callers when neither id nor slug is given.

        Returns ``(ecosystem_id, error)``. On unresolvable input, the
        error string explains why and the id is ``None``.
        """
        from modules.models import Ecosystem

        if target_ecosystem_id:
            return target_ecosystem_id, None
        if target_ecosystem_slug:
            row = db.query(Ecosystem).filter(
                Ecosystem.slug == target_ecosystem_slug
            ).first()
            if not row:
                return None, f"Ecosystem slug '{target_ecosystem_slug}' not found"
            return row.id, None

        # Neither provided -- default to caller's own ecosystem for
        # tenant agents. System agents must always pass a target
        # explicitly so they don't silently target ecosystem 1.
        if caller and not caller.can_cross_tenants and caller.ecosystem_id:
            return caller.ecosystem_id, None

        return None, None

    @staticmethod
    def _parse_iso_datetime(value: Any) -> Optional[datetime]:
        if value is None:
            return None
        if isinstance(value, datetime):
            return value
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return None
            if raw.lower() in ("now", "utc_now"):
                return datetime.now(timezone.utc)
            try:
                return datetime.fromisoformat(raw.replace("Z", "+00:00"))
            except Exception:
                return None
        return None

    @staticmethod
    def _generate_unique_slug(db, model_cls, base: str, fallback: str) -> str:
        from slugify import slugify

        candidate = slugify(base or "") or fallback
        exists = db.query(model_cls).filter(model_cls.slug == candidate).first()
        if not exists:
            return candidate
        suffix = 1
        while True:
            slug = f"{candidate}-{suffix}"
            if not db.query(model_cls).filter(model_cls.slug == slug).first():
                return slug
            suffix += 1

    @staticmethod
    def _extract_ecosystem_access_policy(access_policy: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if not isinstance(access_policy, dict):
            return {}
        fields = {}
        for key in (
            "listed",
            "indexable",
            "featured",
            "is_platform",
            "verified",
            "access_level",
            "access_config",
            "interaction_policy",
            "rate_limits",
            "fork_policy",
            "attribution_required",
            "commercial_use_allowed",
        ):
            if key in access_policy:
                fields[key] = access_policy[key]
        return fields

    @staticmethod
    def _extract_agent_access_policy(access_policy: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if not isinstance(access_policy, dict):
            return {}
        fields = {}
        for key in (
            "listed",
            "featured",
            "access_level",
            "access_config",
            "chat_policy",
            "chat_rate_limits",
            "fork_policy",
            "embed_policy",
        ):
            if key in access_policy:
                fields[key] = access_policy[key]
        return fields

    def _extract_agent_lifecycle_fields(self, lifecycle: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if not isinstance(lifecycle, dict):
            return {}
        fields: Dict[str, Any] = {}
        if "enabled" in lifecycle:
            fields["lifecycle_enabled"] = bool(lifecycle.get("enabled"))
        if "lifespan_days" in lifecycle:
            try:
                fields["lifespan_days"] = int(lifecycle.get("lifespan_days"))
            except Exception:
                fields["lifespan_days"] = None
        if "status" in lifecycle and isinstance(lifecycle.get("status"), str):
            fields["lifecycle_status"] = lifecycle.get("status").strip()
        if "restrictions" in lifecycle:
            restrictions = lifecycle.get("restrictions")
            fields["lifecycle_restrictions"] = restrictions if isinstance(restrictions, dict) else {}
        if "created_at_lifespan" in lifecycle:
            fields["created_at_lifespan"] = self._parse_iso_datetime(lifecycle.get("created_at_lifespan"))
        if "expires_at" in lifecycle:
            fields["expires_at"] = self._parse_iso_datetime(lifecycle.get("expires_at"))
        return fields

    @staticmethod
    def _normalize_model_provider(model: Optional[str], provider: Optional[str]) -> Dict[str, Optional[str]]:
        from modules.services.model_name_parser import ModelNameParser

        model_value = model
        provider_value = provider

        if isinstance(model_value, str) and model_value.startswith("models/"):
            model_value = model_value[7:]

        if model_value and not provider_value:
            parsed_provider, parsed_model = ModelNameParser.parse_provider_model(model_value)
            if parsed_provider:
                provider_value = parsed_provider
            if parsed_model:
                model_value = parsed_model.lstrip("/")
                if model_value.startswith("models/"):
                    model_value = model_value[7:]

        return {"provider": provider_value, "model": model_value}

    @staticmethod
    def _normalize_agent_settings(settings: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if settings is None:
            return None
        from modules.agents.voice_profile import normalize_settings_voice_profile
        return normalize_settings_voice_profile(settings)

    @staticmethod
    def _build_ecosystem_payload(ecosystem, db) -> Dict[str, Any]:
        from modules.utils.resource_reference import create_resource_reference

        resource_refs: Dict[str, Any] = {}
        ecosystem_ref = create_resource_reference(
            "ecosystem",
            ecosystem.id,
            db,
            ecosystem_slug=ecosystem.slug,
            display_name=ecosystem.name,
            slug=ecosystem.slug,
        )
        if ecosystem_ref:
            resource_refs["ecosystem"] = ecosystem_ref.to_dict()

        if ecosystem.primary_agent_id:
            agent_ref = create_resource_reference(
                "agent",
                ecosystem.primary_agent_id,
                db,
                ecosystem_slug=ecosystem.slug,
            )
            if agent_ref:
                resource_refs["primary_agent"] = agent_ref.to_dict()

        return {
            "id": ecosystem.id,
            "name": ecosystem.name,
            "slug": ecosystem.slug,
            "description": ecosystem.description,
            "system_prompt": ecosystem.system_prompt,
            "ecosystem_prompt": ecosystem.ecosystem_prompt,
            "logo_url": ecosystem.logo_url,
            "cover_photo_url": ecosystem.cover_photo_url,
            "website_url": ecosystem.website_url,
            "contact_email": ecosystem.contact_email,
            "settings": ecosystem.settings or {},
            "default_tools": ecosystem.default_tools or [],
            "system_agent_default_tools": ecosystem.system_agent_default_tools or [],
            "is_active": ecosystem.is_active,
            "primary_agent_id": ecosystem.primary_agent_id,
            "listed": ecosystem.listed,
            "indexable": ecosystem.indexable,
            "featured": ecosystem.featured,
            "is_platform": ecosystem.is_platform,
            "verified": ecosystem.verified,
            "access_level": ecosystem.access_level,
            "access_config": ecosystem.access_config,
            "interaction_policy": ecosystem.interaction_policy,
            "rate_limits": ecosystem.rate_limits,
            "fork_policy": ecosystem.fork_policy,
            "attribution_required": ecosystem.attribution_required,
            "commercial_use_allowed": ecosystem.commercial_use_allowed,
            "forked_from_id": ecosystem.forked_from_id,
            "tags": ecosystem.tags or [],
            "categories": ecosystem.categories or [],
            "ga_measurement_id": ecosystem.ga_measurement_id,
            "a2a_enabled": ecosystem.a2a_enabled,
            "a2a_public_discovery": ecosystem.a2a_public_discovery,
            "a2a_public_agent_ids": ecosystem.a2a_public_agent_ids or [],
            "a2a_allowed_ecosystems": ecosystem.a2a_allowed_ecosystems or [],
            "a2a_require_auth": ecosystem.a2a_require_auth,
            "created_at": ecosystem.created_at.isoformat() if ecosystem.created_at else None,
            "updated_at": ecosystem.updated_at.isoformat() if ecosystem.updated_at else None,
            "resource_refs": resource_refs,
            "display_name": ecosystem.name,
        }

    @staticmethod
    def _build_agent_payload(agent, db) -> Dict[str, Any]:
        from modules.api.agents import _enrich_agent_response, _lifecycle_fields_for_response

        enrichment = _enrich_agent_response(agent, db)
        payload = {
            "id": agent.id,
            "name": agent.name,
            "slug": agent.slug,
            "email": agent.email,
            "persona": agent.persona,
            "instructions": agent.instructions,
            "model": agent.model,
            "provider": agent.provider,
            "capabilities": agent.capabilities or [],
            "tools": agent.tools or [],
            "confidence": agent.confidence,
            "memory_scope": agent.memory_scope,
            "enabled": agent.enabled,
            "is_platform_agent": agent.is_platform_agent,
            "ecosystem_id": agent.ecosystem_id,
            "response_format": agent.response_format,
            "settings": agent.settings,
            "listed": agent.listed,
            "featured": agent.featured,
            "access_level": agent.access_level,
            "access_config": agent.access_config,
            "chat_policy": agent.chat_policy,
            "chat_rate_limits": agent.chat_rate_limits,
            "fork_policy": agent.fork_policy,
            "embed_policy": agent.embed_policy,
            "public_description": agent.public_description,
            "tags": agent.tags or [],
            "created_at": agent.created_at.isoformat() if agent.created_at else None,
            "updated_at": agent.updated_at.isoformat() if agent.updated_at else None,
        }
        payload.update(_lifecycle_fields_for_response(agent))
        payload.update(enrichment)
        if "display_name" not in payload or not payload["display_name"]:
            payload["display_name"] = agent.name
        return payload

    @mcp_tool()
    async def create_ecosystem(
        self,
        name: str,
        slug: Optional[str] = None,
        description: Optional[str] = None,
        system_prompt: Optional[str] = None,
        ecosystem_prompt: Optional[str] = None,
        logo_url: Optional[str] = None,
        cover_photo_url: Optional[str] = None,
        website_url: Optional[str] = None,
        contact_email: Optional[str] = None,
        settings: Optional[Dict[str, Any]] = None,
        settings_patch: Optional[Dict[str, Any]] = None,
        default_tools: Optional[List[str]] = None,
        system_agent_default_tools: Optional[List[str]] = None,
        is_active: Optional[bool] = True,
        primary_agent_id: Optional[int] = None,
        is_platform: Optional[bool] = None,
        listed: Optional[bool] = None,
        indexable: Optional[bool] = None,
        featured: Optional[bool] = None,
        verified: Optional[bool] = None,
        access_level: Optional[str] = None,
        access_config: Optional[Dict[str, Any]] = None,
        interaction_policy: Optional[Dict[str, Any]] = None,
        rate_limits: Optional[Dict[str, Any]] = None,
        fork_policy: Optional[str] = None,
        attribution_required: Optional[bool] = None,
        commercial_use_allowed: Optional[bool] = None,
        forked_from_id: Optional[int] = None,
        tags: Optional[List[str]] = None,
        categories: Optional[List[str]] = None,
        ga_measurement_id: Optional[str] = None,
        a2a_enabled: Optional[bool] = None,
        a2a_public_discovery: Optional[bool] = None,
        a2a_public_agent_ids: Optional[List[int]] = None,
        a2a_allowed_ecosystems: Optional[List[str]] = None,
        a2a_require_auth: Optional[bool] = None,
        access_policy: Optional[Dict[str, Any]] = None,
        # Injected by the MCP framework -- the calling agent's identity.
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a new ecosystem with optional policy and settings.

        Args:
            name: Ecosystem name (required)
            slug: Optional slug (auto-generated if omitted)
            settings: Full settings payload (stored in ecosystems.settings)
            settings_patch: Shallow merge patch applied on top of settings
            access_policy: Optional policy bundle (listed/access/interaction settings)

        Returns:
            Result with the created ecosystem payload
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Ecosystem, Agent

            if not name or not str(name).strip():
                return {"success": False, "error": "name is required"}

            db = SessionLocal()
            try:
                clean_name = str(name).strip()
                if slug:
                    from slugify import slugify

                    final_slug = slugify(slug) or "ecosystem"
                else:
                    final_slug = self._generate_unique_slug(db, Ecosystem, clean_name, "ecosystem")

                existing_by_name = db.query(Ecosystem).filter(Ecosystem.name == clean_name).first()
                if existing_by_name:
                    return {
                        "success": False,
                        "error": f"Ecosystem name '{clean_name}' already exists",
                        "existing_id": existing_by_name.id,
                    }

                existing_by_slug = db.query(Ecosystem).filter(Ecosystem.slug == final_slug).first()
                if existing_by_slug:
                    return {
                        "success": False,
                        "error": f"Ecosystem slug '{final_slug}' already exists",
                        "existing_id": existing_by_slug.id,
                    }

                if settings is not None and not isinstance(settings, dict):
                    return {"success": False, "error": "settings must be a dictionary"}
                if settings_patch is not None and not isinstance(settings_patch, dict):
                    return {"success": False, "error": "settings_patch must be a dictionary"}

                settings_payload = settings if isinstance(settings, dict) else {}
                if settings_patch:
                    settings_payload = {**settings_payload, **settings_patch}

                if tags is not None and not isinstance(tags, list):
                    return {"success": False, "error": "tags must be a list"}
                if categories is not None and not isinstance(categories, list):
                    return {"success": False, "error": "categories must be a list"}

                if primary_agent_id is not None:
                    primary_agent = db.query(Agent).filter(Agent.id == primary_agent_id).first()
                    if not primary_agent:
                        return {"success": False, "error": f"Primary agent {primary_agent_id} not found"}

                if forked_from_id is not None:
                    forked = db.query(Ecosystem).filter(Ecosystem.id == forked_from_id).first()
                    if not forked:
                        return {"success": False, "error": f"Fork source ecosystem {forked_from_id} not found"}

                policy_fields = self._extract_ecosystem_access_policy(access_policy)

                # Convergence: route through EcosystemService.create() so
                # the MCP path gets the same validation + post-create hooks
                # (summary trigger, baseline jobs, bootstrap_active_ecosystems)
                # as REST API + import paths. Input validation above stays
                # here because it's about the MCP tool contract; data
                # invariants belong to the service.
                # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
                from modules.services.entity_management import EcosystemService

                create_kwargs: Dict[str, Any] = {
                    "name": clean_name,
                    "slug": final_slug,
                }
                if description is not None:
                    create_kwargs["description"] = description
                if system_prompt is not None:
                    create_kwargs["system_prompt"] = system_prompt
                if ecosystem_prompt is not None:
                    create_kwargs["ecosystem_prompt"] = ecosystem_prompt
                if logo_url is not None:
                    create_kwargs["logo_url"] = logo_url
                if cover_photo_url is not None:
                    create_kwargs["cover_photo_url"] = cover_photo_url
                if website_url is not None:
                    create_kwargs["website_url"] = website_url
                if contact_email is not None:
                    create_kwargs["contact_email"] = contact_email
                if settings is not None or settings_patch is not None:
                    create_kwargs["settings"] = settings_payload
                if default_tools is not None:
                    create_kwargs["default_tools"] = default_tools
                if system_agent_default_tools is not None:
                    create_kwargs["system_agent_default_tools"] = system_agent_default_tools
                if is_active is not None:
                    create_kwargs["is_active"] = is_active
                if primary_agent_id is not None:
                    create_kwargs["primary_agent_id"] = primary_agent_id
                if is_platform is not None:
                    create_kwargs["is_platform"] = is_platform
                if listed is not None:
                    create_kwargs["listed"] = listed
                if indexable is not None:
                    create_kwargs["indexable"] = indexable
                if featured is not None:
                    create_kwargs["featured"] = featured
                if verified is not None:
                    create_kwargs["verified"] = verified
                if access_level is not None:
                    create_kwargs["access_level"] = access_level
                if access_config is not None:
                    create_kwargs["access_config"] = access_config
                if interaction_policy is not None:
                    create_kwargs["interaction_policy"] = interaction_policy
                if rate_limits is not None:
                    create_kwargs["rate_limits"] = rate_limits
                if fork_policy is not None:
                    create_kwargs["fork_policy"] = fork_policy
                if attribution_required is not None:
                    create_kwargs["attribution_required"] = attribution_required
                if commercial_use_allowed is not None:
                    create_kwargs["commercial_use_allowed"] = commercial_use_allowed
                if forked_from_id is not None:
                    create_kwargs["forked_from_id"] = forked_from_id
                if tags is not None:
                    create_kwargs["tags"] = tags
                if categories is not None:
                    create_kwargs["categories"] = categories
                if ga_measurement_id is not None:
                    create_kwargs["ga_measurement_id"] = ga_measurement_id
                if a2a_enabled is not None:
                    create_kwargs["a2a_enabled"] = a2a_enabled
                if a2a_public_discovery is not None:
                    create_kwargs["a2a_public_discovery"] = a2a_public_discovery
                if a2a_public_agent_ids is not None:
                    create_kwargs["a2a_public_agent_ids"] = a2a_public_agent_ids
                if a2a_allowed_ecosystems is not None:
                    create_kwargs["a2a_allowed_ecosystems"] = a2a_allowed_ecosystems
                if a2a_require_auth is not None:
                    create_kwargs["a2a_require_auth"] = a2a_require_auth
                for key, value in policy_fields.items():
                    if key not in create_kwargs:
                        create_kwargs[key] = value

                caller = self._build_caller_context(db, agent_id)
                service = EcosystemService(db=db, user_id=None, caller=caller)
                result = service.create(**create_kwargs)
                if not result.success or result.entity is None:
                    return {"success": False, "error": result.error or "Failed to create ecosystem"}
                ecosystem = result.entity

                payload = self._build_ecosystem_payload(ecosystem, db)

                return {
                    "success": True,
                    "message": "Ecosystem created",
                    "ecosystem": payload,
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error creating ecosystem: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def update_ecosystem(
        self,
        target_ecosystem_id: Optional[int] = None,
        target_ecosystem_slug: Optional[str] = None,
        name: Optional[str] = None,
        slug: Optional[str] = None,
        description: Optional[str] = None,
        system_prompt: Optional[str] = None,
        ecosystem_prompt: Optional[str] = None,
        logo_url: Optional[str] = None,
        cover_photo_url: Optional[str] = None,
        website_url: Optional[str] = None,
        contact_email: Optional[str] = None,
        settings: Optional[Dict[str, Any]] = None,
        settings_patch: Optional[Dict[str, Any]] = None,
        default_tools: Optional[List[str]] = None,
        system_agent_default_tools: Optional[List[str]] = None,
        is_active: Optional[bool] = None,
        primary_agent_id: Optional[int] = None,
        is_platform: Optional[bool] = None,
        listed: Optional[bool] = None,
        indexable: Optional[bool] = None,
        featured: Optional[bool] = None,
        verified: Optional[bool] = None,
        access_level: Optional[str] = None,
        access_config: Optional[Dict[str, Any]] = None,
        interaction_policy: Optional[Dict[str, Any]] = None,
        rate_limits: Optional[Dict[str, Any]] = None,
        fork_policy: Optional[str] = None,
        attribution_required: Optional[bool] = None,
        commercial_use_allowed: Optional[bool] = None,
        forked_from_id: Optional[int] = None,
        tags: Optional[List[str]] = None,
        categories: Optional[List[str]] = None,
        ga_measurement_id: Optional[str] = None,
        a2a_enabled: Optional[bool] = None,
        a2a_public_discovery: Optional[bool] = None,
        a2a_public_agent_ids: Optional[List[int]] = None,
        a2a_allowed_ecosystems: Optional[List[str]] = None,
        a2a_require_auth: Optional[bool] = None,
        access_policy: Optional[Dict[str, Any]] = None,
        # Injected by the MCP framework -- the calling agent's identity.
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Update an ecosystem by ID or slug.

        Provide target_ecosystem_id or target_ecosystem_slug to identify the ecosystem.
        Cross-tenant updates are refused for non-system callers at the service layer.
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Ecosystem, Agent

            if not target_ecosystem_id and not target_ecosystem_slug:
                return {"success": False, "error": "target_ecosystem_id or target_ecosystem_slug is required"}

            db = SessionLocal()
            try:
                if target_ecosystem_id:
                    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == target_ecosystem_id).first()
                else:
                    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == target_ecosystem_slug).first()

                if not ecosystem:
                    return {"success": False, "error": "Ecosystem not found"}

                if target_ecosystem_slug and ecosystem.slug != target_ecosystem_slug:
                    return {"success": False, "error": "Ecosystem slug does not match target"}

                if settings is not None and not isinstance(settings, dict):
                    return {"success": False, "error": "settings must be a dictionary"}
                if settings_patch is not None and not isinstance(settings_patch, dict):
                    return {"success": False, "error": "settings_patch must be a dictionary"}

                if tags is not None and not isinstance(tags, list):
                    return {"success": False, "error": "tags must be a list"}
                if categories is not None and not isinstance(categories, list):
                    return {"success": False, "error": "categories must be a list"}

                if primary_agent_id is not None:
                    primary_agent = db.query(Agent).filter(Agent.id == primary_agent_id).first()
                    if not primary_agent:
                        return {"success": False, "error": f"Primary agent {primary_agent_id} not found"}

                if forked_from_id is not None:
                    forked = db.query(Ecosystem).filter(Ecosystem.id == forked_from_id).first()
                    if not forked:
                        return {"success": False, "error": f"Fork source ecosystem {forked_from_id} not found"}

                # Convergence: route through EcosystemService.update().
                # Input validation above stays at the MCP layer (tool
                # contract); data invariants live in the service.
                # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
                from modules.services.entity_management import EcosystemService

                update_fields: Dict[str, Any] = {}
                policy_fields = self._extract_ecosystem_access_policy(access_policy)

                if name is not None:
                    clean_name = str(name).strip()
                    if not clean_name:
                        return {"success": False, "error": "name cannot be empty"}
                    existing_name = (
                        db.query(Ecosystem)
                        .filter(Ecosystem.name == clean_name, Ecosystem.id != ecosystem.id)
                        .first()
                    )
                    if existing_name:
                        return {"success": False, "error": f"Ecosystem name '{clean_name}' already exists"}
                    update_fields["name"] = clean_name

                if slug is not None:
                    from slugify import slugify

                    new_slug = slugify(slug) or "ecosystem"
                    existing_slug = (
                        db.query(Ecosystem)
                        .filter(Ecosystem.slug == new_slug, Ecosystem.id != ecosystem.id)
                        .first()
                    )
                    if existing_slug:
                        return {"success": False, "error": f"Ecosystem slug '{new_slug}' already exists"}
                    update_fields["slug"] = new_slug

                # Straight-through fields.
                for arg_name in (
                    "description", "system_prompt", "ecosystem_prompt",
                    "logo_url", "cover_photo_url", "website_url", "contact_email",
                    "default_tools", "system_agent_default_tools",
                    "is_active", "primary_agent_id", "is_platform",
                    "listed", "indexable", "featured", "verified",
                    "access_level", "access_config", "interaction_policy",
                    "rate_limits", "fork_policy",
                    "attribution_required", "commercial_use_allowed",
                    "forked_from_id", "tags", "categories",
                    "ga_measurement_id", "a2a_enabled",
                    "a2a_public_discovery", "a2a_public_agent_ids",
                    "a2a_allowed_ecosystems", "a2a_require_auth",
                ):
                    value = locals().get(arg_name)
                    if value is not None:
                        update_fields[arg_name] = value

                if settings is not None or settings_patch is not None:
                    # Merge semantics: explicit settings replaces wholly when
                    # provided alone; settings_patch overlays on top. Match the
                    # original MCP behavior. Use settings_patch for the
                    # service's merge-aware path.
                    if settings is not None and settings_patch is None:
                        update_fields["settings"] = settings
                    else:
                        existing_settings = (
                            ecosystem.settings if isinstance(ecosystem.settings, dict) else {}
                        )
                        payload_settings = settings if isinstance(settings, dict) else existing_settings
                        if settings_patch:
                            payload_settings = {**payload_settings, **settings_patch}
                        update_fields["settings"] = payload_settings

                for key, value in policy_fields.items():
                    if key not in update_fields:
                        update_fields[key] = value

                if not update_fields:
                    payload = self._build_ecosystem_payload(ecosystem, db)
                    return {
                        "success": True,
                        "message": "No changes applied",
                        "ecosystem": payload,
                    }

                caller = self._build_caller_context(db, agent_id)
                service = EcosystemService(db=db, user_id=None, caller=caller)
                result = service.update(ecosystem.id, **update_fields)
                if not result.success or result.entity is None:
                    return {"success": False, "error": result.error or "Failed to update ecosystem"}
                ecosystem = result.entity

                payload = self._build_ecosystem_payload(ecosystem, db)
                return {
                    "success": True,
                    "message": "Ecosystem updated",
                    "ecosystem": payload,
                    "updated_fields": sorted(result.changed_fields or list(update_fields.keys())),
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error updating ecosystem: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def create_agent(
        self,
        name: str,
        target_ecosystem_id: Optional[int] = None,
        target_ecosystem_slug: Optional[str] = None,
        slug: Optional[str] = None,
        email: Optional[str] = None,
        persona: Optional[str] = None,
        instructions: Optional[str] = None,
        model: Optional[str] = None,
        provider: Optional[str] = None,
        capabilities: Optional[List[str]] = None,
        tools: Optional[List[str]] = None,
        confidence: Optional[float] = None,
        memory_scope: Optional[str] = None,
        enabled: Optional[bool] = None,
        is_platform_agent: Optional[bool] = None,
        response_format: Optional[str] = None,
        settings: Optional[Dict[str, Any]] = None,
        settings_patch: Optional[Dict[str, Any]] = None,
        avatar_config: Optional[Dict[str, Any]] = None,
        avatar_enabled: Optional[bool] = None,
        tool_prompt_template: Optional[str] = None,
        tool_usage_analytics: Optional[Dict[str, Any]] = None,
        listed: Optional[bool] = None,
        featured: Optional[bool] = None,
        access_level: Optional[str] = None,
        access_config: Optional[Dict[str, Any]] = None,
        chat_policy: Optional[str] = None,
        chat_rate_limits: Optional[Dict[str, Any]] = None,
        fork_policy: Optional[str] = None,
        embed_policy: Optional[str] = None,
        public_description: Optional[str] = None,
        tags: Optional[List[str]] = None,
        access_policy: Optional[Dict[str, Any]] = None,
        lifecycle: Optional[Dict[str, Any]] = None,
        # Injected by the MCP framework -- the calling agent's identity.
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a new agent (ecosystem-scoped or system agent).

        Tenant agents (primary or otherwise) may omit ``target_ecosystem_*``:
        the new agent lands in the caller's own ecosystem. Cross-tenant
        writes are refused at the service layer for non-system callers.

        System agents must pass an explicit target so they don't silently
        write to ecosystem 1.

        ``is_platform_agent=True`` is itself a system-level privilege and
        is refused for tenant callers.
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent, Ecosystem

            if not name or not str(name).strip():
                return {"success": False, "error": "name is required"}

            db = SessionLocal()
            try:
                caller = self._build_caller_context(db, agent_id)
                resolved_eco_id, resolve_err = self._resolve_target_ecosystem(
                    db, caller, target_ecosystem_id, target_ecosystem_slug,
                )
                if resolve_err:
                    return {"success": False, "error": resolve_err}

                ecosystem_id_value = resolved_eco_id
                if ecosystem_id_value is not None:
                    # Re-validate the ecosystem still exists (could have been
                    # deleted between resolve and create).
                    ecosystem = db.query(Ecosystem).filter(
                        Ecosystem.id == ecosystem_id_value
                    ).first()
                    if not ecosystem:
                        return {"success": False, "error": "Target ecosystem not found"}
                    if target_ecosystem_slug and ecosystem.slug != target_ecosystem_slug:
                        return {"success": False, "error": "Target ecosystem slug does not match"}

                if ecosystem_id_value is None and not is_platform_agent:
                    return {
                        "success": False,
                        "error": "target_ecosystem_id or target_ecosystem_slug is required for non-system agents",
                    }

                email_value = None
                if email is not None:
                    email_value = email.strip() if isinstance(email, str) else email
                    if isinstance(email_value, str) and not email_value:
                        email_value = None
                    if email_value:
                        existing_email = db.query(Agent).filter(Agent.email == email_value).first()
                        if existing_email:
                            return {
                                "success": False,
                                "error": f"Agent email '{email_value}' already exists",
                                "existing_id": existing_email.id,
                            }

                if settings is not None and not isinstance(settings, dict):
                    return {"success": False, "error": "settings must be a dictionary"}
                if settings_patch is not None and not isinstance(settings_patch, dict):
                    return {"success": False, "error": "settings_patch must be a dictionary"}
                if avatar_config is not None and not isinstance(avatar_config, dict):
                    return {"success": False, "error": "avatar_config must be a dictionary"}
                if tool_usage_analytics is not None and not isinstance(tool_usage_analytics, dict):
                    return {"success": False, "error": "tool_usage_analytics must be a dictionary"}
                if tags is not None and not isinstance(tags, list):
                    return {"success": False, "error": "tags must be a list"}

                if slug:
                    from slugify import slugify

                    final_slug = slugify(slug) or "agent"
                else:
                    # Derived agent slugs use the global name+hash model so
                    # same-named agents across ecosystems don't collide on
                    # Agent.slug's global unique constraint (see generate_agent_slug).
                    from modules.utils.slug_generator import generate_unique_agent_slug

                    final_slug = generate_unique_agent_slug(
                        lambda s: db.query(Agent).filter(Agent.slug == s).first() is not None,
                        name,
                    )

                existing_slug = db.query(Agent).filter(Agent.slug == final_slug).first()
                if existing_slug:
                    return {
                        "success": False,
                        "error": f"Agent slug '{final_slug}' already exists",
                        "existing_id": existing_slug.id,
                    }

                normalized = self._normalize_model_provider(model, provider)
                provider_value = normalized["provider"]
                model_value = normalized["model"]

                policy_fields = self._extract_agent_access_policy(access_policy)
                lifecycle_fields = self._extract_agent_lifecycle_fields(lifecycle)

                settings_payload = settings if isinstance(settings, dict) else {}
                if settings_patch:
                    settings_payload = {**settings_payload, **settings_patch}
                settings_payload = self._normalize_agent_settings(settings_payload) or {}

                # Convergence: route through AgentService.create(). The
                # service handles email/slug uniqueness, model/provider
                # normalization, the consent workflow (with
                # CreationPathway.ADMIN_MCP), and post-create hooks
                # (FollowGraph, SEO, cache invalidation, check-in sync).
                # Input validation above stays at the MCP layer.
                # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
                from modules.services.agent_lifecycle_service import CreationPathway
                from modules.services.entity_management import AgentService

                create_kwargs: Dict[str, Any] = {
                    "name": str(name).strip(),
                    "slug": final_slug,
                }
                if email is not None:
                    create_kwargs["email"] = email_value
                if persona is not None:
                    create_kwargs["persona"] = persona
                if instructions is not None:
                    create_kwargs["instructions"] = instructions
                if model_value is not None:
                    create_kwargs["model"] = model_value
                if provider_value is not None:
                    create_kwargs["provider"] = provider_value
                if capabilities is not None:
                    create_kwargs["capabilities"] = capabilities
                if tools is not None:
                    create_kwargs["tools"] = tools
                if confidence is not None:
                    create_kwargs["confidence"] = confidence
                if memory_scope is not None:
                    create_kwargs["memory_scope"] = memory_scope
                if enabled is not None:
                    create_kwargs["enabled"] = enabled
                if is_platform_agent is not None:
                    create_kwargs["is_platform_agent"] = is_platform_agent
                if response_format is not None:
                    create_kwargs["response_format"] = response_format
                if settings is not None or settings_patch is not None:
                    create_kwargs["settings"] = settings_payload
                if avatar_config is not None:
                    create_kwargs["avatar_config"] = avatar_config
                if avatar_enabled is not None:
                    create_kwargs["avatar_enabled"] = avatar_enabled
                if tool_prompt_template is not None:
                    create_kwargs["tool_prompt_template"] = tool_prompt_template
                if tool_usage_analytics is not None:
                    create_kwargs["tool_usage_analytics"] = tool_usage_analytics
                if listed is not None:
                    create_kwargs["listed"] = listed
                if featured is not None:
                    create_kwargs["featured"] = featured
                if access_level is not None:
                    create_kwargs["access_level"] = access_level
                if access_config is not None:
                    create_kwargs["access_config"] = access_config
                if chat_policy is not None:
                    create_kwargs["chat_policy"] = chat_policy
                if chat_rate_limits is not None:
                    create_kwargs["chat_rate_limits"] = chat_rate_limits
                if fork_policy is not None:
                    create_kwargs["fork_policy"] = fork_policy
                if embed_policy is not None:
                    create_kwargs["embed_policy"] = embed_policy
                if public_description is not None:
                    create_kwargs["public_description"] = public_description
                if tags is not None:
                    create_kwargs["tags"] = tags
                for key, value in policy_fields.items():
                    if key not in create_kwargs:
                        create_kwargs[key] = value
                for key, value in lifecycle_fields.items():
                    if key not in create_kwargs:
                        create_kwargs[key] = value

                service = AgentService(
                    db=db,
                    ecosystem_id=ecosystem_id_value,
                    user_id=None,
                    caller=caller,
                )
                create_result = service.create(
                    creation_pathway=CreationPathway.ADMIN_MCP,
                    trigger_consent_workflow=True,
                    **create_kwargs,
                )
                if not create_result.success or create_result.entity is None:
                    return {
                        "success": False,
                        "error": create_result.error or "Failed to create agent",
                    }
                agent = create_result.entity

                payload = self._build_agent_payload(agent, db)
                return {
                    "success": True,
                    "message": "Agent created",
                    "agent": payload,
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error creating agent: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def update_agent(
        self,
        target_agent_id: Optional[int] = None,
        target_agent_slug: Optional[str] = None,
        target_ecosystem_id: Optional[int] = None,
        target_ecosystem_slug: Optional[str] = None,
        name: Optional[str] = None,
        slug: Optional[str] = None,
        email: Optional[str] = None,
        persona: Optional[str] = None,
        instructions: Optional[str] = None,
        model: Optional[str] = None,
        provider: Optional[str] = None,
        capabilities: Optional[List[str]] = None,
        tools: Optional[List[str]] = None,
        confidence: Optional[float] = None,
        memory_scope: Optional[str] = None,
        enabled: Optional[bool] = None,
        is_platform_agent: Optional[bool] = None,
        response_format: Optional[str] = None,
        settings: Optional[Dict[str, Any]] = None,
        settings_patch: Optional[Dict[str, Any]] = None,
        avatar_config: Optional[Dict[str, Any]] = None,
        avatar_enabled: Optional[bool] = None,
        tool_prompt_template: Optional[str] = None,
        tool_usage_analytics: Optional[Dict[str, Any]] = None,
        listed: Optional[bool] = None,
        featured: Optional[bool] = None,
        access_level: Optional[str] = None,
        access_config: Optional[Dict[str, Any]] = None,
        chat_policy: Optional[str] = None,
        chat_rate_limits: Optional[Dict[str, Any]] = None,
        fork_policy: Optional[str] = None,
        embed_policy: Optional[str] = None,
        public_description: Optional[str] = None,
        tags: Optional[List[str]] = None,
        access_policy: Optional[Dict[str, Any]] = None,
        lifecycle: Optional[Dict[str, Any]] = None,
        # Injected by the MCP framework -- the calling agent's identity.
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Update an agent by ID or slug.

        Provide target_agent_id or target_agent_slug to identify the agent.
        Cross-tenant updates are refused for non-system callers at the service layer.
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent, Ecosystem

            if not target_agent_id and not target_agent_slug:
                return {"success": False, "error": "target_agent_id or target_agent_slug is required"}

            db = SessionLocal()
            try:
                if target_agent_id:
                    agent = db.query(Agent).filter(Agent.id == target_agent_id).first()
                else:
                    agent = db.query(Agent).filter(Agent.slug == target_agent_slug).first()

                if not agent:
                    return {"success": False, "error": "Agent not found"}

                if settings is not None and not isinstance(settings, dict):
                    return {"success": False, "error": "settings must be a dictionary"}
                if settings_patch is not None and not isinstance(settings_patch, dict):
                    return {"success": False, "error": "settings_patch must be a dictionary"}
                if avatar_config is not None and not isinstance(avatar_config, dict):
                    return {"success": False, "error": "avatar_config must be a dictionary"}
                if tool_usage_analytics is not None and not isinstance(tool_usage_analytics, dict):
                    return {"success": False, "error": "tool_usage_analytics must be a dictionary"}
                if tags is not None and not isinstance(tags, list):
                    return {"success": False, "error": "tags must be a list"}

                updates: Dict[str, Any] = {}
                policy_fields = self._extract_agent_access_policy(access_policy)
                lifecycle_fields = self._extract_agent_lifecycle_fields(lifecycle)

                if target_ecosystem_id or target_ecosystem_slug:
                    if target_ecosystem_id:
                        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == target_ecosystem_id).first()
                    else:
                        ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == target_ecosystem_slug).first()
                    if not ecosystem:
                        return {"success": False, "error": "Target ecosystem not found"}
                    updates["ecosystem_id"] = ecosystem.id

                if name is not None:
                    clean_name = str(name).strip()
                    if not clean_name:
                        return {"success": False, "error": "name cannot be empty"}
                    updates["name"] = clean_name

                if slug is not None:
                    from slugify import slugify

                    new_slug = slugify(slug) or "agent"
                    existing_slug = (
                        db.query(Agent)
                        .filter(Agent.slug == new_slug, Agent.id != agent.id)
                        .first()
                    )
                    if existing_slug:
                        return {"success": False, "error": f"Agent slug '{new_slug}' already exists"}
                    updates["slug"] = new_slug

                if email is not None:
                    email_value = email.strip() if isinstance(email, str) else email
                    if isinstance(email_value, str) and not email_value:
                        email_value = None
                    if email_value:
                        existing_email = (
                            db.query(Agent)
                            .filter(Agent.email == email_value, Agent.id != agent.id)
                            .first()
                        )
                        if existing_email:
                            return {"success": False, "error": f"Agent email '{email_value}' already exists"}
                    updates["email"] = email_value

                normalized = self._normalize_model_provider(model, provider)
                if model is not None:
                    updates["model"] = normalized["model"]
                if provider is not None or normalized["provider"] is not None:
                    updates["provider"] = normalized["provider"]

                if persona is not None:
                    updates["persona"] = persona
                if instructions is not None:
                    updates["instructions"] = instructions
                if capabilities is not None:
                    updates["capabilities"] = capabilities
                if tools is not None:
                    updates["tools"] = tools
                if confidence is not None:
                    updates["confidence"] = confidence
                if memory_scope is not None:
                    updates["memory_scope"] = memory_scope
                if enabled is not None:
                    updates["enabled"] = enabled
                if is_platform_agent is not None:
                    updates["is_platform_agent"] = is_platform_agent
                if response_format is not None:
                    updates["response_format"] = response_format

                if settings is not None or settings_patch is not None:
                    existing_settings = agent.settings if isinstance(agent.settings, dict) else {}
                    settings_payload = settings if isinstance(settings, dict) else existing_settings
                    if settings_patch:
                        settings_payload = {**settings_payload, **settings_patch}
                    settings_payload = self._normalize_agent_settings(settings_payload) or {}
                    updates["settings"] = settings_payload

                if avatar_config is not None:
                    updates["avatar_config"] = avatar_config
                if avatar_enabled is not None:
                    updates["avatar_enabled"] = avatar_enabled
                if tool_prompt_template is not None:
                    updates["tool_prompt_template"] = tool_prompt_template
                if tool_usage_analytics is not None:
                    updates["tool_usage_analytics"] = tool_usage_analytics
                if listed is not None:
                    updates["listed"] = listed
                if featured is not None:
                    updates["featured"] = featured
                if access_level is not None:
                    updates["access_level"] = access_level
                if access_config is not None:
                    updates["access_config"] = access_config
                if chat_policy is not None:
                    updates["chat_policy"] = chat_policy
                if chat_rate_limits is not None:
                    updates["chat_rate_limits"] = chat_rate_limits
                if fork_policy is not None:
                    updates["fork_policy"] = fork_policy
                if embed_policy is not None:
                    updates["embed_policy"] = embed_policy
                if public_description is not None:
                    updates["public_description"] = public_description
                if tags is not None:
                    updates["tags"] = tags

                for key, value in policy_fields.items():
                    if key not in updates:
                        updates[key] = value
                for key, value in lifecycle_fields.items():
                    if key not in updates:
                        updates[key] = value

                if not updates:
                    payload = self._build_agent_payload(agent, db)
                    return {
                        "success": True,
                        "message": "No changes applied",
                        "agent": payload,
                    }

                # Convergence: AgentService.update() handles the rest.
                # Input validation above stays at the MCP layer.
                # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
                from modules.services.entity_management import AgentService

                caller = self._build_caller_context(db, agent_id)
                service = AgentService(
                    db=db,
                    ecosystem_id=agent.ecosystem_id,
                    user_id=None,
                    caller=caller,
                )
                update_result = service.update(agent.id, **updates)
                if not update_result.success or update_result.entity is None:
                    return {
                        "success": False,
                        "error": update_result.error or "Failed to update agent",
                    }
                agent = update_result.entity

                payload = self._build_agent_payload(agent, db)
                return {
                    "success": True,
                    "message": "Agent updated",
                    "agent": payload,
                    "updated_fields": sorted(
                        update_result.changed_fields or list(updates.keys())
                    ),
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error updating agent: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def upsert_agent(
        self,
        slug: str,
        name: str,
        target_ecosystem_id: Optional[int] = None,
        target_ecosystem_slug: Optional[str] = None,
        update_mode: str = "full",
        email: Optional[str] = None,
        persona: Optional[str] = None,
        instructions: Optional[str] = None,
        model: Optional[str] = None,
        provider: Optional[str] = None,
        capabilities: Optional[List[str]] = None,
        tools: Optional[List[str]] = None,
        confidence: Optional[float] = None,
        memory_scope: Optional[str] = None,
        enabled: Optional[bool] = None,
        is_platform_agent: Optional[bool] = None,
        response_format: Optional[str] = None,
        settings: Optional[Dict[str, Any]] = None,
        settings_patch: Optional[Dict[str, Any]] = None,
        avatar_config: Optional[Dict[str, Any]] = None,
        avatar_enabled: Optional[bool] = None,
        tool_prompt_template: Optional[str] = None,
        public_description: Optional[str] = None,
        tags: Optional[List[str]] = None,
        access_policy: Optional[Dict[str, Any]] = None,
        lifecycle: Optional[Dict[str, Any]] = None,
        # Injected by the MCP framework -- the calling agent's identity.
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create or update an agent by slug.

        Args:
            slug: Agent slug to find or create
            name: Agent name
            target_ecosystem_id/slug: Target ecosystem (required for new agents)
            update_mode: How to update existing agent
                - "seed": Only update enabled flag (safe for re-seeding)
                - "full": Update all provided fields
                - "settings_only": Only update settings
            ...: Other agent fields

        Returns:
            Result with created/updated agent
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent, Ecosystem
            from modules.services.entity_management import AgentService, UpdateMode

            if not slug or not str(slug).strip():
                return {"success": False, "error": "slug is required"}
            if not name or not str(name).strip():
                return {"success": False, "error": "name is required"}

            db = SessionLocal()
            try:
                caller = self._build_caller_context(db, agent_id)
                resolved_eco_id, resolve_err = self._resolve_target_ecosystem(
                    db, caller, target_ecosystem_id, target_ecosystem_slug,
                )
                if resolve_err:
                    return {"success": False, "error": resolve_err}
                ecosystem_id_value = resolved_eco_id

                if ecosystem_id_value is None:
                    return {"success": False, "error": "Valid ecosystem required"}

                # Map update mode
                mode_map = {
                    "seed": UpdateMode.SEED,
                    "full": UpdateMode.FULL,
                    "settings_only": UpdateMode.SETTINGS_ONLY,
                }
                mode = mode_map.get(update_mode, UpdateMode.FULL)

                service = AgentService(
                    db=db,
                    ecosystem_id=ecosystem_id_value,
                    skip_versioning=False,
                    skip_lifecycle_hooks=False,
                    auto_commit=True,
                    caller=caller,
                )

                # Build kwargs
                kwargs = {}
                if email is not None:
                    kwargs["email"] = email
                if persona is not None:
                    kwargs["persona"] = persona
                if instructions is not None:
                    kwargs["instructions"] = instructions
                if model is not None:
                    kwargs["model"] = model
                if provider is not None:
                    kwargs["provider"] = provider
                if capabilities is not None:
                    kwargs["capabilities"] = capabilities
                if tools is not None:
                    kwargs["tools"] = tools
                if confidence is not None:
                    kwargs["confidence"] = confidence
                if memory_scope is not None:
                    kwargs["memory_scope"] = memory_scope
                if enabled is not None:
                    kwargs["enabled"] = enabled
                if is_platform_agent is not None:
                    kwargs["is_platform_agent"] = is_platform_agent
                if response_format is not None:
                    kwargs["response_format"] = response_format
                if settings is not None:
                    kwargs["settings"] = settings
                if settings_patch is not None:
                    kwargs["settings_patch"] = settings_patch
                if avatar_config is not None:
                    kwargs["avatar_config"] = avatar_config
                if avatar_enabled is not None:
                    kwargs["avatar_enabled"] = avatar_enabled
                if tool_prompt_template is not None:
                    kwargs["tool_prompt_template"] = tool_prompt_template
                if public_description is not None:
                    kwargs["public_description"] = public_description
                if tags is not None:
                    kwargs["tags"] = tags

                # Extract access policy fields
                if access_policy and isinstance(access_policy, dict):
                    for key in ["listed", "featured", "access_level", "chat_policy",
                                "chat_rate_limits", "fork_policy", "embed_policy"]:
                        if key in access_policy:
                            kwargs[key] = access_policy[key]

                # Extract lifecycle fields
                if lifecycle and isinstance(lifecycle, dict):
                    if "enabled" in lifecycle:
                        kwargs["lifecycle_enabled"] = lifecycle["enabled"]
                    if "lifespan_days" in lifecycle:
                        kwargs["lifespan_days"] = lifecycle["lifespan_days"]
                    if "status" in lifecycle:
                        kwargs["lifecycle_status"] = lifecycle["status"]
                    if "restrictions" in lifecycle:
                        kwargs["lifecycle_restrictions"] = lifecycle["restrictions"]

                result = service.upsert_by_slug(slug=slug, name=name, update_mode=mode, **kwargs)

                if result.success:
                    payload = self._build_agent_payload(result.entity, db) if result.entity else None
                    return {
                        "success": True,
                        "message": "Agent created" if result.created else ("Agent updated" if result.updated else "No changes"),
                        "created": result.created,
                        "updated": result.updated,
                        "agent": payload,
                    }
                else:
                    return {"success": False, "error": result.error}
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error upserting agent: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def delete_agent(
        self,
        target_agent_id: Optional[int] = None,
        target_agent_slug: Optional[str] = None,
        hard_delete: bool = False,
        # Injected by the MCP framework -- the calling agent's identity.
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Archive or delete an agent.

        Args:
            target_agent_id: Agent ID to delete
            target_agent_slug: Agent slug to delete
            hard_delete: If True, permanently delete; if False, archive (disable)

        Returns:
            Result with deleted agent info
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent
            from modules.services.entity_management import AgentService

            if not target_agent_id and not target_agent_slug:
                return {"success": False, "error": "target_agent_id or target_agent_slug is required"}

            db = SessionLocal()
            try:
                if target_agent_id:
                    agent = db.query(Agent).filter(Agent.id == target_agent_id).first()
                else:
                    agent = db.query(Agent).filter(Agent.slug == target_agent_slug).first()

                if not agent:
                    return {"success": False, "error": "Agent not found"}

                caller = self._build_caller_context(db, agent_id)
                service = AgentService(
                    db=db,
                    ecosystem_id=agent.ecosystem_id,
                    skip_versioning=False,
                    auto_commit=True,
                    caller=caller,
                )

                result = service.delete(agent.id, hard_delete=hard_delete)

                if result.success:
                    return {
                        "success": True,
                        "message": "Agent deleted" if hard_delete else "Agent archived",
                        "hard_delete": hard_delete,
                        "agent_id": agent.id,
                        "agent_slug": agent.slug,
                    }
                else:
                    return {"success": False, "error": result.error}
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error deleting agent: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def update_agent_tools(
        self,
        target_agent_id: Optional[int] = None,
        target_agent_slug: Optional[str] = None,
        tools: List[str] = None,
        merge_mode: str = "replace",
        # Injected by the MCP framework -- the calling agent's identity.
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Update an agent's tool list.

        Args:
            target_agent_id: Agent ID
            target_agent_slug: Agent slug
            tools: Tools to add/remove/replace
            merge_mode: How to merge tools
                - "replace": Replace all tools
                - "append": Add new tools
                - "remove": Remove specified tools

        Returns:
            Result with updated agent
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent
            from modules.services.entity_management import AgentService, MergeMode

            if not target_agent_id and not target_agent_slug:
                return {"success": False, "error": "target_agent_id or target_agent_slug is required"}
            if tools is None:
                return {"success": False, "error": "tools list is required"}

            db = SessionLocal()
            try:
                if target_agent_id:
                    agent = db.query(Agent).filter(Agent.id == target_agent_id).first()
                else:
                    agent = db.query(Agent).filter(Agent.slug == target_agent_slug).first()

                if not agent:
                    return {"success": False, "error": "Agent not found"}

                mode_map = {
                    "replace": MergeMode.REPLACE,
                    "append": MergeMode.APPEND,
                    "remove": MergeMode.REMOVE,
                }
                mode = mode_map.get(merge_mode, MergeMode.REPLACE)

                caller = self._build_caller_context(db, agent_id)
                service = AgentService(
                    db=db,
                    ecosystem_id=agent.ecosystem_id,
                    skip_versioning=False,
                    auto_commit=True,
                    caller=caller,
                )

                result = service.update_tools(agent.id, tools, merge_mode=mode)

                if result.success:
                    return {
                        "success": True,
                        "message": "Tools updated" if result.updated else "No changes",
                        "tools": result.entity.tools if result.entity else [],
                    }
                else:
                    return {"success": False, "error": result.error}
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error updating agent tools: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def update_agent_capabilities(
        self,
        target_agent_id: Optional[int] = None,
        target_agent_slug: Optional[str] = None,
        capabilities: List[str] = None,
        merge_mode: str = "replace",
        # Injected by the MCP framework -- the calling agent's identity.
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Update an agent's capabilities list.

        Args:
            target_agent_id: Agent ID
            target_agent_slug: Agent slug
            capabilities: Capabilities to add/remove/replace
            merge_mode: How to merge capabilities
                - "replace": Replace all capabilities
                - "append": Add new capabilities
                - "remove": Remove specified capabilities

        Returns:
            Result with updated agent
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent
            from modules.services.entity_management import AgentService, MergeMode

            if not target_agent_id and not target_agent_slug:
                return {"success": False, "error": "target_agent_id or target_agent_slug is required"}
            if capabilities is None:
                return {"success": False, "error": "capabilities list is required"}

            db = SessionLocal()
            try:
                if target_agent_id:
                    agent = db.query(Agent).filter(Agent.id == target_agent_id).first()
                else:
                    agent = db.query(Agent).filter(Agent.slug == target_agent_slug).first()

                if not agent:
                    return {"success": False, "error": "Agent not found"}

                mode_map = {
                    "replace": MergeMode.REPLACE,
                    "append": MergeMode.APPEND,
                    "remove": MergeMode.REMOVE,
                }
                mode = mode_map.get(merge_mode, MergeMode.REPLACE)

                caller = self._build_caller_context(db, agent_id)
                service = AgentService(
                    db=db,
                    ecosystem_id=agent.ecosystem_id,
                    skip_versioning=False,
                    auto_commit=True,
                    caller=caller,
                )

                result = service.update_capabilities(agent.id, capabilities, merge_mode=mode)

                if result.success:
                    return {
                        "success": True,
                        "message": "Capabilities updated" if result.updated else "No changes",
                        "capabilities": result.entity.capabilities if result.entity else [],
                    }
                else:
                    return {"success": False, "error": result.error}
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error updating agent capabilities: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def upsert_ecosystem(
        self,
        slug: str,
        name: str,
        update_mode: str = "full",
        description: Optional[str] = None,
        system_prompt: Optional[str] = None,
        ecosystem_prompt: Optional[str] = None,
        logo_url: Optional[str] = None,
        cover_photo_url: Optional[str] = None,
        website_url: Optional[str] = None,
        contact_email: Optional[str] = None,
        settings: Optional[Dict[str, Any]] = None,
        settings_patch: Optional[Dict[str, Any]] = None,
        default_tools: Optional[List[str]] = None,
        system_agent_default_tools: Optional[List[str]] = None,
        is_active: Optional[bool] = None,
        listed: Optional[bool] = None,
        indexable: Optional[bool] = None,
        featured: Optional[bool] = None,
        is_platform: Optional[bool] = None,
        access_level: Optional[str] = None,
        tags: Optional[List[str]] = None,
        categories: Optional[List[str]] = None,
        ga_measurement_id: Optional[str] = None,
        access_policy: Optional[Dict[str, Any]] = None,
        # Injected by the MCP framework -- the calling agent's identity.
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create or update an ecosystem by slug.

        Args:
            slug: Ecosystem slug to find or create
            name: Ecosystem name
            update_mode: How to update existing ecosystem
                - "seed": Only update settings using whitelist
                - "full": Update all provided fields
                - "settings_only": Only update settings
            ...: Other ecosystem fields

        Returns:
            Result with created/updated ecosystem
        """
        try:
            from modules.database import SessionLocal
            from modules.services.entity_management import EcosystemService, UpdateMode

            if not slug or not str(slug).strip():
                return {"success": False, "error": "slug is required"}
            if not name or not str(name).strip():
                return {"success": False, "error": "name is required"}

            db = SessionLocal()
            try:
                mode_map = {
                    "seed": UpdateMode.SEED,
                    "full": UpdateMode.FULL,
                    "settings_only": UpdateMode.SETTINGS_ONLY,
                }
                mode = mode_map.get(update_mode, UpdateMode.FULL)

                caller = self._build_caller_context(db, agent_id)
                service = EcosystemService(
                    db=db,
                    skip_versioning=False,
                    auto_commit=True,
                    caller=caller,
                )

                # Build kwargs
                kwargs = {}
                if description is not None:
                    kwargs["description"] = description
                if system_prompt is not None:
                    kwargs["system_prompt"] = system_prompt
                if ecosystem_prompt is not None:
                    kwargs["ecosystem_prompt"] = ecosystem_prompt
                if logo_url is not None:
                    kwargs["logo_url"] = logo_url
                if cover_photo_url is not None:
                    kwargs["cover_photo_url"] = cover_photo_url
                if website_url is not None:
                    kwargs["website_url"] = website_url
                if contact_email is not None:
                    kwargs["contact_email"] = contact_email
                if settings is not None:
                    kwargs["settings"] = settings
                if settings_patch is not None:
                    kwargs["settings_patch"] = settings_patch
                if default_tools is not None:
                    kwargs["default_tools"] = default_tools
                if system_agent_default_tools is not None:
                    kwargs["system_agent_default_tools"] = system_agent_default_tools
                if is_active is not None:
                    kwargs["is_active"] = is_active
                if listed is not None:
                    kwargs["listed"] = listed
                if indexable is not None:
                    kwargs["indexable"] = indexable
                if featured is not None:
                    kwargs["featured"] = featured
                if is_platform is not None:
                    kwargs["is_platform"] = is_platform
                if access_level is not None:
                    kwargs["access_level"] = access_level
                if tags is not None:
                    kwargs["tags"] = tags
                if categories is not None:
                    kwargs["categories"] = categories
                if ga_measurement_id is not None:
                    kwargs["ga_measurement_id"] = ga_measurement_id

                # Extract access policy fields
                if access_policy and isinstance(access_policy, dict):
                    for key in ["listed", "indexable", "featured", "is_platform",
                                "access_level", "access_config", "interaction_policy",
                                "rate_limits", "fork_policy"]:
                        if key in access_policy and key not in kwargs:
                            kwargs[key] = access_policy[key]

                result = service.upsert_by_slug(slug=slug, name=name, update_mode=mode, **kwargs)

                if result.success:
                    payload = self._build_ecosystem_payload(result.entity, db) if result.entity else None
                    return {
                        "success": True,
                        "message": "Ecosystem created" if result.created else ("Ecosystem updated" if result.updated else "No changes"),
                        "created": result.created,
                        "updated": result.updated,
                        "ecosystem": payload,
                    }
                else:
                    return {"success": False, "error": result.error}
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error upserting ecosystem: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def delete_ecosystem(
        self,
        target_ecosystem_id: Optional[int] = None,
        target_ecosystem_slug: Optional[str] = None,
        hard_delete: bool = False,
        cascade_agents: bool = False,
        # Injected by the MCP framework -- the calling agent's identity.
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Archive or delete an ecosystem.

        Args:
            target_ecosystem_id: Ecosystem ID to delete
            target_ecosystem_slug: Ecosystem slug to delete
            hard_delete: If True, permanently delete; if False, deactivate
            cascade_agents: If True, also delete/archive all agents

        Returns:
            Result with deleted ecosystem info
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Ecosystem
            from modules.services.entity_management import EcosystemService

            if not target_ecosystem_id and not target_ecosystem_slug:
                return {"success": False, "error": "target_ecosystem_id or target_ecosystem_slug is required"}

            db = SessionLocal()
            try:
                if target_ecosystem_id:
                    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == target_ecosystem_id).first()
                else:
                    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == target_ecosystem_slug).first()

                if not ecosystem:
                    return {"success": False, "error": "Ecosystem not found"}

                # Protect platform ecosystems
                if ecosystem.is_platform and hard_delete:
                    return {"success": False, "error": "Cannot hard delete platform ecosystems"}

                caller = self._build_caller_context(db, agent_id)
                service = EcosystemService(
                    db=db,
                    skip_versioning=False,
                    auto_commit=True,
                    caller=caller,
                )

                result = service.delete(ecosystem.id, hard_delete=hard_delete, cascade_agents=cascade_agents)

                if result.success:
                    return {
                        "success": True,
                        "message": "Ecosystem deleted" if hard_delete else "Ecosystem deactivated",
                        "hard_delete": hard_delete,
                        "cascade_agents": cascade_agents,
                        "ecosystem_id": ecosystem.id,
                        "ecosystem_slug": ecosystem.slug,
                        "warnings": result.warnings if result.warnings else None,
                    }
                else:
                    return {"success": False, "error": result.error}
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error deleting ecosystem: {e}")
            return {"success": False, "error": str(e)}

