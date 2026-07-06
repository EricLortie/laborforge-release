"""Positive ("allow-list") scope filter for surgical, update-and-maintain seeding.

The full seed (reset / fresh launch) runs every phase. For in-place maintenance
on an **already-seeded** database — dev or prod — you often want to reconcile
only ONE section against its YAML (e.g. re-seed just ``jobs`` after adding a new
baseline job) without re-running the whole pipeline or its launch-convergence
tail.

``SEED_ONLY=jobs,skills`` (env) — surfaced as ``lf db_seed --only jobs,skills`` —
activates that. The contract:

* **Empty / unset ⇒ full seed.** 100% backwards compatible: every gate is
  ``scope is None or scope.includes_*(x)`` and an unscoped ``SeedScope`` returns
  ``True`` for everything.
* **Unknown scope ⇒ hard error.** Fail-closed. A typo must never silently seed
  *everything* (dangerous) or *nothing* (a no-op masquerading as success).
* **Allow-list, orthogonal to the ``SKIP_*`` deny-list.** ``SKIP_DOCUMENT_SEEDING``
  removes one phase from a full run; ``SEED_ONLY`` selects the only phases that
  run. They compose (a skipped phase stays skipped even if its scope is named).
* **A scoped run is "surgical".** Callers use :pyattr:`SeedScope.is_scoped` to
  short-circuit the heavy launch-convergence tail (content audit, onboarding
  waits, vectorization convergence, dashboard warmup) — those exist to bring a
  *fresh* platform to a launchable state, not to reconcile one section on a live
  one.

The registry maps each operator-facing scope to the concrete phases it controls
across the **two** seed phase-lists:

* ``sections`` — keys gated inside :meth:`modules.yaml_seeder.YAMLSeeder.seed_all`
  (the core-entity monolith: ecosystems, agents, users, jobs, …).
* ``steps`` — names in the ``run_seed.py`` ``steps[]`` list (infra/config:
  mcp, providers, prompts, skill registries, federation, …).

Adding a new scope is pure data: register it here with the phase ids it owns;
the gates in ``seed_all`` / ``run_seed`` consult the same registry, so nothing
else changes.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Dict, FrozenSet, List, Optional, Tuple


@dataclass(frozen=True)
class ScopeDef:
    """One operator-facing seed scope and the phases it controls."""

    name: str
    description: str
    # Section keys gated inside YAMLSeeder.seed_all().
    sections: Tuple[str, ...] = ()
    # Step names in run_seed.py's steps[] list.
    steps: Tuple[str, ...] = ()
    # Heavy/slow phases (image generation, document vectorization, memories).
    # Informational — surfaced in help/logging so operators know a scope is
    # expensive; does not change gating.
    heavy: bool = False


# Canonical scope registry. Operator-facing names map to the concrete phase ids
# they own. Keep names short, lowercase, and stable — they are part of the CLI
# surface (`lf db_seed --only <name>`).
SEED_SCOPES: Dict[str, ScopeDef] = {
    # ---- core entities (YAMLSeeder.seed_all sections) ----
    "ecosystems": ScopeDef(
        "ecosystems", "Ecosystem definitions", sections=("ecosystems",)
    ),
    "agents": ScopeDef("agents", "Agent definitions", sections=("agents",)),
    "users": ScopeDef(
        "users", "Seeded users + ecosystem memberships", sections=("users",)
    ),
    "jobs": ScopeDef(
        "jobs",
        "Job templates / releases / installs + role-based assignments",
        sections=("jobs", "role_job_assignments"),
    ),
    "workflows": ScopeDef(
        "workflows", "Workflow definitions", sections=("workflows",)
    ),
    "documents": ScopeDef(
        "documents",
        "Document / RAG content packages (slow: queues vectorization)",
        sections=("documents", "content_packages"),
        heavy=True,
    ),
    "memories": ScopeDef(
        "memories",
        "Seeded agent memories (slow: embeddings)",
        sections=("memories",),
        heavy=True,
    ),
    "activitypub": ScopeDef(
        "activitypub", "ActivityPub actor records", sections=("activitypub",)
    ),
    # ---- infrastructure / config (run_seed.py steps) ----
    "providers": ScopeDef(
        "providers",
        "Provider configurations + cascading model config",
        steps=("seed_provider_configurations", "seed_cascading_configuration"),
    ),
    "mcp": ScopeDef(
        "mcp",
        "MCP server definitions, platform instances, agent permissions",
        steps=(
            "seed_mcp_definitions",
            "seed_platform_mcp_instances",
            "seed_admin_agent_mcp_permissions",
            "seed_all_agents_mcp_permissions",
        ),
    ),
    "prompts": ScopeDef(
        "prompts", "System prompt templates", steps=("seed_prompt_templates",)
    ),
    "operating_modes": ScopeDef(
        "operating_modes",
        "Canonical system operating modes",
        steps=("seed_operating_modes",),
    ),
    "skills": ScopeDef(
        "skills",
        "Skill templates + external skill registries (ClawHub, MCP Registry)",
        sections=("skills",),
        steps=("seed_skill_registries",),
    ),
    "federation": ScopeDef(
        "federation",
        "Federation settings, seed peers, A2A discovery",
        steps=(
            "seed_federation_settings",
            "seed_federation_peers",
            "seed_federation_a2a_discovery",
        ),
    ),
    "sso": ScopeDef("sso", "SSO providers", steps=("seed_sso_providers",)),
    "email": ScopeDef(
        "email", "Email providers + agent inbox bindings", steps=("seed_email_providers",)
    ),
    "scheduled_tasks": ScopeDef(
        "scheduled_tasks",
        "Scheduled-task cadence definitions",
        steps=("seed_scheduled_tasks",),
    ),
    "branding": ScopeDef(
        "branding",
        "AI-generated ecosystem branding images (slow + paid)",
        steps=("generate_ecosystem_branding_images",),
        heavy=True,
    ),
    "avatars": ScopeDef(
        "avatars",
        "AI-generated agent avatars (slow + paid)",
        steps=("generate_agent_profile_photos",),
        heavy=True,
    ),
    "voice": ScopeDef(
        "voice", "Default voice settings", steps=("seed_default_voice_settings",)
    ),
    "video": ScopeDef(
        "video", "Ecosystem video configuration", steps=("seed_ecosystem_video_config",)
    ),
    "analytics": ScopeDef(
        "analytics", "GCP analytics configuration", steps=("seed_gcp_analytics",)
    ),
    "notices": ScopeDef(
        "notices", "Sitewide notices", steps=("seed_sitewide_notices",)
    ),
    "projects": ScopeDef(
        "projects",
        "Internal projects + calendar/project providers",
        steps=("seed_internal_projects", "seed_calendar_and_project_providers"),
    ),
    "reactions": ScopeDef(
        "reactions", "Social reaction types", steps=("seed_reaction_types",)
    ),
}


# Dependency order for the scoped executor (YAMLSeeder.seed_scoped) — ecosystems
# first, derived/heavy sections last. Every section-bearing scope MUST appear
# here (asserted in tests); steps-only scopes (mcp/prompts/...) are absent
# because run_seed filters its steps[] list for those, not the executor.
SECTION_SCOPE_ORDER: Tuple[str, ...] = (
    "ecosystems",
    "users",
    "agents",
    "jobs",
    "workflows",
    "skills",
    "memories",
    "documents",
    "activitypub",
)


# Forgiving singular/plural (and obvious synonym) aliases. Resolved BEFORE
# validation, so `--only job` works but `--only frobnicate` still fails closed.
SCOPE_ALIASES: Dict[str, str] = {
    "ecosystem": "ecosystems",
    "agent": "agents",
    "user": "users",
    "job": "jobs",
    "workflow": "workflows",
    "document": "documents",
    "docs": "documents",
    "doc": "documents",
    "memory": "memories",
    "provider": "providers",
    "models": "providers",
    "prompt": "prompts",
    "prompt_templates": "prompts",
    "operating_mode": "operating_modes",
    "modes": "operating_modes",
    "skill": "skills",
    "skill_registries": "skills",
    "avatar": "avatars",
    "reaction": "reactions",
    "reaction_types": "reactions",
    "project": "projects",
    "notice": "notices",
}


_SEPARATORS = re.compile(r"[,\s]+")


@dataclass(frozen=True)
class SeedScope:
    """A parsed, validated set of requested scopes.

    An empty set means *unscoped* — i.e. a full seed — and every ``includes_*``
    predicate returns ``True``. This is what keeps existing callers unchanged.
    """

    names: FrozenSet[str] = field(default_factory=frozenset)

    @property
    def is_scoped(self) -> bool:
        """True when a subset was explicitly requested (surgical mode)."""
        return bool(self.names)

    def _defs(self) -> List[ScopeDef]:
        return [SEED_SCOPES[n] for n in self.names]

    def includes_section(self, section: str) -> bool:
        """Whether a ``seed_all`` section key should run under this scope."""
        if not self.is_scoped:
            return True
        return any(section in d.sections for d in self._defs())

    def includes_step(self, step_name: str) -> bool:
        """Whether a ``run_seed`` step name should run under this scope."""
        if not self.is_scoped:
            return True
        return any(step_name in d.steps for d in self._defs())

    @property
    def runs_seed_all(self) -> bool:
        """Whether the ``YAMLSeeder.seed_all`` monolith needs to run at all.

        False when every requested scope is steps-only (e.g. ``--only mcp``),
        letting ``run_seed`` skip the whole core-entity pass.
        """
        if not self.is_scoped:
            return True
        return any(d.sections for d in self._defs())

    def section_scopes(self) -> List[str]:
        """Requested scope names that drive ``seed_all`` sections, dep-ordered.

        These are what the scoped executor (``YAMLSeeder.seed_scoped``)
        dispatches. Steps-only scopes (mcp, prompts, ...) are excluded — run_seed
        filters its ``steps[]`` list for those. Empty when unscoped (a full seed
        uses ``seed_all`` directly, not the scoped executor).
        """
        if not self.is_scoped:
            return []
        requested = {n for n in self.names if SEED_SCOPES[n].sections}
        return [n for n in SECTION_SCOPE_ORDER if n in requested]

    @property
    def label(self) -> str:
        """Stable, human/log-friendly rendering of the active scope."""
        return ",".join(sorted(self.names)) if self.is_scoped else "all"


def parse_seed_scope(raw: Optional[str] = None) -> SeedScope:
    """Parse ``SEED_ONLY`` (or an explicit string) into a validated ``SeedScope``.

    Accepts comma- and/or whitespace-separated names, resolves singular/synonym
    aliases, and raises ``ValueError`` on any unknown scope (fail-closed).
    ``None`` / empty ⇒ unscoped (full seed).
    """
    if raw is None:
        raw = os.getenv("SEED_ONLY", "")
    tokens = [t for t in _SEPARATORS.split((raw or "").strip().lower()) if t]
    resolved = {SCOPE_ALIASES.get(t, t) for t in tokens}
    unknown = sorted(resolved - set(SEED_SCOPES))
    if unknown:
        raise ValueError(
            f"Unknown seed scope(s): {unknown}. "
            f"Valid scopes: {sorted(SEED_SCOPES)}"
        )
    return SeedScope(names=frozenset(resolved))


def all_scope_names() -> List[str]:
    """Sorted list of valid scope names (for CLI help / validation)."""
    return sorted(SEED_SCOPES)
