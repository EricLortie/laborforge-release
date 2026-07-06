"""Unit tests for modules/mcp/auth_minters.py.

Covers the platform-generic dispatch and the shared-secret-JWT path that
external tenant integrations (POLYGONE x Liminal first, others to follow)
rely on. The OAuth path is exercised indirectly elsewhere; here we only
verify dispatch picks the right minter.
"""

from __future__ import annotations

import time
from unittest.mock import MagicMock

import jwt
import pytest

from modules.mcp.auth_minters import (
    NoAuthMinter,
    OAuthMinter,
    SharedSecretJwtMinter,
    get_minter,
    mint_auth_headers,
)


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------


def _make_definition(*, auth_type, capability_metadata=None, required_secrets=None):
    definition = MagicMock()
    definition.id = 42
    definition.name = "liminal-game"
    definition.auth_type = auth_type
    definition.capability_metadata = capability_metadata or {}
    definition.required_secrets = required_secrets or []
    return definition


def _make_instance(*, ecosystem_id=7, secrets=None, definition_id=42):
    instance = MagicMock()
    instance.id = 101
    instance.definition_id = definition_id
    instance.ecosystem_id = ecosystem_id
    instance.secrets = secrets if secrets is not None else {}
    return instance


def _make_db_with_ecosystem(slug="polygone"):
    """Build a mock Session that returns an Ecosystem with the given slug."""
    db = MagicMock()
    eco = MagicMock()
    eco.slug = slug
    db.query.return_value.filter.return_value.first.return_value = eco
    return db


# ----------------------------------------------------------------------------
# Registry / dispatch
# ----------------------------------------------------------------------------


def test_registry_returns_correct_minter_for_each_auth_type():
    assert isinstance(get_minter("none"), NoAuthMinter)
    assert isinstance(get_minter("static"), NoAuthMinter)
    assert isinstance(get_minter("oauth"), OAuthMinter)
    assert isinstance(get_minter("shared_secret_jwt"), SharedSecretJwtMinter)
    assert isinstance(get_minter("api_key"), SharedSecretJwtMinter)
    assert isinstance(get_minter(None), NoAuthMinter)
    assert isinstance(get_minter("future-unknown-type"), NoAuthMinter)


def test_no_auth_minter_returns_empty():
    server = _make_instance()
    definition = _make_definition(auth_type="none")
    db = MagicMock()
    assert NoAuthMinter().mint_headers(server, definition, db) == {}


# ----------------------------------------------------------------------------
# Shared-secret JWT
# ----------------------------------------------------------------------------


def _jwt_config(**overrides):
    config = {
        "issuer": "laborforge-platform",
        "audience": "liminal-mcp",
        "algorithm": "HS256",
        "lifetime_seconds": 300,
        "signing_secret_key": "LIMINAL_AUTH_SECRET",
        "sub_template": "laborforge:tenant:{ecosystem_slug}",
    }
    config.update(overrides)
    return config


def test_shared_secret_jwt_mints_valid_token():
    secret = "test-shared-secret"
    definition = _make_definition(
        auth_type="shared_secret_jwt",
        capability_metadata={"auth_config": {"jwt": _jwt_config()}},
        required_secrets=[{"name": "LIMINAL_AUTH_SECRET", "env_var": "LIMINAL_AUTH_SECRET"}],
    )
    server = _make_instance(secrets={"LIMINAL_AUTH_SECRET": secret})
    db = _make_db_with_ecosystem("polygone")

    headers = SharedSecretJwtMinter().mint_headers(server, definition, db)

    assert "Authorization" in headers
    assert headers["Authorization"].startswith("Bearer ")

    token = headers["Authorization"].removeprefix("Bearer ")
    # The minter doesn't gate on aud — verify it ourselves to confirm the claim.
    payload = jwt.decode(token, secret, algorithms=["HS256"], audience="liminal-mcp")

    assert payload["iss"] == "laborforge-platform"
    assert payload["aud"] == "liminal-mcp"
    assert payload["sub"] == "laborforge:tenant:polygone"
    assert payload["tenant"] == "polygone"
    assert "iat" in payload and "exp" in payload
    assert payload["exp"] - payload["iat"] == 300


