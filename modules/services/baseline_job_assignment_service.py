"""Baseline job assignment -- make every agent reach the baseline jobs it should,
on every path (seed, ecosystem create, agent create, periodic reconcile).

Background: the YAML seeder assigns baseline jobs to agents at seed time from
each job package's ``seed_assignments`` (match_all / auto_capability_match /
match_tags / ...). But agents and ecosystems created at RUNTIME never re-ran the
seeder, so they could miss baseline jobs entirely -- the gap the hardcoded
ambient tool floor (a2a / workflow lists in effective_tool_policy.py) used to
mask, and which left EcosystemInitializationService._run_auto_assignments a
no-op (it reads required_capabilities/seed_assignments from JobRelease.
manifest_json, which does not carry them).

This service re-applies the authoritative job.yaml declaration to the CURRENT
agents, so runtime tenants converge to the same grants the seed would have
produced. Two assignment shapes:

  * UNIVERSAL baseline jobs -- ``seed_assignments`` that are all bare ``match_all``
    (no capability/tag/role filter) -- go to EVERY agent in EVERY ecosystem.
    These replace the old hardcoded floor (baseline-a2a, baseline-workflow) and
    also finally extend match_all jobs like baseline-search to runtime tenants.
  * Other baseline jobs follow their per-ecosystem ``seed_assignments`` rules
    (capability / tag / role matched), exactly like the seeder.

The job package (job.yaml) stays the single source of truth; nothing here
duplicates a tool list. The pure resolver functions take lightweight agent dicts
so they unit-test without a database.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_PACKAGES_ROOT = Path(__file__).resolve().parents[2] / "imports" / "packages" / "jobs"

# Keys (other than match_all / exclude_agents) that narrow a rule's targets. A
# rule carrying any of these is NOT a bare match_all, so the job is not universal.
_TARGETING_KEYS = frozenset({
    "match_system_agents", "match_non_system_agents", "match_tags",
    "match_capabilities", "auto_capability_match", "agent_slug",
})


# --------------------------------------------------------------------------- #
# Pure resolver (unit-tested; no DB, no side effects)
# --------------------------------------------------------------------------- #

def _required_backed_by_agent(required: str, agent_caps: Set[str]) -> bool:
    """Does any of the agent's capabilities satisfy this required capability?

    Exact, agent wildcard (``content.*`` -> ``content.read``), or agent
    bare-category (``content`` -> ``content.read``).
    """
    if not required:
        return False
    if required in agent_caps:
        return True
    rcat = required.split(".", 1)[0]
    for a in agent_caps:
        if not a:
            continue
        if a.endswith(".*") and required.startswith(a[:-2] + "."):
            return True
        if "." not in a and a == rcat:
            return True
    return False


def capability_overlap_ratio(
    agent_caps: Sequence[str], required_caps: Sequence[str]
) -> float:
    """Fraction (0..1) of required capabilities the agent satisfies."""
    req = [c for c in (required_caps or []) if c]
    if not req:
        return 0.0
    caps = {c for c in (agent_caps or []) if c}
    matched = sum(1 for r in req if _required_backed_by_agent(r, caps))
    return matched / len(req)


def is_universal_baseline(seed_assignments: Sequence[Dict[str, Any]]) -> bool:
    """True when every rule is a bare ``match_all`` (only match_all / exclude).

    Such a job grants to all agents regardless of capability, so it should reach
    every agent in every ecosystem -- including runtime-created tenants the
    per-ecosystem-slug list never enumerated.
    """
    rules = list(seed_assignments or [])
    if not rules:
        return False
    for r in rules:
        if not r.get("match_all"):
            return False
        if any(k in r for k in _TARGETING_KEYS):
            return False
    return True


def universal_excluded_slugs(seed_assignments: Sequence[Dict[str, Any]]) -> Set[str]:
    """Agent slugs excluded across a universal job's rules."""
    out: Set[str] = set()
    for r in seed_assignments or []:
        for s in (r.get("exclude_agents") or []):
            if s:
                out.add(s)
    return out


def resolve_rule_target_ids(
    agents: Sequence[Dict[str, Any]],
    rule: Dict[str, Any],
    *,
    required_capabilities: Optional[Sequence[str]] = None,
) -> Set[int]:
    """Agent ids ONE seed_assignment rule targets, within ``agents``.

    ``agents`` is a list of dicts: id, slug, capabilities (list), tags (list),
    is_platform_agent (bool). Mirrors the YAML seeder's seed_assignment semantics
    -- the runtime-convergence twin of the seed-time path.
    """
    exclude = {s for s in (rule.get("exclude_agents") or [])}
    pool = [a for a in agents if a.get("slug") not in exclude]

    slug = rule.get("agent_slug")
    if slug:
        return {a["id"] for a in pool if a.get("slug") == slug}

    if rule.get("match_all"):
        return {a["id"] for a in pool}

    if rule.get("match_system_agents"):
        return {a["id"] for a in pool if a.get("is_platform_agent")}

    if rule.get("match_non_system_agents"):
        return {a["id"] for a in pool if not a.get("is_platform_agent")}

    mode = (rule.get("match_mode") or "any").lower()

    tags = rule.get("match_tags")
    if tags:
        want = {t for t in tags}
        out: Set[int] = set()
        for a in pool:
            have = {t for t in (a.get("tags") or [])}
            if (mode == "all" and want <= have) or (mode != "all" and (want & have)):
                out.add(a["id"])
        return out

    caps = rule.get("match_capabilities")
    if caps:
        out = set()
        for a in pool:
            acaps = {c for c in (a.get("capabilities") or [])}
            sat = [c for c in caps if _required_backed_by_agent(c, acaps)]
            if (mode == "all" and len(sat) == len(caps)) or (mode != "all" and sat):
                out.add(a["id"])
        return out

    if rule.get("auto_capability_match"):
        min_ratio = float(rule.get("min_match_ratio", 0.5))
        return {
            a["id"] for a in pool
            if capability_overlap_ratio(
                a.get("capabilities") or [], required_capabilities or []
            ) >= min_ratio
        }

    return set()


