"""
Jobs MCP Server

Provides MCP tools for AI agents to manage jobs, search external registries,
import job packages, and manage job assignments.
"""

import logging
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class JobsServer(BaseMCPServer):
    """
    MCP Server for job management operations.

    Provides tools for:
    - Listing and searching installed jobs
    - Browsing external job registries
    - Previewing jobs before import
    - Importing jobs from external registries
    - Managing job assignments to agents
    - Syncing imported jobs with source
    """

    SERVER_NAME = "jobs"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Job management and external registry operations"

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """Initialize the jobs server."""
        super().__init__(config)
        logger.info(f"JobsServer initialized: {self.SERVER_NAME} v{self.SERVER_VERSION}")

    def _get_service(self, ecosystem_id: int):
        """Get ExternalJobService instance."""
        from modules.database import SessionLocal
        from modules.services.external_job_service import ExternalJobService

        db = SessionLocal()
        return ExternalJobService(db, ecosystem_id), db

    # ========== Local Job Management ==========

    @mcp_tool(
        title="List Jobs",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def list_jobs(
        self,
        ecosystem_id: int = 1,
        category: Optional[str] = None,
        include_system: bool = True,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """
        List jobs available in the ecosystem.

        Returns jobs installed in the ecosystem along with system-level jobs.

        Args:
            ecosystem_id: Ecosystem to list jobs for
            category: Optional category filter (e.g., "operations", "social", "creation")
            include_system: Whether to include system-level jobs
            limit: Maximum number of results

        Returns:
            List of job templates with metadata
        """
        db = self._get_db_session()
        try:
            from modules.models import JobTemplate, JobInstall, JobRelease

            # Build query
            query = (
                db.query(JobTemplate)
                .order_by(JobTemplate.category, JobTemplate.display_name)
            )

            if category:
                query = query.filter(JobTemplate.category == category)

            if not include_system:
                query = query.filter(JobTemplate.visibility != "system")

            templates = query.limit(limit).all()

            jobs = []
            for t in templates:
                # Count installs and assignments
                install_count = (
                    db.query(JobInstall)
                    .join(JobRelease, JobInstall.release_id == JobRelease.id)
                    .filter(JobRelease.template_id == t.id)
                    .count()
                )

                jobs.append({
                    "id": t.id,
                    "slug": t.slug,
                    "display_name": t.display_name,
                    "description": t.description[:200] if t.description else None,
                    "category": t.category,
                    "visibility": t.visibility,
                    "assignability": t.assignability,
                    "is_published": t.is_published,
                    "install_count": install_count,
                    "has_tools": bool(t.tool_policy and t.tool_policy.get("always_include")),
                    "tool_count": len(t.tool_policy.get("always_include", [])) if t.tool_policy else 0,
                })

            return {
                "success": True,
                "jobs": jobs,
                "count": len(jobs),
                "category_filter": category,
            }

        except Exception as e:
            logger.error(f"Error listing jobs: {e}")
            return {
                "success": False,
                "error": str(e),
                "jobs": [],
            }
        finally:
            db.close()

    @mcp_tool(
        title="Get Job Details",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def get_job_details(
        self,
        job_slug: str,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """
        Get detailed information about a specific job.

        Returns full job configuration including MCP requirements,
        tool policy, workflow policy, and installation status.

        Args:
            job_slug: Job slug to get details for
            ecosystem_id: Ecosystem context for installation status

        Returns:
            Complete job details
        """
        db = self._get_db_session()
        try:
            from modules.models import JobTemplate, JobInstall, JobRelease, AgentJobAssignment

            template = (
                db.query(JobTemplate)
                .filter(JobTemplate.slug == job_slug)
                .first()
            )

            if not template:
                return {
                    "success": False,
                    "error": f"Job '{job_slug}' not found",
                }

            # Get latest release
            latest_release = (
                db.query(JobRelease)
                .filter(JobRelease.template_id == template.id)
                .order_by(JobRelease.created_at.desc())
                .first()
            )

            # Check if installed in this ecosystem
            install = None
            if latest_release:
                install = (
                    db.query(JobInstall)
                    .filter(
                        JobInstall.release_id == latest_release.id,
                        JobInstall.ecosystem_id == ecosystem_id,
                    )
                    .first()
                )

            # Count assignments
            assignment_count = 0
            if install:
                assignment_count = (
                    db.query(AgentJobAssignment)
                    .filter(AgentJobAssignment.job_install_id == install.id)
                    .count()
                )

            # Extract MCP requirements
            mcp_requirements = template.mcp_requirements or {}
            required_servers = []
            for req in mcp_requirements.get("requirements", []):
                if req.get("selectorType") == "mcp_definition":
                    required_servers.append({
                        "name": req.get("definitionName"),
                        "required": req.get("required", True),
                        "permission_level": req.get("permissionLevel", "read"),
                    })

            return {
                "success": True,
                "job": {
                    "id": template.id,
                    "slug": template.slug,
                    "display_name": template.display_name,
                    "description": template.description,
                    "category": template.category,
                    "visibility": template.visibility,
                    "assignability": template.assignability,
                    "is_published": template.is_published,
                    "mcp_requirements": {
                        "servers": required_servers,
                        "raw": mcp_requirements,
                    },
                    "tool_policy": template.tool_policy or {},
                    "workflow_policy": template.workflow_policy or {},
                    "installation": {
                        "is_installed": install is not None,
                        "install_id": install.id if install else None,
                        "status": install.status if install else None,
                        "assignment_count": assignment_count,
                    },
                    "latest_version": latest_release.version if latest_release else None,
                    "created_at": template.created_at.isoformat() if template.created_at else None,
                    "updated_at": template.updated_at.isoformat() if template.updated_at else None,
                },
            }

        except Exception as e:
            logger.error(f"Error getting job details: {e}")
            return {
                "success": False,
                "error": str(e),
            }
        finally:
            db.close()

    @mcp_tool(
        title="List Job Categories",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def list_job_categories(
        self,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """
        List all job categories with counts.

        Returns available categories and how many jobs are in each.

        Args:
            ecosystem_id: Ecosystem context

        Returns:
            List of categories with job counts
        """
        db = self._get_db_session()
        try:
            from modules.models import JobTemplate
            from sqlalchemy import func

            results = (
                db.query(JobTemplate.category, func.count(JobTemplate.id))
                .group_by(JobTemplate.category)
                .order_by(func.count(JobTemplate.id).desc())
                .all()
            )

            categories = [
                {"category": cat or "uncategorized", "count": count}
                for cat, count in results
            ]

            return {
                "success": True,
                "categories": categories,
                "total": sum(c["count"] for c in categories),
            }

        except Exception as e:
            logger.error(f"Error listing job categories: {e}")
            return {
                "success": False,
                "error": str(e),
                "categories": [],
            }
        finally:
            db.close()

    # ========== Agent Assignment Management ==========

    @mcp_tool(
        title="Get Agent Jobs",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def get_agent_jobs(
        self,
        agent_slug: str,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """
        Get jobs assigned to a specific agent.

        Returns all job assignments for the agent with stack order.

        Args:
            agent_slug: Agent slug to get jobs for
            ecosystem_id: Ecosystem the agent belongs to

        Returns:
            List of assigned jobs with details
        """
        db = self._get_db_session()
        try:
            from modules.models import (
                Agent, AgentJobAssignment, JobInstall, JobRelease, JobTemplate
            )

            agent = (
                db.query(Agent)
                .filter(Agent.slug == agent_slug, Agent.ecosystem_id == ecosystem_id)
                .first()
            )

            if not agent:
                return {
                    "success": False,
                    "error": f"Agent '{agent_slug}' not found in ecosystem {ecosystem_id}",
                }

            assignments = (
                db.query(AgentJobAssignment, JobInstall, JobRelease, JobTemplate)
                .join(JobInstall, AgentJobAssignment.job_install_id == JobInstall.id)
                .join(JobRelease, JobInstall.release_id == JobRelease.id)
                .join(JobTemplate, JobRelease.template_id == JobTemplate.id)
                .filter(AgentJobAssignment.agent_id == agent.id)
                .order_by(AgentJobAssignment.stack_order)
                .all()
            )

            jobs = []
            for assignment, install, release, template in assignments:
                jobs.append({
                    "assignment_id": assignment.id,
                    "stack_order": assignment.stack_order,
                    "job": {
                        "slug": template.slug,
                        "display_name": template.display_name,
                        "category": template.category,
                        "version": release.version,
                    },
                    "install_status": install.status,
                })

            return {
                "success": True,
                "agent_slug": agent_slug,
                "agent_id": agent.id,
                "jobs": jobs,
                "count": len(jobs),
            }

        except Exception as e:
            logger.error(f"Error getting agent jobs: {e}")
            return {
                "success": False,
                "error": str(e),
                "jobs": [],
            }
        finally:
            db.close()

    @mcp_tool(
        title="Get Job Assignments",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def get_job_assignments(
        self,
        job_slug: str,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """
        Get all agent assignments for a job.

        Returns which agents have this job assigned.

        Args:
            job_slug: Job slug to get assignments for
            ecosystem_id: Ecosystem to check assignments in

        Returns:
            List of agents with this job assigned
        """
        db = self._get_db_session()
        try:
            from modules.models import (
                Agent, AgentJobAssignment, JobInstall, JobRelease, JobTemplate
            )

            template = (
                db.query(JobTemplate)
                .filter(JobTemplate.slug == job_slug)
                .first()
            )

            if not template:
                return {
                    "success": False,
                    "error": f"Job '{job_slug}' not found",
                }

            assignments = (
                db.query(AgentJobAssignment, Agent)
                .join(Agent, AgentJobAssignment.agent_id == Agent.id)
                .join(JobInstall, AgentJobAssignment.job_install_id == JobInstall.id)
                .join(JobRelease, JobInstall.release_id == JobRelease.id)
                .filter(
                    JobRelease.template_id == template.id,
                    JobInstall.ecosystem_id == ecosystem_id,
                )
                .all()
            )

            agents = []
            for assignment, agent in assignments:
                agents.append({
                    "agent_slug": agent.slug,
                    "agent_name": agent.name,
                    "stack_order": assignment.stack_order,
                    "assignment_id": assignment.id,
                })

            return {
                "success": True,
                "job_slug": job_slug,
                "job_display_name": template.display_name,
                "assignments": agents,
                "count": len(agents),
            }

        except Exception as e:
            logger.error(f"Error getting job assignments: {e}")
            return {
                "success": False,
                "error": str(e),
                "assignments": [],
            }
        finally:
            db.close()

    @mcp_tool(
        title="Search Agents by Job",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def search_agents_by_job(
        self,
        query: str,
        ecosystem_id: int = 1,
        include_capabilities: bool = True,
        limit: int = 20,
    ) -> Dict[str, Any]:
        """
        Search for agents by job name, description, or capabilities.

        Use when you need to find "who does X type of work" without knowing
        the exact job slug. Searches job names, descriptions, and capabilities.

        Args:
            query: Search keywords (e.g., "content", "security", "writing")
            ecosystem_id: Ecosystem to search within
            include_capabilities: Also search job capability definitions
            limit: Maximum agents to return

        Returns:
            Agents with matching jobs, grouped by job

        Example:
            Find content creators: search_agents_by_job("content creation")
            Find security-related: search_agents_by_job("security audit")
        """
        db = self._get_db_session()
        try:
            from modules.models import (
                Agent, AgentJobAssignment, JobInstall, JobRelease, JobTemplate
            )
            from sqlalchemy import or_, func

            query_lower = query.lower()

            # Find matching job templates
            job_query = db.query(JobTemplate).filter(
                or_(
                    func.lower(JobTemplate.slug).contains(query_lower),
                    func.lower(JobTemplate.display_name).contains(query_lower),
                    func.lower(JobTemplate.description).contains(query_lower),
                )
            )

            matching_jobs = job_query.all()

            # Also search by category if enabled
            if include_capabilities:
                # Jobs with matching category
                cat_jobs = db.query(JobTemplate).filter(
                    func.lower(JobTemplate.category).contains(query_lower)
                ).all()
                matching_jobs = list(set(matching_jobs + cat_jobs))

            results = []
            seen_agents = set()

            for template in matching_jobs:
                # Get assignments for this job in the ecosystem
                assignments = (
                    db.query(AgentJobAssignment, Agent)
                    .join(Agent, AgentJobAssignment.agent_id == Agent.id)
                    .join(JobInstall, AgentJobAssignment.job_install_id == JobInstall.id)
                    .join(JobRelease, JobInstall.release_id == JobRelease.id)
                    .filter(
                        JobRelease.template_id == template.id,
                        JobInstall.ecosystem_id == ecosystem_id,
                        Agent.enabled == True,
                    )
                    .all()
                )

                for assignment, agent in assignments:
                    if agent.id in seen_agents:
                        continue
                    seen_agents.add(agent.id)

                    results.append({
                        "agent_id": agent.id,
                        "agent_slug": agent.slug,
                        "agent_name": agent.name,
                        "agent_capabilities": agent.capabilities or [],
                        "job_slug": template.slug,
                        "job_display_name": template.display_name,
                        "job_description": template.description,
                        "stack_order": assignment.stack_order,
                    })

            return {
                "success": True,
                "query": query,
                "results": results[:limit],
                "count": len(results),
                "jobs_matched": len(matching_jobs),
            }

        except Exception as e:
            logger.error(f"Error searching agents by job: {e}")
            return {
                "success": False,
                "error": str(e),
                "results": [],
            }
        finally:
            db.close()

    @mcp_tool(
        title="Find Agents with Capability",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def find_agents_with_capability(
        self,
        capability: str,
        ecosystem_id: int = 1,
        include_job_granted: bool = True,
        limit: int = 20,
    ) -> Dict[str, Any]:
        """
        Find agents that have a specific capability.

        Searches both native agent capabilities and job-granted capabilities.

        Args:
            capability: Capability keyword (e.g., "write_content", "code_review")
            ecosystem_id: Ecosystem to search within
            include_job_granted: Include capabilities granted by assigned jobs
            limit: Maximum agents to return

        Returns:
            Agents with the capability and how they acquired it

        Example:
            Find who can write: find_agents_with_capability("content_creation")
            Find coders: find_agents_with_capability("code")
        """
        db = self._get_db_session()
        try:
            from modules.models import (
                Agent, AgentJobAssignment, JobInstall, JobRelease, JobTemplate
            )
            from sqlalchemy import func

            cap_lower = capability.lower()
            results = []
            seen_agents = set()

            # Search native agent capabilities
            agents = db.query(Agent).filter(
                Agent.ecosystem_id == ecosystem_id,
                Agent.enabled == True,
            ).all()

            for agent in agents:
                caps = agent.capabilities or []
                matching_caps = [c for c in caps if cap_lower in c.lower()]
                if matching_caps:
                    seen_agents.add(agent.id)
                    results.append({
                        "agent_id": agent.id,
                        "agent_slug": agent.slug,
                        "agent_name": agent.name,
                        "capability_source": "native",
                        "matching_capabilities": matching_caps,
                        "all_capabilities": caps,
                    })

            # Search job-implied capabilities (by job name, description, category)
            if include_job_granted:
                job_assignments = (
                    db.query(AgentJobAssignment, Agent, JobTemplate)
                    .join(Agent, AgentJobAssignment.agent_id == Agent.id)
                    .join(JobInstall, AgentJobAssignment.job_install_id == JobInstall.id)
                    .join(JobRelease, JobInstall.release_id == JobRelease.id)
                    .join(JobTemplate, JobRelease.template_id == JobTemplate.id)
                    .filter(
                        JobInstall.ecosystem_id == ecosystem_id,
                        Agent.enabled == True,
                    )
                    .all()
                )

                for assignment, agent, template in job_assignments:
                    if agent.id in seen_agents:
                        continue

                    # Match by job slug, name, description, or category
                    job_text = f"{template.slug} {template.display_name} {template.description or ''} {template.category or ''}".lower()
                    if cap_lower in job_text:
                        seen_agents.add(agent.id)
                        results.append({
                            "agent_id": agent.id,
                            "agent_slug": agent.slug,
                            "agent_name": agent.name,
                            "capability_source": "job",
                            "job_slug": template.slug,
                            "job_display_name": template.display_name,
                            "job_category": template.category,
                        })

            return {
                "success": True,
                "capability": capability,
                "results": results[:limit],
                "count": len(results),
            }

        except Exception as e:
            logger.error(f"Error finding agents with capability: {e}")
            return {
                "success": False,
                "error": str(e),
                "results": [],
            }
        finally:
            db.close()

    # ========== External Registry Operations ==========

    @mcp_tool(
        title="List Job Registries",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def list_job_registries(
        self,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """
        List available external job registries.

        Returns all registries accessible to the ecosystem including
        system registries and ecosystem-specific registries.

        Args:
            ecosystem_id: Ecosystem ID to list registries for

        Returns:
            List of registry information
        """
        try:
            service, db = self._get_service(ecosystem_id)
            try:
                registries = service.list_registries()
                return {
                    "success": True,
                    "registries": registries,
                    "count": len(registries),
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error listing job registries: {e}")
            return {
                "success": False,
                "error": str(e),
                "registries": [],
            }

    @mcp_tool(
        title="Search External Jobs",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def search_external_jobs(
        self,
        registry: str,
        query: str,
        category: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """
        Search for jobs in an external registry.

        Searches the specified registry for jobs matching the query.
        Results include job metadata without full content.

        Args:
            registry: Registry slug (e.g., "clawhub-jobs")
            query: Search query string
            category: Optional category filter
            limit: Maximum results to return (default 20, max 100)
            ecosystem_id: Ecosystem ID for access control

        Returns:
            Search results with job metadata
        """
        try:
            service, db = self._get_service(ecosystem_id)
            try:
                result = await service.search_registry(
                    registry_slug=registry,
                    query=query,
                    category=category,
                    limit=min(limit, 100),
                )

                return {
                    "success": True,
                    "query": result.query,
                    "registry": result.registry_slug,
                    "total_count": result.total_count,
                    "jobs": [
                        {
                            "slug": j.slug,
                            "display_name": j.display_name,
                            "description": j.description,
                            "category": j.category,
                            "author": j.author,
                            "version": j.version,
                            "tags": j.tags,
                            "verified": j.verified,
                            "tool_count": j.tool_count,
                            "mcp_server_count": j.mcp_server_count,
                        }
                        for j in result.jobs
                    ],
                    "has_more": result.has_more,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error searching external jobs: {e}")
            return {
                "success": False,
                "error": str(e),
                "jobs": [],
            }

    @mcp_tool(
        title="Preview External Job",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def preview_external_job(
        self,
        registry: str,
        job_slug: str,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """
        Preview a job from an external registry before importing.

        Returns full job details including MCP requirements analysis
        and compatibility check with the target ecosystem.

        Args:
            registry: Registry slug
            job_slug: Job identifier in the registry
            ecosystem_id: Target ecosystem for compatibility check

        Returns:
            Job preview with compatibility analysis
        """
        try:
            service, db = self._get_service(ecosystem_id)
            try:
                preview = await service.preview_job(registry, job_slug)

                if not preview:
                    return {
                        "success": False,
                        "error": f"Job '{job_slug}' not found in registry '{registry}'",
                    }

                return {
                    "success": True,
                    "preview": {
                        "slug": preview.job_slug,
                        "display_name": preview.display_name,
                        "description": preview.description,
                        "category": preview.category,
                        "version": preview.version,
                        "can_install": preview.can_install,
                        "required_mcp_servers": preview.required_mcp_servers,
                        "missing_mcp_servers": preview.missing_mcp_servers,
                        "included_tools": preview.included_tools,
                        "excluded_tools": preview.excluded_tools,
                        "scheduled_tasks_count": len(preview.scheduled_tasks),
                        "warnings": preview.warnings,
                    },
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error previewing external job: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool(
        title="Import External Job",
        estimated_duration=DurationEstimate.SLOW,
        progress=True,
    )
    async def import_external_job(
        self,
        registry: str,
        job_slug: str,
        local_slug: Optional[str] = None,
        visibility: str = "system",
        install_in_current_ecosystem: bool = True,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """
        Import a job from an external registry.

        Creates a local job template from the external registry
        and optionally installs it in the current ecosystem.

        Args:
            registry: Registry slug
            job_slug: Job identifier in the registry
            local_slug: Optional custom local slug (defaults to original slug)
            visibility: Job visibility (ecosystem_only, system, public)
            install_in_current_ecosystem: Whether to install in current ecosystem
            ecosystem_id: Ecosystem to install in if install_in_current_ecosystem is True

        Returns:
            Import result with new job template ID
        """
        try:
            service, db = self._get_service(ecosystem_id)
            try:
                install_in = [ecosystem_id] if install_in_current_ecosystem else []

                result = await service.import_job(
                    registry_slug=registry,
                    job_slug=job_slug,
                    visibility=visibility,
                    local_slug=local_slug,
                    install_in_ecosystems=install_in,
                )

                return {
                    "success": result.success,
                    "template_id": result.template_id,
                    "job_slug": result.job_slug,
                    "source_registry": result.registry_slug,
                    "source_slug": result.source_slug,
                    "version": result.source_version,
                    "installs_created": result.installs_created,
                    "installs_blocked": result.installs_blocked,
                    "warnings": result.warnings,
                    "error": result.error,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error importing external job: {e}")
            return {
                "success": False,
                "error": str(e),
            }

    @mcp_tool(
        title="Sync Imported Job",
        estimated_duration=DurationEstimate.SLOW,
        progress=True,
    )
    async def sync_imported_job(
        self,
        job_slug: str,
        ecosystem_id: int = 1,
    ) -> Dict[str, Any]:
        """
        Sync an imported job with its external source.

        Fetches the latest version from the source registry
        and updates the local job template if there are changes.

        Args:
            job_slug: Local job slug to sync
            ecosystem_id: Ecosystem context

        Returns:
            Sync result with update status
        """
        db = self._get_db_session()
        try:
            from modules.models import JobTemplate

            template = (
                db.query(JobTemplate)
                .filter(JobTemplate.slug == job_slug)
                .first()
            )

            if not template:
                return {
                    "success": False,
                    "error": f"Job '{job_slug}' not found",
                }

            service, _ = self._get_service(ecosystem_id)
            result = await service.sync_job(template.id)

            return {
                "success": result.success,
                "template_id": result.template_id,
                "was_updated": result.was_updated,
                "previous_version": result.previous_version,
                "new_version": result.new_version,
                "changed_fields": result.changed_fields,
                "warnings": result.warnings,
                "error": result.error,
            }

        except Exception as e:
            logger.error(f"Error syncing imported job: {e}")
            return {
                "success": False,
                "error": str(e),
            }
        finally:
            db.close()

    # ========== Health Check ==========

    @mcp_tool(
        title="Jobs Health Check",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def jobs_health_check(self) -> Dict[str, Any]:
        """
        Check health of the jobs system.

        Verifies database connectivity and counts key entities.

        Returns:
            Health status with entity counts
        """
        db = self._get_db_session()
        try:
            from modules.models import JobTemplate, JobInstall, AgentJobAssignment

            template_count = db.query(JobTemplate).count()
            install_count = db.query(JobInstall).count()
            assignment_count = db.query(AgentJobAssignment).count()

            return {
                "success": True,
                "status": "healthy",
                "counts": {
                    "templates": template_count,
                    "installs": install_count,
                    "assignments": assignment_count,
                },
            }

        except Exception as e:
            logger.error(f"Jobs health check failed: {e}")
            return {
                "success": False,
                "status": "unhealthy",
                "error": str(e),
            }
        finally:
            db.close()

    # ========== Job Update Tools ==========

    @mcp_tool(
        title="Update Job Template",
        read_only=False,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def update_job_template(
        self,
        job_slug: str,
        display_name: Optional[str] = None,
        description: Optional[str] = None,
        category: Optional[str] = None,
        visibility: Optional[str] = None,
        assignability: Optional[str] = None,
        scheduled_tasks: Optional[List[Dict[str, Any]]] = None,
        tool_policy: Optional[Dict[str, Any]] = None,
        mcp_requirements: Optional[Dict[str, Any]] = None,
        required_capabilities: Optional[List[str]] = None,
        workflow_policy: Optional[Dict[str, Any]] = None,
        create_release: bool = True,
        release_notes: Optional[str] = None,
        user_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Update a job template and optionally create a new release.

        This enables runtime updates to job configurations that were previously
        only possible through seeding. Changes to scheduled_tasks, tool_policy,
        mcp_requirements go into a new release; metadata changes update the template.

        Args:
            job_slug: Job template to update
            display_name: New display name
            description: New description
            category: New category
            visibility: New visibility (ecosystem_only, system, public)
            assignability: New assignability (any_agent, platform_agents_only, etc.)
            scheduled_tasks: New scheduled tasks configuration
            tool_policy: New tool policy (always_include, always_exclude)
            mcp_requirements: New MCP requirements
            required_capabilities: New required capabilities list
            workflow_policy: New workflow policy
            create_release: If True, create a new release with changes
            release_notes: Notes for the new release

        Returns:
            Updated job template info and release details
        """
        db = self._get_db_session()
        try:
            from modules.models import JobTemplate, JobRelease
            from modules.services.auto_versioning import auto_version_entity

            # Find the template
            template = db.query(JobTemplate).filter(
                JobTemplate.slug == job_slug,
            ).first()

            if not template:
                return {
                    "success": False,
                    "error": f"Job template '{job_slug}' not found",
                }

            # Track what changed
            changed_fields = []

            # Update template metadata
            if display_name is not None and display_name != template.display_name:
                template.display_name = display_name
                changed_fields.append("display_name")
            if description is not None and description != template.description:
                template.description = description
                changed_fields.append("description")
            if category is not None and category != template.category:
                template.category = category
                changed_fields.append("category")
            if visibility is not None and visibility != template.visibility:
                template.visibility = visibility
                changed_fields.append("visibility")
            if assignability is not None and assignability != template.assignability:
                template.assignability = assignability
                changed_fields.append("assignability")

            # Handle release-level changes
            manifest_changes = {}
            if scheduled_tasks is not None:
                manifest_changes["scheduled_tasks"] = scheduled_tasks
                changed_fields.append("scheduled_tasks")
            if tool_policy is not None:
                manifest_changes["tool_policy"] = tool_policy
                changed_fields.append("tool_policy")
            if mcp_requirements is not None:
                manifest_changes["mcp_requirements"] = mcp_requirements
                changed_fields.append("mcp_requirements")
            if required_capabilities is not None:
                manifest_changes["required_capabilities"] = required_capabilities
                changed_fields.append("required_capabilities")
            if workflow_policy is not None:
                manifest_changes["workflow_policy"] = workflow_policy
                changed_fields.append("workflow_policy")

            new_release = None
            if manifest_changes and create_release:
                # Get latest release for base manifest
                latest = db.query(JobRelease).filter(
                    JobRelease.template_id == template.id,
                ).order_by(JobRelease.created_at.desc()).first()

                # Build new manifest by merging
                base_manifest = latest.manifest.copy() if latest and latest.manifest else {}
                new_manifest = {**base_manifest, **manifest_changes}

                # Bump version
                new_version = "1.0.0"
                if latest:
                    parts = latest.version.split(".")
                    if len(parts) == 3:
                        parts[2] = str(int(parts[2]) + 1)
                        new_version = ".".join(parts)

                new_release = JobRelease(
                    template_id=template.id,
                    version=new_version,
                    manifest=new_manifest,
                    release_notes=release_notes or f"Updated: {', '.join(changed_fields)}",
                )
                db.add(new_release)

            db.commit()

            # Create entity version for audit trail
            version_number = None
            if changed_fields:
                try:
                    version = await auto_version_entity(
                        db=db,
                        entity_type="job",
                        entity_id=template.id,
                        changed_fields=changed_fields,
                        change_summary=release_notes or f"Updated via MCP: {', '.join(changed_fields)}",
                        user_id=user_id,
                        force=True,
                    )
                    if version:
                        version_number = version.version_number
                except Exception as e:
                    logger.warning(f"Failed to create version: {e}")

            return {
                "success": True,
                "job_slug": job_slug,
                "template_id": template.id,
                "changed_fields": changed_fields,
                "version_number": version_number,
                "new_release": {
                    "id": new_release.id,
                    "version": new_release.version,
                } if new_release else None,
            }

        except Exception as e:
            db.rollback()
            logger.error(f"Failed to update job template: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
            }
        finally:
            db.close()

    @mcp_tool(
        title="Update Job Scheduled Tasks",
        read_only=False,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def update_job_scheduled_tasks(
        self,
        job_slug: str,
        scheduled_tasks: List[Dict[str, Any]],
        merge_mode: str = "replace",
        release_notes: Optional[str] = None,
        user_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Update scheduled tasks for a job template.

        This is a focused tool for updating just the scheduled_tasks portion
        of a job's configuration.

        Args:
            job_slug: Job template to update
            scheduled_tasks: New scheduled tasks configuration
            merge_mode: "replace" (default) or "merge" existing tasks
            release_notes: Notes for the new release

        Returns:
            Updated job info with new release details
        """
        db = self._get_db_session()
        try:
            from modules.models import JobTemplate, JobRelease
            from modules.services.auto_versioning import auto_version_entity

            template = db.query(JobTemplate).filter(
                JobTemplate.slug == job_slug,
            ).first()

            if not template:
                return {
                    "success": False,
                    "error": f"Job template '{job_slug}' not found",
                }

            # Get latest release
            latest = db.query(JobRelease).filter(
                JobRelease.template_id == template.id,
            ).order_by(JobRelease.created_at.desc()).first()

            base_manifest = latest.manifest.copy() if latest and latest.manifest else {}

            # Apply scheduled tasks
            if merge_mode == "merge":
                # Merge by key
                existing_tasks = {t.get("key"): t for t in base_manifest.get("scheduled_tasks", [])}
                for task in scheduled_tasks:
                    key = task.get("key")
                    if key:
                        existing_tasks[key] = task
                base_manifest["scheduled_tasks"] = list(existing_tasks.values())
            else:
                base_manifest["scheduled_tasks"] = scheduled_tasks

            # Bump version
            new_version = "1.0.0"
            if latest:
                parts = latest.version.split(".")
                if len(parts) == 3:
                    parts[2] = str(int(parts[2]) + 1)
                    new_version = ".".join(parts)

            new_release = JobRelease(
                template_id=template.id,
                version=new_version,
                manifest=base_manifest,
                release_notes=release_notes or "Updated scheduled tasks",
            )
            db.add(new_release)
            db.commit()

            # Create version
            version_number = None
            try:
                version = await auto_version_entity(
                    db=db,
                    entity_type="job",
                    entity_id=template.id,
                    changed_fields=["scheduled_tasks"],
                    change_summary=release_notes or "Updated scheduled tasks",
                    user_id=user_id,
                    force=True,
                )
                if version:
                    version_number = version.version_number
            except Exception as e:
                logger.warning(f"Failed to create version: {e}")

            return {
                "success": True,
                "job_slug": job_slug,
                "template_id": template.id,
                "version_number": version_number,
                "new_release": {
                    "id": new_release.id,
                    "version": new_release.version,
                },
                "task_count": len(base_manifest.get("scheduled_tasks", [])),
            }

        except Exception as e:
            db.rollback()
            logger.error(f"Failed to update scheduled tasks: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
            }
        finally:
            db.close()

    @mcp_tool(
        title="Update Job Tool Policy",
        read_only=False,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def update_job_tool_policy(
        self,
        job_slug: str,
        always_include: Optional[List[str]] = None,
        always_exclude: Optional[List[str]] = None,
        fallback_to_all: Optional[bool] = None,
        release_notes: Optional[str] = None,
        user_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Update tool policy for a job template.

        Args:
            job_slug: Job template to update
            always_include: Tools that should always be available
            always_exclude: Tools that should never be available
            fallback_to_all: Whether to include all tools if policy is empty
            release_notes: Notes for the new release

        Returns:
            Updated job info
        """
        db = self._get_db_session()
        try:
            from modules.models import JobTemplate, JobRelease
            from modules.services.auto_versioning import auto_version_entity

            template = db.query(JobTemplate).filter(
                JobTemplate.slug == job_slug,
            ).first()

            if not template:
                return {
                    "success": False,
                    "error": f"Job template '{job_slug}' not found",
                }

            latest = db.query(JobRelease).filter(
                JobRelease.template_id == template.id,
            ).order_by(JobRelease.created_at.desc()).first()

            base_manifest = latest.manifest.copy() if latest and latest.manifest else {}
            tool_policy = base_manifest.get("tool_policy", {})

            # Update policy
            if always_include is not None:
                tool_policy["always_include"] = always_include
            if always_exclude is not None:
                tool_policy["always_exclude"] = always_exclude
            if fallback_to_all is not None:
                tool_policy["fallback_to_all"] = fallback_to_all

            base_manifest["tool_policy"] = tool_policy

            # Bump version
            new_version = "1.0.0"
            if latest:
                parts = latest.version.split(".")
                if len(parts) == 3:
                    parts[2] = str(int(parts[2]) + 1)
                    new_version = ".".join(parts)

            new_release = JobRelease(
                template_id=template.id,
                version=new_version,
                manifest=base_manifest,
                release_notes=release_notes or "Updated tool policy",
            )
            db.add(new_release)
            db.commit()

            # Create version
            version_number = None
            try:
                version = await auto_version_entity(
                    db=db,
                    entity_type="job",
                    entity_id=template.id,
                    changed_fields=["tool_policy"],
                    change_summary=release_notes or "Updated tool policy",
                    user_id=user_id,
                    force=True,
                )
                if version:
                    version_number = version.version_number
            except Exception as e:
                logger.warning(f"Failed to create version: {e}")

            return {
                "success": True,
                "job_slug": job_slug,
                "template_id": template.id,
                "version_number": version_number,
                "tool_policy": tool_policy,
                "new_release": {
                    "id": new_release.id,
                    "version": new_release.version,
                },
            }

        except Exception as e:
            db.rollback()
            logger.error(f"Failed to update tool policy: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
            }
        finally:
            db.close()
