"""
MCP auth-header minters: platform-generic dispatch on MCPServerDefinition.auth_type.

When LaborForge connects to an external HTTP MCP server, the platform needs to
attach credentials the server can verify. Different servers expect different
credential shapes (OAuth Bearer, signed JWT, static API key, …) and the
platform must support all of them without growing per-server Python.

This module defines an `AuthMinter` registry keyed by `auth_type`. Each minter
takes an `MCPServerInstance` plus DB session and returns the HTTP headers to
attach to outbound requests. New auth types are added by registering one more
minter — server-specific config travels in the definition manifest's
`capability_metadata.auth_config.<kind>` block, so the platform code stays
tenant-agnostic.

Supported auth types
--------------------
- `none` / `static` (default): no headers. Static API keys are passed via the
  secrets dict elsewhere in the stack, not as headers.
- `oauth`: existing OAuth2 flow. Reads the cached access token via
  `get_mcp_oauth_token` and sets `Authorization: Bearer <token>`.
- `shared_secret_jwt`: HS-family JWT signed with a shared symmetric secret
  held by both platform and external service. Claims (iss, aud, sub, tenant,
  scopes, lifetime) come from `auth_config.jwt` on the definition; the signing
  key comes from the instance's `secrets` dict. Issued per call; not cached.
- `api_key`: alias for `shared_secret_jwt` for manifests that predate the
  rename. Behaves identically. Prefer the explicit name in new manifests.

See `docs/architecture/MCP_AUTH_TYPES.md` for the full manifest contract and
the planned candidate integrations that will use this mechanism.
"""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from typing import Dict, Optional

import jwt
from sqlalchemy.orm import Session

from modules.models import (
    Ecosystem,
    MCPServerDefinition,
    MCPServerInstance,
)

logger = logging.getLogger(__name__)


class AuthMinter(ABC):
    """Mint HTTP headers for an outbound MCP call based on the server's auth_type."""

    @abstractmethod
    def mint_headers(
        self,
        server: MCPServerInstance,
        definition: MCPServerDefinition,
        db: Session,
    ) -> Dict[str, str]:
        """Return headers to merge onto the outbound request. May be empty."""


class NoAuthMinter(AuthMinter):
    """No-op minter for `none` / `static` / unknown types."""

    def mint_headers(self, server, definition, db) -> Dict[str, str]:
        return {}


class OAuthMinter(AuthMinter):
    """OAuth2 bearer token from the cached token store."""

    def mint_headers(self, server, definition, db) -> Dict[str, str]:
        # Lazy import to avoid circular dependency with client_manager.
        from modules.mcp.client_manager import get_mcp_oauth_token

        token = get_mcp_oauth_token(server, db)
        if not token:
            logger.warning(
                "MCP server %s declares auth_type=oauth but no access token "
                "is available; outbound call will likely 401",
                server.id,
            )
            return {}
        return {"Authorization": f"Bearer {token}"}


