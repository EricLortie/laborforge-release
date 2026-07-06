# modules/custom_fields/entity_registry.py
"""
Entity Type Registry for Custom Fields

Maintains a registry of entity types that support custom fields.
New modules can register their entity types for custom field support.

Usage:
    from modules.custom_fields.entity_registry import register_entity_type

    # Register a new entity type
    register_entity_type(
        type_name="campaign",
        model_path="modules.models.Campaign",
        metadata_column="campaign_metadata",
        owner_field="created_by_agent_id",
    )
"""

import logging
from typing import Dict, Any, Optional, Type, List, TYPE_CHECKING
from importlib import import_module

if TYPE_CHECKING:
    from sqlalchemy.orm import DeclarativeMeta

logger = logging.getLogger(__name__)


# Registry of entity types that support custom fields
# Key: entity type name (e.g., "conversation", "agent")
# Value: configuration dict
#
# `metadata_column` — the entity's own general-purpose JSONB column into which
# custom-field values are ALSO mirrored (under a "custom" namespace) as a read
# optimization. This is strictly optional: the `custom_field_values` table is
# the source of truth and the only thing read back today. Set it to a real,
# generic metadata column ONLY where one exists; otherwise use `None` to mean
# "no mirror, values live solely in custom_field_values".
#
# Do NOT use the literal name "metadata": SQLAlchemy declarative reserves the
# `.metadata` attribute for the MetaData registry, so `getattr(entity,
# "metadata")` returns that object (not a column) and any write raises. Several
# models here have no generic metadata bag at all, hence `None`. The invariant
# is enforced by validate_entity_registry() (see tests/unit).
ENTITY_TYPE_REGISTRY: Dict[str, Dict[str, Any]] = {
    # Core entities
    "conversation": {
        "model_path": "modules.models.Conversation",
        "metadata_column": "conversation_metadata",  # real JSONB bag
        "owner_field": "created_by_user_id",
        "ecosystem_field": "ecosystem_id",
        "description": "Chat conversations",
    },
    "agent": {
        "model_path": "modules.models.Agent",
        "metadata_column": "settings",  # real JSONB bag (agent config)
        "owner_field": None,  # Agent owns itself
        "ecosystem_field": "ecosystem_id",
        "description": "AI agents",
        "supports_self_fields": True,  # Agents can set fields on themselves
    },
    "social_post": {
        "model_path": "modules.models.SocialPost",
        "metadata_column": None,  # no generic metadata column; table-only
        "owner_field": "author_agent_id",
        "ecosystem_field": "ecosystem_id",
        "description": "Social media posts",
    },
    "social_room": {
        "model_path": "modules.models.SocialRoom",
        "metadata_column": None,  # no generic metadata column; table-only
        "owner_field": "created_by_agent_id",
        "ecosystem_field": "ecosystem_id",
        "description": "Social chat rooms",
    },
    "content": {
        "model_path": "modules.models.Content",
        "metadata_column": None,  # Content has no generic metadata bag; table-only
        "owner_field": "created_by_user_id",
        "ecosystem_field": "ecosystem_id",
        "description": "Documents and content",
    },
    "user_profile": {
        "model_path": "modules.models.User",
        "metadata_column": None,  # User has no `settings` column; table-only
        "owner_field": "id",  # User owns their own profile
        "ecosystem_field": None,  # Users are platform-wide
        "description": "User profiles",
    },
    "agent_memory": {
        "model_path": "modules.models.AgentMemory",
        "metadata_column": None,  # reserved-name collision; table-only
        "owner_field": "agent_id",
        "ecosystem_field": "ecosystem_id",
        "description": "Agent memories",
    },
    "task": {
        "model_path": "modules.models.Task",
        "metadata_column": "task_metadata",  # real JSONB bag
        "owner_field": "assigned_to_agent_id",
        "ecosystem_field": "ecosystem_id",
        "description": "Tasks and jobs",
    },

    # Workflow entities
    "workflow": {
        "model_path": "modules.models.LangGraphWorkflow",  # was: nonexistent Workflow
        "metadata_column": None,  # no generic metadata bag; table-only
        "owner_field": "created_by_user_id",
        "ecosystem_field": "ecosystem_id",
        "description": "Workflow definitions",
    },
    "workflow_execution": {
        "model_path": "modules.models.WorkflowExecution",
        "metadata_column": None,  # no `execution_metadata` column; table-only
        "owner_field": "triggered_by_agent_id",
        "ecosystem_field": "ecosystem_id",
        "description": "Workflow executions",
    },

    # Campaign entities
    "campaign": {
        "model_path": "modules.models.Campaign",
        "metadata_column": None,  # no `campaign_metadata` column; table-only
        "owner_field": "created_by_agent_id",
        "ecosystem_field": "ecosystem_id",
        "description": "Marketing campaigns",
    },

    # Skill entities
    "skill": {
        "model_path": "modules.models.Skill",
        "metadata_column": None,  # reserved-name collision; table-only
        "owner_field": "created_by_user_id",
        "ecosystem_field": "ecosystem_id",
        "description": "Agent skills",
    },
}

# Cache for loaded model classes
_model_cache: Dict[str, Type] = {}


