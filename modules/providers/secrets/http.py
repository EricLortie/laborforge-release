"""HTTP-backed SecretsProvider for trusted internal containers.

Reads secrets by calling ``/api/internal/credentials/secret`` on the
platform API instead of decrypting ``EcosystemSecret`` rows locally.
The point of this provider: containers like every MCP server, the
livekit-agents worker, and the voice sidecar legitimately need secret
values (to construct LLM/STT/TTS clients on the worker side) but
should NOT have ``APP_SECRET`` (the master decryption key — too broad
a blast radius for a per-process compromise).

Auth: a short-lived JWT signed with ``INTERNAL_SERVICE_JWT_SECRET``
(canonical) or ``VOICE_SIDECAR_JWT_SECRET`` (legacy alias, accepted
during the deprecation window). The token carries the ecosystem_id
claim; the API endpoint enforces that the requested ecosystem_id
matches.

Read-only: writes/deletes/rotation raise ``NotImplementedError``. The
worker shouldn't be mutating secrets, and the endpoint's whitelist of
allowed key prefixes is enforced per-request anyway.

Cascade: handled inside ``UnifiedCredentialService`` on the API side;
this provider just returns whatever the endpoint returns. Don't try to
reimplement cascade locally — keep the source of truth single.

See: docs/architecture/CREDENTIAL_ARCHITECTURE.md.
"""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

from .base import BaseSecretsProvider, SecretMetadata

logger = logging.getLogger(__name__)


