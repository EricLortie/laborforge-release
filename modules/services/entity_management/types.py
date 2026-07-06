"""
Type definitions for entity management services.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class CallerContext:
    """
    Identity of the principal driving an entity write.

    Services use this to refuse cross-tenant writes from non-system callers.
    Built once at the tool / API boundary (MCP tool, REST endpoint) and
    passed into the service.

    A ``None`` caller is interpreted as a *trusted internal path* — seeders,
    importers, fixtures, and other admin code paths that have already
    decided what they want to write. The caller guard is intentionally
    opt-in so legacy paths keep working until they're plumbed through.

    Fields:
        agent_id: Calling agent id (MCP-driven write). None for human calls.
        user_id: Calling user id (REST API). None for agent-driven writes.
        ecosystem_id: The caller's home ecosystem. Compared against target
            ecosystems on writes.
        is_platform_agent: True for agents in the admin ecosystem (id=1) or
            otherwise flagged ``is_platform_agent=True``. System agents
            cascade across all tenants by design.
        is_superuser: True for human superusers (e.g. platform operators).
            Bypasses tenant-scope checks the same way ``is_platform_agent``
            does.
    """
    agent_id: Optional[int] = None
    user_id: Optional[int] = None
    ecosystem_id: Optional[int] = None
    is_platform_agent: bool = False
    is_superuser: bool = False


def build_caller_context(db, agent_id: Optional[int]) -> Optional["CallerContext"]:
    """Build the canonical ``CallerContext`` for a calling MCP agent.

    ``None`` marks a trusted internal path (service-layer guards skip).
    Real MCP traffic always carries an ``agent_id``; the row lookup
    determines the home ecosystem and ``is_platform_agent`` flag. Fails
    closed (no home ecosystem, not a system agent) when the agent row is
    missing. This is security-relevant tenant-guard code — import it, do
    not copy it.
    """
    if not agent_id:
        return None
    from modules.models import Agent

    agent_row = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent_row:
        return CallerContext(agent_id=agent_id)
    return CallerContext(
        agent_id=agent_row.id,
        ecosystem_id=agent_row.ecosystem_id,
        is_platform_agent=bool(agent_row.is_platform_agent),
    )

    @property
    def can_cross_tenants(self) -> bool:
        """True when this caller may target any ecosystem, not just its own."""
        return self.is_platform_agent or self.is_superuser


class UpdateMode(str, Enum):
    """
    Controls how updates are applied during upsert operations.

    - SEED: Only update enabled flag and settings whitelist (safe for re-seeding)
    - FULL: Update all provided fields
    - SETTINGS_ONLY: Only update settings, preserve other fields
    """
    SEED = "seed"
    FULL = "full"
    SETTINGS_ONLY = "settings_only"


class MergeMode(str, Enum):
    """
    Controls how list fields (tools, capabilities) are merged.

    - REPLACE: Replace existing list entirely
    - APPEND: Add new items, keep existing
    - REMOVE: Remove specified items from existing list
    """
    REPLACE = "replace"
    APPEND = "append"
    REMOVE = "remove"


@dataclass
class EntityResult:
    """
    Result of an entity operation (create, update, delete, upsert).

    Provides a consistent return type across all entity service operations.
    """
    success: bool
    entity: Optional[Any] = None
    created: bool = False
    updated: bool = False
    deleted: bool = False
    error: Optional[str] = None
    version_id: Optional[int] = None
    changed_fields: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @classmethod
    def success_created(
        cls,
        entity: Any,
        version_id: Optional[int] = None,
        warnings: Optional[List[str]] = None,
    ) -> "EntityResult":
        """Create a success result for entity creation."""
        return cls(
            success=True,
            entity=entity,
            created=True,
            version_id=version_id,
            warnings=warnings or [],
        )

    @classmethod
    def success_updated(
        cls,
        entity: Any,
        changed_fields: Optional[List[str]] = None,
        version_id: Optional[int] = None,
        warnings: Optional[List[str]] = None,
    ) -> "EntityResult":
        """Create a success result for entity update."""
        return cls(
            success=True,
            entity=entity,
            updated=True,
            changed_fields=changed_fields or [],
            version_id=version_id,
            warnings=warnings or [],
        )

    @classmethod
    def success_deleted(
        cls,
        entity: Optional[Any] = None,
        warnings: Optional[List[str]] = None,
    ) -> "EntityResult":
        """Create a success result for entity deletion."""
        return cls(
            success=True,
            entity=entity,
            deleted=True,
            warnings=warnings or [],
        )

    @classmethod
    def success_no_change(
        cls,
        entity: Any,
        warnings: Optional[List[str]] = None,
    ) -> "EntityResult":
        """Create a success result when no changes were needed."""
        return cls(
            success=True,
            entity=entity,
            warnings=warnings or [],
        )

    @classmethod
    def failure(
        cls,
        error: str,
        entity: Optional[Any] = None,
        warnings: Optional[List[str]] = None,
    ) -> "EntityResult":
        """Create a failure result."""
        return cls(
            success=False,
            error=error,
            entity=entity,
            warnings=warnings or [],
        )

    def to_dict(self) -> Dict[str, Any]:
        """Convert result to dictionary for API responses."""
        result = {
            "success": self.success,
            "created": self.created,
            "updated": self.updated,
            "deleted": self.deleted,
        }

        if self.entity is not None:
            # Extract essential entity info
            entity_info = {
                "id": getattr(self.entity, "id", None),
                "name": getattr(self.entity, "name", None),
                "slug": getattr(self.entity, "slug", None),
            }
            result["entity"] = {k: v for k, v in entity_info.items() if v is not None}

        if self.error:
            result["error"] = self.error

        if self.version_id:
            result["version_id"] = self.version_id

        if self.changed_fields:
            result["changed_fields"] = self.changed_fields

        if self.warnings:
            result["warnings"] = self.warnings

        return result
