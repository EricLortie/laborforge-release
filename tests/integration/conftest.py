# Integration test conftest.py - Component-specific setup
#
# NOTE:
# Base `tests/conftest.py` configures Postgres schema isolation by default.
# This file properly uses the isolated schema and cleans up test data.

import os
from typing import Optional

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Set up test environment
os.environ["TEST_MODE"] = "true"

# Track entities created during test session for cleanup
_created_ecosystem_id: Optional[int] = None
_created_user_id: Optional[int] = None
_created_agent_ids: list = []


def _get_test_database_session():
    """
    Create a database session using the test-configured DATABASE_URL.

    This ensures we use the schema-isolated connection configured by
    the base conftest.py, NOT the application's default SessionLocal.
    """
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL not set - ensure tests/conftest.py ran first")

    engine = create_engine(database_url)
    Session = sessionmaker(bind=engine)
    return Session()


@pytest.fixture(scope="session")
def database_session():
    """Create database session for integration tests using schema isolation."""
    session = _get_test_database_session()
    yield session

    # Cleanup: remove test entities created during this session
    _cleanup_test_data(session)
    session.close()


def _cleanup_test_data(session):
    """Remove test entities created during this test session."""
    global _created_ecosystem_id, _created_user_id, _created_agent_ids

    try:
        from modules.models import Agent, User, UserEcosystemMembership, Ecosystem, Conversation

        # Clean up agents first (due to foreign key constraints)
        if _created_agent_ids:
            # Delete conversations for these agents
            session.query(Conversation).filter(
                Conversation.agent_id.in_(_created_agent_ids)
            ).delete(synchronize_session=False)

            # Delete the agents
            session.query(Agent).filter(
                Agent.id.in_(_created_agent_ids)
            ).delete(synchronize_session=False)

        # Clean up user memberships and user
        if _created_user_id:
            session.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.user_id == _created_user_id
            ).delete(synchronize_session=False)
            session.query(User).filter(
                User.id == _created_user_id
            ).delete(synchronize_session=False)

        # Clean up ecosystem last
        if _created_ecosystem_id:
            # Delete any remaining agents in this ecosystem
            session.query(Agent).filter(
                Agent.ecosystem_id == _created_ecosystem_id
            ).delete(synchronize_session=False)

            # Delete the ecosystem
            session.query(Ecosystem).filter(
                Ecosystem.id == _created_ecosystem_id
            ).delete(synchronize_session=False)

        session.commit()

    except Exception as e:
        # Log but don't fail - cleanup is best-effort
        print(f"Warning: test data cleanup failed: {e}")
        try:
            session.rollback()
        except Exception:
            pass


@pytest.fixture(scope="session")
def test_ecosystem(database_session):
    """Create test ecosystem for integration tests."""
    global _created_ecosystem_id

    try:
        from modules.models import Ecosystem

        # Check if test ecosystem exists (from a previous failed run)
        ecosystem = database_session.query(Ecosystem).filter(
            Ecosystem.slug == "test-integration"
        ).first()

        if not ecosystem:
            ecosystem = Ecosystem(
                name="Test Integration Ecosystem",
                slug="test-integration",
                description="Ecosystem for integration tests",
                is_active=True
            )
            database_session.add(ecosystem)
            database_session.commit()
            database_session.refresh(ecosystem)
            _created_ecosystem_id = ecosystem.id
        else:
            # Reuse existing but track for potential cleanup
            _created_ecosystem_id = ecosystem.id

        yield ecosystem

    except ImportError:
        pytest.skip("Models not available")


@pytest.fixture(scope="session")
def test_user(database_session, test_ecosystem):
    """Create test user for integration tests."""
    global _created_user_id

    try:
        from modules.models import User, UserEcosystemMembership
        from modules.api.auth import pwd_context

        # Check if test user exists
        user = database_session.query(User).filter(
            User.email == "integration@test.com"
        ).first()

        if not user:
            user = User(
                email="integration@test.com",
                username="integration_user",
                hashed_password=pwd_context.hash("testpassword123"),
                is_active=True,
                is_superuser=True  # Superuser to avoid permission issues in tests
            )
            database_session.add(user)
            database_session.commit()
            database_session.refresh(user)
            _created_user_id = user.id

            # Add ecosystem membership
            membership = UserEcosystemMembership(
                user_id=user.id,
                ecosystem_id=test_ecosystem.id,
                role="admin"
            )
            database_session.add(membership)
            database_session.commit()
        else:
            # Ensure password is set for existing user
            _created_user_id = user.id
            if not user.hashed_password:
                user.hashed_password = pwd_context.hash("testpassword123")
                database_session.commit()

        yield user

    except ImportError:
        pytest.skip("Models not available")


