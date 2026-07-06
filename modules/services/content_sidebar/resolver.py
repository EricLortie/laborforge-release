"""Content sidebar resolver.

Turns a content piece + viewer context into the ordered, hydrated widget
list the public sidebar renders. See
``docs/architecture/CONTENT_SIDEBAR_WIDGETS_PLAN.md``.

Phase 1 behaviour: iterate the platform ``DEFAULT_STACK``, hydrate each
widget, and drop any whose hydrator returns ``None`` (nothing to show).
The tenant/agent/content cascade and declarative visibility predicates are
layered on in Phase 2 — the resolver's signature is designed to absorb them
without changing callers.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import Content, Ecosystem, User
from modules.services.content_sidebar.hydrators import (
    hydrate_agent_panel,
    hydrate_collection_nav,
    hydrate_key_takeaways,
    hydrate_related_reads,
)
from modules.services.content_sidebar.registry import (
    DEFAULT_STACK,
    WIDGET_SPECS,
)

logger = logging.getLogger(__name__)


@dataclass
class SidebarContext:
    """Everything a hydrator needs, assembled by the endpoint.

    ``visible_access_levels`` is computed by the caller (it depends on
    ``modules.api.public.utils`` which the service layer must not import) and
    passed in so hydrators can filter related/sibling content consistently
    with the rest of the public surface.
    """

    db: Session
    content: Content
    ecosystem: Ecosystem
    viewer: Optional[User]
    ip_address: Optional[str]
    visible_access_levels: List[str]
    # Lazy data providers injected by the api layer (the service must not
    # import from modules.api). A hydrator whose provider is absent returns
    # None and its widget is dropped — which keeps resolver-only unit tests
    # decoupled from the api helpers.
    agents_provider: Optional[Callable[[], List[Dict[str, Any]]]] = None
    related_provider: Optional[Callable[[], Dict[str, Any]]] = None


# Widget type -> hydrator(ctx, config). Only cached-tier widgets appear here;
# client- and existing-tier widgets carry ``data: null`` and are added by the
# frontend manifest in later phases.
_HYDRATORS: Dict[
    str, Callable[[SidebarContext, Dict[str, Any]], Optional[Dict[str, Any]]]
] = {
    "key_takeaways": hydrate_key_takeaways,
    "agent_panel": hydrate_agent_panel,
    "collection_nav": hydrate_collection_nav,
    "related_reads": hydrate_related_reads,
}


def resolve_content_sidebar(ctx: SidebarContext) -> List[Dict[str, Any]]:
    """Resolve the ordered, hydrated sidebar widget list for a content piece.

    A hydrator that raises is logged and its widget dropped — one widget's
    DB hiccup must never 500 the whole sidebar (mirrors the platform's
    non-blocking auto-versioning pattern).
    """
    widgets: List[Dict[str, Any]] = []

    for wtype in DEFAULT_STACK:
        spec = WIDGET_SPECS.get(wtype)
        if spec is None:
            logger.warning("content_sidebar: unknown widget type in stack: %s", wtype)
            continue

        hydrator = _HYDRATORS.get(wtype)
        data: Optional[Dict[str, Any]] = None
        if hydrator is not None:
            try:
                data = hydrator(ctx, dict(spec.default_config))
            except Exception:  # pragma: no cover - defensive
                logger.exception(
                    "content_sidebar: hydrator failed for %s (content_id=%s)",
                    wtype,
                    getattr(ctx.content, "id", None),
                )
                continue
            # Cached widget with nothing to show -> drop (no empty widgets).
            if data is None:
                continue

        widgets.append(
            {
                "type": spec.type,
                "order": spec.default_order,
                "config": dict(spec.default_config),
                "data": data,
                "state": "ready",
            }
        )

    widgets.sort(key=lambda w: w["order"])
    return widgets
