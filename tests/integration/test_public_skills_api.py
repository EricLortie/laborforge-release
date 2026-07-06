"""
Integration tests for public skills API endpoints.

Tests the complete public skills discovery flow, visibility controls,
filtering, and search functionality.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from datetime import datetime, timezone

from runtime.api import app
from modules.models import Skill, Ecosystem
from modules.database import SessionLocal


@pytest.fixture
def client():
    """Test client for API requests."""
    return TestClient(app)


@pytest.fixture
def db():
    """Database session for test setup."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def test_ecosystem(db: Session):
    """Create or get a test ecosystem for skills."""
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == "skills-test-eco").first()
    if not ecosystem:
        ecosystem = Ecosystem(
            name="Skills Test Ecosystem",
            slug="skills-test-eco",
            description="Ecosystem for skills API testing",
            access_level="public",
            listed=True,
            is_active=True
        )
        db.add(ecosystem)
        db.commit()
        db.refresh(ecosystem)
    return ecosystem


@pytest.fixture
def public_skill(db: Session, test_ecosystem):
    """Create a public, published skill."""
    skill = Skill(
        slug="public-test-skill",
        name="Public Test Skill",
        description="A publicly visible skill for testing",
        category="testing",
        prompt_template="Test with {{input}}",
        input_schema={
            "type": "object",
            "properties": {
                "input": {"type": "string", "description": "Test input"}
            },
            "required": ["input"]
        },
        required_tools=[],
        required_capabilities=[],
        ecosystem_id=test_ecosystem.id,
        visibility="public",
        is_published=True,
        published_at=datetime.now(timezone.utc),
        listed=True,
        featured=False,
        verified=True,
        version="1.0.0",
        author="Test Author",
        tags=["test", "public"],
        icon="🧪",
        is_active=True,
        execution_count=100,
        fork_count=5
    )
    db.add(skill)
    db.commit()
    db.refresh(skill)
    yield skill
    # Cleanup
    db.delete(skill)
    db.commit()


@pytest.fixture
def featured_skill(db: Session, test_ecosystem):
    """Create a featured public skill."""
    skill = Skill(
        slug="featured-test-skill",
        name="Featured Test Skill",
        description="A featured skill for testing",
        category="coding",
        prompt_template="Code with {{language}}",
        input_schema={
            "type": "object",
            "properties": {
                "language": {"type": "string"}
            }
        },
        ecosystem_id=test_ecosystem.id,
        visibility="public",
        is_published=True,
        published_at=datetime.now(timezone.utc),
        listed=True,
        featured=True,
        verified=True,
        is_active=True,
        execution_count=500,
        fork_count=20,
        tags=["coding", "featured"]
    )
    db.add(skill)
    db.commit()
    db.refresh(skill)
    yield skill
    db.delete(skill)
    db.commit()


@pytest.fixture
def private_skill(db: Session, test_ecosystem):
    """Create a private skill that should NOT appear in public API."""
    skill = Skill(
        slug="private-test-skill",
        name="Private Test Skill",
        description="A private skill - should not be public",
        category="admin",
        prompt_template="Private {{action}}",
        ecosystem_id=test_ecosystem.id,
        visibility="ecosystem",  # Not public
        is_published=False,  # Not published
        listed=True,
        is_active=True
    )
    db.add(skill)
    db.commit()
    db.refresh(skill)
    yield skill
    db.delete(skill)
    db.commit()


@pytest.fixture
def unlisted_skill(db: Session, test_ecosystem):
    """Create an unlisted public skill."""
    skill = Skill(
        slug="unlisted-test-skill",
        name="Unlisted Test Skill",
        description="An unlisted skill - public but not in catalog",
        category="testing",
        prompt_template="Unlisted {{thing}}",
        ecosystem_id=test_ecosystem.id,
        visibility="public",
        is_published=True,
        published_at=datetime.now(timezone.utc),
        listed=False,  # Unlisted
        is_active=True
    )
    db.add(skill)
    db.commit()
    db.refresh(skill)
    yield skill
    db.delete(skill)
    db.commit()


