"""
GitHub Provider - Unified API Client

A comprehensive GitHub API client with modular components for issues,
pull requests, contents, and actions. Designed for use across the platform
as both a project management provider and a storage provider.

Usage:
    from modules.providers.github import GitHub

    # Initialize with token and optional default repo
    gh = GitHub(access_token="ghp_...", owner="myorg", repo="myrepo")

    # Issues
    issues = await gh.issues.list_issues()
    issue = await gh.issues.create_issue("Bug report", body="Details...")

    # Pull Requests
    prs = await gh.pull_requests.list_pull_requests()
    pr = await gh.pull_requests.get_pull_request(123)
    await gh.pull_requests.create_review(123, body="LGTM", event="APPROVE")

    # Contents (file storage)
    content = await gh.contents.get_file_text("README.md")
    await gh.contents.create_or_update_file("data.json", '{"key": "value"}', "Update data")

    # Actions
    workflows = await gh.actions.list_workflows()
    await gh.actions.dispatch_workflow(12345, "main", inputs={"env": "prod"})

    # Close when done
    await gh.close()
"""

from .actions import GitHubActionsClient
from .client import (
    GitHubAPIError,
    GitHubClient,
    GitHubClientMixin,
    GitHubRateLimitError,
    parse_datetime,
)
from .contents import GitHubContentsClient
from .issues import GitHubIssuesClient
from .pull_requests import GitHubPullRequestsClient
from .search import GitHubSearchClient
from .types import (
    CodeSearchResult,
    CommitSearchResult,
    Comparison,
    ContentType,
    GitHubComment,
    GitHubCommit,
    GitHubContent,
    GitHubIssue,
    GitHubLabel,
    GitHubMilestone,
    GitHubRepository,
    GitHubUser,
    GitHubWorkflow,
    GitHubWorkflowRun,
    IssueState,
    MergeMethod,
    PRFile,
    PRReview,
    PRReviewComment,
    PRState,
    ReviewState,
    WorkflowRunConclusion,
    WorkflowRunStatus,
)


class GitHub:
    """
    Unified GitHub API client.

    Provides access to all GitHub API modules through a single interface.
    Handles authentication, rate limiting, and connection management.
    """

    def __init__(
        self,
        access_token: str,
        owner: str | None = None,
        repo: str | None = None,
        base_url: str | None = None,
        timeout: float = 30.0,
    ):
        """
        Initialize GitHub client.

        Args:
            access_token: GitHub personal access token or OAuth token
            owner: Default repository owner
            repo: Default repository name
            base_url: Custom API URL (for GitHub Enterprise)
            timeout: Request timeout in seconds
        """
        self._client = GitHubClient(
            access_token=access_token,
            owner=owner,
            repo=repo,
            base_url=base_url,
            timeout=timeout,
        )

        # Module clients
        self._issues: GitHubIssuesClient | None = None
        self._pull_requests: GitHubPullRequestsClient | None = None
        self._contents: GitHubContentsClient | None = None
        self._actions: GitHubActionsClient | None = None
        self._search: GitHubSearchClient | None = None

    @property
    def client(self) -> GitHubClient:
        """Get underlying HTTP client."""
        return self._client

    @property
    def issues(self) -> GitHubIssuesClient:
        """Get issues client."""
        if self._issues is None:
            self._issues = GitHubIssuesClient(self._client)
        return self._issues

    @property
    def pull_requests(self) -> GitHubPullRequestsClient:
        """Get pull requests client."""
        if self._pull_requests is None:
            self._pull_requests = GitHubPullRequestsClient(self._client)
        return self._pull_requests

    @property
    def contents(self) -> GitHubContentsClient:
        """Get contents client."""
        if self._contents is None:
            self._contents = GitHubContentsClient(self._client)
        return self._contents

    @property
    def actions(self) -> GitHubActionsClient:
        """Get actions client."""
        if self._actions is None:
            self._actions = GitHubActionsClient(self._client)
        return self._actions

    @property
    def search(self) -> GitHubSearchClient:
        """Get search client."""
        if self._search is None:
            self._search = GitHubSearchClient(self._client)
        return self._search

    @property
    def rate_limit_remaining(self) -> int | None:
        """Get remaining API rate limit."""
        return self._client.rate_limit_remaining

    @property
    def rate_limit_reset(self):
        """Get rate limit reset time."""
        return self._client.rate_limit_reset

    async def get_rate_limit(self):
        """Get current rate limit status."""
        return await self._client.get_rate_limit()

    async def get_authenticated_user(self):
        """Get the authenticated user's info."""
        return await self._client.get_authenticated_user()

    async def close(self):
        """Close the HTTP client."""
        await self._client.close()

    async def __aenter__(self):
        """Async context manager entry."""
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit."""
        await self.close()


# Convenience exports
__all__ = [
    # Main client
    "GitHub",
    # Module clients
    "GitHubClient",
    "GitHubClientMixin",
    "GitHubIssuesClient",
    "GitHubPullRequestsClient",
    "GitHubContentsClient",
    "GitHubActionsClient",
    "GitHubSearchClient",
    # Errors
    "GitHubAPIError",
    "GitHubRateLimitError",
    # Types
    "GitHubUser",
    "GitHubLabel",
    "GitHubMilestone",
    "GitHubRepository",
    "GitHubIssue",
    "GitHubComment",
    "PullRequest",
    "PRReview",
    "PRReviewComment",
    "PRFile",
    "GitHubContent",
    "GitHubCommit",
    "GitHubWorkflow",
    "GitHubWorkflowRun",
    # Search types
    "CodeSearchResult",
    "CommitSearchResult",
    "Comparison",
    # Enums
    "IssueState",
    "PRState",
    "ReviewState",
    "MergeMethod",
    "ContentType",
    "WorkflowRunStatus",
    "WorkflowRunConclusion",
    # Utilities
    "parse_datetime",
]