@pytest.fixture
def api_client():
    """Create API client for integration tests."""
    try:
        from fastapi.testclient import TestClient
        from modules.api.agents import router as agents_router

        # Create minimal app with just the router we need
        from fastapi import FastAPI
        app = FastAPI()
        app.include_router(agents_router)

        return TestClient(app)

    except ImportError:
        pytest.skip("FastAPI modules not available")


@pytest.fixture
def client(test_ecosystem, test_user, database_session):
    """
    Full FastAPI app client for integration tests.

    Prefer this over `api_client` when exercising multiple routers (auth + jobs + agents, etc.).
    This fixture authenticates the test user and includes the auth token in all requests.
    """
    try:
        from fastapi.testclient import TestClient
        from runtime.api import app as main_app

        c = TestClient(main_app)

        # Most API routes require an explicit ecosystem context. In the browser this is injected
        # by the frontend API client. In integration tests we provide a default.
        #
        # Special case: reset smoke runs against the real seeded DB; admin ecosystem is always ID=1.
        reset_smoke = os.getenv("LABORFORGE_RESET_SMOKE", "").strip().lower() in ("1", "true", "yes", "on")
        eco_id = 1 if reset_smoke else int(getattr(test_ecosystem, "id", 1))
        c.headers.update({"X-Ecosystem-ID": str(eco_id)})

        # Authenticate the test user and add Authorization header
        # For reset smoke tests, use the seeded admin user; otherwise use test_user
        if reset_smoke:
            # Use seeded admin credentials (admin@laborforge.io / admin)
            login_resp = c.post("/api/auth/login", json={
                "email": "admin@laborforge.io",
                "password": "admin"
            })
        else:
            # For isolated tests, ensure test_user has a password and authenticate
            from modules.api.auth import pwd_context
            from modules.models import User

            # Set a known password on test_user if not already set
            user = database_session.query(User).filter(User.id == test_user.id).first()
            if user and not user.hashed_password:
                user.hashed_password = pwd_context.hash("testpassword123")
                database_session.commit()

            login_resp = c.post("/api/auth/login", json={
                "email": test_user.email,
                "password": "testpassword123"
            })

        if login_resp.status_code == 200:
            token = login_resp.json().get("access_token")
            if token:
                c.headers.update({"Authorization": f"Bearer {token}"})

        return c
    except ImportError:
        pytest.skip("FastAPI runtime app not available")


@pytest.fixture
def anonymous_client(test_ecosystem):
    """
    Full FastAPI app client without authentication (guest / anonymous).

    Use for public endpoints that must not send a bearer token or session cookie.
    """
    try:
        from fastapi.testclient import TestClient
        from runtime.api import app as main_app

        c = TestClient(main_app)
        reset_smoke = os.getenv("LABORFORGE_RESET_SMOKE", "").strip().lower() in ("1", "true", "yes", "on")
        eco_id = 1 if reset_smoke else int(getattr(test_ecosystem, "id", 1))
        c.headers.update({"X-Ecosystem-ID": str(eco_id)})
        return c
    except ImportError:
        pytest.skip("FastAPI runtime app not available")


@pytest.fixture
def agent_payload(test_ecosystem):
    """
    Provide a valid agent creation payload for tests.

    Uses TEST_MODE stub provider to avoid real LLM calls during tests.
    """
    import uuid
    unique_id = uuid.uuid4().hex[:8]
    return {
        "name": f"Test Agent {unique_id}",
        "slug": f"test-agent-{unique_id}",
        "ecosystem_id": test_ecosystem.id,
        "description": "Agent created for integration testing",
        "system_prompt": "You are a helpful test assistant.",
        "provider": "openai",  # Will be stubbed in TEST_MODE
        "model": "gpt-4o",
        "is_active": True,
    }


def track_created_agent(agent_id: int):
    """Track an agent created during tests for cleanup."""
    global _created_agent_ids
    if agent_id not in _created_agent_ids:
        _created_agent_ids.append(agent_id)


@pytest.fixture
def track_agent():
    """Fixture to track agents created during tests."""
    return track_created_agent
