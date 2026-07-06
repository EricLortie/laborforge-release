"""
Unit tests for MFA API Endpoints

Tests:
- MFA status endpoint
- MFA setup endpoint
- MFA enable endpoint
- MFA verify endpoint
- MFA disable endpoint
- Backup codes regeneration
"""

import pytest
from unittest.mock import MagicMock, patch
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from fastapi import FastAPI

from modules.api.auth_mfa import router
from modules.api.auth import current_active_user


# Create test app with MFA router
app = FastAPI()
app.include_router(router)


class TestMFAEndpoints:
    """Test MFA API endpoints."""

    @pytest.fixture
    def mock_user_no_mfa(self):
        """Create mock user without MFA enabled."""
        user = MagicMock()
        user.id = 1
        user.email = "test@example.com"
        user.mfa_enabled = False
        user.mfa_secret = None
        user.mfa_backup_codes = []
        user.mfa_enabled_at = None
        user.mfa_last_used_at = None
        user.hashed_password = "$2b$12$test"
        return user

    @pytest.fixture
    def mock_user_with_mfa(self):
        """Create mock user with MFA enabled."""
        user = MagicMock()
        user.id = 1
        user.email = "test@example.com"
        user.mfa_enabled = True
        user.mfa_secret = "JBSWY3DPEHPK3PXP"  # Test secret
        user.mfa_backup_codes = [{"hash": "hash1", "used": False}, {"hash": "hash2", "used": False}]
        user.mfa_enabled_at = datetime.now(timezone.utc)
        user.mfa_last_used_at = None
        user.hashed_password = "$2b$12$test"
        return user

    @pytest.fixture
    def mock_db(self):
        """Create mock database session."""
        db = MagicMock()
        db.commit = MagicMock()
        db.refresh = MagicMock()
        db.close = MagicMock()
        return db

    @pytest.fixture
    def client_no_mfa(self, mock_user_no_mfa, mock_db):
        """Create test client with user without MFA."""
        app.dependency_overrides[current_active_user] = lambda: mock_user_no_mfa
        with patch("modules.api.auth_mfa.SessionLocal", return_value=mock_db):
            client = TestClient(app)
            yield client
        app.dependency_overrides.pop(current_active_user, None)

    @pytest.fixture
    def client_with_mfa(self, mock_user_with_mfa, mock_db):
        """Create test client with user with MFA."""
        app.dependency_overrides[current_active_user] = lambda: mock_user_with_mfa
        with patch("modules.api.auth_mfa.SessionLocal", return_value=mock_db):
            client = TestClient(app)
            yield client
        app.dependency_overrides.pop(current_active_user, None)

    def test_get_mfa_status_disabled(self, client_no_mfa, mock_user_no_mfa, mock_db):
        """Test getting MFA status when disabled."""
        with patch("modules.api.auth_mfa.SessionLocal", return_value=mock_db):
            response = client_no_mfa.get("/api/auth/mfa/status")

        assert response.status_code == 200
        data = response.json()
        assert data["enabled"] is False
        assert data["backup_codes_remaining"] == 0

    def test_get_mfa_status_enabled(self, client_with_mfa, mock_user_with_mfa, mock_db):
        """Test getting MFA status when enabled."""
        with patch("modules.api.auth_mfa.SessionLocal", return_value=mock_db):
            response = client_with_mfa.get("/api/auth/mfa/status")

        assert response.status_code == 200
        data = response.json()
        assert data["enabled"] is True

    def test_setup_mfa_success(self, client_no_mfa, mock_user_no_mfa, mock_db):
        """Test MFA setup returns secret and QR code."""
        with patch("modules.api.auth_mfa.SessionLocal", return_value=mock_db):
            with patch("modules.api.auth_mfa.setup_mfa") as mock_setup:
                mock_setup.return_value = (
                    "JBSWY3DPEHPK3PXP",  # secret
                    "otpauth://totp/LaborForge:test@example.com?secret=JBSWY3DPEHPK3PXP&issuer=LaborForge",  # qr_uri
                    ["code1", "code2", "code3", "code4", "code5", "code6", "code7", "code8", "code9", "code10"],  # backup_codes
                )
                response = client_no_mfa.post("/api/auth/mfa/setup")

        assert response.status_code == 200
        data = response.json()
        assert "secret" in data
        assert "qr_uri" in data
        assert "backup_codes" in data
        assert len(data["backup_codes"]) == 10

    def test_setup_mfa_already_enabled(self, client_with_mfa, mock_user_with_mfa, mock_db):
        """Test MFA setup fails when already enabled."""
        with patch("modules.api.auth_mfa.SessionLocal", return_value=mock_db):
            response = client_with_mfa.post("/api/auth/mfa/setup")

        assert response.status_code == 400
        assert "already enabled" in response.json()["detail"].lower()

    def test_enable_mfa_no_setup(self, mock_db):
        """Test enabling MFA without setup fails."""
        # Create mock user without mfa_secret
        mock_user = MagicMock()
        mock_user.id = 1
        mock_user.email = "test@example.com"
        mock_user.mfa_enabled = False
        mock_user.mfa_secret = None

        app.dependency_overrides[current_active_user] = lambda: mock_user

        # Mock the database query to return the same mock user
        mock_query = MagicMock()
        mock_query.filter.return_value.first.return_value = mock_user
        mock_db.query.return_value = mock_query

        try:
            with patch("modules.api.auth_mfa.SessionLocal", return_value=mock_db):
                client = TestClient(app)
                response = client.post("/api/auth/mfa/enable", json={"code": "123456"})

            assert response.status_code == 400
            assert "setup not initiated" in response.json()["detail"].lower()
        finally:
            app.dependency_overrides.pop(current_active_user, None)

    def test_enable_mfa_invalid_code(self, mock_db):
        """Test enabling MFA with invalid code fails."""
        mock_user = MagicMock()
        mock_user.id = 1
        mock_user.email = "test@example.com"
        mock_user.mfa_enabled = False
        mock_user.mfa_secret = "JBSWY3DPEHPK3PXP"  # Has pending setup
        mock_user.mfa_backup_codes = []

        app.dependency_overrides[current_active_user] = lambda: mock_user

        # Mock the database query to return the same mock user
        mock_query = MagicMock()
        mock_query.filter.return_value.first.return_value = mock_user
        mock_db.query.return_value = mock_query

        try:
            with patch("modules.api.auth_mfa.SessionLocal", return_value=mock_db):
                with patch("modules.api.auth_mfa.enable_mfa", return_value=False):
                    client = TestClient(app)
                    response = client.post("/api/auth/mfa/enable", json={"code": "000000"})

            assert response.status_code == 400
            assert "invalid" in response.json()["detail"].lower()
        finally:
            app.dependency_overrides.pop(current_active_user, None)

    def test_verify_mfa_not_enabled(self, client_no_mfa, mock_user_no_mfa, mock_db):
        """Test MFA verify fails when not enabled."""
        with patch("modules.api.auth_mfa.SessionLocal", return_value=mock_db):
            response = client_no_mfa.post("/api/auth/mfa/verify", json={"code": "123456"})

        assert response.status_code == 400
        assert "not enabled" in response.json()["detail"].lower()

    def test_disable_mfa_not_enabled(self, client_no_mfa, mock_user_no_mfa, mock_db):
        """Test disabling MFA when not enabled fails."""
        with patch("modules.api.auth_mfa.SessionLocal", return_value=mock_db):
            response = client_no_mfa.post("/api/auth/mfa/disable", json={"password": "password123"})

        assert response.status_code == 400
        assert "not enabled" in response.json()["detail"].lower()

    def test_disable_mfa_wrong_password(self, client_with_mfa, mock_user_with_mfa, mock_db):
        """Test disabling MFA with wrong password fails."""
        with patch("modules.api.auth_mfa.SessionLocal", return_value=mock_db):
            with patch("modules.api.auth_mfa.verify_password", return_value=False):
                response = client_with_mfa.post("/api/auth/mfa/disable", json={"password": "wrongpassword"})

        assert response.status_code == 401
        assert "invalid password" in response.json()["detail"].lower()

    def test_backup_codes_count(self, client_no_mfa, mock_user_no_mfa, mock_db):
        """Test getting backup codes count when MFA disabled."""
        with patch("modules.api.auth_mfa.SessionLocal", return_value=mock_db):
            response = client_no_mfa.get("/api/auth/mfa/backup-codes/count")

        assert response.status_code == 200
        data = response.json()
        assert data["remaining"] == 0
        assert data["enabled"] is False

    def test_regenerate_backup_codes_not_enabled(self, client_no_mfa, mock_user_no_mfa, mock_db):
        """Test regenerating backup codes when MFA disabled fails."""
        with patch("modules.api.auth_mfa.SessionLocal", return_value=mock_db):
            response = client_no_mfa.post("/api/auth/mfa/backup-codes/regenerate", json={"code": "123456"})

        assert response.status_code == 400
        assert "not enabled" in response.json()["detail"].lower()


class TestMFARequestValidation:
    """Test MFA request validation."""

    @pytest.fixture
    def mock_user(self):
        user = MagicMock()
        user.id = 1
        user.mfa_enabled = False
        user.mfa_secret = "SECRET"
        return user

    @pytest.fixture
    def client(self, mock_user):
        app.dependency_overrides[current_active_user] = lambda: mock_user
        client = TestClient(app)
        yield client
        app.dependency_overrides.pop(current_active_user, None)

    def test_enable_code_too_short(self, client):
        """Test enable with code too short fails validation."""
        response = client.post("/api/auth/mfa/enable", json={"code": "123"})

        assert response.status_code == 422  # Validation error

    def test_enable_code_too_long(self, client):
        """Test enable with code too long fails validation."""
        response = client.post("/api/auth/mfa/enable", json={"code": "1234567890"})

        assert response.status_code == 422  # Validation error

    def test_disable_empty_password(self, client, mock_user):
        """Test disable with empty password fails validation."""
        mock_user.mfa_enabled = True
        response = client.post("/api/auth/mfa/disable", json={"password": ""})

        assert response.status_code == 422  # Validation error


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
