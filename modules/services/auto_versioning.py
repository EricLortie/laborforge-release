"""
Auto-Versioning Service - Automatic version creation on entity updates.

Provides utilities for automatically creating version snapshots when entities
are modified. Can be integrated into API endpoints, services, or as event hooks.

Usage:
    # In an API endpoint after commit:
    from modules.services.auto_versioning import auto_version_entity

    agent = update_agent_logic(...)
    db.commit()

    # Create version if significant changes detected
    await auto_version_entity(
        db=db,
        entity_type="agent",
        entity_id=agent.id,
        changed_fields=list(update_data.keys()),
        change_summary=f"Updated via API",
        user_id=current_user.id,
    )

    # Or use the decorator for service methods:
    @auto_version_on_update("agent")
    async def update_agent(self, agent_id: int, updates: dict) -> Agent:
        ...
"""

from __future__ import annotations

import logging
import functools
from typing import Any, Callable, Dict, List, Optional, Set, TypeVar, Union
from datetime import datetime, timezone

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# Fields that trigger versioning when changed (significant changes)
VERSIONED_FIELDS: Dict[str, Set[str]] = {
    "agent": {
        # Core identity/behavior
        "persona", "instructions", "public_description",
        # Model configuration
        "model", "provider", "response_format", "confidence",
        # Capabilities and tools
        "capabilities", "tools", "memory_scope",
        # Access policy (affects who can use)
        "access_level", "access_config", "chat_policy", "chat_rate_limits",
        "fork_policy", "embed_policy",
        # Settings (complex config changes)
        "settings",
        # Federation
        "ap_federation_enabled", "ap_auto_publish_posts",
    },
    "ecosystem": {
        # Core settings
        "settings",
        # Model configuration
        "model_config",
        # Access policy
        "access_level", "interaction_policy",
        # Federation
        "ap_federation_enabled", "a2a_enabled",
    },
    "skill": {
        # Definition
        "prompt_template", "input_schema", "output_schema", "output_format",
        # Requirements
        "required_tools", "required_capabilities",
        # Access
        "visibility", "is_published",
    },
    "workflow": {
        # Definition
        "reactflow_definition", "langgraph_definition",
        # Category and scheduling
        "workflow_category", "schedule_cron",
        # Status
        "is_active",
        # Execution config
        "timeout_seconds", "max_retries",
        # Subworkflow
        "can_be_called_as_subworkflow", "input_schema", "output_schema",
    },
    "mcp_server_definition": {
        # Configuration that affects integrations
        "config_schema", "default_permissions", "required_secrets",
        # Authentication
        "auth_type", "oauth_scopes",
        # Capabilities
        "capability_metadata", "default_capability_tags",
        # Server behavior
        "transport_type", "scope",
        # Cost configuration
        "default_action_point_cost",
    },
    "system_prompt_template": {
        # Core content
        "content", "variables",
        # Template type/classification
        "template_type",
    },
}

# Fields to ignore (never trigger versioning)
IGNORED_FIELDS: Set[str] = {
    "updated_at", "created_at", "last_seen_at", "last_activity_at",
    "avatar_url", "cover_photo_url", "logo_url",  # Branding changes
    "listed", "featured",  # Discovery flags
}


def should_create_version(
    entity_type: str,
    changed_fields: List[str],
    force: bool = False,
) -> bool:
    """
    Determine if a version should be created based on changed fields.

    Args:
        entity_type: Type of entity (agent, ecosystem, skill, workflow)
        changed_fields: List of field names that changed
        force: Force version creation regardless of field changes

    Returns:
        True if a version should be created
    """
    if force:
        return True

    versioned = VERSIONED_FIELDS.get(entity_type, set())
    if not versioned:
        return False

    # Check if any changed field is in the versioned set
    significant_changes = set(changed_fields) & versioned
    ignored = set(changed_fields) & IGNORED_FIELDS

    # If all changes are ignored, don't version
    if changed_fields and not (set(changed_fields) - ignored):
        return False

    return bool(significant_changes)


async def auto_version_entity(
    db: Session,
    entity_type: str,
    entity_id: int,
    changed_fields: List[str],
    change_summary: Optional[str] = None,
    user_id: Optional[int] = None,
    workspace: str = "development",
    force: bool = False,
    version_label: Optional[str] = None,
) -> Optional[Any]:
    """
    Automatically create a version if significant changes were made.

    Args:
        db: Database session
        entity_type: Type of entity (agent, ecosystem, skill, workflow)
        entity_id: ID of the entity
        changed_fields: List of field names that changed
        change_summary: Optional description of changes
        user_id: User who made the changes
        workspace: Target workspace for the version
        force: Force version creation regardless of field changes
        version_label: Optional semantic version label

    Returns:
        Created EntityVersion or None if no version created
    """
    if not should_create_version(entity_type, changed_fields, force):
        logger.debug(
            f"Skipping auto-version for {entity_type}:{entity_id} - "
            f"no significant changes in: {changed_fields}"
        )
        return None

    try:
        from modules.services.version_service import VersionService

        # Generate summary if not provided
        if not change_summary:
            significant = set(changed_fields) & VERSIONED_FIELDS.get(entity_type, set())
            if significant:
                change_summary = f"Updated: {', '.join(sorted(significant))}"
            else:
                change_summary = f"Updated: {', '.join(sorted(changed_fields)[:5])}"
                if len(changed_fields) > 5:
                    change_summary += f" (+{len(changed_fields) - 5} more)"

        service = VersionService(db, user_id=user_id)
        version = await service.create_version(
            entity_type=entity_type,
            entity_id=entity_id,
            change_summary=change_summary,
            version_label=version_label,
            workspace=workspace,
            auto_activate=True,
        )

        logger.info(
            f"Auto-created version {version.version_number} for "
            f"{entity_type}:{entity_id} (fields: {changed_fields})"
        )

        return version

    except Exception as e:
        # Don't fail the update if versioning fails
        logger.warning(
            f"Failed to auto-version {entity_type}:{entity_id}: {e}",
            exc_info=True,
        )
        return None


