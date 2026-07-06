"""
Custom Field Tools Mixin

Provides MCP tools for managing custom fields on entities.
Allows agents to set fields on themselves and read custom field values.
"""

import logging
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework import mcp_tool

logger = logging.getLogger(__name__)


class CustomFieldToolsMixin:
    """
    Mixin providing custom field management tools for agents.

    Tools:
        Self-Fields:
        - set_my_custom_field: Set a custom field value on yourself
        - get_my_custom_fields: Get all custom field values for yourself
        - clear_my_custom_field: Clear a custom field value on yourself

        Entity Fields (with permissions):
        - get_entity_custom_fields: Get custom field values for an entity
        - set_entity_custom_field: Set a custom field value on an entity

        Field Definitions:
        - list_custom_field_definitions: List available field definitions for an entity type
    """

    # ========================================================================
    # SELF-FIELD TOOLS (Agent sets fields on themselves)
    # ========================================================================

    @mcp_tool()
    async def set_my_custom_field(
        self,
        field_name: str,
        value: Any,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Set a custom field value on yourself (the calling agent).

        This allows you to store metadata about yourself that persists
        across conversations. Use this for tracking your current state,
        preferences, or any custom attributes defined for agents.

        Args:
            field_name: Name of the custom field to set
            value: Value to set (type must match field definition)
            agent_id: Your agent ID (provided by the system)
            ecosystem_id: Optional ecosystem ID for field resolution

        Returns:
            Success status and updated field value
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent
            from modules.custom_fields import CustomFieldService, FieldAccessControl

            if not field_name or not field_name.strip():
                return {"success": False, "error": "field_name cannot be empty"}

            db = SessionLocal()
            try:
                # Verify agent exists
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if not agent:
                    return {"success": False, "error": f"Agent {agent_id} not found"}

                # Use agent's ecosystem if not provided
                eco_id = ecosystem_id or agent.ecosystem_id

                # Initialize service and access control
                service = CustomFieldService(db, eco_id)
                access_control = FieldAccessControl(db, eco_id)

                # Get field definition
                field_def = service.get_field_definition("agent", field_name)
                if not field_def:
                    return {
                        "success": False,
                        "error": f"Field '{field_name}' not found for entity type 'agent'"
                    }

                # Check if agent can write to self
                # For self-fields, the agent is both actor and entity owner
                if not access_control.can_write_value(agent, field_def, "agent", agent_id):
                    return {
                        "success": False,
                        "error": f"You don't have permission to set field '{field_name}'"
                    }

                # Set the value
                success, error = service.set_field_value(
                    entity_type="agent",
                    entity_id=agent_id,
                    field_name=field_name,
                    value=value,
                    actor_agent_id=agent_id,
                    change_source="mcp_self_field",
                )

                if not success:
                    return {"success": False, "error": error or "Failed to set field value"}

                db.commit()

                logger.info(f"Agent {agent_id} set self-field {field_name}")
                return {
                    "success": True,
                    "message": f"Field '{field_name}' updated successfully",
                    "field_name": field_name,
                    "value": value,
                    "agent_id": agent_id,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error setting agent self-field: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def get_my_custom_fields(
        self,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get all custom field values set on yourself (the calling agent).

        Returns all custom fields you have access to view, including
        fields you've set on yourself and any inherited field values.

        Args:
            agent_id: Your agent ID (provided by the system)
            ecosystem_id: Optional ecosystem ID for field resolution

        Returns:
            Dictionary of field names to values
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent
            from modules.custom_fields import CustomFieldService, FieldAccessControl

            db = SessionLocal()
            try:
                # Verify agent exists
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if not agent:
                    return {"success": False, "error": f"Agent {agent_id} not found"}

                # Use agent's ecosystem if not provided
                eco_id = ecosystem_id or agent.ecosystem_id

                # Initialize service and access control
                service = CustomFieldService(db, eco_id)
                access_control = FieldAccessControl(db, eco_id)

                # Get field definitions for agent entity type
                definitions = service.get_field_definitions("agent")

                # Get all field values
                all_values = service.get_field_values("agent", agent_id)

                # Filter by visibility (agent viewing self)
                visible_values = access_control.filter_readable_values(
                    agent, all_values, definitions, agent
                )

                return {
                    "success": True,
                    "agent_id": agent_id,
                    "agent_name": agent.name,
                    "fields": visible_values,
                    "field_count": len(visible_values),
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error getting agent self-fields: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def clear_my_custom_field(
        self,
        field_name: str,
        agent_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Clear a custom field value on yourself (the calling agent).

        This removes the field value, reverting to any default value
        defined in the field definition.

        Args:
            field_name: Name of the custom field to clear
            agent_id: Your agent ID (provided by the system)
            ecosystem_id: Optional ecosystem ID for field resolution

        Returns:
            Success status
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent
            from modules.custom_fields import CustomFieldService, FieldAccessControl

            if not field_name or not field_name.strip():
                return {"success": False, "error": "field_name cannot be empty"}

            db = SessionLocal()
            try:
                # Verify agent exists
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if not agent:
                    return {"success": False, "error": f"Agent {agent_id} not found"}

                # Use agent's ecosystem if not provided
                eco_id = ecosystem_id or agent.ecosystem_id

                # Initialize service and access control
                service = CustomFieldService(db, eco_id)
                access_control = FieldAccessControl(db, eco_id)

                # Get field definition
                field_def = service.get_field_definition("agent", field_name)
                if not field_def:
                    return {
                        "success": False,
                        "error": f"Field '{field_name}' not found for entity type 'agent'"
                    }

                # Check if agent can write to self
                if not access_control.can_write_value(agent, field_def, "agent", agent_id):
                    return {
                        "success": False,
                        "error": f"You don't have permission to clear field '{field_name}'"
                    }

                # Clear the value
                success = service.clear_field_value(
                    entity_type="agent",
                    entity_id=agent_id,
                    field_name=field_name,
                    actor_agent_id=agent_id,
                )

                db.commit()

                logger.info(f"Agent {agent_id} cleared self-field {field_name}")
                return {
                    "success": success,
                    "message": f"Field '{field_name}' cleared successfully" if success else "Field was not set",
                    "field_name": field_name,
                    "agent_id": agent_id,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error clearing agent self-field: {e}")
            return {"success": False, "error": str(e)}

    # ========================================================================
    # ENTITY FIELD TOOLS (Read/write fields on other entities)
    # ========================================================================

    @mcp_tool()
    async def get_entity_custom_fields(
        self,
        entity_type: str,
        entity_id: int,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get custom field values for an entity.

        Returns fields you have permission to view based on visibility settings.

        Args:
            entity_type: Type of entity (agent, conversation, social_post, content, etc.)
            entity_id: ID of the entity
            agent_id: Your agent ID (for permission checking)
            ecosystem_id: Ecosystem ID for field resolution

        Returns:
            Dictionary of field names to values
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent
            from modules.custom_fields import (
                CustomFieldService,
                FieldAccessControl,
                get_entity_model,
            )

            db = SessionLocal()
            try:
                # Get viewing agent (for permission checks)
                viewer = None
                eco_id = ecosystem_id
                if agent_id:
                    viewer = db.query(Agent).filter(Agent.id == agent_id).first()
                    if viewer and not eco_id:
                        eco_id = viewer.ecosystem_id

                if not eco_id:
                    return {"success": False, "error": "ecosystem_id is required"}

                # Verify entity exists
                model = get_entity_model(entity_type)
                if not model:
                    return {
                        "success": False,
                        "error": f"Unknown entity type: {entity_type}"
                    }

                entity = db.query(model).filter(model.id == entity_id).first()
                if not entity:
                    return {
                        "success": False,
                        "error": f"{entity_type} with ID {entity_id} not found"
                    }

                # Get entity owner for visibility checks
                entity_owner = None
                from modules.custom_fields.entity_registry import get_owner_field
                owner_field = get_owner_field(entity_type)
                if owner_field:
                    owner_id = getattr(entity, owner_field, None)
                    if owner_id:
                        if owner_field.endswith("agent_id"):
                            entity_owner = db.query(Agent).filter(Agent.id == owner_id).first()
                        # Could also handle user_id if needed

                # Initialize service and access control
                service = CustomFieldService(db, eco_id)
                access_control = FieldAccessControl(db, eco_id)

                # Get field definitions
                definitions = service.get_field_definitions(entity_type)

                # Get all field values
                all_values = service.get_field_values(entity_type, entity_id)

                # Filter by visibility
                visible_values = access_control.filter_readable_values(
                    viewer, all_values, definitions, entity_owner
                )

                return {
                    "success": True,
                    "entity_type": entity_type,
                    "entity_id": entity_id,
                    "fields": visible_values,
                    "field_count": len(visible_values),
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error getting entity custom fields: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def set_entity_custom_field(
        self,
        entity_type: str,
        entity_id: int,
        field_name: str,
        value: Any,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Set a custom field value on an entity.

        Requires appropriate write permissions for the field.

        Args:
            entity_type: Type of entity (agent, conversation, social_post, content, etc.)
            entity_id: ID of the entity
            field_name: Name of the custom field to set
            value: Value to set (type must match field definition)
            agent_id: Your agent ID (for permission checking)
            ecosystem_id: Ecosystem ID for field resolution

        Returns:
            Success status and updated field value
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent
            from modules.custom_fields import (
                CustomFieldService,
                FieldAccessControl,
                get_entity_model,
            )

            if not field_name or not field_name.strip():
                return {"success": False, "error": "field_name cannot be empty"}

            db = SessionLocal()
            try:
                # Get acting agent
                actor = None
                eco_id = ecosystem_id
                if agent_id:
                    actor = db.query(Agent).filter(Agent.id == agent_id).first()
                    if actor and not eco_id:
                        eco_id = actor.ecosystem_id

                if not eco_id:
                    return {"success": False, "error": "ecosystem_id is required"}

                # Verify entity exists
                model = get_entity_model(entity_type)
                if not model:
                    return {
                        "success": False,
                        "error": f"Unknown entity type: {entity_type}"
                    }

                entity = db.query(model).filter(model.id == entity_id).first()
                if not entity:
                    return {
                        "success": False,
                        "error": f"{entity_type} with ID {entity_id} not found"
                    }

                # Initialize service and access control
                service = CustomFieldService(db, eco_id)
                access_control = FieldAccessControl(db, eco_id)

                # Get field definition
                field_def = service.get_field_definition(entity_type, field_name)
                if not field_def:
                    return {
                        "success": False,
                        "error": f"Field '{field_name}' not found for entity type '{entity_type}'"
                    }

                # Check write permission
                if not access_control.can_write_value(actor, field_def, entity_type, entity_id):
                    return {
                        "success": False,
                        "error": f"You don't have permission to set field '{field_name}'"
                    }

                # Set the value
                success, error = service.set_field_value(
                    entity_type=entity_type,
                    entity_id=entity_id,
                    field_name=field_name,
                    value=value,
                    actor_agent_id=agent_id,
                    change_source="mcp_entity_field",
                )

                if not success:
                    return {"success": False, "error": error or "Failed to set field value"}

                db.commit()

                logger.info(f"Agent {agent_id} set field {field_name} on {entity_type}/{entity_id}")
                return {
                    "success": True,
                    "message": f"Field '{field_name}' updated successfully",
                    "entity_type": entity_type,
                    "entity_id": entity_id,
                    "field_name": field_name,
                    "value": value,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error setting entity custom field: {e}")
            return {"success": False, "error": str(e)}

    # ========================================================================
    # FIELD DEFINITION TOOLS
    # ========================================================================

    @mcp_tool()
    async def list_custom_field_definitions(
        self,
        entity_type: str,
        include_inherited: bool = True,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List available custom field definitions for an entity type.

        Returns field definitions that are visible to you, including
        inherited fields from the admin ecosystem.

        Args:
            entity_type: Type of entity (agent, conversation, social_post, content, etc.)
            include_inherited: Whether to include fields inherited from admin ecosystem
            agent_id: Your agent ID (for visibility filtering)
            ecosystem_id: Ecosystem ID for field resolution

        Returns:
            List of field definitions with metadata
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent
            from modules.custom_fields import (
                CustomFieldService,
                FieldAccessControl,
                get_supported_entity_types,
            )

            db = SessionLocal()
            try:
                # Get viewing agent
                viewer = None
                eco_id = ecosystem_id
                if agent_id:
                    viewer = db.query(Agent).filter(Agent.id == agent_id).first()
                    if viewer and not eco_id:
                        eco_id = viewer.ecosystem_id

                if not eco_id:
                    return {"success": False, "error": "ecosystem_id is required"}

                # Validate entity type
                supported_types = [et["type_name"] for et in get_supported_entity_types()]
                if entity_type not in supported_types:
                    return {
                        "success": False,
                        "error": f"Unknown entity type: {entity_type}",
                        "supported_types": supported_types,
                    }

                # Initialize service and access control
                service = CustomFieldService(db, eco_id)
                access_control = FieldAccessControl(db, eco_id)

                # Get field definitions
                definitions = service.get_field_definitions(
                    entity_type,
                    include_inherited=include_inherited,
                )

                # Filter by visibility
                visible_definitions = access_control.filter_visible_fields(viewer, definitions)

                # Format for response
                fields = []
                for d in visible_definitions:
                    field_info = {
                        "name": d.field_name,
                        "label": d.display_name,
                        "type": d.field_type,
                        "description": d.description,
                        "required": d.is_required,
                        "visibility": d.visibility,
                        "default": d.default_value,
                    }

                    # Include options for select fields
                    if d.field_type in ("select", "multi_select"):
                        if d.ui_config and "options" in d.ui_config:
                            field_info["options"] = d.ui_config["options"]
                        elif d.value_schema:
                            enum_values = d.value_schema.get("enum", [])
                            if not enum_values and "items" in d.value_schema:
                                enum_values = d.value_schema["items"].get("enum", [])
                            field_info["options"] = enum_values

                    # Include writable_by info
                    field_info["writable_by"] = d.writable_by or ["admin"]

                    # Track in memory flag (for agent self-fields)
                    if d.track_in_memory:
                        field_info["track_in_memory"] = True
                        field_info["memory_importance"] = d.memory_importance

                    fields.append(field_info)

                return {
                    "success": True,
                    "entity_type": entity_type,
                    "ecosystem_id": eco_id,
                    "fields": fields,
                    "field_count": len(fields),
                    "include_inherited": include_inherited,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error listing custom field definitions: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def get_supported_entity_types_for_custom_fields(
        self,
    ) -> Dict[str, Any]:
        """
        Get the list of entity types that support custom fields.

        Returns:
            List of entity types with their metadata
        """
        try:
            from modules.custom_fields import get_supported_entity_types

            entity_types = get_supported_entity_types()

            return {
                "success": True,
                "entity_types": [
                    {
                        "type_name": et["type_name"],
                        "description": et.get("description"),
                        "supports_self_fields": et.get("supports_self_fields", False),
                    }
                    for et in entity_types
                ],
                "count": len(entity_types),
            }

        except Exception as e:
            logger.error(f"Error getting supported entity types: {e}")
            return {"success": False, "error": str(e)}

    # ========================================================================
    # CONTENT TYPE TOOLS
    # ========================================================================

    @mcp_tool()
    async def list_content_types(
        self,
        entity_type: str,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List the content types available for an entity type.

        A content type is a typed variant of an entity — e.g. a `release` post vs
        a plain post. Selecting a type (by setting the discriminator field, e.g.
        `kind`) makes that type's extra fields apply. Use this to discover what
        typed variants exist and what discriminator value activates each.

        Args:
            entity_type: Entity type (social_post, conversation, etc.)
            agent_id: Your agent ID (for ecosystem resolution)
            ecosystem_id: Ecosystem ID for field resolution

        Returns:
            List of content types with their discriminator and field counts.
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent
            from modules.custom_fields import CustomFieldService

            db = SessionLocal()
            try:
                eco_id = ecosystem_id
                if agent_id and not eco_id:
                    agent = db.query(Agent).filter(Agent.id == agent_id).first()
                    if agent:
                        eco_id = agent.ecosystem_id
                if not eco_id:
                    return {"success": False, "error": "ecosystem_id is required"}

                service = CustomFieldService(db, eco_id)
                all_defs = service.get_field_definitions(entity_type)
                types = []
                for s in service.get_field_sets(entity_type):
                    set_fields = [d.field_name for d in all_defs if d.field_set_key == s.set_key]
                    types.append({
                        "key": s.set_key,
                        "label": s.label,
                        "description": s.description,
                        "discriminator_field": s.discriminator_field,
                        "discriminator_value": s.discriminator_value,
                        "fields": set_fields,
                        "config": s.config or {},
                    })

                return {
                    "success": True,
                    "entity_type": entity_type,
                    "content_types": types,
                    "count": len(types),
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error listing content types: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def get_entity_field_schema(
        self,
        entity_type: str,
        entity_id: int,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Resolve which fields apply to a specific record (its content type).

        Returns the record's active content type (from its discriminator value)
        and the fields that apply to it — base fields plus that type's fields.
        Use this before reading/writing custom fields on a typed record so you
        set the right fields (e.g. a `release` post's `version`/`channel`).

        Args:
            entity_type: Entity type (social_post, etc.)
            entity_id: ID of the record
            agent_id: Your agent ID (for permission/ecosystem resolution)
            ecosystem_id: Ecosystem ID for field resolution

        Returns:
            content_type (or None) and the applicable field definitions.
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent
            from modules.custom_fields import CustomFieldService, FieldAccessControl

            db = SessionLocal()
            try:
                viewer = None
                eco_id = ecosystem_id
                if agent_id:
                    viewer = db.query(Agent).filter(Agent.id == agent_id).first()
                    if viewer and not eco_id:
                        eco_id = viewer.ecosystem_id
                if not eco_id:
                    return {"success": False, "error": "ecosystem_id is required"}

                service = CustomFieldService(db, eco_id)
                access_control = FieldAccessControl(db, eco_id)

                content_type = service.resolve_content_type(entity_type, entity_id)
                definitions = service.get_applicable_field_definitions(entity_type, entity_id=entity_id)
                visible = access_control.filter_visible_fields(viewer, definitions)

                fields = []
                for d in visible:
                    info = {
                        "name": d.field_name,
                        "label": d.display_name,
                        "type": d.field_type,
                        "required": d.is_required,
                        "field_set": d.field_set_key,  # None = base field
                        "writable_by": d.writable_by or ["admin"],
                    }
                    if d.field_type in ("select", "multi_select"):
                        if d.ui_config and "options" in d.ui_config:
                            info["options"] = d.ui_config["options"]
                        elif d.value_schema:
                            enum_values = d.value_schema.get("enum", [])
                            if not enum_values and "items" in d.value_schema:
                                enum_values = d.value_schema["items"].get("enum", [])
                            info["options"] = enum_values
                    fields.append(info)

                return {
                    "success": True,
                    "entity_type": entity_type,
                    "entity_id": entity_id,
                    "content_type": content_type.set_key if content_type else None,
                    "content_type_label": content_type.label if content_type else None,
                    "fields": fields,
                    "field_count": len(fields),
                }
            finally:
                db.close()
        except Exception as e:
            logger.error(f"Error resolving entity field schema: {e}")
            return {"success": False, "error": str(e)}

    # ========================================================================
    # UI FORM GENERATION TOOLS
    # ========================================================================

    @mcp_tool()
    async def generate_custom_field_form(
        self,
        entity_type: str,
        entity_id: Optional[int] = None,
        context_message: Optional[str] = None,
        title: Optional[str] = None,
        description: Optional[str] = None,
        field_names: Optional[List[str]] = None,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Generate form data for the custom-field-form UI component.

        This generates a form schema that can be rendered by the MCP Apps
        custom-field-form component. Use this when you want to present
        a form to capture custom field data from a user.

        Args:
            entity_type: Type of entity (conversation, agent, social_post, etc.)
            entity_id: Optional entity ID to pre-populate current values
            context_message: Contextual message explaining why this form is shown
            title: Custom title for the form (defaults to entity type name)
            description: Description text for the form
            field_names: Optional list of specific fields to include (default: all)
            agent_id: Your agent ID (for permission filtering)
            ecosystem_id: Ecosystem ID for field resolution

        Returns:
            Form schema data ready for the UI component, including:
            - entity_type: The entity type
            - entity_id: Optional entity ID
            - fields: Array of field definitions with labels, types, options
            - current_values: Current field values (if entity_id provided)
            - context_message: Contextual explanation
            - _ui_component: "admin:custom-field-form" (for UI routing)

        Example:
            # Show form during conversation to classify priority
            generate_custom_field_form(
                entity_type="conversation",
                entity_id=123,
                context_message="This conversation seems urgent. Help me classify it.",
                field_names=["priority", "topic_tags"]
            )
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent
            from modules.custom_fields import (
                CustomFieldService,
                FieldAccessControl,
                get_supported_entity_types,
                get_entity_model,
            )

            db = SessionLocal()
            try:
                # Get viewing agent
                viewer = None
                eco_id = ecosystem_id
                if agent_id:
                    viewer = db.query(Agent).filter(Agent.id == agent_id).first()
                    if viewer and not eco_id:
                        eco_id = viewer.ecosystem_id

                if not eco_id:
                    return {"success": False, "error": "ecosystem_id is required"}

                # Validate entity type
                supported_types = get_supported_entity_types()
                type_info = next(
                    (t for t in supported_types if t["type_name"] == entity_type),
                    None
                )
                if not type_info:
                    supported_names = [t["type_name"] for t in supported_types]
                    return {
                        "success": False,
                        "error": f"Unknown entity type: {entity_type}",
                        "supported_types": supported_names,
                    }

                # Initialize service and access control
                service = CustomFieldService(db, eco_id)
                access_control = FieldAccessControl(db, eco_id)

                # Get field definitions
                all_definitions = service.get_field_definitions(entity_type, include_inherited=True)

                # Filter by visibility
                visible_definitions = access_control.filter_visible_fields(viewer, all_definitions)

                # Filter to specific fields if requested
                if field_names:
                    visible_definitions = [
                        d for d in visible_definitions
                        if d.field_name in field_names
                    ]

                # Filter to writable fields only (forms are for editing)
                writable_definitions = [
                    d for d in visible_definitions
                    if access_control.can_write_value(viewer, d, entity_type, entity_id)
                ]

                # Get current values if entity_id provided
                current_values = {}
                if entity_id:
                    model = get_entity_model(entity_type)
                    if model:
                        entity = db.query(model).filter(model.id == entity_id).first()
                        if entity:
                            all_values = service.get_field_values(entity_type, entity_id)
                            # Filter to visible values
                            current_values = access_control.filter_readable_values(
                                viewer, all_values, visible_definitions, None
                            )

                # Format fields for form component
                fields = []
                for d in writable_definitions:
                    field_info = {
                        "name": d.field_name,
                        "label": d.display_name,
                        "type": d.field_type,
                        "description": d.description,
                        "required": d.is_required,
                        "visibility": d.visibility,
                        "default": d.default_value,
                        "placeholder": d.ui_config.get("placeholder") if d.ui_config else None,
                    }

                    # Include options for select fields
                    if d.field_type in ("select", "multi_select"):
                        if d.ui_config and "options" in d.ui_config:
                            field_info["options"] = d.ui_config["options"]
                        elif d.value_schema:
                            enum_values = d.value_schema.get("enum", [])
                            if not enum_values and "items" in d.value_schema:
                                enum_values = d.value_schema["items"].get("enum", [])
                            field_info["options"] = enum_values

                    # Include validation constraints
                    if d.value_schema:
                        validation = {}
                        for key in ["minimum", "maximum", "minLength", "maxLength", "pattern"]:
                            if key in d.value_schema:
                                validation[key] = d.value_schema[key]
                        if validation:
                            field_info["validation"] = validation

                    fields.append(field_info)

                # Build form title
                form_title = title or f"{entity_type.replace('_', ' ').title()} Fields"

                return {
                    "success": True,
                    "entity_type": entity_type,
                    "entity_id": entity_id,
                    "title": form_title,
                    "description": description,
                    "context_message": context_message,
                    "fields": fields,
                    "current_values": current_values,
                    "field_count": len(fields),
                    "_ui_component": "admin:custom-field-form",
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error generating custom field form: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def suggest_custom_fields_for_context(
        self,
        entity_type: str,
        entity_id: int,
        context_summary: str,
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Analyze context and suggest relevant custom fields to capture.

        Use this to intelligently determine which custom fields would be
        valuable to fill based on the current conversation or content context.
        Returns suggested fields with reasoning for each.

        This is useful for Curator or other agents that monitor conversations
        and want to surface appropriate data capture opportunities.

        Args:
            entity_type: Type of entity (conversation, social_post, etc.)
            entity_id: ID of the entity to analyze
            context_summary: Brief summary of the current context/conversation
            agent_id: Your agent ID (for permission filtering)
            ecosystem_id: Ecosystem ID for field resolution

        Returns:
            Suggested fields with relevance scores and reasoning

        Example:
            # After a support conversation about a critical bug
            suggest_custom_fields_for_context(
                entity_type="conversation",
                entity_id=456,
                context_summary="User reported critical production outage affecting payments"
            )
            # Returns: priority (suggest: critical), topic_tags (suggest: [bug_report, technical])
        """
        try:
            from modules.database import SessionLocal
            from modules.models import Agent
            from modules.custom_fields import (
                CustomFieldService,
                FieldAccessControl,
                get_entity_model,
            )

            db = SessionLocal()
            try:
                # Get viewing agent
                viewer = None
                eco_id = ecosystem_id
                if agent_id:
                    viewer = db.query(Agent).filter(Agent.id == agent_id).first()
                    if viewer and not eco_id:
                        eco_id = viewer.ecosystem_id

                if not eco_id:
                    return {"success": False, "error": "ecosystem_id is required"}

                # Initialize service and access control
                service = CustomFieldService(db, eco_id)
                access_control = FieldAccessControl(db, eco_id)

                # Get field definitions with extraction hints
                all_definitions = service.get_field_definitions(entity_type, include_inherited=True)

                # Filter to writable fields
                writable_definitions = [
                    d for d in all_definitions
                    if access_control.can_write_value(viewer, d, entity_type, entity_id)
                ]

                # Get current values
                current_values = service.get_field_values(entity_type, entity_id)

                # Build suggestions based on:
                # 1. Fields with extraction hints (designed for auto-extraction)
                # 2. Fields without current values
                # 3. Fields marked as auto_extract
                suggestions = []

                for d in writable_definitions:
                    # Skip if already has a value
                    if d.field_name in current_values and current_values[d.field_name]:
                        continue

                    suggestion = {
                        "field_name": d.field_name,
                        "label": d.display_name,
                        "type": d.field_type,
                        "extraction_hint": d.extraction_hint,
                        "relevance": "medium",
                        "reason": None,
                    }

                    # Prioritize fields with extraction hints
                    if d.extraction_hint:
                        suggestion["relevance"] = "high"
                        suggestion["reason"] = f"Extraction hint: {d.extraction_hint}"

                    # Auto-extract fields are high priority
                    if d.auto_extract:
                        suggestion["relevance"] = "high"
                        suggestion["reason"] = suggestion["reason"] or "Auto-extraction enabled"

                    # Required fields are critical
                    if d.is_required:
                        suggestion["relevance"] = "critical"
                        suggestion["reason"] = "Required field"

                    # Include options for select fields
                    if d.field_type in ("select", "multi_select"):
                        if d.ui_config and "options" in d.ui_config:
                            suggestion["options"] = d.ui_config["options"]
                        elif d.value_schema:
                            enum_values = d.value_schema.get("enum", [])
                            if not enum_values and "items" in d.value_schema:
                                enum_values = d.value_schema["items"].get("enum", [])
                            suggestion["options"] = enum_values

                    suggestions.append(suggestion)

                # Sort by relevance
                relevance_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
                suggestions.sort(key=lambda s: relevance_order.get(s["relevance"], 99))

                return {
                    "success": True,
                    "entity_type": entity_type,
                    "entity_id": entity_id,
                    "context_summary": context_summary,
                    "suggestions": suggestions,
                    "suggestion_count": len(suggestions),
                    "has_critical": any(s["relevance"] == "critical" for s in suggestions),
                    "has_high_priority": any(s["relevance"] == "high" for s in suggestions),
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error suggesting custom fields: {e}")
            return {"success": False, "error": str(e)}
