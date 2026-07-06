# modules/api/custom_fields.py
"""
Custom Fields API Endpoints

Provides REST API for:
- Getting field definitions (UI schema generation)
- Getting/setting custom field values on entities
- Managing custom field definitions (admin)
"""

import logging
from typing import Dict, Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.api.auth import current_active_user
from modules.api.dependencies import (
    get_current_ecosystem_id,
    get_current_user_optional,
)
from modules.models import User, Agent
from modules.custom_fields import (
    CustomFieldService,
    FieldAccessControl,
    get_supported_entity_types,
    get_entity_model,
)
from modules.models import CustomFieldDefinition

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/custom-fields", tags=["custom-fields"])


# =============================================================================
# Pydantic Schemas
# =============================================================================

class FieldOption(BaseModel):
    """Field option for select/multi_select fields."""
    value: str
    label: str
    color: Optional[str] = None


class FieldUIConfig(BaseModel):
    """UI configuration for a field."""
    input_type: Optional[str] = None
    placeholder: Optional[str] = None
    help_text: Optional[str] = None
    width: Optional[str] = None
    section: Optional[str] = None
    display_in_list: Optional[bool] = None
    display_in_detail: Optional[bool] = None
    readonly: Optional[bool] = None
    conditional: Optional[Dict[str, Any]] = None


class FieldDefinitionResponse(BaseModel):
    """Response schema for field definition."""
    name: str
    label: str
    description: Optional[str] = None
    type: str
    required: bool = False
    default: Optional[Any] = None
    options: Optional[List[FieldOption]] = None
    validation: Optional[Dict[str, Any]] = None
    visibility: str = "ecosystem"
    ui: Optional[Dict[str, Any]] = None

    class Config:
        from_attributes = True


class EntityTypeInfo(BaseModel):
    """Information about a supported entity type."""
    type_name: str
    description: Optional[str] = None
    metadata_column: Optional[str] = None  # None = values stored table-only
    supports_self_fields: bool = False


class SetFieldValueRequest(BaseModel):
    """Request to set a custom field value."""
    value: Any


class SetFieldValuesRequest(BaseModel):
    """Request to set multiple custom field values."""
    values: Dict[str, Any]


class FieldValueResponse(BaseModel):
    """Response for a field value operation."""
    success: bool
    field_name: Optional[str] = None
    value: Optional[Any] = None
    errors: Optional[List[str]] = None


# =============================================================================
# Entity Type Endpoints
# =============================================================================

@router.get("/entity-types", response_model=List[EntityTypeInfo])
async def list_entity_types():
    """
    List all entity types that support custom fields.

    Returns information about each entity type including:
    - type_name: The entity type identifier
    - description: Human-readable description
    - supports_self_fields: Whether entities can set fields on themselves
    """
    entity_types = get_supported_entity_types()
    return [
        EntityTypeInfo(
            type_name=et["type_name"],
            description=et.get("description"),
            metadata_column=et["metadata_column"],
            supports_self_fields=et.get("supports_self_fields", False),
        )
        for et in entity_types
    ]


# =============================================================================
# Field Definition Endpoints
# =============================================================================

