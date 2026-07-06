import pytest
from fastapi.testclient import TestClient
from runtime.api import app
import os
import uuid
from modules.models import PendingInvite, User, Ecosystem, UserEcosystemMembership
from sqlalchemy.orm import Session
from modules.database import SessionLocal
from datetime import datetime, timedelta, timezone

client = TestClient(app)
# Use the platform password hashing helper (passlib-free)
from modules.api.auth import pwd_context

def _patch_email_provider_ok(monkeypatch):
    """
    Patch the email provider used by invite flows so tests don't require SMTP.
    The invite endpoint treats email as best-effort; this makes "email_sent" deterministic.
    """
    class _MockProvider:
        def send(self, to_email, subject, body):
            # Keep it simple and side-effect free.
            return True

    monkeypatch.setattr("modules.api.auth.get_email_provider", lambda: _MockProvider())

@pytest.fixture
def ecosystem_slug():
    return f"pytest-ecosystem-{uuid.uuid4().hex[:10]}"

@pytest.fixture
def setup_ecosystem(ecosystem_slug):
    db = SessionLocal()
    # Create ecosystem with slug
    eco = Ecosystem(name=f"Pytest Ecosystem {ecosystem_slug}", slug=ecosystem_slug)
    db.add(eco)
    db.commit()
    db.refresh(eco)
    # Capture values before closing session (eco becomes detached after close)
    eco_id = eco.id
    eco_slug = eco.slug
    db.close()
    try:
        yield {"id": eco_id, "slug": eco_slug, "name": eco.name}
    finally:
        # IMPORTANT:
        # This test can run in post-reset smoke mode (PYTEST_DB_MODE=shared), which targets the real seeded DB.
        # Always clean up the ecosystem so we don't pollute the UI with "Pytest Ecosystem ..." entries.
        db = SessionLocal()
        try:
            # Clean up users created via memberships in this ecosystem (e.g., invitee users)
            membership_user_ids = [m.user_id for m in db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.ecosystem_id == eco_id
            ).all()]

            # Best-effort cleanup of dependent rows first (in case FK cascade isn't configured).
            db.query(PendingInvite).filter(PendingInvite.ecosystem_id == eco_id).delete(synchronize_session=False)
            db.query(UserEcosystemMembership).filter(UserEcosystemMembership.ecosystem_id == eco_id).delete(synchronize_session=False)

            # Delete ecosystem row
            eco_row = db.query(Ecosystem).filter(Ecosystem.id == eco_id).first()
            if eco_row is not None:
                db.delete(eco_row)

            # Clean up users that were only members of this ecosystem (test-created users)
            for user_id in membership_user_ids:
                # Only delete if user has no other memberships (test user, not seeded user)
                remaining = db.query(UserEcosystemMembership).filter(UserEcosystemMembership.user_id == user_id).count()
                if remaining == 0:
                    user = db.query(User).filter(User.id == user_id).first()
                    if user and user.email.endswith('@example.com'):  # Extra safety: only delete test emails
                        db.delete(user)

            db.commit()
        finally:
            db.close()

@pytest.fixture
def invitee_email():
    return f"invitee-{uuid.uuid4().hex[:10]}@example.com"

