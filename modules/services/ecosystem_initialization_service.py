"""
Ecosystem Initialization Service

Handles post-creation initialization for ecosystems, including:
- Installing baseline platform jobs
- Running job auto-assignments
- Setting up default MCP instances

This service should be called after an ecosystem is created via API
(seeded ecosystems handle their own job installation via YAML configs).
"""

import logging
from typing import Dict, List, Optional, Any

from sqlalchemy.orm import Session

from modules.models import (
    Ecosystem, Agent, JobTemplate, JobRelease, JobInstall, AgentJobAssignment,
)

logger = logging.getLogger(__name__)

# Baseline jobs that should be installed in every new ecosystem
# These provide essential platform capabilities to all agents
BASELINE_JOBS = [
    "general-contributor",  # Basic content creation, skills, social
    "general-observer",     # Read-only access to platform features
    "baseline-memory",      # Durable context is required for useful agents
    "baseline-content",     # Content read/create/engage primitives
    "baseline-social",      # Social tool capability bundle; no scheduled posting
    "content-engagement-cycle",  # Lightweight content reactions/comments
    "project-manager",      # Projects/issues bootstrap and upkeep
    "campaign-manager",     # Structured phased work and long-running coordination
]


class EcosystemInitializationService:
    """
    Service for initializing newly created ecosystems.

    Handles the gap between ecosystem creation and full functionality
    by installing baseline jobs and running auto-assignments.
    """

    def __init__(self, db: Session):
        self.db = db

    def initialize_ecosystem(
        self,
        ecosystem_id: int,
        install_baseline_jobs: bool = True,
        run_auto_assignments: bool = True,
    ) -> Dict[str, Any]:
        """
        Initialize a newly created ecosystem with baseline configuration.

        Args:
            ecosystem_id: ID of the ecosystem to initialize
            install_baseline_jobs: Whether to install baseline platform jobs
            run_auto_assignments: Whether to run capability-based job assignments

        Returns:
            Dict with initialization results
        """
        ecosystem = self.db.query(Ecosystem).filter(
            Ecosystem.id == ecosystem_id
        ).first()

        if not ecosystem:
            return {"success": False, "error": f"Ecosystem {ecosystem_id} not found"}

        results = {
            "success": True,
            "ecosystem_id": ecosystem_id,
            "ecosystem_slug": ecosystem.slug,
            "jobs_installed": [],
            "jobs_skipped": [],
            "assignments_created": 0,
            "errors": [],
        }

        # Install baseline jobs
        if install_baseline_jobs:
            job_results = self._install_baseline_jobs(ecosystem)
            results["jobs_installed"] = job_results["installed"]
            results["jobs_skipped"] = job_results["skipped"]
            results["errors"].extend(job_results["errors"])

        # Run auto-assignments for agents in this ecosystem
        if run_auto_assignments:
            assignment_results = self._run_auto_assignments(ecosystem)
            results["assignments_created"] = assignment_results["created"]
            results["errors"].extend(assignment_results["errors"])

            # Package-driven baseline assignment. The legacy _run_auto_assignments
            # above is effectively a no-op (it reads required_capabilities from
            # JobRelease.manifest_json, which does not carry them), so this is what
            # actually gives a new ecosystem's agents their baseline jobs --
            # universal jobs (a2a/workflow/search/memory/content) to every agent,
            # others per their rules. Idempotent; non-fatal.
            try:
                from modules.services.baseline_job_assignment_service import (
                    BaselineJobAssignmentService,
                )

                base_res = BaselineJobAssignmentService(self.db).ensure_for_ecosystem(
                    ecosystem_id, commit=False
                )
                results["assignments_created"] += base_res.get("assignments_created", 0)
            except Exception as e:
                logger.warning(
                    "Baseline job assignment failed for ecosystem %s: %s",
                    ecosystem_id, e,
                )
                results["errors"].append(f"baseline assignment: {e}")

        self.db.commit()

        logger.info(
            f"Initialized ecosystem {ecosystem.slug}: "
            f"{len(results['jobs_installed'])} jobs installed, "
            f"{results['assignments_created']} assignments created"
        )

        return results

    def _install_baseline_jobs(self, ecosystem: Ecosystem) -> Dict[str, Any]:
        """Install baseline platform jobs into an ecosystem."""
        results = {"installed": [], "skipped": [], "errors": []}

        for job_slug in BASELINE_JOBS:
            try:
                # Find the job template
                template = self.db.query(JobTemplate).filter(
                    JobTemplate.slug == job_slug
                ).first()

                if not template:
                    results["errors"].append(f"Job template '{job_slug}' not found")
                    continue

                # Get latest release
                release = (
                    self.db.query(JobRelease)
                    .filter(JobRelease.template_id == template.id)
                    .order_by(JobRelease.created_at.desc())
                    .first()
                )

                if not release:
                    results["errors"].append(f"No release found for job '{job_slug}'")
                    continue

                # Check if already installed
                existing = self.db.query(JobInstall).filter(
                    JobInstall.ecosystem_id == ecosystem.id,
                    JobInstall.release_id == release.id,
                ).first()

                if existing:
                    results["skipped"].append(job_slug)
                    continue

                # Validate MCP requirements (simplified - full validation in yaml_seeder)
                manifest = release.manifest_json or {}
                mcp_requirements = manifest.get("mcp_requirements", {})

                # Install the job
                install = JobInstall(
                    ecosystem_id=ecosystem.id,
                    release_id=release.id,
                    status="installed",
                    install_config_overrides={},
                )
                self.db.add(install)
                self.db.flush()

                results["installed"].append(job_slug)
                logger.info(f"Installed job '{job_slug}' in ecosystem '{ecosystem.slug}'")

            except Exception as e:
                logger.error(f"Error installing job '{job_slug}': {e}")
                results["errors"].append(f"Error installing '{job_slug}': {str(e)}")

        return results

    def _run_auto_assignments(self, ecosystem: Ecosystem) -> Dict[str, Any]:
        """Run capability-based auto-assignment for agents in this ecosystem."""
        results = {"created": 0, "errors": []}

        # Get all agents in this ecosystem
        agents = self.db.query(Agent).filter(
            Agent.ecosystem_id == ecosystem.id,
            Agent.enabled == True,
        ).all()

        if not agents:
            return results

        # Get all job installs for this ecosystem
        installs = self.db.query(JobInstall).filter(
            JobInstall.ecosystem_id == ecosystem.id,
            JobInstall.status == "installed",
        ).all()

        for install in installs:
            release = self.db.query(JobRelease).filter(
                JobRelease.id == install.release_id
            ).first()

            if not release:
                continue

            template = self.db.query(JobTemplate).filter(
                JobTemplate.id == release.template_id
            ).first()

            manifest = release.manifest_json or {}
            required_capabilities = manifest.get("required_capabilities", [])

            # For baseline jobs, always use auto-capability matching
            # regardless of seed_assignments in manifest
            is_baseline_job = template and template.slug in BASELINE_JOBS

            # Check seed_assignments for auto_capability_match rules
            seed_assignments = manifest.get("seed_assignments", [])
            auto_match_rule = None
            for rule in seed_assignments:
                if rule.get("auto_capability_match") and rule.get("ecosystem_slug") == ecosystem.slug:
                    auto_match_rule = rule
                    break

            # If no specific rule for this ecosystem, check if there's a general auto_match
            if not auto_match_rule:
                for rule in seed_assignments:
                    if rule.get("auto_capability_match") and not rule.get("ecosystem_slug"):
                        auto_match_rule = rule
                        break

            # For baseline jobs, create a default rule if none exists
            if not auto_match_rule and is_baseline_job:
                auto_match_rule = {"auto_capability_match": True, "min_match_ratio": 0.3}

            # If no auto_capability_match rule and not a baseline job, skip
            if not auto_match_rule:
                continue

            min_match_ratio = auto_match_rule.get("min_match_ratio", 0.5)

            for agent in agents:
                try:
                    # Check if assignment already exists
                    existing = self.db.query(AgentJobAssignment).filter(
                        AgentJobAssignment.agent_id == agent.id,
                        AgentJobAssignment.job_install_id == install.id,
                    ).first()

                    if existing:
                        continue

                    # Calculate capability match
                    agent_capabilities = agent.capabilities or []
                    if not agent_capabilities or not required_capabilities:
                        continue

                    matched = self._count_capability_matches(
                        agent_capabilities, required_capabilities
                    )

                    match_ratio = matched / len(required_capabilities) if required_capabilities else 0

                    if match_ratio >= min_match_ratio:
                        assignment = AgentJobAssignment(
                            agent_id=agent.id,
                            job_install_id=install.id,
                        )
                        self.db.add(assignment)
                        results["created"] += 1

                except Exception as e:
                    results["errors"].append(f"Error assigning job to agent {agent.id}: {str(e)}")

        return results

    def _count_capability_matches(
        self,
        agent_capabilities: List[str],
        required_capabilities: List[str]
    ) -> int:
        """Count how many required capabilities the agent has."""
        matched = 0

        for required in required_capabilities:
            for agent_cap in agent_capabilities:
                # Exact match
                if agent_cap == required:
                    matched += 1
                    break
                # Wildcard match (e.g., "content.*" matches "content.create")
                if agent_cap.endswith(".*"):
                    category = agent_cap[:-2]
                    if required.startswith(category + "."):
                        matched += 1
                        break

        return matched


