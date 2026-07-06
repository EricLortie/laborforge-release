"""
Tests for the unified GitHub provider.

Tests cover:
- GitHubClient (auth, rate limiting, pagination)
- GitHubIssuesClient (issue CRUD, comments, labels)
- GitHubPullRequestsClient (PR operations, reviews, merge)
- GitHubContentsClient (file operations)
- GitHubActionsClient (workflow dispatch)
- GitHub unified client facade
"""

import pytest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch
import httpx

from modules.providers.github import (
    GitHub,
    GitHubClient,
    GitHubAPIError,
    GitHubRateLimitError,
    GitHubIssuesClient,
    GitHubPullRequestsClient,
    GitHubContentsClient,
    GitHubActionsClient,
    IssueState,
    PRState,
    ReviewState,
    MergeMethod,
    ContentType,
    parse_datetime,
)


# =============================================================================
# FIXTURES
# =============================================================================


@pytest.fixture
def mock_httpx_client():
    """Create a mock httpx async client."""
    client = AsyncMock(spec=httpx.AsyncClient)
    return client


@pytest.fixture
def github_client(mock_httpx_client):
    """Create a GitHubClient with mocked HTTP client."""
    client = GitHubClient(
        access_token="test-token",
        owner="test-owner",
        repo="test-repo",
    )
    client._client = mock_httpx_client
    return client


@pytest.fixture
def issues_client(github_client):
    """Create a GitHubIssuesClient."""
    return GitHubIssuesClient(github_client)


@pytest.fixture
def pr_client(github_client):
    """Create a GitHubPullRequestsClient."""
    return GitHubPullRequestsClient(github_client)


@pytest.fixture
def contents_client(github_client):
    """Create a GitHubContentsClient."""
    return GitHubContentsClient(github_client)


@pytest.fixture
def actions_client(github_client):
    """Create a GitHubActionsClient."""
    return GitHubActionsClient(github_client)


def mock_response(status_code=200, json_data=None, headers=None, text=""):
    """Create a mock httpx response."""
    response = MagicMock(spec=httpx.Response)
    response.status_code = status_code
    response.json.return_value = json_data or {}
    response.text = text
    response.headers = headers or {
        "X-RateLimit-Limit": "5000",
        "X-RateLimit-Remaining": "4999",
        "X-RateLimit-Reset": "1609459200",
    }
    return response


# =============================================================================
# UTILITY TESTS
# =============================================================================


class TestParseDateTime:
    """Tests for parse_datetime utility."""

    def test_parse_iso_format(self):
        """Test parsing ISO 8601 datetime."""
        result = parse_datetime("2024-01-15T12:30:00Z")
        assert result is not None
        assert result.year == 2024
        assert result.month == 1
        assert result.day == 15

    def test_parse_none(self):
        """Test parsing None returns None."""
        assert parse_datetime(None) is None

    def test_parse_empty_string(self):
        """Test parsing empty string returns None."""
        assert parse_datetime("") is None


# =============================================================================
# GITHUB CLIENT TESTS
# =============================================================================


