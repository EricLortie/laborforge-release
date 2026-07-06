# Unit test conftest.py - Minimal setup for isolated unit testing
# No heavy imports - tests run in isolation with mocked dependencies

import pytest
import os
import tempfile
from unittest.mock import Mock, patch
from fastapi.testclient import TestClient

# Re-export the connection-scoped SAVEPOINT fixture so any test under
# tests/unit/ can request ``db_session`` without re-defining the
# isolation pattern. See tests/_db_isolation.py for the rationale —
# the old `SessionLocal() + try/yield/rollback` pattern silently
# leaked rows whenever a test body called `db.commit()`.
from tests._db_isolation import db_session  # noqa: F401

# Set up minimal test environment
os.environ["TEST_MODE"] = "true"

@pytest.fixture(scope="session")
def client():
    """Create a test client for the FastAPI app."""
    # Import here to ensure DATABASE_URL env var is set first
    from runtime.api import app
    return TestClient(app)

@pytest.fixture
def temp_db():
    """Create a temporary in-memory database for unit tests."""
    import sqlite3
    
    # Create in-memory database
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    
    yield conn
    
    # Cleanup
    conn.close()

@pytest.fixture
def mock_ecosystem():
    """Mock ecosystem data for unit tests."""
    return {
        'id': 1,
        'name': 'Test Ecosystem',
        'slug': 'test-ecosystem',
        'is_active': True
    }

@pytest.fixture
def mock_user():
    """Mock user data for unit tests."""
    return {
        'id': 1,
        'email': 'test@example.com',
        'username': 'testuser',
        'is_active': True,
        'is_superuser': False
    }

@pytest.fixture
def mock_agent():
    """Mock agent data for unit tests."""
    return {
        'id': 1,
        'name': 'Test Agent',
        'slug': 'test-agent',
        'ecosystem_id': 1,
        'enabled': True,
        'is_platform_agent': False,
        'confidence': 0.85,
        'memory_scope': 'all',
        'capabilities': [],
        'tools': []
    } 