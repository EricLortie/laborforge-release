"""
Linear Campaign Provider

Maps Linear concepts to the Campaign model:
- Linear Roadmap → Campaign
- Linear Project → Campaign (alternative)
- Linear Cycle → CampaignPhase (sprint-style)

Linear API: https://developers.linear.app/docs/graphql/working-with-the-graphql-api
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
from modules.campaign_providers._graphql_client import GraphQLClientMixin

logger = logging.getLogger(__name__)


class LinearCampaignProvider(BaseCampaignProvider, GraphQLClientMixin):
    """
    Linear integration for campaigns.

    Linear Concepts → Campaign Mapping:
    - Linear Roadmap → Campaign (collection of projects with timeline)
    - Linear Project → Campaign (alternative container)
    - Linear Cycle → CampaignPhase (sprint/iteration with dates)

    OAuth Flow:
    - Uses existing Linear ProjectProvider OAuth credentials
    - Credentials resolved via UnifiedCredentialService
    """

    DISPLAY_NAME = "Linear"
    DESCRIPTION = "Linear roadmaps and cycles as campaigns"

    CAPABILITIES = {
        "supports_campaigns": True,
        "supports_phases": True,  # via cycles
        "supports_milestones": True,  # Linear milestones
        "supports_sprints": True,  # cycles ARE sprints
        "supports_roadmaps": True,  # Primary Linear feature
        "supports_agent_assignments": False,  # No direct mapping
        "supports_artifacts": False,  # No direct mapping
        "supports_handoffs": False,  # No direct mapping
        "supports_workflows": False,  # No direct mapping
        "supports_executions": False,  # No direct mapping
        "supports_sync": True,  # Bidirectional sync supported
    }

    # Linear roadmap status → CampaignStatus mapping
    STATUS_MAP: Dict[str, CampaignStatus] = {
        "backlog": CampaignStatus.DRAFT,
        "planned": CampaignStatus.SCHEDULED,
        "started": CampaignStatus.ACTIVE,
        "paused": CampaignStatus.PAUSED,
        "completed": CampaignStatus.COMPLETED,
        "canceled": CampaignStatus.CANCELLED,
    }

    # Linear cycle → PhaseStatus mapping (cycles are time-based)
    PHASE_STATUS_MAP: Dict[str, PhaseStatus] = {
        "future": PhaseStatus.PENDING,
        "current": PhaseStatus.IN_PROGRESS,
        "past": PhaseStatus.COMPLETED,
    }

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.graphql_endpoint = "https://api.linear.app/graphql"
        self._team_id: Optional[str] = None

    def _get_graphql_headers(self) -> Dict[str, str]:
        """Linear requires specific auth header format."""
        return {
            "Authorization": self.access_token,
            "Content-Type": "application/json",
        }

    @property
    def provider_name(self) -> str:
        return "linear"

    def _parse_datetime(self, dt_str: Optional[str]) -> Optional[datetime]:
        """Parse Linear's datetime format."""
        if not dt_str:
            return None
        return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))

    def _parse_date(self, date_str: Optional[str]) -> Optional[date]:
        """Parse Linear's date format (YYYY-MM-DD or datetime)."""
        if not date_str:
            return None
        if "T" in date_str:
            return self._parse_datetime(date_str).date()
        return date.fromisoformat(date_str)

    def _get_cycle_status(self, cycle: Dict[str, Any]) -> PhaseStatus:
        """Determine cycle status based on dates."""
        now = datetime.now(timezone.utc).date()

        starts_at = self._parse_date(cycle.get("startsAt"))
        ends_at = self._parse_date(cycle.get("endsAt"))

        if not starts_at:
            return PhaseStatus.PENDING

        if starts_at > now:
            return PhaseStatus.PENDING
        elif ends_at and ends_at < now:
            return PhaseStatus.COMPLETED
        else:
            return PhaseStatus.IN_PROGRESS

    async def _get_team_id(self) -> str:
        """Get the default team ID."""
        if self._team_id:
            return self._team_id

        query = """
        query {
            teams(first: 1) {
                nodes {
                    id
                }
            }
        }
        """
        data = await self._graphql(query)
        teams = data.get("teams", {}).get("nodes", [])
        if teams:
            self._team_id = teams[0]["id"]
            return self._team_id
        raise Exception("No Linear team found")

    def _roadmap_to_campaign(self, roadmap: Dict[str, Any]) -> CampaignData:
        """Convert Linear Roadmap to CampaignData."""
        return CampaignData(
            id=roadmap["id"],
            name=roadmap.get("name", ""),
            provider=self.provider_name,
            status=CampaignStatus.ACTIVE,  # Roadmaps don't have status
            campaign_type=CampaignType.SPRINT,
            description=roadmap.get("description"),
            slug=roadmap.get("slugId"),
            url=f"https://linear.app/roadmap/{roadmap.get('slugId', roadmap['id'])}",
            external_id=roadmap.get("slugId"),
            created_at=self._parse_datetime(roadmap.get("createdAt")),
            updated_at=self._parse_datetime(roadmap.get("updatedAt")),
        )

    def _project_to_campaign(self, project: Dict[str, Any]) -> CampaignData:
        """Convert Linear Project to CampaignData."""
        state = project.get("state", "planned")
        status = self.STATUS_MAP.get(state, CampaignStatus.ACTIVE)

        return CampaignData(
            id=project["id"],
            name=project.get("name", ""),
            provider=self.provider_name,
            status=status,
            campaign_type=CampaignType.SPRINT,
            description=project.get("description"),
            slug=project.get("slugId"),
            start_date=self._parse_date(project.get("startDate")),
            target_end_date=self._parse_date(project.get("targetDate")),
            url=project.get("url"),
            external_id=project.get("slugId"),
            created_at=self._parse_datetime(project.get("createdAt")),
            updated_at=self._parse_datetime(project.get("updatedAt")),
            settings={
                "progress": project.get("progress"),
                "icon": project.get("icon"),
                "color": project.get("color"),
            },
        )

    def _cycle_to_phase(
        self, cycle: Dict[str, Any], campaign_id: str
    ) -> PhaseData:
        """Convert Linear Cycle to PhaseData."""
        status = self._get_cycle_status(cycle)

        return PhaseData(
            id=cycle["id"],
            campaign_id=campaign_id,
            name=cycle.get("name") or f"Cycle {cycle.get('number', '')}",
            provider=self.provider_name,
            sequence_order=cycle.get("number", 0),
            status=status,
            description=cycle.get("description"),
            planned_start_date=self._parse_date(cycle.get("startsAt")),
            planned_end_date=self._parse_date(cycle.get("endsAt")),
            gate_type=GateType.SCHEDULED,
            external_id=str(cycle.get("number")),
            created_at=self._parse_datetime(cycle.get("createdAt")),
            updated_at=self._parse_datetime(cycle.get("updatedAt")),
            gate_config={
                "progress": cycle.get("progress"),
            },
        )

    # =========================================================================
    # Campaign CRUD
    # =========================================================================

    async def list_campaigns(
        self,
        status_filter: Optional[CampaignStatus] = None,
        type_filter: Optional[CampaignType] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[CampaignData]:
        """List Linear projects (roadmaps require enterprise)."""
        query = """
        query($first: Int!, $after: String) {
            projects(first: $first, after: $after) {
                nodes {
                    id
                    name
                    description
                    slugId
                    state
                    icon
                    color
                    progress
                    startDate
                    targetDate
                    url
                    createdAt
                    updatedAt
                }
                pageInfo {
                    hasNextPage
                    endCursor
                }
            }
        }
        """

        projects = await self._graphql_paginate(
            query,
            data_path=["projects"],
            variables={},
            page_size=limit,
        )

        campaigns = [self._project_to_campaign(p) for p in projects]

        # Apply filters
        if status_filter:
            campaigns = [c for c in campaigns if c.status == status_filter]

        return campaigns

    async def get_campaign(self, campaign_id: str) -> Optional[CampaignData]:
        """Get a specific Linear project."""
        query = """
        query($id: String!) {
            project(id: $id) {
                id
                name
                description
                slugId
                state
                icon
                color
                progress
                startDate
                targetDate
                url
                createdAt
                updatedAt
            }
        }
        """

        data = await self._graphql(query, {"id": campaign_id})
        project = data.get("project")

        if not project:
            return None

        return self._project_to_campaign(project)

    async def create_campaign(self, request: CreateCampaignRequest) -> CampaignData:
        """Create a new Linear project."""
        team_id = await self._get_team_id()

        mutation = """
        mutation($input: ProjectCreateInput!) {
            projectCreate(input: $input) {
                success
                project {
                    id
                    name
                    description
                    slugId
                    state
                    icon
                    color
                    progress
                    startDate
                    targetDate
                    url
                    createdAt
                    updatedAt
                }
            }
        }
        """

        input_data = {
            "name": request.name,
            "teamIds": [team_id],
        }

        if request.description:
            input_data["description"] = request.description
        if request.start_date:
            input_data["startDate"] = request.start_date.isoformat()
        if request.target_end_date:
            input_data["targetDate"] = request.target_end_date.isoformat()

        data = await self._graphql(mutation, {"input": input_data})

        if not data.get("projectCreate", {}).get("success"):
            raise Exception("Failed to create Linear project")

        return self._project_to_campaign(data["projectCreate"]["project"])

    async def update_campaign(
        self, campaign_id: str, updates: Dict[str, Any]
    ) -> CampaignData:
        """Update a Linear project."""
        mutation = """
        mutation($id: String!, $input: ProjectUpdateInput!) {
            projectUpdate(id: $id, input: $input) {
                success
                project {
                    id
                    name
                    description
                    slugId
                    state
                    icon
                    color
                    progress
                    startDate
                    targetDate
                    url
                    createdAt
                    updatedAt
                }
            }
        }
        """

        input_data = {}

        if "name" in updates:
            input_data["name"] = updates["name"]
        if "description" in updates:
            input_data["description"] = updates["description"]
        if "start_date" in updates:
            start = updates["start_date"]
            input_data["startDate"] = start.isoformat() if isinstance(start, date) else start
        if "target_end_date" in updates:
            end = updates["target_end_date"]
            input_data["targetDate"] = end.isoformat() if isinstance(end, date) else end
        if "status" in updates:
            status = updates["status"]
            if isinstance(status, CampaignStatus):
                status = status.value
            # Map CampaignStatus to Linear state
            status_to_state = {
                "draft": "backlog",
                "scheduled": "planned",
                "active": "started",
                "paused": "paused",
                "completed": "completed",
                "cancelled": "canceled",
            }
            input_data["state"] = status_to_state.get(status, "started")

        data = await self._graphql(mutation, {"id": campaign_id, "input": input_data})
        return self._project_to_campaign(data["projectUpdate"]["project"])

    async def delete_campaign(self, campaign_id: str) -> bool:
        """Archive a Linear project (Linear doesn't hard delete)."""
        mutation = """
        mutation($id: String!) {
            projectArchive(id: $id) {
                success
            }
        }
        """

        try:
            data = await self._graphql(mutation, {"id": campaign_id})
            return data.get("projectArchive", {}).get("success", False)
        except Exception as e:
            logger.error(f"Failed to archive Linear project {campaign_id}: {e}")
            return False

    # =========================================================================
    # Phase CRUD (Cycles)
    # =========================================================================

    async def list_phases(self, campaign_id: str) -> List[PhaseData]:
        """List Linear cycles for the team."""
        query = """
        query($first: Int!, $after: String) {
            cycles(first: $first, after: $after, orderBy: startsAt) {
                nodes {
                    id
                    name
                    number
                    description
                    startsAt
                    endsAt
                    progress
                    createdAt
                    updatedAt
                }
                pageInfo {
                    hasNextPage
                    endCursor
                }
            }
        }
        """

        cycles = await self._graphql_paginate(
            query,
            data_path=["cycles"],
            variables={},
            page_size=50,
        )

        return [self._cycle_to_phase(c, campaign_id) for c in cycles]

    async def get_phase(self, phase_id: str) -> Optional[PhaseData]:
        """Get a specific Linear cycle."""
        query = """
        query($id: String!) {
            cycle(id: $id) {
                id
                name
                number
                description
                startsAt
                endsAt
                progress
                createdAt
                updatedAt
            }
        }
        """

        data = await self._graphql(query, {"id": phase_id})
        cycle = data.get("cycle")

        if not cycle:
            return None

        return self._cycle_to_phase(cycle, "")

    async def create_phase(self, request: CreatePhaseRequest) -> PhaseData:
        """Create a new Linear cycle."""
        team_id = await self._get_team_id()

        mutation = """
        mutation($input: CycleCreateInput!) {
            cycleCreate(input: $input) {
                success
                cycle {
                    id
                    name
                    number
                    description
                    startsAt
                    endsAt
                    progress
                    createdAt
                    updatedAt
                }
            }
        }
        """

        input_data = {
            "teamId": team_id,
        }

        if request.name:
            input_data["name"] = request.name
        if request.description:
            input_data["description"] = request.description
        if request.planned_start_date:
            input_data["startsAt"] = request.planned_start_date.isoformat()
        if request.planned_end_date:
            input_data["endsAt"] = request.planned_end_date.isoformat()

        data = await self._graphql(mutation, {"input": input_data})

        if not data.get("cycleCreate", {}).get("success"):
            raise Exception("Failed to create Linear cycle")

        return self._cycle_to_phase(data["cycleCreate"]["cycle"], request.campaign_id)

    async def update_phase(
        self, phase_id: str, updates: Dict[str, Any]
    ) -> PhaseData:
        """Update a Linear cycle."""
        mutation = """
        mutation($id: String!, $input: CycleUpdateInput!) {
            cycleUpdate(id: $id, input: $input) {
                success
                cycle {
                    id
                    name
                    number
                    description
                    startsAt
                    endsAt
                    progress
                    createdAt
                    updatedAt
                }
            }
        }
        """

        input_data = {}

        if "name" in updates:
            input_data["name"] = updates["name"]
        if "description" in updates:
            input_data["description"] = updates["description"]
        if "planned_start_date" in updates:
            start = updates["planned_start_date"]
            input_data["startsAt"] = start.isoformat() if isinstance(start, date) else start
        if "planned_end_date" in updates:
            end = updates["planned_end_date"]
            input_data["endsAt"] = end.isoformat() if isinstance(end, date) else end

        data = await self._graphql(mutation, {"id": phase_id, "input": input_data})
        return self._cycle_to_phase(data["cycleUpdate"]["cycle"], "")

    async def delete_phase(self, phase_id: str) -> bool:
        """Archive a Linear cycle."""
        mutation = """
        mutation($id: String!) {
            cycleArchive(id: $id) {
                success
            }
        }
        """

        try:
            data = await self._graphql(mutation, {"id": phase_id})
            return data.get("cycleArchive", {}).get("success", False)
        except Exception as e:
            logger.error(f"Failed to archive Linear cycle {phase_id}: {e}")
            return False

    async def transition_phase(
        self, phase_id: str, new_status: PhaseStatus
    ) -> PhaseData:
        """
        Transition a Linear cycle.

        Note: Linear cycles are time-based, so status is determined by dates.
        This method adjusts dates to match the desired status.
        """
        now = datetime.now(timezone.utc).date()

        updates = {}

        if new_status == PhaseStatus.COMPLETED:
            # Set end date to now (or past)
            updates["planned_end_date"] = now
        elif new_status == PhaseStatus.IN_PROGRESS:
            # Set start date to now, end date to future
            updates["planned_start_date"] = now
        elif new_status == PhaseStatus.PENDING:
            # Set start date to future
            from datetime import timedelta
            updates["planned_start_date"] = now + timedelta(days=1)

        if updates:
            return await self.update_phase(phase_id, updates)

        return await self.get_phase(phase_id)

    # =========================================================================
    # Sync Operations
    # =========================================================================

    async def sync_from_external(self, campaign_id: str) -> CampaignData:
        """Pull latest state from Linear."""
        return await self.get_campaign(campaign_id)

    async def sync_to_external(self, campaign_id: str) -> CampaignData:
        """Push local changes to Linear (handled by update methods)."""
        return await self.get_campaign(campaign_id)