class TestGitHubClient:
    """Tests for base GitHubClient."""

    def test_init(self):
        """Test client initialization."""
        client = GitHubClient(
            access_token="token",
            owner="owner",
            repo="repo",
        )
        assert client.access_token == "token"
        assert client.default_owner == "owner"
        assert client.default_repo == "repo"
        assert client.base_url == "https://api.github.com"

    def test_init_custom_base_url(self):
        """Test client with custom base URL (GitHub Enterprise)."""
        client = GitHubClient(
            access_token="token",
            base_url="https://github.example.com/api/v3",
        )
        assert client.base_url == "https://github.example.com/api/v3"

    def test_get_repo_path(self):
        """Test repository path generation."""
        client = GitHubClient(
            access_token="token",
            owner="myorg",
            repo="myrepo",
        )
        assert client.get_repo_path() == "myorg/myrepo"
        assert client.get_repo_path("other", "repo") == "other/repo"

    def test_get_repo_path_missing_raises(self):
        """Test missing repo path raises error."""
        client = GitHubClient(access_token="token")
        with pytest.raises(ValueError, match="required"):
            client.get_repo_path()

    @pytest.mark.asyncio
    async def test_request_success(self, github_client, mock_httpx_client):
        """Test successful API request."""
        mock_httpx_client.request.return_value = mock_response(
            200, {"id": 1, "name": "test"}
        )

        result = await github_client.request("GET", "/test")

        assert result == {"id": 1, "name": "test"}
        mock_httpx_client.request.assert_called_once()

    @pytest.mark.asyncio
    async def test_request_rate_limit_tracking(self, github_client, mock_httpx_client):
        """Test rate limit headers are tracked."""
        mock_httpx_client.request.return_value = mock_response(
            200,
            {"data": "test"},
            headers={
                "X-RateLimit-Limit": "5000",
                "X-RateLimit-Remaining": "4500",
                "X-RateLimit-Reset": "1609459200",
            },
        )

        await github_client.request("GET", "/test")

        assert github_client._rate_limit == 5000
        assert github_client._rate_remaining == 4500

    @pytest.mark.asyncio
    async def test_request_rate_limit_exceeded(self, github_client, mock_httpx_client):
        """Test rate limit exceeded raises error."""
        mock_httpx_client.request.return_value = mock_response(
            403,
            {"message": "Rate limit exceeded"},
            headers={
                "X-RateLimit-Remaining": "0",
                "X-RateLimit-Reset": "1609459200",
            },
        )
        github_client._rate_remaining = 0

        with pytest.raises(GitHubRateLimitError):
            await github_client.request("GET", "/test")

    @pytest.mark.asyncio
    async def test_request_api_error(self, github_client, mock_httpx_client):
        """Test API error raises GitHubAPIError."""
        mock_httpx_client.request.return_value = mock_response(
            404, {"message": "Not Found"}
        )

        with pytest.raises(GitHubAPIError) as exc_info:
            await github_client.request("GET", "/test")

        assert exc_info.value.status_code == 404

    @pytest.mark.asyncio
    async def test_request_204_no_content(self, github_client, mock_httpx_client):
        """Test 204 No Content returns None."""
        mock_httpx_client.request.return_value = mock_response(204)

        result = await github_client.request("DELETE", "/test")
        assert result is None

    @pytest.mark.asyncio
    async def test_paginate(self, github_client, mock_httpx_client):
        """Test pagination combines multiple pages."""
        # First page
        page1_response = mock_response(200, [{"id": 1}, {"id": 2}])
        # Second page (less than per_page, so last page)
        page2_response = mock_response(200, [{"id": 3}])

        mock_httpx_client.request.side_effect = [page1_response, page2_response]

        result = await github_client.paginate("/items", per_page=2)

        assert len(result) == 3
        assert result[0]["id"] == 1
        assert result[2]["id"] == 3


# =============================================================================
# ISSUES CLIENT TESTS
# =============================================================================


