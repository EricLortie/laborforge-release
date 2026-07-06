"""
Linear Project Provider

Implementation of the project provider interface for Linear API.
Uses OAuth2 for authentication with Linear's GraphQL API.
"""

import logging
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

import httpx

from modules.project_providers.base import (
    BaseProjectProvider,
    Project,
    Issue,
    IssueComment,
    IssueLabel,
    Assignee,
    IssuePriority,
    IssueStatus,
    IssueType,
    CreateIssueRequest,
    UpdateIssueRequest,
    IssueFilter,
)

logger = logging.getLogger(__name__)


class LinearProvider(BaseProjectProvider):
    """
    Linear API provider implementation.

    Uses Linear's GraphQL API with OAuth2 authentication.
    """

    DISPLAY_NAME = "Linear"
    DESCRIPTION = "Linear issue tracking integration via Linear GraphQL API"

    CAPABILITIES = {
        "supports_projects": True,
        "supports_issues": True,
        "supports_comments": True,
        "supports_labels": True,
        "supports_assignees": True,
        "supports_priorities": True,
        "supports_estimates": True,
        "supports_due_dates": True,
        "supports_subtasks": True,
        "supports_cycles": True,
        "supports_roadmaps": False,  # Requires enterprise
    }

    API_URL = "https://api.linear.app/graphql"

    # Linear priority mapping (0=none, 1=urgent, 2=high, 3=medium, 4=low)
    PRIORITY_MAP = {
        0: IssuePriority.NO_PRIORITY,
        1: IssuePriority.URGENT,
        2: IssuePriority.HIGH,
        3: IssuePriority.MEDIUM,
        4: IssuePriority.LOW,
    }

    PRIORITY_REVERSE_MAP = {
        IssuePriority.NO_PRIORITY: 0,
        IssuePriority.URGENT: 1,
        IssuePriority.HIGH: 2,
        IssuePriority.MEDIUM: 3,
        IssuePriority.LOW: 4,
    }

    def __init__(
        self,
        access_token: str,
        refresh_token: Optional[str] = None,
        token_expiry: Optional[datetime] = None,
        **kwargs
    ):
        super().__init__(access_token, refresh_token, token_expiry, **kwargs)
        self._client: Optional[httpx.AsyncClient] = None
        self._status_cache: Dict[str, Dict[str, Any]] = {}

    @property
    def provider_name(self) -> str:
        return "linear"

    @property
    def display_name(self) -> str:
        return self.DISPLAY_NAME

    @property
    def client(self) -> httpx.AsyncClient:
        """Get or create HTTP client with auth headers."""
        if self._client is None:
            self._client = httpx.AsyncClient(
                headers={
                    "Authorization": self.access_token,
                    "Content-Type": "application/json",
                },
                timeout=30.0,
            )
        return self._client

    async def _graphql(
        self,
        query: str,
        variables: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        """Execute a GraphQL query."""
        try:
            response = await self.client.post(
                self.API_URL,
                json={"query": query, "variables": variables or {}},
            )
            response.raise_for_status()
            data = response.json()

            if "errors" in data:
                errors = data["errors"]
                logger.error(f"Linear GraphQL errors: {errors}")
                raise Exception(f"Linear API error: {errors[0].get('message', 'Unknown error')}")

            return data.get("data", {})
        except httpx.HTTPStatusError as e:
            logger.error(f"Linear API error: {e.response.status_code} - {e.response.text}")
            raise
        except Exception as e:
            logger.error(f"Linear request failed: {e}")
            raise

    def _parse_datetime(self, dt_str: Optional[str]) -> Optional[datetime]:
        """Parse Linear's datetime format."""
        if not dt_str:
            return None
        return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))

    def _map_status(self, state: Dict[str, Any]) -> IssueStatus:
        """Map Linear state to standard status."""
        state_type = state.get("type", "").lower()
        state_name = state.get("name", "").lower()

        # Map by state type
        type_mapping = {
            "backlog": IssueStatus.BACKLOG,
            "unstarted": IssueStatus.TODO,
            "started": IssueStatus.IN_PROGRESS,
            "completed": IssueStatus.DONE,
            "canceled": IssueStatus.CANCELLED,
            "cancelled": IssueStatus.CANCELLED,
        }

        if state_type in type_mapping:
            return type_mapping[state_type]

        # Fall back to name matching
        if "review" in state_name:
            return IssueStatus.IN_REVIEW
        if "progress" in state_name or "doing" in state_name:
            return IssueStatus.IN_PROGRESS
        if "done" in state_name or "complete" in state_name:
            return IssueStatus.DONE

        return IssueStatus.TODO

    def _parse_project(self, team: Dict[str, Any]) -> Project:
        """Parse Linear team to standard Project format."""
        return Project(
            id=team["id"],
            name=team.get("name", ""),
            provider=self.provider_name,
            key=team.get("key"),
            description=team.get("description"),
            url=f"https://linear.app/team/{team.get('key', team['id'])}",
            is_archived=team.get("archivedAt") is not None,
            created_at=self._parse_datetime(team.get("createdAt")),
            updated_at=self._parse_datetime(team.get("updatedAt")),
            metadata={
                "timezone": team.get("timezone"),
                "icon": team.get("icon"),
                "color": team.get("color"),
                "private": team.get("private", False),
            },
        )

    def _parse_issue(self, issue: Dict[str, Any]) -> Issue:
        """Parse Linear issue to standard format."""
        state = issue.get("state", {})
        assignee_data = issue.get("assignee")
        labels_data = issue.get("labels", {}).get("nodes", [])
        team = issue.get("team", {})

        assignees = []
        if assignee_data:
            assignees.append(Assignee(
                id=assignee_data["id"],
                name=assignee_data.get("name", ""),
                email=assignee_data.get("email"),
                avatar_url=assignee_data.get("avatarUrl"),
            ))

        labels = [
            IssueLabel(
                id=label["id"],
                name=label.get("name", ""),
                color=label.get("color"),
                description=label.get("description"),
            )
            for label in labels_data
        ]

        return Issue(
            id=issue["id"],
            title=issue.get("title", "(No title)"),
            project_id=team.get("id", ""),
            provider=self.provider_name,
            identifier=issue.get("identifier"),
            description=issue.get("description"),
            status=self._map_status(state),
            priority=self.PRIORITY_MAP.get(issue.get("priority", 0), IssuePriority.NO_PRIORITY),
            issue_type=IssueType.TASK,  # Linear doesn't have explicit types
            assignees=assignees,
            labels=labels,
            parent_id=issue.get("parent", {}).get("id") if issue.get("parent") else None,
            due_date=self._parse_datetime(issue.get("dueDate")),
            estimate=issue.get("estimate"),
            url=issue.get("url"),
            created_at=self._parse_datetime(issue.get("createdAt")),
            updated_at=self._parse_datetime(issue.get("updatedAt")),
            closed_at=self._parse_datetime(issue.get("completedAt")),
            metadata={
                "state_id": state.get("id"),
                "state_name": state.get("name"),
                "state_type": state.get("type"),
                "cycle_id": issue.get("cycle", {}).get("id") if issue.get("cycle") else None,
                "project_id": issue.get("project", {}).get("id") if issue.get("project") else None,
                "sort_order": issue.get("sortOrder"),
                "branch_name": issue.get("branchName"),
            },
        )

    def _parse_comment(self, comment: Dict[str, Any]) -> IssueComment:
        """Parse Linear comment to standard format."""
        user = comment.get("user", {})
        return IssueComment(
            id=comment["id"],
            body=comment.get("body", ""),
            author_name=user.get("name", "Unknown"),
            author_email=user.get("email"),
            created_at=self._parse_datetime(comment.get("createdAt")),
            updated_at=self._parse_datetime(comment.get("updatedAt")),
            metadata={
                "user_id": user.get("id"),
                "edited": comment.get("editedAt") is not None,
            },
        )

    # =========================================================================
    # PROJECT OPERATIONS
    # =========================================================================

    async def list_projects(self) -> List[Project]:
        """List all accessible teams (projects in Linear)."""
        query = """
        query {
            teams {
                nodes {
                    id
                    name
                    key
                    description
                    timezone
                    icon
                    color
                    private
                    archivedAt
                    createdAt
                    updatedAt
                }
            }
        }
        """
        data = await self._graphql(query)
        teams = data.get("teams", {}).get("nodes", [])
        return [self._parse_project(team) for team in teams]

    async def get_project(self, project_id: str) -> Optional[Project]:
        """Get a specific team by ID."""
        query = """
        query($id: String!) {
            team(id: $id) {
                id
                name
                key
                description
                timezone
                icon
                color
                private
                archivedAt
                createdAt
                updatedAt
            }
        }
        """
        try:
            data = await self._graphql(query, {"id": project_id})
            team = data.get("team")
            return self._parse_project(team) if team else None
        except Exception:
            return None

    # =========================================================================
    # ISSUE OPERATIONS
    # =========================================================================

    async def list_issues(
        self,
        filter: Optional[IssueFilter] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[Issue]:
        """List issues with optional filtering."""
        # Build filter object for Linear
        linear_filter: Dict[str, Any] = {}

        if filter:
            if filter.project_id:
                linear_filter["team"] = {"id": {"eq": filter.project_id}}

            if filter.status:
                # Map standard statuses to Linear state types
                state_types = []
                for status in filter.status:
                    if status == IssueStatus.BACKLOG:
                        state_types.append("backlog")
                    elif status == IssueStatus.TODO:
                        state_types.append("unstarted")
                    elif status == IssueStatus.IN_PROGRESS:
                        state_types.append("started")
                    elif status == IssueStatus.DONE:
                        state_types.append("completed")
                    elif status == IssueStatus.CANCELLED:
                        state_types.append("canceled")
                if state_types:
                    linear_filter["state"] = {"type": {"in": state_types}}

            if filter.priority:
                priorities = [self.PRIORITY_REVERSE_MAP.get(p, 0) for p in filter.priority]
                linear_filter["priority"] = {"in": priorities}

            if filter.assignee_ids:
                linear_filter["assignee"] = {"id": {"in": filter.assignee_ids}}

            if filter.label_ids:
                linear_filter["labels"] = {"id": {"in": filter.label_ids}}

            if filter.created_after:
                linear_filter["createdAt"] = {"gte": filter.created_after.isoformat()}

            if filter.updated_after:
                if "updatedAt" not in linear_filter:
                    linear_filter["updatedAt"] = {}
                linear_filter["updatedAt"]["gte"] = filter.updated_after.isoformat()

        query = """
        query($filter: IssueFilter, $first: Int, $after: String) {
            issues(filter: $filter, first: $first, after: $after, orderBy: updatedAt) {
                nodes {
                    id
                    identifier
                    title
                    description
                    priority
                    estimate
                    dueDate
                    url
                    branchName
                    sortOrder
                    createdAt
                    updatedAt
                    completedAt
                    state {
                        id
                        name
                        type
                    }
                    team {
                        id
                        key
                        name
                    }
                    assignee {
                        id
                        name
                        email
                        avatarUrl
                    }
                    labels {
                        nodes {
                            id
                            name
                            color
                            description
                        }
                    }
                    parent {
                        id
                    }
                    cycle {
                        id
                    }
                    project {
                        id
                    }
                }
                pageInfo {
                    hasNextPage
                    endCursor
                }
            }
        }
        """

        # Note: Linear uses cursor-based pagination, we approximate with first/after
        variables = {
            "filter": linear_filter if linear_filter else None,
            "first": limit,
        }

        data = await self._graphql(query, variables)
        issues = data.get("issues", {}).get("nodes", [])
        return [self._parse_issue(issue) for issue in issues]

    async def get_issue(self, issue_id: str) -> Optional[Issue]:
        """Get a specific issue by ID."""
        query = """
        query($id: String!) {
            issue(id: $id) {
                id
                identifier
                title
                description
                priority
                estimate
                dueDate
                url
                branchName
                sortOrder
                createdAt
                updatedAt
                completedAt
                state {
                    id
                    name
                    type
                }
                team {
                    id
                    key
                    name
                }
                assignee {
                    id
                    name
                    email
                    avatarUrl
                }
                labels {
                    nodes {
                        id
                        name
                        color
                        description
                    }
                }
                parent {
                    id
                }
                cycle {
                    id
                }
                project {
                    id
                }
            }
        }
        """
        try:
            data = await self._graphql(query, {"id": issue_id})
            issue = data.get("issue")
            return self._parse_issue(issue) if issue else None
        except Exception:
            return None

    async def create_issue(self, request: CreateIssueRequest) -> Issue:
        """Create a new issue."""
        mutation = """
        mutation($input: IssueCreateInput!) {
            issueCreate(input: $input) {
                success
                issue {
                    id
                    identifier
                    title
                    description
                    priority
                    estimate
                    dueDate
                    url
                    createdAt
                    updatedAt
                    state {
                        id
                        name
                        type
                    }
                    team {
                        id
                        key
                        name
                    }
                    assignee {
                        id
                        name
                        email
                        avatarUrl
                    }
                    labels {
                        nodes {
                            id
                            name
                            color
                        }
                    }
                    parent {
                        id
                    }
                }
            }
        }
        """

        input_data: Dict[str, Any] = {
            "teamId": request.project_id,
            "title": request.title,
        }

        if request.description:
            input_data["description"] = request.description

        if request.priority:
            input_data["priority"] = self.PRIORITY_REVERSE_MAP.get(request.priority, 0)

        if request.assignee_ids:
            input_data["assigneeId"] = request.assignee_ids[0]  # Linear supports single assignee

        if request.label_ids:
            input_data["labelIds"] = request.label_ids

        if request.parent_id:
            input_data["parentId"] = request.parent_id

        if request.due_date:
            input_data["dueDate"] = request.due_date.strftime("%Y-%m-%d")

        if request.estimate:
            input_data["estimate"] = request.estimate

        data = await self._graphql(mutation, {"input": input_data})
        result = data.get("issueCreate", {})

        if not result.get("success"):
            raise Exception("Failed to create issue")

        return self._parse_issue(result["issue"])

    async def update_issue(
        self,
        issue_id: str,
        request: UpdateIssueRequest,
    ) -> Issue:
        """Update an existing issue."""
        mutation = """
        mutation($id: String!, $input: IssueUpdateInput!) {
            issueUpdate(id: $id, input: $input) {
                success
                issue {
                    id
                    identifier
                    title
                    description
                    priority
                    estimate
                    dueDate
                    url
                    createdAt
                    updatedAt
                    completedAt
                    state {
                        id
                        name
                        type
                    }
                    team {
                        id
                        key
                        name
                    }
                    assignee {
                        id
                        name
                        email
                        avatarUrl
                    }
                    labels {
                        nodes {
                            id
                            name
                            color
                        }
                    }
                    parent {
                        id
                    }
                }
            }
        }
        """

        input_data: Dict[str, Any] = {}

        if request.title is not None:
            input_data["title"] = request.title

        if request.description is not None:
            input_data["description"] = request.description

        if request.priority is not None:
            input_data["priority"] = self.PRIORITY_REVERSE_MAP.get(request.priority, 0)

        if request.assignee_ids is not None:
            input_data["assigneeId"] = request.assignee_ids[0] if request.assignee_ids else None

        if request.label_ids is not None:
            input_data["labelIds"] = request.label_ids

        if request.due_date is not None:
            input_data["dueDate"] = request.due_date.strftime("%Y-%m-%d")

        if request.estimate is not None:
            input_data["estimate"] = request.estimate

        data = await self._graphql(mutation, {"id": issue_id, "input": input_data})
        result = data.get("issueUpdate", {})

        if not result.get("success"):
            raise Exception("Failed to update issue")

        return self._parse_issue(result["issue"])

    async def delete_issue(self, issue_id: str) -> bool:
        """Delete (archive) an issue."""
        mutation = """
        mutation($id: String!) {
            issueArchive(id: $id) {
                success
            }
        }
        """
        try:
            data = await self._graphql(mutation, {"id": issue_id})
            return data.get("issueArchive", {}).get("success", False)
        except Exception:
            return False

    # =========================================================================
    # STATUS OPERATIONS
    # =========================================================================

    async def transition_issue(
        self,
        issue_id: str,
        status: IssueStatus,
    ) -> Issue:
        """Transition an issue to a new status."""
        # Get the issue to find its team
        issue = await self.get_issue(issue_id)
        if not issue:
            raise Exception(f"Issue {issue_id} not found")

        # Get available statuses for the team
        statuses = await self.list_available_statuses(issue.project_id)

        # Find matching state
        target_state = None
        for state in statuses:
            if state.get("category") == status.value:
                target_state = state
                break

        if not target_state:
            raise Exception(f"No matching state found for status {status.value}")

        # Update the issue
        mutation = """
        mutation($id: String!, $input: IssueUpdateInput!) {
            issueUpdate(id: $id, input: $input) {
                success
                issue {
                    id
                    identifier
                    title
                    description
                    priority
                    estimate
                    dueDate
                    url
                    createdAt
                    updatedAt
                    completedAt
                    state {
                        id
                        name
                        type
                    }
                    team {
                        id
                        key
                        name
                    }
                    assignee {
                        id
                        name
                        email
                        avatarUrl
                    }
                    labels {
                        nodes {
                            id
                            name
                            color
                        }
                    }
                    parent {
                        id
                    }
                }
            }
        }
        """

        data = await self._graphql(mutation, {
            "id": issue_id,
            "input": {"stateId": target_state["id"]}
        })
        result = data.get("issueUpdate", {})

        if not result.get("success"):
            raise Exception("Failed to transition issue")

        return self._parse_issue(result["issue"])

    async def list_available_statuses(
        self,
        project_id: str,
    ) -> List[Dict[str, Any]]:
        """List available statuses (workflow states) for a team."""
        # Check cache
        if project_id in self._status_cache:
            return self._status_cache[project_id]

        query = """
        query($teamId: String!) {
            workflowStates(filter: { team: { id: { eq: $teamId } } }) {
                nodes {
                    id
                    name
                    type
                    color
                    position
                }
            }
        }
        """

        data = await self._graphql(query, {"teamId": project_id})
        states = data.get("workflowStates", {}).get("nodes", [])

        # Map to standard format
        result = []
        for state in states:
            state_type = state.get("type", "").lower()
            category = {
                "backlog": IssueStatus.BACKLOG.value,
                "unstarted": IssueStatus.TODO.value,
                "started": IssueStatus.IN_PROGRESS.value,
                "completed": IssueStatus.DONE.value,
                "canceled": IssueStatus.CANCELLED.value,
            }.get(state_type, IssueStatus.TODO.value)

            result.append({
                "id": state["id"],
                "name": state.get("name", ""),
                "category": category,
                "color": state.get("color"),
                "position": state.get("position"),
            })

        # Cache for future use
        self._status_cache[project_id] = result
        return result

    # =========================================================================
    # COMMENT OPERATIONS
    # =========================================================================

    async def list_comments(self, issue_id: str) -> List[IssueComment]:
        """List comments on an issue."""
        query = """
        query($issueId: String!) {
            issue(id: $issueId) {
                comments {
                    nodes {
                        id
                        body
                        createdAt
                        updatedAt
                        editedAt
                        user {
                            id
                            name
                            email
                        }
                    }
                }
            }
        }
        """

        data = await self._graphql(query, {"issueId": issue_id})
        comments = data.get("issue", {}).get("comments", {}).get("nodes", [])
        return [self._parse_comment(comment) for comment in comments]

    async def add_comment(
        self,
        issue_id: str,
        body: str,
    ) -> IssueComment:
        """Add a comment to an issue."""
        mutation = """
        mutation($input: CommentCreateInput!) {
            commentCreate(input: $input) {
                success
                comment {
                    id
                    body
                    createdAt
                    updatedAt
                    user {
                        id
                        name
                        email
                    }
                }
            }
        }
        """

        data = await self._graphql(mutation, {
            "input": {
                "issueId": issue_id,
                "body": body,
            }
        })
        result = data.get("commentCreate", {})

        if not result.get("success"):
            raise Exception("Failed to add comment")

        return self._parse_comment(result["comment"])

    # =========================================================================
    # ASSIGNEE OPERATIONS
    # =========================================================================

    async def assign_issue(
        self,
        issue_id: str,
        assignee_ids: List[str],
    ) -> Issue:
        """Assign a user to an issue (Linear supports single assignee)."""
        return await self.update_issue(
            issue_id,
            UpdateIssueRequest(assignee_ids=assignee_ids)
        )

    async def unassign_issue(
        self,
        issue_id: str,
        assignee_ids: Optional[List[str]] = None,
    ) -> Issue:
        """Unassign users from an issue."""
        return await self.update_issue(
            issue_id,
            UpdateIssueRequest(assignee_ids=[])
        )

    async def list_team_members(
        self,
        project_id: Optional[str] = None,
    ) -> List[Assignee]:
        """List team members who can be assigned to issues."""
        if project_id:
            query = """
            query($teamId: String!) {
                team(id: $teamId) {
                    members {
                        nodes {
                            id
                            name
                            email
                            avatarUrl
                        }
                    }
                }
            }
            """
            data = await self._graphql(query, {"teamId": project_id})
            members = data.get("team", {}).get("members", {}).get("nodes", [])
        else:
            query = """
            query {
                users {
                    nodes {
                        id
                        name
                        email
                        avatarUrl
                    }
                }
            }
            """
            data = await self._graphql(query)
            members = data.get("users", {}).get("nodes", [])

        return [
            Assignee(
                id=member["id"],
                name=member.get("name", ""),
                email=member.get("email"),
                avatar_url=member.get("avatarUrl"),
            )
            for member in members
        ]

    # =========================================================================
    # LABEL OPERATIONS
    # =========================================================================

    async def list_labels(
        self,
        project_id: Optional[str] = None,
    ) -> List[IssueLabel]:
        """List available labels."""
        if project_id:
            query = """
            query($teamId: String!) {
                team(id: $teamId) {
                    labels {
                        nodes {
                            id
                            name
                            color
                            description
                        }
                    }
                }
            }
            """
            data = await self._graphql(query, {"teamId": project_id})
            labels = data.get("team", {}).get("labels", {}).get("nodes", [])
        else:
            query = """
            query {
                issueLabels {
                    nodes {
                        id
                        name
                        color
                        description
                    }
                }
            }
            """
            data = await self._graphql(query)
            labels = data.get("issueLabels", {}).get("nodes", [])

        return [
            IssueLabel(
                id=label["id"],
                name=label.get("name", ""),
                color=label.get("color"),
                description=label.get("description"),
            )
            for label in labels
        ]

    async def add_labels(
        self,
        issue_id: str,
        label_ids: List[str],
    ) -> Issue:
        """Add labels to an issue."""
        # Get current labels
        issue = await self.get_issue(issue_id)
        if not issue:
            raise Exception(f"Issue {issue_id} not found")

        current_label_ids = [l.id for l in issue.labels]
        all_label_ids = list(set(current_label_ids + label_ids))

        return await self.update_issue(
            issue_id,
            UpdateIssueRequest(label_ids=all_label_ids)
        )

    async def remove_labels(
        self,
        issue_id: str,
        label_ids: List[str],
    ) -> Issue:
        """Remove labels from an issue."""
        # Get current labels
        issue = await self.get_issue(issue_id)
        if not issue:
            raise Exception(f"Issue {issue_id} not found")

        current_label_ids = [l.id for l in issue.labels]
        remaining_label_ids = [lid for lid in current_label_ids if lid not in label_ids]

        return await self.update_issue(
            issue_id,
            UpdateIssueRequest(label_ids=remaining_label_ids)
        )

    # =========================================================================
    # UTILITY METHODS
    # =========================================================================

    def get_capabilities(self) -> Dict[str, bool]:
        """Return provider capabilities."""
        return self.CAPABILITIES.copy()

    async def close(self):
        """Close the HTTP client."""
        if self._client:
            await self._client.aclose()
            self._client = None
