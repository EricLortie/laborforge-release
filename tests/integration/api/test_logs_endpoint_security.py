import uuid

from fastapi.testclient import TestClient

from modules.database import SessionLocal
from modules.models import Ecosystem, User, UserEcosystemMembership
from runtime.api import app


def _create_non_superuser() -> tuple[int, int, str]:
    from modules.api.auth import pwd_context

    db = SessionLocal()
    try:
        ecosystem = Ecosystem(
            name="Logs Security Test Ecosystem",
            slug=f"logs-security-{uuid.uuid4().hex[:8]}",
            is_active=True,
        )
        db.add(ecosystem)
        db.commit()
        db.refresh(ecosystem)

        email = f"logs-user-{uuid.uuid4().hex[:8]}@test.local"
        user = User(
            email=email,
            username=f"logs_user_{uuid.uuid4().hex[:8]}",
            hashed_password=pwd_context.hash("testpassword123"),
            is_active=True,
            is_superuser=False,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        db.add(
            UserEcosystemMembership(
                user_id=user.id,
                ecosystem_id=ecosystem.id,
                role="member",
            )
        )
        db.commit()

        return user.id, ecosystem.id, email
    finally:
        db.close()


def _cleanup_non_superuser(user_id: int, ecosystem_id: int) -> None:
    db = SessionLocal()
    try:
        db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == user_id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id,
        ).delete(synchronize_session=False)
        db.query(User).filter(User.id == user_id).delete(synchronize_session=False)
        db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def test_logs_endpoints_require_authentication():
    client = TestClient(app)
    for path in ("/api/logs/stats", "/api/logs/debug", "/api/logs/entries"):
        response = client.get(path)
        assert response.status_code == 401, f"{path} should require authentication"


def test_logs_endpoints_require_superuser():
    user_id, ecosystem_id, email = _create_non_superuser()
    try:
        client = TestClient(app)
        login = client.post("/api/auth/login", json={"email": email, "password": "testpassword123"})
        assert login.status_code == 200, login.text
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(ecosystem_id)}

        for path in ("/api/logs/stats", "/api/logs/debug", "/api/logs/entries"):
            response = client.get(path, headers=headers)
            assert response.status_code == 403, f"{path} should require superuser"
    finally:
        _cleanup_non_superuser(user_id=user_id, ecosystem_id=ecosystem_id)
