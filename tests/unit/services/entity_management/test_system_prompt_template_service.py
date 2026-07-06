"""Unit tests for SystemPromptTemplateService.

Pins the contract that the cascading-config layer + the
ecosystem_prompt_template_seeder both depend on after the SPT
convergence ships.
"""

from unittest.mock import MagicMock

import pytest

from modules.services.entity_management.system_prompt_template_service import (
    SPT_IGNORE_FIELDS,
    SPT_ROW_FIELDS,
    SystemPromptTemplateService,
)
from modules.services.entity_management.types import EntityResult


# ---------------------------------------------------------------------------
# Required-field validation
# ---------------------------------------------------------------------------


class TestRequiredFieldValidation:
    @pytest.fixture
    def service(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        return SystemPromptTemplateService(db, auto_commit=False)

    def test_missing_template_key_fails(self, service):
        result = service.upsert_by_key(
            template_key="", name="x", content="...",
        )
        assert not result.success
        assert "template_key" in (result.error or "").lower()

    def test_missing_name_fails(self, service):
        result = service.upsert_by_key(
            template_key="x", name="", content="...",
        )
        assert not result.success
        assert "name" in (result.error or "").lower()

    def test_none_content_fails(self, service):
        result = service.upsert_by_key(
            template_key="x", name="X", content=None,
        )
        assert not result.success
        assert "content" in (result.error or "").lower()

    def test_empty_content_is_allowed(self, service):
        # An intentional empty-string override IS legal (clearing the
        # cascade fallback). Only None is forbidden.
        result = service.upsert_by_key(
            template_key="x",
            name="X",
            content="",
            ecosystem_id=5,
        )
        assert result.success


# ---------------------------------------------------------------------------
# Create path
# ---------------------------------------------------------------------------


class TestUpsertCreate:
    def _build_db(self, *, existing=None):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = existing
        # The composite-key lookup uses `.filter(...).filter(...)`
        # because ecosystem_id may be NULL. Make the second .filter()
        # also return the same chain.
        chain = db.query.return_value.filter.return_value
        chain.filter.return_value = chain
        return db

    def test_create_when_absent(self):
        db = self._build_db(existing=None)
        service = SystemPromptTemplateService(db, auto_commit=True)
        result = service.upsert_by_key(
            template_key="analysis.standard",
            name="Standard Analysis",
            content="Analyse {{topic}}.",
            ecosystem_id=5,
            template_type="analysis",
        )
        assert result.success
        added = db.add.call_args[0][0]
        assert added.template_key == "analysis.standard"
        assert added.ecosystem_id == 5
        assert added.template_type == "analysis"

    def test_create_passes_fields_blob_through(self):
        db = self._build_db(existing=None)
        service = SystemPromptTemplateService(db, auto_commit=True)
        result = service.upsert_by_key(
            template_key="checkin.daily",
            name="Daily Check-in",
            content="Hi {{agent_name}}",
            ecosystem_id=5,
            fields={
                "canonical_id": "ecosystem/5:checkin.daily",
                "is_system_template": False,
                "variables": ["agent_name"],
                # ignored:
                "execution_count": 9999,
                "made_up_column": "danger",
            },
        )
        assert result.success
        added = db.add.call_args[0][0]
        assert added.canonical_id == "ecosystem/5:checkin.daily"
        assert added.is_system_template is False
        assert added.variables == ["agent_name"]
        # Unknown key didn't reach the row.
        assert not hasattr(added, "made_up_column")

    def test_create_with_null_ecosystem_id_is_system_default(self):
        # ecosystem_id=None means the row is a system-wide default.
        db = self._build_db(existing=None)
        service = SystemPromptTemplateService(db, auto_commit=True)
        result = service.upsert_by_key(
            template_key="fallback",
            name="Fallback",
            content="...",
            ecosystem_id=None,
            template_type="system_task",
            fields={"is_system_template": True},
        )
        assert result.success
        added = db.add.call_args[0][0]
        assert added.ecosystem_id is None
        assert added.is_system_template is True


# ---------------------------------------------------------------------------
# Update path
# ---------------------------------------------------------------------------


class TestUpsertUpdate:
    def _existing(self):
        existing = MagicMock()
        existing.id = 7
        existing.template_key = "analysis.standard"
        existing.ecosystem_id = 5
        existing.name = "Standard Analysis"
        existing.content = "old content"
        existing.template_type = "analysis"
        existing.description = None
        existing.canonical_id = "ecosystem/5:analysis.standard"
        existing.variables = None
        existing.is_system_template = False
        return existing

    def _build_db(self, existing):
        db = MagicMock()
        chain = db.query.return_value.filter.return_value
        chain.filter.return_value = chain
        chain.first.return_value = existing
        return db

    def test_update_in_place_when_present(self):
        existing = self._existing()
        db = self._build_db(existing)
        service = SystemPromptTemplateService(db, auto_commit=True)

        result = service.upsert_by_key(
            template_key="analysis.standard",
            name="Standard Analysis",
            content="new content",
            ecosystem_id=5,
        )
        assert result.success
        # No new row added; mutation only.
        db.add.assert_not_called()
        assert existing.content == "new content"

    def test_idempotent_no_change(self):
        existing = self._existing()
        existing.content = "same"
        existing.name = "Same Name"
        db = self._build_db(existing)
        service = SystemPromptTemplateService(db, auto_commit=True)

        result = service.upsert_by_key(
            template_key="analysis.standard",
            name="Same Name",
            content="same",
            ecosystem_id=5,
            template_type="analysis",
        )
        assert result.success
        assert result.changed_fields == [] or result.changed_fields is None

    def test_update_ignore_fields_are_dropped(self):
        existing = self._existing()
        original_id = existing.id
        original_ecosystem_id = existing.ecosystem_id
        db = self._build_db(existing)
        service = SystemPromptTemplateService(db, auto_commit=True)

        result = service.upsert_by_key(
            template_key="analysis.standard",
            name="X",
            content="new",
            ecosystem_id=5,
            fields={
                "id": 999,            # IGNORE_FIELDS
                "ecosystem_id": 99,    # IGNORE_FIELDS
                "content": "also new",  # actually rowfield
            },
        )
        assert result.success
        assert existing.id == original_id
        assert existing.ecosystem_id == original_ecosystem_id


# ---------------------------------------------------------------------------
# update() by-id + delete() + system-template gate
# ---------------------------------------------------------------------------


class TestUpdateById:
    def test_update_blocks_system_template_by_default(self):
        row = MagicMock(id=1, is_system_template=True)
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = row
        service = SystemPromptTemplateService(db, auto_commit=False)
        result = service.update(template_id=1, updates={"content": "x"})
        assert not result.success
        assert "system" in (result.error or "").lower()

    def test_update_allows_system_template_when_explicit(self):
        row = MagicMock(id=1, is_system_template=True, content="old")
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = row
        service = SystemPromptTemplateService(db, auto_commit=True)
        result = service.update(
            template_id=1,
            updates={"content": "new"},
            allow_system=True,
        )
        assert result.success
        assert row.content == "new"

    def test_delete_blocks_system_template_by_default(self):
        row = MagicMock(id=1, is_system_template=True)
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = row
        service = SystemPromptTemplateService(db, auto_commit=False)
        result = service.delete(template_id=1)
        assert not result.success

    def test_delete_non_system_succeeds(self):
        row = MagicMock(id=1, is_system_template=False)
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = row
        service = SystemPromptTemplateService(db, auto_commit=True)
        result = service.delete(template_id=1)
        assert result.success
        db.delete.assert_called_once_with(row)


# ---------------------------------------------------------------------------
# Module-level constants -- pin the contract
# ---------------------------------------------------------------------------


class TestConstants:
    def test_row_and_ignore_are_disjoint(self):
        overlap = set(SPT_ROW_FIELDS) & set(SPT_IGNORE_FIELDS)
        assert overlap == set()

    def test_template_key_is_writable(self):
        assert "template_key" in SPT_ROW_FIELDS

    def test_id_and_timestamps_are_ignored(self):
        for required in ("id", "ecosystem_id", "created_at", "updated_at"):
            assert required in SPT_IGNORE_FIELDS
