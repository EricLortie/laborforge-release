# modules/custom_fields/__init__.py
"""
Dynamic Custom Fields System

Provides tenant-configurable, schema-validated custom fields for extending
entities with custom metadata.

Components:
- entity_registry: Registry of entity types that support custom fields
- service: CustomFieldService for CRUD operations with cascading inheritance
- access_control: FieldAccessControl for visibility and permissions
- field_types: Field type handlers and validation
"""

from modules.custom_fields.entity_registry import (
    ENTITY_TYPE_REGISTRY,
    register_entity_type,
    get_entity_config,
    get_entity_model,
    get_supported_entity_types,
    validate_entity_registry,
)

from modules.custom_fields.service import CustomFieldService

from modules.custom_fields.access_control import FieldAccessControl

__all__ = [
    # Registry
    "ENTITY_TYPE_REGISTRY",
    "register_entity_type",
    "get_entity_config",
    "get_entity_model",
    "get_supported_entity_types",
    "validate_entity_registry",
    # Services
    "CustomFieldService",
    "FieldAccessControl",
]
