"""Platform-default content-sidebar widget registry.

This is the lowest layer of the cascading manifest (see
``docs/architecture/CONTENT_SIDEBAR_WIDGETS_PLAN.md`` §3.1). It defines the
platform-default widget stack plus per-widget metadata. Tenant, agent, and
content overrides layer on top in Phase 2; in Phase 1 the resolver consumes
``DEFAULT_STACK`` verbatim.

``default_order`` values leave gaps (10, 20, ...) so later phases can slot
new widgets between existing ones without renumbering. The full proposed
stack lives in the plan doc; the code reaches it incrementally, one phase
per PR, so every shipped endpoint returns only fully-implemented widgets.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List


class WidgetTier(str, Enum):
    """How a widget's ``data`` payload is produced."""

    CLIENT = "client"      # rendered entirely frontend-side; data is null
    CACHED = "cached"      # server-hydrated from already-computed data (no inference)
    RUNTIME = "runtime"    # populated by an agent action mid-conversation
    EXISTING = "existing"  # existing frontend component (chat/voice); data is null


@dataclass(frozen=True)
class WidgetSpec:
    """Static metadata for a sidebar widget type."""

    type: str
    tier: WidgetTier
    default_order: int
    # Per-widget display defaults. The registry is the authoritative source
    # for these (overridable via cascading config in Phase 2); they are
    # display preferences, not platform safety limits.
    default_config: Dict[str, object] = field(default_factory=dict)


# Registry of every widget type the resolver knows how to emit. Grows one
# phase per PR. Phase 1.1 ships the two cached widgets below; chat/voice
# join the manifest in Phase 1.3 alongside the frontend renderer, and the
# remaining widgets land in later phases.
WIDGET_SPECS: Dict[str, WidgetSpec] = {
    "key_takeaways": WidgetSpec(
        type="key_takeaways",
        tier=WidgetTier.CACHED,
        default_order=10,
    ),
    "agent_panel": WidgetSpec(
        type="agent_panel",
        tier=WidgetTier.CACHED,
        default_order=20,
        # No max by default — the agent provider already returns the
        # ranked author/primary/admin roster (<=3). A tenant can cap via
        # config in Phase 2.
        default_config={},
    ),
    "related_reads": WidgetSpec(
        type="related_reads",
        tier=WidgetTier.CACHED,
        default_order=40,
        # `count` mirrors the existing /related endpoint's per-bucket size
        # (3) — a display default defined here as the authoritative source,
        # overridable via cascading config; not a platform safety limit.
        default_config={"scope": "ecosystem", "count": 3},
    ),
    "collection_nav": WidgetSpec(
        type="collection_nav",
        tier=WidgetTier.CACHED,
        default_order=50,
    ),
}


# The platform-default ordered stack (Phase 1.1-1.2 subset). The resolver
# iterates this list; widgets whose hydrator finds nothing to show are
# dropped, which is the Phase-1 form of the "no empty widgets" guarantee.
# (List order is cosmetic — the resolver sorts by default_order.)
DEFAULT_STACK: List[str] = [
    "key_takeaways",
    "agent_panel",
    "related_reads",
    "collection_nav",
]
