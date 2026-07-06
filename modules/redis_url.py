"""Single source of truth for resolving the Redis connection URL.

Historically ~28 call sites did ``os.getenv("REDIS_URL", <literal>)`` with
three different fallback literals (``redis://redis:6379``,
``redis://redis:6379/0``, and a wrong-inside-Docker
``redis://localhost:6379/0``). The ``/0`` suffix is semantically identical
to no suffix (db 0 is Redis's default), so those two only *looked*
different. This module owns the resolution so every caller agrees.

Keep this module a strict leaf (stdlib-only imports): it is imported by
modules that load very early (e.g. ``modules.security.oauth_security``
during the ``modules.security`` package init).
"""

from __future__ import annotations

import os
from typing import Optional

DEFAULT_REDIS_URL = "redis://redis:6379/0"


def resolve_redis_url(default: Optional[str] = DEFAULT_REDIS_URL) -> Optional[str]:
    """Resolve the Redis connection URL from the environment.

    Returns ``REDIS_URL`` when set (stripped, so stray whitespace in env
    files doesn't produce an invalid URL), otherwise ``default``.

    Args:
        default: Value returned when ``REDIS_URL`` is unset/empty. The
            platform default is the Docker-internal ``redis`` hostname,
            db 0. Pass ``None`` for call sites that treat "not
            configured" as a signal (e.g. skip publishing, or build a
            client from REDIS_HOST/REDIS_PORT instead).
    """
    url = (os.getenv("REDIS_URL") or "").strip()
    return url or default
