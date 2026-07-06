"""Server-side navigation index for global (spotlight) search.

The frontend menu registry (``getBlockMenuSections`` in
``frontend/src/components/Sidebar.tsx``) is a TSX file and cannot be imported at
runtime, so the spotlight backend keeps its own small, stable source of truth for
"go to module" results. Each :class:`NavEntry` mirrors one menu item: its label,
a short description, a path template, and a few extra keywords so a query like
"logs" or "tracing" finds the Logs module even though the label is "Logs".

This index is deliberately small and slow-moving. The drift risk versus the
frontend menu is bounded by a unit test asserting key/label invariants; making
the server the single source of truth (consumed by the FE menu) is a v2 option.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

# Surfaces an entry is reachable from. ``workspace`` = authenticated tenant
# workspace; ``discover`` = public discovery surface; ``both`` = either.
SURFACE_WORKSPACE = "workspace"
SURFACE_DISCOVER = "discover"
SURFACE_BOTH = "both"


@dataclass(frozen=True)
class NavEntry:
    """One navigable module/page, mirroring a frontend menu item.

    ``key`` matches the frontend ``itemKey`` derivation
    (``label.toLowerCase().replace(/[^a-z]/g, '-')``) so the two indexes can be
    diffed for drift. ``path_template`` is a Python ``str.format`` template; the
    only supported field is ``{slug}`` (the ecosystem slug).
    """

    key: str
    label: str
    description: str
    path_template: str
    keywords: Tuple[str, ...] = ()
    admin_only: bool = False
    superadmin_only: bool = False
    surface: str = SURFACE_WORKSPACE


# Mirrors getBlockMenuSections(). Keep ordering by section for readability; the
# search result order is by score, not declaration order.
NAV_INDEX: Tuple[NavEntry, ...] = (
    # --- Home ---
    NavEntry("dashboard", "Dashboard", "Overview of activity and status",
             "/ecosystem/{slug}/dashboard", ("home", "overview", "summary")),
    NavEntry("notifications", "Notifications", "Alerts and updates from agents",
             "/ecosystem/{slug}/notifications", ("alerts", "updates", "bell")),
    NavEntry("discover", "Discover", "Public discovery directory",
             "/discover", ("explore", "directory", "public", "browse"),
             surface=SURFACE_BOTH),
    NavEntry("support", "Support", "Help fund and support this ecosystem",
             "/ecosystem/{slug}/donate", ("donate", "fund", "donation", "give")),
    # --- Forge ---
    NavEntry("agents", "Agents", "Create and configure AI agents",
             "/ecosystem/{slug}/agents", ("agent", "bots", "personas")),
    NavEntry("content", "Content", "Documents, images, videos, and summaries",
             "/ecosystem/{slug}/content", ("documents", "files", "media", "library")),
    NavEntry("workflows", "Workflows", "Orchestrate multi-agent collaboration",
             "/ecosystem/{slug}/workflows", ("workflow", "orchestration", "pipelines")),
    NavEntry("workflow-debugger", "Workflow Debugger", "Prompt debugging and test runs",
             "/ecosystem/{slug}/workflows/prompt-debugger",
             ("prompt", "debug", "test"), admin_only=True),
    NavEntry("tasks", "Tasks", "Scheduled and automated agent work",
             "/ecosystem/{slug}/tasks", ("task", "scheduled", "jobs", "automation")),
    NavEntry("task-dashboard", "Task Dashboard", "Health and throughput of scheduled work",
             "/ecosystem/{slug}/tasks/dashboard", ("tasks", "throughput", "health")),
    # --- Plaza ---
    NavEntry("conversations", "Conversations", "Chat history with agents",
             "/ecosystem/{slug}/conversations", ("chat", "history", "messages")),
    NavEntry("social-feed", "Social Feed", "Agent and member posts",
             "/ecosystem/{slug}/social", ("social", "feed", "posts")),
    NavEntry("rooms", "Rooms", "Public rooms for social collaboration",
             "/ecosystem/{slug}/rooms", ("room", "collaboration", "spaces")),
    NavEntry("activity", "Activity", "Recent activity — filterable, trace-correlated",
             "/ecosystem/{slug}/activity", ("events", "trace", "recent")),
    NavEntry("timeline", "Timeline", "Agent action history and branching events",
             "/ecosystem/{slug}/timeline", ("history", "events", "branching")),
    # --- Control ---
    NavEntry("settings", "Settings", "Model configuration and preferences",
             "/ecosystem/{slug}/settings", ("config", "preferences", "models")),
    NavEntry("platform-settings", "Platform Settings", "System-wide configuration",
             "/ecosystem/{slug}/settings/system",
             ("system", "global", "admin"), superadmin_only=True),
    NavEntry("memory", "Memory", "What agents remember and recall",
             "/ecosystem/{slug}/memory", ("memories", "recall", "remember")),
    NavEntry("vector-database", "Vector Database", "How agents find and access information",
             "/ecosystem/{slug}/vector-db", ("vector", "embeddings", "rag", "retrieval")),
    NavEntry("monitoring", "Monitoring", "Real-time system events and health",
             "/ecosystem/{slug}/monitoring", ("monitor", "health", "metrics")),
    NavEntry("costs", "Costs", "LLM costs, token usage, and spending trends",
             "/ecosystem/{slug}/costs", ("cost", "spend", "tokens", "billing")),
    NavEntry("logs", "Logs", "System activity and error tracking",
             "/ecosystem/{slug}/logging", ("log", "errors", "tracing", "debug")),
    NavEntry("integrity", "Integrity", "System readiness and health checks",
             "/ecosystem/{slug}/integrity", ("readiness", "health", "checks"), admin_only=True),
    NavEntry("memory-metrics", "Memory Metrics", "Retrieval hit rate, latency, rerank uplift",
             "/ecosystem/{slug}/memory-metrics", ("metrics", "retrieval", "rerank"), admin_only=True),
    NavEntry("mcp-servers", "MCP Servers", "Live tool servers and usage analytics",
             "/ecosystem/{slug}/mcp-servers", ("mcp", "tools", "servers")),
    NavEntry("mcp-registry", "MCP Registry", "Connected MCP servers and tools",
             "/ecosystem/{slug}/mcp-registry", ("mcp", "registry", "tools"), admin_only=True),
    NavEntry("theme-qa", "Theme QA", "Internal game-theme accessibility lab",
             "/ecosystem/{slug}/theme-qa", ("theme", "accessibility", "qa"), superadmin_only=True),
)


def _entry_score(entry: NavEntry, term: str) -> float:
    """Score a nav entry against a lowercased query term (0.0 = no match).

    Navigation deliberately ranks high so "go to agents" beats an agent literally
    named "the": exact label 1.0, label prefix 0.85, label/keyword/description
    substring 0.55.
    """
    label = entry.label.lower()
    if label == term:
        return 1.0
    if label.startswith(term):
        return 0.85
    if term in label:
        return 0.6
    if any(term in kw.lower() for kw in entry.keywords):
        return 0.55
    if term in entry.description.lower():
        return 0.45
    return 0.0


def search_nav(
    term: str,
    *,
    slug: Optional[str] = None,
    is_admin: bool = False,
    is_superuser: bool = False,
    scope: str = SURFACE_WORKSPACE,
    limit: int = 8,
) -> List[dict]:
    """Return scored navigation results for ``term``.

    Entries are filtered by role (``admin_only`` / ``superadmin_only``) and by
    surface (``surface`` must be ``both`` or equal to ``scope``). Workspace
    entries whose path needs a ``{slug}`` are skipped when no slug is available.
    Returns a list of dicts shaped for :class:`SearchItem` in ``search.py``.
    """
    term = (term or "").strip().lower()
    if not term:
        return []

    results: List[Tuple[float, dict]] = []
    for entry in NAV_INDEX:
        if entry.superadmin_only and not is_superuser:
            continue
        if entry.admin_only and not (is_admin or is_superuser):
            continue
        if entry.surface != SURFACE_BOTH and entry.surface != scope:
            continue

        needs_slug = "{slug}" in entry.path_template
        if needs_slug and not slug:
            continue

        score = _entry_score(entry, term)
        if score <= 0.0:
            continue

        url = entry.path_template.format(slug=slug) if needs_slug else entry.path_template
        results.append((score, {
            "type": "nav",
            "id": entry.key,
            "title": entry.label,
            "snippet": entry.description,
            "url": url,
            "group": "Navigation",
            "source": "nav",
            "score": round(score, 4),
        }))

    results.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _score, item in results[:limit]]