class SharedSecretJwtMinter(AuthMinter):
    """HS-family JWT signed with a symmetric secret held by both sides.

    Claims contract (driven by manifest, not hardcoded per server):

        capability_metadata:
          auth_config:
            jwt:
              issuer: laborforge-platform       # required → iss
              audience: <server-identifier>     # required → aud
              algorithm: HS256                  # default HS256; HS384/HS512 also accepted
              lifetime_seconds: 300             # default 300
              signing_secret_key: <secret-name> # default: first entry of required_secrets
              sub_template: "laborforge:tenant:{ecosystem_slug}"  # default
              scopes: [scope.read, scope.write] # optional; emitted as `scopes` claim
              extra_claims:                     # optional; merged verbatim into the
                role: admin                     #   payload for upstreams that require
                platform_id: laborforge         #   non-standard claims (never override
                                                #   the registered claims above)
              kid: <key-id>                     # optional; default derived from
                                                # audience + signing_secret_key

    Header contract:

    - `alg`: pulled from `algorithm` (HS256 by default).
    - `kid`: always emitted. Microsoft.IdentityModel.JsonWebTokens (Liminal's
      validator) rejects tokens lacking a `kid` header with IDX10503 even
      when only one signing key is configured. The default value is
      `laborforge.{audience}.{signing_secret_key}` — deterministic,
      non-secret (audience is public manifest config; signing_secret_key
      is the *name* of the secret, never its value), and rotates naturally
      when the manifest swaps to a new `signing_secret_key`.

    Only the secret key value is sensitive; everything else is plain
    configuration. Tokens are issued per call (short lifetime), not cached:
    one HS256 sign is well under a millisecond.
    """

    DEFAULT_ALGORITHM = "HS256"
    DEFAULT_LIFETIME_SECONDS = 300
    DEFAULT_SUB_TEMPLATE = "laborforge:tenant:{ecosystem_slug}"
    SUPPORTED_ALGORITHMS = {"HS256", "HS384", "HS512"}

    def mint_headers(self, server, definition, db) -> Dict[str, str]:
        config = self._extract_jwt_config(definition)
        if not config:
            logger.warning(
                "MCP server %s (definition %s) declares auth_type=shared_secret_jwt "
                "but has no capability_metadata.auth_config.jwt block; skipping auth",
                server.id,
                definition.name,
            )
            return {}

        issuer = config.get("issuer")
        audience = config.get("audience")
        if not issuer or not audience:
            logger.warning(
                "MCP server %s: auth_config.jwt missing required 'issuer' and/or "
                "'audience'; skipping auth",
                server.id,
            )
            return {}

        algorithm = config.get("algorithm", self.DEFAULT_ALGORITHM)
        if algorithm not in self.SUPPORTED_ALGORITHMS:
            logger.warning(
                "MCP server %s: auth_config.jwt.algorithm=%s not in supported set %s; "
                "skipping auth",
                server.id,
                algorithm,
                sorted(self.SUPPORTED_ALGORITHMS),
            )
            return {}

        signing_secret, signing_secret_name = self._resolve_signing_secret(
            server, definition, config
        )
        if not signing_secret:
            logger.warning(
                "MCP server %s: no signing secret available (instance.secrets is "
                "empty or signing_secret_key resolves to missing entry); skipping auth",
                server.id,
            )
            return {}

        ecosystem_slug = self._resolve_ecosystem_slug(server, db)
        sub = config.get("sub_template", self.DEFAULT_SUB_TEMPLATE).format(
            ecosystem_slug=ecosystem_slug or "unknown",
        )

        now = int(time.time())
        lifetime = int(config.get("lifetime_seconds", self.DEFAULT_LIFETIME_SECONDS))
        claims = {
            "iss": issuer,
            "aud": audience,
            "sub": sub,
            "iat": now,
            "exp": now + lifetime,
        }
        if ecosystem_slug:
            claims["tenant"] = ecosystem_slug
        scopes = config.get("scopes")
        if scopes:
            claims["scopes"] = list(scopes)

        # Server-specific extra claims. Kept generic: the manifest — not this
        # module — decides what a given upstream requires, so the platform code
        # stays tenant-agnostic. Liminal's PlatformAccessService, for example,
        # rejects any tool call whose token lacks a `role` claim ("Missing
        # required claim 'role'") and reads `platform_id` for the actor's
        # platform identity; both travel here as auth_config.jwt.extra_claims
        # rather than as hardcoded fields. Extra claims never override the
        # standard registered claims set above.
        extra_claims = config.get("extra_claims")
        if isinstance(extra_claims, dict):
            for claim_name, claim_value in extra_claims.items():
                if claim_name and claim_name not in claims and claim_value is not None:
                    claims[str(claim_name)] = claim_value

        headers = {"kid": self._compute_kid(config, audience, signing_secret_name)}

        try:
            token = jwt.encode(claims, signing_secret, algorithm=algorithm, headers=headers)
        except Exception as exc:
            logger.error(
                "MCP server %s: jwt.encode failed (%s); skipping auth",
                server.id,
                exc,
            )
            return {}

        return {"Authorization": f"Bearer {token}"}

    @staticmethod
    def _extract_jwt_config(definition: MCPServerDefinition) -> Optional[dict]:
        metadata = definition.capability_metadata or {}
        auth_config = metadata.get("auth_config") if isinstance(metadata, dict) else None
        if not isinstance(auth_config, dict):
            return None
        jwt_config = auth_config.get("jwt")
        return jwt_config if isinstance(jwt_config, dict) else None

    @staticmethod
    def _resolve_signing_secret(
        server: MCPServerInstance,
        definition: MCPServerDefinition,
        jwt_config: dict,
    ) -> tuple[Optional[str], Optional[str]]:
        """Return (secret_value, secret_name). Name is needed for the kid header."""
        secrets = server.secrets if isinstance(server.secrets, dict) else {}
        if not secrets:
            return None, None

        # Explicit override wins.
        explicit_key = jwt_config.get("signing_secret_key")
        if explicit_key:
            value = secrets.get(explicit_key)
            return (value, explicit_key) if value else (None, None)

        # Fall back to first required_secrets entry.
        required = definition.required_secrets or []
        for entry in required:
            if isinstance(entry, dict):
                name = entry.get("name") or entry.get("env_var")
            else:
                name = str(entry)
            if name and name in secrets and secrets[name]:
                return secrets[name], name

        # Last resort: if the instance carries exactly one secret, use it.
        if len(secrets) == 1:
            name, value = next(iter(secrets.items()))
            return value, name

        return None, None

    @staticmethod
    def _compute_kid(
        jwt_config: dict,
        audience: str,
        signing_secret_name: Optional[str],
    ) -> str:
        """Stable, non-secret key-id for the JWT header.

        Liminal's validator (Microsoft.IdentityModel.JsonWebTokens) rejects
        tokens with no `kid` header — IDX10503 — even when only one signing
        key is registered. The kid is a lookup hint, not a secret, so we
        derive it deterministically from manifest config and let operators
        override via `auth_config.jwt.kid` when they need a specific value
        (e.g. coordinating a key-rotation handover).
        """
        explicit = jwt_config.get("kid")
        if explicit:
            return str(explicit)
        return "laborforge.{}.{}".format(audience, signing_secret_name or "default")

    @staticmethod
    def _resolve_ecosystem_slug(server: MCPServerInstance, db: Session) -> Optional[str]:
        if not server.ecosystem_id:
            return None
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == server.ecosystem_id).first()
        return ecosystem.slug if ecosystem else None


