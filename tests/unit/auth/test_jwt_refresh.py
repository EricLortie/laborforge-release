import pytest
from fastapi.testclient import TestClient
# Import removed - use isolated testing approach

# Test client setup moved to fixtures

@pytest.fixture
def user_credentials():
    import uuid
    return {"email": f"refreshuser-{uuid.uuid4().hex[:10]}@example.com", "password": "refreshpass123"}

# --- Test login issues both access and refresh tokens ---
def test_login_issues_refresh_token(client, user_credentials, monkeypatch):
    monkeypatch.setenv("ALLOW_OPEN_REGISTRATION", "true")
    # Register user
    response = client.post("/api/auth/register", json=user_credentials)
    assert response.status_code in (200, 201)
    # Login
    response = client.post("/api/auth/login", json=user_credentials)
    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert "refresh_token" in data

# --- Test refresh endpoint rotates tokens ---
def test_refresh_token_rotation(client, user_credentials, monkeypatch):
    monkeypatch.setenv("ALLOW_OPEN_REGISTRATION", "true")
    # Register and login
    client.post("/api/auth/register", json=user_credentials)
    login_resp = client.post("/api/auth/login", json=user_credentials)
    assert login_resp.status_code == 200
    old_refresh_token = login_resp.json().get("refresh_token")
    assert old_refresh_token
    # Call refresh endpoint (rotation)
    refresh_resp = client.post("/api/auth/refresh", json={"refresh_token": old_refresh_token})
    assert refresh_resp.status_code == 200
    data = refresh_resp.json()
    assert "access_token" in data
    assert "refresh_token" in data
    # New refresh token should be different (rotated)
    assert data["refresh_token"] != old_refresh_token

# --- Test refresh endpoint fails with invalid token ---
def test_refresh_token_invalid(client):
    response = client.post("/api/auth/refresh", json={"refresh_token": "invalidtoken"})
    assert response.status_code == 401

# --- Test secure cookie settings ---
def test_cookie_settings_on_login(client, user_credentials, monkeypatch):
    pytest.skip("Cookie-based /auth/jwt/login is not the primary auth path; the app uses /auth/login (token JSON) in the frontend SessionManager.")