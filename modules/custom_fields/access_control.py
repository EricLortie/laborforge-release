# modules/custom_fields/access_control.py
"""
Field Access Control

Evaluates visibility and write permissions for custom fields based on:
- Field-level visibility (who sees the field exists)
- Value-level visibility (who can read values)
- Write permissions (who can modify values)
"""

import logging
from typing import Dict, Any, List, Optional, Union, TYPE_CHECKING

from sqlalchemy.orm import Session

from modules.models import (
    CustomFieldDefinition,
    Ecosystem,
    User,
    Agent,
    UserEcosystemMembership,
)
from modules.custom_fields.entity_registry import (
    get_entity_config,
    get_entity_model,
    get_owner_field,
    supports_self_fields,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import DeclarativeMeta

logger = logging.getLogger(__name__)


class FieldAccessControl:
    """
    Evaluates field access based on viewer/actor context.

    Visibility levels:
    - public: Anyone (including anonymous)
    - authenticated: Any authenticated user
    - ecosystem: Ecosystem members
    - team: Team members (if teams enabled)
    - admin: Ecosystem admins only
    - private: Owner only (for agent self-fields)
    - system: Internal use only (never shown)

    Write permissions:
    - owner: Entity owner
    - admin: Ecosystem admins
    - agent: Any agent in ecosystem
    - self: The agent itself (for agent self-fields)
    - system: System/automated processes
    - role:{name}: Users with specific role
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._membership_cache: Dict[int, bool] = {}
        self._admin_cache: Dict[int, bool] = {}
        self._role_cache: Dict[str, bool] = {}

    def clear_cache(self) -> None:
        """Clear permission caches."""
        self._membership_cache.clear()
        self._admin_cache.clear()
        self._role_cache.clear()

    # =========================================================================
    # Field Visibility
    # =========================================================================

    def can_view_field(
        self,
        viewer: Optional[Union[User, Agent]],
        field_def: CustomFieldDefinition,
        entity_owner: Optional[Union[User, Agent]] = None,
    ) -> bool:
        """
        Check if viewer can see this field exists.

        Args:
            viewer: User or Agent viewing (None = anonymous)
            field_def: Field definition
            entity_owner: Owner of the entity (for private fields)

        Returns:
            True if field is visible to viewer
        """
        visibility = field_def.visibility

        if visibility == "public":
            return True

        if visibility == "authenticated":
            return viewer is not None

        if visibility == "ecosystem":
            return self._is_ecosystem_member(viewer)

        if visibility == "team":
            # TODO: Implement team-based visibility when teams are fully integrated
            return self._is_ecosystem_member(viewer)

        if visibility == "admin":
            return self._is_ecosystem_admin(viewer)

        if visibility == "private":
            return self._is_owner(viewer, entity_owner)

        if visibility == "system":
            return False  # Never shown in UI

        # Unknown visibility level, default to deny
        logger.warning(f"Unknown visibility level: {visibility}")
        return False

    def can_read_value(
        self,
        viewer: Optional[Union[User, Agent]],
        field_def: CustomFieldDefinition,
        entity_owner: Optional[Union[User, Agent]] = None,
    ) -> bool:
        """
        Check if viewer can read the field value.

        Uses value_visibility if set, otherwise falls back to field visibility.

        Args:
            viewer: User or Agent viewing (None = anonymous)
            field_def: Field definition
            entity_owner: Owner of the entity

        Returns:
            True if value is readable by viewer
        """
        # Must be able to view field first
        if not self.can_view_field(viewer, field_def, entity_owner):
            return False

        # Check value-specific visibility
        value_visibility = field_def.value_visibility or field_def.visibility
        return self._check_visibility(viewer, value_visibility, entity_owner)

    def _check_visibility(
        self,
        viewer: Optional[Union[User, Agent]],
        visibility: str,
        entity_owner: Optional[Union[User, Agent]] = None,
    ) -> bool:
        """Check visibility level."""
        if visibility == "public":
            return True

        if visibility == "authenticated":
            return viewer is not None

        if visibility == "ecosystem":
            return self._is_ecosystem_member(viewer)

        if visibility == "team":
            return self._is_ecosystem_member(viewer)

        if visibility == "admin":
            return self._is_ecosystem_admin(viewer)

        if visibility == "private":
            return self._is_owner(viewer, entity_owner)

        if visibility == "system":
            return False

        return False

    # =========================================================================
    # Write Permissions
    # =========================================================================

    def can_write_value(
        self,
        actor: Union[User, Agent],
        field_def: CustomFieldDefinition,
        entity_type: str,
        entity_id: int,
        is_self_modification: bool = False,
    ) -> bool:
        """
        Check if actor can modify the field value.

        Args:
            actor: User or Agent making the change
            field_def: Field definition
            entity_type: Type of entity
            entity_id: ID of entity
            is_self_modification: True if agent is modifying its own field

        Returns:
            True if actor can write
        """
        writable_by = field_def.writable_by or ["admin"]

        for permission in writable_by:
            if permission == "owner":
                if self._is_entity_owner(actor, entity_type, entity_id):
                    return True

            elif permission == "admin":
                if self._is_ecosystem_admin(actor):
                    return True

            elif permission == "agent":
                if isinstance(actor, Agent):
                    return True

            elif permission == "self":
                # Agent modifying its own fields
                if is_self_modification and isinstance(actor, Agent):
                    if supports_self_fields(entity_type):
                        return True

            elif permission == "system":
                # System permission is checked separately with system context
                continue

            elif permission.startswith("role:"):
                role_name = permission.split(":", 1)[1]
                if self._has_role(actor, role_name):
                    return True

        return False

    def can_write_system(self, field_def: CustomFieldDefinition) -> bool:
        """
        Check if field allows system/automated writes.

        Used for LLM extraction and automated processes.
        """
        writable_by = field_def.writable_by or ["admin"]
        return "system" in writable_by or "agent" in writable_by

    # =========================================================================
    # Filtering
    # =========================================================================

    def filter_visible_fields(
        self,
        viewer: Optional[Union[User, Agent]],
        definitions: List[CustomFieldDefinition],
        entity_owner: Optional[Union[User, Agent]] = None,
    ) -> List[CustomFieldDefinition]:
        """
        Filter definitions to only those visible to viewer.

        Args:
            viewer: User or Agent viewing
            definitions: List of field definitions
            entity_owner: Owner of the entity

        Returns:
            Filtered list of visible definitions
        """
        return [
            d for d in definitions
            if self.can_view_field(viewer, d, entity_owner)
        ]

    def filter_readable_values(
        self,
        viewer: Optional[Union[User, Agent]],
        field_values: Dict[str, Any],
        definitions: List[CustomFieldDefinition],
        entity_owner: Optional[Union[User, Agent]] = None,
    ) -> Dict[str, Any]:
        """
        Filter field values to only those readable by viewer.

        Args:
            viewer: User or Agent viewing
            field_values: Dict of field_name -> value
            definitions: List of field definitions
            entity_owner: Owner of the entity

        Returns:
            Filtered dict of readable values
        """
        result = {}
        definitions_by_name = {d.field_name: d for d in definitions}

        for field_name, value in field_values.items():
            definition = definitions_by_name.get(field_name)
            if not definition:
                continue

            if self.can_read_value(viewer, definition, entity_owner):
                result[field_name] = value

        return result

    def filter_writable_fields(
        self,
        actor: Union[User, Agent],
        definitions: List[CustomFieldDefinition],
        entity_type: str,
        entity_id: int,
        is_self_modification: bool = False,
    ) -> List[CustomFieldDefinition]:
        """
        Filter definitions to only those writable by actor.

        Args:
            actor: User or Agent making changes
            definitions: List of field definitions
            entity_type: Type of entity
            entity_id: ID of entity
            is_self_modification: True if agent modifying itself

        Returns:
            Filtered list of writable definitions
        """
        return [
            d for d in definitions
            if self.can_write_value(actor, d, entity_type, entity_id, is_self_modification)
        ]

    # =========================================================================
    # Private Helpers
    # =========================================================================

    def _is_ecosystem_member(self, actor: Optional[Union[User, Agent]]) -> bool:
        """Check if actor is a member of the current ecosystem."""
        if actor is None:
            return False

        if isinstance(actor, Agent):
            return actor.ecosystem_id == self.ecosystem_id

        if isinstance(actor, User):
            # Check cache
            if actor.id in self._membership_cache:
                return self._membership_cache[actor.id]

            # Superusers are members of all ecosystems
            if actor.is_superuser:
                self._membership_cache[actor.id] = True
                return True

            # Check membership
            membership = self.db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.user_id == actor.id,
                UserEcosystemMembership.ecosystem_id == self.ecosystem_id,
            ).first()

            is_member = membership is not None
            self._membership_cache[actor.id] = is_member
            return is_member

        return False

    def _is_ecosystem_admin(self, actor: Optional[Union[User, Agent]]) -> bool:
        """Check if actor is an admin of the current ecosystem."""
        if actor is None:
            return False

        if isinstance(actor, Agent):
            # System agents from admin ecosystem have elevated privileges
            return actor.is_platform_agent and actor.ecosystem_id == 1

        if isinstance(actor, User):
            # Check cache
            if actor.id in self._admin_cache:
                return self._admin_cache[actor.id]

            # Superusers are admins everywhere
            if actor.is_superuser:
                self._admin_cache[actor.id] = True
                return True

            # Check membership role
            membership = self.db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.user_id == actor.id,
                UserEcosystemMembership.ecosystem_id == self.ecosystem_id,
            ).first()

            # Check if membership has admin role
            is_admin = False
            if membership and membership.role:
                # Assuming role has an is_admin or similar attribute
                is_admin = getattr(membership.role, "is_admin", False)

            self._admin_cache[actor.id] = is_admin
            return is_admin

        return False

    def _is_owner(
        self,
        viewer: Optional[Union[User, Agent]],
        entity_owner: Optional[Union[User, Agent]],
    ) -> bool:
        """Check if viewer is the entity owner."""
        if viewer is None or entity_owner is None:
            return False

        # Same type and same ID
        if type(viewer) == type(entity_owner):
            return viewer.id == entity_owner.id

        return False

    def _is_entity_owner(
        self,
        actor: Union[User, Agent],
        entity_type: str,
        entity_id: int,
    ) -> bool:
        """Check if actor owns the entity."""
        owner_field = get_owner_field(entity_type)
        if not owner_field:
            return False

        model = get_entity_model(entity_type)
        if not model:
            return False

        try:
            entity = self.db.query(model).filter(model.id == entity_id).first()
            if not entity:
                return False

            owner_id = getattr(entity, owner_field, None)
            if owner_id is None:
                return False

            # Check if owner field matches actor
            if isinstance(actor, User) and owner_field.endswith("user_id"):
                return owner_id == actor.id
            if isinstance(actor, Agent) and owner_field.endswith("agent_id"):
                return owner_id == actor.id

            # For user_profile, owner_field is "id" (user owns themselves)
            if entity_type == "user_profile" and isinstance(actor, User):
                return entity.id == actor.id

        except Exception as e:
            logger.warning(f"Error checking entity ownership: {e}")

        return False

    def _has_role(self, actor: Union[User, Agent], role_name: str) -> bool:
        """Check if user has a specific role in the ecosystem."""
        if not isinstance(actor, User):
            return False

        cache_key = f"{actor.id}:{role_name}"
        if cache_key in self._role_cache:
            return self._role_cache[cache_key]

        membership = self.db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == actor.id,
            UserEcosystemMembership.ecosystem_id == self.ecosystem_id,
        ).first()

        has_role = False
        if membership and membership.role:
            has_role = membership.role.slug == role_name

        self._role_cache[cache_key] = has_role
        return has_role
