"""
Unit tests for the custom-field entity registry integrity.

These guard the class of bug where a registered ``metadata_column`` names a
column the model does not actually have (or the SQLAlchemy-reserved ``metadata``
attribute). Such a mismatch turns the metadata mirror in
``CustomFieldService._sync_to_entity_metadata`` into a swallowed-exception
no-op — values still persist to ``custom_field_values`` (the source of truth),
but the "read performance" mirror silently never happens. See
docs/architecture/DYNAMIC_CUSTOM_FIELDS.md.
"""

import pytest

from modules.custom_fields.entity_registry import (
    ENTITY_TYPE_REGISTRY,
    validate_entity_registry,
    register_entity_type,
    get_entity_model,
)


class TestEntityRegistryIntegrity:
    def test_registry_validates_clean(self):
        """Every registered type must import and have a real (or None) mirror column."""
        problems = validate_entity_registry()
        assert problems == [], "entity registry drift:\n  " + "\n  ".join(problems)

    def test_no_reserved_metadata_column(self):
        """'metadata' is reserved by SQLAlchemy declarative and must never be a mirror column."""
        offenders = [
            name for name, cfg in ENTITY_TYPE_REGISTRY.items()
            if cfg.get("metadata_column") == "metadata"
        ]
        assert offenders == [], f"types using reserved 'metadata' column: {offenders}"

    def test_declared_mirror_columns_are_real_jsonb(self):
        """Where a mirror column is declared, it must be a real column on the model."""
        for name, cfg in ENTITY_TYPE_REGISTRY.items():
            column = cfg.get("metadata_column")
            if column is None:
                continue
            model = get_entity_model(name)
            assert model is not None, f"{name}: model failed to import"
            assert column in model.__table__.columns, (
                f"{name}: metadata_column {column!r} not on {model.__name__}"
            )

    def test_every_model_imports(self):
        """A broken model_path breaks the entity type entirely."""
        for name in ENTITY_TYPE_REGISTRY:
            assert get_entity_model(name) is not None, f"{name}: model_path does not import"


class TestRegisterEntityTypeGuards:
    def test_reserved_metadata_column_rejected(self):
        with pytest.raises(ValueError, match="reserved"):
            register_entity_type(
                "tmp_reserved_type",
                "modules.models.Agent",
                metadata_column="metadata",
            )
        assert "tmp_reserved_type" not in ENTITY_TYPE_REGISTRY

    def test_none_mirror_column_allowed(self):
        try:
            register_entity_type(
                "tmp_table_only_type",
                "modules.models.Agent",
                metadata_column=None,
            )
            assert ENTITY_TYPE_REGISTRY["tmp_table_only_type"]["metadata_column"] is None
        finally:
            ENTITY_TYPE_REGISTRY.pop("tmp_table_only_type", None)
