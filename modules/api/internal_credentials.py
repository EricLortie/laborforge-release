"""Internal-services credential resolution endpoint.

Trusted internal containers (every MCP server, the livekit-agents
worker, the voice sidecar) that don't have ``APP_SECRET`` cannot
decrypt the platform's ``EcosystemSecret`` rows themselves. They
authenticate to this endpoint with a short-lived JWT signed by the
canonical ``INTERNAL_SERVICE_JWT_SECRET`` and receive plaintext
secret values back.

This is a generalization of ``modules/api/internal_voice.py`` (which
is narrowly scoped to STT/TTS provider keys). The endpoint here
accepts an arbitrary secret ``key`` (e.g. ``"api:openrouter:api_key"``)
and delegates to ``UnifiedCredentialService`` so cascading admin
fallback, audit logging, and L1/L2 caching all work the same way they
do for in-process callers.

Canonical env var: ``INTERNAL_SERVICE_JWT_SECRET``.
Legacy alias (deprecated, accepted during the deprecation window):
``VOICE_SIDECAR_JWT_SECRET``. Both refer to the same trust domain — a
service token good for ``secrets:read`` against this endpoint. The
historical name reflects this endpoint's origin in the voice-sidecar
flow; everything else on the platform (MCP servers, workers, internal
admin endpoints) calls it ``INTERNAL_SERVICE_JWT_SECRET``. New
deployments should set the canonical name; existing operators with
``VOICE_SIDECAR_JWT_SECRET`` set will continue to work but should
migrate before the alias is removed in a future release.

Security model:
- JWT signature must verify against either secret (canonical preferred);
  signer and verifier reading different env names was a real drift
  bug — see PRs #296 / #299 and CREDENTIAL_ARCHITECTURE.md.
- ``ecosystem_id`` claim in the token must match the request's
  ecosystem_id parameter — prevents a stolen token from one ecosystem
  being used to read another's secrets.
- Key prefix whitelist (``api:``, ``tool:``, ``mcp:``, ``oauth:``,
  ``system:``) blocks reads of arbitrary internal secret namespaces.
- Whitelist enforcement happens BEFORE any DB lookup so probing for
  unknown prefixes returns 403 deterministically.

Companion: ``modules/providers/secrets/http.py`` ships an
``HTTPSecretsProvider`` that calls this endpoint, registered with
``SecretsProviderFactory`` so containers can transparently route their
secret reads through HTTP instead of direct decryption.
"""

import logging
from typing import Optional

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from modules.database import get_db


router = APIRouter(tags=["internal-credentials"], prefix="/internal/credentials")
logger = logging.getLogger(__name__)


# Key namespaces internal services are allowed to read. Anything else
# (e.g. admin-only system keys) returns 403 without touching the DB.
_ALLOWED_KEY_PREFIXES = ("api:", "tool:", "mcp:", "oauth:", "system:")


def _get_internal_jwt_secrets() -> list[str]:
    """JWT signing keys this endpoint will accept for verification.

    Delegates to ``modules.security.secret_config.
    resolve_internal_service_secrets`` — the single source of truth for
    the canonical-first (``INTERNAL_SERVICE_JWT_SECRET`` then legacy
    ``VOICE_SIDECAR_JWT_SECRET``) precedence, the once-per-process
    deprecation warning, and production fail-fast validation.

    Both names refer to the same trust domain — see CREDENTIAL_
    ARCHITECTURE.md > Trust-domain table. The dual-fallback was added
    in PR #299 to fix a real drift bug where the post-refactor MCP
    server anchor set ``INTERNAL_SERVICE_JWT_SECRET`` but the
    historical endpoint only verified against ``VOICE_SIDECAR_JWT_SECRET``.

    In production at least one must be set; in development a hardcoded
    fallback is used if neither is set.
    """
    from modules.security.secret_config import resolve_internal_service_secrets

    return resolve_internal_service_secrets(dev_fallback="dev-secret")


def _verify_internal_bearer(request: Request) -> dict:
    """Decode + validate the JWT. Raises 401 on any failure.

    Tries each configured signing secret in turn — accepting tokens
    signed with either ``VOICE_SIDECAR_JWT_SECRET`` (voice sidecar
    flow) or ``INTERNAL_SERVICE_JWT_SECRET`` (HTTPSecretsProvider
    used by MCP servers). The two are the same trust domain; the
    naming difference is historical.
    """
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = auth.split(" ", 1)[1]

    last_exc: Optional[Exception] = None
    for secret in _get_internal_jwt_secrets():
        try:
            return jwt.decode(
                token,
                secret,
                algorithms=["HS256"],
                options={"require": ["exp"]},
                leeway=10,
            )
        except Exception as exc:  # pyjwt's exceptions vary by version
            last_exc = exc
            continue

    logger.warning("Invalid internal-credentials token: %s", last_exc)
    raise HTTPException(status_code=401, detail="Invalid token")


