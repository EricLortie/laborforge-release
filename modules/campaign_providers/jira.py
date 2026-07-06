"""
Jira Campaign Provider

Maps Jira concepts to the Campaign model:
- Jira Epic → Campaign
- Jira Sprint → CampaignPhase
- Jira Version/Release → CampaignPhase (alternative)

Jira API: https://developer.atlassian.com/cloud/jira/platform/rest/v3/intro/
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


class JiraCampaignProvider(BaseCampaignProvider, AsyncHTTPClientMixin):
    """
    Jira integration for campaigns.

    Jira Concepts → Campaign Mapping:
    - Jira Epic → Campaign (collection of issues with shared goal)
    - Jira Sprint → CampaignPhase (time-boxed iteration)
    - Jira Version/Release → CampaignPhase (milestone-based)

    OAuth Flow:
    - Uses existing Jira ProjectProvider OAuth credentials
    - Credentials resolved via UnifiedCredentialService
    """

    DISPLAY_NAME = "Jira"
    DESCRIPTION = "Jira epics and sprints as campaigns"

    CAPABILITIES = {
        "supports_campaigns": True,  # via epics
        "supports_phases": True,  # via sprints
        "supports_milestones": True,  # via versions
        "supports_sprints": True,  # primary Jira feature
        "supports_roadmaps": False,  # Jira Advanced Roadmaps is separate
        "supports_agent_assignments": False,  # No direct mapping
        "supports_artifacts": False,  # Could map to attachments
        "supports_handoffs": False,  # No direct mapping
        "supports_workflows": False,  # Jira has own workflow system
        "supports_executions": False,  # No direct mapping
        "supports_sync": True,  # Bidirectional sync supported
    }

    # Jira epic status → CampaignStatus mapping
    STATUS_MAP: Dict[str, CampaignStatus] = {
        "To Do": CampaignStatus.DRAFT,
        "In Progress": CampaignStatus.ACTIVE,
        "Done": CampaignStatus.COMPLETED,
    }

    # Jira sprint state → PhaseStatus mapping
    PHASE_STATUS_MAP: Dict[str, PhaseStatus] = {
        "future": PhaseStatus.PENDING,
        "active": PhaseStatus.IN_PROGRESS,
        "closed": PhaseStatus.COMPLETED,
    }

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.cloud_id = kwargs.get("cloud_id")
        self.project_key = kwargs.get("project_key")
        self.board_id = kwargs.get("board_id")
        self.base_url = f"https://api.atlassian.com/ex/jira/{self.cloud_id}"
        self._project_id: Optional[str] = None
        self._epic_type_id: Optional[str] = None

    def _get_auth_headers(self) -> Dict[str, str]:
        """Jira Cloud uses Bearer auth."""
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    @property
    def provider_name(self) -> str:
        return "jira"

    def _parse_datetime(self, dt_str: Optional[str]) -> Optional[datetime]:
        """Parse Jira's datetime format."""
        if not dt_str:
            return None
        # Jira uses ISO format with milliseconds
        try:
            return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
        except ValueError:
            # Try alternative format
            return datetime.strptime(dt_str, "%Y-%m-%dT%H:%M:%S.%f%z")

    def _parse_date(self, date_str: Optional[str]) -> Optional[date]:
        """Parse Jira's date format."""
        if not date_str:
            return None
        if "T" in date_str:
            return self._parse_datetime(date_str).date()
        return date.fromisoformat(date_str)

    async def _get_project_id(self) -> str:
        """Get the project ID from project key."""
        if self._project_id:
            return self._project_id

        response = await self._get(f"/rest/api/3/project/{self.project_key}")
        self._project_id = response["id"]
        return self._project_id

    async def _get_epic_type_id(self) -> str:
        """Get the Epic issue type ID."""
        if self._epic_type_id:
            return self._epic_type_id

        project_id = await self._get_project_id()
        response = await self._get(f"/rest/api/3/project/{project_id}/statuses")

        for issue_type in response:
            if issue_type.get("name", "").lower() == "epic":
                self._epic_type_id = issue_type["id"]
                return self._epic_type_id

        # Fall back to searching issue types
        response = await self._get("/rest/api/3/issuetype")
        for issue_type in response:
            if issue_type.get("name", "").lower() == "epic":
                self._epic_type_id = issue_type["id"]
                return self._epic_type_id

        raise Exception("Epic issue type not found in Jira project")

    def _epic_to_campaign(self, epic: Dict[str, Any]) -> CampaignData:
        """Convert Jira Epic to CampaignData."""
        fields = epic.get("fields", {})
        status_name = fields.get("status", {}).get("name", "To Do")
        status = self.STATUS_MAP.get(status_name, CampaignStatus.ACTIVE)

        return CampaignData(
            id=epic["id"],
            name=fields.get("summary", ""),
            provider=self.provider_name,
            status=status,
            campaign_type=CampaignType.SPRINT,
            description=fields.get("description"),
            start_date=self._parse_date(fields.get("customfield_10015")),  # Epic start date
            target_end_date=self._parse_date(fields.get("duedate")),
            url=f"https://{self.cloud_id}.atlassian.net/browse/{epic.get('key')}",
            external_id=epic.get("key"),
            created_at=self._parse_datetime(fields.get("created")),
            updated_at=self._parse_datetime(fields.get("updated")),
            settings={
                "key": epic.get("key"),
                "priority": fields.get("priority", {}).get("name"),
                "labels": fields.get("labels", []),
            },
        )

    def _sprint_to_phase(
        self, sprint: Dict[str, Any], campaign_id: str
    ) -> PhaseData:
        """Convert Jira Sprint to PhaseData."""
        state = sprint.get("state", "future")
        status = self.PHASE_STATUS_MAP.get(state, PhaseStatus.PENDING)

        return PhaseData(
            id=str(sprint["id"]),
            campaign_id=campaign_id,
            name=sprint.get("name", ""),
            provider=self.provider_name,
            sequence_order=sprint.get("id", 0),  # Use ID as sequence
            status=status,
            description=sprint.get("goal"),
            planned_start_date=self._parse_date(sprint.get("startDate")),
            planned_end_date=self._parse_date(sprint.get("endDate")),
            actual_start_date=self._parse_date(sprint.get("activatedDate")),
            actual_end_date=self._parse_date(sprint.get("completeDate")),
            gate_type=GateType.SCHEDULED,
            external_id=str(sprint["id"]),
            created_at=self._parse_datetime(sprint.get("createdDate")),
        )

    # =========================================================================
    # Campaign CRUD (Epics)
    # =========================================================================

    async def list_campaigns(
        self,
        status_filter: Optional[CampaignStatus] = None,
        type_filter: Optional[CampaignType] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[CampaignData]:
        """List Jira Epics."""
        jql = f"project = {self.project_key} AND type = Epic ORDER BY created DESC"

        if status_filter:
            # Map CampaignStatus to Jira status
            status_mapping = {
                CampaignStatus.DRAFT: "To Do",
                CampaignStatus.ACTIVE: "In Progress",
                CampaignStatus.COMPLETED: "Done",
            }
            jira_status = status_mapping.get(status_filter)
            if jira_status:
                jql += f' AND status = "{jira_status}"'

        response = await self._get(
            "/rest/api/3/search",
            params={
                "jql": jql,
                "maxResults": limit,
                "startAt": offset,
                "fields": "summary,description,status,priority,labels,duedate,created,updated,customfield_10015",
            },
        )

        issues = response.get("issues", [])
        return [self._epic_to_campaign(issue) for issue in issues]

    async def get_campaign(self, campaign_id: str) -> Optional[CampaignData]:
        """Get a specific Jira Epic."""
        try:
            response = await self._get(
                f"/rest/api/3/issue/{campaign_id}",
                params={
                    "fields": "summary,description,status,priority,labels,duedate,created,updated,customfield_10015",
                },
            )
            return self._epic_to_campaign(response)
        except Exception as e:
            logger.error(f"Failed to get Jira epic {campaign_id}: {e}")
            return None

    async def create_campaign(self, request: CreateCampaignRequest) -> CampaignData:
        """Create a new Jira Epic."""
        project_id = await self._get_project_id()
        epic_type_id = await self._get_epic_type_id()

        issue_data = {
            "fields": {
                "project": {"id": project_id},
                "issuetype": {"id": epic_type_id},
                "summary": request.name,
            }
        }

        if request.description:
            # Jira uses Atlassian Document Format (ADF) for description
            issue_data["fields"]["description"] = {
                "type": "doc",
                "version": 1,
                "content": [
                    {
                        "type": "paragraph",
                        "content": [{"type": "text", "text": request.description}],
                    }
                ],
            }

        if request.target_end_date:
            issue_data["fields"]["duedate"] = request.target_end_date.isoformat()

        response = await self._post("/rest/api/3/issue", json=issue_data)

        # Fetch the created issue with full details
        return await self.get_campaign(response["id"])

    async def update_campaign(
        self, campaign_id: str, updates: Dict[str, Any]
    ) -> CampaignData:
        """Update a Jira Epic."""
        update_data = {"fields": {}}

        if "name" in updates:
            update_data["fields"]["summary"] = updates["name"]

        if "description" in updates:
            update_data["fields"]["description"] = {
                "type": "doc",
                "version": 1,
                "content": [
                    {
                        "type": "paragraph",
                        "content": [{"type": "text", "text": updates["description"]}],
                    }
                ],
            }

        if "target_end_date" in updates:
            due_date = updates["target_end_date"]
            update_data["fields"]["duedate"] = (
                due_date.isoformat() if isinstance(due_date, date) else due_date
            )

        await self._put(f"/rest/api/3/issue/{campaign_id}", json=update_data)

        # Handle status transition separately
        if "status" in updates:
            await self._transition_epic(campaign_id, updates["status"])

        return await self.get_campaign(campaign_id)

    async def _transition_epic(self, epic_id: str, status: CampaignStatus) -> None:
        """Transition an epic to a new status."""
        # Get available transitions
        response = await self._get(f"/rest/api/3/issue/{epic_id}/transitions")
        transitions = response.get("transitions", [])

        # Map status to transition
        target_names = {
            CampaignStatus.DRAFT: ["to do", "backlog", "open"],
            CampaignStatus.ACTIVE: ["in progress", "start progress"],
            CampaignStatus.COMPLETED: ["done", "resolved", "close"],
        }

        status_value = status if isinstance(status, CampaignStatus) else CampaignStatus(status)
        target_name_list = target_names.get(status_value, [])

        for transition in transitions:
            if transition.get("name", "").lower() in target_name_list:
                await self._post(
                    f"/rest/api/3/issue/{epic_id}/transitions",
                    json={"transition": {"id": transition["id"]}},
                )
                return

        logger.warning(f"No matching transition found for status {status}")

    async def delete_campaign(self, campaign_id: str) -> bool:
        """Delete a Jira Epic."""
        try:
            await self._delete(f"/rest/api/3/issue/{campaign_id}")
            return True
        except Exception as e:
            logger.error(f"Failed to delete Jira epic {campaign_id}: {e}")
            return False

    # =========================================================================
    # Phase CRUD (Sprints)
    # =========================================================================

    async def list_phases(self, campaign_id: str) -> List[PhaseData]:
        """List Jira Sprints for the board."""
        if not self.board_id:
            logger.warning("No board_id configured for Jira sprint listing")
            return []

        sprints = await self._paginate(
            f"/rest/agile/1.0/board/{self.board_id}/sprint",
            data_key="values",
            limit_key="maxResults",
            offset_key="startAt",
        )

        return [self._sprint_to_phase(s, campaign_id) for s in sprints]

    async def get_phase(self, phase_id: str) -> Optional[PhaseData]:
        """Get a specific Jira Sprint."""
        try:
            response = await self._get(f"/rest/agile/1.0/sprint/{phase_id}")
            return self._sprint_to_phase(response, "")
        except Exception as e:
            logger.error(f"Failed to get Jira sprint {phase_id}: {e}")
            return None

    async def create_phase(self, request: CreatePhaseRequest) -> PhaseData:
        """Create a new Jira Sprint."""
        if not self.board_id:
            raise Exception("No board_id configured for Jira sprint creation")

        sprint_data = {
            "name": request.name,
            "originBoardId": int(self.board_id),
        }

        if request.planned_start_date:
            sprint_data["startDate"] = request.planned_start_date.isoformat()
        if request.planned_end_date:
            sprint_data["endDate"] = request.planned_end_date.isoformat()
        if request.description:
            sprint_data["goal"] = request.description

        response = await self._post("/rest/agile/1.0/sprint", json=sprint_data)
        return self._sprint_to_phase(response, request.campaign_id)

    async def update_phase(
        self, phase_id: str, updates: Dict[str, Any]
    ) -> PhaseData:
        """Update a Jira Sprint."""
        update_data = {}

        if "name" in updates:
            update_data["name"] = updates["name"]
        if "description" in updates:
            update_data["goal"] = updates["description"]
        if "planned_start_date" in updates:
            start = updates["planned_start_date"]
            update_data["startDate"] = start.isoformat() if isinstance(start, date) else start
        if "planned_end_date" in updates:
            end = updates["planned_end_date"]
            update_data["endDate"] = end.isoformat() if isinstance(end, date) else end

        await self._put(f"/rest/agile/1.0/sprint/{phase_id}", json=update_data)
        return await self.get_phase(phase_id)

    async def delete_phase(self, phase_id: str) -> bool:
        """Delete a Jira Sprint."""
        try:
            await self._delete(f"/rest/agile/1.0/sprint/{phase_id}")
            return True
        except Exception as e:
            logger.error(f"Failed to delete Jira sprint {phase_id}: {e}")
            return False

    async def transition_phase(
        self, phase_id: str, new_status: PhaseStatus
    ) -> PhaseData:
        """Start or close a Jira Sprint."""
        if new_status == PhaseStatus.IN_PROGRESS:
            # Start sprint
            await self._post(
                f"/rest/agile/1.0/sprint/{phase_id}",
                json={"state": "active"},
            )
        elif new_status == PhaseStatus.COMPLETED:
            # Close sprint
            await self._post(
                f"/rest/agile/1.0/sprint/{phase_id}",
                json={"state": "closed"},
            )

        return await self.get_phase(phase_id)

    # =========================================================================
    # Sync Operations
    # =========================================================================

    async def sync_from_external(self, campaign_id: str) -> CampaignData:
        """Pull latest state from Jira."""
        return await self.get_campaign(campaign_id)

    async def sync_to_external(self, campaign_id: str) -> CampaignData:
        """Push local changes to Jira (handled by update methods)."""
        return await self.get_campaign(campaign_id)
