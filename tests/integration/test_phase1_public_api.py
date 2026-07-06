"""
Integration tests for Phase 1: Public Discovery API

Tests the /api/public endpoints for ecosystem and agent discovery.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from modules.models import Ecosystem, Agent


@pytest.fixture(scope="module")
def test_client():
    """Create a test client for the API."""
    from runtime.api import app
    return TestClient(app)


@pytest.fixture(scope="function")
def db_session():
    """Schema-isolated DB session for fixture data.

    Uses the migration-managed test schema configured by tests/conftest.py
    (via DATABASE_URL) — never Base.metadata.create_all/drop_all. That pattern
    both violates the migration contract (pgvector / generated columns / RLS
    are migration-only) and cannot DROP the agents<->ecosystems FK cycle
    (raises CircularDependencyError). Fixtures use fixed slugs, so we purge
    them on entry and exit to keep repeated runs idempotent.
    """
    import os
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL not set - ensure tests/conftest.py ran first")

    eng = create_engine(database_url)
    db = sessionmaker(bind=eng)()

    def _purge():
        from modules.models import Agent, Ecosystem
        # Agents first (FK -> ecosystems), then the ecosystems.
        db.query(Agent).filter(
            Agent.slug.in_(["test-public-agent"])
        ).delete(synchronize_session=False)
        db.query(Ecosystem).filter(
            Ecosystem.slug.in_(["test-public", "test-private", "test-unlisted"])
        ).delete(synchronize_session=False)
        db.commit()

    try:
        _purge()
    except Exception:
        db.rollback()

    try:
        yield db
    finally:
        try:
            _purge()
        except Exception:
            db.rollback()
        db.close()
        eng.dispose()


@pytest.fixture
def public_ecosystem(db_session):
    """A discoverable, publicly-viewable ecosystem.

    Field mapping from the pre-refactor model: visibility="community" ->
    access_level="public"; discoverable=True -> listed=True; fork_enabled=True
    -> fork_policy="open". is_active is required (the discovery filter excludes
    inactive ecosystems).
    """
    ecosystem = Ecosystem(
        name="Test Public Ecosystem",
        slug="test-public",
        description="A test public ecosystem",
        access_level="public",
        listed=True,
        indexable=True,
        fork_policy="open",
        is_active=True,
        tags=["test", "public"],
        categories=["testing"]
    )
    db_session.add(ecosystem)
    db_session.commit()
    db_session.refresh(ecosystem)
    return ecosystem


@pytest.fixture
def private_ecosystem(db_session):
    """A private ecosystem: not discoverable, direct access denied (403)."""
    ecosystem = Ecosystem(
        name="Test Private Ecosystem",
        slug="test-private",
        description="A test private ecosystem",
        access_level="private",
        listed=False,
        is_active=True,
    )
    db_session.add(ecosystem)
    db_session.commit()
    db_session.refresh(ecosystem)
    return ecosystem


@pytest.fixture
def unlisted_ecosystem(db_session):
    """An unlisted ecosystem: not discoverable, but reachable via direct link.

    access_level="direct_link" grants slug access without listing; listed=False
    keeps it out of the browse/search results.
    """
    ecosystem = Ecosystem(
        name="Test Unlisted Ecosystem",
        slug="test-unlisted",
        description="A test unlisted ecosystem",
        access_level="direct_link",
        listed=False,
        is_active=True,
    )
    db_session.add(ecosystem)
    db_session.commit()
    db_session.refresh(ecosystem)
    return ecosystem


@pytest.fixture
def public_agent(db_session, public_ecosystem):
    """A discoverable, chat-enabled public agent in the public ecosystem.

    Field mapping: visibility="community" -> access_level="public";
    chat_enabled=True -> chat_policy="open"; fork_enabled=True ->
    fork_policy="open". enabled (synonym of is_active) is required for
    discovery, listed=True puts it in browse results.
    """
    agent = Agent(
        name="Test Public Agent",
        slug="test-public-agent",
        persona="A helpful test agent",
        ecosystem_id=public_ecosystem.id,
        access_level="public",
        listed=True,
        chat_policy="open",
        fork_policy="open",
        enabled=True,
        public_description="This is a public test agent",
        tags=["test", "helpful"]
    )
    db_session.add(agent)
    db_session.commit()
    db_session.refresh(agent)
    return agent


class TestPublicEcosystemDiscovery:
    """Test public ecosystem discovery endpoints."""
    
    def test_get_public_ecosystems(self, test_client, public_ecosystem, private_ecosystem):
        """Test getting list of public ecosystems."""
        response = test_client.get("/api/public/ecosystems")
        
        assert response.status_code == 200
        data = response.json()
        
        assert "results" in data
        assert "total" in data
        assert data["total"] >= 1
        
        # Should include public ecosystem
        slugs = [eco["slug"] for eco in data["results"]]
        assert "test-public" in slugs
        
        # Should NOT include private ecosystem
        assert "test-private" not in slugs
    
    def test_get_public_ecosystems_with_filtering(self, test_client, public_ecosystem):
        """Test filtering ecosystems by tags and categories."""
        # Filter by tag
        response = test_client.get("/api/public/ecosystems?tags=test")
        assert response.status_code == 200
        data = response.json()
        assert len(data["results"]) >= 1
        
        # Filter by category
        response = test_client.get("/api/public/ecosystems?category=testing")
        assert response.status_code == 200
        data = response.json()
        assert len(data["results"]) >= 1
    
    def test_get_public_ecosystems_with_search(self, test_client, public_ecosystem):
        """Test searching ecosystems by name/description."""
        response = test_client.get("/api/public/ecosystems?search=test")
        
        assert response.status_code == 200
        data = response.json()
        assert len(data["results"]) >= 1
    
    def test_get_public_ecosystems_sorting(self, test_client, public_ecosystem):
        """Test different sorting options."""
        # Test recent sorting
        response = test_client.get("/api/public/ecosystems?sort_by=recent")
        assert response.status_code == 200
        
        # Test alphabetical sorting
        response = test_client.get("/api/public/ecosystems?sort_by=alphabetical")
        assert response.status_code == 200
        
        # Test popular sorting
        response = test_client.get("/api/public/ecosystems?sort_by=popular")
        assert response.status_code == 200
    
    def test_get_public_ecosystems_pagination(self, test_client, public_ecosystem):
        """Test pagination parameters."""
        response = test_client.get("/api/public/ecosystems?skip=0&limit=10")
        
        assert response.status_code == 200
        data = response.json()
        assert "skip" in data
        assert "limit" in data
        assert data["skip"] == 0
        assert data["limit"] == 10


class TestPublicEcosystemDetail:
    """Test public ecosystem detail endpoint."""
    
    def test_get_public_ecosystem_by_slug(self, test_client, public_ecosystem):
        """Test getting a specific public ecosystem."""
        response = test_client.get(f"/api/public/ecosystems/{public_ecosystem.slug}")
        
        assert response.status_code == 200
        data = response.json()
        
        assert data["slug"] == public_ecosystem.slug
        assert data["name"] == public_ecosystem.name
        assert "description" in data
        assert "visibility" in data
    
    def test_get_private_ecosystem_fails(self, test_client, private_ecosystem):
        """Test that accessing private ecosystem returns 403."""
        response = test_client.get(f"/api/public/ecosystems/{private_ecosystem.slug}")
        
        assert response.status_code == 403
    
    def test_get_unlisted_ecosystem_accessible(self, test_client, unlisted_ecosystem):
        """Test that unlisted ecosystems are accessible via direct link."""
        response = test_client.get(f"/api/public/ecosystems/{unlisted_ecosystem.slug}")
        
        assert response.status_code == 200
        data = response.json()
        assert data["slug"] == unlisted_ecosystem.slug
    
    def test_get_ecosystem_increments_view_count(self, test_client, public_ecosystem, db_session):
        """Test that viewing an ecosystem increments its view count."""
        initial_views = public_ecosystem.view_count
        
        response = test_client.get(f"/api/public/ecosystems/{public_ecosystem.slug}")
        assert response.status_code == 200
        
        # Refresh from database
        db_session.refresh(public_ecosystem)
        assert public_ecosystem.view_count > initial_views
    
    def test_get_ecosystem_includes_agents(self, test_client, public_ecosystem, public_agent):
        """Test that ecosystem detail includes public agents."""
        response = test_client.get(f"/api/public/ecosystems/{public_ecosystem.slug}")
        
        assert response.status_code == 200
        data = response.json()
        
        if "agents" in data:
            assert len(data["agents"]) >= 1
            agent_slugs = [agent["slug"] for agent in data["agents"]]
            assert "test-public-agent" in agent_slugs


class TestPublicAgentDiscovery:
    """Test public agent discovery endpoints."""
    
    def test_get_public_agents(self, test_client, public_agent):
        """Test getting list of public agents."""
        response = test_client.get("/api/public/agents")
        
        assert response.status_code == 200
        data = response.json()
        
        assert "results" in data
        assert "total" in data
        assert len(data["results"]) >= 1
    
    def test_get_public_agents_with_filtering(self, test_client, public_agent):
        """Test filtering agents by tags and chat availability."""
        # Filter by chat_enabled
        response = test_client.get("/api/public/agents?chat_enabled=true")
        assert response.status_code == 200
        data = response.json()
        assert len(data["results"]) >= 1
        
        # Filter by tags
        response = test_client.get("/api/public/agents?tags=test")
        assert response.status_code == 200
        data = response.json()
        assert len(data["results"]) >= 1
    
    def test_get_public_agents_with_search(self, test_client, public_agent):
        """Test searching agents by name/description."""
        response = test_client.get("/api/public/agents?search=helpful")
        
        assert response.status_code == 200
        data = response.json()
        assert len(data["results"]) >= 1
    
    def test_get_agent_by_slug(self, test_client, public_agent):
        """Test getting a specific public agent."""
        response = test_client.get(f"/api/public/agents/{public_agent.slug}")
        
        assert response.status_code == 200
        data = response.json()
        
        assert data["slug"] == public_agent.slug
        assert data["name"] == public_agent.name
        assert "public_description" in data
        assert "chat_enabled" in data
    
    def test_get_agent_increments_view_count(self, test_client, public_agent, db_session):
        """Test that viewing an agent increments its view count."""
        initial_views = public_agent.view_count
        
        response = test_client.get(f"/api/public/agents/{public_agent.slug}")
        assert response.status_code == 200
        
        # Refresh from database
        db_session.refresh(public_agent)
        assert public_agent.view_count > initial_views


class TestPublicCategoriesAndTags:
    """Test category and tag endpoints."""
    
    def test_get_categories(self, test_client, public_ecosystem):
        """Test getting list of available categories."""
        response = test_client.get("/api/public/categories")
        
        assert response.status_code == 200
        data = response.json()
        
        assert "categories" in data
        assert isinstance(data["categories"], list)
        assert "testing" in data["categories"]
    
    def test_get_tags(self, test_client, public_ecosystem):
        """Test getting list of available tags."""
        response = test_client.get("/api/public/tags")
        
        assert response.status_code == 200
        data = response.json()
        
        assert "tags" in data
        assert isinstance(data["tags"], list)


class TestPublicStats:
    """Test public statistics endpoint."""

    def test_get_public_stats(self, test_client, public_ecosystem, public_agent):
        """Test getting public platform statistics (snapshot-first structured payload)."""
        response = test_client.get("/api/public/stats")

        assert response.status_code == 200
        data = response.json()

        assert "entities" in data or "_flat" in data
        assert "_meta" in data
        assert data["_meta"].get("source") in ("snapshot", "live")
        if "entities" in data:
            assert isinstance(data["entities"].get("agents", 0), int)
            assert data["entities"].get("agents", 0) >= 1


class TestPermissionEnforcement:
    """Test that permissions are properly enforced."""
    
    def test_private_not_in_discovery(self, test_client, private_ecosystem):
        """Test that private ecosystems don't appear in discovery."""
        response = test_client.get("/api/public/ecosystems")
        
        assert response.status_code == 200
        data = response.json()
        
        slugs = [eco["slug"] for eco in data["results"]]
        assert private_ecosystem.slug not in slugs
    
    def test_private_direct_access_denied(self, test_client, private_ecosystem):
        """Test that private ecosystems cannot be accessed directly."""
        response = test_client.get(f"/api/public/ecosystems/{private_ecosystem.slug}")
        
        assert response.status_code == 403
    
    def test_unlisted_not_in_discovery(self, test_client, unlisted_ecosystem):
        """Test that unlisted ecosystems don't appear in discovery."""
        response = test_client.get("/api/public/ecosystems")
        
        assert response.status_code == 200
        data = response.json()
        
        slugs = [eco["slug"] for eco in data["results"]]
        assert unlisted_ecosystem.slug not in slugs
    
    def test_unlisted_direct_access_allowed(self, test_client, unlisted_ecosystem):
        """Test that unlisted ecosystems can be accessed via direct link."""
        response = test_client.get(f"/api/public/ecosystems/{unlisted_ecosystem.slug}")
        
        assert response.status_code == 200

