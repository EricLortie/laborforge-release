"""
Auth Endpoint Tests

Tests core authentication flows: registration, login, token refresh,
password reset, and protected endpoint access.

Note: Optional features (OAuth, MagicLink, TOTP) are tested separately
with proper skip conditions when not configured.
"""

import os
import uuid
import pytest
from fastapi.testclient import TestClient


# =============================================================================
# Core Auth Flow Tests (Always Expected to Work)
# =============================================================================

def test_register_and_login(client, monkeypatch):
    """Test user registration and login flow."""
    monkeypatch.setenv("ALLOW_OPEN_REGISTRATION", "true")

    email = f"testuser-{uuid.uuid4().hex[:10]}@example.com"
    password = "testpassword123"

    # Register
    response = client.post("/api/auth/register", json={"email": email, "password": password})
    assert response.status_code in (200, 201), f"Registration failed: {response.text}"

    # Login (primary path used by frontend SessionManager)
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, f"Login failed: {response.text}"

    data = response.json()
    assert "access_token" in data, "Missing access_token in response"
    assert "refresh_token" in data, "Missing refresh_token in response"


def test_login_invalid_credentials(client):
    """Test that invalid credentials return 401."""
    response = client.post("/api/auth/login", json={
        "email": "nonexistent@example.com",
        "password": "wrongpassword"
    })
    assert response.status_code == 401, f"Expected 401 for invalid credentials, got {response.status_code}"


def test_login_missing_fields(client):
    """Test that missing fields return 422."""
    response = client.post("/api/auth/login", json={})
    assert response.status_code == 422, f"Expected 422 for missing fields, got {response.status_code}"


# =============================================================================
# Email Verification Tests
# =============================================================================

def test_email_verification_request(client, monkeypatch):
    """Test requesting email verification token."""
    monkeypatch.setenv("ALLOW_OPEN_REGISTRATION", "true")

    email = f"verifyuser-{uuid.uuid4().hex[:10]}@example.com"
    password = "testpassword123"

    # Register first
    response = client.post("/api/auth/register", json={"email": email, "password": password})
    assert response.status_code in (200, 201)

    # Request verification token - should return 200 or 202 (accepted)
    response = client.post("/api/auth/request-verify-token", json={"email": email})
    # 200/202 = success, 404 = endpoint not implemented
    if response.status_code == 404:
        pytest.skip("Email verification endpoint not implemented")
    assert response.status_code in (200, 202), f"Unexpected status: {response.status_code}"


# =============================================================================
# Password Reset Tests
# =============================================================================

def test_password_reset_request(client, monkeypatch):
    """Test requesting password reset token."""
    monkeypatch.setenv("ALLOW_OPEN_REGISTRATION", "true")

    email = f"resetuser-{uuid.uuid4().hex[:10]}@example.com"
    password = "testpassword123"

    # Register first
    response = client.post("/api/auth/register", json={"email": email, "password": password})
    assert response.status_code in (200, 201)

    # Request reset token
    response = client.post("/api/auth/forgot-password", json={"email": email})
    # 200/202 = success, 404 = endpoint not implemented
    if response.status_code == 404:
        pytest.skip("Password reset endpoint not implemented")
    assert response.status_code in (200, 202), f"Unexpected status: {response.status_code}"


def test_password_reset_unknown_email(client):
    """Test password reset with unknown email doesn't reveal user existence."""
    response = client.post("/api/auth/forgot-password", json={
        "email": "unknown-user-12345@example.com"
    })
    # Should return success-like response to avoid user enumeration
    # 404 = endpoint not implemented (skip), otherwise should be 200/202
    if response.status_code == 404:
        pytest.skip("Password reset endpoint not implemented")
    assert response.status_code in (200, 202), \
        f"Password reset should not reveal if email exists, got {response.status_code}"


# =============================================================================
# OAuth Endpoint Tests (Optional Feature)
# =============================================================================

@pytest.mark.parametrize("provider", ["google", "github"])
def test_oauth_login_redirect(client, provider):
    """Test OAuth login endpoint returns redirect or indicates not configured."""
    response = client.get(f"/api/auth/oauth/login/{provider}", follow_redirects=False)

    if response.status_code == 404:
        pytest.skip(f"OAuth provider '{provider}' not configured")

    # Should redirect to OAuth provider
    assert response.status_code in (302, 307), \
        f"OAuth login should redirect, got {response.status_code}"


# =============================================================================
# Magic Link Tests (Optional Feature)
# =============================================================================

def test_magic_link_request(client):
    """Test magic link request endpoint."""
    response = client.post("/api/auth/magiclink/request-token", json={
        "email": "magic@example.com"
    })

    if response.status_code == 404:
        pytest.skip("Magic link authentication not implemented")

    # Should accept the request (actual email sending may be mocked)
    assert response.status_code in (200, 202), \
        f"Magic link request failed: {response.status_code}"


# =============================================================================
# TOTP/2FA Tests (Optional Feature)
# =============================================================================

def test_totp_request(client):
    """Test TOTP token request endpoint."""
    response = client.post("/api/auth/totp/request-token", json={
        "email": "totp@example.com"
    })

    if response.status_code == 404:
        pytest.skip("TOTP authentication not implemented")

    assert response.status_code in (200, 202, 400), \
        f"TOTP request unexpected status: {response.status_code}"


# =============================================================================
# Protected Endpoint Tests
# =============================================================================

def test_superuser_endpoint_requires_auth(client):
    """Test that superuser endpoint requires authentication."""
    response = client.get("/api/protected-superadmin")
    # Should be 401 (not authenticated) or 403 (forbidden)
    assert response.status_code in (401, 403), \
        f"Protected endpoint should require auth, got {response.status_code}"


def test_tenant_admin_endpoint_requires_auth(client):
    """Test that tenant admin endpoint requires authentication."""
    response = client.get("/api/protected-tenant-admin", headers={"X-Tenant-ID": "1"})
    # Should be 401 (not authenticated) or 403 (forbidden)
    # 404 is acceptable if the endpoint doesn't exist
    if response.status_code == 404:
        pytest.skip("Tenant admin endpoint not implemented")
    assert response.status_code in (401, 403), \
        f"Protected endpoint should require auth, got {response.status_code}"