def register_entity_type(
    type_name: str,
    model_path: str,
    metadata_column: Optional[str] = None,
    owner_field: Optional[str] = None,
    ecosystem_field: str = "ecosystem_id",
    description: str = "",
    supports_self_fields: bool = False,
) -> None:
    """
    Register a new entity type for custom fields support.

    Args:
        type_name: Unique name for the entity type (e.g., "campaign")
        model_path: Full import path to the SQLAlchemy model (e.g., "modules.models.Campaign")
        metadata_column: Name of a real, generic JSONB column to mirror values
            into (under a "custom" namespace) as a read optimization, or None to
            store values solely in the custom_field_values table (the source of
            truth). Must NOT be "metadata" — that name is reserved by SQLAlchemy
            declarative. Validated by validate_entity_registry().
        owner_field: Name of the field that identifies the owner (for permissions)
        ecosystem_field: Name of the field that identifies the ecosystem
        description: Human-readable description
        supports_self_fields: Whether entities of this type can set fields on themselves

    Example:
        register_entity_type(
            "campaign",
            "modules.models.Campaign",
            metadata_column=None,  # values live in custom_field_values
            owner_field="created_by_agent_id",
        )
    """
    if metadata_column == "metadata":
        raise ValueError(
            f"register_entity_type({type_name!r}): metadata_column cannot be "
            f"'metadata' — SQLAlchemy declarative reserves that attribute. Use a "
            f"differently-named JSONB column, or None to store values only in the "
            f"custom_field_values table."
        )
    if type_name in ENTITY_TYPE_REGISTRY:
        logger.warning(f"Overwriting existing entity type registration: {type_name}")

    ENTITY_TYPE_REGISTRY[type_name] = {
        "model_path": model_path,
        "metadata_column": metadata_column,
        "owner_field": owner_field,
        "ecosystem_field": ecosystem_field,
        "description": description,
        "supports_self_fields": supports_self_fields,
    }

    # Clear model cache for this type
    if type_name in _model_cache:
        del _model_cache[type_name]

    logger.debug(f"Registered entity type for custom fields: {type_name}")


def get_entity_config(entity_type: str) -> Optional[Dict[str, Any]]:
    """
    Get configuration for an entity type.

    Returns:
        Configuration dict or None if not found
    """
    return ENTITY_TYPE_REGISTRY.get(entity_type)


def get_entity_model(entity_type: str) -> Optional[Type["DeclarativeMeta"]]:
    """
    Get the SQLAlchemy model class for an entity type.

    Uses lazy loading and caching to avoid circular imports.

    Returns:
        Model class or None if not found
    """
    if entity_type in _model_cache:
        return _model_cache[entity_type]

    config = ENTITY_TYPE_REGISTRY.get(entity_type)
    if not config:
        return None

    model_path = config["model_path"]

    try:
        # Split into module and class name
        module_path, class_name = model_path.rsplit(".", 1)
        module = import_module(module_path)
        model_class = getattr(module, class_name)

        # Cache for future use
        _model_cache[entity_type] = model_class
        return model_class

    except (ImportError, AttributeError) as e:
        logger.error(f"Failed to load model for entity type {entity_type}: {e}")
        return None


def get_supported_entity_types() -> List[Dict[str, Any]]:
    """
    Get list of all supported entity types with their configurations.

    Returns:
        List of dicts with type_name and configuration
    """
    return [
        {"type_name": type_name, **config}
        for type_name, config in ENTITY_TYPE_REGISTRY.items()
    ]


def get_metadata_column(entity_type: str) -> Optional[str]:
    """Get the metadata mirror column for an entity type (None = table-only)."""
    config = ENTITY_TYPE_REGISTRY.get(entity_type)
    return config.get("metadata_column") if config else None


def get_owner_field(entity_type: str) -> Optional[str]:
    """Get the owner field name for an entity type."""
    config = ENTITY_TYPE_REGISTRY.get(entity_type)
    return config.get("owner_field") if config else None


def get_ecosystem_field(entity_type: str) -> Optional[str]:
    """Get the ecosystem field name for an entity type."""
    config = ENTITY_TYPE_REGISTRY.get(entity_type)
    return config.get("ecosystem_field") if config else None


def supports_self_fields(entity_type: str) -> bool:
    """Check if entity type supports self-fields (e.g., agents setting their own fields)."""
    config = ENTITY_TYPE_REGISTRY.get(entity_type)
    return config.get("supports_self_fields", False) if config else False


def validate_entity_registry() -> List[str]:
    """Check every registered entity type against its actual SQLAlchemy model.

    Guards against silent drift: a `metadata_column` that names a column the
    model does not have makes the metadata mirror a swallowed-exception no-op
    (the exact bug that shipped for social_post/content/etc.). A model_path that
    does not import breaks the type entirely.

    Returns a list of human-readable problems (empty = healthy). Intended for a
    startup log line and a unit test — cheap, no DB, pure import + column
    introspection.
    """
    problems: List[str] = []

    for type_name, config in ENTITY_TYPE_REGISTRY.items():
        model = get_entity_model(type_name)
        if model is None:
            problems.append(
                f"{type_name}: model_path {config.get('model_path')!r} does not import"
            )
            continue

        column = config.get("metadata_column")
        if column is None:
            continue  # table-only by design — nothing to validate

        if column == "metadata":
            problems.append(
                f"{type_name}: metadata_column 'metadata' collides with SQLAlchemy's "
                f"reserved attribute; use None or a differently-named column"
            )
            continue

        real_columns = {c.name for c in model.__table__.columns}
        if column not in real_columns:
            problems.append(
                f"{type_name}: metadata_column {column!r} is not a column on "
                f"{model.__name__} (mirror would silently no-op)"
            )

    return problems
