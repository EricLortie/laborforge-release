"""
Bulk Operations Service for Entity Management.

Provides mass update and export operations across multiple entities.
"""

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import Agent, Ecosystem

logger = logging.getLogger(__name__)


@dataclass
class BulkOperationResult:
    """Result of a bulk operation."""
    status: str
    dry_run: bool = False
    updated: List[Dict[str, Any]] = field(default_factory=list)
    skipped: List[Dict[str, Any]] = field(default_factory=list)
    errors: List[Dict[str, Any]] = field(default_factory=list)
    total_affected: int = 0

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for API response."""
        return {
            "status": self.status,
            "dry_run": self.dry_run,
            "updated": self.updated,
            "skipped": self.skipped,
            "errors": self.errors,
            "total_affected": self.total_affected,
        }


class BulkOperationsService:
    """
    Service for bulk operations on agents and ecosystems.

    Supports:
    - Bulk updates with filtering
    - Bulk model migrations
    - Bulk exports
    """

    def __init__(
        self,
        db: Session,
        user_id: Optional[int] = None,
        skip_versioning: bool = False,
    ):
        """
        Initialize the bulk operations service.

        Args:
            db: SQLAlchemy database session
            user_id: User ID for audit trail
            skip_versioning: Skip version creation (for large batch operations)
        """
        self.db = db
        self.user_id = user_id
        self.skip_versioning = skip_versioning

    def bulk_update_agents(
        self,
        updates: Dict[str, Any],
        filter_ecosystem_id: Optional[int] = None,
        filter_tags: Optional[List[str]] = None,
        filter_capabilities: Optional[List[str]] = None,
        filter_enabled_only: bool = True,
        dry_run: bool = True,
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

        Returns:
            Report of updated, skipped, and errored agents
        """
        result = BulkOperationResult(status="success", dry_run=dry_run)

        # Validate updates
        allowed_fields = {
            "model", "provider", "enabled", "memory_scope", "confidence",
            "listed", "featured", "access_level", "chat_policy",
        }
        invalid_fields = set(updates.keys()) - allowed_fields
        if invalid_fields:
            return {
                "status": "error",
                "error": f"Invalid fields for bulk update: {invalid_fields}",
                "allowed_fields": list(allowed_fields),
            }

        # Build query
        query = self.db.query(Agent)

        if filter_ecosystem_id:
            query = query.filter(Agent.ecosystem_id == filter_ecosystem_id)

        if filter_enabled_only:
            query = query.filter(Agent.enabled == True)

        agents = query.all()

        # Apply filters
        filtered_agents = []
        for agent in agents:
            # Tag filter (any match)
            if filter_tags:
                agent_tags = agent.tags or []
                if not any(tag in agent_tags for tag in filter_tags):
                    result.skipped.append({
                        "slug": agent.slug,
                        "reason": "No matching tags",
                    })
                    continue

            # Capability filter (any match)
            if filter_capabilities:
                agent_caps = agent.capabilities or []
                if not any(cap in agent_caps for cap in filter_capabilities):
                    result.skipped.append({
                        "slug": agent.slug,
                        "reason": "No matching capabilities",
                    })
                    continue

            filtered_agents.append(agent)

        result.total_affected = len(filtered_agents)

        if dry_run:
            # Preview mode - show what would change
            for agent in filtered_agents:
                changes = {}
                for field_name, new_value in updates.items():
                    old_value = getattr(agent, field_name, None)
                    if old_value != new_value:
                        changes[field_name] = {
                            "old": old_value,
                            "new": new_value,
                        }

                if changes:
                    result.updated.append({
                        "slug": agent.slug,
                        "ecosystem_id": agent.ecosystem_id,
                        "changes": changes,
                    })
                else:
                    result.skipped.append({
                        "slug": agent.slug,
                        "reason": "No changes needed",
                    })
        else:
            # Apply updates
            from modules.services.entity_management import AgentService

            for agent in filtered_agents:
                try:
                    service = AgentService(
                        self.db,
                        ecosystem_id=agent.ecosystem_id,
                        user_id=self.user_id,
                        skip_versioning=self.skip_versioning,
                        auto_commit=False,  # Batch commit at end
                    )

                    update_result = service.update(agent.id, **updates)

                    if update_result.success:
                        if update_result.updated:
                            result.updated.append({
                                "slug": agent.slug,
                                "ecosystem_id": agent.ecosystem_id,
                                "changed_fields": update_result.changed_fields,
                            })
                        else:
                            result.skipped.append({
                                "slug": agent.slug,
                                "reason": "No changes needed",
                            })
                    else:
                        result.errors.append({
                            "slug": agent.slug,
                            "error": update_result.error,
                        })

                except Exception as e:
                    result.errors.append({
                        "slug": agent.slug,
                        "error": str(e),
                    })

            # Commit all changes
            if result.updated:
                try:
                    self.db.commit()
                except Exception as e:
                    self.db.rollback()
                    result.status = "error"
                    result.errors.append({"commit_error": str(e)})

        if result.errors:
            result.status = "partial" if result.updated else "error"

        return result.to_dict()

    def bulk_update_model(
        self,
        new_model: str,
        new_provider: str,
        old_model: Optional[str] = None,
        filter_ecosystem_id: Optional[int] = None,
        dry_run: bool = True,
    ) -> Dict[str, Any]:
        """
        Update model/provider for multiple agents.

        Args:
            new_model: New model ID to set
            new_provider: New provider to set
            old_model: Optional filter - only update agents with this model
            filter_ecosystem_id: Filter to specific ecosystem
            dry_run: If True, preview changes without applying

        Returns:
            Report of changes
        """
        result = BulkOperationResult(status="success", dry_run=dry_run)

        # Build query
        query = self.db.query(Agent).filter(Agent.enabled == True)

        if filter_ecosystem_id:
            query = query.filter(Agent.ecosystem_id == filter_ecosystem_id)

        if old_model:
            query = query.filter(Agent.model == old_model)

        agents = query.all()
        result.total_affected = len(agents)

        if dry_run:
            for agent in agents:
                if agent.model != new_model or agent.provider != new_provider:
                    result.updated.append({
                        "slug": agent.slug,
                        "ecosystem_id": agent.ecosystem_id,
                        "changes": {
                            "model": {"old": agent.model, "new": new_model},
                            "provider": {"old": agent.provider, "new": new_provider},
                        },
                    })
                else:
                    result.skipped.append({
                        "slug": agent.slug,
                        "reason": "Already using target model/provider",
                    })
        else:
            from modules.services.entity_management import AgentService

            for agent in agents:
                if agent.model == new_model and agent.provider == new_provider:
                    result.skipped.append({
                        "slug": agent.slug,
                        "reason": "Already using target model/provider",
                    })
                    continue

                try:
                    service = AgentService(
                        self.db,
                        ecosystem_id=agent.ecosystem_id,
                        user_id=self.user_id,
                        skip_versioning=self.skip_versioning,
                        auto_commit=False,
                    )

                    update_result = service.update(
                        agent.id,
                        model=new_model,
                        provider=new_provider,
                    )

                    if update_result.success:
                        result.updated.append({
                            "slug": agent.slug,
                            "ecosystem_id": agent.ecosystem_id,
                            "old_model": agent.model,
                            "old_provider": agent.provider,
                        })
                    else:
                        result.errors.append({
                            "slug": agent.slug,
                            "error": update_result.error,
                        })

                except Exception as e:
                    result.errors.append({
                        "slug": agent.slug,
                        "error": str(e),
                    })

            # Commit all changes
            if result.updated:
                try:
                    self.db.commit()
                except Exception as e:
                    self.db.rollback()
                    result.status = "error"
                    result.errors.append({"commit_error": str(e)})

        if result.errors:
            result.status = "partial" if result.updated else "error"

        return result.to_dict()

    def bulk_export_agents(
        self,
        ecosystem_id: int,
        agent_slugs: Optional[List[str]] = None,
        include_disabled: bool = False,
    ) -> Dict[str, Any]:
        """
        Export multiple agents at once.

        Args:
            ecosystem_id: Ecosystem to export from
            agent_slugs: Specific agent slugs to export (None = all)
            include_disabled: Include disabled agents

        Returns:
            List of agent configurations
        """
        from modules.services.agent_package_service import AgentPackageExporter

        query = self.db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id)

        if agent_slugs:
            query = query.filter(Agent.slug.in_(agent_slugs))

        if not include_disabled:
            query = query.filter(Agent.enabled == True)

        agents = query.all()

        exported_agents = []
        errors = []

        exporter = AgentPackageExporter(self.db, ecosystem_id)

        for agent in agents:
            try:
                manifest, agent_config = exporter.export_agent(
                    agent_id=agent.id,
                    output_dir=None,
                )
                exported_agents.append({
                    "slug": agent.slug,
                    "name": agent.name,
                    "manifest": manifest,
                    "config": agent_config,
                })
            except Exception as e:
                errors.append({
                    "slug": agent.slug,
                    "error": str(e),
                })

        return {
            "status": "success" if not errors else "partial",
            "agents": exported_agents,
            "total_exported": len(exported_agents),
            "errors": errors if errors else None,
        }

    def bulk_disable_agents(
        self,
        filter_ecosystem_id: Optional[int] = None,
        filter_tags: Optional[List[str]] = None,
        reason: str = "Bulk disabled",
        dry_run: bool = True,
    ) -> Dict[str, Any]:
        """
        Disable multiple agents at once.

        Args:
            filter_ecosystem_id: Filter to specific ecosystem
            filter_tags: Filter to agents with these tags
            reason: Reason for disabling
            dry_run: Preview changes without applying

        Returns:
            Report of disabled agents
        """
        return self.bulk_update_agents(
            updates={"enabled": False},
            filter_ecosystem_id=filter_ecosystem_id,
            filter_tags=filter_tags,
            filter_enabled_only=True,
            dry_run=dry_run,
        )

    def bulk_enable_agents(
        self,
        filter_ecosystem_id: Optional[int] = None,
        filter_tags: Optional[List[str]] = None,
        dry_run: bool = True,
    ) -> Dict[str, Any]:
        """
        Enable multiple agents at once.

        Args:
            filter_ecosystem_id: Filter to specific ecosystem
            filter_tags: Filter to agents with these tags
            dry_run: Preview changes without applying

        Returns:
            Report of enabled agents
        """
        return self.bulk_update_agents(
            updates={"enabled": True},
            filter_ecosystem_id=filter_ecosystem_id,
            filter_tags=filter_tags,
            filter_enabled_only=False,  # We want disabled agents
            dry_run=dry_run,
        )
