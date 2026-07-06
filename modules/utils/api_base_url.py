"""Single source of truth for resolving the platform API base URL.

Historically the codebase resolved the API base URL through two competing
env vars (``LABORFORGE_API_URL`` and ``API_BASE_URL``) with helper logic
copy-pasted (or inlined with drifting defaults) across a dozen call sites.
This module owns the precedence so every caller agrees:

1. ``LABORFORGE_API_URL`` — explicit public API URL (recommended for
   production, e.g. ``https://laborforge.io``).
2. ``API_BASE_URL`` — alternative/legacy base URL setting.
3. ``default`` — Docker-internal hostname ``http://api:8000`` unless the
   caller overrides it (e.g. host-side callers that need
   ``http://host.docker.internal:8000``).

Keep this module a strict leaf (stdlib-only imports): it is used by
lightweight sidecar/worker code paths that must not pull in the ORM or
FastAPI at import time.
"""

from __future__ import annotations

import os
from typing import Optional

DEFAULT_API_BASE_URL = "http://api:8000"


def get_api_base_url(default: Optional[str] = DEFAULT_API_BASE_URL) -> Optional[str]:
    """Resolve the platform API base URL from the environment.

    Precedence: ``LABORFORGE_API_URL`` -> ``API_BASE_URL`` -> ``default``.

    Args:
        default: Value returned when neither env var is set. Callers whose
            processes run outside the Docker network should pass their own
            (e.g. ``http://host.docker.internal:8000``); pass ``None`` to
            get ``None`` back when nothing is configured.
    """
    return (
        os.getenv("LABORFORGE_API_URL")
        or os.getenv("API_BASE_URL")
        or default
    )