def test_shared_secret_jwt_emits_extra_claims():
    """Liminal's PlatformAccessService REQUIRES a `role` claim and reads
    `platform_id`. Both travel via auth_config.jwt.extra_claims and must be
    merged verbatim into the minted token — without `role`, every Liminal
    tools/call is rejected with "Missing required claim 'role'"."""
    secret = "extra-claims-secret"
    definition = _make_definition(
        auth_type="shared_secret_jwt",
        capability_metadata={"auth_config": {"jwt": _jwt_config(
            extra_claims={"role": "admin", "platform_id": "laborforge"}
        )}},
        required_secrets=[{"name": "LIMINAL_AUTH_SECRET"}],
    )
    server = _make_instance(secrets={"LIMINAL_AUTH_SECRET": secret})
    db = _make_db_with_ecosystem("polygone")

    headers = SharedSecretJwtMinter().mint_headers(server, definition, db)
    token = headers["Authorization"].removeprefix("Bearer ")
    payload = jwt.decode(token, secret, algorithms=["HS256"], audience="liminal-mcp")

    assert payload["role"] == "admin"
    assert payload["platform_id"] == "laborforge"
    # Registered claims still present alongside the extras.
    assert payload["iss"] == "laborforge-platform"
    assert payload["sub"] == "laborforge:tenant:polygone"


def test_shared_secret_jwt_extra_claims_cannot_override_registered_claims():
    """extra_claims is additive only — it must never clobber the registered
    claims (iss/aud/sub/iat/exp/tenant) the minter computes itself."""
    secret = "no-override-secret"
    definition = _make_definition(
        auth_type="shared_secret_jwt",
        capability_metadata={"auth_config": {"jwt": _jwt_config(
            extra_claims={"iss": "evil-issuer", "sub": "evil-sub", "role": "admin"}
        )}},
        required_secrets=[{"name": "LIMINAL_AUTH_SECRET"}],
    )
    server = _make_instance(secrets={"LIMINAL_AUTH_SECRET": secret})
    db = _make_db_with_ecosystem("polygone")

    headers = SharedSecretJwtMinter().mint_headers(server, definition, db)
    token = headers["Authorization"].removeprefix("Bearer ")
    payload = jwt.decode(token, secret, algorithms=["HS256"], audience="liminal-mcp")

    assert payload["iss"] == "laborforge-platform"          # not overridden
    assert payload["sub"] == "laborforge:tenant:polygone"   # not overridden
    assert payload["role"] == "admin"                       # additive claim applied


def test_shared_secret_jwt_emits_kid_header_by_default():
    """Liminal (Microsoft.IdentityModel) rejects tokens lacking `kid` (IDX10503).

    The default kid is derived from the audience + signing_secret_key — both
    non-secret manifest config. This regression test guards against silently
    dropping the kid header in a refactor.
    """
    secret = "kid-default-secret"
    definition = _make_definition(
        auth_type="shared_secret_jwt",
        capability_metadata={"auth_config": {"jwt": _jwt_config()}},
        required_secrets=[{"name": "LIMINAL_AUTH_SECRET", "env_var": "LIMINAL_AUTH_SECRET"}],
    )
    server = _make_instance(secrets={"LIMINAL_AUTH_SECRET": secret})
    db = _make_db_with_ecosystem("polygone")

    headers = SharedSecretJwtMinter().mint_headers(server, definition, db)
    token = headers["Authorization"].removeprefix("Bearer ")

    unverified = jwt.get_unverified_header(token)
    assert unverified.get("kid") == "laborforge.liminal-mcp.LIMINAL_AUTH_SECRET"
    assert unverified.get("alg") == "HS256"


def test_shared_secret_jwt_honors_explicit_kid_override():
    """Operator-set `auth_config.jwt.kid` takes precedence over the derived default."""
    secret = "kid-override-secret"
    definition = _make_definition(
        auth_type="shared_secret_jwt",
        capability_metadata={
            "auth_config": {"jwt": _jwt_config(kid="custom-rotation-key-2026q2")}
        },
        required_secrets=[{"name": "LIMINAL_AUTH_SECRET"}],
    )
    server = _make_instance(secrets={"LIMINAL_AUTH_SECRET": secret})
    db = _make_db_with_ecosystem("polygone")

    headers = SharedSecretJwtMinter().mint_headers(server, definition, db)
    token = headers["Authorization"].removeprefix("Bearer ")

    unverified = jwt.get_unverified_header(token)
    assert unverified.get("kid") == "custom-rotation-key-2026q2"


