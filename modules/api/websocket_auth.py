"""
Authenticate users for WebSocket connections.

Mirrors patterns in notification_websocket.py and monitoring_websocket.py:
- JWT from HttpOnly `auth` cookie (or legacy `access_token`) or `?token=`
- Dev-only local auth bypass on allowed hosts

Also provides ``websocket_revalidate()`` for periodic per-message checks.
"""

from __future__ import annotations

import logging
import time
from typing import Optional

import jwt
from fastapi import WebSocket
from sqlalchemy.orm import Session

from modules.api.auth import SECRET
from modules.models import User, UserEcosystemMembership

logger = logging.getLogger(__name__)

try:
    from modules.dev import local_auth as local_dev_auth  # type: ignore
except Exception:
    local_dev_auth = None


def _host_is_local_websocket(websocket: WebSocket) -> bool:
    host = (
        websocket.headers.get("x-forwarded-host") or websocket.headers.get("host") or ""
    ).split(":")[0].strip().lower()
    return host in {"localhost", "127.0.0.1", "laborforge.localhost"}


def _try_authenticate_local_dev_websocket(db: Session, websocket: WebSocket) -> Optional[User]:
    if not local_dev_auth:
        return None
    try:
        if not getattr(local_dev_auth, "_env_is_dev")():
            return None
        if not _host_is_local_websocket(websocket):
            return None
        expected = getattr(local_dev_auth, "_expected_bypass_value")()
        if (local_dev_auth.os.getenv("LABORFORGE_LOCAL_AUTH_BYPASS") or "").strip() != expected:  # type: ignore[attr-defined]
            return None
        if not getattr(local_dev_auth, "_marker_path")().exists():
            return None

        cookie_user_id = getattr(local_dev_auth, "COOKIE_USER_ID", "lf_local_dev_user_id")
        cookie_session = getattr(local_dev_auth, "COOKIE_SESSION", "lf_local_dev_session")
        user_id_raw = websocket.cookies.get(cookie_user_id)
        sess = websocket.cookies.get(cookie_session)
        if not user_id_raw or not sess:
            return None
        try:
            user_id = int(user_id_raw)
        except Exception:
            return None
        user = db.query(User).filter(User.id == user_id).first()
        if not user or not user.is_active:
            return None
        return user
    except Exception:
        return None


def authenticate_websocket_user(db: Session, websocket: WebSocket) -> Optional[User]:
    """
    Resolve the current user for a WebSocket handshake (before accept).

    Returns None if unauthenticated.
    """
    user: Optional[User] = None
    try:
        token = websocket.cookies.get("auth") or websocket.cookies.get("access_token")
        if not token:
            token = websocket.query_params.get("token")
        if token:
            payload = jwt.decode(token, SECRET, algorithms=["HS256"])
            uid = payload.get("sub")
            if uid:
                user = db.query(User).filter(User.id == int(uid)).first()
    except jwt.ExpiredSignatureError:
        logger.debug("WebSocket token expired")
    except jwt.PyJWTError as e:
        logger.debug("WebSocket JWT error: %s", e)
    except Exception as e:
        logger.warning("WebSocket auth error: %s", e)

    if user is None:
        try:
            user = _try_authenticate_local_dev_websocket(db, websocket)
        except Exception:
            user = None

    return user


# ---- Periodic revalidation for long-lived WebSocket connections ----

#: Minimum seconds between revalidation checks to avoid per-message overhead.
_REVALIDATION_INTERVAL_SECONDS = 60


def websocket_revalidate(
    db: Session,
    websocket: WebSocket,
    user: User,
    ecosystem_id: Optional[int],
    last_revalidated_at: float,
) -> tuple[bool, float]:
    """Check that a WebSocket session is still valid.

    Call this inside your message loop.  It short-circuits if fewer than
    ``_REVALIDATION_INTERVAL_SECONDS`` have elapsed since the last check
    so that normal message throughput is unaffected.

    Returns ``(still_valid, updated_timestamp)``.  When ``still_valid`` is
    ``False`` the caller should close the connection with code 4001.
    """
    now = time.monotonic()
    if now - last_revalidated_at < _REVALIDATION_INTERVAL_SECONDS:
        return True, last_revalidated_at

    # Re-check token expiry (re-decode from cookie/query)
    try:
        token = websocket.cookies.get("auth") or websocket.cookies.get("access_token")
        if not token:
            token = websocket.query_params.get("token")
        if token:
            jwt.decode(token, SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        logger.info("WebSocket revalidation: token expired for user %s", user.id)
        return False, now
    except jwt.PyJWTError:
        logger.info("WebSocket revalidation: token invalid for user %s", user.id)
        return False, now

    # Re-check user is still active
    db.refresh(user)
    if not user.is_active:
        logger.info("WebSocket revalidation: user %s deactivated", user.id)
        return False, now

    # Re-check ecosystem membership (if scoped)
    if ecosystem_id is not None:
        membership = (
            db.query(UserEcosystemMembership)
            .filter(
                UserEcosystemMembership.user_id == user.id,
                UserEcosystemMembership.ecosystem_id == ecosystem_id,
            )
            .first()
        )
        if not membership and not user.is_superuser:
            logger.info(
                "WebSocket revalidation: user %s lost membership in ecosystem %s",
                user.id,
                ecosystem_id,
            )
            return False, now

    return True, now
