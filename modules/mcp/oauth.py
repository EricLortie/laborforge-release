"""
MCP OAuth 2.1 Resource Server

Implements OAuth 2.1 Bearer token validation for MCP server access control.
External agents authenticate via JWT Bearer tokens to access MCP tools.

References:
- MCP Authorization Spec (Nov 2025): https://modelcontextprotocol.io/specification/draft/basic/authorization
- OAuth 2.1: https://datatracker.ietf.org/doc/html/draft-ietf-oauth-v2-1-07
- RFC 9068 (JWT Access Tokens): https://datatracker.ietf.org/doc/html/rfc9068

Security Notes:
- Tokens MUST be validated on every request (no session caching)
- Signature verification is mandatory
- Expiration (exp) claim is always checked
- Audience (aud) claim is validated against our server identifier
- Issuer (iss) claim is validated against configured trust anchors
"""

import logging
import time
from typing import Dict, Any, Optional, List, FrozenSet
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class TokenValidationResult:
    """Result of OAuth token validation."""

    valid: bool
    error: Optional[str] = None
    error_code: Optional[str] = None  # e.g., "invalid_token", "expired_token"

    # Extracted claims (only populated if valid=True)
    sub: Optional[str] = None  # Subject (external agent identifier)
    iss: Optional[str] = None  # Issuer
    aud: Optional[str] = None  # Audience
    exp: Optional[int] = None  # Expiration (Unix timestamp)
    iat: Optional[int] = None  # Issued at
    scopes: FrozenSet[str] = frozenset()  # Granted scopes

    # Platform-specific claims
    external_agent_id: Optional[int] = None  # Our internal registration ID
    ecosystem_id: Optional[int] = None  # Ecosystem scope (if scoped)