def initialize_new_ecosystem(db: Session, ecosystem_id: int) -> Dict[str, Any]:
    """
    Convenience function to initialize a new ecosystem.

    Call this after creating an ecosystem via the API to ensure
    baseline jobs are installed and agents get proper assignments.
    """
    service = EcosystemInitializationService(db)
    return service.initialize_ecosystem(ecosystem_id)


def backfill_ecosystem_jobs(
    db: Session,
    ecosystem_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Backfill baseline jobs for existing ecosystems.

    Use this to fix ecosystems created before baseline job
    installation was implemented.

    Args:
        db: Database session
        ecosystem_id: Specific ecosystem to backfill, or None for all

    Returns:
        Dict with backfill results for each ecosystem
    """
    service = EcosystemInitializationService(db)

    if ecosystem_id:
        ecosystems = [db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()]
    else:
        # Get all non-platform ecosystems
        ecosystems = db.query(Ecosystem).filter(
            Ecosystem.is_platform == False,
            Ecosystem.is_active == True,
        ).all()

    results = {"ecosystems_processed": 0, "results": []}

    for ecosystem in ecosystems:
        if not ecosystem:
            continue

        result = service.initialize_ecosystem(ecosystem.id)
        results["results"].append(result)
        results["ecosystems_processed"] += 1

    return results
