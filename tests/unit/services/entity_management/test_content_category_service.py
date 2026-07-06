"""Unit tests for ContentCategoryService (pure-Python, MagicMock db)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from modules.services.entity_management.content_category_service import (
    CC_IGNORE_FIELDS,
    CC_ROW_FIELDS,
    ContentCategoryService,
)
from modules.services.entity_management.types import CallerContext


def _db(existing=None):
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = existing
    return db


class TestConstants:
    def test_disjoint(self):
        assert set(CC_ROW_FIELDS) & set(CC_IGNORE_FIELDS) == set()

    def test_is_system_is_service_managed(self):
        assert "is_system" in CC_IGNORE_FIELDS
        assert "is_system" not in CC_ROW_FIELDS


class TestCreate:
    def test_requires_slug_and_name(self):
        svc = ContentCategoryService(_db())
        assert not svc.create(ecosystem_id=7, slug="", name="X").success
        assert not svc.create(ecosystem_id=7, slug="x", name="").success
        assert not svc.create(ecosystem_id=0, slug="x", name="X").success

    def test_duplicate_slug_refused(self):
        svc = ContentCategoryService(_db(existing=SimpleNamespace(id=1)))
        result = svc.create(ecosystem_id=7, slug="essays", name="Essays")
        assert not result.success
        assert "already exists" in result.error

    def test_create_applies_defaults_and_normalizes_slug(self):
        db = _db()
        result = ContentCategoryService(db).create(
            ecosystem_id=7, slug="  Essays ", name="Essays",
        )
        assert result.success
        added = db.add.call_args[0][0]
        assert added.slug == "essays"
        assert added.icon == "Article"
        assert added.is_public is True
        assert added.is_system is False  # tenant ecosystem

    def test_normalizes_messy_slug_to_url_safe(self):
        """slugify, not just lower/strip: interior spaces + symbols collapse to
        hyphens. The old `.strip().lower()` left "ai & ml" intact, which then
        breaks discovery URLs / slug lookup."""
        db = _db()
        result = ContentCategoryService(db).create(
            ecosystem_id=7, slug="AI & ML!", name="AI and ML",
        )
        assert result.success
        assert db.add.call_args[0][0].slug == "ai-ml"

    def test_admin_ecosystem_categories_are_system(self):
        from modules.constants import ADMIN_ECOSYSTEM_ID

        db = _db()
        caller = CallerContext(agent_id=1, ecosystem_id=1, is_platform_agent=True)
        result = ContentCategoryService(db, caller=caller).create(
            ecosystem_id=ADMIN_ECOSYSTEM_ID, slug="reports", name="Reports",
        )
        assert result.success
        assert db.add.call_args[0][0].is_system is True

    def test_blob_cannot_set_is_system(self):
        db = _db()
        result = ContentCategoryService(db).create(
            ecosystem_id=7, slug="x", name="X",
            fields={"is_system": True, "icon": "Star", "bogus": 1},
        )
        assert result.success
        added = db.add.call_args[0][0]
        assert added.is_system is False
        assert added.icon == "Star"
        assert not hasattr(added, "bogus")

    def test_tenant_cannot_cross_ecosystems(self):
        caller = CallerContext(agent_id=5, ecosystem_id=2, is_platform_agent=False)
        result = ContentCategoryService(_db(), caller=caller).create(
            ecosystem_id=9, slug="x", name="X",
        )
        assert not result.success
        assert "cross-tenant" in result.error.lower()

    def test_tenant_own_ecosystem_allowed(self):
        caller = CallerContext(agent_id=5, ecosystem_id=2, is_platform_agent=False)
        result = ContentCategoryService(_db(), caller=caller).create(
            ecosystem_id=2, slug="x", name="X",
        )
        assert result.success

    def test_error_rolls_back(self):
        db = _db()
        db.add.side_effect = RuntimeError("boom")
        result = ContentCategoryService(db).create(
            ecosystem_id=7, slug="x", name="X",
        )
        assert not result.success
        db.rollback.assert_called_once()
