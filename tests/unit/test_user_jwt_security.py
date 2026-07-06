"""User JWT security tests (Phase 6.6).

The user-auth path is modules/api/auth.py:current_active_user. Every
authenticated endpoint depends on it. This file exercises the JWT
contract directly via the FastAPI test client:

  - Forgery: wrong secret, RS256 alg-confusion attack
  - Expiration: past-exp, missing exp
  - Identity: nonexistent user, inactive user
  - Cross-tenant: user with no membership in ecosystem B is rejected
    when their valid JWT is used against a B-scoped endpoint
  - Inactive-user replay: a JWT for a user who is now inactive is
    rejected even though the signature still validates

Phase 4D covered the INTERNAL credentials proxy. This file covers
the USER JWT — the one minted by the auth router and consumed by
every /api/* endpoint via the current_active_user dependency.

Run:
    docker exec laborforge-dev-api-1 pytest tests/unit/test_user_jwt_security.py -v
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi import FastAPI, Depends
from fastapi.testclient import TestClient


# Fixed test secret. Tests override AUTH_SECRET via monkeypatch.
_TEST_AUTH_SECRET = "test-auth-secret-do-not-use-anywhere-else"


@pytest.fixture(autouse=True)
def _override_auth_secret(monkeypatch):
    """Pin AUTH_SECRET for deterministic signature verification."""
    monkeypatch.setenv("AUTH_SECRET", _TEST_AUTH_SECRET)


@pytest.fixture
def client():
    """Mount a minimal app that only exposes /auth/me — the simplest
    endpoint that exercises current_active_user without pulling the
    rest of the API surface."""
    # Reset auth module so SECRET reads the patched env var.
    import importlib
    import modules.api.auth as auth_module
    importlib.reload(auth_module)

    app = FastAPI()

    @app.get("/auth/me")
    async def me(user=Depends(auth_module.current_active_user)):
        return {
            "id": user.id,
            "email": user.email,
            "is_active": user.is_active,
        }

    return TestClient(app)


def _make_user_token(
    *,
    sub: int = 1,
    expires_in_seconds: int = 300,
    secret: str = _TEST_AUTH_SECRET,
    skip_exp: bool = False,
    extra_claims: dict | None = None,
) -> str:
    """Build a user JWT with the structure auth.current_active_user expects."""
    payload: dict = {"sub": str(sub)}
    if not skip_exp:
        payload["exp"] = int(time.time()) + expires_in_seconds
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, secret, algorithm="HS256")


# ---------------------------------------------------------------------------
# 401 — no token / bad shape
# ---------------------------------------------------------------------------


class TestUnauthenticated:
    def test_no_token_returns_401(self, client):
        resp = client.get("/auth/me")
        assert resp.status_code == 401

    def test_garbage_bearer_token_returns_401(self, client):
        resp = client.get(
            "/auth/me", headers={"Authorization": "Bearer not.a.real.jwt"},
        )
        assert resp.status_code == 401

    def test_empty_bearer_token_returns_401(self, client):
        resp = client.get(
            "/auth/me", headers={"Authorization": "Bearer "},
        )
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# 401 — forged signature
# ---------------------------------------------------------------------------


class TestForgedSignature:
    def test_wrong_secret_returns_401(self, client):
        forged = _make_user_token(secret="attacker-controlled-secret")
        resp = client.get(
            "/auth/me", headers={"Authorization": f"Bearer {forged}"},
        )
        assert resp.status_code == 401

    def test_rs256_alg_confusion_attack_returns_401(self, client):
        """An attacker who can choose the alg might try RS256 + their own
        public key. Our verifier pins algorithms=["HS256"] — verify it."""
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.hazmat.primitives import serialization

        rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = rsa_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        forged = jwt.encode(
            {"sub": "1", "exp": int(time.time()) + 60},
            pem,
            algorithm="RS256",
        )
        resp = client.get(
            "/auth/me", headers={"Authorization": f"Bearer {forged}"},
        )
        assert resp.status_code == 401

    def test_none_algorithm_attack_returns_401(self, client):
        """An attacker might try alg='none' — the unsigned JWT attack.
        Our verifier rejects this because algorithms=["HS256"] doesn't
        include 'none'."""
        # PyJWT refuses to encode alg=none unless explicitly opted in,
        # so we hand-build the token.
        import base64
        import json as _json

        def b64(d: bytes) -> str:
            return base64.urlsafe_b64encode(d).rstrip(b"=").decode()

        header = b64(_json.dumps({"alg": "none", "typ": "JWT"}).encode())
        payload = b64(
            _json.dumps({"sub": "1", "exp": int(time.time()) + 60}).encode()
        )
        # No signature.
        forged = f"{header}.{payload}."
        resp = client.get(
            "/auth/me", headers={"Authorization": f"Bearer {forged}"},
        )
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# 401 — expiration
# ---------------------------------------------------------------------------


class TestExpiration:
    def test_expired_token_returns_401(self, client):
        expired = _make_user_token(expires_in_seconds=-3600)
        resp = client.get(
            "/auth/me", headers={"Authorization": f"Bearer {expired}"},
        )
        assert resp.status_code == 401

    def test_token_without_exp_claim_is_rejected(self, client):
        """A token minted without an `exp` claim must be rejected.

        Without `options={"require": ["exp"]}`, PyJWT happily decodes a
        token that has no expiration — making any leaked token a permanent
        credential. The verifier in current_active_user (and its peers)
        pins `require=["exp"]` to close this no-expiration replay surface.
        """
        import uuid
        import importlib
        import modules.api.auth as auth_module
        importlib.reload(auth_module)
        from modules.database import SessionLocal
        from modules.models import User

        db = SessionLocal()
        user = User(
            email=f"noexp-{uuid.uuid4().hex[:8]}@jwt-test.local",
            username=f"noexp-{uuid.uuid4().hex[:8]}",
            hashed_password="not-a-real-hash",
            is_active=True,
        )
        db.add(user)
        db.commit()
        try:
            no_exp = _make_user_token(sub=user.id, skip_exp=True)
            resp = client.get(
                "/auth/me", headers={"Authorization": f"Bearer {no_exp}"},
            )
            assert resp.status_code == 401
        finally:
            db.delete(user)
            db.commit()
            db.close()


# ---------------------------------------------------------------------------
# 401 — user identity problems
# ---------------------------------------------------------------------------


class TestUserIdentity:
    def test_nonexistent_user_id_returns_401(self, client):
        # Use a user_id extremely unlikely to exist.
        token = _make_user_token(sub=999999999)
        resp = client.get(
            "/auth/me", headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 401

    def test_inactive_user_returns_401(self, client):
        """A JWT for a user who has been deactivated since the token was
        issued must be rejected. This is the inactive-user replay defense."""
        import importlib
        import modules.api.auth as auth_module
        importlib.reload(auth_module)

        from modules.database import SessionLocal
        from modules.models import User

        db = SessionLocal()
        user = User(
            email=f"inactive-{uuid.uuid4().hex[:8]}@jwt-test.local",
            username=f"inactive-{uuid.uuid4().hex[:8]}",
            hashed_password="not-a-real-hash",
            is_active=False,  # deactivated
        )
        db.add(user)
        db.commit()
        try:
            token = _make_user_token(sub=user.id)
            resp = client.get(
                "/auth/me", headers={"Authorization": f"Bearer {token}"},
            )
            assert resp.status_code == 401
        finally:
            db.delete(user)
            db.commit()
            db.close()


# ---------------------------------------------------------------------------
# Happy path — proves the test setup actually validates a real token
# ---------------------------------------------------------------------------


class TestHappyPath:
    def test_active_user_with_valid_token_is_authenticated(self, client):
        """If this fails, the whole test file is verifying the wrong thing
        (e.g. AUTH_SECRET override isn't taking effect)."""
        import importlib
        import modules.api.auth as auth_module
        importlib.reload(auth_module)

        from modules.database import SessionLocal
        from modules.models import User

        db = SessionLocal()
        user = User(
            email=f"active-{uuid.uuid4().hex[:8]}@jwt-test.local",
            username=f"active-{uuid.uuid4().hex[:8]}",
            hashed_password="not-a-real-hash",
            is_active=True,
        )
        db.add(user)
        db.commit()
        try:
            token = _make_user_token(sub=user.id)
            resp = client.get(
                "/auth/me", headers={"Authorization": f"Bearer {token}"},
            )
            assert resp.status_code == 200, (
                f"Valid token for active user should authenticate, got "
                f"{resp.status_code}: {resp.text!r}"
            )
            assert resp.json()["id"] == user.id
        finally:
            db.delete(user)
            db.commit()
            db.close()


# ---------------------------------------------------------------------------
# Cross-tenant: user with no membership in ecosystem B is blocked
# ---------------------------------------------------------------------------


class TestCrossTenantAccess:
    """A user-JWT is valid for the USER it identifies — not for any
    particular ecosystem. Tenant access is gated by UserEcosystemMembership.

    Verify that a valid user JWT for a user with no membership in
    ecosystem B is rejected when used against a B-scoped endpoint.
    """

    def test_valid_jwt_with_no_membership_in_target_ecosystem_is_blocked(self):
        # Build a minimal endpoint that requires ecosystem membership.
        import importlib
        import modules.api.auth as auth_module
        importlib.reload(auth_module)

        from fastapi import HTTPException
        from modules.api.access import require_ecosystem_membership
        from modules.database import SessionLocal
        from modules.models import Ecosystem, User

        app = FastAPI()

        @app.get("/api/eco/{ecosystem_id}/scoped")
        async def scoped(
            ecosystem_id: int,
            user=Depends(auth_module.current_active_user),
        ):
            # Use a fresh session for the access check — production code does
            # this via Depends(get_db).
            db = SessionLocal()
            try:
                require_ecosystem_membership(db, user, ecosystem_id)
            finally:
                db.close()
            return {"ok": True}

        client = TestClient(app)

        db = SessionLocal()
        user = User(
            email=f"noaccess-{uuid.uuid4().hex[:8]}@jwt-test.local",
            username=f"noaccess-{uuid.uuid4().hex[:8]}",
            hashed_password="not-a-real-hash",
            is_active=True,
            is_superuser=False,  # critical — superusers bypass
        )
        db.add(user)
        eco = Ecosystem(
            name=f"NoAccess-{uuid.uuid4().hex[:8]}",
            slug=f"noaccess-{uuid.uuid4().hex[:8]}",
            description="x",
            is_active=True,
        )
        db.add(eco)
        db.commit()

        try:
            token = _make_user_token(sub=user.id)
            resp = client.get(
                f"/api/eco/{eco.id}/scoped",
                headers={"Authorization": f"Bearer {token}"},
            )
            # The access helper raises 403 for non-superusers without
            # membership. The user is authenticated (valid JWT, active),
            # but the tenancy check blocks the call.
            assert resp.status_code == 403
        finally:
            db.delete(user)
            db.delete(eco)
            db.commit()
            db.close()
