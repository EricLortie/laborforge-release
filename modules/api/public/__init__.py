# modules/api/public/__init__.py
"""
Public API router package: discovery, content, chat, and status endpoints.

Implementation is split under this package; the composed router lives in ``router.py``.
"""

from modules.api.dependencies import get_current_user_optional

from modules.api.public.activity import _build_activity_table_item
from modules.api.public.content import _public_chat_author_from_content
from modules.api.public.router import router
from modules.api.public.status import (
    _get_degradation_health,
    _get_ecosystem_degradation_status,
    build_public_status_payload,
)
from modules.api.public.utils import (
    _build_safe_public_error,
    get_client_ip,
)

__all__ = [
    "router",
    "get_current_user_optional",
    "get_client_ip",
    "_get_ecosystem_degradation_status",
    "_build_activity_table_item",
    "_build_safe_public_error",
    "_public_chat_author_from_content",
    "_get_degradation_health",
    "build_public_status_payload",
]
