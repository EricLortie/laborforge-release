"""Content sidebar widget service.

Resolves the ordered, hydrated widget stack for a public content piece's
sidebar. See ``docs/architecture/CONTENT_SIDEBAR_WIDGETS_PLAN.md`` for the
full architecture (cascading manifest, widget registry, data tiers).

Phase 1: the resolver uses the platform-default stack verbatim and
hydrates the ``cached``-tier widgets it knows about. The tenant / agent /
content cascade and declarative visibility predicates arrive in Phase 2.

Public surface:
    resolve_content_sidebar(ctx) -> list[dict]   # ordered widget payloads
    SidebarContext                               # inputs the resolver needs
"""

from modules.services.content_sidebar.resolver import (
    SidebarContext,
    resolve_content_sidebar,
)

__all__ = ["SidebarContext", "resolve_content_sidebar"]