class TestGitHubIssuesClient:
    """Tests for GitHubIssuesClient."""

    @pytest.mark.asyncio
    async def test_list_issues(self, issues_client, mock_httpx_client):
        """Test listing issues."""
        mock_httpx_client.request.return_value = mock_response(
            200,
            [
                {
                    "id": 1,
                    "number": 1,
                    "title": "Bug report",
                    "body": "Description",
                    "state": "open",
                    "user": {"id": 100, "login": "testuser"},
                    "labels": [],
                    "assignees": [],
                },
            ],
        )

        issues = await issues_client.list_issues()

        assert len(issues) == 1
        assert issues[0].number == 1
        assert issues[0].title == "Bug report"
        assert issues[0].state == IssueState.OPEN

    @pytest.mark.asyncio
    async def test_list_issues_filters_prs(self, issues_client, mock_httpx_client):
        """Test that PRs are filtered out from issues list."""
        mock_httpx_client.request.return_value = mock_response(
            200,
            [
                {
                    "id": 1,
                    "number": 1,
                    "title": "Issue",
                    "state": "open",
                    "user": {"id": 100, "login": "testuser"},
                    "labels": [],
                    "assignees": [],
                },
                {
                    "id": 2,
                    "number": 2,
                    "title": "PR",
                    "state": "open",
                    "user": {"id": 100, "login": "testuser"},
                    "labels": [],
                    "assignees": [],
                    "pull_request": {"url": "..."},  # This marks it as a PR
                },
            ],
        )

        issues = await issues_client.list_issues()

        assert len(issues) == 1
        assert issues[0].title == "Issue"

    @pytest.mark.asyncio
    async def test_get_issue(self, issues_client, mock_httpx_client):
        """Test getting a single issue."""
        mock_httpx_client.request.return_value = mock_response(
            200,
            {
                "id": 1,
                "number": 42,
                "title": "Test issue",
                "body": "Body text",
                "state": "open",
                "user": {"id": 100, "login": "testuser"},
                "labels": [{"id": 1, "name": "bug", "color": "d73a4a"}],
                "assignees": [],
            },
        )

        issue = await issues_client.get_issue(42)

        assert issue.number == 42
        assert issue.title == "Test issue"
        assert len(issue.labels) == 1
        assert issue.labels[0].name == "bug"

    @pytest.mark.asyncio
    async def test_create_issue(self, issues_client, mock_httpx_client):
        """Test creating an issue."""
        mock_httpx_client.request.return_value = mock_response(
            201,
            {
                "id": 1,
                "number": 100,
                "title": "New issue",
                "body": "Description",
                "state": "open",
                "user": {"id": 100, "login": "testuser"},
                "labels": [],
                "assignees": [],
            },
        )

        issue = await issues_client.create_issue(
            title="New issue",
            body="Description",
        )

        assert issue.number == 100
        assert issue.title == "New issue"

    @pytest.mark.asyncio
    async def test_close_issue(self, issues_client, mock_httpx_client):
        """Test closing an issue."""
        mock_httpx_client.request.return_value = mock_response(
            200,
            {
                "id": 1,
                "number": 42,
                "title": "Test",
                "state": "closed",
                "state_reason": "completed",
                "user": {"id": 100, "login": "testuser"},
                "labels": [],
                "assignees": [],
            },
        )

        issue = await issues_client.close_issue(42)

        assert issue.state == IssueState.CLOSED

    @pytest.mark.asyncio
    async def test_create_comment(self, issues_client, mock_httpx_client):
        """Test creating a comment."""
        mock_httpx_client.request.return_value = mock_response(
            201,
            {
                "id": 1,
                "body": "Test comment",
                "user": {"id": 100, "login": "testuser"},
                "created_at": "2024-01-15T12:00:00Z",
            },
        )

        comment = await issues_client.create_comment(42, "Test comment")

        assert comment.body == "Test comment"
        assert comment.id == 1


# =============================================================================
# PULL REQUESTS CLIENT TESTS
# =============================================================================


