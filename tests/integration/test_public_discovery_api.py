"""
Integration tests for public discovery API endpoints.

Tests the complete public browse flow, privacy boundaries,
rate limiting, and visibility controls.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from datetime import datetime, timedelta

from runtime.api import app
from modules.models import (
    Ecosystem, Agent, User, UserEcosystemMembership,
    PublicInteraction, PublicInteractionLimit
)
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
    """Create a test public ecosystem."""
    ecosystem = Ecosystem(
        name="Test Public Ecosystem",
        slug="test-public",
        description="A test ecosystem for public discovery",
        visibility="interactive",
        discoverable=True,
        indexable=False,
        verified=False,
        featured=True,
        tags=["test", "public"],
        categories=["Testing", "Demo"],
        is_active=True
    )
    db.add(ecosystem)
    db.commit()
    db.refresh(ecosystem)
    return ecosystem


@pytest.fixture
def private_ecosystem(db: Session):
    """Create a test private ecosystem."""
    ecosystem = Ecosystem(
        name="Test Private Ecosystem",
        slug="test-private",
        description="A private ecosystem that shouldn't appear publicly",
        visibility="private",
        discoverable=False,
        is_active=True
    )
    db.add(ecosystem)
    db.commit()
    db.refresh(ecosystem)
    return ecosystem


@pytest.fixture
def test_agent(db: Session, test_ecosystem):
    """Create a test public agent."""
    agent = Agent(
        name="Test Agent",
        slug="test-agent",
        ecosystem_id=test_ecosystem.id,
        provider=None,
        model=None,
        persona="A helpful test agent",
        visibility="interactive",
        chat_enabled=True,
        public_description="Test agent for public interaction",
        tags=["test", "helpful"]
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent


@pytest.fixture
def private_agent(db: Session, test_ecosystem):
    """Create a test private agent."""
    agent = Agent(
        name="Private Agent",
        slug="private-agent",
        ecosystem_id=test_ecosystem.id,
        provider=None,
        model=None,
        persona="A private agent",
        visibility="private",
        chat_enabled=False
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent


class TestPublicEcosystemBrowse:
    """Tests for public ecosystem browsing."""
    
    def test_list_public_ecosystems(self, client, test_ecosystem, private_ecosystem):
        """Test that only public ecosystems are returned."""
        response = client.get("/api/public/ecosystems")
        
        assert response.status_code == 200
        data = response.json()
        
        # Check structure
        assert "total" in data
        assert "results" in data
        assert isinstance(data["results"], list)
        
        # Verify only public ecosystem is included
        ecosystem_slugs = [eco["slug"] for eco in data["results"]]
        assert "test-public" in ecosystem_slugs
        assert "test-private" not in ecosystem_slugs
    
    def test_search_ecosystems(self, client, test_ecosystem):
        """Test ecosystem search functionality."""
        response = client.get("/api/public/ecosystems?search=Test%20Public")
        
        assert response.status_code == 200
        data = response.json()
        
        # Should find the test ecosystem
        assert data["total"] >= 1
        found = any(eco["slug"] == "test-public" for eco in data["results"])
        assert found
    
    def test_filter_by_category(self, client, test_ecosystem):
        """Test filtering ecosystems by category."""
        response = client.get("/api/public/ecosystems?category=Testing")
        
        assert response.status_code == 200
        data = response.json()
        
        # All results should have the Testing category
        for eco in data["results"]:
            assert "Testing" in eco.get("categories", [])
    
    def test_filter_by_tags(self, client, test_ecosystem):
        """Test filtering ecosystems by tags."""
        response = client.get("/api/public/ecosystems?tags=test&tags=public")
        
        assert response.status_code == 200
        data = response.json()
        
        # At least our test ecosystem should be included
        found = any(eco["slug"] == "test-public" for eco in data["results"])
        assert found
    
    def test_sort_featured(self, client, test_ecosystem):
        """Test sorting by featured status."""
        response = client.get("/api/public/ecosystems?sort_by=featured")
        
        assert response.status_code == 200
        data = response.json()
        
        # Featured ecosystems should come first
        if data["results"]:
            # Test ecosystem is featured, so it should appear
            found = any(eco["slug"] == "test-public" for eco in data["results"])
            assert found
    
    def test_pagination(self, client, test_ecosystem):
        """Test pagination works correctly."""
        # Get first page
        response1 = client.get("/api/public/ecosystems?limit=1&skip=0")
        assert response1.status_code == 200
        data1 = response1.json()
        
        # Get second page
        response2 = client.get("/api/public/ecosystems?limit=1&skip=1")
        assert response2.status_code == 200
        data2 = response2.json()
        
        # If there are 2+ ecosystems, they should be different
        if data1["total"] >= 2:
            assert data1["results"][0]["id"] != data2["results"][0]["id"]


class TestPublicEcosystemDetail:
    """Tests for public ecosystem detail view."""
    
    def test_get_public_ecosystem(self, client, test_ecosystem):
        """Test getting details of a public ecosystem."""
        response = client.get(f"/api/public/ecosystems/{test_ecosystem.slug}")
        
        assert response.status_code == 200
        data = response.json()
        
        # Verify ecosystem data
        assert data["slug"] == test_ecosystem.slug
        assert data["name"] == test_ecosystem.name
        assert data["description"] == test_ecosystem.description
        assert "can_interact" in data
        assert "can_fork" in data
        assert "can_rate" in data
    
    def test_get_private_ecosystem_fails(self, client, private_ecosystem):
        """Test that accessing private ecosystem returns 403."""
        response = client.get(f"/api/public/ecosystems/{private_ecosystem.slug}")
        
        assert response.status_code == 403
    
    def test_ecosystem_view_count_increments(self, client, db, test_ecosystem):
        """Test that view count increments on access."""
        initial_count = test_ecosystem.view_count
        
        response = client.get(f"/api/public/ecosystems/{test_ecosystem.slug}")
        assert response.status_code == 200
        
        # Refresh from DB
        db.refresh(test_ecosystem)
        assert test_ecosystem.view_count == initial_count + 1
    
    def test_ecosystem_agents_list(self, client, test_ecosystem, test_agent, private_agent):
        """Test that ecosystem detail includes public agents only."""
        response = client.get(f"/api/public/ecosystems/{test_ecosystem.slug}")
        
        assert response.status_code == 200
        data = response.json()
        
        # Should include agents
        assert "agents" in data
        agents = data["agents"]
        
        # Only public agent should be included
        agent_slugs = [a["slug"] for a in agents]
        assert "test-agent" in agent_slugs
        assert "private-agent" not in agent_slugs


class TestPublicAgentBrowse:
    """Tests for public agent browsing."""
    
    def test_list_public_agents(self, client, test_agent, private_agent):
        """Test that only public agents are returned."""
        response = client.get("/api/public/agents")
        
        assert response.status_code == 200
        data = response.json()
        
        # Verify structure
        assert "total" in data
        assert "results" in data
        
        # Only public agent should be included
        agent_slugs = [a["slug"] for a in data["results"]]
        assert "test-agent" in agent_slugs
        assert "private-agent" not in agent_slugs
    
    def test_filter_chat_enabled(self, client, test_agent):
        """Test filtering agents by chat_enabled."""
        response = client.get("/api/public/agents?chat_enabled=true")
        
        assert response.status_code == 200
        data = response.json()
        
        # All results should have chat_enabled = true
        for agent in data["results"]:
            assert agent.get("chat_enabled") is True
    
    def test_agent_detail(self, client, test_agent):
        """Test getting agent detail."""
        response = client.get(f"/api/public/agents/{test_agent.slug}")
        
        assert response.status_code == 200
        data = response.json()
        
        # Verify agent data
        assert data["slug"] == test_agent.slug
        assert data["name"] == test_agent.name
        assert data["public_description"] == test_agent.public_description
        assert "can_chat" in data
        assert "can_fork" in data
    
    def test_private_agent_detail_fails(self, client, private_agent):
        """Test that accessing private agent returns 403."""
        response = client.get(f"/api/public/agents/{private_agent.slug}")
        
        assert response.status_code == 403


class TestRateLimiting:
    """Tests for rate limiting enforcement."""
    
    def test_rate_limit_on_browse(self, client, test_ecosystem):
        """Test that rate limits are enforced on browse endpoint."""
        # Make many requests quickly (should hit rate limit)
        responses = []
        for i in range(105):  # Over the anonymous limit of 100/hour
            response = client.get("/api/public/ecosystems")
            responses.append(response)
        
        # At least one should be rate limited
        rate_limited = any(r.status_code == 429 for r in responses[-10:])
        assert rate_limited, "Rate limiting should trigger after 100 requests"
    
    def test_rate_limit_on_ecosystem_view(self, client, test_ecosystem):
        """Test rate limiting on ecosystem detail view."""
        # Make many requests to the same ecosystem
        responses = []
        for i in range(105):
            response = client.get(f"/api/public/ecosystems/{test_ecosystem.slug}")
            responses.append(response)
        
        # Should eventually hit rate limit
        rate_limited = any(r.status_code == 429 for r in responses[-10:])
        assert rate_limited
    
    def test_rate_limit_response_structure(self, client, test_ecosystem):
        """Test that rate limit response has correct structure."""
        # Trigger rate limit
        for i in range(105):
            response = client.get(f"/api/public/ecosystems/{test_ecosystem.slug}")
        
        # Check the 429 response
        if response.status_code == 429:
            data = response.json()
            assert "detail" in data
            detail = data["detail"]
            assert "error" in detail
            assert "message" in detail
            assert "retry_after" in detail or "limit_type" in detail


class TestPrivacyBoundaries:
    """Tests for privacy and visibility enforcement."""
    
    def test_private_not_discoverable(self, client, private_ecosystem):
        """Test that private ecosystems don't appear in browse."""
        response = client.get("/api/public/ecosystems")
        
        assert response.status_code == 200
        data = response.json()
        
        # Private ecosystem should not be in results
        ecosystem_ids = [eco["id"] for eco in data["results"]]
        assert private_ecosystem.id not in ecosystem_ids
    
    def test_unlisted_accessible_by_link(self, client, db):
        """Test that unlisted ecosystems are accessible via direct link."""
        # Create unlisted ecosystem
        unlisted = Ecosystem(
            name="Unlisted Ecosystem",
            slug="unlisted-test",
            description="Unlisted but accessible",
            visibility="unlisted",
            discoverable=False,  # Not in browse
            is_active=True
        )
        db.add(unlisted)
        db.commit()
        
        # Should not appear in browse
        browse_response = client.get("/api/public/ecosystems")
        browse_data = browse_response.json()
        assert not any(e["slug"] == "unlisted-test" for e in browse_data["results"])
        
        # But should be accessible directly
        detail_response = client.get("/api/public/ecosystems/unlisted-test")
        assert detail_response.status_code == 200
    
    def test_agent_inherits_ecosystem_visibility(self, client, db, private_ecosystem):
        """Test that agent visibility inherits from ecosystem."""
        # Create agent with inherit visibility
        agent = Agent(
            name="Inheriting Agent",
            slug="inherit-agent",
            ecosystem_id=private_ecosystem.id,
            provider=None,
            model=None,
            persona="Inherits ecosystem visibility",
            visibility="inherit",  # Should inherit 'private'
            chat_enabled=True
        )
        db.add(agent)
        db.commit()
        
        # Agent should not be accessible because ecosystem is private
        response = client.get("/api/public/agents/inherit-agent")
        assert response.status_code == 403


class TestAnalytics:
    """Tests for public interaction analytics."""
    
    def test_view_logged(self, client, db, test_ecosystem):
        """Test that views are logged to analytics."""
        # Count existing interactions
        initial_count = db.query(PublicInteraction).filter_by(
            resource_type="ecosystem",
            resource_id=test_ecosystem.id,
            interaction_type="view"
        ).count()
        
        # View the ecosystem
        response = client.get(f"/api/public/ecosystems/{test_ecosystem.slug}")
        assert response.status_code == 200
        
        # Should have logged the interaction
        new_count = db.query(PublicInteraction).filter_by(
            resource_type="ecosystem",
            resource_id=test_ecosystem.id,
            interaction_type="view"
        ).count()
        
        assert new_count == initial_count + 1


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