# =============================================================================
# Registry
# =============================================================================

_MINTERS: Dict[str, AuthMinter] = {
    "none": NoAuthMinter(),
    "static": NoAuthMinter(),
    "oauth": OAuthMinter(),
    "shared_secret_jwt": SharedSecretJwtMinter(),
    # `api_key` is treated as an alias for shared_secret_jwt: legacy manifests
    # used this name when the only api_key-style server we shipped (liminal-game)
    # was specced against a JWT-verifying upstream. Keeping the alias means
    # in-flight manifests don't have to rename their auth_type in lockstep with
    # this rollout.
    "api_key": SharedSecretJwtMinter(),
}


def get_minter(auth_type: Optional[str]) -> AuthMinter:
    """Return the registered minter for an auth_type, defaulting to NoAuthMinter."""
    if not auth_type:
        return _MINTERS["none"]
    return _MINTERS.get(auth_type, _MINTERS["none"])


def register_minter(auth_type: str, minter: AuthMinter) -> None:
    """Register a custom minter. Intended for tests / advanced extensions."""
    _MINTERS[auth_type] = minter


def mint_auth_headers(
    server: MCPServerInstance,
    db: Session,
    *,
    definition: Optional[MCPServerDefinition] = None,
) -> Dict[str, str]:
    """Public entrypoint used by the MCP client.

    Resolves the auth_type, finds the right minter, and returns headers.
    Errors are swallowed (logged, empty dict returned) so that an auth bug
    can never break the broader request pipeline — callers will see a 401
    from the upstream service instead of a Python exception.
    """
    if definition is None:
        definition = db.query(MCPServerDefinition).filter(
            MCPServerDefinition.id == server.definition_id
        ).first()
        if definition is None:
            return {}
    minter = get_minter(definition.auth_type)
    try:
        return minter.mint_headers(server, definition, db) or {}
    except Exception as exc:
        logger.error(
            "Auth minter %s raised for MCP server %s: %s",
            type(minter).__name__,
            server.id,
            exc,
        )
        return {}