class TestGitHubPullRequestsClient:
    """Tests for GitHubPullRequestsClient."""

    @pytest.mark.asyncio
    async def test_list_pull_requests(self, pr_client, mock_httpx_client):
        """Test listing PRs."""
        mock_httpx_client.request.return_value = mock_response(
            200,
            [
                {
                    "id": 1,
                    "number": 1,
                    "title": "Feature PR",
                    "state": "open",
                    "draft": False,
                    "head": {"ref": "feature", "sha": "abc123"},
                    "base": {"ref": "main", "sha": "def456"},
                    "user": {"id": 100, "login": "testuser"},
                    "labels": [],
                    "assignees": [],
                    "requested_reviewers": [],
                },
            ],
        )

        prs = await pr_client.list_pull_requests()

        assert len(prs) == 1
        assert prs[0].number == 1
        assert prs[0].state == PRState.OPEN
        assert prs[0].head_ref == "feature"

    @pytest.mark.asyncio
    async def test_get_pull_request(self, pr_client, mock_httpx_client):
        """Test getting a PR."""
        mock_httpx_client.request.return_value = mock_response(
            200,
            {
                "id": 1,
                "number": 42,
                "title": "Test PR",
                "body": "Description",
                "state": "open",
                "draft": True,
                "merged": False,
                "mergeable": True,
                "head": {"ref": "feature", "sha": "abc123"},
                "base": {"ref": "main", "sha": "def456"},
                "user": {"id": 100, "login": "testuser"},
                "labels": [],
                "assignees": [],
                "requested_reviewers": [],
                "additions": 100,
                "deletions": 50,
                "changed_files": 5,
            },
        )

        pr = await pr_client.get_pull_request(42)

        assert pr.number == 42
        assert pr.draft is True
        assert pr.additions == 100

    @pytest.mark.asyncio
    async def test_create_pull_request(self, pr_client, mock_httpx_client):
        """Test creating a PR."""
        mock_httpx_client.request.return_value = mock_response(
            201,
            {
                "id": 1,
                "number": 100,
                "title": "New PR",
                "state": "open",
                "draft": False,
                "head": {"ref": "feature", "sha": "abc123"},
                "base": {"ref": "main", "sha": "def456"},
                "user": {"id": 100, "login": "testuser"},
                "labels": [],
                "assignees": [],
                "requested_reviewers": [],
            },
        )

        pr = await pr_client.create_pull_request(
            title="New PR",
            head="feature",
            base="main",
        )

        assert pr.number == 100

    @pytest.mark.asyncio
    async def test_create_review(self, pr_client, mock_httpx_client):
        """Test creating a review."""
        mock_httpx_client.request.return_value = mock_response(
            200,
            {
                "id": 1,
                "state": "APPROVED",
                "body": "LGTM",
                "user": {"id": 100, "login": "reviewer"},
                "submitted_at": "2024-01-15T12:00:00Z",
            },
        )

        review = await pr_client.create_review(
            42,
            body="LGTM",
            event=ReviewState.APPROVED,
        )

        assert review.state == ReviewState.APPROVED
        assert review.body == "LGTM"

    @pytest.mark.asyncio
    async def test_merge_pull_request(self, pr_client, mock_httpx_client):
        """Test merging a PR."""
        mock_httpx_client.request.return_value = mock_response(
            200,
            {
                "sha": "abc123",
                "merged": True,
                "message": "Pull Request successfully merged",
            },
        )

        result = await pr_client.merge_pull_request(
            42,
            merge_method=MergeMethod.SQUASH,
        )

        assert result["merged"] is True

    @pytest.mark.asyncio
    async def test_list_files(self, pr_client, mock_httpx_client):
        """Test listing PR files."""
        mock_httpx_client.request.return_value = mock_response(
            200,
            [
                {
                    "filename": "src/main.py",
                    "status": "modified",
                    "additions": 10,
                    "deletions": 5,
                    "changes": 15,
                    "patch": "@@ -1,5 +1,10 @@",
                },
            ],
        )

        files = await pr_client.list_files(42)

        assert len(files) == 1
        assert files[0].filename == "src/main.py"
        assert files[0].additions == 10


# =============================================================================
# CONTENTS CLIENT TESTS
# =============================================================================


class TestGitHubContentsClient:
    """Tests for GitHubContentsClient."""

    @pytest.mark.asyncio
    async def test_get_file(self, contents_client, mock_httpx_client):
        """Test getting a file."""
        import base64

        content = base64.b64encode(b"Hello World").decode()
        mock_httpx_client.request.return_value = mock_response(
            200,
            {
                "type": "file",
                "name": "test.txt",
                "path": "test.txt",
                "sha": "abc123",
                "size": 11,
                "content": content,
                "encoding": "base64",
            },
        )

        file = await contents_client.get_file("test.txt")

        assert file.name == "test.txt"
        assert file.type == ContentType.FILE

    @pytest.mark.asyncio
    async def test_get_file_content(self, contents_client, mock_httpx_client):
        """Test getting decoded file content."""
        import base64

        content = base64.b64encode(b"Hello World").decode()
        mock_httpx_client.request.return_value = mock_response(
            200,
            {
                "type": "file",
                "name": "test.txt",
                "path": "test.txt",
                "sha": "abc123",
                "size": 11,
                "content": content,
                "encoding": "base64",
            },
        )

        content = await contents_client.get_file_content("test.txt")

        assert content == b"Hello World"

    @pytest.mark.asyncio
    async def test_list_directory(self, contents_client, mock_httpx_client):
        """Test listing directory contents."""
        mock_httpx_client.request.return_value = mock_response(
            200,
            [
                {
                    "type": "file",
                    "name": "file1.txt",
                    "path": "src/file1.txt",
                    "sha": "abc",
                },
                {
                    "type": "dir",
                    "name": "subdir",
                    "path": "src/subdir",
                    "sha": "def",
                },
            ],
        )

        contents = await contents_client.list_directory("src")

        assert len(contents) == 2

    @pytest.mark.asyncio
    async def test_file_exists_true(self, contents_client, mock_httpx_client):
        """Test file exists check - true."""
        mock_httpx_client.request.return_value = mock_response(
            200,
            {"type": "file", "name": "test.txt", "path": "test.txt"},
        )

        exists = await contents_client.file_exists("test.txt")
        assert exists is True

    @pytest.mark.asyncio
    async def test_file_exists_false(self, contents_client, mock_httpx_client):
        """Test file exists check - false."""
        mock_httpx_client.request.side_effect = GitHubAPIError("Not found", 404)

        exists = await contents_client.file_exists("nonexistent.txt")
        assert exists is False


