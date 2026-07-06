"""Unit tests for ContentService.

Pure-Python: the DB session is a MagicMock and ``generate_unique_content_slug``
is patched, so no database is touched. ``Content(**merged)`` builds a real ORM
instance (unmapped to a session) so we can assert on the columns the service
set, exactly like ``test_social_room_service.py`` asserts on ``db.add``.
"""

from unittest.mock import MagicMock, patch

from modules.services.entity_management.content_service import (
    CONTENT_IGNORE_FIELDS,
    CONTENT_ROW_FIELDS,
    VALID_ACCESS_LEVELS,
    VALID_SEARCH_TIERS,
    ContentService,
)
from modules.services.entity_management.types import CallerContext

# Patch target for the slug helper used inside create(). Patching it keeps the
# tests decoupled from the helper's DB-driven uniqueness loop.
SLUG_PATCH = "modules.services.entity_management.content_service.generate_unique_content_slug"


def _service(**kwargs):
    db = MagicMock()
    return ContentService(db, auto_commit=True, **kwargs), db


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


class TestConstants:
    def test_row_and_ignore_are_disjoint(self):
        assert set(CONTENT_ROW_FIELDS) & set(CONTENT_IGNORE_FIELDS) == set()

    def test_ecosystem_id_is_service_managed(self):
        # Hot test: ecosystem_id is the tenant key and MUST be ignored in the
        # fields blob so a caller can't redirect the write to another tenant.
        assert "ecosystem_id" in CONTENT_IGNORE_FIELDS
        assert "ecosystem_id" not in CONTENT_ROW_FIELDS

    def test_vector_outputs_are_ignored(self):
        for field in (
            "vector_document_id",
            "vector_collection_id",
            "vector_processed_at",
            "vector_processing_error",
        ):
            assert field in CONTENT_IGNORE_FIELDS

    def test_initial_vector_status_is_writable(self):
        # The caller sets the *initial* status; outputs above stay ignored.
        assert "vector_processing_status" in CONTENT_ROW_FIELDS

    def test_authorship_and_storage_columns_writable(self):
        for field in (
            "created_by_agent_id",
            "created_by_user_id",
            "agent_id",
            "byline",
            "filename",
            "path",
            "slug",
            "category_id",
            "access_level",
            "search_tier",
        ):
            assert field in CONTENT_ROW_FIELDS


# ---------------------------------------------------------------------------
# create() — validation
# ---------------------------------------------------------------------------


class TestCreateValidation:
    def test_missing_filename_fails(self):
        svc, db = _service()
        result = svc.create(ecosystem_id=1, filename="", path="p")
        assert not result.success
        assert "filename" in (result.error or "").lower()
        db.add.assert_not_called()

    def test_missing_path_fails(self):
        svc, db = _service()
        result = svc.create(ecosystem_id=1, filename="f.md", path="")
        assert not result.success
        assert "path" in (result.error or "").lower()
        db.add.assert_not_called()

    def test_missing_ecosystem_fails(self):
        svc, _ = _service()
        result = svc.create(ecosystem_id=0, filename="f.md", path="p")
        assert not result.success
        assert "ecosystem_id" in (result.error or "").lower()

    def test_invalid_access_level_fails(self):
        svc, db = _service()
        with patch(SLUG_PATCH, return_value="x"):
            result = svc.create(
                ecosystem_id=1, filename="f.md", path="p", access_level="bogus",
            )
        assert not result.success
        assert "access_level" in (result.error or "").lower()
        db.add.assert_not_called()

    def test_invalid_search_tier_fails(self):
        svc, db = _service()
        with patch(SLUG_PATCH, return_value="x"):
            result = svc.create(
                ecosystem_id=1, filename="f.md", path="p", search_tier="bogus",
            )
        assert not result.success
        assert "search_tier" in (result.error or "").lower()
        db.add.assert_not_called()

    def test_all_valid_access_levels_accepted(self):
        for level in VALID_ACCESS_LEVELS:
            svc, db = _service()
            with patch(SLUG_PATCH, return_value="x"):
                result = svc.create(
                    ecosystem_id=1, filename="f.md", path="p", access_level=level,
                )
            assert result.success, level
            assert db.add.call_args[0][0].access_level == level


# ---------------------------------------------------------------------------
# create() — happy path + fields blob
# ---------------------------------------------------------------------------


