"""
Tests for the GitHub Search module.

Tests cover:
- Code search with various filters
- Commit search with date filters
- Issue search with state/type filters
- Repository search
- Compare and diff operations
"""

import pytest
from unittest.mock import AsyncMock, MagicMock
import httpx

from modules.providers.github import (
    GitHub,
    GitHubClient,
    GitHubSearchClient,
    GitHubContentsClient,
    CodeSearchResult,
    CommitSearchResult,
    Comparison,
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
def search_client(github_client):
    """Create a GitHubSearchClient."""
    return GitHubSearchClient(github_client)


@pytest.fixture
def contents_client(github_client):
    """Create a GitHubContentsClient."""
    return GitHubContentsClient(github_client)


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
# SEARCH CLIENT TESTS
# =============================================================================


class TestCodeSearch:
    """Tests for code search functionality."""

    @pytest.mark.asyncio
    async def test_search_code_basic(self, search_client, mock_httpx_client):
        """Test basic code search."""
        mock_httpx_client.request.return_value = mock_response(
            json_data={
                "total_count": 2,
                "incomplete_results": False,
                "items": [
                    {
                        "name": "test.py",
                        "path": "src/test.py",
                        "sha": "abc123",
                        "html_url": "https://github.com/test/repo/blob/main/src/test.py",
                        "repository": {
                            "id": 1,
                            "name": "repo",
                            "full_name": "test/repo",
                        },
                        "score": 1.0,
                    },
                    {
                        "name": "test2.py",
                        "path": "src/test2.py",
                        "sha": "def456",
                        "html_url": "https://github.com/test/repo/blob/main/src/test2.py",
                        "repository": {
                            "id": 1,
                            "name": "repo",
                            "full_name": "test/repo",
                        },
                        "score": 0.8,
                    },
                ],
            }
        )

        result = await search_client.search_code("def authenticate")

        assert result["total_count"] == 2
        assert len(result["items"]) == 2
        assert isinstance(result["items"][0], CodeSearchResult)
        assert result["items"][0].name == "test.py"
        assert result["items"][0].path == "src/test.py"

    @pytest.mark.asyncio
    async def test_search_code_with_filters(self, search_client, mock_httpx_client):
        """Test code search with path and extension filters."""
        mock_httpx_client.request.return_value = mock_response(
            json_data={
                "total_count": 1,
                "incomplete_results": False,
                "items": [
                    {
                        "name": "utils.py",
                        "path": "src/utils.py",
                        "sha": "abc123",
                        "score": 1.0,
                    }
                ],
            }
        )

        result = await search_client.search_code(
            query="authenticate",
            path="src/",
            extension="py",
            language="python",
        )

        assert result["total_count"] == 1
        # Verify the query included the filters
        call_args = mock_httpx_client.request.call_args
        params = call_args.kwargs.get("params", {})
        assert "path:src/" in params["q"]
        assert "extension:py" in params["q"]
        assert "language:python" in params["q"]


class TestCommitSearch:
    """Tests for commit search functionality."""

    @pytest.mark.asyncio
    async def test_search_commits_basic(self, search_client, mock_httpx_client):
        """Test basic commit search."""
        mock_httpx_client.request.return_value = mock_response(
            json_data={
                "total_count": 1,
                "incomplete_results": False,
                "items": [
                    {
                        "sha": "abc123def456",
                        "commit": {
                            "message": "Fix authentication bug",
                            "author": {"date": "2024-01-15T10:00:00Z"},
                        },
                        "html_url": "https://github.com/test/repo/commit/abc123def456",
                        "author": {"id": 1, "login": "testuser"},
                        "score": 1.0,
                    }
                ],
            }
        )

        result = await search_client.search_commits("fix authentication")

        assert result["total_count"] == 1
        assert len(result["items"]) == 1
        assert isinstance(result["items"][0], CommitSearchResult)
        assert result["items"][0].sha == "abc123def456"
        assert "Fix authentication bug" in result["items"][0].commit_message

    @pytest.mark.asyncio
    async def test_search_commits_with_author(self, search_client, mock_httpx_client):
        """Test commit search filtered by author."""
        mock_httpx_client.request.return_value = mock_response(
            json_data={
                "total_count": 0,
                "incomplete_results": False,
                "items": [],
            }
        )

        result = await search_client.search_commits(
            query="bug fix",
            author="testuser",
            author_date=">2024-01-01",
        )

        assert result["total_count"] == 0
        # Verify query included author filter
        call_args = mock_httpx_client.request.call_args
        params = call_args.kwargs.get("params", {})
        assert "author:testuser" in params["q"]
        assert "author-date:>2024-01-01" in params["q"]


class TestIssueSearch:
    """Tests for issue/PR search functionality."""

    @pytest.mark.asyncio
    async def test_search_issues_basic(self, search_client, mock_httpx_client):
        """Test basic issue search."""
        mock_httpx_client.request.return_value = mock_response(
            json_data={
                "total_count": 1,
                "incomplete_results": False,
                "items": [
                    {
                        "id": 1,
                        "number": 42,
                        "title": "Bug report",
                        "body": "Description",
                        "state": "open",
                        "user": {"id": 1, "login": "testuser"},
                    }
                ],
            }
        )

        result = await search_client.search_issues("bug")

        assert result["total_count"] == 1
        assert len(result["items"]) == 1
        assert result["items"][0].number == 42

    @pytest.mark.asyncio
    async def test_search_issues_filter_prs(self, search_client, mock_httpx_client):
        """Test issue search filtering to only PRs."""
        mock_httpx_client.request.return_value = mock_response(
            json_data={
                "total_count": 0,
                "incomplete_results": False,
                "items": [],
            }
        )

        await search_client.search_issues(
            query="feature",
            issue_type="pr",
            state="open",
        )

        call_args = mock_httpx_client.request.call_args
        params = call_args.kwargs.get("params", {})
        assert "type:pr" in params["q"]
        assert "state:open" in params["q"]


class TestRepositorySearch:
    """Tests for repository search functionality."""

    @pytest.mark.asyncio
    async def test_search_repositories(self, search_client, mock_httpx_client):
        """Test repository search."""
        mock_httpx_client.request.return_value = mock_response(
            json_data={
                "total_count": 1,
                "incomplete_results": False,
                "items": [
                    {
                        "id": 1,
                        "name": "laborforge",
                        "full_name": "test/laborforge",
                        "description": "AI Platform",
                        "private": False,
                        "fork": False,
                    }
                ],
            }
        )

        result = await search_client.search_repositories(
            query="AI platform",
            language="python",
            stars=">100",
        )

        assert result["total_count"] == 1
        assert result["items"][0].name == "laborforge"


# =============================================================================
# COMPARE/DIFF TESTS
# =============================================================================


class TestCompareOperations:
    """Tests for compare and diff operations."""

    @pytest.mark.asyncio
    async def test_compare_branches(self, contents_client, mock_httpx_client):
        """Test comparing two branches."""
        mock_httpx_client.request.return_value = mock_response(
            json_data={
                "status": "ahead",
                "ahead_by": 5,
                "behind_by": 0,
                "total_commits": 5,
                "base_commit": {
                    "sha": "base123",
                    "commit": {"message": "Base commit"},
                },
                "merge_base_commit": {
                    "sha": "merge123",
                    "commit": {"message": "Merge base"},
                },
                "commits": [
                    {"sha": "commit1", "commit": {"message": "Commit 1"}},
                    {"sha": "commit2", "commit": {"message": "Commit 2"}},
                ],
                "files": [
                    {
                        "filename": "src/test.py",
                        "status": "modified",
                        "additions": 10,
                        "deletions": 5,
                        "changes": 15,
                    }
                ],
            }
        )

        result = await contents_client.compare("main", "feature-branch")

        assert isinstance(result, Comparison)
        assert result.status == "ahead"
        assert result.ahead_by == 5
        assert result.behind_by == 0
        assert result.total_commits == 5
        assert len(result.commits) == 2
        assert len(result.files) == 1
        assert result.files[0].filename == "src/test.py"

    @pytest.mark.asyncio
    async def test_get_diff(self, contents_client, mock_httpx_client):
        """Test getting unified diff between refs."""
        diff_content = """diff --git a/src/test.py b/src/test.py
index 1234567..abcdefg 100644
--- a/src/test.py
+++ b/src/test.py
@@ -1,5 +1,6 @@
 def main():
-    print("hello")
+    print("Hello, world!")
"""
        mock_httpx_client.request.return_value = mock_response(
            json_data=None,
            text=diff_content,
        )

        result = await contents_client.get_diff("main", "feature-branch")

        assert isinstance(result, str)
        # Verify diff format headers
        mock_httpx_client.request.assert_called_once()
        call_args = mock_httpx_client.request.call_args
        assert call_args.kwargs.get("headers", {}).get("Accept") == "application/vnd.github.diff"

    @pytest.mark.asyncio
    async def test_get_merge_status(self, contents_client, mock_httpx_client):
        """Test checking merge status."""
        mock_httpx_client.request.return_value = mock_response(
            json_data={
                "status": "ahead",
                "ahead_by": 3,
                "behind_by": 0,
                "total_commits": 3,
                "files": [{"filename": "test.py", "status": "modified", "additions": 5, "deletions": 2, "changes": 7}],
            }
        )

        result = await contents_client.get_merge_status("main", "feature-branch")

        assert result["mergeable"] is True
        assert result["status"] == "ahead"
        assert result["ahead_by"] == 3
        assert result["files_changed"] == 1


# =============================================================================
# TYPE TESTS
# =============================================================================


class TestSearchTypes:
    """Tests for search result types."""

    def test_code_search_result_from_api(self):
        """Test CodeSearchResult parsing."""
        data = {
            "name": "utils.py",
            "path": "src/utils.py",
            "sha": "abc123",
            "html_url": "https://github.com/test/repo/blob/main/src/utils.py",
            "repository": {
                "id": 1,
                "name": "repo",
                "full_name": "test/repo",
            },
            "score": 0.95,
            "text_matches": [{"fragment": "def authenticate"}],
        }

        result = CodeSearchResult.from_api(data)

        assert result.name == "utils.py"
        assert result.path == "src/utils.py"
        assert result.sha == "abc123"
        assert result.score == 0.95
        assert result.repository.name == "repo"
        assert len(result.text_matches) == 1

    def test_comparison_from_api(self):
        """Test Comparison parsing."""
        data = {
            "status": "diverged",
            "ahead_by": 2,
            "behind_by": 3,
            "total_commits": 5,
            "commits": [],
            "files": [],
        }

        result = Comparison.from_api(data)

        assert result.status == "diverged"
        assert result.ahead_by == 2
        assert result.behind_by == 3
        assert result.total_commits == 5

    def test_code_search_result_to_dict(self):
        """Test CodeSearchResult serialization."""
        result = CodeSearchResult(
            name="test.py",
            path="src/test.py",
            sha="abc123",
            score=1.0,
        )

        data = result.to_dict()

        assert data["name"] == "test.py"
        assert data["path"] == "src/test.py"
        assert data["sha"] == "abc123"
        assert data["score"] == 1.0