async def log_settings_changes(
    db: Session,
    entity_type: str,
    entity_id: int,
    old_settings: Dict[str, Any],
    new_settings: Dict[str, Any],
    user_id: Optional[int] = None,
    change_source: str = "api",
    request_id: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> List[Any]:
    """
    Log individual setting changes for audit trail.

    Compares old and new settings dictionaries and creates SettingsChangeLog
    entries for each changed setting.

    Args:
        db: Database session
        entity_type: Type of entity
        entity_id: ID of the entity
        old_settings: Previous settings dictionary
        new_settings: New settings dictionary
        user_id: User who made the changes
        change_source: Source of change (api, ui, migration, seed)
        request_id: Optional request correlation ID
        ip_address: Optional IP address

    Returns:
        List of created SettingsChangeLog entries
    """
    from modules.services.version_service import VersionService

    service = VersionService(db, user_id=user_id)
    logs = []

    def compare_dicts(
        old: Dict[str, Any],
        new: Dict[str, Any],
        path_prefix: str = "",
    ) -> List[tuple]:
        """Recursively compare dicts and return (path, old_val, new_val) tuples."""
        changes = []
        all_keys = set(old.keys()) | set(new.keys())

        for key in all_keys:
            path = f"{path_prefix}.{key}" if path_prefix else key
            old_val = old.get(key)
            new_val = new.get(key)

            if old_val != new_val:
                # If both are dicts, recurse
                if isinstance(old_val, dict) and isinstance(new_val, dict):
                    changes.extend(compare_dicts(old_val, new_val, path))
                else:
                    changes.append((path, old_val, new_val))

        return changes

    try:
        changes = compare_dicts(old_settings or {}, new_settings or {})

        for path, old_val, new_val in changes:
            log_entry = await service.log_setting_change(
                entity_type=entity_type,
                entity_id=entity_id,
                setting_path=path,
                old_value=old_val,
                new_value=new_val,
                change_source=change_source,
                request_id=request_id,
                ip_address=ip_address,
            )
            logs.append(log_entry)

        if logs:
            logger.info(
                f"Logged {len(logs)} setting changes for "
                f"{entity_type}:{entity_id}"
            )

    except Exception as e:
        logger.warning(
            f"Failed to log settings changes for {entity_type}:{entity_id}: {e}",
            exc_info=True,
        )

    return logs


def detect_changes(
    entity: Any,
    update_data: Dict[str, Any],
    fields_to_check: Optional[List[str]] = None,
) -> List[str]:
    """
    Detect which fields actually changed between entity and update data.

    Args:
        entity: The entity object (before update)
        update_data: Dictionary of updates to apply
        fields_to_check: Optional list of fields to check (default: all in update_data)

    Returns:
        List of field names that actually changed
    """
    changed = []
    fields = fields_to_check or list(update_data.keys())

    for field in fields:
        if field not in update_data:
            continue

        old_val = getattr(entity, field, None)
        new_val = update_data[field]

        # Handle None vs missing
        if old_val is None and new_val is None:
            continue

        # Compare values
        if old_val != new_val:
            changed.append(field)

    return changed


# Type variable for generic decorator
T = TypeVar("T")


def auto_version_on_update(
    entity_type: str,
    id_param: str = "entity_id",
    summary_param: str = "change_summary",
) -> Callable[[Callable[..., T]], Callable[..., T]]:
    """
    Decorator to auto-create versions after entity updates.

    Usage:
        @auto_version_on_update("agent", id_param="agent_id")
        async def update_agent(self, agent_id: int, updates: dict) -> Agent:
            # ... update logic ...
            return agent

    Args:
        entity_type: Type of entity being updated
        id_param: Name of the ID parameter in the decorated function
        summary_param: Name of the change summary parameter (optional)

    Returns:
        Decorated function that auto-versions after successful execution
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @functools.wraps(func)
        async def wrapper(*args, **kwargs) -> T:
            # Get entity ID from kwargs or args
            entity_id = kwargs.get(id_param)
            if entity_id is None and args:
                # Try to find it in positional args
                import inspect
                sig = inspect.signature(func)
                params = list(sig.parameters.keys())
                if id_param in params:
                    idx = params.index(id_param)
                    if idx < len(args):
                        entity_id = args[idx]

            # Get change summary if provided
            change_summary = kwargs.get(summary_param)

            # Get updates dict if available
            updates = kwargs.get("updates") or kwargs.get("update_data") or {}

            # Execute the actual function
            result = await func(*args, **kwargs)

            # Try to auto-version after successful execution
            if entity_id and updates:
                # Get db from self if it's a method, or from kwargs
                db = None
                user_id = None

                if args and hasattr(args[0], "db"):
                    db = args[0].db
                    user_id = getattr(args[0], "user_id", None)
                elif "db" in kwargs:
                    db = kwargs["db"]

                if db:
                    changed_fields = list(updates.keys())
                    await auto_version_entity(
                        db=db,
                        entity_type=entity_type,
                        entity_id=entity_id,
                        changed_fields=changed_fields,
                        change_summary=change_summary,
                        user_id=user_id,
                    )

            return result

        return wrapper
    return decorator


class AutoVersioningMixin:
    """
    Mixin class to add auto-versioning capabilities to services.

    Usage:
        class AgentService(AutoVersioningMixin):
            def __init__(self, db: Session, user_id: int = None):
                self.db = db
                self.user_id = user_id
                self.init_auto_versioning("agent")

            async def update_agent(self, agent_id: int, updates: dict):
                agent = self.db.query(Agent).get(agent_id)

                # Capture old state for comparison
                old_settings = agent.settings.copy() if agent.settings else {}

                # Apply updates
                for k, v in updates.items():
                    setattr(agent, k, v)
                self.db.commit()

                # Auto-version
                await self.auto_version_if_needed(
                    entity_id=agent_id,
                    changed_fields=list(updates.keys()),
                )

                # Log settings changes
                if "settings" in updates:
                    await self.log_settings_changes(
                        entity_id=agent_id,
                        old_settings=old_settings,
                        new_settings=agent.settings,
                    )

                return agent
    """

    _auto_version_entity_type: str = ""
    _auto_version_enabled: bool = True

    def init_auto_versioning(self, entity_type: str, enabled: bool = True):
        """Initialize auto-versioning for this service instance."""
        self._auto_version_entity_type = entity_type
        self._auto_version_enabled = enabled

    async def auto_version_if_needed(
        self,
        entity_id: int,
        changed_fields: List[str],
        change_summary: Optional[str] = None,
        force: bool = False,
    ) -> Optional[Any]:
        """Create version if significant changes were made."""
        if not self._auto_version_enabled or not self._auto_version_entity_type:
            return None

        db = getattr(self, "db", None)
        user_id = getattr(self, "user_id", None)

        if not db:
            logger.warning("AutoVersioningMixin: No db session available")
            return None

        return await auto_version_entity(
            db=db,
            entity_type=self._auto_version_entity_type,
            entity_id=entity_id,
            changed_fields=changed_fields,
            change_summary=change_summary,
            user_id=user_id,
            force=force,
        )

    async def log_settings_diff(
        self,
        entity_id: int,
        old_settings: Dict[str, Any],
        new_settings: Dict[str, Any],
        change_source: str = "api",
    ) -> List[Any]:
        """Log individual setting changes."""
        db = getattr(self, "db", None)
        user_id = getattr(self, "user_id", None)

        if not db:
            return []

        return await log_settings_changes(
            db=db,
            entity_type=self._auto_version_entity_type,
            entity_id=entity_id,
            old_settings=old_settings,
            new_settings=new_settings,
            user_id=user_id,
            change_source=change_source,
        )


# Convenience function for API endpoints
async def version_after_update(
    db: Session,
    entity_type: str,
    entity_id: int,
    update_data: Dict[str, Any],
    user_id: Optional[int] = None,
    change_summary: Optional[str] = None,
    old_settings: Optional[Dict[str, Any]] = None,
    new_settings: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Convenience function to call after an entity update in an API endpoint.

    Handles both auto-versioning and settings change logging.

    Args:
        db: Database session
        entity_type: Type of entity
        entity_id: ID of the entity
        update_data: The update data that was applied
        user_id: User who made the changes
        change_summary: Optional description of changes
        old_settings: Previous settings (for settings change logging)
        new_settings: New settings (for settings change logging)

    Returns:
        Dict with version and settings_logs info
    """
    result = {
        "version_created": False,
        "version_number": None,
        "settings_changes_logged": 0,
    }

    # Auto-version
    changed_fields = list(update_data.keys())
    version = await auto_version_entity(
        db=db,
        entity_type=entity_type,
        entity_id=entity_id,
        changed_fields=changed_fields,
        change_summary=change_summary,
        user_id=user_id,
    )

    if version:
        result["version_created"] = True
        result["version_number"] = version.version_number

    # Log settings changes
    if old_settings is not None and new_settings is not None:
        logs = await log_settings_changes(
            db=db,
            entity_type=entity_type,
            entity_id=entity_id,
            old_settings=old_settings,
            new_settings=new_settings,
            user_id=user_id,
        )
        result["settings_changes_logged"] = len(logs)

    return result
