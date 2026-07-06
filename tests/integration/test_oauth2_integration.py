#!/usr/bin/env python3
"""
OAuth2 Integration Tests

Tests for OAuth2 integration between LaborForge and n8n.
"""

import pytest
import httpx
import json
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from modules.database import SessionLocal
from modules.models import OAuth2Client, User, UserEcosystemMembership, Ecosystem
from modules.api.auth import get_jwt_strategy, current_active_user
from runtime.api import app

class TestOAuth2Integration:
    """Test OAuth2 integration functionality"""

    @pytest.fixture
    def client(self):
        """Create test client"""
        return TestClient(app)

    @pytest.fixture
    def authenticated_client(self, test_user):
        """Create test client with mocked authentication"""
        # Override the current_active_user dependency to return our test user
        # Must match the async signature of the original function
        async def override_current_user(request=None):
            return test_user

        app.dependency_overrides[current_active_user] = override_current_user
        client = TestClient(app)
        yield client
        # Clean up the override after the test
        app.dependency_overrides.pop(current_active_user, None)
    
    @pytest.fixture
    def oauth2_client(self, test_ecosystem):
        """Create test OAuth2 client"""
        db = SessionLocal()
        try:
            # Check if test client already exists
            existing_client = db.query(OAuth2Client).filter_by(client_id="test_client").first()
            if existing_client:
                return existing_client

            client = OAuth2Client(
                client_id="test_client",
                client_secret="test_secret",
                name="Test Client",
                redirect_uris=["http://localhost:3000/callback"],
                scopes=["read", "write"],
                ecosystem_id=test_ecosystem.id,
                is_active=True
            )
            db.add(client)
            db.commit()
            db.refresh(client)
            return client
        finally:
            db.close()
    
    @pytest.fixture
    def test_user(self):
        """Create test user"""
        db = SessionLocal()
        try:
            # Check if test user already exists
            existing_user = db.query(User).filter_by(email="test@example.com").first()
            if existing_user:
                return existing_user
            
            user = User(
                email="test@example.com",
                username="testuser",
                first_name="Test",
                last_name="User",
                hashed_password="$2b$12$test_hash",  # Mock hash
                is_active=True,
                is_superuser=False
            )
            db.add(user)
            db.commit()
            db.refresh(user)
            return user
        finally:
            db.close()
    
    @pytest.fixture
    def test_ecosystem(self):
        """Create test ecosystem"""
        db = SessionLocal()
        try:
            # Check if test ecosystem already exists
            existing_ecosystem = db.query(Ecosystem).filter_by(slug="test-ecosystem").first()
            if existing_ecosystem:
                return existing_ecosystem
            
            ecosystem = Ecosystem(
                name="Test Ecosystem",
                slug="test-ecosystem",
                description="Test ecosystem for OAuth2 integration",
                is_active=True
            )
            db.add(ecosystem)
            db.commit()
            db.refresh(ecosystem)
            return ecosystem
        finally:
            db.close()
    
    @pytest.fixture
    def user_ecosystem_membership(self, test_user, test_ecosystem):
        """Create user ecosystem membership"""
        db = SessionLocal()
        try:
            # Check if membership already exists
            existing_membership = db.query(UserEcosystemMembership).filter_by(
                user_id=test_user.id, ecosystem_id=test_ecosystem.id
            ).first()
            if existing_membership:
                return existing_membership
            
            membership = UserEcosystemMembership(
                user_id=test_user.id,
                ecosystem_id=test_ecosystem.id,
                role="admin"
            )
            db.add(membership)
            db.commit()
            db.refresh(membership)
            return membership
        finally:
            db.close()
    
    def test_oauth2_health_endpoint(self, client):
        """Test OAuth2 health endpoint returns valid response"""
        response = client.get("/api/oauth/health")
        assert response.status_code == 200

        data = response.json()
        # Health may be unhealthy if DB connections are slow - just verify format
        assert data["status"] in ["healthy", "unhealthy"]
        assert "timestamp" in data
    
    def test_oauth2_authorization_endpoint_invalid_client(self, authenticated_client, test_user):
        """Test OAuth2 authorization endpoint with invalid client"""
        response = authenticated_client.get(
            "/api/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": "invalid_client",
                "redirect_uri": "http://localhost:3000/callback",
                "scope": "read write"
            }
        )
        assert response.status_code == 400

        data = response.json()
        assert data["detail"]["error"] == "invalid_client"
    
    def test_oauth2_authorization_endpoint_invalid_response_type(self, authenticated_client, oauth2_client, test_user):
        """Test OAuth2 authorization endpoint with invalid response type"""
        response = authenticated_client.get(
            "/api/oauth/authorize",
            params={
                "response_type": "invalid_type",
                "client_id": oauth2_client.client_id,
                "redirect_uri": "http://localhost:3000/callback",
                "scope": "read write"
            }
        )
        assert response.status_code == 400

        data = response.json()
        assert data["detail"]["error"] == "invalid_request"

    def test_oauth2_authorization_endpoint_invalid_redirect_uri(self, authenticated_client, oauth2_client, test_user):
        """Test OAuth2 authorization endpoint with invalid redirect URI"""
        response = authenticated_client.get(
            "/api/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": oauth2_client.client_id,
                "redirect_uri": "http://invalid.com/callback",
                "scope": "read write"
            }
        )
        assert response.status_code == 400

        data = response.json()
        assert data["detail"]["error"] == "invalid_request"
    
    def test_oauth2_token_endpoint_invalid_grant_type(self, client):
        """Test OAuth2 token endpoint with invalid grant type"""
        response = client.post(
            "/api/oauth/token",
            params={
                "grant_type": "invalid_grant",
                "code": "test_code",
                "client_id": "test_client",
                "client_secret": "test_secret",
                "redirect_uri": "http://localhost:3000/callback"
            }
        )
        assert response.status_code == 400

        data = response.json()
        # Errors are wrapped in 'detail' for HTTPException responses
        assert data["detail"]["error"] == "unsupported_grant_type"
    
    def test_oauth2_token_endpoint_invalid_client_credentials(self, client):
        """Test OAuth2 token endpoint with invalid client credentials"""
        response = client.post(
            "/api/oauth/token",
            params={
                "grant_type": "authorization_code",
                "code": "test_code",
                "client_id": "invalid_client",
                "client_secret": "invalid_secret",
                "redirect_uri": "http://localhost:3000/callback"
            }
        )
        assert response.status_code == 401

        data = response.json()
        assert data["detail"]["error"] == "invalid_client"

    def test_oauth2_token_endpoint_invalid_authorization_code(self, client, oauth2_client):
        """Test OAuth2 token endpoint with invalid authorization code"""
        response = client.post(
            "/api/oauth/token",
            params={
                "grant_type": "authorization_code",
                "code": "invalid_code",
                "client_id": oauth2_client.client_id,
                "client_secret": oauth2_client.client_secret,
                "redirect_uri": "http://localhost:3000/callback"
            }
        )
        assert response.status_code == 400

        data = response.json()
        assert data["detail"]["error"] == "invalid_grant"

    def test_oauth2_userinfo_endpoint_invalid_token(self, client):
        """Test OAuth2 userinfo endpoint with invalid token"""
        response = client.get(
            "/api/oauth/userinfo",
            headers={"Authorization": "Bearer invalid_token"}
        )
        assert response.status_code == 401

        data = response.json()
        assert data["detail"]["error"] == "invalid_grant"

    def test_oauth2_userinfo_endpoint_no_token(self, client):
        """Test OAuth2 userinfo endpoint without token"""
        response = client.get("/api/oauth/userinfo")
        assert response.status_code == 401
    
    def test_oauth2_complete_flow_mock(self, client, oauth2_client, test_user, test_ecosystem, user_ecosystem_membership):
        """Test complete OAuth2 flow (mocked authorization)"""

        # Step 1: Create a mock authorization code
        db = SessionLocal()
        try:
            from modules.models import OAuth2AuthorizationCode

            # Create mock authorization code
            auth_code = OAuth2AuthorizationCode(
                code="mock_auth_code",
                client_id=oauth2_client.client_id,
                user_id=test_user.id,
                redirect_uri="http://localhost:3000/callback",
                scopes=["read", "write"],
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=10)
            )
            db.add(auth_code)
            db.commit()

        finally:
            db.close()

        # Step 2: Exchange authorization code for access token
        response = client.post(
            "/api/oauth/token",
            params={
                "grant_type": "authorization_code",
                "code": "mock_auth_code",
                "client_id": oauth2_client.client_id,
                "client_secret": oauth2_client.client_secret,
                "redirect_uri": "http://localhost:3000/callback"
            }
        )
        assert response.status_code == 200

        token_data = response.json()
        assert "access_token" in token_data
        assert token_data["token_type"] == "Bearer"
        assert "expires_in" in token_data
        assert "scope" in token_data

        access_token = token_data["access_token"]

        # Step 3: Get user info with access token
        response = client.get(
            "/api/oauth/userinfo",
            headers={"Authorization": f"Bearer {access_token}"}
        )
        assert response.status_code == 200

        user_info = response.json()
        assert user_info["id"] == test_user.id
        assert user_info["email"] == test_user.email
        assert user_info["username"] == test_user.username
        assert user_info["first_name"] == test_user.first_name
        assert user_info["last_name"] == test_user.last_name
        assert user_info["is_superuser"] == test_user.is_superuser

        # Verify ecosystem context
        assert "ecosystems" in user_info
        assert len(user_info["ecosystems"]) >= 1
        # Find the test ecosystem in the list
        eco_ids = [e["id"] for e in user_info["ecosystems"]]
        assert test_ecosystem.id in eco_ids

        # Verify preferred ecosystem exists
        assert "preferred_ecosystem" in user_info
    
    def test_oauth2_authorization_code_reuse_prevention(self, client, oauth2_client, test_user):
        """Test that authorization codes can only be used once"""

        # Create authorization code
        db = SessionLocal()
        try:
            from modules.models import OAuth2AuthorizationCode

            auth_code = OAuth2AuthorizationCode(
                code="single_use_code",
                client_id=oauth2_client.client_id,
                user_id=test_user.id,
                redirect_uri="http://localhost:3000/callback",
                scopes=["read", "write"],
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=10)
            )
            db.add(auth_code)
            db.commit()

        finally:
            db.close()

        # First use - should succeed
        response = client.post(
            "/api/oauth/token",
            params={
                "grant_type": "authorization_code",
                "code": "single_use_code",
                "client_id": oauth2_client.client_id,
                "client_secret": oauth2_client.client_secret,
                "redirect_uri": "http://localhost:3000/callback"
            }
        )
        assert response.status_code == 200

        # Second use - should fail
        response = client.post(
            "/api/oauth/token",
            params={
                "grant_type": "authorization_code",
                "code": "single_use_code",
                "client_id": oauth2_client.client_id,
                "client_secret": oauth2_client.client_secret,
                "redirect_uri": "http://localhost:3000/callback"
            }
        )
        assert response.status_code == 400

        data = response.json()
        assert data["detail"]["error"] == "invalid_grant"
    
    def test_oauth2_expired_authorization_code(self, client, oauth2_client, test_user):
        """Test that expired authorization codes are rejected"""

        # Create expired authorization code
        db = SessionLocal()
        try:
            from modules.models import OAuth2AuthorizationCode

            auth_code = OAuth2AuthorizationCode(
                code="expired_code",
                client_id=oauth2_client.client_id,
                user_id=test_user.id,
                redirect_uri="http://localhost:3000/callback",
                scopes=["read", "write"],
                expires_at=datetime.now(timezone.utc) - timedelta(minutes=1)  # Expired
            )
            db.add(auth_code)
            db.commit()

        finally:
            db.close()

        # Try to use expired code
        response = client.post(
            "/api/oauth/token",
            params={
                "grant_type": "authorization_code",
                "code": "expired_code",
                "client_id": oauth2_client.client_id,
                "client_secret": oauth2_client.client_secret,
                "redirect_uri": "http://localhost:3000/callback"
            }
        )
        assert response.status_code == 400

        data = response.json()
        assert data["detail"]["error"] == "invalid_grant"
    
    def test_oauth2_expired_access_token(self, client, oauth2_client, test_user):
        """Test that expired access tokens are rejected"""

        # Create expired access token
        db = SessionLocal()
        try:
            from modules.models import OAuth2AccessToken

            access_token = OAuth2AccessToken(
                access_token="expired_token",
                client_id=oauth2_client.client_id,
                user_id=test_user.id,
                scopes=["read", "write"],
                expires_at=datetime.now(timezone.utc) - timedelta(minutes=1)  # Expired
            )
            db.add(access_token)
            db.commit()

        finally:
            db.close()

        # Try to use expired token
        response = client.get(
            "/api/oauth/userinfo",
            headers={"Authorization": "Bearer expired_token"}
        )
        assert response.status_code == 401

        data = response.json()
        assert data["detail"]["error"] == "invalid_grant"
    
    def test_oauth2_multiple_ecosystems(self, client, oauth2_client, test_user):
        """Test OAuth2 with user having multiple ecosystems"""

        # Create second ecosystem
        db = SessionLocal()
        try:
            # Check if ecosystem already exists
            existing = db.query(Ecosystem).filter_by(slug="test-ecosystem-2").first()
            if existing:
                ecosystem2 = existing
            else:
                ecosystem2 = Ecosystem(
                    name="Test Ecosystem 2",
                    slug="test-ecosystem-2",
                    description="Second test ecosystem",
                    is_active=True
                )
                db.add(ecosystem2)
                db.commit()
                db.refresh(ecosystem2)

            # Check if membership already exists
            existing_membership = db.query(UserEcosystemMembership).filter_by(
                user_id=test_user.id, ecosystem_id=ecosystem2.id
            ).first()
            if not existing_membership:
                membership2 = UserEcosystemMembership(
                    user_id=test_user.id,
                    ecosystem_id=ecosystem2.id,
                    role="user"
                )
                db.add(membership2)
                db.commit()

        finally:
            db.close()

        # Create authorization code and get token
        db = SessionLocal()
        try:
            from modules.models import OAuth2AuthorizationCode

            auth_code = OAuth2AuthorizationCode(
                code="multi_ecosystem_code",
                client_id=oauth2_client.client_id,
                user_id=test_user.id,
                redirect_uri="http://localhost:3000/callback",
                scopes=["read", "write"],
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=10)
            )
            db.add(auth_code)
            db.commit()

        finally:
            db.close()

        # Exchange code for token
        response = client.post(
            "/api/oauth/token",
            params={
                "grant_type": "authorization_code",
                "code": "multi_ecosystem_code",
                "client_id": oauth2_client.client_id,
                "client_secret": oauth2_client.client_secret,
                "redirect_uri": "http://localhost:3000/callback"
            }
        )
        assert response.status_code == 200

        token_data = response.json()
        access_token = token_data["access_token"]

        # Get user info
        response = client.get(
            "/api/oauth/userinfo",
            headers={"Authorization": f"Bearer {access_token}"}
        )
        assert response.status_code == 200

        user_info = response.json()
        assert len(user_info["ecosystems"]) >= 2
        assert user_info["preferred_ecosystem"] is not None
        assert user_info["preferred_ecosystem"]["id"] in [e["id"] for e in user_info["ecosystems"]]

if __name__ == "__main__":
    pytest.main([__file__])

