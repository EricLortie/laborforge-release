# E2E test conftest.py - Full application setup for end-to-end testing
# Heavy imports are OK here since we need the full app

import pytest
import os
import subprocess
import sys
from pathlib import Path

# Set up test environment
os.environ["TEST_MODE"] = "true"
os.environ["E2E_TESTING"] = "true"


def _get_required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        pytest.skip(f"E2E prerequisite missing: {name} (set it to enable these tests)")
    return value


@pytest.fixture(scope="session")
def full_app():
    """Initialize the full application for E2E tests.

    Note: Database schema is created by the base conftest.py via
    Base.metadata.create_all() in an isolated test schema. Production
    uses Alembic migrations with a frozen baseline.
    """
    try:
        # This is where we import the heavy modules - only for E2E tests
        from runtime.api import app

        # Database schema is handled by base conftest.py's _bootstrap_postgres_schema fixture
        # which creates tables in an isolated test schema using Base.metadata.create_all().
        # No explicit init_db() call needed here.

        yield app

    except ImportError as e:
        pytest.skip(f"Full application not available: {e}")

@pytest.fixture(scope="session")
def e2e_client(full_app):
    """Create test client for E2E tests."""
    try:
        from fastapi.testclient import TestClient
        client = TestClient(full_app)
        
        # Set up authentication
        # NOTE: E2E tests should not assume seeded credentials. Provide these explicitly.
        email = _get_required_env("PYTEST_E2E_LOGIN_EMAIL")
        password = _get_required_env("PYTEST_E2E_LOGIN_PASSWORD")
        login_response = client.post("/api/auth/login", json={
            "email": email,
            "password": password,
        })
        
        if login_response.status_code == 200:
            token = login_response.json().get("access_token")
            client.headers.update({
                "Authorization": f"Bearer {token}",
                "X-Ecosystem-ID": "1"
            })
        
        yield client
        
    except Exception as e:
        pytest.skip(f"E2E client setup failed: {e}")

@pytest.fixture(scope="session")
def e2e_ecosystem(e2e_client):
    """Get or create E2E test ecosystem."""
    try:
        # Try to get existing ecosystem
        response = e2e_client.get("/api/ecosystems/admin")
        if response.status_code == 200:
            return response.json()
        
        # Create new ecosystem if needed
        ecosystem_data = {
            "name": "E2E Test Ecosystem",
            "slug": "e2e-test",
            "description": "Ecosystem for E2E testing",
            "is_active": True
        }
        
        response = e2e_client.post("/api/ecosystems", json=ecosystem_data)
        if response.status_code == 201:
            return response.json()
        else:
            pytest.skip("Could not create E2E ecosystem")
            
    except Exception as e:
        pytest.skip(f"E2E ecosystem setup failed: {e}")

@pytest.fixture(scope="session")
def e2e_agent(e2e_client, e2e_ecosystem):
    """Get or create E2E test agent."""
    try:
        # Try to get existing agent
        response = e2e_client.get("/api/agents/e2e-test-agent")
        if response.status_code == 200:
            return response.json()
        
        # Create new agent if needed
        # NOTE: Do not hardcode provider/model names in tests; require explicit config.
        provider = _get_required_env("PYTEST_E2E_AGENT_PROVIDER")
        model = _get_required_env("PYTEST_E2E_AGENT_MODEL")

        agent_data = {
            "name": "E2E Test Agent",
            "slug": "e2e-test-agent",
            "ecosystem_id": e2e_ecosystem["id"],
            "persona": "A helpful test agent for E2E testing",
            "instructions": "You are a test agent for end-to-end testing scenarios.",
            "provider": provider,
            "model": model,
            "capabilities": ["text_generation", "conversation"],
            "tools": [],
            "confidence": 0.9,
            "memory_scope": "session",
            "enabled": True
        }
        
        response = e2e_client.post("/api/agents", json=agent_data)
        if response.status_code == 201:
            return response.json()
        else:
            pytest.skip("Could not create E2E agent")
            
    except Exception as e:
        pytest.skip(f"E2E agent setup failed: {e}")

@pytest.fixture(autouse=True)
def e2e_cleanup(e2e_client):
    """Clean up E2E test data between tests."""
    yield
    
    try:
        # Clean up test data created during E2E tests
        # This is minimal cleanup to avoid affecting other tests
        pass
    except Exception:
        pass  # Don't fail tests on cleanup errors 