def resolve_targets_for_ecosystem(
    agents: Sequence[Dict[str, Any]],
    seed_assignments: Sequence[Dict[str, Any]],
    *,
    ecosystem_slug: str,
    required_capabilities: Optional[Sequence[str]] = None,
) -> Set[int]:
    """Union of seed_assignment rules applicable to this ecosystem.

    A rule applies when its ``ecosystem_slug`` matches, or when it carries no
    ``ecosystem_slug`` (a general rule). Pure.
    """
    targets: Set[int] = set()
    for rule in seed_assignments or []:
        rslug = rule.get("ecosystem_slug")
        if rslug and rslug != ecosystem_slug:
            continue
        targets |= resolve_rule_target_ids(
            agents, rule, required_capabilities=required_capabilities
        )
    return targets


# --------------------------------------------------------------------------- #
# Service (DB glue; verified in the stack pass)
# --------------------------------------------------------------------------- #

class BaselineJobAssignmentService:
    """Ensure every agent has the baseline jobs its ecosystem's packages grant."""

    def __init__(self, db: Session, packages_root: Optional[Path] = None):
        self.db = db
        self.packages_root = Path(packages_root) if packages_root else _PACKAGES_ROOT

    def _job_config(self, slug: str) -> Optional[Dict[str, Any]]:
        from modules.import_package.reader import JobPackageReader

        d = self.packages_root / slug
        if not d.exists():
            return None
        try:
            return JobPackageReader(str(d)).get_job_config()
        except Exception as e:  # noqa: BLE001 -- a bad package must not abort the sweep
            logger.warning("baseline assign: cannot read job package %s: %s", slug, e)
            return None

    def _baseline_templates(self):
        from modules.models import JobTemplate
        return self.db.query(JobTemplate).filter(JobTemplate.category == "baseline").all()

    def _agent_dicts(self, ecosystem_id: int, agent_ids=None) -> List[Dict[str, Any]]:
        from modules.models import Agent
        q = self.db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id)
        if agent_ids is not None:
            q = q.filter(Agent.id.in_(list(agent_ids)))
        out: List[Dict[str, Any]] = []
        for a in q.all():
            out.append({
                "id": a.id,
                "slug": a.slug,
                "capabilities": list(a.capabilities or []),
                "tags": list(getattr(a, "tags", None) or []),
                "is_platform_agent": bool(getattr(a, "is_platform_agent", False)),
            })
        return out

    def _latest_release(self, template_id: int):
        from modules.models import JobRelease
        return (
            self.db.query(JobRelease)
            .filter(JobRelease.template_id == template_id)
            .order_by(JobRelease.created_at.desc())
            .first()
        )

    def _ensure_install(self, ecosystem_id: int, release_id: int):
        from modules.models import JobInstall
        inst = (
            self.db.query(JobInstall)
            .filter(JobInstall.ecosystem_id == ecosystem_id, JobInstall.release_id == release_id)
            .first()
        )
        if inst:
            return inst
        inst = JobInstall(
            ecosystem_id=ecosystem_id, release_id=release_id,
            status="installed", install_config_overrides={},
        )
        self.db.add(inst)
        self.db.flush()
        return inst

    def ensure_for_ecosystem(
        self, ecosystem_id: int, agent_ids=None, *, commit: bool = True
    ) -> Dict[str, Any]:
        """Ensure baseline-job assignments exist for (a subset of) an ecosystem's
        agents. Idempotent; only creates missing AgentJobAssignment rows.
        """
        from modules.models import Ecosystem, AgentJobAssignment

        eco = self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not eco:
            return {"ecosystem_id": ecosystem_id, "error": "ecosystem not found", "assignments_created": 0}

        agents = self._agent_dicts(ecosystem_id, agent_ids)
        created = 0
        jobs_seen = 0
        for tmpl in self._baseline_templates():
            cfg = self._job_config(tmpl.slug)
            if cfg is None:
                continue
            release = self._latest_release(tmpl.id)
            if not release:
                continue
            install = self._ensure_install(ecosystem_id, release.id)
            jobs_seen += 1

            seed_assignments = cfg.get("seed_assignments") or []
            if is_universal_baseline(seed_assignments):
                excluded = universal_excluded_slugs(seed_assignments)
                target_ids = {a["id"] for a in agents if a.get("slug") not in excluded}
            else:
                target_ids = resolve_targets_for_ecosystem(
                    agents, seed_assignments,
                    ecosystem_slug=eco.slug,
                    required_capabilities=cfg.get("required_capabilities") or [],
                )

            for aid in target_ids:
                exists = (
                    self.db.query(AgentJobAssignment)
                    .filter(
                        AgentJobAssignment.agent_id == aid,
                        AgentJobAssignment.job_install_id == install.id,
                    )
                    .first()
                )
                if exists:
                    continue
                self.db.add(AgentJobAssignment(agent_id=aid, job_install_id=install.id))
                created += 1

        if commit:
            self.db.commit()
        return {
            "ecosystem_id": ecosystem_id,
            "ecosystem_slug": eco.slug,
            "baseline_jobs": jobs_seen,
            "assignments_created": created,
        }

    def ensure_for_agent(self, agent, *, commit: bool = True) -> Dict[str, Any]:
        """Convenience: ensure baseline assignments for one freshly-created agent."""
        return self.ensure_for_ecosystem(
            agent.ecosystem_id, agent_ids=[agent.id], commit=commit
        )