@router.get("/definitions/{entity_type}", response_model=List[FieldDefinitionResponse])
async def get_field_definitions(
    entity_type: str,
    include_inherited: bool = Query(True, description="Include inherited fields from admin ecosystem"),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """
    Get custom field definitions for an entity type.

    Returns field definitions in UI-friendly format for form generation.
    Includes inherited fields from admin ecosystem by default.

    Field visibility is applied - only fields visible to the current user are returned.
    """
    service = CustomFieldService(db, ecosystem_id)
    access_control = FieldAccessControl(db, ecosystem_id)

    # Get all definitions
    definitions = service.get_field_definitions(
        entity_type,
        include_inherited=include_inherited,
    )

    # Filter by visibility
    visible_definitions = access_control.filter_visible_fields(user, definitions)

    # Convert to UI schema
    return [
        FieldDefinitionResponse(
            name=d.field_name,
            label=d.display_name,
            description=d.description,
            type=d.field_type,
            required=d.is_required,
            default=d.default_value,
            options=_format_options(d),
            validation=d.value_schema,
            visibility=d.visibility,
            ui=d.ui_config,
        )
        for d in visible_definitions
    ]


@router.get("/definitions/{entity_type}/{field_name}", response_model=FieldDefinitionResponse)
async def get_field_definition(
    entity_type: str,
    field_name: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
):
    """
    Get a specific field definition.
    """
    service = CustomFieldService(db, ecosystem_id)
    access_control = FieldAccessControl(db, ecosystem_id)

    definition = service.get_field_definition(entity_type, field_name)
    if not definition:
        raise HTTPException(404, f"Field not found: {entity_type}.{field_name}")

    # Check visibility
    if not access_control.can_view_field(user, definition):
        raise HTTPException(404, f"Field not found: {entity_type}.{field_name}")

    return FieldDefinitionResponse(
        name=definition.field_name,
        label=definition.display_name,
        description=definition.description,
        type=definition.field_type,
        required=definition.is_required,
        default=definition.default_value,
        options=_format_options(definition),
        validation=definition.value_schema,
        visibility=definition.visibility,
        ui=definition.ui_config,
    )


# =============================================================================
# Extraction Hints Endpoint (for LLM integration)
# NOTE: Must be defined BEFORE /{entity_type}/{entity_id} to avoid route conflict
# =============================================================================

@router.get("/extraction-hints/{entity_type}")
async def get_extraction_hints(
    entity_type: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """
    Get LLM extraction hints for an entity type.

    Returns fields configured for auto-extraction with their hints.
    Used by the conversation graph for automatic field extraction.
    """
    service = CustomFieldService(db, ecosystem_id)
    return service.get_extraction_hints(entity_type)


@router.get("/usage")
async def get_custom_field_usage(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get custom field usage statistics and limits.

    Returns current usage counts vs configured limits for:
    - Field definitions per entity type
    - Total definitions per ecosystem

    Useful for admin dashboards and capacity planning.
    """
    service = CustomFieldService(db, ecosystem_id)
    return service.get_definition_usage()


# =============================================================================
# Content Type Endpoints
# NOTE: Must be defined BEFORE /{entity_type}/{entity_id} to avoid route conflict
# =============================================================================

class ContentTypeInfo(BaseModel):
    """A content type (field set) available for an entity type."""
    key: str
    label: str
    description: Optional[str] = None
    discriminator_field: str
    discriminator_value: str
    field_count: int
    config: Optional[Dict[str, Any]] = None


@router.get("/content-types/{entity_type}", response_model=List[ContentTypeInfo])
async def list_content_types(
    entity_type: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
):
    """
    List the content types (field sets) available for an entity type.

    A content type turns a generic record into a typed one (a `release` post) by
    grouping fields that apply only when a discriminator field matches.
    """
    service = CustomFieldService(db, ecosystem_id)
    all_defs = service.get_field_definitions(entity_type)
    result = []
    for s in service.get_field_sets(entity_type):
        field_count = len([d for d in all_defs if d.field_set_key == s.set_key])
        result.append(ContentTypeInfo(
            key=s.set_key,
            label=s.label,
            description=s.description,
            discriminator_field=s.discriminator_field,
            discriminator_value=s.discriminator_value,
            field_count=field_count,
            config=s.config or {},
        ))
    return result


@router.get("/{entity_type}/{entity_id}/schema")
async def get_entity_schema(
    entity_type: str,
    entity_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get the resolved content type and applicable fields for a specific record.

    Answers "which fields does THIS post have?" — the base fields plus the
    fields of the record's active content type (resolved from its discriminator
    value). Field visibility is applied for the current user.
    """
    service = CustomFieldService(db, ecosystem_id)
    access_control = FieldAccessControl(db, ecosystem_id)

    content_type = service.resolve_content_type(entity_type, entity_id)
    definitions = service.get_applicable_field_definitions(entity_type, entity_id=entity_id)
    visible = access_control.filter_visible_fields(user, definitions)

    return {
        "entity_type": entity_type,
        "entity_id": entity_id,
        "content_type": content_type.set_key if content_type else None,
        "content_type_label": content_type.label if content_type else None,
        "fields": [
            FieldDefinitionResponse(
                name=d.field_name,
                label=d.display_name,
                description=d.description,
                type=d.field_type,
                required=d.is_required,
                default=d.default_value,
                options=_format_options(d),
                validation=d.value_schema,
                visibility=d.visibility,
                ui=d.ui_config,
            )
            for d in visible
        ],
    }


# =============================================================================
# Field Value Endpoints
# =============================================================================

@router.get("/{entity_type}/{entity_id}")
async def get_entity_custom_fields(
    entity_type: str,
    entity_id: int,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Get all custom field values for an entity.

    Values are filtered based on the current user's visibility permissions.
    """
    service = CustomFieldService(db, ecosystem_id)
    access_control = FieldAccessControl(db, ecosystem_id)

    # Get entity owner for visibility checks
    entity_owner = _get_entity_owner(db, entity_type, entity_id)

    # Get definitions for filtering
    definitions = service.get_field_definitions(entity_type)

    # Get values
    values = service.get_field_values(entity_type, entity_id)

    # Filter by visibility
    filtered_values = access_control.filter_readable_values(
        user, values, definitions, entity_owner
    )

    return filtered_values


@router.patch("/{entity_type}/{entity_id}", response_model=FieldValueResponse)
async def update_entity_custom_fields(
    entity_type: str,
    entity_id: int,
    request: SetFieldValuesRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Update multiple custom field values for an entity.

    Only fields the user has write permission for will be updated.
    """
    service = CustomFieldService(db, ecosystem_id)
    access_control = FieldAccessControl(db, ecosystem_id)

    # Check write permissions for each field
    errors = []
    allowed_values = {}

    for field_name, value in request.values.items():
        definition = service.get_field_definition(entity_type, field_name)
        if not definition:
            errors.append(f"Unknown field: {field_name}")
            continue

        if not access_control.can_write_value(user, definition, entity_type, entity_id):
            errors.append(f"No write permission for field: {field_name}")
            continue

        allowed_values[field_name] = value

    if errors and not allowed_values:
        return FieldValueResponse(success=False, errors=errors)

    # Set allowed values
    success, set_errors = service.set_field_values(
        entity_type=entity_type,
        entity_id=entity_id,
        values=allowed_values,
        actor_user_id=user.id,
        change_source="api",
    )

    db.commit()

    all_errors = errors + set_errors
    return FieldValueResponse(
        success=success and not errors,
        errors=all_errors if all_errors else None,
    )


@router.put("/{entity_type}/{entity_id}/{field_name}", response_model=FieldValueResponse)
async def set_field_value(
    entity_type: str,
    entity_id: int,
    field_name: str,
    request: SetFieldValueRequest,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Set a single custom field value.
    """
    service = CustomFieldService(db, ecosystem_id)
    access_control = FieldAccessControl(db, ecosystem_id)

    # Get definition
    definition = service.get_field_definition(entity_type, field_name)
    if not definition:
        raise HTTPException(404, f"Field not found: {entity_type}.{field_name}")

    # Check write permission
    if not access_control.can_write_value(user, definition, entity_type, entity_id):
        raise HTTPException(403, f"No write permission for field: {field_name}")

    # Set value
    success, error = service.set_field_value(
        entity_type=entity_type,
        entity_id=entity_id,
        field_name=field_name,
        value=request.value,
        actor_user_id=user.id,
        change_source="api",
    )

    db.commit()

    if not success:
        return FieldValueResponse(
            success=False,
            field_name=field_name,
            errors=[error] if error else None,
        )

    return FieldValueResponse(
        success=True,
        field_name=field_name,
        value=request.value,
    )


@router.delete("/{entity_type}/{entity_id}/{field_name}", response_model=FieldValueResponse)
async def clear_field_value(
    entity_type: str,
    entity_id: int,
    field_name: str,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db),
):
    """
    Clear (remove) a custom field value.
    """
    service = CustomFieldService(db, ecosystem_id)
    access_control = FieldAccessControl(db, ecosystem_id)

    # Get definition
    definition = service.get_field_definition(entity_type, field_name)
    if not definition:
        raise HTTPException(404, f"Field not found: {entity_type}.{field_name}")

    # Check write permission
    if not access_control.can_write_value(user, definition, entity_type, entity_id):
        raise HTTPException(403, f"No write permission for field: {field_name}")

    # Clear value
    success = service.clear_field_value(
        entity_type=entity_type,
        entity_id=entity_id,
        field_name=field_name,
        actor_user_id=user.id,
    )

    db.commit()

    return FieldValueResponse(
        success=success,
        field_name=field_name,
    )


# =============================================================================
# Helper Functions
# =============================================================================

def _format_options(definition: CustomFieldDefinition) -> Optional[List[FieldOption]]:
    """Format field options for response."""
    if definition.field_type not in ("select", "multi_select"):
        return None

    # Try ui_config first
    if definition.ui_config and "options" in definition.ui_config:
        options = definition.ui_config["options"]
        if isinstance(options, list):
            return [
                FieldOption(
                    value=opt.get("value", str(opt)) if isinstance(opt, dict) else str(opt),
                    label=opt.get("label", str(opt.get("value", opt))) if isinstance(opt, dict) else str(opt),
                    color=opt.get("color") if isinstance(opt, dict) else None,
                )
                for opt in options
            ]

    # Fall back to schema enum
    if definition.value_schema:
        enum_values = definition.value_schema.get("enum", [])
        if not enum_values and "items" in definition.value_schema:
            enum_values = definition.value_schema["items"].get("enum", [])

        if enum_values:
            return [
                FieldOption(value=str(v), label=str(v))
                for v in enum_values
            ]

    return None


def _get_entity_owner(db: Session, entity_type: str, entity_id: int):
    """Get the owner of an entity for visibility checks."""
    from modules.custom_fields.entity_registry import get_owner_field

    model = get_entity_model(entity_type)
    if not model:
        return None

    owner_field = get_owner_field(entity_type)
    if not owner_field:
        return None

    try:
        entity = db.query(model).filter(model.id == entity_id).first()
        if not entity:
            return None

        owner_id = getattr(entity, owner_field, None)
        if not owner_id:
            return None

        # Determine if owner is user or agent
        if owner_field.endswith("user_id"):
            return db.query(User).filter(User.id == owner_id).first()
        elif owner_field.endswith("agent_id"):
            return db.query(Agent).filter(Agent.id == owner_id).first()

    except Exception as e:
        logger.warning(f"Error getting entity owner: {e}")

    return None
