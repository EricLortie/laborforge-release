"""
Magic-link (passwordless) login tests.

Covers the MagicLinkService token lifecycle and the
/api/auth/magic-link/request + /api/auth/magic-link/verify endpoints.
The email send itself is fire-and-forget and provider-dependent, so these
tests exercise the token path directly via the service.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest


def _register_user(client, monkeypatch, *, active=True):
    """Register a fresh user via the public endpoint; returns (email, password)."""
    monkeypatch.setenv("ALLOW_OPEN_REGISTRATION", "true")
    email = f"magic-{uuid.uuid4().hex[:10]}@example.com"
    password = "testpassword123"
    response = client.post("/api/auth/register", json={"email": email, "password": password})
    assert response.status_code in (200, 201), f"Registration failed: {response.text}"
    return email, password


def _get_user(db, email):
    from modules.models import User
    return db.query(User).filter_by(email=email).first()


@pytest.fixture()
def db_session():
    from modules.database import SessionLocal
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# =============================================================================
# Service: token lifecycle
# =============================================================================

class TestMagicLinkService:
    def test_generate_and_verify_round_trip(self, client, monkeypatch, db_session):
        from modules.services.magic_link_service import MagicLinkService

        email, _ = _register_user(client, monkeypatch)
        user = _get_user(db_session, email)

        token = MagicLinkService.generate_token(user, db_session, requested_ip="1.2.3.4")
        assert isinstance(token, str) and len(token) > 20

        verified = MagicLinkService.verify_token(token, db_session)
        assert verified is not None
        assert verified.id == user.id

    def test_token_is_single_use(self, client, monkeypatch, db_session):
        from modules.services.magic_link_service import MagicLinkService

        email, _ = _register_user(client, monkeypatch)
        user = _get_user(db_session, email)

        token = MagicLinkService.generate_token(user, db_session)
        assert MagicLinkService.verify_token(token, db_session) is not None
        assert MagicLinkService.verify_token(token, db_session) is None

    def test_new_token_invalidates_previous(self, client, monkeypatch, db_session):
        from modules.services.magic_link_service import MagicLinkService

        email, _ = _register_user(client, monkeypatch)
        user = _get_user(db_session, email)

        first = MagicLinkService.generate_token(user, db_session)
        second = MagicLinkService.generate_token(user, db_session)

        assert MagicLinkService.verify_token(first, db_session) is None
        assert MagicLinkService.verify_token(second, db_session) is not None

    def test_expired_token_rejected(self, client, monkeypatch, db_session):
        from modules.models import MagicLinkToken
        from modules.services.magic_link_service import MagicLinkService

        email, _ = _register_user(client, monkeypatch)
        user = _get_user(db_session, email)

        token = MagicLinkService.generate_token(user, db_session)
        db_session.query(MagicLinkToken).filter(
            MagicLinkToken.user_id == user.id,
            MagicLinkToken.used_at.is_(None),
        ).update({"expires_at": datetime.now(timezone.utc) - timedelta(minutes=1)})
        db_session.commit()

        assert MagicLinkService.verify_token(token, db_session) is None

    def test_email_change_invalidates_token(self, client, monkeypatch, db_session):
        from modules.services.magic_link_service import MagicLinkService

        email, _ = _register_user(client, monkeypatch)
        user = _get_user(db_session, email)

        token = MagicLinkService.generate_token(user, db_session)
        user.email = f"changed-{uuid.uuid4().hex[:8]}@example.com"
        db_session.commit()

        assert MagicLinkService.verify_token(token, db_session) is None

    def test_inactive_user_rejected(self, client, monkeypatch, db_session):
        from modules.services.magic_link_service import MagicLinkService

        email, _ = _register_user(client, monkeypatch)
        user = _get_user(db_session, email)

        token = MagicLinkService.generate_token(user, db_session)
        user.is_active = False
        db_session.commit()
        try:
            assert MagicLinkService.verify_token(token, db_session) is None
        finally:
            user.is_active = True
            db_session.commit()

    def test_garbage_token_rejected(self, db_session):
        from modules.services.magic_link_service import MagicLinkService

        assert MagicLinkService.verify_token("not-a-real-token", db_session) is None

    def test_cooldown_after_request(self, client, monkeypatch, db_session):
        from modules.services.magic_link_service import MagicLinkService

        email, _ = _register_user(client, monkeypatch)
        user = _get_user(db_session, email)

        assert MagicLinkService.in_cooldown(user, db_session) is False
        MagicLinkService.generate_token(user, db_session)
        assert MagicLinkService.in_cooldown(user, db_session) is True


# =============================================================================
# Endpoints
# =============================================================================

class TestMagicLinkEndpoints:
    def test_request_unknown_email_is_enumeration_safe(self, client):
        response = client.post(
            "/api/auth/magic-link/request",
            json={"email": f"nobody-{uuid.uuid4().hex[:8]}@example.com"},
        )
        assert response.status_code == 200
        assert "sign-in link" in response.json()["message"]

    def test_request_known_email_same_response(self, client, monkeypatch, db_session):
        from modules.models import MagicLinkToken

        email, _ = _register_user(client, monkeypatch)

        response = client.post("/api/auth/magic-link/request", json={"email": email})
        assert response.status_code == 200

        unknown = client.post(
            "/api/auth/magic-link/request",
            json={"email": f"nobody-{uuid.uuid4().hex[:8]}@example.com"},
        )
        # Identical body for existing and unknown accounts
        assert response.json() == unknown.json()

        # But a token was minted for the real account
        user = _get_user(db_session, email)
        rows = db_session.query(MagicLinkToken).filter_by(user_id=user.id).count()
        assert rows == 1

    def test_request_cooldown_mints_no_second_token(self, client, monkeypatch, db_session):
        from modules.models import MagicLinkToken

        email, _ = _register_user(client, monkeypatch)

        first = client.post("/api/auth/magic-link/request", json={"email": email})
        second = client.post("/api/auth/magic-link/request", json={"email": email})
        assert first.status_code == 200
        assert second.status_code == 200
        assert first.json() == second.json()

        user = _get_user(db_session, email)
        rows = db_session.query(MagicLinkToken).filter_by(user_id=user.id).count()
        assert rows == 1

    def test_request_missing_email_422(self, client):
        response = client.post("/api/auth/magic-link/request", json={})
        assert response.status_code == 422

    def test_verify_invalid_token_401(self, client):
        response = client.post(
            "/api/auth/magic-link/verify", json={"token": "bogus-token"}
        )
        assert response.status_code == 401

    def test_verify_logs_in_with_cookies(self, client, monkeypatch, db_session):
        from modules.services.magic_link_service import MagicLinkService

        email, _ = _register_user(client, monkeypatch)
        user = _get_user(db_session, email)
        token = MagicLinkService.generate_token(user, db_session)

        try:
            response = client.post("/api/auth/magic-link/verify", json={"token": token})
            assert response.status_code == 200, response.text

            data = response.json()
            assert data["mfa_required"] is False
            assert data["user"]["email"] == email
            # Browser-first: tokens travel as HttpOnly cookies, not in the body
            assert "access_token" not in data
            assert "auth" in response.cookies
            assert "refresh_token" in response.cookies

            # Session is actually usable
            me = client.get("/api/auth/me")
            assert me.status_code == 200
            assert me.json().get("email") == email
        finally:
            # client is session-scoped; don't leak the login into other tests
            client.cookies.clear()

    def test_verify_token_cannot_be_replayed(self, client, monkeypatch, db_session):
        from modules.services.magic_link_service import MagicLinkService

        email, _ = _register_user(client, monkeypatch)
        user = _get_user(db_session, email)
        token = MagicLinkService.generate_token(user, db_session)

        try:
            first = client.post("/api/auth/magic-link/verify", json={"token": token})
            assert first.status_code == 200
            replay = client.post("/api/auth/magic-link/verify", json={"token": token})
            assert replay.status_code == 401
        finally:
            client.cookies.clear()
