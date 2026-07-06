import logging
from typing import Optional

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.ecosystem_api_keys import ecosystem_api_key_manager

router = APIRouter(tags=["internal-voice"], prefix="/internal/voice")

logger = logging.getLogger(__name__)


def _get_voice_secrets() -> list:
    """Internal-service JWT secrets accepted for verification.

    Delegates to the shared resolver (canonical
    ``INTERNAL_SERVICE_JWT_SECRET`` first, legacy
    ``VOICE_SIDECAR_JWT_SECRET`` second) so tokens minted by either the
    voice sidecar (legacy name) or the livekit agent worker (canonical
    name) verify here. Fails fast in production if neither is configured.
    """
    from modules.security.secret_config import resolve_internal_service_secrets

    return resolve_internal_service_secrets(dev_fallback="dev-secret")


def _verify_internal_bearer(request: Request) -> dict:
    """Verify a JWT signed with the shared internal service secret
    (canonical or legacy alias). Returns decoded claims if valid;
    raises 401 otherwise.
    """
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = auth.split(" ", 1)[1]
    last_exc: Optional[Exception] = None
    for secret in _get_voice_secrets():
        try:
            return jwt.decode(token, secret, algorithms=["HS256"], options={"require": ["exp"]}, leeway=10)
        except Exception as e:
            last_exc = e
            continue
    logger.warning("Invalid internal token: %s", last_exc)
    raise HTTPException(status_code=401, detail="Invalid token")


@router.get("/provider-key")
def get_provider_key(
    request: Request,
    provider: str,
    ecosystem_id: Optional[int] = None,
    db: Session = Depends(get_db),
):
    """Return decrypted provider API key for internal services.
    Auth: Authorization: Bearer <token> signed with VOICE_SIDECAR_JWT_SECRET.
    Ecosystem is taken from token unless explicitly provided and matches.
    """
    claims = _verify_internal_bearer(request)
    token_ecosystem_id = claims.get("ecosystem_id")
    eid = ecosystem_id or token_ecosystem_id
    if not eid:
        raise HTTPException(status_code=400, detail="ecosystem_id required")
    if token_ecosystem_id and eid != token_ecosystem_id:
        raise HTTPException(status_code=403, detail="ecosystem_id mismatch")

    # Only allow whitelisted providers
    allowed = {"elevenlabs", "deepgram"}
    if provider not in allowed:
        raise HTTPException(status_code=403, detail="Provider not permitted")

    key = ecosystem_api_key_manager.get_api_key(db, int(eid), provider)
    if not key:
        raise HTTPException(status_code=404, detail="API key not found")
    return {"api_key": key}




