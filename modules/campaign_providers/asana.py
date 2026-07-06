"""
Asana Campaign Provider

Maps Asana concepts to the Campaign model:
- Asana Portfolio → Campaign (collection of projects)
- Asana Project → Campaign (alternative)
- Asana Milestone → CampaignPhase

Asana API: https://developers.asana.com/docs
"""

import logging
from datetime import datetime, date, timezone
from typing import List, Optional, Dict, Any

from modules.campaign_providers.base import (
    BaseCampaignProvider,
    CampaignStatus,
    PhaseStatus,
    CampaignType,
    GateType,
    CampaignData,
    PhaseData,
    CreateCampaignRequest,
    CreatePhaseRequest,
)
from modules.campaign_providers._http_client import AsyncHTTPClientMixin

logger = logging.getLogger(__name__)


class AsanaCampaignProvider(BaseCampaignProvider, AsyncHTTPClientMixin):
    """
    Asana integration for campaigns.

    Asana Concepts → Campaign Mapping:
    - Asana Portfolio → Campaign (collection of related projects)
    - Asana Project → Campaign (alternative for smaller scope)
    - Asana Milestone → CampaignPhase (tasks with is_milestone=true)

    OAuth Flow:
    - Uses Asana OAuth credentials
    - Credentials resolved via UnifiedCredentialService
    """

    DISPLAY_NAME = "Asana"
    DESCRIPTION = "Asana portfolios and timelines as campaigns"

    CAPABILITIES = {
        "supports_campaigns": True,  # via portfolios/projects
        "supports_phases": True,  # via milestones
        "supports_milestones": True,  # Asana milestones
        "supports_sprints": False,  # Asana doesn't have sprints
        "supports_roadmaps": True,  # via timelines
        "supports_agent_assignments": False,  # No direct mapping
        "supports_artifacts": False,  # Could map to attachments
        "supports_handoffs": False,  # No direct mapping
        "supports_workflows": False,  # Asana Rules is separate
        "supports_executions": False,  # No direct mapping
        "supports_sync": True,  # Bidirectional sync supported
    }

    # Asana project status → CampaignStatus mapping
    STATUS_MAP: Dict[str, CampaignStatus] = {
        "on_track": CampaignStatus.ACTIVE,
        "at_risk": CampaignStatus.ACTIVE,
        "off_track": CampaignStatus.ACTIVE,
        "on_hold": CampaignStatus.PAUSED,
        "complete": CampaignStatus.COMPLETED,
    }

    # Asana task/milestone completion → PhaseStatus mapping
    PHASE_STATUS_MAP: Dict[bool, PhaseStatus] = {
        False: PhaseStatus.IN_PROGRESS,
        True: PhaseStatus.COMPLETED,
    }

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.base_url = "https://app.asana.com/api/1.0"
        self.workspace_gid = kwargs.get("workspace_gid")
        self._user_gid: Optional[str] = None

    def _get_auth_headers(self) -> Dict[str, str]:
        """Asana uses Bearer auth."""
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    @property
    def provider_name(self) -> str:
        return "asana"

    def _parse_datetime(self, dt_str: Optional[str]) -> Optional[datetime]:
        """Parse Asana's datetime format."""
        if not dt_str:
            return None
        return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))

    def _parse_date(self, date_str: Optional[str]) -> Optional[date]:
        """Parse Asana's date format."""
        if not date_str:
            return None
        if "T" in date_str:
            return self._parse_datetime(date_str).date()
        return date.fromisoformat(date_str)

    async def _get_user_gid(self) -> str:
        """Get the current user's GID."""
        if self._user_gid:
            return self._user_gid

        response = await self._get("/users/me")
        self._user_gid = response.get("data", {}).get("gid")
        return self._user_gid

    def _portfolio_to_campaign(self, portfolio: Dict[str, Any]) -> CampaignData:
        """Convert Asana Portfolio to CampaignData."""
        return CampaignData(
            id=portfolio["gid"],
            name=portfolio.get("name", ""),
            provider=self.provider_name,
            status=CampaignStatus.ACTIVE,  # Portfolios don't have status
            campaign_type=CampaignType.SPRINT,
            url=portfolio.get("permalink_url"),
            external_id=portfolio["gid"],
            created_at=self._parse_datetime(portfolio.get("created_at")),
            settings={
                "color": portfolio.get("color"),
                "public": portfolio.get("public"),
            },
        )

    def _project_to_campaign(self, project: Dict[str, Any]) -> CampaignData:
        """Convert Asana Project to CampaignData."""
        current_status = project.get("current_status") or {}
        status_color = current_status.get("color", "")
        status = self.STATUS_MAP.get(status_color, CampaignStatus.ACTIVE)

        if project.get("archived"):
            status = CampaignStatus.COMPLETED

        return CampaignData(
            id=project["gid"],
            name=project.get("name", ""),
            provider=self.provider_name,
            status=status,
            campaign_type=CampaignType.SPRINT,
            description=project.get("notes"),
            start_date=self._parse_date(project.get("start_on")),
            target_end_date=self._parse_date(project.get("due_on")),
            url=project.get("permalink_url"),
            external_id=project["gid"],
            created_at=self._parse_datetime(project.get("created_at")),
            updated_at=self._parse_datetime(project.get("modified_at")),
            settings={
                "color": project.get("color"),
                "public": project.get("public"),
                "archived": project.get("archived"),
                "status_text": current_status.get("text"),
            },
        )

    def _milestone_to_phase(
        self, milestone: Dict[str, Any], campaign_id: str, sequence: int
    ) -> PhaseData:
        """Convert Asana Milestone (task) to PhaseData."""
        completed = milestone.get("completed", False)
        status = self.PHASE_STATUS_MAP.get(completed, PhaseStatus.PENDING)

        return PhaseData(
            id=milestone["gid"],
            campaign_id=campaign_id,
            name=milestone.get("name", ""),
            provider=self.provider_name,
            sequence_order=sequence,
            status=status,
            description=milestone.get("notes"),
            planned_end_date=self._parse_date(milestone.get("due_on")),
            actual_end_date=self._parse_datetime(milestone.get("completed_at"))
            .date() if milestone.get("completed_at") else None,
            gate_type=GateType.MANUAL,
            external_id=milestone["gid"],
            created_at=self._parse_datetime(milestone.get("created_at")),
            updated_at=self._parse_datetime(milestone.get("modified_at")),
        )

    # =========================================================================
    # Campaign CRUD (Portfolios/Projects)
    # =========================================================================

    async def list_campaigns(
        self,
        status_filter: Optional[CampaignStatus] = None,
        type_filter: Optional[CampaignType] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[CampaignData]:
        """List Asana Portfolios."""
        user_gid = await self._get_user_gid()

        portfolios = await self._paginate_cursor(
            "/portfolios",
            params={
                "workspace": self.workspace_gid,
                "owner": user_gid,
                "opt_fields": "name,color,permalink_url,created_at,public",
            },
            data_key="data",
            cursor_key="next_page",
            cursor_param="offset",
            limit=limit,
        )

        return [self._portfolio_to_campaign(p) for p in portfolios]

    async def get_campaign(self, campaign_id: str) -> Optional[CampaignData]:
        """Get a specific Asana Portfolio."""
        try:
            response = await self._get(
                f"/portfolios/{campaign_id}",
                params={
                    "opt_fields": "name,color,permalink_url,created_at,public",
                },
            )
            return self._portfolio_to_campaign(response.get("data", {}))
        except Exception as e:
            logger.error(f"Failed to get Asana portfolio {campaign_id}: {e}")
            return None

    async def create_campaign(self, request: CreateCampaignRequest) -> CampaignData:
        """Create a new Asana Portfolio."""
        portfolio_data = {
            "data": {
                "name": request.name,
                "workspace": self.workspace_gid,
            }
        }

        if request.settings and request.settings.get("color"):
            portfolio_data["data"]["color"] = request.settings["color"]

        response = await self._post("/portfolios", json=portfolio_data)
        return self._portfolio_to_campaign(response.get("data", {}))

    async def update_campaign(
        self, campaign_id: str, updates: Dict[str, Any]
    ) -> CampaignData:
        """Update an Asana Portfolio."""
        update_data = {"data": {}}

        if "name" in updates:
            update_data["data"]["name"] = updates["name"]
        if "settings" in updates and "color" in updates["settings"]:
            update_data["data"]["color"] = updates["settings"]["color"]

        await self._put(f"/portfolios/{campaign_id}", json=update_data)
        return await self.get_campaign(campaign_id)

    async def delete_campaign(self, campaign_id: str) -> bool:
        """Delete an Asana Portfolio."""
        try:
            await self._delete(f"/portfolios/{campaign_id}")
            return True
        except Exception as e:
            logger.error(f"Failed to delete Asana portfolio {campaign_id}: {e}")
            return False

    # =========================================================================
    # Phase CRUD (Milestones)
    # =========================================================================

    async def list_phases(self, campaign_id: str) -> List[PhaseData]:
        """
        List milestones within a portfolio's projects.

        1. Get portfolio items (projects)
        2. For each project, get milestones
        """
        # Get projects in portfolio
        try:
            response = await self._get(
                f"/portfolios/{campaign_id}/items",
                params={
                    "opt_fields": "gid,name",
                },
            )
            projects = response.get("data", [])
        except Exception:
            # If not a portfolio, treat campaign_id as a project
            projects = [{"gid": campaign_id}]

        all_milestones = []
        sequence = 1

        for project in projects:
            project_gid = project["gid"]

            # Get milestones for this project
            milestones = await self._paginate_cursor(
                f"/projects/{project_gid}/tasks",
                params={
                    "opt_fields": "name,notes,due_on,completed,completed_at,created_at,modified_at,is_milestone",
                    "is_milestone": "true",
                },
                data_key="data",
                cursor_key="next_page",
                cursor_param="offset",
            )

            for milestone in milestones:
                if milestone.get("is_milestone"):
                    all_milestones.append(
                        self._milestone_to_phase(milestone, campaign_id, sequence)
                    )
                    sequence += 1

        return all_milestones

    async def get_phase(self, phase_id: str) -> Optional[PhaseData]:
        """Get a specific Asana Milestone."""
        try:
            response = await self._get(
                f"/tasks/{phase_id}",
                params={
                    "opt_fields": "name,notes,due_on,completed,completed_at,created_at,modified_at,is_milestone",
                },
            )
            task = response.get("data", {})

            if not task.get("is_milestone"):
                logger.warning(f"Task {phase_id} is not a milestone")

            return self._milestone_to_phase(task, "", 0)
        except Exception as e:
            logger.error(f"Failed to get Asana milestone {phase_id}: {e}")
            return None

    async def create_phase(self, request: CreatePhaseRequest) -> PhaseData:
        """Create a new Asana Milestone."""
        # Get a project to add the milestone to
        # For portfolios, use the first project in the portfolio
        try:
            response = await self._get(
                f"/portfolios/{request.campaign_id}/items",
                params={"opt_fields": "gid", "limit": 1},
            )
            projects = response.get("data", [])
            if projects:
                project_gid = projects[0]["gid"]
            else:
                raise Exception("No projects in portfolio")
        except Exception:
            # Treat campaign_id as a project directly
            project_gid = request.campaign_id

        task_data = {
            "data": {
                "name": request.name,
                "is_milestone": True,
                "projects": [project_gid],
            }
        }

        if request.description:
            task_data["data"]["notes"] = request.description
        if request.planned_end_date:
            task_data["data"]["due_on"] = request.planned_end_date.isoformat()

        response = await self._post("/tasks", json=task_data)
        return self._milestone_to_phase(
            response.get("data", {}), request.campaign_id, request.sequence_order
        )

    async def update_phase(
        self, phase_id: str, updates: Dict[str, Any]
    ) -> PhaseData:
        """Update an Asana Milestone."""
        update_data = {"data": {}}

        if "name" in updates:
            update_data["data"]["name"] = updates["name"]
        if "description" in updates:
            update_data["data"]["notes"] = updates["description"]
        if "planned_end_date" in updates:
            due = updates["planned_end_date"]
            update_data["data"]["due_on"] = due.isoformat() if isinstance(due, date) else due

        await self._put(f"/tasks/{phase_id}", json=update_data)
        return await self.get_phase(phase_id)

    async def delete_phase(self, phase_id: str) -> bool:
        """Delete an Asana Milestone."""
        try:
            await self._delete(f"/tasks/{phase_id}")
            return True
        except Exception as e:
            logger.error(f"Failed to delete Asana milestone {phase_id}: {e}")
            return False

    async def transition_phase(
        self, phase_id: str, new_status: PhaseStatus
    ) -> PhaseData:
        """Complete or reopen an Asana Milestone."""
        completed = new_status == PhaseStatus.COMPLETED

        await self._put(
            f"/tasks/{phase_id}",
            json={"data": {"completed": completed}},
        )

        return await self.get_phase(phase_id)

    # =========================================================================
    # Sync Operations
    # =========================================================================

    async def sync_from_external(self, campaign_id: str) -> CampaignData:
        """Pull latest state from Asana."""
        return await self.get_campaign(campaign_id)

    async def sync_to_external(self, campaign_id: str) -> CampaignData:
        """Push local changes to Asana (handled by update methods)."""
        return await self.get_campaign(campaign_id)