class TestCreate:
    def test_create_sets_canonical_columns(self):
        svc, db = _service()
        with patch(SLUG_PATCH, return_value="my-article"):
            result = svc.create(
                ecosystem_id=7,
                filename="my-article.md",
                path="eco/7/agent/3/2026/06/12/uuid_my-article.md",
                title="My Article",
                category="essays",
                category_id=42,
                access_level="public",
                search_tier="public",
                byline="A guest essay from The Strategist",
                created_by_agent_id=3,
                agent_id=3,
                fields={"vector_processing_status": "pending"},
            )
        assert result.success and result.created
        added = db.add.call_args[0][0]
        assert added.ecosystem_id == 7
        assert added.slug == "my-article"
        assert added.filename == "my-article.md"
        assert added.path.endswith("my-article.md")
        assert added.category == "essays"
        assert added.category_id == 42
        assert added.access_level == "public"
        assert added.search_tier == "public"
        assert added.byline == "A guest essay from The Strategist"
        assert added.created_by_agent_id == 3
        assert added.agent_id == 3
        assert added.vector_processing_status == "pending"

    def test_create_applies_defaults(self):
        svc, db = _service()
        with patch(SLUG_PATCH, return_value="t"):
            result = svc.create(ecosystem_id=1, filename="t.md", path="p", title="T")
        assert result.success
        added = db.add.call_args[0][0]
        assert added.category == "general"
        assert added.access_level == "inherit"
        assert added.search_tier == "ecosystem"

    def test_fields_blob_drops_ignored_and_unknown_keys(self):
        svc, db = _service()
        with patch(SLUG_PATCH, return_value="t"):
            result = svc.create(
                ecosystem_id=1,
                filename="t.md",
                path="p",
                title="T",
                fields={
                    "ecosystem_id": 999,            # IGNORED (tenant key)
                    "vector_processed_at": "2099",  # IGNORED (pipeline output)
                    "id": 12345,                    # IGNORED
                    "bogus": "danger",              # UNKNOWN
                    "is_featured": True,            # allowed ROW field
                },
            )
        assert result.success
        added = db.add.call_args[0][0]
        assert added.ecosystem_id == 1  # not redirected by the blob
        assert added.is_featured is True
        assert not hasattr(added, "bogus")

    def test_create_rolls_back_on_error(self):
        svc, db = _service()
        db.add.side_effect = RuntimeError("boom")
        with patch(SLUG_PATCH, return_value="t"):
            result = svc.create(ecosystem_id=1, filename="t.md", path="p", title="T")
        assert not result.success
        assert "boom" in (result.error or "")
        db.rollback.assert_called_once()


# ---------------------------------------------------------------------------
# create() — tenant scope
# ---------------------------------------------------------------------------


class TestTenantScope:
    def test_tenant_caller_cannot_cross_ecosystems(self):
        caller = CallerContext(agent_id=5, ecosystem_id=2, is_platform_agent=False)
        svc, db = _service(caller=caller)
        with patch(SLUG_PATCH, return_value="t"):
            result = svc.create(ecosystem_id=9, filename="t.md", path="p", title="T")
        assert not result.success
        assert "cross-tenant" in (result.error or "").lower()
        db.add.assert_not_called()

    def test_system_caller_can_cross_ecosystems(self):
        caller = CallerContext(agent_id=1, ecosystem_id=1, is_platform_agent=True)
        svc, db = _service(caller=caller)
        with patch(SLUG_PATCH, return_value="t"):
            result = svc.create(ecosystem_id=9, filename="t.md", path="p", title="T")
        assert result.success
        assert db.add.call_args[0][0].ecosystem_id == 9

    def test_tenant_caller_same_ecosystem_allowed(self):
        caller = CallerContext(agent_id=5, ecosystem_id=2, is_platform_agent=False)
        svc, db = _service(caller=caller)
        with patch(SLUG_PATCH, return_value="t"):
            result = svc.create(ecosystem_id=2, filename="t.md", path="p", title="T")
        assert result.success

    def test_none_caller_is_trusted_internal(self):
        svc, db = _service()  # caller=None
        with patch(SLUG_PATCH, return_value="t"):
            result = svc.create(ecosystem_id=42, filename="t.md", path="p", title="T")
        assert result.success
        assert db.add.call_args[0][0].ecosystem_id == 42


# ---------------------------------------------------------------------------
# update()
# ---------------------------------------------------------------------------


class TestUpdate:
    def _row(self, **attrs):
        row = MagicMock()
        row.id = attrs.pop("id", 1)
        row.ecosystem_id = attrs.pop("ecosystem_id", 2)
        for key, value in attrs.items():
            setattr(row, key, value)
        return row

    def _db_with(self, row):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = row
        return db

    def test_update_vector_status_transition(self):
        row = self._row(vector_processing_status="pending")
        db = self._db_with(row)
        svc = ContentService(db, auto_commit=True)
        result = svc.update(
            content_id=1, updates={"vector_processing_status": "queued"},
        )
        assert result.success and result.updated
        assert row.vector_processing_status == "queued"
        assert "vector_processing_status" in result.changed_fields

    def test_update_drops_service_managed_keys(self):
        row = self._row(vector_processing_status="pending")
        db = self._db_with(row)
        svc = ContentService(db, auto_commit=True)
        result = svc.update(
            content_id=1, updates={"id": 999, "vector_processed_at": "2099"},
        )
        # No writable change -> no_change, and the ignored keys never applied.
        assert result.success
        assert result.changed_fields == []
        assert row.id == 1

    def test_update_rejects_invalid_access_level(self):
        row = self._row(access_level="inherit")
        db = self._db_with(row)
        svc = ContentService(db, auto_commit=True)
        result = svc.update(content_id=1, updates={"access_level": "bogus"})
        assert not result.success
        assert "access_level" in (result.error or "").lower()

    def test_update_missing_row_fails(self):
        db = self._db_with(None)
        svc = ContentService(db, auto_commit=True)
        result = svc.update(content_id=123, updates={"byline": "x"})
        assert not result.success
        assert "not found" in (result.error or "").lower()

    def test_update_tenant_scope_enforced(self):
        row = self._row(ecosystem_id=2, byline=None)
        db = self._db_with(row)
        caller = CallerContext(agent_id=5, ecosystem_id=3, is_platform_agent=False)
        svc = ContentService(db, auto_commit=True, caller=caller)
        result = svc.update(content_id=1, updates={"byline": "x"})
        assert not result.success
        assert "cross-tenant" in (result.error or "").lower()