def test_shared_secret_jwt_kid_falls_back_to_resolved_secret_name():
    """When `signing_secret_key` is omitted, kid uses the resolved required-secret name."""
    secret = "kid-fallback-secret"
    config = _jwt_config()
    del config["signing_secret_key"]
    definition = _make_definition(
        auth_type="shared_secret_jwt",
        capability_metadata={"auth_config": {"jwt": config}},
        required_secrets=[{"name": "LIMINAL_AUTH_SECRET", "env_var": "LIMINAL_AUTH_SECRET"}],
    )
    server = _make_instance(secrets={"LIMINAL_AUTH_SECRET": secret})
    db = _make_db_with_ecosystem("polygone")

    headers = SharedSecretJwtMinter().mint_headers(server, definition, db)
    token = headers["Authorization"].removeprefix("Bearer ")

    unverified = jwt.get_unverified_header(token)
    assert unverified.get("kid") == "laborforge.liminal-mcp.LIMINAL_AUTH_SECRET"


def test_shared_secret_jwt_uses_first_required_secret_when_no_explicit_key():
    secret = "secret-by-required-fallback"
    config = _jwt_config()
    del config["signing_secret_key"]
    definition = _make_definition(
        auth_type="shared_secret_jwt",
        capability_metadata={"auth_config": {"jwt": config}},
        required_secrets=[{"name": "LIMINAL_AUTH_SECRET", "env_var": "LIMINAL_AUTH_SECRET"}],
    )
    server = _make_instance(secrets={"LIMINAL_AUTH_SECRET": secret})
    db = _make_db_with_ecosystem("polygone")

    headers = SharedSecretJwtMinter().mint_headers(server, definition, db)
    token = headers["Authorization"].removeprefix("Bearer ")
    jwt.decode(token, secret, algorithms=["HS256"], audience="liminal-mcp")  # would raise on bad sig


def test_shared_secret_jwt_skips_when_no_signing_secret():
    definition = _make_definition(
        auth_type="shared_secret_jwt",
        capability_metadata={"auth_config": {"jwt": _jwt_config()}},
        required_secrets=[{"name": "LIMINAL_AUTH_SECRET"}],
    )
    server = _make_instance(secrets={})
    db = _make_db_with_ecosystem("polygone")

    assert SharedSecretJwtMinter().mint_headers(server, definition, db) == {}


def test_shared_secret_jwt_skips_when_no_auth_config_block():
    definition = _make_definition(
        auth_type="shared_secret_jwt",
        capability_metadata={},
        required_secrets=[{"name": "LIMINAL_AUTH_SECRET"}],
    )
    server = _make_instance(secrets={"LIMINAL_AUTH_SECRET": "x"})
    db = _make_db_with_ecosystem("polygone")

    assert SharedSecretJwtMinter().mint_headers(server, definition, db) == {}


def test_shared_secret_jwt_skips_unsupported_algorithm():
    definition = _make_definition(
        auth_type="shared_secret_jwt",
        capability_metadata={
            "auth_config": {"jwt": _jwt_config(algorithm="RS256")}
        },
        required_secrets=[{"name": "LIMINAL_AUTH_SECRET"}],
    )
    server = _make_instance(secrets={"LIMINAL_AUTH_SECRET": "x"})
    db = _make_db_with_ecosystem("polygone")

    assert SharedSecretJwtMinter().mint_headers(server, definition, db) == {}


def test_shared_secret_jwt_skips_when_issuer_or_audience_missing():
    config = _jwt_config()
    del config["audience"]
    definition = _make_definition(
        auth_type="shared_secret_jwt",
        capability_metadata={"auth_config": {"jwt": config}},
        required_secrets=[{"name": "LIMINAL_AUTH_SECRET"}],
    )
    server = _make_instance(secrets={"LIMINAL_AUTH_SECRET": "x"})
    db = _make_db_with_ecosystem("polygone")

    assert SharedSecretJwtMinter().mint_headers(server, definition, db) == {}


def test_shared_secret_jwt_omits_tenant_for_platform_scoped_server():
    """Platform-scoped servers (ecosystem_id=None) get no `tenant` claim."""
    secret = "platform-secret"
    definition = _make_definition(
        auth_type="shared_secret_jwt",
        capability_metadata={"auth_config": {"jwt": _jwt_config()}},
        required_secrets=[{"name": "LIMINAL_AUTH_SECRET"}],
    )
    server = _make_instance(ecosystem_id=None, secrets={"LIMINAL_AUTH_SECRET": secret})
    db = MagicMock()  # never queried because ecosystem_id is None

    headers = SharedSecretJwtMinter().mint_headers(server, definition, db)
    token = headers["Authorization"].removeprefix("Bearer ")
    payload = jwt.decode(token, secret, algorithms=["HS256"], audience="liminal-mcp")

    assert "tenant" not in payload
    assert payload["sub"] == "laborforge:tenant:unknown"


