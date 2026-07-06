from __future__ import annotations

import hmac
import os
from fastapi import Header, HTTPException, status


def require_ops_api_key(
    x_laborforge_ops_key: str | None = Header(default=None, alias="X-LaborForge-Ops-Key"),
) -> None:
    """
    Verify Ops API key from header.

    This is intended for launcher-to-ops communication. In production, prefer
    short-lived auth (OIDC/service-to-service JWT). This is a bootstrap mechanism.
    """
    expected = (os.getenv("LABORFORGE_CLOUD_OPS_API_KEY") or "").strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Ops API key not configured on server",
        )

    provided = (x_laborforge_ops_key or "").strip()
    if not provided:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing ops API key")

    if not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid ops API key")


