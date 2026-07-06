"""Unit tests for the discovery-catalog branches of the canonical link builder.

Covers the skill/job/project additions to `build_resource_url` /
`create_resource_reference` (Workstream A) and the absolute-vs-relative
`url_path` convention.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.utils.resource_reference import (
    build_resource_url,
    create_resource_reference,
)


# ---------------------------------------------------------------------------
# build_resource_url — pure, no DB
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("rtype,identifier,expected", [
    ("skill", "my-skill", "/discover/skills/my-skill"),
    ("job", "daily-digest", "/discover/jobs/daily-digest"),
    ("project", "LF", "/discover/projects/LF"),
])
def test_catalog_urls_are_absolute_discovery_paths(rtype, identifier, expected):
    assert build_resource_url(rtype, identifier, "admin") == expected


def test_existing_relative_types_are_unchanged():
    # The new convention must not perturb existing ecosystem-relative paths.
    assert build_resource_url("agent", "researcher", "admin", use_slug=True) == "agent/researcher"
    assert build_resource_url("content", 42, "admin") == "content/42"
    assert build_resource_url("workflow", 7, "admin") == "workflows/7"


def test_catalog_paths_are_absolute_others_relative():
    assert build_resource_url("skill", "x", "admin").startswith("/")
    assert not build_resource_url("agent", "x", "admin").startswith("/")


# ---------------------------------------------------------------------------
# create_resource_reference — mocked DB row
# ---------------------------------------------------------------------------
def _db_returning(row):
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = row
    return db


def test_skill_reference_links_to_discovery_by_slug():
    db = _db_returning(SimpleNamespace(id=5, slug="data-cleaner", name="Data Cleaner"))
    ref = create_resource_reference("skill", 5, db, ecosystem_slug="admin")
    assert ref is not None
    assert ref.url_path == "/discover/skills/data-cleaner"
    assert ref.display_name == "Data Cleaner"
    assert ref.slug == "data-cleaner"


def test_job_reference_uses_display_name():
    db = _db_returning(SimpleNamespace(id=3, slug="daily-digest", display_name="Daily Digest"))
    ref = create_resource_reference("job", 3, db, ecosystem_slug="admin")
    assert ref.url_path == "/discover/jobs/daily-digest"
    assert ref.display_name == "Daily Digest"


def test_project_reference_links_by_key():
    db = _db_returning(SimpleNamespace(id=9, key="LF", name="LaborForge"))
    ref = create_resource_reference("project", 9, db, ecosystem_slug="admin")
    assert ref.url_path == "/discover/projects/LF"
    assert ref.display_name == "LaborForge"


def test_missing_catalog_row_returns_none():
    assert create_resource_reference("skill", 999, _db_returning(None), ecosystem_slug="admin") is None


def test_catalog_url_path_does_not_embed_ecosystem_prefix():
    # Absolute discovery path must be independent of the ecosystem slug.
    db = _db_returning(SimpleNamespace(id=5, slug="data-cleaner", name="Data Cleaner"))
    ref = create_resource_reference("skill", 5, db, ecosystem_slug="some-other-eco")
    assert ref.url_path == "/discover/skills/data-cleaner"
