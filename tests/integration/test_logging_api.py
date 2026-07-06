"""
Integration tests for the refactored logging API endpoints.

These tests verify the database-backed logging endpoints work correctly.
All logging now goes through PostgreSQL via DatabaseHandler - no file-based logging.

Endpoints tested:
- GET /api/logging/tenant/{ecosystem_id}/errors/summary
- GET /api/logging/tenant/{ecosystem_id}/errors/{log_id}/details
- GET /api/logging/tenant/{ecosystem_id}/errors/trends
- GET /api/logging/tenant/{ecosystem_id}/errors/actionable
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient


def _create_test_user_and_ecosystem(db):
    """Create a test user and ecosystem for logging tests."""
    from modules.models import User, Ecosystem, UserEcosystemMembership
    from modules.api.auth import pwd_context

    user_email = f"logging-test-{uuid.uuid4().hex[:8]}@test.local"
    eco_slug = f"logging-test-eco-{uuid.uuid4().hex[:8]}"

    eco = Ecosystem(
        name="Logging Test Ecosystem",
        slug=eco_slug,
        is_active=True
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)

    user = User(
        email=user_email,
        username=f"logging_test_{uuid.uuid4().hex[:8]}",
        hashed_password=pwd_context.hash("password"),
        is_active=True,
        is_superuser=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    membership = UserEcosystemMembership(
        user_id=user.id,
        ecosystem_id=eco.id,
        role="admin"
    )
    db.add(membership)
    db.commit()

    return user, eco, user_email


def _create_test_log_entries(db, ecosystem_id: int):
    """Create test log entries in the database."""
    from modules.models import LogEntry, DetailedLogContext

    log_ids = []
    now = datetime.now(timezone.utc)

    # Create various error log entries
    test_logs = [
        {
            "log_id": str(uuid.uuid4()),
            "timestamp": now - timedelta(hours=1),
            "level": 40,  # ERROR
            "message": "Database connection failed",
            "logger": "test.database",
            "category": "database",
            "severity": "critical",
            "error_type": "database_error",
            "ecosystem_id": ecosystem_id,
            "log_scope": "ecosystem",
            "is_retryable": True,
        },
        {
            "log_id": str(uuid.uuid4()),
            "timestamp": now - timedelta(hours=2),
            "level": 40,  # ERROR
            "message": "External API timeout",
            "logger": "test.api",
            "category": "api",
            "severity": "high",
            "error_type": "external_api_error",
            "ecosystem_id": ecosystem_id,
            "log_scope": "ecosystem",
            "is_retryable": True,
        },
        {
            "log_id": str(uuid.uuid4()),
            "timestamp": now - timedelta(hours=3),
            "level": 40,  # ERROR
            "message": "Validation error in request",
            "logger": "test.validation",
            "category": "api",
            "severity": "medium",
            "error_type": "validation_error",
            "ecosystem_id": ecosystem_id,
            "log_scope": "ecosystem",
            "is_retryable": False,
        },
    ]

    for log_data in test_logs:
        log_entry = LogEntry(**log_data)
        db.add(log_entry)
        log_ids.append(log_data["log_id"])

    # Add detailed context for the first log
    detailed = DetailedLogContext(
        log_id=log_ids[0],
        detailed_context={"connection_string": "[REDACTED]", "retry_count": 3},
        traceback="Traceback (most recent call last):\n  File 'test.py', line 1\n    raise Exception('test')"
    )
    db.add(detailed)

    db.commit()
    return log_ids


@pytest.mark.integration
def test_logging_error_summary_database_backed(client: TestClient):
    """
    Test that error summary endpoint queries database, not files.
    """
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        user, eco, user_email = _create_test_user_and_ecosystem(db)
        log_ids = _create_test_log_entries(db, eco.id)

        # Login
        login = client.post("/api/auth/login", json={"email": user_email, "password": "password"})
        assert login.status_code == 200, login.text
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(eco.id)}

        # Get error summary
        response = client.get(
            f"/api/logging/tenant/{eco.id}/errors/summary?days=7",
            headers=headers
        )
        assert response.status_code == 200, response.text

        data = response.json()
        assert data["total_errors"] == 3
        assert "database_error" in data["errors_by_category"]
        assert "external_api_error" in data["errors_by_category"]
        assert data["critical_errors"] == 1
        assert data["retryable_errors"] == 2

    finally:
        # Cleanup
        from modules.models import LogEntry, DetailedLogContext, UserEcosystemMembership, User, Ecosystem
        db.query(DetailedLogContext).filter(DetailedLogContext.log_id.in_(log_ids)).delete(synchronize_session=False)
        db.query(LogEntry).filter(LogEntry.ecosystem_id == eco.id).delete(synchronize_session=False)
        db.query(UserEcosystemMembership).filter(UserEcosystemMembership.ecosystem_id == eco.id).delete(synchronize_session=False)
        db.query(User).filter(User.id == user.id).delete(synchronize_session=False)
        db.query(Ecosystem).filter(Ecosystem.id == eco.id).delete(synchronize_session=False)
        db.commit()
        db.close()


@pytest.mark.integration
def test_logging_error_details_database_backed(client: TestClient):
    """
    Test that error details endpoint queries DetailedLogContext table, not JSON files.
    """
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        user, eco, user_email = _create_test_user_and_ecosystem(db)
        log_ids = _create_test_log_entries(db, eco.id)

        # Login
        login = client.post("/api/auth/login", json={"email": user_email, "password": "password"})
        assert login.status_code == 200, login.text
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(eco.id)}

        # Get details for first log (which has DetailedLogContext)
        response = client.get(
            f"/api/logging/tenant/{eco.id}/errors/{log_ids[0]}/details",
            headers=headers
        )
        assert response.status_code == 200, response.text

        data = response.json()
        assert data["log_id"] == log_ids[0]
        assert data["message"] == "Database connection failed"
        assert data["error_type"] == "database_error"
        assert "traceback" in data
        assert data["traceback"] is not None
        assert "detailed_context" in data
        assert data["detailed_context"]["retry_count"] == 3

    finally:
        # Cleanup
        from modules.models import LogEntry, DetailedLogContext, UserEcosystemMembership, User, Ecosystem
        db.query(DetailedLogContext).filter(DetailedLogContext.log_id.in_(log_ids)).delete(synchronize_session=False)
        db.query(LogEntry).filter(LogEntry.ecosystem_id == eco.id).delete(synchronize_session=False)
        db.query(UserEcosystemMembership).filter(UserEcosystemMembership.ecosystem_id == eco.id).delete(synchronize_session=False)
        db.query(User).filter(User.id == user.id).delete(synchronize_session=False)
        db.query(Ecosystem).filter(Ecosystem.id == eco.id).delete(synchronize_session=False)
        db.commit()
        db.close()


@pytest.mark.integration
def test_logging_error_trends_database_backed(client: TestClient):
    """
    Test that error trends endpoint queries database, not files.
    """
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        user, eco, user_email = _create_test_user_and_ecosystem(db)
        log_ids = _create_test_log_entries(db, eco.id)

        # Login
        login = client.post("/api/auth/login", json={"email": user_email, "password": "password"})
        assert login.status_code == 200, login.text
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(eco.id)}

        # Get error trends
        response = client.get(
            f"/api/logging/tenant/{eco.id}/errors/trends?days=30",
            headers=headers
        )
        assert response.status_code == 200, response.text

        data = response.json()
        assert "daily_counts" in data
        assert "hourly_patterns" in data
        assert "error_type_trends" in data
        assert "analysis_period" in data

        # Should have at least one day with errors
        assert len(data["daily_counts"]) >= 1

        # Should have trends for our error types
        assert "database_error" in data["error_type_trends"] or "external_api_error" in data["error_type_trends"]

    finally:
        # Cleanup
        from modules.models import LogEntry, DetailedLogContext, UserEcosystemMembership, User, Ecosystem
        db.query(DetailedLogContext).filter(DetailedLogContext.log_id.in_(log_ids)).delete(synchronize_session=False)
        db.query(LogEntry).filter(LogEntry.ecosystem_id == eco.id).delete(synchronize_session=False)
        db.query(UserEcosystemMembership).filter(UserEcosystemMembership.ecosystem_id == eco.id).delete(synchronize_session=False)
        db.query(User).filter(User.id == user.id).delete(synchronize_session=False)
        db.query(Ecosystem).filter(Ecosystem.id == eco.id).delete(synchronize_session=False)
        db.commit()
        db.close()


@pytest.mark.integration
def test_logging_actionable_errors_database_backed(client: TestClient):
    """
    Test that actionable errors endpoint queries database with proper filtering.
    """
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        user, eco, user_email = _create_test_user_and_ecosystem(db)
        log_ids = _create_test_log_entries(db, eco.id)

        # Login
        login = client.post("/api/auth/login", json={"email": user_email, "password": "password"})
        assert login.status_code == 200, login.text
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(eco.id)}

        # Get actionable errors
        response = client.get(
            f"/api/logging/tenant/{eco.id}/errors/actionable",
            headers=headers
        )
        assert response.status_code == 200, response.text

        data = response.json()
        assert isinstance(data, list)

        # Should include critical/high severity or specific error types
        # Our test data has: 1 critical database_error, 1 high external_api_error
        assert len(data) >= 2

        # Should be sorted by severity (critical first)
        if len(data) >= 2:
            severities = [e.get("severity") for e in data]
            # Critical should come before high
            if "critical" in severities and "high" in severities:
                assert severities.index("critical") < severities.index("high")

    finally:
        # Cleanup
        from modules.models import LogEntry, DetailedLogContext, UserEcosystemMembership, User, Ecosystem
        db.query(DetailedLogContext).filter(DetailedLogContext.log_id.in_(log_ids)).delete(synchronize_session=False)
        db.query(LogEntry).filter(LogEntry.ecosystem_id == eco.id).delete(synchronize_session=False)
        db.query(UserEcosystemMembership).filter(UserEcosystemMembership.ecosystem_id == eco.id).delete(synchronize_session=False)
        db.query(User).filter(User.id == user.id).delete(synchronize_session=False)
        db.query(Ecosystem).filter(Ecosystem.id == eco.id).delete(synchronize_session=False)
        db.commit()
        db.close()


@pytest.mark.integration
def test_logging_error_details_not_found(client: TestClient):
    """
    Test that error details returns 404 for non-existent log.
    """
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        user, eco, user_email = _create_test_user_and_ecosystem(db)

        # Login
        login = client.post("/api/auth/login", json={"email": user_email, "password": "password"})
        assert login.status_code == 200, login.text
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(eco.id)}

        # Try to get details for non-existent log
        fake_log_id = str(uuid.uuid4())
        response = client.get(
            f"/api/logging/tenant/{eco.id}/errors/{fake_log_id}/details",
            headers=headers
        )
        assert response.status_code == 404

    finally:
        # Cleanup
        from modules.models import UserEcosystemMembership, User, Ecosystem
        db.query(UserEcosystemMembership).filter(UserEcosystemMembership.ecosystem_id == eco.id).delete(synchronize_session=False)
        db.query(User).filter(User.id == user.id).delete(synchronize_session=False)
        db.query(Ecosystem).filter(Ecosystem.id == eco.id).delete(synchronize_session=False)
        db.commit()
        db.close()


@pytest.mark.integration
def test_logging_empty_ecosystem_returns_empty_summary(client: TestClient):
    """
    Test that an ecosystem with no logs returns empty summary (not error).
    """
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        user, eco, user_email = _create_test_user_and_ecosystem(db)
        # Don't create any log entries

        # Login
        login = client.post("/api/auth/login", json={"email": user_email, "password": "password"})
        assert login.status_code == 200, login.text
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(eco.id)}

        # Get error summary for ecosystem with no logs
        response = client.get(
            f"/api/logging/tenant/{eco.id}/errors/summary?days=7",
            headers=headers
        )
        assert response.status_code == 200, response.text

        data = response.json()
        assert data["total_errors"] == 0
        assert data["errors_by_category"] == {}
        assert data["critical_errors"] == 0

    finally:
        # Cleanup
        from modules.models import UserEcosystemMembership, User, Ecosystem
        db.query(UserEcosystemMembership).filter(UserEcosystemMembership.ecosystem_id == eco.id).delete(synchronize_session=False)
        db.query(User).filter(User.id == user.id).delete(synchronize_session=False)
        db.query(Ecosystem).filter(Ecosystem.id == eco.id).delete(synchronize_session=False)
        db.commit()
        db.close()
