"""Auth tests for the internal credential proxy (Phase 4D).

modules/api/internal_credentials.py exposes /api/internal/credentials/secret
— the endpoint MCP sidecars + voice workers + livekit agents call to
resolve secrets without holding APP_SECRET themselves. This is the
load-bearing surface for the four-layer credential model described in
docs/architecture/CREDENTIAL_ARCHITECTURE.md.

If JWT auth on this endpoint is misconfigured (e.g. a future refactor
forgets the signature check, or a bad token decode lets unsigned data
through), every MCP container's credential reads become unauthenticated.
These tests exercise the documented contract:

  - 401: missing / non-bearer / forged / expired token
  - 400: ecosystem_id missing in both token claim and query
  - 403: ecosystem_id mismatch; non-whitelisted key prefix
  - 404: valid auth + whitelisted key but no secret resolved

The endpoint uses the canonical INTERNAL_SERVICE_JWT_SECRET (with
VOICE_SIDECAR_JWT_SECRET as a legacy alias) — these tests pin the
canonical name to a fixed value via env override so signatures are
deterministic.

Run:
    docker exec laborforge-dev-api-1 pytest tests/unit/test_internal_credentials_auth.py -v
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


# Fixed test secret. Tests override INTERNAL_SERVICE_JWT_SECRET via
# monkeypatch and sign their tokens with this value.
_TEST_SECRET = "test-internal-jwt-secret-do-not-use-anywhere-else"


@pytest.fixture(autouse=True)
def _override_jwt_secret(monkeypatch):
    """Pin the JWT signing secret for the lifetime of each test."""
    monkeypatch.setenv("INTERNAL_SERVICE_JWT_SECRET", _TEST_SECRET)
    # Clear the legacy alias so it doesn't accidentally accept tokens
    # signed under a different value.
    monkeypatch.delenv("VOICE_SIDECAR_JWT_SECRET", raising=False)


@pytest.fixture
def client():
    """Mount just the internal_credentials router on a fresh FastAPI app.

    Isolating the router (rather than using the full runtime.api app)
    keeps the test fast and avoids hard-to-debug interactions with the
    rest of the API surface.
    """
    from modules.api.internal_credentials import router

    app = FastAPI()
    app.include_router(router, prefix="/api")
    return TestClient(app)


def _make_token(
    *,
    ecosystem_id: int = 1,
    expires_in_seconds: int = 300,
    secret: str = _TEST_SECRET,
    skip_exp: bool = False,
    extra_claims: dict | None = None,
) -> str:
    """Build a JWT for the internal-credentials endpoint."""
    payload: dict = {"ecosystem_id": ecosystem_id}
    if not skip_exp:
        payload["exp"] = int(time.time()) + expires_in_seconds
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, secret, algorithm="HS256")


# ---------------------------------------------------------------------------
# 401 — token problems
# ---------------------------------------------------------------------------


class TestUnauthenticated:
    def test_no_authorization_header_returns_401(self, client):
        resp = client.get(
            "/api/internal/credentials/secret",
            params={"key": "api:test:k", "ecosystem_id": 1},
        )
        assert resp.status_code == 401
        assert "bearer" in resp.json()["detail"].lower()

    def test_non_bearer_scheme_returns_401(self, client):
        resp = client.get(
            "/api/internal/credentials/secret",
            params={"key": "api:test:k", "ecosystem_id": 1},
            headers={"Authorization": "Basic dXNlcjpwYXNz"},
        )
        assert resp.status_code == 401

    def test_bearer_with_empty_token_returns_401(self, client):
        resp = client.get(
            "/api/internal/credentials/secret",
            params={"key": "api:test:k", "ecosystem_id": 1},
            headers={"Authorization": "Bearer "},
        )
        assert resp.status_code == 401

    def test_garbage_token_returns_401(self, client):
        resp = client.get(
            "/api/internal/credentials/secret",
            params={"key": "api:test:k", "ecosystem_id": 1},
            headers={"Authorization": "Bearer not.a.valid.jwt"},
        )
        assert resp.status_code == 401


class TestForgedSignature:
    def test_token_signed_with_wrong_secret_returns_401(self, client):
        forged = _make_token(secret="wrong-secret-attacker-controls")
        resp = client.get(
            "/api/internal/credentials/secret",
            params={"key": "api:test:k", "ecosystem_id": 1},
            headers={"Authorization": f"Bearer {forged}"},
        )
        assert resp.status_code == 401

    def test_token_signed_with_alternative_algorithm_returns_401(self, client):
        # An attacker who can choose the alg could try RS256 + their public
        # key, hoping the verifier blindly trusts the alg header. Our
        # endpoint pins algorithms=["HS256"] — verify it.
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.hazmat.primitives import serialization

        rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = rsa_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        forged = jwt.encode(
            {"ecosystem_id": 1, "exp": int(time.time()) + 60},
            pem,
            algorithm="RS256",
        )
        resp = client.get(
            "/api/internal/credentials/secret",
            params={"key": "api:test:k", "ecosystem_id": 1},
            headers={"Authorization": f"Bearer {forged}"},
        )
        assert resp.status_code == 401


class TestExpiration:
    def test_expired_token_returns_401(self, client):
        # leeway is 10 seconds — go well past it.
        expired = _make_token(expires_in_seconds=-3600)
        resp = client.get(
            "/api/internal/credentials/secret",
            params={"key": "api:test:k", "ecosystem_id": 1},
            headers={"Authorization": f"Bearer {expired}"},
        )
        assert resp.status_code == 401

    def test_token_without_exp_claim_returns_401(self, client):
        # The endpoint requires {"exp"}. A token without it should be rejected
        # rather than silently treated as never-expiring.
        no_exp = _make_token(skip_exp=True)
        resp = client.get(
            "/api/internal/credentials/secret",
            params={"key": "api:test:k", "ecosystem_id": 1},
            headers={"Authorization": f"Bearer {no_exp}"},
        )
        assert resp.status_code == 401


# ---------------------------------------------------------------------------
# 400 — missing ecosystem_id
# ---------------------------------------------------------------------------


class TestMissingEcosystemId:
    def test_token_without_ecosystem_id_and_no_query_returns_400(self, client):
        # Build a token with no ecosystem_id claim. Query also omitted.
        token_no_eid = jwt.encode(
            {"exp": int(time.time()) + 300},
            _TEST_SECRET,
            algorithm="HS256",
        )
        resp = client.get(
            "/api/internal/credentials/secret",
            params={"key": "api:test:k"},
            headers={"Authorization": f"Bearer {token_no_eid}"},
        )
        assert resp.status_code == 400
        assert "ecosystem_id" in resp.json()["detail"].lower()


# ---------------------------------------------------------------------------
# 403 — cross-tenant token replay; non-whitelisted prefix
# ---------------------------------------------------------------------------


class TestEcosystemMismatch:
    def test_token_claim_does_not_match_query_returns_403(self, client):
        # Token says ecosystem 1; query says ecosystem 2. Classic
        # cross-tenant replay scenario.
        token = _make_token(ecosystem_id=1)
        resp = client.get(
            "/api/internal/credentials/secret",
            params={"key": "api:test:k", "ecosystem_id": 2},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 403
        assert "mismatch" in resp.json()["detail"].lower()


class TestKeyPrefixWhitelist:
    @pytest.mark.parametrize(
        "bad_prefix",
        [
            "admin:internal:key",
            "platform:secret:thing",
            "user:1:password",
            "internal:platform:thing",
            "noprefix_at_all",
        ],
    )
    def test_non_whitelisted_prefix_returns_403(self, client, bad_prefix):
        token = _make_token(ecosystem_id=1)
        resp = client.get(
            "/api/internal/credentials/secret",
            params={"key": bad_prefix, "ecosystem_id": 1},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 403, (
            f"Non-whitelisted key prefix {bad_prefix!r} should return 403, "
            f"got {resp.status_code}: {resp.text!r}"
        )

    @pytest.mark.parametrize(
        "good_prefix",
        ["api:openrouter:key", "tool:gh:token", "mcp:thing", "oauth:google:code", "system:k"],
    )
    def test_whitelisted_prefix_passes_auth_layer(self, client, good_prefix):
        # Whitelisted prefixes should clear the auth+prefix gates. They'll
        # land at the DB layer and either return the value (200) or fail
        # to resolve (404). Both are acceptable here — what we're proving
        # is the prefix wasn't blocked at the 403 gate.
        token = _make_token(ecosystem_id=1)
        resp = client.get(
            "/api/internal/credentials/secret",
            params={"key": good_prefix, "ecosystem_id": 1},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code in (200, 404, 500), (
            f"Whitelisted prefix {good_prefix!r} should not be blocked at "
            f"403; got {resp.status_code}: {resp.text!r}"
        )


# ---------------------------------------------------------------------------
# 404 — valid auth + whitelisted key, but secret doesn't exist
# ---------------------------------------------------------------------------


class TestSecretNotFound:
    def test_valid_auth_and_whitelisted_prefix_with_no_secret_returns_404(self, client):
        token = _make_token(ecosystem_id=999999)  # nonexistent ecosystem
        resp = client.get(
            "/api/internal/credentials/secret",
            params={
                "key": "api:definitely-not-a-real-provider:key",
                "ecosystem_id": 999999,
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        # 404 is the documented "secret not found" response. 500 is acceptable
        # when the cascade hits a real DB error against the nonexistent
        # ecosystem; either way it's NOT an auth bypass.
        assert resp.status_code in (404, 500)