def test_shared_secret_jwt_emits_scopes_when_declared():
    secret = "scoped-secret"
    definition = _make_definition(
        auth_type="shared_secret_jwt",
        capability_metadata={
            "auth_config": {
                "jwt": _jwt_config(scopes=["liminal.observe", "liminal.command"])
            }
        },
        required_secrets=[{"name": "LIMINAL_AUTH_SECRET"}],
    )
    server = _make_instance(secrets={"LIMINAL_AUTH_SECRET": secret})
    db = _make_db_with_ecosystem("polygone")

    headers = SharedSecretJwtMinter().mint_headers(server, definition, db)
    token = headers["Authorization"].removeprefix("Bearer ")
    payload = jwt.decode(token, secret, algorithms=["HS256"], audience="liminal-mcp")

    assert payload["scopes"] == ["liminal.observe", "liminal.command"]


# ----------------------------------------------------------------------------
# Public entrypoint
# ----------------------------------------------------------------------------


def test_mint_auth_headers_dispatches_via_definition():
    """mint_auth_headers should resolve the definition itself if not passed."""
    secret = "entry-secret"
    definition = _make_definition(
        auth_type="shared_secret_jwt",
        capability_metadata={"auth_config": {"jwt": _jwt_config()}},
        required_secrets=[{"name": "LIMINAL_AUTH_SECRET"}],
    )
    server = _make_instance(secrets={"LIMINAL_AUTH_SECRET": secret})

    # db.query is used twice: once for Definition lookup, once for Ecosystem.
    # The mock returns the same object for both — that's fine for this test
    # because both look like "find by id, return one object" calls.
    db = MagicMock()
    eco = MagicMock()
    eco.slug = "polygone"
    db.query.return_value.filter.return_value.first.side_effect = [definition, eco]

    headers = mint_auth_headers(server, db)
    assert headers["Authorization"].startswith("Bearer ")


def test_mint_auth_headers_returns_empty_on_minter_exception(monkeypatch):
    """A minter raising must NOT propagate — caller sees no auth, upstream returns 401."""
    from modules.mcp import auth_minters

    class Boom(auth_minters.AuthMinter):
        def mint_headers(self, server, definition, db):
            raise RuntimeError("simulated minter failure")

    # monkeypatch (not register_minter) so the registration is undone at
    # teardown — a leaked 'test-boom' fails the registry↔manifest drift test.
    monkeypatch.setitem(auth_minters._MINTERS, "test-boom", Boom())
    definition = _make_definition(auth_type="test-boom")
    server = _make_instance()
    db = MagicMock()

    assert mint_auth_headers(server, db, definition=definition) == {}


# ----------------------------------------------------------------------------
# Manifest schema vs. minter registry — guard against drift
# ----------------------------------------------------------------------------


def test_manifest_schema_accepts_every_registered_auth_type():
    """Pydantic manifest validator must accept every auth_type the registry knows.

    Drift between the auth-minter registry (modules/mcp/auth_minters.py
    _MINTERS) and the manifest schema (modules/import_package/models.py
    MCPServerPackageManifest.auth_type Literal) is invisible: the seeder
    silently drops packages whose auth_type is missing from the Literal
    with "Failed to parse MCP server manifest". That's how liminal-game
    fell off the seed in the first reset cycle after PR #220.

    This test fails loudly the moment a new auth type is registered
    without being added to the manifest schema.
    """
    from modules.mcp.auth_minters import _MINTERS
    from modules.import_package.models import MCPServerPackageManifest

    # Build the minimum-viable manifest required by the validator and
    # vary just the auth_type field. If any registered auth string isn't
    # in the schema's Literal, model_validate will raise.
    for auth_type in _MINTERS.keys():
        MCPServerPackageManifest.model_validate(
            {
                "format_version": "1.0",
                "package_id": "test-server",
                "package_type": "mcp_server",
                "display_name": "Test",
                "description": "schema-drift guard",
                "version": "0.1.0",
                "server_name": "test-server",
                "server_display_name": "Test Server",
                "auth_type": auth_type,
            }
        )
