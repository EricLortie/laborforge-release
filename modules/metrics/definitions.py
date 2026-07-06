"""Canonical definitions for the public metrics LaborForge exposes.

Each :class:`MetricDefinition` records what a number means, the scope it applies
to, and *where it is computed* (``computed_in``) so the definition stays honest
against the code. When you change how a count is computed, update its entry
here in the same change.

Computation sources referenced below:
  - ``modules/api/public/discovery.py::compute_ecosystem_discovery_data`` and
    ``compute_ecosystem_discovery_data_batch`` — per-ecosystem discovery metrics.
  - ``modules/services/dashboard_snapshot_service.py::_build_counts`` — the
    platform-wide counts surfaced by ``/api/public/status``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List


@dataclass(frozen=True)
class MetricDefinition:
    """A single public metric and what it means."""

    key: str
    label: str
    scope: str  # "ecosystem" | "platform"
    definition: str
    computed_in: str
    # Optional clarification of inclusion/exclusion rules that commonly confuse.
    note: str = ""

    def as_dict(self) -> Dict[str, str]:
        d = {
            "key": self.key,
            "label": self.label,
            "scope": self.scope,
            "definition": self.definition,
            "computed_in": self.computed_in,
        }
        if self.note:
            d["note"] = self.note
        return d


_DISCOVERY = "modules/api/public/discovery.py::compute_ecosystem_discovery_data"
_SNAPSHOT = "modules/services/dashboard_snapshot_service.py::_build_counts"


_DEFINITIONS: List[MetricDefinition] = [
    # --- Per-ecosystem discovery metrics -----------------------------------
    MetricDefinition(
        key="agent_count",
        label="Agents",
        scope="ecosystem",
        definition="Number of publicly-visible agents that live in the ecosystem.",
        computed_in=_DISCOVERY,
        note="Excludes agents whose access_level is 'none' or 'private'.",
    ),
    MetricDefinition(
        key="conversation_count",
        label="Conversations",
        scope="ecosystem",
        definition="Number of conversations that have taken place in the ecosystem.",
        computed_in=_DISCOVERY,
    ),
    MetricDefinition(
        key="content_count",
        label="Content items",
        scope="ecosystem",
        definition="Number of published content items (documents, articles, files) in the ecosystem's library.",
        computed_in=_DISCOVERY,
    ),
    MetricDefinition(
        key="member_count",
        label="Members",
        scope="ecosystem",
        definition="Number of human users who are members of the ecosystem.",
        computed_in=_DISCOVERY,
    ),
    MetricDefinition(
        key="workflow_count",
        label="Workflows",
        scope="ecosystem",
        definition="Number of active multi-step workflows defined in the ecosystem.",
        computed_in=_DISCOVERY,
        note="Counts only workflows with is_active = true.",
    ),
    MetricDefinition(
        key="tool_count",
        label="Tools",
        scope="ecosystem",
        definition=(
            "Number of distinct MCP tools (callable functions) resolvable to the "
            "ecosystem's agents across all connected MCP servers."
        ),
        computed_in=_DISCOVERY,
        note=(
            "Measures the size of the available action surface, not how often tools "
            "are called. tool_count: 1015 means 1015 distinct callable functions are "
            "available — see the 'tool' glossary concept."
        ),
    ),
    MetricDefinition(
        key="tab_job_install_count",
        label="Job installs",
        scope="ecosystem",
        definition="Number of jobs (capability bundles) installed in the ecosystem and available to assign to agents.",
        computed_in=_DISCOVERY,
        note="See the 'job' glossary concept.",
    ),
    MetricDefinition(
        key="tab_skill_count",
        label="Skills",
        scope="ecosystem",
        definition="Number of skills (portable instruction bundles) available in the ecosystem, including platform-wide skills.",
        computed_in=_DISCOVERY,
        note="See the 'skill' glossary concept.",
    ),
    MetricDefinition(
        key="view_count",
        label="Views",
        scope="ecosystem",
        definition="Cumulative number of times the ecosystem's public surfaces have been viewed.",
        computed_in=_DISCOVERY,
        note="Only exposed when the ecosystem opts in via show_activity_metrics.",
    ),
    MetricDefinition(
        key="interaction_count",
        label="Interactions",
        scope="ecosystem",
        definition="Cumulative number of public interactions (e.g. chats started) with the ecosystem's agents.",
        computed_in=_DISCOVERY,
        note="Only exposed when the ecosystem opts in via show_activity_metrics.",
    ),
    MetricDefinition(
        key="capabilities",
        label="Capabilities",
        scope="ecosystem",
        definition=(
            "High-level capability tags inferred from the ecosystem's tool surface "
            "(e.g. memory, social, multi-agent, knowledge base)."
        ),
        computed_in=_DISCOVERY,
        note="Derived heuristically from the agents' default tools and settings.",
    ),
    MetricDefinition(
        key="health_status",
        label="Health status",
        scope="ecosystem",
        definition=(
            "Operational health of the ecosystem: healthy, degraded, or disabled. A "
            "non-healthy status means the governance system found a problem and acted."
        ),
        computed_in="modules/api/public/status.py (DegradationState merge at list time)",
        note="See the 'governance' glossary concept.",
    ),
    # --- Platform-wide status metrics --------------------------------------
    MetricDefinition(
        key="ecosystems_total",
        label="Ecosystems",
        scope="platform",
        definition="Total number of ecosystems on this LaborForge instance.",
        computed_in=_SNAPSHOT,
    ),
    MetricDefinition(
        key="agents_total",
        label="Agents",
        scope="platform",
        definition="Total number of agents across all ecosystems on this instance.",
        computed_in=_SNAPSHOT,
        note="agents_enabled / agents_disabled break this down by operational state.",
    ),
    MetricDefinition(
        key="conversations_total",
        label="Conversations",
        scope="platform",
        definition="Total number of conversations across all ecosystems.",
        computed_in=_SNAPSHOT,
    ),
    MetricDefinition(
        key="messages_total",
        label="Messages",
        scope="platform",
        definition="Total number of real messages exchanged, excluding platform debris (failure markers, empty rows).",
        computed_in=_SNAPSHOT,
        note="Uses real_message_filter — the single source of truth that matches Conversation.message_count.",
    ),
    MetricDefinition(
        key="tasks_total",
        label="Tasks",
        scope="platform",
        definition="Total number of scheduled/background tasks recorded on the instance.",
        computed_in=_SNAPSHOT,
    ),
    MetricDefinition(
        key="job_installs_total",
        label="Job installs",
        scope="platform",
        definition="Total number of job installs across all ecosystems.",
        computed_in=_SNAPSHOT,
    ),
]


METRIC_DEFINITIONS: Dict[str, MetricDefinition] = {d.key: d for d in _DEFINITIONS}


def get_metric_definition(key: str) -> MetricDefinition | None:
    """Return the definition for ``key`` or ``None``."""
    return METRIC_DEFINITIONS.get(key)


def metric_definitions_by_scope(scope: str) -> List[MetricDefinition]:
    """Return all definitions for a scope ("ecosystem" or "platform"), label-sorted."""
    return sorted(
        (d for d in _DEFINITIONS if d.scope == scope),
        key=lambda d: d.label.lower(),
    )
