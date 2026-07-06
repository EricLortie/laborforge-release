"""
Entity Management MCP Server.

Provides MCP tools for managing agent and ecosystem entities:
- Export agents and ecosystems to YAML
- Bulk update operations
- Agent composition
- Template management
"""

import logging
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework.base_server import BaseMCPServer
from modules.mcp_servers._framework.decorators import mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class EntityManagementServer(BaseMCPServer):
    """MCP server for entity lifecycle management operations."""

    SERVER_NAME = "entity-management-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Entity lifecycle management - export, bulk operations, composition"

    @staticmethod
    def _interpret_pr_review_request(review_request: Optional[str]) -> Optional[bool]:
        """Interpret natural language PR review requests as enable/disable."""
        if review_request is None or not str(review_request).strip():
            return True

        text = str(review_request).strip().lower()
        disable_signals = [
            "disable",
            "disabled",
            "turn off",
            "stop",
            "pause",
            "remove",
            "shut off",
        ]
        enable_signals = [
            "enable",
            "enabled",
            "turn on",
            "activate",
            "start",
            "set up",
            "configure",
        ]

        disable_count = sum(1 for signal in disable_signals if signal in text)
        enable_count = sum(1 for signal in enable_signals if signal in text)

        if disable_count and disable_count >= enable_count:
            return False
        if enable_count:
            return True
        return None

    # =========================================================================
    # Export Tools
    # =========================================================================

    @mcp_tool(
        name="export_agent",
        title="Export Agent",
        description="Export an agent to YAML/package format for backup, sharing, or migration. Returns the agent configuration and manifest as dictionaries.",
        read_only=True,
        estimated_duration=DurationEstimate.FAST,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "manifest": {"type": "object"},
                "agent_config": {"type": "object"},
                "error": {"type": "string"},
            },
        },
    )
    async def _export_agent(
        self,
        agent_slug: str,
        include_skills: bool = False,
        include_documents: bool = False,
        version: str = "1.0.0",
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Export an agent to package format.

        Args:
            agent_slug: Slug of the agent to export
            include_skills: Include agent-specific skills in export
            include_documents: Include agent-specific documents in export
            version: Version string for the package
            ecosystem_id: Ecosystem ID (injected from context)

        Returns:
            Dictionary with manifest and agent_config
        """
        if not ecosystem_id:
            return {"status": "error", "error": "Ecosystem ID required"}

        db = self._get_db_session()
        try:
            from modules.models import Agent
            from modules.services.agent_package_service import AgentPackageExporter

            # Find agent by slug in ecosystem
            agent = db.query(Agent).filter(
                Agent.slug == agent_slug,
                Agent.ecosystem_id == ecosystem_id,
            ).first()

            if not agent:
                return {
                    "status": "error",
                    "error": f"Agent '{agent_slug}' not found in ecosystem {ecosystem_id}",
                }

            exporter = AgentPackageExporter(db, ecosystem_id)
            manifest, agent_config = exporter.export_agent(
                agent_id=agent.id,
                output_dir=None,  # Return dicts only
                version=version,
                include_skills=include_skills,
                include_documents=include_documents,
            )

            return {
                "status": "success",
                "manifest": manifest,
                "agent_config": agent_config,
            }

        except Exception as e:
            logger.error(f"Failed to export agent {agent_slug}: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="export_ecosystem",
        title="Export Ecosystem",
        description="Export an ecosystem configuration to YAML format for backup or migration. Returns ecosystem data as dictionaries (not written to disk).",
        read_only=True,
        estimated_duration=DurationEstimate.MODERATE,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "ecosystem": {"type": "object"},
                "agents": {"type": "array"},
                "users": {"type": "array"},
                "statistics": {"type": "object"},
                "error": {"type": "string"},
            },
        },
    )
    async def _export_ecosystem(
        self,
        ecosystem_slug: Optional[str] = None,
        include_agents: bool = True,
        include_users: bool = False,
        profile: str = "config",
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Export an ecosystem to YAML format.

        Args:
            ecosystem_slug: Slug of ecosystem to export (optional if ecosystem_id provided)
            include_agents: Include all agents in export
            include_users: Include user memberships in export
            profile: Export profile - "config" (minimal), "seed" (agents+users), or "full"
            ecosystem_id: Ecosystem ID (injected from context)

        Returns:
            Dictionary with ecosystem configuration data
        """
        db = self._get_db_session()
        try:
            from modules.models import Ecosystem, Agent, User, UserEcosystemMembership

            # Find ecosystem
            if ecosystem_slug:
                ecosystem = db.query(Ecosystem).filter(
                    Ecosystem.slug == ecosystem_slug
                ).first()
            elif ecosystem_id:
                ecosystem = db.query(Ecosystem).filter(
                    Ecosystem.id == ecosystem_id
                ).first()
            else:
                return {"status": "error", "error": "Either ecosystem_slug or ecosystem_id required"}

            if not ecosystem:
                return {"status": "error", "error": f"Ecosystem not found"}

            # Build ecosystem config dict
            ecosystem_data = {
                "name": ecosystem.name,
                "slug": ecosystem.slug,
                "description": ecosystem.description,
                "system_prompt": ecosystem.system_prompt,
                "ecosystem_prompt": ecosystem.ecosystem_prompt,
                "is_active": ecosystem.is_active,
                "access_level": ecosystem.access_level,
                "listed": ecosystem.listed,
                "featured": ecosystem.featured,
                "is_platform": ecosystem.is_platform,
                "default_tools": ecosystem.default_tools,
                "settings": ecosystem.settings,
            }

            result = {
                "status": "success",
                "ecosystem": ecosystem_data,
                "statistics": {
                    "ecosystem_id": ecosystem.id,
                    "ecosystem_slug": ecosystem.slug,
                },
            }

            # Include agents if requested
            if include_agents:
                agents = db.query(Agent).filter(
                    Agent.ecosystem_id == ecosystem.id
                ).all()

                agents_data = []
                for agent in agents:
                    agents_data.append({
                        "name": agent.name,
                        "slug": agent.slug,
                        "email": agent.email,
                        "persona": agent.persona,
                        "instructions": agent.instructions,
                        "model": agent.model,
                        "provider": agent.provider,
                        "capabilities": agent.capabilities or [],
                        "tools": agent.tools or [],
                        "enabled": agent.enabled,
                        "is_platform_agent": agent.is_platform_agent,
                        "memory_scope": agent.memory_scope,
                    })

                result["agents"] = agents_data
                result["statistics"]["agents_count"] = len(agents_data)

            # Include users if requested
            if include_users:
                memberships = db.query(UserEcosystemMembership).filter(
                    UserEcosystemMembership.ecosystem_id == ecosystem.id
                ).all()

                users_data = []
                for membership in memberships:
                    user = db.query(User).filter(User.id == membership.user_id).first()
                    if user:
                        users_data.append({
                            "email": user.email,
                            "username": user.username,
                            "role": membership.role,
                            "is_active": user.is_active,
                        })

                result["users"] = users_data
                result["statistics"]["users_count"] = len(users_data)

            return result

        except Exception as e:
            logger.error(f"Failed to export ecosystem: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # Bulk Operations Tools
    # =========================================================================

    @mcp_tool(
        name="bulk_update_agents",
        title="Bulk Update Agents",
        description="Apply updates to multiple agents at once. Supports filtering by ecosystem, tags, or capabilities. Use dry_run=True to preview changes.",
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.MODERATE,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "dry_run": {"type": "boolean"},
                "updated": {"type": "array"},
                "skipped": {"type": "array"},
                "errors": {"type": "array"},
                "total_affected": {"type": "integer"},
            },
        },
    )
    async def _bulk_update_agents(
        self,
        updates: Dict[str, Any],
        filter_ecosystem_id: Optional[int] = None,
        filter_tags: Optional[List[str]] = None,
        filter_capabilities: Optional[List[str]] = None,
        filter_enabled_only: bool = True,
        dry_run: bool = True,
        ecosystem_id: Optional[int] = None,
        user_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Apply updates to multiple agents.

        Args:
            updates: Dictionary of field:value pairs to apply
            filter_ecosystem_id: Filter to specific ecosystem
            filter_tags: Filter to agents with these tags (any match)
            filter_capabilities: Filter to agents with these capabilities (any match)
            filter_enabled_only: Only update enabled agents
            dry_run: If True, preview changes without applying
            ecosystem_id: Context ecosystem ID
            user_id: Context user ID

        Returns:
            Report of updated, skipped, and errored agents
        """
        db = self._get_db_session()
        try:
            from modules.services.entity_management.bulk_operations import BulkOperationsService

            service = BulkOperationsService(db, user_id=user_id)
            result = service.bulk_update_agents(
                updates=updates,
                filter_ecosystem_id=filter_ecosystem_id or ecosystem_id,
                filter_tags=filter_tags,
                filter_capabilities=filter_capabilities,
                filter_enabled_only=filter_enabled_only,
                dry_run=dry_run,
            )

            return result

        except Exception as e:
            logger.error(f"Bulk update failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="bulk_update_model",
        title="Bulk Update Model",
        description="Update the model/provider for multiple agents. Useful for migrating agents to new models.",
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.MODERATE,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "dry_run": {"type": "boolean"},
                "updated": {"type": "array"},
                "skipped": {"type": "array"},
                "errors": {"type": "array"},
            },
        },
    )
    async def _bulk_update_model(
        self,
        new_model: str,
        new_provider: str,
        old_model: Optional[str] = None,
        filter_ecosystem_id: Optional[int] = None,
        dry_run: bool = True,
        ecosystem_id: Optional[int] = None,
        user_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Update model/provider for multiple agents.

        Args:
            new_model: New model ID to set
            new_provider: New provider to set
            old_model: Optional filter - only update agents with this model
            filter_ecosystem_id: Filter to specific ecosystem
            dry_run: If True, preview changes without applying
            ecosystem_id: Context ecosystem ID
            user_id: Context user ID

        Returns:
            Report of changes
        """
        db = self._get_db_session()
        try:
            from modules.services.entity_management.bulk_operations import BulkOperationsService

            service = BulkOperationsService(db, user_id=user_id)
            result = service.bulk_update_model(
                new_model=new_model,
                new_provider=new_provider,
                old_model=old_model,
                filter_ecosystem_id=filter_ecosystem_id or ecosystem_id,
                dry_run=dry_run,
            )

            return result

        except Exception as e:
            logger.error(f"Bulk model update failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="bulk_export_agents",
        title="Bulk Export Agents",
        description="Export multiple agents at once. Returns a list of agent configurations.",
        read_only=True,
        estimated_duration=DurationEstimate.MODERATE,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "agents": {"type": "array"},
                "total_exported": {"type": "integer"},
                "error": {"type": "string"},
            },
        },
    )
    async def _bulk_export_agents(
        self,
        agent_slugs: Optional[List[str]] = None,
        include_disabled: bool = False,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Export multiple agents at once.

        Args:
            agent_slugs: Specific agent slugs to export (None = all)
            include_disabled: Include disabled agents
            ecosystem_id: Ecosystem to export from

        Returns:
            List of agent configurations
        """
        if not ecosystem_id:
            return {"status": "error", "error": "Ecosystem ID required"}

        db = self._get_db_session()
        try:
            from modules.services.entity_management.bulk_operations import BulkOperationsService

            service = BulkOperationsService(db)
            result = service.bulk_export_agents(
                ecosystem_id=ecosystem_id,
                agent_slugs=agent_slugs,
                include_disabled=include_disabled,
            )

            return result

        except Exception as e:
            logger.error(f"Bulk export failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_agents_using_model",
        title="List Agents Using Model",
        description="List agents currently configured to use a specific model and/or provider. Useful for impact analysis when a provider deprecates or removes a model. Returns minimal agent info (id, slug, ecosystem, model, provider, enabled) so the caller can act per-agent.",
        read_only=True,
        estimated_duration=DurationEstimate.FAST,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "filter": {"type": "object"},
                "total_matched": {"type": "integer"},
                "agents": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "integer"},
                            "slug": {"type": "string"},
                            "name": {"type": "string"},
                            "ecosystem_id": {"type": "integer"},
                            "ecosystem_slug": {"type": "string"},
                            "model": {"type": "string"},
                            "provider": {"type": "string"},
                            "enabled": {"type": "boolean"},
                            "is_platform_agent": {"type": "boolean"},
                        },
                    },
                },
                "error": {"type": "string"},
            },
        },
    )
    async def _list_agents_using_model(
        self,
        model: Optional[str] = None,
        provider: Optional[str] = None,
        include_disabled: bool = False,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Return agents currently configured for a given model and/or provider.

        At least one of `model` or `provider` must be supplied. Either filter is
        applied as an exact-match against the Agent.model / Agent.provider columns.
        Results are not scoped by ecosystem unless `ecosystem_id` is provided AND
        non-zero (some calls e.g. platform-wide drift detection want all matches).

        Args:
            model: Exact model identifier (e.g. "gpt-4o-2024-08-06") to filter by
            provider: Provider slug (e.g. "openrouter", "anthropic") to filter by
            include_disabled: Include agents with enabled=False (default False)
            ecosystem_id: If supplied, restrict to that ecosystem; omit for platform-wide

        Returns:
            status, total_matched, agents (list)
        """
        if not model and not provider:
            return {
                "status": "error",
                "error": "At least one of `model` or `provider` is required",
            }

        db = self._get_db_session()
        try:
            from modules.models import Agent, Ecosystem

            q = db.query(Agent)
            if model:
                q = q.filter(Agent.model == model)
            if provider:
                q = q.filter(Agent.provider == provider)
            if not include_disabled:
                q = q.filter(Agent.enabled.is_(True))
            if ecosystem_id:
                q = q.filter(Agent.ecosystem_id == ecosystem_id)

            agents = q.all()

            # Resolve ecosystem slugs in one round-trip
            eco_ids = {a.ecosystem_id for a in agents if a.ecosystem_id}
            eco_map: Dict[int, str] = {}
            if eco_ids:
                for eid, slug in db.query(Ecosystem.id, Ecosystem.slug).filter(
                    Ecosystem.id.in_(eco_ids)
                ).all():
                    eco_map[eid] = slug

            return {
                "status": "success",
                "filter": {
                    "model": model,
                    "provider": provider,
                    "include_disabled": include_disabled,
                    "ecosystem_id": ecosystem_id,
                },
                "total_matched": len(agents),
                "agents": [
                    {
                        "id": a.id,
                        "slug": a.slug,
                        "name": a.name,
                        "ecosystem_id": a.ecosystem_id,
                        "ecosystem_slug": eco_map.get(a.ecosystem_id) if a.ecosystem_id else None,
                        "model": a.model,
                        "provider": a.provider,
                        "enabled": a.enabled,
                        "is_platform_agent": a.is_platform_agent,
                    }
                    for a in agents
                ],
            }

        except Exception as e:
            logger.error(f"list_agents_using_model failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="bulk_disable_agents",
        title="Bulk Disable Agents",
        description="Disable multiple agents at once. Supports filtering by ecosystem or tags. Use dry_run=True to preview changes.",
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.MODERATE,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "dry_run": {"type": "boolean"},
                "updated": {"type": "array"},
                "skipped": {"type": "array"},
                "errors": {"type": "array"},
                "total_affected": {"type": "integer"},
            },
        },
    )
    async def _bulk_disable_agents(
        self,
        filter_ecosystem_id: Optional[int] = None,
        filter_tags: Optional[List[str]] = None,
        reason: str = "Bulk disabled",
        dry_run: bool = True,
        ecosystem_id: Optional[int] = None,
        user_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Disable multiple agents at once.

        Args:
            filter_ecosystem_id: Filter to specific ecosystem
            filter_tags: Filter to agents with these tags
            reason: Reason for disabling
            dry_run: If True, preview changes without applying
            ecosystem_id: Context ecosystem ID
            user_id: Context user ID

        Returns:
            Report of disabled agents
        """
        db = self._get_db_session()
        try:
            from modules.services.entity_management.bulk_operations import BulkOperationsService

            service = BulkOperationsService(db, user_id=user_id)
            result = service.bulk_disable_agents(
                filter_ecosystem_id=filter_ecosystem_id or ecosystem_id,
                filter_tags=filter_tags,
                reason=reason,
                dry_run=dry_run,
            )

            return result

        except Exception as e:
            logger.error(f"Bulk disable failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="bulk_enable_agents",
        title="Bulk Enable Agents",
        description="Enable multiple agents at once. Supports filtering by ecosystem or tags. Use dry_run=True to preview changes.",
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.MODERATE,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "dry_run": {"type": "boolean"},
                "updated": {"type": "array"},
                "skipped": {"type": "array"},
                "errors": {"type": "array"},
                "total_affected": {"type": "integer"},
            },
        },
    )
    async def _bulk_enable_agents(
        self,
        filter_ecosystem_id: Optional[int] = None,
        filter_tags: Optional[List[str]] = None,
        dry_run: bool = True,
        ecosystem_id: Optional[int] = None,
        user_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Enable multiple agents at once.

        Args:
            filter_ecosystem_id: Filter to specific ecosystem
            filter_tags: Filter to agents with these tags
            dry_run: If True, preview changes without applying
            ecosystem_id: Context ecosystem ID
            user_id: Context user ID

        Returns:
            Report of enabled agents
        """
        db = self._get_db_session()
        try:
            from modules.services.entity_management.bulk_operations import BulkOperationsService

            service = BulkOperationsService(db, user_id=user_id)
            result = service.bulk_enable_agents(
                filter_ecosystem_id=filter_ecosystem_id or ecosystem_id,
                filter_tags=filter_tags,
                dry_run=dry_run,
            )

            return result

        except Exception as e:
            logger.error(f"Bulk enable failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # Composition Tools
    # =========================================================================

    @mcp_tool(
        name="compose_agent",
        title="Compose Agent",
        description="Create a new agent by composing capabilities from multiple source agents. Merges tools, capabilities, and instructions.",
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.MODERATE,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "composed_config": {"type": "object"},
                "agent_id": {"type": "integer"},
                "error": {"type": "string"},
            },
        },
    )
    async def _compose_agent(
        self,
        name: str,
        sources: List[Dict[str, Any]],
        persona: Optional[str] = None,
        model: Optional[str] = None,
        provider: Optional[str] = None,
        create_immediately: bool = False,
        ecosystem_id: Optional[int] = None,
        user_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Compose a new agent from multiple sources.

        Args:
            name: Name for the new agent
            sources: List of composition sources, each with:
                - source: Agent slug (or "ecosystem:slug" for cross-ecosystem)
                - include: List of what to include ["tools", "capabilities", "instructions"]
                - exclude_tools: Optional list of tools to exclude
            persona: Custom persona (overrides composed)
            model: Model ID for the new agent
            provider: Provider for the new agent
            create_immediately: If True, create agent in DB; if False, return config only
            ecosystem_id: Target ecosystem ID
            user_id: User ID for audit

        Returns:
            Composed agent configuration (and agent_id if created)
        """
        if not ecosystem_id:
            return {"status": "error", "error": "Ecosystem ID required"}

        db = self._get_db_session()
        try:
            from modules.services.entity_management.composition_service import AgentCompositionService

            service = AgentCompositionService(db, ecosystem_id, user_id)
            result = service.compose_agent(
                name=name,
                sources=sources,
                persona=persona,
                model=model,
                provider=provider,
                create_immediately=create_immediately,
            )

            return result

        except Exception as e:
            logger.error(f"Agent composition failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="preview_composition",
        title="Preview Composition",
        description="Preview what a composed agent would look like without creating it.",
        read_only=True,
        estimated_duration=DurationEstimate.FAST,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "composed_config": {"type": "object"},
                "source_summary": {"type": "object"},
                "error": {"type": "string"},
            },
        },
    )
    async def _preview_composition(
        self,
        sources: List[Dict[str, Any]],
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Preview a composition without creating the agent.

        Args:
            sources: List of composition sources
            ecosystem_id: Ecosystem ID for resolving agents

        Returns:
            Preview of composed configuration
        """
        if not ecosystem_id:
            return {"status": "error", "error": "Ecosystem ID required"}

        db = self._get_db_session()
        try:
            from modules.services.entity_management.composition_service import AgentCompositionService

            service = AgentCompositionService(db, ecosystem_id)
            result = service.preview_composition(sources)

            return result

        except Exception as e:
            logger.error(f"Composition preview failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # Template Tools
    # =========================================================================

    @mcp_tool(
        name="resolve_template",
        title="Resolve Template",
        description="Resolve a YAML agent definition with template inheritance (extends keyword).",
        read_only=True,
        estimated_duration=DurationEstimate.FAST,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "resolved_config": {"type": "object"},
                "base_template": {"type": "string"},
                "error": {"type": "string"},
            },
        },
    )
    async def _resolve_template(
        self,
        agent_data: Dict[str, Any],
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Resolve template inheritance in agent data.

        Args:
            agent_data: Agent YAML data that may contain 'extends' keyword

        Returns:
            Fully resolved agent configuration
        """
        try:
            from modules.services.entity_management.template_resolver import AgentTemplateResolver

            resolver = AgentTemplateResolver()
            resolved = resolver.resolve(agent_data)

            base_template = agent_data.get("extends")

            return {
                "status": "success",
                "resolved_config": resolved,
                "base_template": base_template,
            }

        except Exception as e:
            logger.error(f"Template resolution failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}

    @mcp_tool(
        name="list_templates",
        title="List Templates",
        description="List available agent templates that can be extended.",
        read_only=True,
        estimated_duration=DurationEstimate.FAST,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "templates": {"type": "array"},
                "error": {"type": "string"},
            },
        },
    )
    async def _list_templates(
        self,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        List available agent templates.

        Returns:
            List of template names and descriptions
        """
        try:
            from modules.services.entity_management.template_resolver import AgentTemplateResolver

            resolver = AgentTemplateResolver()
            templates = resolver.list_templates()

            return {
                "status": "success",
                "templates": templates,
            }

        except Exception as e:
            logger.error(f"Failed to list templates: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}

    # =========================================================================
    # GitOps Tools
    # =========================================================================

    @mcp_tool(
        name="register_git_source",
        title="Register Git Source",
        description="Register a git repository as a source for agent configurations.",
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.MODERATE,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "source_id": {"type": "integer"},
                "slug": {"type": "string"},
                "error": {"type": "string"},
            },
        },
    )
    async def _register_git_source(
        self,
        repo_url: str,
        branch: str = "main",
        path_pattern: str = "agents/**/*.yaml",
        sync_policy: str = "manual",
        install_mode: str = "upsert",
        ecosystem_id: Optional[int] = None,
        user_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Register a git repository as an agent source.

        Args:
            repo_url: URL of the git repository
            branch: Branch to sync from
            path_pattern: Glob pattern for agent YAML files
            sync_policy: "manual", "hourly", or "daily"
            install_mode: "create_only" or "upsert"
            ecosystem_id: Target ecosystem ID
            user_id: User ID for audit

        Returns:
            Created git source info
        """
        if not ecosystem_id:
            return {"status": "error", "error": "Ecosystem ID required"}

        db = self._get_db_session()
        try:
            from modules.services.gitops_sync_service import GitOpsSyncService

            service = GitOpsSyncService(db, user_id=user_id)
            result = service.register_source(
                repo_url=repo_url,
                branch=branch,
                path_pattern=path_pattern,
                ecosystem_id=ecosystem_id,
                sync_policy=sync_policy,
                install_mode=install_mode,
            )

            return result

        except Exception as e:
            logger.error(f"Failed to register git source: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="sync_git_source",
        title="Sync Git Source",
        description="Sync agents from a registered git repository.",
        destructive=True,
        estimated_duration=DurationEstimate.SLOW,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "agents_created": {"type": "integer"},
                "agents_updated": {"type": "integer"},
                "errors": {"type": "array"},
                "commit_sha": {"type": "string"},
            },
        },
    )
    async def _sync_git_source(
        self,
        source_slug: str,
        force: bool = False,
        user_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Sync agents from a git source.

        Args:
            source_slug: Slug of the registered git source
            force: Force sync even if no changes detected
            user_id: User ID for audit

        Returns:
            Sync results
        """
        db = self._get_db_session()
        try:
            from modules.services.gitops_sync_service import GitOpsSyncService

            service = GitOpsSyncService(db, user_id=user_id)
            result = service.sync_source(source_slug, force=force)

            return result

        except Exception as e:
            logger.error(f"Git sync failed: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_git_sources",
        title="List Git Sources",
        description="List all registered git sources for the ecosystem.",
        read_only=True,
        estimated_duration=DurationEstimate.FAST,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "sources": {"type": "array"},
            },
        },
    )
    async def _list_git_sources(
        self,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        List registered git sources.

        Args:
            ecosystem_id: Filter to specific ecosystem

        Returns:
            List of git sources
        """
        db = self._get_db_session()
        try:
            from modules.services.gitops_sync_service import GitOpsSyncService

            service = GitOpsSyncService(db)
            result = service.list_sources(ecosystem_id=ecosystem_id)

            return result

        except Exception as e:
            logger.error(f"Failed to list git sources: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="configure_pr_review",
        title="Configure PR Review",
        description="Configure automated PR review for a git source.",
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.FAST,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "source_slug": {"type": "string"},
                "enabled": {"type": "boolean"},
                "agent_slug": {"type": "string"},
                "auto_approve": {"type": "boolean"},
                "path_filters": {"type": "array"},
                "error": {"type": "string"},
            },
        },
    )
    async def _configure_pr_review(
        self,
        source_slug: str,
        review_request: Optional[str] = None,
        review_agent_slug: Optional[str] = None,
        auto_approve: bool = False,
        path_filters: Optional[List[str]] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Configure automated PR review for a git source.

        Args:
            source_slug: Slug of the git source to configure
            review_request: Natural language instruction such as
                "enable PR review for this repo" or "disable PR review for now"
            review_agent_slug: Slug of the agent to perform reviews
            auto_approve: Allow agent to auto-approve PRs
            path_filters: Glob patterns to filter which files trigger review

        Returns:
            Updated PR review configuration
        """
        if not ecosystem_id:
            return {"status": "error", "error": "Ecosystem ID required"}

        legacy_enable = kwargs.get("enable")
        if isinstance(legacy_enable, bool) and not review_request:
            review_request = "enable pr review" if legacy_enable else "disable pr review"

        enable = self._interpret_pr_review_request(review_request)
        if enable is None:
            return {
                "status": "error",
                "error": "review_request must clearly indicate whether to enable or disable PR review",
            }

        db = self._get_db_session()
        try:
            from modules.models import GitSyncSource, Agent

            # Find the source
            source = db.query(GitSyncSource).filter(
                GitSyncSource.slug == source_slug,
                GitSyncSource.ecosystem_id == ecosystem_id,
            ).first()

            if not source:
                return {"status": "error", "error": f"Git source '{source_slug}' not found"}

            # Find the review agent if specified
            review_agent = None
            if enable and review_agent_slug:
                review_agent = db.query(Agent).filter(
                    Agent.slug == review_agent_slug,
                    Agent.ecosystem_id == ecosystem_id,
                ).first()

                if not review_agent:
                    return {"status": "error", "error": f"Agent '{review_agent_slug}' not found"}

            elif enable and not review_agent_slug:
                return {"status": "error", "error": "review_agent_slug required when enabling PR review"}

            # Update the source
            source.enable_pr_review = enable
            source.pr_review_agent_id = review_agent.id if review_agent else None
            source.pr_auto_approve = auto_approve if enable else False
            source.pr_review_paths = path_filters if enable else None

            db.commit()

            return {
                "status": "success",
                "source_slug": source_slug,
                "enabled": source.enable_pr_review,
                "agent_slug": review_agent_slug if review_agent else None,
                "auto_approve": source.pr_auto_approve,
                "path_filters": source.pr_review_paths,
            }

        except Exception as e:
            logger.error(f"Failed to configure PR review: {e}", exc_info=True)
            db.rollback()
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_pr_reviews",
        title="Get PR Reviews",
        description="Get the history of PR reviews for a git source.",
        read_only=True,
        estimated_duration=DurationEstimate.FAST,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "reviews": {"type": "array"},
                "total": {"type": "integer"},
            },
        },
    )
    async def _get_pr_reviews(
        self,
        source_slug: str,
        status: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Get PR review history for a git source.

        Args:
            source_slug: Slug of the git source
            status: Filter by review status (pending, approved, changes_requested, commented, error)
            limit: Maximum number of reviews to return

        Returns:
            List of PR reviews
        """
        if not ecosystem_id:
            return {"status": "error", "error": "Ecosystem ID required"}

        db = self._get_db_session()
        try:
            from modules.models import GitSyncSource, GitPRReview

            # Find the source
            source = db.query(GitSyncSource).filter(
                GitSyncSource.slug == source_slug,
                GitSyncSource.ecosystem_id == ecosystem_id,
            ).first()

            if not source:
                return {"status": "error", "error": f"Git source '{source_slug}' not found"}

            # Query reviews
            query = db.query(GitPRReview).filter(GitPRReview.source_id == source.id)

            if status:
                query = query.filter(GitPRReview.review_status == status)

            reviews = query.order_by(GitPRReview.created_at.desc()).limit(limit).all()

            return {
                "status": "success",
                "reviews": [
                    {
                        "pr_number": r.pr_number,
                        "pr_title": r.pr_title,
                        "pr_author": r.pr_author,
                        "review_status": r.review_status,
                        "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
                        "pr_head_sha": r.pr_head_sha,
                    }
                    for r in reviews
                ],
                "total": len(reviews),
            }

        except Exception as e:
            logger.error(f"Failed to get PR reviews: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # Package Management Tools
    # =========================================================================

    @mcp_tool(
        name="list_available_packages",
        title="List Available Packages",
        description="List all available YAML packages in the imports directory. Shows agents, jobs, and other package types that can be applied.",
        read_only=True,
        estimated_duration=DurationEstimate.FAST,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "agents": {"type": "array"},
                "jobs": {"type": "array"},
                "error": {"type": "string"},
            },
        },
    )
    async def _list_available_packages(
        self,
        package_type: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        List available packages in imports/packages/.

        Args:
            package_type: Filter by type ("agent", "job", or None for all)
            ecosystem_id: Ecosystem ID (injected)

        Returns:
            Lists of available packages by type
        """
        db = self._get_db_session()
        try:
            from modules.services.package_apply_service import PackageApplyService

            service = PackageApplyService(
                db=db,
                ecosystem_id=ecosystem_id or 1,
            )

            result = service.list_available_packages(package_type=package_type)
            return {
                "status": "success",
                "agents": result.get("agents", []),
                "jobs": result.get("jobs", []),
                "total_agents": len(result.get("agents", [])),
                "total_jobs": len(result.get("jobs", [])),
            }

        except Exception as e:
            logger.error(f"Failed to list packages: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="diff_agent_package",
        title="Diff Agent Package",
        description="Compare an agent package against the database state. Shows what fields would change if applied. Use this before apply_agent_package to preview changes.",
        read_only=True,
        estimated_duration=DurationEstimate.FAST,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "entity_slug": {"type": "string"},
                "exists_in_db": {"type": "boolean"},
                "has_changes": {"type": "boolean"},
                "summary": {"type": "string"},
                "changes": {"type": "array"},
                "warnings": {"type": "array"},
            },
        },
    )
    async def _diff_agent_package(
        self,
        package_path: str,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Compare an agent package against database state.

        Args:
            package_path: Path to agent package (relative to project root or absolute)
            ecosystem_id: Target ecosystem ID

        Returns:
            Diff showing what would change
        """
        if not ecosystem_id:
            return {"status": "error", "error": "Ecosystem ID required"}

        db = self._get_db_session()
        try:
            from modules.services.package_apply_service import PackageApplyService

            service = PackageApplyService(
                db=db,
                ecosystem_id=ecosystem_id,
            )

            diff = service.diff_agent_package(package_path)
            return {
                "status": "success",
                **diff.to_dict(),
            }

        except Exception as e:
            logger.error(f"Failed to diff agent package: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="apply_agent_package",
        title="Apply Agent Package",
        description="Apply an agent YAML package to the database, creating or updating the agent with full field replacement. Creates a version snapshot for rollback. Use diff_agent_package first to preview changes.",
        read_only=False,
        estimated_duration=DurationEstimate.MODERATE,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "entity_slug": {"type": "string"},
                "entity_id": {"type": "integer"},
                "created": {"type": "boolean"},
                "updated": {"type": "boolean"},
                "version_number": {"type": "integer"},
                "changed_fields": {"type": "array"},
                "dry_run": {"type": "boolean"},
                "error": {"type": "string"},
            },
        },
    )
    async def _apply_agent_package(
        self,
        package_path: str,
        dry_run: bool = False,
        change_summary: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        user_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Apply an agent package to the database.

        Args:
            package_path: Path to agent package directory
            dry_run: If True, preview only without making changes
            change_summary: Description for version history
            ecosystem_id: Target ecosystem ID
            user_id: User performing the action

        Returns:
            Result with entity details and version info
        """
        if not ecosystem_id:
            return {"status": "error", "error": "Ecosystem ID required"}

        db = self._get_db_session()
        try:
            from modules.services.package_apply_service import PackageApplyService

            service = PackageApplyService(
                db=db,
                ecosystem_id=ecosystem_id,
                user_id=user_id,
            )

            result = await service.apply_agent_package(
                package_path=package_path,
                dry_run=dry_run,
                change_summary=change_summary,
            )

            return {
                "status": "success" if result.success else "error",
                **result.to_dict(),
            }

        except Exception as e:
            logger.error(f"Failed to apply agent package: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="diff_job_package",
        title="Diff Job Package",
        description="Compare a job package against the database state. Shows what fields would change if applied.",
        read_only=True,
        estimated_duration=DurationEstimate.FAST,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "entity_slug": {"type": "string"},
                "exists_in_db": {"type": "boolean"},
                "has_changes": {"type": "boolean"},
                "summary": {"type": "string"},
                "changes": {"type": "array"},
            },
        },
    )
    async def _diff_job_package(
        self,
        package_path: str,
        ecosystem_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Compare a job package against database state.

        Args:
            package_path: Path to job package

        Returns:
            Diff showing what would change
        """
        db = self._get_db_session()
        try:
            from modules.services.package_apply_service import PackageApplyService

            service = PackageApplyService(
                db=db,
                ecosystem_id=ecosystem_id or 1,
            )

            diff = service.diff_job_package(package_path)
            return {
                "status": "success",
                **diff.to_dict(),
            }

        except Exception as e:
            logger.error(f"Failed to diff job package: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="apply_job_package",
        title="Apply Job Package",
        description="Apply a job YAML package to the database, creating or updating the job template and creating a new release. Creates a version snapshot for rollback.",
        read_only=False,
        estimated_duration=DurationEstimate.MODERATE,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "entity_slug": {"type": "string"},
                "entity_id": {"type": "integer"},
                "created": {"type": "boolean"},
                "updated": {"type": "boolean"},
                "version_number": {"type": "integer"},
                "changed_fields": {"type": "array"},
                "dry_run": {"type": "boolean"},
                "error": {"type": "string"},
            },
        },
    )
    async def _apply_job_package(
        self,
        package_path: str,
        dry_run: bool = False,
        change_summary: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        user_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Apply a job package to the database.

        Args:
            package_path: Path to job package directory
            dry_run: If True, preview only without making changes
            change_summary: Description for version history

        Returns:
            Result with entity details and version info
        """
        db = self._get_db_session()
        try:
            from modules.services.package_apply_service import PackageApplyService

            service = PackageApplyService(
                db=db,
                ecosystem_id=ecosystem_id or 1,
                user_id=user_id,
            )

            result = await service.apply_job_package(
                package_path=package_path,
                dry_run=dry_run,
                change_summary=change_summary,
            )

            return {
                "status": "success" if result.success else "error",
                **result.to_dict(),
            }

        except Exception as e:
            logger.error(f"Failed to apply job package: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="apply_all_packages",
        title="Apply All Packages",
        description="Apply all packages of a given type from imports/. Useful for syncing entire package directories. Always use dry_run=True first to preview.",
        read_only=False,
        estimated_duration=DurationEstimate.SLOW,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "package_type": {"type": "string"},
                "results": {"type": "array"},
                "summary": {"type": "object"},
            },
        },
    )
    async def _apply_all_packages(
        self,
        package_type: str,
        dry_run: bool = True,
        filter_slugs: Optional[List[str]] = None,
        ecosystem_id: Optional[int] = None,
        user_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Apply all packages of a given type.

        Args:
            package_type: "agent" or "job"
            dry_run: If True (default), preview only
            filter_slugs: Only apply these specific slugs
            ecosystem_id: Target ecosystem for agents

        Returns:
            Results for each package applied
        """
        if package_type not in ("agent", "job", "operating_mode"):
            return {"status": "error", "error": "package_type must be 'agent', 'job', or 'operating_mode'"}

        if package_type == "agent" and not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id required for agent packages"}

        db = self._get_db_session()
        try:
            from modules.services.package_apply_service import PackageApplyService

            service = PackageApplyService(
                db=db,
                ecosystem_id=ecosystem_id or 1,
                user_id=user_id,
            )

            if package_type == "agent":
                results = await service.apply_all_agent_packages(
                    target_ecosystem_id=ecosystem_id,
                    dry_run=dry_run,
                    filter_slugs=filter_slugs,
                )
            elif package_type == "operating_mode":
                # System-scoped by default (owner_ecosystem_id=None); an explicit
                # ecosystem_id installs a tenant-local mode instead.
                results = await service.apply_all_operating_mode_packages(
                    target_ecosystem_id=ecosystem_id,
                    dry_run=dry_run,
                    filter_slugs=filter_slugs,
                )
            else:
                results = await service.apply_all_job_packages(
                    dry_run=dry_run,
                    filter_slugs=filter_slugs,
                )

            # Build summary
            created = sum(1 for r in results if r.created)
            updated = sum(1 for r in results if r.updated)
            failed = sum(1 for r in results if not r.success)
            unchanged = len(results) - created - updated - failed

            return {
                "status": "success",
                "package_type": package_type,
                "dry_run": dry_run,
                "results": [r.to_dict() for r in results],
                "summary": {
                    "total": len(results),
                    "created": created,
                    "updated": updated,
                    "unchanged": unchanged,
                    "failed": failed,
                },
            }

        except Exception as e:
            logger.error(f"Failed to apply all packages: {e}", exc_info=True)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()