class OAuthResourceServer:
    """
    OAuth 2.1 Resource Server for MCP access control.

    Validates JWT Bearer tokens issued by our Authorization Server
    or trusted external issuers.

    Configuration is loaded from environment or secrets:
    - MCP_OAUTH_ISSUER: Expected token issuer
    - MCP_OAUTH_AUDIENCE: Our resource server identifier
    - MCP_OAUTH_JWKS_URI: JWKS endpoint for signature verification
    - MCP_OAUTH_PUBLIC_KEY: Alternative to JWKS - static public key
    """

    def __init__(
        self,
        issuer: Optional[str] = None,
        audience: Optional[str] = None,
        jwks_uri: Optional[str] = None,
        public_key: Optional[str] = None,
    ):
        """
        Initialize OAuth Resource Server.

        Args:
            issuer: Expected token issuer (from iss claim)
            audience: Our resource server identifier (aud claim)
            jwks_uri: JWKS endpoint URL for key discovery
            public_key: PEM-encoded public key (alternative to JWKS)
        """
        import os

        self.issuer = issuer or os.environ.get("MCP_OAUTH_ISSUER")
        self.audience = audience or os.environ.get("MCP_OAUTH_AUDIENCE", "laborforge-mcp")
        self.jwks_uri = jwks_uri or os.environ.get("MCP_OAUTH_JWKS_URI")
        self.public_key = public_key or os.environ.get("MCP_OAUTH_PUBLIC_KEY")

        # JWKS cache (refreshed periodically)
        self._jwks_cache: Optional[Dict[str, Any]] = None
        self._jwks_cache_time: float = 0
        self._jwks_cache_ttl: float = 3600  # 1 hour

        self._initialized = False

    def _ensure_initialized(self) -> bool:
        """Lazy initialization to avoid import errors during startup."""
        if self._initialized:
            return True

        try:
            import jwt
            self._jwt = jwt
            self._initialized = True
            return True
        except ImportError:
            logger.warning("PyJWT not installed - OAuth validation disabled")
            return False

    def validate_token(self, token: str) -> TokenValidationResult:
        """
        Validate a JWT Bearer token.

        Args:
            token: JWT Bearer token (without "Bearer " prefix)

        Returns:
            TokenValidationResult with validation outcome and claims
        """
        if not self._ensure_initialized():
            return TokenValidationResult(
                valid=False,
                error="OAuth validation not available (PyJWT not installed)",
                error_code="server_error",
            )

        if not token or not token.strip():
            return TokenValidationResult(
                valid=False,
                error="Empty token",
                error_code="invalid_token",
            )

        try:
            # Decode without verification first to get header
            try:
                unverified = self._jwt.decode(token, options={"verify_signature": False})
                header = self._jwt.get_unverified_header(token)
            except self._jwt.exceptions.DecodeError as e:
                return TokenValidationResult(
                    valid=False,
                    error=f"Invalid token format: {e}",
                    error_code="invalid_token",
                )

            # Get signing key
            key = self._get_signing_key(header)
            if key is None:
                return TokenValidationResult(
                    valid=False,
                    error="Unable to find signing key",
                    error_code="invalid_token",
                )

            # Verify and decode
            try:
                algorithms = ["RS256", "RS384", "RS512", "ES256", "ES384", "ES512"]
                claims = self._jwt.decode(
                    token,
                    key,
                    algorithms=algorithms,
                    audience=self.audience,
                    issuer=self.issuer,
                    options={
                        "require": ["exp", "sub", "iss", "aud"],
                        "verify_exp": True,
                        "verify_iss": True if self.issuer else False,
                        "verify_aud": True,
                    },
                )
            except self._jwt.exceptions.ExpiredSignatureError:
                return TokenValidationResult(
                    valid=False,
                    error="Token expired",
                    error_code="expired_token",
                )
            except self._jwt.exceptions.InvalidAudienceError:
                return TokenValidationResult(
                    valid=False,
                    error="Invalid audience",
                    error_code="invalid_token",
                )
            except self._jwt.exceptions.InvalidIssuerError:
                return TokenValidationResult(
                    valid=False,
                    error="Invalid issuer",
                    error_code="invalid_token",
                )
            except self._jwt.exceptions.InvalidSignatureError:
                return TokenValidationResult(
                    valid=False,
                    error="Invalid signature",
                    error_code="invalid_token",
                )
            except self._jwt.exceptions.PyJWTError as e:
                return TokenValidationResult(
                    valid=False,
                    error=f"Token validation failed: {e}",
                    error_code="invalid_token",
                )

            # Extract scopes
            scopes = self._extract_scopes(claims)

            # Look up external agent registration
            external_agent_id = self._lookup_external_agent(claims.get("sub"))

            return TokenValidationResult(
                valid=True,
                sub=claims.get("sub"),
                iss=claims.get("iss"),
                aud=claims.get("aud"),
                exp=claims.get("exp"),
                iat=claims.get("iat"),
                scopes=scopes,
                external_agent_id=external_agent_id,
                ecosystem_id=claims.get("ecosystem_id"),
            )

        except Exception as e:
            logger.exception(f"Unexpected error validating token: {e}")
            return TokenValidationResult(
                valid=False,
                error=f"Internal error: {e}",
                error_code="server_error",
            )

    def _get_signing_key(self, header: Dict[str, Any]) -> Optional[Any]:
        """
        Get the signing key for token verification.

        Supports:
        1. Static public key from configuration
        2. JWKS endpoint with key ID (kid) lookup
        """
        if self.public_key:
            try:
                from cryptography.hazmat.primitives import serialization
                return serialization.load_pem_public_key(self.public_key.encode())
            except Exception as e:
                logger.error(f"Failed to load public key: {e}")
                return None

        if self.jwks_uri:
            return self._get_key_from_jwks(header.get("kid"))

        logger.error("No signing key configured (set MCP_OAUTH_PUBLIC_KEY or MCP_OAUTH_JWKS_URI)")
        return None

    def _get_key_from_jwks(self, kid: Optional[str]) -> Optional[Any]:
        """Fetch and cache JWKS, then extract key by kid."""
        try:
            import requests
            from jwt.algorithms import RSAAlgorithm

            # Check cache
            now = time.time()
            if self._jwks_cache and (now - self._jwks_cache_time) < self._jwks_cache_ttl:
                jwks = self._jwks_cache
            else:
                # Fetch JWKS
                response = requests.get(self.jwks_uri, timeout=10)
                response.raise_for_status()
                jwks = response.json()
                self._jwks_cache = jwks
                self._jwks_cache_time = now

            # Find key by kid
            for key_data in jwks.get("keys", []):
                if kid and key_data.get("kid") != kid:
                    continue
                if key_data.get("kty") == "RSA":
                    return RSAAlgorithm.from_jwk(key_data)

            logger.error(f"Key not found in JWKS: kid={kid}")
            return None

        except Exception as e:
            logger.error(f"Failed to fetch JWKS: {e}")
            return None

    def _extract_scopes(self, claims: Dict[str, Any]) -> FrozenSet[str]:
        """
        Extract scopes from token claims.

        Supports multiple formats:
        - scope: space-separated string (RFC 6749)
        - scopes: array of strings
        - scp: space-separated string (Microsoft style)
        """
        scopes = set()

        # Try 'scope' claim (space-separated string)
        scope_claim = claims.get("scope")
        if isinstance(scope_claim, str):
            scopes.update(scope_claim.split())

        # Try 'scopes' claim (array)
        scopes_claim = claims.get("scopes")
        if isinstance(scopes_claim, list):
            scopes.update(str(s) for s in scopes_claim)

        # Try 'scp' claim (Microsoft style)
        scp_claim = claims.get("scp")
        if isinstance(scp_claim, str):
            scopes.update(scp_claim.split())

        return frozenset(scopes)

    def _lookup_external_agent(self, subject: Optional[str]) -> Optional[int]:
        """
        Look up ExternalAgentRegistration by subject.

        Returns the internal registration ID if found.
        """
        if not subject:
            return None

        try:
            from modules.database import SessionLocal
            from modules.models import ExternalAgentRegistration

            db = SessionLocal()
            try:
                registration = db.query(ExternalAgentRegistration).filter(
                    ExternalAgentRegistration.external_id == subject,
                    ExternalAgentRegistration.is_active == True,
                ).first()
                return registration.id if registration else None
            finally:
                db.close()
        except Exception as e:
            # Model might not exist yet - that's fine during Phase 4.3 migration
            logger.debug(f"ExternalAgentRegistration lookup failed: {e}")
            return None


# Global singleton
_oauth_server: Optional[OAuthResourceServer] = None


def get_oauth_server() -> OAuthResourceServer:
    """Get the global OAuth Resource Server instance."""
    global _oauth_server
    if _oauth_server is None:
        _oauth_server = OAuthResourceServer()
    return _oauth_server


def validate_bearer_token(token: str) -> Dict[str, Any]:
    """
    Convenience function to validate a Bearer token.

    Args:
        token: JWT Bearer token (without "Bearer " prefix)

    Returns:
        Dict with 'valid' key and claims if valid, or 'error' if invalid
    """
    result = get_oauth_server().validate_token(token)

    if result.valid:
        return {
            "valid": True,
            "sub": result.sub,
            "iss": result.iss,
            "aud": result.aud,
            "exp": result.exp,
            "iat": result.iat,
            "scopes": list(result.scopes),
            "external_agent_id": result.external_agent_id,
            "ecosystem_id": result.ecosystem_id,
        }
    else:
        return {
            "valid": False,
            "error": result.error,
            "error_code": result.error_code,
        }
