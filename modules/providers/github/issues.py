"""
GitHub Issues Module

Issue and comment operations for the unified GitHub provider.
"""

import logging
from typing import Any, Dict, List, Optional

from .client import GitHubClient, GitHubClientMixin, parse_datetime
from .types import (
    GitHubComment,
    GitHubIssue,
    GitHubLabel,
    GitHubMilestone,
    GitHubUser,
    IssueState,
)

logger = logging.getLogger(__name__)


class GitHubIssuesClient(GitHubClientMixin):
    """
    GitHub Issues API client.

    Handles issue CRUD, comments, labels, and milestones.
    """

    def __init__(self, client: GitHubClient):
        """
        Initialize issues client.

        Args:
            client: Authenticated GitHubClient instance
        """
        self.client = client

    def _parse_user(self, data: Optional[Dict]) -> Optional[GitHubUser]:
        """Parse user data."""
        if not data:
            return None
        return GitHubUser(
            id=data["id"],
            login=data["login"],
            avatar_url=data.get("avatar_url"),
            html_url=data.get("html_url"),
            type=data.get("type", "User"),
        )

    def _parse_label(self, data: Dict) -> GitHubLabel:
        """Parse label data."""
        return GitHubLabel(
            id=data["id"],
            name=data["name"],
            color=data.get("color"),
            description=data.get("description"),
        )

    def _parse_milestone(self, data: Optional[Dict]) -> Optional[GitHubMilestone]:
        """Parse milestone data."""
        if not data:
            return None
        return GitHubMilestone(
            id=data["id"],
            number=data["number"],
            title=data["title"],
            description=data.get("description"),
            state=data.get("state", "open"),
            due_on=parse_datetime(data.get("due_on")),
        )

    def _parse_issue(self, data: Dict) -> GitHubIssue:
        """Parse issue data."""
        return GitHubIssue(
            id=data["id"],
            number=data["number"],
            title=data["title"],
            body=data.get("body"),
            state=IssueState(data["state"]),
            state_reason=data.get("state_reason"),
            user=self._parse_user(data.get("user")),
            assignees=[self._parse_user(a) for a in data.get("assignees", []) if a],
            labels=[self._parse_label(l) for l in data.get("labels", [])],
            milestone=self._parse_milestone(data.get("milestone")),
            comments_count=data.get("comments", 0),
            created_at=parse_datetime(data.get("created_at")),
            updated_at=parse_datetime(data.get("updated_at")),
            closed_at=parse_datetime(data.get("closed_at")),
            closed_by=self._parse_user(data.get("closed_by")),
            html_url=data.get("html_url"),
            # Check if it's actually a PR
            is_pull_request="pull_request" in data,
        )

    def _parse_comment(self, data: Dict) -> GitHubComment:
        """Parse comment data."""
        return GitHubComment(
            id=data["id"],
            body=data.get("body", ""),
            user=self._parse_user(data.get("user")),
            created_at=parse_datetime(data.get("created_at")),
            updated_at=parse_datetime(data.get("updated_at")),
            html_url=data.get("html_url"),
        )

    # -------------------------------------------------------------------------
    # Issue Operations
    # -------------------------------------------------------------------------

    async def list_issues(
        self,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        state: IssueState = IssueState.OPEN,
        labels: Optional[List[str]] = None,
        assignee: Optional[str] = None,
        milestone: Optional[str] = None,
        sort: str = "created",
        direction: str = "desc",
        since: Optional[str] = None,
        per_page: int = 30,
        max_pages: Optional[int] = None,
    ) -> List[GitHubIssue]:
        """
        List repository issues.

        Args:
            owner: Repository owner (uses default if not provided)
            repo: Repository name (uses default if not provided)
            state: Filter by state (open, closed, all)
            labels: Filter by label names
            assignee: Filter by assignee login
            milestone: Filter by milestone number or "*"/"none"
            sort: Sort by (created, updated, comments)
            direction: Sort direction (asc, desc)
            since: Only issues updated after this ISO 8601 timestamp
            per_page: Results per page
            max_pages: Maximum pages to fetch

        Returns:
            List of issues (excludes pull requests)
        """
        repo_path = self._repo_path(owner, repo)
        params: Dict[str, Any] = {
            "state": state.value,
            "sort": sort,
            "direction": direction,
        }

        if labels:
            params["labels"] = ",".join(labels)
        if assignee:
            params["assignee"] = assignee
        if milestone:
            params["milestone"] = milestone
        if since:
            params["since"] = since

        data = await self.client.paginate(
            f"/repos/{repo_path}/issues",
            params=params,
            per_page=per_page,
            max_pages=max_pages,
        )

        # Filter out pull requests (they come through issues endpoint)
        issues = [self._parse_issue(item) for item in data]
        return [i for i in issues if not i.is_pull_request]

    async def get_issue(
        self,
        issue_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> GitHubIssue:
        """
        Get a specific issue.

        Args:
            issue_number: Issue number
            owner: Repository owner
            repo: Repository name

        Returns:
            Issue details
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.get(f"/repos/{repo_path}/issues/{issue_number}")
        return self._parse_issue(data)

    async def create_issue(
        self,
        title: str,
        body: Optional[str] = None,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        assignees: Optional[List[str]] = None,
        labels: Optional[List[str]] = None,
        milestone: Optional[int] = None,
    ) -> GitHubIssue:
        """
        Create a new issue.

        Args:
            title: Issue title
            body: Issue body (markdown)
            owner: Repository owner
            repo: Repository name
            assignees: List of assignee logins
            labels: List of label names
            milestone: Milestone number

        Returns:
            Created issue
        """
        repo_path = self._repo_path(owner, repo)
        payload: Dict[str, Any] = {"title": title}

        if body:
            payload["body"] = body
        if assignees:
            payload["assignees"] = assignees
        if labels:
            payload["labels"] = labels
        if milestone:
            payload["milestone"] = milestone

        data = await self.client.post(f"/repos/{repo_path}/issues", json=payload)
        return self._parse_issue(data)

    async def update_issue(
        self,
        issue_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        title: Optional[str] = None,
        body: Optional[str] = None,
        state: Optional[IssueState] = None,
        state_reason: Optional[str] = None,
        assignees: Optional[List[str]] = None,
        labels: Optional[List[str]] = None,
        milestone: Optional[int] = None,
    ) -> GitHubIssue:
        """
        Update an issue.

        Args:
            issue_number: Issue number
            owner: Repository owner
            repo: Repository name
            title: New title
            body: New body
            state: New state (open, closed)
            state_reason: Reason for closing (completed, not_planned)
            assignees: New assignees
            labels: New labels (replaces existing)
            milestone: New milestone number

        Returns:
            Updated issue
        """
        repo_path = self._repo_path(owner, repo)
        payload: Dict[str, Any] = {}

        if title is not None:
            payload["title"] = title
        if body is not None:
            payload["body"] = body
        if state is not None:
            payload["state"] = state.value
        if state_reason is not None:
            payload["state_reason"] = state_reason
        if assignees is not None:
            payload["assignees"] = assignees
        if labels is not None:
            payload["labels"] = labels
        if milestone is not None:
            payload["milestone"] = milestone

        data = await self.client.patch(
            f"/repos/{repo_path}/issues/{issue_number}", json=payload
        )
        return self._parse_issue(data)

    async def close_issue(
        self,
        issue_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        reason: str = "completed",
    ) -> GitHubIssue:
        """
        Close an issue.

        Args:
            issue_number: Issue number
            owner: Repository owner
            repo: Repository name
            reason: Close reason (completed, not_planned)

        Returns:
            Closed issue
        """
        return await self.update_issue(
            issue_number,
            owner=owner,
            repo=repo,
            state=IssueState.CLOSED,
            state_reason=reason,
        )

    async def reopen_issue(
        self,
        issue_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> GitHubIssue:
        """
        Reopen a closed issue.

        Args:
            issue_number: Issue number
            owner: Repository owner
            repo: Repository name

        Returns:
            Reopened issue
        """
        return await self.update_issue(
            issue_number,
            owner=owner,
            repo=repo,
            state=IssueState.OPEN,
        )

    # -------------------------------------------------------------------------
    # Comment Operations
    # -------------------------------------------------------------------------

    async def list_comments(
        self,
        issue_number: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        since: Optional[str] = None,
        per_page: int = 30,
        max_pages: Optional[int] = None,
    ) -> List[GitHubComment]:
        """
        List comments on an issue.

        Args:
            issue_number: Issue number
            owner: Repository owner
            repo: Repository name
            since: Only comments updated after this ISO 8601 timestamp
            per_page: Results per page
            max_pages: Maximum pages to fetch

        Returns:
            List of comments
        """
        repo_path = self._repo_path(owner, repo)
        params = {}
        if since:
            params["since"] = since

        data = await self.client.paginate(
            f"/repos/{repo_path}/issues/{issue_number}/comments",
            params=params if params else None,
            per_page=per_page,
            max_pages=max_pages,
        )

        return [self._parse_comment(item) for item in data]

    async def create_comment(
        self,
        issue_number: int,
        body: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> GitHubComment:
        """
        Create a comment on an issue.

        Args:
            issue_number: Issue number
            body: Comment body (markdown)
            owner: Repository owner
            repo: Repository name

        Returns:
            Created comment
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.post(
            f"/repos/{repo_path}/issues/{issue_number}/comments",
            json={"body": body},
        )
        return self._parse_comment(data)

    async def update_comment(
        self,
        comment_id: int,
        body: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> GitHubComment:
        """
        Update a comment.

        Args:
            comment_id: Comment ID
            body: New body
            owner: Repository owner
            repo: Repository name

        Returns:
            Updated comment
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.patch(
            f"/repos/{repo_path}/issues/comments/{comment_id}",
            json={"body": body},
        )
        return self._parse_comment(data)

    async def delete_comment(
        self,
        comment_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> None:
        """
        Delete a comment.

        Args:
            comment_id: Comment ID
            owner: Repository owner
            repo: Repository name
        """
        repo_path = self._repo_path(owner, repo)
        await self.client.delete(f"/repos/{repo_path}/issues/comments/{comment_id}")

    # -------------------------------------------------------------------------
    # Label Operations
    # -------------------------------------------------------------------------

    async def list_labels(
        self,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> List[GitHubLabel]:
        """
        List repository labels.

        Args:
            owner: Repository owner
            repo: Repository name

        Returns:
            List of labels
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.paginate(f"/repos/{repo_path}/labels")
        return [self._parse_label(item) for item in data]

    async def add_labels(
        self,
        issue_number: int,
        labels: List[str],
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> List[GitHubLabel]:
        """
        Add labels to an issue.

        Args:
            issue_number: Issue number
            labels: Label names to add
            owner: Repository owner
            repo: Repository name

        Returns:
            Updated labels on issue
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.post(
            f"/repos/{repo_path}/issues/{issue_number}/labels",
            json={"labels": labels},
        )
        return [self._parse_label(item) for item in data]

    async def remove_label(
        self,
        issue_number: int,
        label: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> None:
        """
        Remove a label from an issue.

        Args:
            issue_number: Issue number
            label: Label name to remove
            owner: Repository owner
            repo: Repository name
        """
        repo_path = self._repo_path(owner, repo)
        await self.client.delete(
            f"/repos/{repo_path}/issues/{issue_number}/labels/{label}"
        )

    async def set_labels(
        self,
        issue_number: int,
        labels: List[str],
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> List[GitHubLabel]:
        """
        Set labels on an issue (replaces existing).

        Args:
            issue_number: Issue number
            labels: Label names to set
            owner: Repository owner
            repo: Repository name

        Returns:
            New labels on issue
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.put(
            f"/repos/{repo_path}/issues/{issue_number}/labels",
            json={"labels": labels},
        )
        return [self._parse_label(item) for item in data]

    # -------------------------------------------------------------------------
    # Milestone Operations
    # -------------------------------------------------------------------------

    async def list_milestones(
        self,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        state: str = "open",
        sort: str = "due_on",
        direction: str = "asc",
    ) -> List[GitHubMilestone]:
        """
        List repository milestones.

        Args:
            owner: Repository owner
            repo: Repository name
            state: Filter by state (open, closed, all)
            sort: Sort by (due_on, completeness)
            direction: Sort direction (asc, desc)

        Returns:
            List of milestones
        """
        repo_path = self._repo_path(owner, repo)
        params = {
            "state": state,
            "sort": sort,
            "direction": direction,
        }
        data = await self.client.paginate(
            f"/repos/{repo_path}/milestones", params=params
        )
        return [self._parse_milestone(item) for item in data if item]

    # -------------------------------------------------------------------------
    # Assignee Operations
    # -------------------------------------------------------------------------

    async def add_assignees(
        self,
        issue_number: int,
        assignees: List[str],
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> GitHubIssue:
        """
        Add assignees to an issue.

        Args:
            issue_number: Issue number
            assignees: Assignee logins to add
            owner: Repository owner
            repo: Repository name

        Returns:
            Updated issue
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.post(
            f"/repos/{repo_path}/issues/{issue_number}/assignees",
            json={"assignees": assignees},
        )
        return self._parse_issue(data)

    async def remove_assignees(
        self,
        issue_number: int,
        assignees: List[str],
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> GitHubIssue:
        """
        Remove assignees from an issue.

        Args:
            issue_number: Issue number
            assignees: Assignee logins to remove
            owner: Repository owner
            repo: Repository name

        Returns:
            Updated issue
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.delete(
            f"/repos/{repo_path}/issues/{issue_number}/assignees",
            json={"assignees": assignees},
        )
        return self._parse_issue(data)

    async def check_assignee(
        self,
        assignee: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> bool:
        """
        Check if a user can be assigned to issues.

        Args:
            assignee: User login to check
            owner: Repository owner
            repo: Repository name

        Returns:
            True if user can be assigned
        """
        repo_path = self._repo_path(owner, repo)
        try:
            await self.client.get(f"/repos/{repo_path}/assignees/{assignee}")
            return True
        except Exception:
            return False