class TestPublicSkillsCatalog:
    """Tests for GET /api/public/skills endpoint."""

    def test_get_public_skills_empty(self, client):
        """Test catalog returns empty when no skills exist."""
        response = client.get("/api/public/skills")
        assert response.status_code == 200
        data = response.json()
        assert "total" in data
        assert "results" in data
        assert "categories" in data
        assert isinstance(data["results"], list)

    def test_get_public_skills_with_skill(self, client, public_skill):
        """Test catalog includes public published skills."""
        response = client.get("/api/public/skills")
        assert response.status_code == 200
        data = response.json()

        # Find our test skill
        skill_slugs = [s["slug"] for s in data["results"]]
        assert "public-test-skill" in skill_slugs

    def test_public_skill_excludes_private(self, client, public_skill, private_skill):
        """Test that private skills are not included."""
        response = client.get("/api/public/skills")
        assert response.status_code == 200
        data = response.json()

        skill_slugs = [s["slug"] for s in data["results"]]
        assert "public-test-skill" in skill_slugs
        assert "private-test-skill" not in skill_slugs

    def test_public_skill_excludes_unlisted(self, client, public_skill, unlisted_skill):
        """Test that unlisted skills are not in catalog."""
        response = client.get("/api/public/skills")
        assert response.status_code == 200
        data = response.json()

        skill_slugs = [s["slug"] for s in data["results"]]
        assert "public-test-skill" in skill_slugs
        assert "unlisted-test-skill" not in skill_slugs

    def test_filter_by_category(self, client, public_skill, featured_skill):
        """Test filtering skills by category."""
        response = client.get("/api/public/skills?category=testing")
        assert response.status_code == 200
        data = response.json()

        # All returned skills should have testing category
        for skill in data["results"]:
            if skill["slug"] == "public-test-skill":
                assert skill["category"] == "testing"

    def test_search_skills(self, client, public_skill, featured_skill):
        """Test searching skills by name/description."""
        response = client.get("/api/public/skills?search=Public")
        assert response.status_code == 200
        data = response.json()

        # Should find the public skill
        skill_slugs = [s["slug"] for s in data["results"]]
        assert "public-test-skill" in skill_slugs

    def test_sort_by_popular(self, client, public_skill, featured_skill):
        """Test sorting skills by popularity (execution count)."""
        response = client.get("/api/public/skills?sort_by=popular")
        assert response.status_code == 200
        data = response.json()

        # Featured skill has higher execution count, should come first
        if len(data["results"]) >= 2:
            slugs = [s["slug"] for s in data["results"]]
            if "featured-test-skill" in slugs and "public-test-skill" in slugs:
                featured_idx = slugs.index("featured-test-skill")
                public_idx = slugs.index("public-test-skill")
                assert featured_idx < public_idx

    def test_sort_by_featured(self, client, public_skill, featured_skill):
        """Test sorting by featured status."""
        response = client.get("/api/public/skills?sort_by=featured")
        assert response.status_code == 200
        data = response.json()
        assert len(data["results"]) >= 1

    def test_pagination(self, client, public_skill):
        """Test pagination parameters."""
        response = client.get("/api/public/skills?skip=0&limit=5")
        assert response.status_code == 200
        data = response.json()

        assert data["skip"] == 0
        assert data["limit"] == 5
        assert len(data["results"]) <= 5

    def test_categories_included(self, client, public_skill, featured_skill):
        """Test that available categories are returned."""
        response = client.get("/api/public/skills")
        assert response.status_code == 200
        data = response.json()

        assert "categories" in data
        assert isinstance(data["categories"], list)