@router.get("/secret")
def get_internal_secret(
    request: Request,
    key: str,
    ecosystem_id: Optional[int] = None,
    db: Session = Depends(get_db),
):
    """Return a single decrypted secret value for an internal service.

    Args:
        key: Namespaced secret key (e.g. ``api:openrouter:api_key``).
        ecosystem_id: Ecosystem to scope the lookup to. Defaults to the
            ecosystem_id claim on the token. If both are provided they
            must match.

    Auth:
        ``Authorization: Bearer <jwt>`` signed with
        ``VOICE_SIDECAR_JWT_SECRET``.

    Returns:
        ``{"value": "<plaintext>", "source_ecosystem_id": <int>}`` —
        the source_ecosystem_id is the ecosystem the value was actually
        resolved from (may differ from the requested ecosystem_id when
        admin cascade fired).

    Errors:
        400 — ecosystem_id missing from both token + query.
        401 — bad/missing JWT.
        403 — ecosystem_id mismatch with token, OR key prefix not
            whitelisted.
        404 — no secret found at ``key`` for the resolved ecosystem
            (after admin cascade).
    """
    claims = _verify_internal_bearer(request)
    token_ecosystem_id = claims.get("ecosystem_id")
    eid = ecosystem_id or token_ecosystem_id
    if not eid:
        raise HTTPException(
            status_code=400,
            detail="ecosystem_id required (in token claims or as query param)",
        )
    if token_ecosystem_id and eid != token_ecosystem_id:
        raise HTTPException(status_code=403, detail="ecosystem_id mismatch")

    if not any(key.startswith(p) for p in _ALLOWED_KEY_PREFIXES):
        # Don't leak which prefixes ARE allowed — keep response identical
        # to a 404 from a thoughtful attacker's perspective.
        logger.warning(
            "Rejected internal credential lookup for non-whitelisted "
            "key prefix: %s (ecosystem=%s)",
            key.split(":", 1)[0] if ":" in key else key,
            eid,
        )
        raise HTTPException(status_code=403, detail="Key namespace not permitted")

    # Delegate to UnifiedCredentialService so cascade + audit + caching
    # behave identically to in-process callers. The service uses
    # ``_get_with_cascade`` internally — call it through a small helper
    # rather than re-implementing the cascade here.
    from modules.services.credential_service import UnifiedCredentialService

    svc = UnifiedCredentialService(db, int(eid))
    # `_get_with_cascade` is the canonical lookup path. It returns
    # ``(value, source_ecosystem_id)`` or ``(None, None)``.
    value, source = svc._get_with_cascade(key)  # noqa: SLF001 — intentional

    # Audit every internal secret read. This is the platform's highest-value
    # audit target — every MCP server and sidecar reads secrets through here —
    # and it was previously unrecorded (the docstring's "audit logging" claim
    # via UnifiedCredentialService never materialized). Best-effort: a failure
    # to audit must never block credential resolution. The secret VALUE is
    # never logged — only the namespaced key, the resolving ecosystem, and the
    # calling service identity from the JWT.
    def _audit_credential_read(outcome: str, error_message: Optional[str] = None) -> None:
        try:
            from modules.security.audit_service import SecurityAudit, SecurityEventType
            SecurityAudit.log_sync(
                event_type=SecurityEventType.DATA_CREDENTIAL_ACCESS,
                db=db,
                ecosystem_id=int(eid),
                resource_type="credential",
                resource_id=key,
                outcome=outcome,
                error_message=error_message,
                details={
                    "key": key,
                    "source_ecosystem_id": source,
                    "caller": claims.get("sub") or claims.get("service") or claims.get("iss"),
                },
                request=request,
            )
        except Exception:
            logger.debug("credential-read audit failed", exc_info=True)

    if value is None:
        # A probe for a non-existent key is itself signal — record the miss.
        _audit_credential_read("failure", "secret not found")
        raise HTTPException(status_code=404, detail="Secret not found")

    _audit_credential_read("success")
    return {"value": value, "source_ecosystem_id": source}
