"""Unit tests for SkillService.upsert_by_slug.

This is the entry point package-apply and yaml-seeder use after the P
convergence series; the test contract pins the same kind of bit-identical
row guarantees the other entity_management services already enforce.
"""

from unittest.mock import MagicMock

import pytest

from modules.services.entity_management.types import EntityResult
from modules.services.skill_service import (
    SKILL_IGNORE_FIELDS,
    SKILL_ROW_FIELDS,
    SkillService,
)


# ---------------------------------------------------------------------------
# Required-field validation
# ---------------------------------------------------------------------------


class TestRequiredFieldValidation:
    @pytest.fixture
    def service(self):
        return SkillService(db=MagicMock(), ecosystem_id=1)

    def test_missing_slug_fails(self, service):
        result = service.upsert_by_slug(
            slug="", name="X", prompt_template="...",
        )
        assert not result.success
        assert "slug" in (result.error or "").lower()

    def test_missing_name_fails(self, service):
        result = service.upsert_by_slug(
            slug="x", name="", prompt_template="...",
        )
        assert not result.success
        assert "name" in (result.error or "").lower()

    def test_missing_prompt_template_fails(self, service):
        result = service.upsert_by_slug(
            slug="x", name="X", prompt_template="",
        )
        assert not result.success
        assert "prompt_template" in (result.error or "").lower()


# ---------------------------------------------------------------------------
# Create path
# ---------------------------------------------------------------------------


class TestUpsertCreate:
    @pytest.fixture
    def mock_db(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        return db

    def test_create_when_absent(self, mock_db):
        service = SkillService(mock_db, ecosystem_id=5)
        result = service.upsert_by_slug(
            slug="researcher",
            name="Researcher",
            prompt_template="Investigate {{topic}}.",
            description="A research skill",
        )
        assert result.success
        assert isinstance(result, EntityResult)
        # Exactly one row added.
        assert mock_db.add.call_count == 1
        added = mock_db.add.call_args[0][0]
        assert added.slug == "researcher"
        assert added.name == "Researcher"
        assert added.ecosystem_id == 5

    def test_create_passes_fields_blob_through(self, mock_db):
        service = SkillService(mock_db, ecosystem_id=5)
        result = service.upsert_by_slug(
            slug="advanced",
            name="Advanced",
            prompt_template="...",
            fields={
                "category": "research",
                "is_system": True,
                "visibility": "system",
                "fork_policy": "with_attribution",
                "tags": ["alpha", "beta"],
                # Service-managed key -- must be dropped:
                "execution_count": 9999,
                # Unknown key -- must be dropped:
                "made_up_column": "danger",
            },
        )
        assert result.success
        added = mock_db.add.call_args[0][0]
        assert added.category == "research"
        assert added.is_system is True
        assert added.visibility == "system"
        assert added.tags == ["alpha", "beta"]
        # Managed + unknown keys never reached the row.
        assert getattr(added, "execution_count", None) != 9999
        assert not hasattr(added, "made_up_column")

    def test_create_sets_default_visibility(self, mock_db):
        service = SkillService(mock_db, ecosystem_id=1)
        result = service.upsert_by_slug(
            slug="basic", name="Basic", prompt_template="...",
        )
        assert result.success
        added = mock_db.add.call_args[0][0]
        assert added.visibility == "ecosystem"

    def test_create_published_stamps_published_at(self, mock_db):
        service = SkillService(mock_db, ecosystem_id=1)
        result = service.upsert_by_slug(
            slug="published",
            name="Published",
            prompt_template="...",
            fields={"is_published": True},
        )
        assert result.success
        added = mock_db.add.call_args[0][0]
        assert added.is_published is True
        assert added.published_at is not None


# ---------------------------------------------------------------------------
# Update path
# ---------------------------------------------------------------------------


class TestUpsertUpdate:
    def _existing(self):
        existing = MagicMock()
        existing.id = 42
        existing.slug = "researcher"
        existing.ecosystem_id = 5
        existing.name = "Researcher"
        existing.prompt_template = "Old"
        existing.description = "Old desc"
        existing.category = "research"
        existing.is_published = False
        existing.published_at = None
        # Pre-set every ROW_FIELD to a sentinel so change detection
        # has something to diff against.
        for f in SKILL_ROW_FIELDS:
            if not hasattr(existing, f) or getattr(existing, f) is None:
                setattr(existing, f, f"__existing_{f}__")
        return existing

    def test_update_in_place_when_present(self):
        existing = self._existing()
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = existing
        service = SkillService(db, ecosystem_id=5)

        result = service.upsert_by_slug(
            slug="researcher",
            name="Researcher v2",
            prompt_template="New",
            fields={"category": "discovery"},
        )
        assert result.success
        # No new row added; in-place mutation only.
        db.add.assert_not_called()
        assert existing.name == "Researcher v2"
        assert existing.prompt_template == "New"
        assert existing.category == "discovery"
        # changed_fields includes the keys we actually changed.
        assert "name" in (result.changed_fields or [])
        assert "prompt_template" in (result.changed_fields or [])

    def test_update_idempotent_no_change(self):
        existing = self._existing()
        existing.name = "Same"
        existing.prompt_template = "Same"
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = existing
        service = SkillService(db, ecosystem_id=5)

        result = service.upsert_by_slug(
            slug="researcher",
            name="Same",
            prompt_template="Same",
        )
        assert result.success
        # No setattr-detected change -> no_change result.
        assert result.changed_fields == [] or result.changed_fields is None

    def test_update_published_transition_stamps_published_at(self):
        existing = self._existing()
        existing.is_published = False
        existing.published_at = None
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = existing
        service = SkillService(db, ecosystem_id=5)

        result = service.upsert_by_slug(
            slug="researcher",
            name="Researcher",
            prompt_template="...",
            fields={"is_published": True},
        )
        assert result.success
        assert existing.is_published is True
        assert existing.published_at is not None

    def test_update_ignore_fields_are_dropped(self):
        existing = self._existing()
        original_execution_count = existing.execution_count
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = existing
        service = SkillService(db, ecosystem_id=5)

        result = service.upsert_by_slug(
            slug="researcher",
            name="Researcher",
            prompt_template="...",
            fields={
                "execution_count": 9999,   # IGNORE_FIELDS
                "last_executed_at": "now",  # IGNORE_FIELDS
                "id": 999,                  # IGNORE_FIELDS
                "category": "still-allowed",
            },
        )
        assert result.success
        # Managed fields untouched.
        assert existing.execution_count == original_execution_count
        # Allowed field set.
        assert existing.category == "still-allowed"


# ---------------------------------------------------------------------------
# Module-level constants -- pin the contract
# ---------------------------------------------------------------------------


class TestConstants:
    def test_row_and_ignore_are_disjoint(self):
        overlap = set(SKILL_ROW_FIELDS) & set(SKILL_IGNORE_FIELDS)
        assert overlap == set(), (
            f"Columns must be either row-writable OR ignored, never both. "
            f"Overlap: {overlap}"
        )

    def test_no_typos_in_ignore_fields(self):
        # Pin the canonical ignore list so a typo-rename doesn't silently
        # bypass the guard.
        for required in ("id", "ecosystem_id", "created_at", "updated_at",
                         "execution_count", "last_executed_at"):
            assert required in SKILL_IGNORE_FIELDS

    def test_canonical_id_is_writable(self):
        # canonical_id is set by package imports -- must be in ROW_FIELDS.
        assert "canonical_id" in SKILL_ROW_FIELDS