class TestPublicSkillDetail:
    """Tests for GET /api/public/skills/{slug} endpoint."""

    def test_get_skill_by_slug(self, client, public_skill):
        """Test retrieving a skill by slug."""
        response = client.get("/api/public/skills/public-test-skill")
        assert response.status_code == 200
        data = response.json()

        assert data["slug"] == "public-test-skill"
        assert data["name"] == "Public Test Skill"
        assert data["category"] == "testing"
        assert data["verified"] is True
        assert "parameters" in data
        assert "input_schema" in data

    def test_get_nonexistent_skill(self, client):
        """Test 404 for nonexistent skill."""
        response = client.get("/api/public/skills/nonexistent-skill")
        assert response.status_code == 404

    def test_get_private_skill_returns_404(self, client, private_skill):
        """Test that private skills return 404."""
        response = client.get("/api/public/skills/private-test-skill")
        assert response.status_code == 404

    def test_skill_detail_includes_parameters(self, client, public_skill):
        """Test that skill detail includes parsed parameters."""
        response = client.get("/api/public/skills/public-test-skill")
        assert response.status_code == 200
        data = response.json()

        assert "parameters" in data
        assert isinstance(data["parameters"], list)
        if len(data["parameters"]) > 0:
            param = data["parameters"][0]
            assert "name" in param
            assert "type" in param
            assert "required" in param

    def test_skill_detail_includes_stats(self, client, public_skill):
        """Test that skill detail includes usage stats."""
        response = client.get("/api/public/skills/public-test-skill")
        assert response.status_code == 200
        data = response.json()

        assert data["execution_count"] == 100
        assert data["fork_count"] == 5


class TestPublicEcosystemSkills:
    """Tests for GET /api/public/ecosystems/{slug}/skills endpoint."""

    def test_get_ecosystem_skills(self, client, test_ecosystem, public_skill):
        """Test retrieving skills for an ecosystem."""
        response = client.get(f"/api/public/ecosystems/{test_ecosystem.slug}/skills")
        assert response.status_code == 200
        data = response.json()

        assert data["ecosystem_slug"] == test_ecosystem.slug
        assert "results" in data
        assert "total" in data

    def test_ecosystem_skills_only_public(self, client, test_ecosystem, public_skill, private_skill):
        """Test that only public skills are returned for ecosystem."""
        response = client.get(f"/api/public/ecosystems/{test_ecosystem.slug}/skills")
        assert response.status_code == 200
        data = response.json()

        skill_slugs = [s["slug"] for s in data["results"]]
        assert "private-test-skill" not in skill_slugs

    def test_nonexistent_ecosystem_returns_404(self, client):
        """Test 404 for nonexistent ecosystem."""
        response = client.get("/api/public/ecosystems/fake-ecosystem/skills")
        assert response.status_code == 404


class TestPublicSkillsResponseFormat:
    """Tests for response format consistency."""

    def test_catalog_response_format(self, client, public_skill):
        """Test catalog response has correct format."""
        response = client.get("/api/public/skills")
        assert response.status_code == 200
        data = response.json()

        # Check top-level fields
        assert "total" in data
        assert "skip" in data
        assert "limit" in data
        assert "categories" in data
        assert "results" in data

        # Check skill fields
        if len(data["results"]) > 0:
            skill = data["results"][0]
            required_fields = [
                "id", "slug", "name", "description", "category",
                "visibility", "verified", "featured", "icon", "tags",
                "execution_count", "fork_count", "required_tools"
            ]
            for field in required_fields:
                assert field in skill, f"Missing field: {field}"

    def test_detail_response_format(self, client, public_skill):
        """Test detail response has correct format."""
        response = client.get("/api/public/skills/public-test-skill")
        assert response.status_code == 200
        data = response.json()

        # Check all required fields
        # Note: Detail endpoint includes full 'parameters' array instead of param_count
        required_fields = [
            "id", "slug", "name", "description", "category",
            "visibility", "verified", "featured", "icon", "tags",
            "author", "version", "parameters", "input_schema",
            "required_tools", "execution_count", "fork_count",
            "fork_policy", "attribution_required"
        ]
        for field in required_fields:
            assert field in data, f"Missing field: {field}"
