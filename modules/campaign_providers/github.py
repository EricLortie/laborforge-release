"""
GitHub Campaign Provider

Maps GitHub concepts to the Campaign model:
- GitHub Project (v2) → Campaign
- GitHub Milestone → CampaignPhase

GitHub API: https://docs.github.com/en/graphql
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


class GitHubCampaignProvider(BaseCampaignProvider, GraphQLClientMixin):
    """
    GitHub integration for campaigns.

    GitHub Concepts → Campaign Mapping:
    - GitHub Project (v2) → Campaign
    - GitHub Milestone → CampaignPhase (date-based goals)

    OAuth Flow:
    - Uses existing GitHub App OAuth credentials
    - Credentials resolved via UnifiedCredentialService
    """

    DISPLAY_NAME = "GitHub"
    DESCRIPTION = "GitHub Projects and milestones as campaigns"

    CAPABILITIES = {
        "supports_campaigns": True,  # via Projects v2
        "supports_phases": True,  # via milestones
        "supports_milestones": True,  # primary GitHub feature
        "supports_sprints": True,  # via iteration field
        "supports_roadmaps": False,  # GitHub doesn't have roadmaps
        "supports_agent_assignments": False,  # No direct mapping
        "supports_artifacts": False,  # Could map to releases
        "supports_handoffs": False,  # No direct mapping
        "supports_workflows": False,  # GitHub Actions is separate
        "supports_executions": False,  # No direct mapping
        "supports_sync": True,  # Bidirectional sync supported
    }

    # GitHub project state → CampaignStatus mapping
    STATUS_MAP: Dict[str, CampaignStatus] = {
        "OPEN": CampaignStatus.ACTIVE,
        "CLOSED": CampaignStatus.COMPLETED,
    }

    # GitHub milestone state → PhaseStatus mapping
    PHASE_STATUS_MAP: Dict[str, PhaseStatus] = {
        "OPEN": PhaseStatus.IN_PROGRESS,
        "CLOSED": PhaseStatus.COMPLETED,
    }

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.graphql_endpoint = "https://api.github.com/graphql"
        self.owner = kwargs.get("owner")  # org or user
        self.repo = kwargs.get("repo")
        self._owner_id: Optional[str] = None
        self._repo_id: Optional[str] = None

    def _get_graphql_headers(self) -> Dict[str, str]:
        """GitHub requires specific auth header format."""
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
            "Accept": "application/vnd.github+json",
        }

    @property
    def provider_name(self) -> str:
        return "github"

    def _parse_datetime(self, dt_str: Optional[str]) -> Optional[datetime]:
        """Parse GitHub's datetime format."""
        if not dt_str:
            return None
        return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))

    def _parse_date(self, dt_str: Optional[str]) -> Optional[date]:
        """Parse date from datetime string."""
        dt = self._parse_datetime(dt_str)
        return dt.date() if dt else None

    async def _get_owner_id(self) -> str:
        """Get the GraphQL node ID for the owner (user or org)."""
        if self._owner_id:
            return self._owner_id

        # Try organization first
        query = """
        query($login: String!) {
            organization(login: $login) {
                id
            }
        }
        """
        try:
            data = await self._graphql(query, {"login": self.owner})
            if data.get("organization"):
                self._owner_id = data["organization"]["id"]
                return self._owner_id
        except Exception:
            pass

        # Fall back to user
        query = """
        query($login: String!) {
            user(login: $login) {
                id
            }
        }
        """
        data = await self._graphql(query, {"login": self.owner})
        self._owner_id = data["user"]["id"]
        return self._owner_id

    async def _get_repo_id(self) -> str:
        """Get the GraphQL node ID for the repository."""
        if self._repo_id:
            return self._repo_id

        query = """
        query($owner: String!, $name: String!) {
            repository(owner: $owner, name: $name) {
                id
            }
        }
        """
        data = await self._graphql(query, {"owner": self.owner, "name": self.repo})
        self._repo_id = data["repository"]["id"]
        return self._repo_id

    def _project_to_campaign(self, project: Dict[str, Any]) -> CampaignData:
        """Convert GitHub Project v2 to CampaignData."""
        closed = project.get("closed", False)
        status = CampaignStatus.COMPLETED if closed else CampaignStatus.ACTIVE

        return CampaignData(
            id=project["id"],
            name=project.get("title", ""),
            provider=self.provider_name,
            status=status,
            campaign_type=CampaignType.SPRINT,
            description=project.get("shortDescription"),
            url=project.get("url"),
            external_id=project.get("number"),
            created_at=self._parse_datetime(project.get("createdAt")),
            updated_at=self._parse_datetime(project.get("updatedAt")),
        )

    def _milestone_to_phase(
        self, milestone: Dict[str, Any], campaign_id: str, sequence: int
    ) -> PhaseData:
        """Convert GitHub Milestone to PhaseData."""
        state = milestone.get("state", "OPEN")
        status = self.PHASE_STATUS_MAP.get(state, PhaseStatus.PENDING)

        return PhaseData(
            id=milestone["id"],
            campaign_id=campaign_id,
            name=milestone.get("title", ""),
            provider=self.provider_name,
            sequence_order=sequence,
            status=status,
            description=milestone.get("description"),
            planned_end_date=self._parse_date(milestone.get("dueOn")),
            actual_end_date=self._parse_date(milestone.get("closedAt")),
            gate_type=GateType.MANUAL,
            external_id=str(milestone.get("number")),
            created_at=self._parse_datetime(milestone.get("createdAt")),
            updated_at=self._parse_datetime(milestone.get("updatedAt")),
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
        """List GitHub Projects v2."""
        # Try organization projects first, then user projects
        query = """
        query($owner: String!, $first: Int!, $after: String) {
            organization(login: $owner) {
                projectsV2(first: $first, after: $after) {
                    nodes {
                        id
                        title
                        shortDescription
                        url
                        number
                        closed
                        createdAt
                        updatedAt
                    }
                    pageInfo {
                        hasNextPage
                        endCursor
                    }
                }
            }
        }
        """

        try:
            data = await self._graphql(query, {
                "owner": self.owner,
                "first": limit,
            })
            projects = data.get("organization", {}).get("projectsV2", {}).get("nodes", [])
        except Exception:
            # Fall back to user projects
            query = query.replace("organization", "user")
            data = await self._graphql(query, {
                "owner": self.owner,
                "first": limit,
            })
            projects = data.get("user", {}).get("projectsV2", {}).get("nodes", [])

        campaigns = [self._project_to_campaign(p) for p in projects]

        # Apply filters
        if status_filter:
            campaigns = [c for c in campaigns if c.status == status_filter]

        return campaigns

    async def get_campaign(self, campaign_id: str) -> Optional[CampaignData]:
        """Get a specific GitHub Project v2."""
        query = """
        query($id: ID!) {
            node(id: $id) {
                ... on ProjectV2 {
                    id
                    title
                    shortDescription
                    url
                    number
                    closed
                    createdAt
                    updatedAt
                }
            }
        }
        """

        data = await self._graphql(query, {"id": campaign_id})
        project = data.get("node")

        if not project or not project.get("id"):
            return None

        return self._project_to_campaign(project)

    async def create_campaign(self, request: CreateCampaignRequest) -> CampaignData:
        """Create a new GitHub Project v2."""
        owner_id = await self._get_owner_id()

        mutation = """
        mutation($input: CreateProjectV2Input!) {
            createProjectV2(input: $input) {
                projectV2 {
                    id
                    title
                    shortDescription
                    url
                    number
                    closed
                    createdAt
                    updatedAt
                }
            }
        }
        """

        data = await self._graphql(mutation, {
            "input": {
                "ownerId": owner_id,
                "title": request.name,
            }
        })

        project = data["createProjectV2"]["projectV2"]

        # Update description if provided
        if request.description:
            await self.update_campaign(project["id"], {"description": request.description})
            project["shortDescription"] = request.description

        return self._project_to_campaign(project)

    async def update_campaign(
        self, campaign_id: str, updates: Dict[str, Any]
    ) -> CampaignData:
        """Update a GitHub Project v2."""
        mutation = """
        mutation($input: UpdateProjectV2Input!) {
            updateProjectV2(input: $input) {
                projectV2 {
                    id
                    title
                    shortDescription
                    url
                    number
                    closed
                    createdAt
                    updatedAt
                }
            }
        }
        """

        input_data = {"projectId": campaign_id}

        if "name" in updates:
            input_data["title"] = updates["name"]
        if "description" in updates:
            input_data["shortDescription"] = updates["description"]
        if "status" in updates:
            status = updates["status"]
            if isinstance(status, CampaignStatus):
                status = status.value
            input_data["closed"] = status in ["completed", "cancelled"]

        data = await self._graphql(mutation, {"input": input_data})
        return self._project_to_campaign(data["updateProjectV2"]["projectV2"])

    async def delete_campaign(self, campaign_id: str) -> bool:
        """Delete a GitHub Project v2."""
        mutation = """
        mutation($input: DeleteProjectV2Input!) {
            deleteProjectV2(input: $input) {
                projectV2 {
                    id
                }
            }
        }
        """

        try:
            await self._graphql(mutation, {"input": {"projectId": campaign_id}})
            return True
        except Exception as e:
            logger.error(f"Failed to delete GitHub project {campaign_id}: {e}")
            return False

    # =========================================================================
    # Phase CRUD (Milestones)
    # =========================================================================

    async def list_phases(self, campaign_id: str) -> List[PhaseData]:
        """List GitHub milestones for the repository."""
        query = """
        query($owner: String!, $repo: String!, $first: Int!) {
            repository(owner: $owner, name: $repo) {
                milestones(first: $first, states: [OPEN, CLOSED], orderBy: {field: DUE_DATE, direction: ASC}) {
                    nodes {
                        id
                        title
                        description
                        number
                        dueOn
                        closedAt
                        state
                        createdAt
                        updatedAt
                    }
                }
            }
        }
        """

        data = await self._graphql(query, {
            "owner": self.owner,
            "repo": self.repo,
            "first": 100,
        })

        milestones = data.get("repository", {}).get("milestones", {}).get("nodes", [])

        phases = []
        for i, milestone in enumerate(milestones):
            phases.append(self._milestone_to_phase(milestone, campaign_id, i + 1))

        return phases

    async def get_phase(self, phase_id: str) -> Optional[PhaseData]:
        """Get a specific GitHub milestone."""
        query = """
        query($id: ID!) {
            node(id: $id) {
                ... on Milestone {
                    id
                    title
                    description
                    number
                    dueOn
                    closedAt
                    state
                    createdAt
                    updatedAt
                }
            }
        }
        """

        data = await self._graphql(query, {"id": phase_id})
        milestone = data.get("node")

        if not milestone or not milestone.get("id"):
            return None

        # Note: We don't have campaign_id context here
        return self._milestone_to_phase(milestone, "", 0)

    async def create_phase(self, request: CreatePhaseRequest) -> PhaseData:
        """Create a new GitHub milestone."""
        repo_id = await self._get_repo_id()

        mutation = """
        mutation($input: CreateMilestoneInput!) {
            createMilestone(input: $input) {
                milestone {
                    id
                    title
                    description
                    number
                    dueOn
                    state
                    createdAt
                    updatedAt
                }
            }
        }
        """

        input_data = {
            "repositoryId": repo_id,
            "title": request.name,
        }

        if request.description:
            input_data["description"] = request.description
        if request.planned_end_date:
            input_data["dueOn"] = request.planned_end_date.isoformat()

        data = await self._graphql(mutation, {"input": input_data})
        milestone = data["createMilestone"]["milestone"]

        return self._milestone_to_phase(
            milestone, request.campaign_id, request.sequence_order
        )

    async def update_phase(
        self, phase_id: str, updates: Dict[str, Any]
    ) -> PhaseData:
        """Update a GitHub milestone."""
        mutation = """
        mutation($input: UpdateMilestoneInput!) {
            updateMilestone(input: $input) {
                milestone {
                    id
                    title
                    description
                    number
                    dueOn
                    closedAt
                    state
                    createdAt
                    updatedAt
                }
            }
        }
        """

        input_data = {"milestoneId": phase_id}

        if "name" in updates:
            input_data["title"] = updates["name"]
        if "description" in updates:
            input_data["description"] = updates["description"]
        if "planned_end_date" in updates:
            due_date = updates["planned_end_date"]
            if isinstance(due_date, date):
                due_date = due_date.isoformat()
            input_data["dueOn"] = due_date

        data = await self._graphql(mutation, {"input": input_data})
        return self._milestone_to_phase(
            data["updateMilestone"]["milestone"], "", 0
        )

    async def delete_phase(self, phase_id: str) -> bool:
        """Delete a GitHub milestone."""
        mutation = """
        mutation($input: DeleteMilestoneInput!) {
            deleteMilestone(input: $input) {
                clientMutationId
            }
        }
        """

        try:
            await self._graphql(mutation, {"input": {"milestoneId": phase_id}})
            return True
        except Exception as e:
            logger.error(f"Failed to delete GitHub milestone {phase_id}: {e}")
            return False

    async def transition_phase(
        self, phase_id: str, new_status: PhaseStatus
    ) -> PhaseData:
        """Close or reopen a GitHub milestone."""
        if new_status == PhaseStatus.COMPLETED:
            mutation = """
            mutation($input: CloseMilestoneInput!) {
                closeMilestone(input: $input) {
                    milestone {
                        id
                        title
                        description
                        number
                        dueOn
                        closedAt
                        state
                        createdAt
                        updatedAt
                    }
                }
            }
            """
            data = await self._graphql(mutation, {"input": {"milestoneId": phase_id}})
            milestone = data["closeMilestone"]["milestone"]
        else:
            mutation = """
            mutation($input: ReopenMilestoneInput!) {
                reopenMilestone(input: $input) {
                    milestone {
                        id
                        title
                        description
                        number
                        dueOn
                        closedAt
                        state
                        createdAt
                        updatedAt
                    }
                }
            }
            """
            data = await self._graphql(mutation, {"input": {"milestoneId": phase_id}})
            milestone = data["reopenMilestone"]["milestone"]

        return self._milestone_to_phase(milestone, "", 0)

    # =========================================================================
    # Sync Operations
    # =========================================================================

    async def sync_from_external(self, campaign_id: str) -> CampaignData:
        """Pull latest state from GitHub."""
        return await self.get_campaign(campaign_id)

    async def sync_to_external(self, campaign_id: str) -> CampaignData:
        """Push local changes to GitHub (handled by update methods)."""
        return await self.get_campaign(campaign_id)
