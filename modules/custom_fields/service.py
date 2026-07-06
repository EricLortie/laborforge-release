# modules/custom_fields/service.py
"""
Custom Field Service

Provides CRUD operations for custom field definitions and values with:
- Cascading inheritance (ecosystem → admin → platform)
- JSON Schema validation
- Audit logging
- LLM extraction hints
- Rate limiting (Redis-based)
"""

import logging
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple, Union, TYPE_CHECKING

import jsonschema
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_

# Default rate limits (can be overridden per-field in ui_config)
DEFAULT_RATE_LIMITS = {
    "writes_per_minute": 10,      # Max writes per entity/field per minute
    "writes_per_hour": 100,       # Max writes per entity/field per hour
    "cooldown_seconds": 1,        # Minimum seconds between writes
}

# Default storage limits (can be overridden via ecosystem settings)
DEFAULT_STORAGE_LIMITS = {
    "max_definitions_per_entity_type": 50,   # Max field definitions per entity type per ecosystem
    "max_total_definitions_per_ecosystem": 200,  # Max total definitions across all entity types
    "max_values_per_entity": 100,            # Max field values stored per entity instance
    "max_value_size_bytes": 65536,           # Max size of a single value (64KB)
}

from modules.models import (
    CustomFieldDefinition,
    CustomFieldSet,
    CustomFieldValue,
    CustomFieldAuditLog,
    Ecosystem,
    User,
    Agent,
)
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.custom_fields.entity_registry import (
    get_entity_config,
    get_entity_model,
    get_metadata_column,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import DeclarativeMeta

logger = logging.getLogger(__name__)


class CustomFieldService:
    """
    Manages custom field definitions and values.

    Uses cascading config pattern for inheritance:
    1. Platform-wide fields (ecosystem_id = NULL)
    2. Admin ecosystem fields (ecosystem_id = 1)
    3. Current ecosystem fields (ecosystem_id = N)

    Later definitions override earlier ones by field_name.
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._definition_cache: Dict[str, List[CustomFieldDefinition]] = {}

    def clear_cache(self) -> None:
        """Clear the definition cache."""
        self._definition_cache.clear()

    # =========================================================================
    # Field Definition Operations
    # =========================================================================

    def get_field_definitions(
        self,
        entity_type: str,
        include_platform: bool = True,
        include_inherited: bool = True,
        active_only: bool = True,
    ) -> List[CustomFieldDefinition]:
        """
        Get all field definitions for an entity type.

        Inheritance order (later overrides earlier):
        1. Platform-wide fields (ecosystem_id = NULL)
        2. Admin ecosystem fields (if inherit enabled)
        3. Current ecosystem fields

        Args:
            entity_type: Type of entity (conversation, agent, etc.)
            include_platform: Include platform-wide fields
            include_inherited: Include admin ecosystem fields
            active_only: Only return active definitions

        Returns:
            List of CustomFieldDefinition objects, sorted by sort_order
        """
        cache_key = f"{entity_type}:{include_platform}:{include_inherited}:{active_only}"
        if cache_key in self._definition_cache:
            return self._definition_cache[cache_key]

        definitions = []

        # Build query conditions
        base_conditions = [CustomFieldDefinition.entity_type == entity_type]
        if active_only:
            base_conditions.append(CustomFieldDefinition.is_active == True)  # noqa: E712

        # Platform-wide fields (ecosystem_id = NULL)
        if include_platform:
            platform_query = self.db.query(CustomFieldDefinition).filter(
                and_(
                    *base_conditions,
                    CustomFieldDefinition.ecosystem_id.is_(None),
                )
            ).order_by(CustomFieldDefinition.sort_order)
            definitions.extend(platform_query.all())

        # Admin ecosystem fields (inherited)
        if include_inherited and self.ecosystem_id != ADMIN_ECOSYSTEM_ID:
            admin_query = self.db.query(CustomFieldDefinition).filter(
                and_(
                    *base_conditions,
                    CustomFieldDefinition.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                )
            ).order_by(CustomFieldDefinition.sort_order)
            definitions.extend(admin_query.all())

        # Current ecosystem fields
        if self.ecosystem_id:
            ecosystem_query = self.db.query(CustomFieldDefinition).filter(
                and_(
                    *base_conditions,
                    CustomFieldDefinition.ecosystem_id == self.ecosystem_id,
                )
            ).order_by(CustomFieldDefinition.sort_order)
            definitions.extend(ecosystem_query.all())

        # Merge: later definitions override earlier by field_name
        field_map: Dict[str, CustomFieldDefinition] = {}
        for field in definitions:
            field_map[field.field_name] = field

        result = sorted(field_map.values(), key=lambda d: (d.sort_order, d.field_name))
        self._definition_cache[cache_key] = result
        return result

    def get_field_definition(
        self,
        entity_type: str,
        field_name: str,
    ) -> Optional[CustomFieldDefinition]:
        """
        Get a specific field definition by name.

        Uses cascading lookup:
        1. Current ecosystem
        2. Admin ecosystem (if different)
        3. Platform-wide

        Returns:
            CustomFieldDefinition or None if not found
        """
        # Try current ecosystem first
        if self.ecosystem_id:
            field = self.db.query(CustomFieldDefinition).filter(
                and_(
                    CustomFieldDefinition.entity_type == entity_type,
                    CustomFieldDefinition.field_name == field_name,
                    CustomFieldDefinition.ecosystem_id == self.ecosystem_id,
                    CustomFieldDefinition.is_active == True,  # noqa: E712
                )
            ).first()
            if field:
                return field

        # Try admin ecosystem
        if self.ecosystem_id != ADMIN_ECOSYSTEM_ID:
            field = self.db.query(CustomFieldDefinition).filter(
                and_(
                    CustomFieldDefinition.entity_type == entity_type,
                    CustomFieldDefinition.field_name == field_name,
                    CustomFieldDefinition.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                    CustomFieldDefinition.is_active == True,  # noqa: E712
                )
            ).first()
            if field:
                return field

        # Try platform-wide
        field = self.db.query(CustomFieldDefinition).filter(
            and_(
                CustomFieldDefinition.entity_type == entity_type,
                CustomFieldDefinition.field_name == field_name,
                CustomFieldDefinition.ecosystem_id.is_(None),
                CustomFieldDefinition.is_active == True,  # noqa: E712
            )
        ).first()

        return field

    def create_field_definition(
        self,
        entity_type: str,
        field_name: str,
        display_name: str,
        field_type: str,
        created_by_user_id: Optional[int] = None,
        skip_limit_check: bool = False,
        **kwargs,
    ) -> Tuple[Optional[CustomFieldDefinition], Optional[str]]:
        """
        Create a new field definition.

        Args:
            entity_type: Type of entity
            field_name: Unique field name (snake_case)
            display_name: Human-readable label
            field_type: Field type (text, number, select, etc.)
            created_by_user_id: User who created the field
            skip_limit_check: Skip storage limit check (for seeding)
            **kwargs: Additional field attributes

        Returns:
            Tuple of (CustomFieldDefinition, error_message)
        """
        # Check storage limits
        if not skip_limit_check:
            allowed, error = self._check_definition_limits(entity_type)
            if not allowed:
                return None, error

        definition = CustomFieldDefinition(
            ecosystem_id=kwargs.pop("ecosystem_id", self.ecosystem_id),
            entity_type=entity_type,
            field_name=field_name,
            display_name=display_name,
            field_type=field_type,
            created_by_user_id=created_by_user_id,
            **kwargs,
        )
        self.db.add(definition)
        self.db.flush()

        self.clear_cache()
        logger.info(f"Created custom field definition: {entity_type}.{field_name}")
        return definition, None

    # =========================================================================
    # Content Type (Field Set) Operations
    # =========================================================================

    def get_field_sets(
        self,
        entity_type: str,
        active_only: bool = True,
    ) -> List[CustomFieldSet]:
        """
        Get the content types (field sets) available for an entity type.

        Cascades exactly like field definitions: platform (ecosystem_id NULL) →
        admin (inherited) → current ecosystem, later overriding earlier by
        ``set_key``.
        """
        base = [CustomFieldSet.entity_type == entity_type]
        if active_only:
            base.append(CustomFieldSet.is_active == True)  # noqa: E712

        collected: List[CustomFieldSet] = []
        collected.extend(
            self.db.query(CustomFieldSet)
            .filter(and_(*base, CustomFieldSet.ecosystem_id.is_(None)))
            .all()
        )
        if self.ecosystem_id != ADMIN_ECOSYSTEM_ID:
            collected.extend(
                self.db.query(CustomFieldSet)
                .filter(and_(*base, CustomFieldSet.ecosystem_id == ADMIN_ECOSYSTEM_ID))
                .all()
            )
        if self.ecosystem_id:
            collected.extend(
                self.db.query(CustomFieldSet)
                .filter(and_(*base, CustomFieldSet.ecosystem_id == self.ecosystem_id))
                .all()
            )

        merged: Dict[str, CustomFieldSet] = {}
        for s in collected:
            merged[s.set_key] = s
        return sorted(merged.values(), key=lambda s: (s.sort_order or 0, s.set_key))

    def get_field_set(self, entity_type: str, set_key: str) -> Optional[CustomFieldSet]:
        """Get a single content type by key (cascade-resolved)."""
        for s in self.get_field_sets(entity_type):
            if s.set_key == set_key:
                return s
        return None

    def resolve_content_type(
        self,
        entity_type: str,
        entity_id: int,
    ) -> Optional[CustomFieldSet]:
        """
        Resolve a record's active content type.

        The active type is the set whose ``discriminator_value`` equals the
        record's value for that set's ``discriminator_field`` (an ordinary base
        custom field, e.g. ``kind``). Returns None when no set matches — the
        record is then an untyped entity with only its base fields.
        """
        sets = self.get_field_sets(entity_type)
        if not sets:
            return None

        # Read each distinct discriminator field once.
        disc_values: Dict[str, Any] = {}
        for field_name in {s.discriminator_field for s in sets}:
            disc_values[field_name] = self.get_field_value(entity_type, entity_id, field_name)

        for s in sets:
            if disc_values.get(s.discriminator_field) == s.discriminator_value:
                return s
        return None

    def get_applicable_field_definitions(
        self,
        entity_type: str,
        entity_id: Optional[int] = None,
        set_key: Optional[str] = None,
    ) -> List[CustomFieldDefinition]:
        """
        Get the field definitions that apply to a specific record or type.

        Always includes base fields (``field_set_key IS NULL``). Adds the fields
        of exactly one content type, chosen by:
          - ``set_key`` if given (explicit type, e.g. for a create form), else
          - the record's resolved type if ``entity_id`` is given, else
          - nothing (base fields only).

        This is what the UI/agent should use to know "which fields does THIS post
        have?" — as opposed to get_field_definitions(), which returns every
        definition across all types for admin/config purposes.
        """
        active_key = set_key
        if active_key is None and entity_id is not None:
            resolved = self.resolve_content_type(entity_type, entity_id)
            active_key = resolved.set_key if resolved else None

        return [
            d for d in self.get_field_definitions(entity_type)
            if not d.field_set_key or d.field_set_key == active_key
        ]

    # =========================================================================
    # Storage Limits
    # =========================================================================

    def _get_storage_limits(self) -> Dict[str, int]:
        """
        Get storage limits for this ecosystem.

        Checks ecosystem settings for overrides, falls back to defaults.
        """
        limits = DEFAULT_STORAGE_LIMITS.copy()

        try:
            # Check for ecosystem-specific overrides
            ecosystem = self.db.query(Ecosystem).filter(
                Ecosystem.id == self.ecosystem_id
            ).first()

            if ecosystem and ecosystem.settings:
                custom_limits = ecosystem.settings.get("custom_fields", {}).get("limits", {})
                limits.update(custom_limits)
        except Exception as e:
            logger.warning(f"Failed to load ecosystem storage limits: {e}")

        return limits

    def _check_definition_limits(
        self,
        entity_type: str,
    ) -> Tuple[bool, Optional[str]]:
        """
        Check if adding a new field definition is within limits.

        Returns:
            Tuple of (allowed, error_message)
        """
        limits = self._get_storage_limits()

        # Count definitions for this entity type in this ecosystem
        entity_count = self.db.query(CustomFieldDefinition).filter(
            and_(
                CustomFieldDefinition.ecosystem_id == self.ecosystem_id,
                CustomFieldDefinition.entity_type == entity_type,
                CustomFieldDefinition.is_active == True,  # noqa: E712
            )
        ).count()

        max_per_entity = limits.get("max_definitions_per_entity_type", 50)
        if entity_count >= max_per_entity:
            return False, f"Limit exceeded: max {max_per_entity} field definitions per entity type"

        # Count total definitions for this ecosystem
        total_count = self.db.query(CustomFieldDefinition).filter(
            and_(
                CustomFieldDefinition.ecosystem_id == self.ecosystem_id,
                CustomFieldDefinition.is_active == True,  # noqa: E712
            )
        ).count()

        max_total = limits.get("max_total_definitions_per_ecosystem", 200)
        if total_count >= max_total:
            return False, f"Limit exceeded: max {max_total} total field definitions per ecosystem"

        return True, None

    def _check_value_limits(
        self,
        entity_type: str,
        entity_id: int,
        value: Any,
        definition_id: Optional[int] = None,
    ) -> Tuple[bool, Optional[str]]:
        """
        Check if adding/updating a field value is within limits.

        Args:
            entity_type: Entity type
            entity_id: Entity ID
            value: Value to set
            definition_id: If provided, checks if this is an update (exempt from count limit)

        Returns:
            Tuple of (allowed, error_message)
        """
        import json

        limits = self._get_storage_limits()

        # Check value size
        max_size = limits.get("max_value_size_bytes", 65536)
        try:
            value_json = json.dumps(value)
            if len(value_json.encode('utf-8')) > max_size:
                return False, f"Value too large: max {max_size // 1024}KB"
        except (TypeError, ValueError):
            pass  # Can't serialize, let validation handle it

        # Check max values per entity (only for new values, not updates)
        if definition_id:
            # Check if this is an update (existing value for this definition)
            existing_for_field = self.db.query(CustomFieldValue).filter(
                and_(
                    CustomFieldValue.definition_id == definition_id,
                    CustomFieldValue.entity_type == entity_type,
                    CustomFieldValue.entity_id == entity_id,
                    CustomFieldValue.archived_at.is_(None),
                )
            ).first()

            if existing_for_field:
                # This is an update, allow it
                return True, None

        # Count current values for this entity
        current_count = self.db.query(CustomFieldValue).filter(
            and_(
                CustomFieldValue.entity_type == entity_type,
                CustomFieldValue.entity_id == entity_id,
                CustomFieldValue.archived_at.is_(None),
            )
        ).count()

        max_values = limits.get("max_values_per_entity", 100)
        if current_count >= max_values:
            return False, f"Limit exceeded: max {max_values} field values per entity"

        return True, None

    def get_definition_usage(self) -> Dict[str, Any]:
        """
        Get current usage vs limits for field definitions.

        Useful for admin dashboards and API responses.
        """
        limits = self._get_storage_limits()

        # Count by entity type
        from sqlalchemy import func
        entity_counts = self.db.query(
            CustomFieldDefinition.entity_type,
            func.count(CustomFieldDefinition.id)
        ).filter(
            and_(
                CustomFieldDefinition.ecosystem_id == self.ecosystem_id,
                CustomFieldDefinition.is_active == True,  # noqa: E712
            )
        ).group_by(CustomFieldDefinition.entity_type).all()

        total_count = sum(count for _, count in entity_counts)

        return {
            "ecosystem_id": self.ecosystem_id,
            "total_definitions": total_count,
            "max_total": limits.get("max_total_definitions_per_ecosystem", 200),
            "by_entity_type": {
                entity_type: {
                    "count": count,
                    "max": limits.get("max_definitions_per_entity_type", 50),
                }
                for entity_type, count in entity_counts
            },
            "limits": limits,
        }

    # =========================================================================
    # Rate Limiting
    # =========================================================================

    def _check_rate_limit(
        self,
        entity_type: str,
        entity_id: int,
        field_name: str,
        definition: Optional[CustomFieldDefinition] = None,
    ) -> Tuple[bool, Optional[str]]:
        """
        Check if the operation is within rate limits.

        Uses Redis for distributed rate limiting.

        Returns:
            Tuple of (allowed, error_message)
        """
        try:
            from modules.cache_manager import RedisCacheManager
            cache = RedisCacheManager()
            redis_client = cache.redis_client

            if redis_client is None:
                # Redis unavailable, allow operation
                return True, None

            # Get rate limits (from definition or defaults)
            limits = DEFAULT_RATE_LIMITS.copy()
            if definition and definition.ui_config:
                field_limits = definition.ui_config.get("rate_limits", {})
                limits.update(field_limits)

            # Build rate limit keys
            base_key = f"cf_rate:{entity_type}:{entity_id}:{field_name}"
            cooldown_key = f"{base_key}:cooldown"
            minute_key = f"{base_key}:minute"
            hour_key = f"{base_key}:hour"

            # Check cooldown
            cooldown_seconds = limits.get("cooldown_seconds", 1)
            if cooldown_seconds > 0:
                if redis_client.exists(cooldown_key):
                    ttl = redis_client.ttl(cooldown_key)
                    return False, f"Rate limited. Try again in {ttl} seconds."

            # Check per-minute limit
            writes_per_minute = limits.get("writes_per_minute", 10)
            minute_count = redis_client.get(minute_key)
            if minute_count and int(minute_count) >= writes_per_minute:
                return False, f"Rate limit exceeded: {writes_per_minute} writes/minute"

            # Check per-hour limit
            writes_per_hour = limits.get("writes_per_hour", 100)
            hour_count = redis_client.get(hour_key)
            if hour_count and int(hour_count) >= writes_per_hour:
                return False, f"Rate limit exceeded: {writes_per_hour} writes/hour"

            return True, None

        except Exception as e:
            logger.warning(f"Rate limit check failed, allowing operation: {e}")
            return True, None

    def _record_rate_limit(
        self,
        entity_type: str,
        entity_id: int,
        field_name: str,
        definition: Optional[CustomFieldDefinition] = None,
    ) -> None:
        """
        Record a successful write for rate limiting.
        """
        try:
            from modules.cache_manager import RedisCacheManager
            cache = RedisCacheManager()
            redis_client = cache.redis_client

            if redis_client is None:
                return

            # Get rate limits
            limits = DEFAULT_RATE_LIMITS.copy()
            if definition and definition.ui_config:
                field_limits = definition.ui_config.get("rate_limits", {})
                limits.update(field_limits)

            base_key = f"cf_rate:{entity_type}:{entity_id}:{field_name}"
            cooldown_key = f"{base_key}:cooldown"
            minute_key = f"{base_key}:minute"
            hour_key = f"{base_key}:hour"

            pipe = redis_client.pipeline()

            # Set cooldown
            cooldown_seconds = limits.get("cooldown_seconds", 1)
            if cooldown_seconds > 0:
                pipe.setex(cooldown_key, cooldown_seconds, "1")

            # Increment minute counter
            pipe.incr(minute_key)
            pipe.expire(minute_key, 60)

            # Increment hour counter
            pipe.incr(hour_key)
            pipe.expire(hour_key, 3600)

            pipe.execute()

        except Exception as e:
            logger.warning(f"Failed to record rate limit: {e}")

    # =========================================================================
    # Field Value Operations
    # =========================================================================

    def get_field_values(
        self,
        entity_type: str,
        entity_id: int,
    ) -> Dict[str, Any]:
        """
        Get all custom field values for an entity.

        Returns values from the CustomFieldValue table.

        Args:
            entity_type: Type of entity
            entity_id: ID of the entity

        Returns:
            Dict mapping field_name to value
        """
        values = self.db.query(CustomFieldValue).filter(
            and_(
                CustomFieldValue.entity_type == entity_type,
                CustomFieldValue.entity_id == entity_id,
                CustomFieldValue.archived_at.is_(None),
            )
        ).all()

        result = {}
        for value in values:
            if value.definition:
                result[value.definition.field_name] = value.value

        return result

    def get_field_value(
        self,
        entity_type: str,
        entity_id: int,
        field_name: str,
    ) -> Optional[Any]:
        """
        Get a specific field value.

        Args:
            entity_type: Type of entity
            entity_id: ID of the entity
            field_name: Name of the field

        Returns:
            Field value or None
        """
        definition = self.get_field_definition(entity_type, field_name)
        if not definition:
            return None

        # Computed field: when ui_config.compute is "plugin:<slug>.<entry_point>",
        # the value is COMPUTED deterministically by a tenant plugin from the
        # entity's other custom-field values — not stored. Zero LLM. See
        # docs/plans/TENANT_PLUGIN_SYSTEM.md §3.
        ui_config = definition.ui_config if isinstance(definition.ui_config, dict) else {}
        compute = ui_config.get("compute")
        if isinstance(compute, str) and compute.startswith("plugin:"):
            return self._compute_field_value(definition, entity_type, entity_id, compute)

        value = self.db.query(CustomFieldValue).filter(
            and_(
                CustomFieldValue.definition_id == definition.id,
                CustomFieldValue.entity_type == entity_type,
                CustomFieldValue.entity_id == entity_id,
                CustomFieldValue.archived_at.is_(None),
            )
        ).first()

        return value.value if value else None

    def _compute_field_value(
        self,
        definition: "CustomFieldDefinition",
        entity_type: str,
        entity_id: int,
        compute: str,
    ) -> Optional[Any]:
        """Compute a field's value via a tenant plugin.

        ``compute`` is ``"plugin:<slug>.<entry_point>"``. The entity's *other*
        custom-field values become the plugin's typed input; the plugin runs
        sandboxed and its output is the field value. Returns None on any failure
        (a computed field must never break a read).
        """
        spec = compute[len("plugin:"):]
        if "." not in spec:
            return None
        plugin_slug, entry_point = spec.split(".", 1)
        try:
            inputs = self.get_field_values(entity_type, entity_id)
            inputs.pop(definition.field_name, None)  # exclude self
            from modules.services.plugin_runtime import PluginRuntime

            eco = getattr(self, "ecosystem_id", None)
            if eco is None:
                eco = getattr(definition, "ecosystem_id", None)
            # The runtime invokes the entry point as ``entry_point(**typed_input)``.
            # A computed field's siblings are arbitrary field names, so they can't
            # be spread as named params — every scoring plugin (the formula family)
            # takes a single ``components`` mapping. Wrap accordingly, matching how
            # skills / workflow nodes / instinct scorers pass ``{"components": ...}``.
            res = PluginRuntime(self.db).invoke(
                plugin_slug, entry_point, {"components": inputs}, ecosystem_id=eco
            )
            if not res.ok:
                return None
            return self._scalar_from_plugin_output(res.output)
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning(
                "computed field %s via %s failed: %s", definition.field_name, compute, exc
            )
            return None

    @staticmethod
    def _scalar_from_plugin_output(output: Any) -> Optional[Any]:
        """Reduce a scoring plugin's output to a single field value.

        Formula plugins return ``{"<name>_score": <n>, "components": {...},
        "interpretation": "..."}``. A computed field wants the scalar, so prefer
        an explicit ``score`` key, then any ``*_score`` key, then ``value``. Fall
        back to the whole output when there is no obvious scalar (a plugin that
        intentionally returns a structured value).
        """
        if isinstance(output, dict):
            if "score" in output:
                return output["score"]
            for key, val in output.items():
                if isinstance(key, str) and key.endswith("_score"):
                    return val
            if "value" in output:
                return output["value"]
        return output

    def set_field_value(
        self,
        entity_type: str,
        entity_id: int,
        field_name: str,
        value: Any,
        actor_user_id: Optional[int] = None,
        actor_agent_id: Optional[int] = None,
        change_source: str = "api",
        change_reason: Optional[str] = None,
        skip_rate_limit: bool = False,
    ) -> Tuple[bool, Optional[str]]:
        """
        Set a custom field value.

        Args:
            entity_type: Type of entity
            entity_id: ID of the entity
            field_name: Name of the field
            value: Value to set
            actor_user_id: User making the change
            actor_agent_id: Agent making the change
            change_source: Source of change (api, mcp_tool, llm_extraction, system)
            change_reason: Optional reason for change
            skip_rate_limit: Skip rate limiting (for system operations)

        Returns:
            Tuple of (success, error_message)
        """
        # Get field definition
        definition = self.get_field_definition(entity_type, field_name)
        if not definition:
            return False, f"Unknown field: {field_name}"

        # Check rate limit (unless skipped for system operations)
        if not skip_rate_limit and change_source not in ("system", "llm_extraction"):
            allowed, error = self._check_rate_limit(entity_type, entity_id, field_name, definition)
            if not allowed:
                return False, error

        # Check value size and count limits
        allowed, error = self._check_value_limits(entity_type, entity_id, value, definition.id)
        if not allowed:
            return False, error

        # Validate value
        is_valid, errors = self.validate_field_value(definition, value)
        if not is_valid:
            return False, "; ".join(errors)

        # Check immutability
        existing = self.db.query(CustomFieldValue).filter(
            and_(
                CustomFieldValue.definition_id == definition.id,
                CustomFieldValue.entity_type == entity_type,
                CustomFieldValue.entity_id == entity_id,
                CustomFieldValue.archived_at.is_(None),
            )
        ).first()

        if existing and definition.immutable_after_hours:
            hours_since_creation = (
                datetime.now(timezone.utc) - existing.created_at.replace(tzinfo=timezone.utc)
            ).total_seconds() / 3600
            if hours_since_creation > definition.immutable_after_hours:
                return False, f"Field is immutable after {definition.immutable_after_hours} hours"

        old_value = existing.value if existing else None

        if existing:
            # Update existing
            existing.value = value
            existing.updated_at = datetime.now(timezone.utc)
            existing.updated_by_user_id = actor_user_id
            existing.updated_by_agent_id = actor_agent_id
        else:
            # Create new
            new_value = CustomFieldValue(
                definition_id=definition.id,
                entity_type=entity_type,
                entity_id=entity_id,
                value=value,
                created_by_user_id=actor_user_id,
                created_by_agent_id=actor_agent_id,
            )
            self.db.add(new_value)

        # Create audit log if enabled
        if definition.audit_changes:
            self._create_audit_log(
                definition=definition,
                entity_type=entity_type,
                entity_id=entity_id,
                action="update" if existing else "set",
                old_value=old_value,
                new_value=value,
                actor_user_id=actor_user_id,
                actor_agent_id=actor_agent_id,
                change_source=change_source,
                change_reason=change_reason,
            )

        # Also update entity metadata for read performance
        self._sync_to_entity_metadata(entity_type, entity_id, field_name, value)

        self.db.flush()

        # Record rate limit (after successful write)
        if not skip_rate_limit and change_source not in ("system", "llm_extraction"):
            self._record_rate_limit(entity_type, entity_id, field_name, definition)

        return True, None

    def set_field_values(
        self,
        entity_type: str,
        entity_id: int,
        values: Dict[str, Any],
        actor_user_id: Optional[int] = None,
        actor_agent_id: Optional[int] = None,
        change_source: str = "api",
    ) -> Tuple[bool, List[str]]:
        """
        Set multiple field values at once.

        Args:
            entity_type: Type of entity
            entity_id: ID of the entity
            values: Dict of field_name -> value
            actor_user_id: User making the change
            actor_agent_id: Agent making the change
            change_source: Source of change

        Returns:
            Tuple of (all_success, list_of_errors)
        """
        errors = []

        for field_name, value in values.items():
            success, error = self.set_field_value(
                entity_type=entity_type,
                entity_id=entity_id,
                field_name=field_name,
                value=value,
                actor_user_id=actor_user_id,
                actor_agent_id=actor_agent_id,
                change_source=change_source,
            )
            if not success and error:
                errors.append(f"{field_name}: {error}")

        return len(errors) == 0, errors

    def clear_field_value(
        self,
        entity_type: str,
        entity_id: int,
        field_name: str,
        actor_user_id: Optional[int] = None,
        actor_agent_id: Optional[int] = None,
        change_reason: Optional[str] = None,
    ) -> bool:
        """
        Clear (archive) a field value.

        Args:
            entity_type: Type of entity
            entity_id: ID of the entity
            field_name: Name of the field

        Returns:
            True if cleared, False if not found
        """
        definition = self.get_field_definition(entity_type, field_name)
        if not definition:
            return False

        existing = self.db.query(CustomFieldValue).filter(
            and_(
                CustomFieldValue.definition_id == definition.id,
                CustomFieldValue.entity_type == entity_type,
                CustomFieldValue.entity_id == entity_id,
                CustomFieldValue.archived_at.is_(None),
            )
        ).first()

        if not existing:
            return False

        old_value = existing.value
        existing.archived_at = datetime.now(timezone.utc)
        existing.updated_by_user_id = actor_user_id
        existing.updated_by_agent_id = actor_agent_id

        # Create audit log if enabled
        if definition.audit_changes:
            self._create_audit_log(
                definition=definition,
                entity_type=entity_type,
                entity_id=entity_id,
                action="clear",
                old_value=old_value,
                new_value=None,
                actor_user_id=actor_user_id,
                actor_agent_id=actor_agent_id,
                change_source="api",
                change_reason=change_reason,
            )

        # Also clear from entity metadata
        self._sync_to_entity_metadata(entity_type, entity_id, field_name, None)

        self.db.flush()
        return True

    # =========================================================================
    # Validation
    # =========================================================================

    def validate_field_value(
        self,
        definition: CustomFieldDefinition,
        value: Any,
    ) -> Tuple[bool, List[str]]:
        """
        Validate a field value against its definition.

        Args:
            definition: Field definition
            value: Value to validate

        Returns:
            Tuple of (is_valid, list_of_errors)
        """
        errors = []

        # Required check
        if definition.is_required and (value is None or value == ""):
            errors.append(f"Field '{definition.display_name}' is required")
            return False, errors

        # Skip further validation if no value
        if value is None:
            return True, []

        # JSON Schema validation
        if definition.value_schema:
            try:
                jsonschema.validate(value, definition.value_schema)
            except jsonschema.ValidationError as e:
                errors.append(f"Validation error: {e.message}")

        # Type-specific validation
        field_type = definition.field_type

        if field_type == "number" and not isinstance(value, (int, float)):
            errors.append("Value must be a number")

        if field_type == "boolean" and not isinstance(value, bool):
            errors.append("Value must be a boolean")

        if field_type in ("select", "multi_select"):
            valid_options = self._get_valid_options(definition)
            if valid_options:
                if field_type == "select" and value not in valid_options:
                    errors.append(f"Invalid option. Valid options: {valid_options}")
                elif field_type == "multi_select":
                    if not isinstance(value, list):
                        errors.append("Value must be a list")
                    else:
                        invalid = [v for v in value if v not in valid_options]
                        if invalid:
                            errors.append(f"Invalid options: {invalid}")

        if field_type == "reference":
            if not isinstance(value, int):
                errors.append("Reference value must be an integer ID")

        if field_type == "ontology_reference":
            if not isinstance(value, int):
                errors.append("Ontology reference value must be an integer ID")

        return len(errors) == 0, errors

    def validate_field_values(
        self,
        entity_type: str,
        values: Dict[str, Any],
        partial: bool = False,
    ) -> Tuple[bool, List[str]]:
        """
        Validate multiple field values.

        Args:
            entity_type: Type of entity
            values: Dict of field_name -> value
            partial: If True, skip required field checks (for partial updates)

        Returns:
            Tuple of (is_valid, list_of_errors)
        """
        definitions = self.get_field_definitions(entity_type)
        all_errors = []

        for definition in definitions:
            field_name = definition.field_name
            value = values.get(field_name)

            # Skip required check for partial updates if field not provided
            if partial and field_name not in values:
                continue

            is_valid, errors = self.validate_field_value(definition, value)
            if not is_valid:
                all_errors.extend(errors)

        return len(all_errors) == 0, all_errors

    # =========================================================================
    # LLM Extraction Support
    # =========================================================================

    def get_extraction_hints(self, entity_type: str) -> List[Dict[str, Any]]:
        """
        Get extraction hints for LLM field extraction.

        Returns list of fields with auto_extract=True and their hints.
        """
        definitions = self.get_field_definitions(entity_type)
        return [
            {
                "field_name": d.field_name,
                "display_name": d.display_name,
                "field_type": d.field_type,
                "extraction_hint": d.extraction_hint,
                "options": self._get_valid_options(d),
                "required": d.is_required,
            }
            for d in definitions
            if d.auto_extract and d.extraction_hint
        ]

    # =========================================================================
    # UI Support
    # =========================================================================

    def get_ui_schema(self, entity_type: str) -> List[Dict[str, Any]]:
        """
        Generate UI schema for form rendering.

        Returns field definitions in UI-friendly format.
        """
        definitions = self.get_field_definitions(entity_type)
        return [
            {
                "name": d.field_name,
                "label": d.display_name,
                "description": d.description,
                "type": d.field_type,
                "required": d.is_required,
                "default": d.default_value,
                "options": self._get_field_options(d),
                "validation": d.value_schema,
                "visibility": d.visibility,
                "ui": d.ui_config or {},
            }
            for d in definitions
        ]

    def apply_defaults(
        self,
        entity_type: str,
        values: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Apply default values for missing fields."""
        definitions = self.get_field_definitions(entity_type)
        result = dict(values)

        for definition in definitions:
            if definition.field_name not in result and definition.default_value is not None:
                result[definition.field_name] = definition.default_value

        return result

    # =========================================================================
    # Private Helpers
    # =========================================================================

    def _get_valid_options(self, definition: CustomFieldDefinition) -> Optional[List[str]]:
        """Extract valid options from schema or ui_config."""
        # Try schema first
        if definition.value_schema:
            if "enum" in definition.value_schema:
                return definition.value_schema["enum"]
            if "items" in definition.value_schema and "enum" in definition.value_schema["items"]:
                return definition.value_schema["items"]["enum"]

        # Try ui_config options
        if definition.ui_config and "options" in definition.ui_config:
            options = definition.ui_config["options"]
            if isinstance(options, list):
                if options and isinstance(options[0], dict):
                    return [o.get("value") for o in options]
                return options

        return None

    def _get_field_options(self, definition: CustomFieldDefinition) -> Optional[List[Dict]]:
        """Get options for select/multi_select fields in UI format."""
        if definition.field_type not in ("select", "multi_select"):
            return None

        # Check if ui_config has rich options
        if definition.ui_config and "options" in definition.ui_config:
            options = definition.ui_config["options"]
            if isinstance(options, list) and options:
                if isinstance(options[0], dict):
                    return options  # Already in {value, label} format
                # Simple list, convert
                return [{"value": v, "label": v} for v in options]

        # Fall back to schema enum
        valid_options = self._get_valid_options(definition)
        if valid_options:
            return [{"value": v, "label": v} for v in valid_options]

        return None

    def _create_audit_log(
        self,
        definition: CustomFieldDefinition,
        entity_type: str,
        entity_id: int,
        action: str,
        old_value: Any,
        new_value: Any,
        actor_user_id: Optional[int],
        actor_agent_id: Optional[int],
        change_source: str,
        change_reason: Optional[str],
    ) -> None:
        """Create an audit log entry."""
        actor_type = "system"
        if actor_user_id:
            actor_type = "user"
        elif actor_agent_id:
            actor_type = "agent"

        log = CustomFieldAuditLog(
            definition_id=definition.id,
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            old_value=old_value,
            new_value=new_value,
            change_reason=change_reason,
            change_source=change_source,
            actor_type=actor_type,
            actor_user_id=actor_user_id,
            actor_agent_id=actor_agent_id,
        )
        self.db.add(log)

    def _sync_to_entity_metadata(
        self,
        entity_type: str,
        entity_id: int,
        field_name: str,
        value: Any,
    ) -> None:
        """
        Mirror a field value into the entity's own metadata column for read
        performance.

        This is an OPTIONAL denormalization — the ``custom_field_values`` table
        is the source of truth. Only entity types whose registry entry declares
        a real, generic JSONB ``metadata_column`` are mirrored; all others store
        values solely in the table and this is a deliberate no-op.
        """
        config = get_entity_config(entity_type)
        if not config:
            return

        metadata_column = config.get("metadata_column")
        if not metadata_column:
            return  # table-only entity type — nothing to mirror

        model = get_entity_model(entity_type)
        if not model:
            return

        # Guard against drift: the configured column must actually exist on the
        # model. Blindly getattr-ing a bad name (notably the SQLAlchemy-reserved
        # "metadata") returns a non-column object and corrupts/throws. Skip
        # cleanly instead — validate_entity_registry() surfaces the misconfig.
        if metadata_column not in model.__table__.columns:
            logger.debug(
                "custom-field mirror skipped: %s has no column %r",
                model.__name__, metadata_column,
            )
            return

        try:
            entity = self.db.query(model).filter(model.id == entity_id).first()
            if not entity:
                return

            # Copy-on-write so SQLAlchemy reliably detects the JSONB change
            # (in-place mutation of the existing dict is not tracked).
            metadata = dict(getattr(entity, metadata_column) or {})
            custom = dict(metadata.get("custom") or {})

            if value is None:
                custom.pop(field_name, None)
            else:
                custom[field_name] = value

            metadata["custom"] = custom
            setattr(entity, metadata_column, metadata)

        except Exception as e:
            logger.warning(f"Failed to sync custom field to entity metadata: {e}")
