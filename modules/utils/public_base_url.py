from __future__ import annotations

import os
from typing import Optional

from fastapi import Request


def get_public_base_url_from_env() -> Optional[str]:
    """
    Resolve a public/base URL from environment variables.

    Precedence:
    - BASE_URL
    - APP_URL
    - FRONTEND_URL
    - LABORFORGE_BASE_URL (legacy)
    """
    for key in ("BASE_URL", "APP_URL", "FRONTEND_URL", "LABORFORGE_BASE_URL"):
        val = (os.getenv(key) or "").strip()
        if val:
            return val.rstrip("/")
    return None


def get_public_base_url(request: Optional[Request] = None) -> Optional[str]:
    """
    Determine the externally visible base URL for the current request.

    - If BASE_URL/APP_URL/FRONTEND_URL are set, they win (recommended behind LB/CDN).
    - Otherwise, derive from forwarded headers (X-Forwarded-Proto/Host/Port) or request.url.

    Returns:
        Base URL like "https://example.com" (no trailing slash), or None if unavailable.
    """
    env_url = get_public_base_url_from_env()
    if env_url:
        return env_url

    if request is None:
        return None

    # Prefer forwarded headers (common behind proxies/load balancers)
    proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip()
    host = (request.headers.get("x-forwarded-host") or "").split(",")[0].strip()
    port = (request.headers.get("x-forwarded-port") or "").split(",")[0].strip()

    if not proto:
        proto = request.url.scheme
    if not host:
        host = request.headers.get("host") or request.url.netloc

    if not host:
        return None

    # If host already includes a port, don't append another
    if port and ":" not in host and port not in ("80", "443"):
        host = f"{host}:{port}"

    return f"{proto}://{host}".rstrip("/")