class HTTPSecretsProvider(BaseSecretsProvider):
    """Read-only secrets provider that proxies to the platform API.

    Configuration (provider_config dict):
        api_base_url: Optional override for the API endpoint
            (default: ``LABORFORGE_API_URL``/``API_BASE_URL`` env vars or
            ``http://api:8000``).
        jwt_secret_env: Env var holding the JWT signing secret
            (default: ``INTERNAL_SERVICE_JWT_SECRET``, with
            ``VOICE_SIDECAR_JWT_SECRET`` accepted as a legacy alias).
        timeout_seconds: HTTP request timeout (default 5.0).
        token_ttl_seconds: How long minted JWTs live (default 60).
    """

    def _initialize_client(self) -> None:
        # Lazy import: keep this module's import-time deps stdlib-only.
        from modules.utils.api_base_url import get_api_base_url

        cfg = self.provider_config or {}
        self._api_base = (
            cfg.get("api_base_url") or get_api_base_url()
        ).rstrip("/")

        # Canonical env var first, legacy alias as fallback — resolved by
        # the shared resolver (which also owns the once-per-process
        # deprecation warning and production fail-fast validation). The
        # dev compose anchor sets only ``INTERNAL_SERVICE_JWT_SECRET``;
        # operators with ``VOICE_SIDECAR_JWT_SECRET`` set continue to
        # work during the deprecation window. The internal credentials
        # endpoint accepts either secret for verification, so signer
        # and verifier stay in agreement either way. See
        # docs/architecture/CREDENTIAL_ARCHITECTURE.md.
        from modules.security.secret_config import resolve_internal_service_secrets

        jwt_env = cfg.get("jwt_secret_env", "INTERNAL_SERVICE_JWT_SECRET")
        if not (
            os.environ.get(jwt_env)
            or os.environ.get("VOICE_SIDECAR_JWT_SECRET")
        ):
            raise ValueError(
                f"HTTPSecretsProvider requires {jwt_env} or "
                "VOICE_SIDECAR_JWT_SECRET (legacy alias) to mint auth tokens"
            )
        # Signer: use the first (canonical-first) resolved secret. No dev
        # fallback — this provider must never mint tokens with a guessable
        # secret. In production the resolver also fail-fasts on
        # placeholder/short values.
        self._jwt_secret = resolve_internal_service_secrets(
            canonical_env=jwt_env, dev_fallback=None
        )[0]

        self._timeout = float(cfg.get("timeout_seconds", 5.0))
        self._token_ttl = int(cfg.get("token_ttl_seconds", 60))

        # Lazy: don't import httpx at module-load time so this file
        # remains importable in containers that haven't installed the
        # internal-services deps yet.
        self._client = None

        logger.info(
            "HTTPSecretsProvider initialized: ecosystem=%s api_base=%s",
            self.ecosystem_id, self._api_base,
        )

    def _get_http_client(self):
        if self._client is None:
            import httpx
            self._client = httpx.Client(timeout=self._timeout)
        return self._client

    def _mint_jwt(self) -> str:
        """JWT signed with the shared internal secret. Same shape the
        voice sidecar mints (see modules/services/voice_service.py)."""
        import jwt as _jwt

        # Identify the calling service so the credential-read audit records
        # WHO read a secret, not just which key. The internal-credentials
        # endpoint logs ``claims.get("sub")`` as the audit ``caller``. Prefer an
        # explicit service name; fall back to the container hostname.
        service_name = (
            os.environ.get("OTEL_SERVICE_NAME")
            or os.environ.get("SERVICE_NAME")
            or os.environ.get("HOSTNAME")
            or "internal-service"
        )
        payload = {
            "ecosystem_id": self.ecosystem_id,
            "scopes": ["secrets:read"],
            "sub": service_name,
            "exp": int(time.time()) + self._token_ttl,
            "iat": int(time.time()),
        }
        token = _jwt.encode(payload, self._jwt_secret, algorithm="HS256")
        if isinstance(token, bytes):
            token = token.decode("utf-8")
        return token

    # ----- Read path -----

    def get_secret(
        self, key: str, version: Optional[int] = None
    ) -> Optional[str]:
        """Fetch a single decrypted secret. Returns None if missing.

        ``version`` is accepted for interface compatibility but ignored —
        the internal endpoint only serves the latest version. If a caller
        explicitly requests an older version, log and return None rather
        than silently returning the latest.
        """
        if version is not None:
            logger.warning(
                "HTTPSecretsProvider.get_secret called with version=%s — "
                "the endpoint only serves the latest version; returning None",
                version,
            )
            return None

        try:
            client = self._get_http_client()
            token = self._mint_jwt()
            resp = client.get(
                f"{self._api_base}/api/internal/credentials/secret",
                params={"key": key, "ecosystem_id": str(self.ecosystem_id)},
                headers={"Authorization": f"Bearer {token}"},
            )
        except Exception as exc:  # noqa: BLE001 — network errors must not crash callers
            logger.warning(
                "HTTPSecretsProvider.get_secret request failed: key=%s err=%s",
                key, exc,
            )
            return None

        if resp.status_code == 404:
            return None
        if resp.status_code == 200:
            body = resp.json() or {}
            return body.get("value")

        logger.warning(
            "HTTPSecretsProvider.get_secret unexpected status: "
            "key=%s status=%s body=%s",
            key, resp.status_code, resp.text[:200],
        )
        return None

    def list_secrets(
        self,
        prefix: Optional[str] = None,
        include_metadata: bool = False,
    ) -> List[Dict[str, Any]]:
        """Listing isn't exposed by the internal endpoint — return
        empty rather than implementing a cross-call enumeration."""
        return []

    def get_secret_metadata(self, key: str) -> Optional[SecretMetadata]:
        return None

    def get_health_status(self) -> Dict[str, Any]:
        """Cheap health probe: best-effort GET on the API endpoint with a
        manifestly-bogus key. The endpoint will return 403 (key prefix
        not in whitelist) without doing any DB work, which still proves
        round-trip connectivity + that JWT signing matches what the API
        verifies. Anything other than 403/200/404 is "unhealthy."
        """
        import time as _time

        started = _time.monotonic()
        try:
            client = self._get_http_client()
            token = self._mint_jwt()
            resp = client.get(
                f"{self._api_base}/api/internal/credentials/secret",
                params={"key": "__health__:probe", "ecosystem_id": str(self.ecosystem_id)},
                headers={"Authorization": f"Bearer {token}"},
            )
            latency_ms = (_time.monotonic() - started) * 1000.0
            if resp.status_code in (200, 403, 404):
                return {
                    "status": "healthy",
                    "provider": "http",
                    "latency_ms": round(latency_ms, 1),
                    "ecosystem_id": self.ecosystem_id,
                }
            return {
                "status": "degraded",
                "provider": "http",
                "latency_ms": round(latency_ms, 1),
                "ecosystem_id": self.ecosystem_id,
                "error": f"unexpected status {resp.status_code}",
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "status": "unhealthy",
                "provider": "http",
                "ecosystem_id": self.ecosystem_id,
                "error": str(exc),
            }

    # ----- Write path: blocked -----
    #
    # Internal services that read secrets via this provider should never
    # be in a position to write them. Mutations belong to the API layer
    # operating on its own decryption keys.

    def store_secret(
        self,
        key: str,
        value: str,
        metadata: Optional[Dict[str, Any]] = None,
        expires_at: Optional[datetime] = None,
        created_by_user_id: Optional[int] = None,
    ) -> bool:
        raise NotImplementedError(
            "HTTPSecretsProvider is read-only. Internal services cannot "
            "write secrets — write operations belong to the platform API."
        )

    def delete_secret(self, key: str) -> bool:
        raise NotImplementedError(
            "HTTPSecretsProvider is read-only. Internal services cannot "
            "delete secrets."
        )

    def rotate_secret(
        self,
        key: str,
        new_value: str,
        metadata: Optional[Dict[str, Any]] = None,
        rotated_by_user_id: Optional[int] = None,
    ) -> bool:
        raise NotImplementedError(
            "HTTPSecretsProvider is read-only. Internal services cannot "
            "rotate secrets."
        )

    # ----- MCP convenience methods -----
    #
    # Implemented in terms of get_secret so MCP credential lookups also
    # route through HTTP. The endpoint's whitelist accepts the ``mcp:``
    # prefix, so the cascade-aware behavior on the API side just works.

    def get_mcp_credentials(self, server_id: int) -> Dict[str, str]:
        """Fetch all MCP credentials for a server. Returns an empty
        dict if none are configured rather than raising — same
        semantics as DatabaseSecretsProvider."""
        creds: Dict[str, str] = {}
        # The endpoint exposes a single secret per call. Internal
        # services that need multiple MCP creds for one server should
        # call this method, which fans out to the per-key reads.
        # Common credential names per the platform's convention:
        for name in (
            "api_key", "client_id", "client_secret",
            "access_token", "refresh_token", "endpoint",
        ):
            value = self.get_secret(f"mcp:{server_id}:{name}")
            if value is not None:
                creds[name] = value
        return creds

    def store_mcp_credentials(
        self,
        server_id: int,
        credentials: Dict[str, str],
        created_by_user_id: Optional[int] = None,
    ) -> bool:
        raise NotImplementedError(
            "HTTPSecretsProvider is read-only."
        )

    def delete_mcp_credentials(self, server_id: int) -> bool:
        raise NotImplementedError(
            "HTTPSecretsProvider is read-only."
        )