@pytest.fixture
def admin_user(setup_ecosystem):
    db = SessionLocal()
    email = f"admin-{uuid.uuid4().hex[:10]}@example.com"
    username = email.split("@")[0]
    password = "adminpass123"
    user = User(
        email=email,
        username=username,
        hashed_password=pwd_context.hash(password),
        is_active=True,
        is_superuser=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    # Capture user_id before closing session (user becomes detached after close)
    user_id = user.id
    # Add admin membership
    membership = UserEcosystemMembership(user_id=user_id, ecosystem_id=setup_ecosystem['id'], role="admin")
    db.add(membership)
    db.commit()
    db.close()
    try:
        yield {"email": email, "password": password, "ecosystem_id": setup_ecosystem['id'], "slug": setup_ecosystem['slug'], "user_id": user_id}
    finally:
        # Best-effort cleanup for shared DB runs.
        db = SessionLocal()
        try:
            db.query(UserEcosystemMembership).filter(UserEcosystemMembership.user_id == user_id).delete(synchronize_session=False)
            u = db.query(User).filter(User.id == user_id).first()
            if u is not None:
                db.delete(u)
            db.commit()
        finally:
            db.close()

def _login_and_get_token(email: str, password: str) -> str:
    # Prefer the app's custom JSON login endpoint for integration tests.
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200
    data = resp.json()
    assert "access_token" in data
    return data["access_token"]

# --- Mock email provider for dev ---
def mock_send_email(to_email, subject, body):
    print(f"[MOCK EMAIL] To: {to_email}, Subject: {subject}, Body: {body}")
    return True

# --- Test inviting a new user to an ecosystem (slug-based) ---
def test_invite_new_user(monkeypatch, admin_user, invitee_email):
    _patch_email_provider_ok(monkeypatch)
    token = _login_and_get_token(admin_user["email"], admin_user["password"])
    # Login as admin (simulate session/cookie if needed)
    # Invite new user
    response = client.post(
        f"/api/ecosystems/{admin_user['slug']}/invite",
        headers={"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(admin_user["ecosystem_id"])},
        params={"email": invitee_email}
    )
    assert response.status_code in (200, 201)
    data = response.json()
    assert "invite_link" in data
    assert "email_sent" in data
    # Check PendingInvite exists
    db = SessionLocal()
    pending = db.query(PendingInvite).filter_by(email=invitee_email, ecosystem_id=admin_user["ecosystem_id"]).first()
    assert pending is not None
    db.close()

def test_invite_returns_link_when_email_send_fails(monkeypatch, admin_user):
    """Tier 1 requirement: email is best-effort; invite_link must always be returned."""
    def _raise_provider_error():
        raise RuntimeError("Email provider not configured")

    monkeypatch.setattr("modules.api.auth.get_email_provider", _raise_provider_error)
    token = _login_and_get_token(admin_user["email"], admin_user["password"])

    response = client.post(
        f"/api/ecosystems/{admin_user['slug']}/invite",
        headers={"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(admin_user["ecosystem_id"])},
        params={"email": "invitee-fail-email@example.com"},
    )
    assert response.status_code in (200, 201)
    data = response.json()
    assert "invite_link" in data
    assert data.get("email_sent") is False
    assert isinstance(data.get("email_error"), str) and data["email_error"]

# --- Test accepting an invite with valid token ---
def test_accept_invite_valid(monkeypatch, setup_ecosystem, invitee_email):
    _patch_email_provider_ok(monkeypatch)
    db = SessionLocal()
    # Create pending invite. Tokens are hashed at rest; tests must mint the
    # raw value, hash it for storage, and pass plaintext to the API.
    from modules.security.token_security import hash_token
    token = f"testtoken-{uuid.uuid4().hex}"
    pending = PendingInvite(token_hash=hash_token(token), email=invitee_email, ecosystem_id=setup_ecosystem['id'], expires_at=datetime.now(timezone.utc) + timedelta(days=3650))
    db.add(pending)
    db.commit()
    db.close()
    # Accept invite
    response = client.post(
        f"/api/ecosystem/{setup_ecosystem['slug']}/accept-invite",
        json={"token": token, "email": invitee_email, "password": "newpass123"}
    )
    assert response.status_code in (200, 201)
    data = response.json()
    assert "joined ecosystem" in data["message"]
    # Check user and membership
    db = SessionLocal()
    user = db.query(User).filter_by(email=invitee_email).first()
    assert user is not None
    assert pwd_context.verify("newpass123", user.hashed_password)
    membership = db.query(UserEcosystemMembership).filter_by(user_id=user.id, ecosystem_id=setup_ecosystem['id']).first()
    assert membership is not None
    # Check invite marked as accepted (look up by hash, not raw)
    invite = db.query(PendingInvite).filter_by(token_hash=hash_token(token)).first()
    assert invite.accepted is True
    db.close()

# --- Test accepting an invite with expired token ---
def test_accept_invite_expired(monkeypatch, setup_ecosystem, invitee_email):
    _patch_email_provider_ok(monkeypatch)
    db = SessionLocal()
    from datetime import datetime, timedelta
    from modules.security.token_security import hash_token
    token = f"expiredtoken-{uuid.uuid4().hex}"
    expired_at = datetime.now(timezone.utc) - timedelta(hours=1)
    pending = PendingInvite(token_hash=hash_token(token), email=invitee_email, ecosystem_id=setup_ecosystem['id'], expires_at=expired_at)
    db.add(pending)
    db.commit()
    db.close()
    response = client.post(
        f"/api/ecosystem/{setup_ecosystem['slug']}/accept-invite",
        json={"token": token, "email": invitee_email, "password": "newpass123"}
    )
    assert response.status_code == 400
    assert "expired" in response.json()["detail"]

# --- Test accepting an invite with invalid token ---
def test_accept_invite_invalid_token(monkeypatch, setup_ecosystem, invitee_email):
    _patch_email_provider_ok(monkeypatch)
    response = client.post(
        f"/api/ecosystem/{setup_ecosystem['slug']}/accept-invite",
        json={"token": "badtoken", "email": invitee_email, "password": "newpass123"}
    )
    assert response.status_code == 400
    assert "Invalid" in response.json()["detail"]

# --- Ecosystem-admin invite management (Tier 1) ---
def test_ecosystem_admin_list_invites(admin_user, setup_ecosystem, invitee_email, monkeypatch):
    _patch_email_provider_ok(monkeypatch)
    token = _login_and_get_token(admin_user["email"], admin_user["password"])
    # Create a pending invite
    db = SessionLocal()
    from modules.security.token_security import hash_token
    invite_token = f"admintesttoken-{uuid.uuid4().hex}"
    pending = PendingInvite(token_hash=hash_token(invite_token), email=invitee_email, ecosystem_id=setup_ecosystem['id'], expires_at=datetime.now(timezone.utc) + timedelta(days=3650))
    db.add(pending)
    db.commit()
    invite_id = pending.id
    db.close()
    # List invites for ecosystem. Token plaintext is no longer surfaced; we
    # assert the row is present by id/email instead.
    response = client.get(
        f"/api/ecosystems/{setup_ecosystem['slug']}/invites",
        headers={"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(setup_ecosystem['id'])},
    )
    assert response.status_code == 200
    data = response.json()
    assert any(i["id"] == invite_id and i["email"] == invitee_email for i in data)

def test_ecosystem_admin_revoke_invite(admin_user, setup_ecosystem, invitee_email, monkeypatch):
    _patch_email_provider_ok(monkeypatch)
    token = _login_and_get_token(admin_user["email"], admin_user["password"])
    db = SessionLocal()
    from modules.security.token_security import hash_token
    invite_token = f"admintesttoken3-{uuid.uuid4().hex}"
    pending = PendingInvite(token_hash=hash_token(invite_token), email=invitee_email, ecosystem_id=setup_ecosystem['id'], expires_at=datetime.now(timezone.utc) + timedelta(days=3650))
    db.add(pending)
    db.commit()
    invite_id = pending.id
    db.close()
    response = client.delete(
        f"/api/ecosystems/{setup_ecosystem['slug']}/invites/{invite_id}",
        headers={"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(setup_ecosystem['id'])},
    )
    assert response.status_code == 200
    db = SessionLocal()
    deleted = db.query(PendingInvite).filter_by(id=invite_id).first()
    assert deleted is None
    db.close()

def test_ecosystem_admin_resend_invite(admin_user, setup_ecosystem, invitee_email, monkeypatch):
    _patch_email_provider_ok(monkeypatch)
    token = _login_and_get_token(admin_user["email"], admin_user["password"])
    db = SessionLocal()
    from modules.security.token_security import hash_token
    invite_token = f"admintesttoken4-{uuid.uuid4().hex}"
    pending = PendingInvite(token_hash=hash_token(invite_token), email=invitee_email, ecosystem_id=setup_ecosystem['id'], expires_at=datetime.now(timezone.utc) + timedelta(days=3650))
    db.add(pending)
    db.commit()
    invite_id = pending.id
    db.close()
    response = client.post(
        f"/api/ecosystems/{setup_ecosystem['slug']}/invites/{invite_id}/resend",
        headers={"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(setup_ecosystem['id'])},
    )
    assert response.status_code == 200
    data = response.json()
    assert "invite_link" in data 