# =============================================================================
# ACTIONS CLIENT TESTS
# =============================================================================


class TestGitHubActionsClient:
    """Tests for GitHubActionsClient."""

    @pytest.mark.asyncio
    async def test_list_workflows(self, actions_client, mock_httpx_client):
        """Test listing workflows."""
        mock_httpx_client.request.return_value = mock_response(
            200,
            {
                "total_count": 2,
                "workflows": [
                    {
                        "id": 1,
                        "name": "CI",
                        "path": ".github/workflows/ci.yml",
                        "state": "active",
                    },
                    {
                        "id": 2,
                        "name": "Deploy",
                        "path": ".github/workflows/deploy.yml",
                        "state": "active",
                    },
                ],
            },
        )

        workflows = await actions_client.list_workflows()

        assert len(workflows) == 2
        assert workflows[0].name == "CI"

    @pytest.mark.asyncio
    async def test_dispatch_workflow(self, actions_client, mock_httpx_client):
        """Test dispatching a workflow."""
        mock_httpx_client.request.return_value = mock_response(204)

        result = await actions_client.dispatch_workflow(
            1,
            ref="main",
            inputs={"environment": "production"},
        )

        assert result is True

    @pytest.mark.asyncio
    async def test_list_workflow_runs(self, actions_client, mock_httpx_client):
        """Test listing workflow runs."""
        mock_httpx_client.request.return_value = mock_response(
            200,
            {
                "total_count": 1,
                "workflow_runs": [
                    {
                        "id": 100,
                        "name": "CI",
                        "head_branch": "main",
                        "status": "completed",
                        "conclusion": "success",
                    },
                ],
            },
        )

        runs = await actions_client.list_workflow_runs()

        assert len(runs) == 1
        assert runs[0].id == 100


# =============================================================================
# UNIFIED CLIENT TESTS
# =============================================================================


class TestGitHubUnifiedClient:
    """Tests for the unified GitHub client facade."""

    def test_init(self):
        """Test unified client initialization."""
        gh = GitHub(
            access_token="token",
            owner="owner",
            repo="repo",
        )

        assert gh._client.access_token == "token"
        assert gh._client.default_owner == "owner"

    def test_lazy_module_loading(self):
        """Test that module clients are created lazily."""
        gh = GitHub(access_token="token")

        # Initially None
        assert gh._issues is None
        assert gh._pull_requests is None

        # Accessed creates them
        _ = gh.issues
        _ = gh.pull_requests

        assert gh._issues is not None
        assert gh._pull_requests is not None

    def test_rate_limit_properties(self):
        """Test rate limit property access."""
        gh = GitHub(access_token="token")
        gh._client._rate_remaining = 4500

        assert gh.rate_limit_remaining == 4500

    @pytest.mark.asyncio
    async def test_context_manager(self):
        """Test async context manager."""
        async with GitHub(access_token="token") as gh:
            assert gh._client is not None

        # After exit, client should be closed
        assert gh._client._client is None


# =============================================================================
# ERROR HANDLING TESTS
# =============================================================================


class TestErrorHandling:
    """Tests for error handling."""

    def test_github_api_error(self):
        """Test GitHubAPIError properties."""
        error = GitHubAPIError(
            "Not found",
            status_code=404,
            response_body='{"message": "Not Found"}',
        )

        assert error.status_code == 404
        assert "Not found" in str(error)

    def test_github_rate_limit_error(self):
        """Test GitHubRateLimitError properties."""
        reset_time = datetime(2024, 1, 15, 12, 0, 0, tzinfo=timezone.utc)
        error = GitHubRateLimitError(
            "Rate limit exceeded",
            reset_at=reset_time,
            remaining=0,
            limit=5000,
        )

        assert error.remaining == 0
        assert error.limit == 5000
        assert error.reset_at == reset_time
