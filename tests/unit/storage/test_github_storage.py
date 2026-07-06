"""
Tests for the GitHub storage provider.

Tests cover:
- Configuration and initialization
- File upload/download operations
- File existence checks
- File listing
- Copy and move operations
- Version history (Git-specific)
"""

import pytest
import pytest_asyncio
from datetime import datetime, timezone
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch

from modules.storage.github import GitHubStorageProvider
from modules.storage.base import StorageObjectRef, UploadResult
from modules.providers.github import (
    GitHub,
    GitHubContentsClient,
    GitHubAPIError,
    ContentType,
)


# =============================================================================
# FIXTURES
# =============================================================================


@pytest.fixture
def mock_github():
    """Create a mocked GitHub client."""
    gh = MagicMock(spec=GitHub)
    gh.contents = MagicMock(spec=GitHubContentsClient)
    gh.close = AsyncMock()
    return gh


@pytest.fixture
def storage_provider():
    """Create a GitHubStorageProvider instance."""
    return GitHubStorageProvider()


@pytest_asyncio.fixture
async def configured_provider(storage_provider, mock_github):
    """Create a configured GitHubStorageProvider."""
    with patch("modules.storage.github.GitHub", return_value=mock_github):
        # Mock get_repository to return default branch
        mock_repo = MagicMock()
        mock_repo.default_branch = "main"
        mock_github.contents.get_repository = AsyncMock(return_value=mock_repo)

        await storage_provider.configure(
            {
                "access_token": "test-token",
                "owner": "test-owner",
                "repo": "test-repo",
            }
        )

        # Replace with our mock
        storage_provider._github = mock_github

    return storage_provider


# =============================================================================
# CONFIGURATION TESTS
# =============================================================================


class TestGitHubStorageConfiguration:
    """Tests for configuration."""

    def test_init_defaults(self, storage_provider):
        """Test default initialization values."""
        assert storage_provider.name == "GitHubStorage"
        assert storage_provider.supports_versioning is True
        assert storage_provider.supports_multipart is False
        assert storage_provider.max_file_size == 100 * 1024 * 1024

    @pytest.mark.asyncio
    async def test_configure_required_fields(self, storage_provider):
        """Test configuration requires access_token, owner, repo."""
        with pytest.raises(ValueError, match="Missing required"):
            await storage_provider.configure({"access_token": "token"})

    @pytest.mark.asyncio
    async def test_configure_success(self, storage_provider, mock_github):
        """Test successful configuration."""
        with patch("modules.storage.github.GitHub", return_value=mock_github):
            mock_repo = MagicMock()
            mock_repo.default_branch = "main"
            mock_github.contents.get_repository = AsyncMock(return_value=mock_repo)

            await storage_provider.configure(
                {
                    "access_token": "token",
                    "owner": "owner",
                    "repo": "repo",
                }
            )

            assert storage_provider.is_configured is True
            assert storage_provider._owner == "owner"
            assert storage_provider._repo == "repo"
            assert storage_provider._branch == "main"

    @pytest.mark.asyncio
    async def test_configure_custom_branch(self, storage_provider, mock_github):
        """Test configuration with custom branch."""
        with patch("modules.storage.github.GitHub", return_value=mock_github):
            await storage_provider.configure(
                {
                    "access_token": "token",
                    "owner": "owner",
                    "repo": "repo",
                    "branch": "develop",
                }
            )

            assert storage_provider._branch == "develop"

    @pytest.mark.asyncio
    async def test_configure_base_path(self, storage_provider, mock_github):
        """Test configuration with base path."""
        with patch("modules.storage.github.GitHub", return_value=mock_github):
            mock_repo = MagicMock()
            mock_repo.default_branch = "main"
            mock_github.contents.get_repository = AsyncMock(return_value=mock_repo)

            await storage_provider.configure(
                {
                    "access_token": "token",
                    "owner": "owner",
                    "repo": "repo",
                    "base_path": "storage/files",
                }
            )

            assert storage_provider._base_path == "storage/files"


# =============================================================================
# PATH HANDLING TESTS
# =============================================================================


class TestPathHandling:
    """Tests for path handling."""

    @pytest.mark.asyncio
    async def test_full_path_no_base(self, configured_provider):
        """Test full path without base path."""
        configured_provider._base_path = ""
        path = configured_provider._full_path("test.txt")
        assert path == "test.txt"

    @pytest.mark.asyncio
    async def test_full_path_with_base(self, configured_provider):
        """Test full path with base path."""
        configured_provider._base_path = "storage"
        path = configured_provider._full_path("test.txt")
        assert path == "storage/test.txt"

    @pytest.mark.asyncio
    async def test_sanitize_key(self, configured_provider):
        """Test key sanitization."""
        # Remove path traversal
        assert ".." not in configured_provider._sanitize_key("../../../etc/passwd")
        # Remove leading slash
        assert configured_provider._sanitize_key("/test.txt") == "test.txt"


# =============================================================================
# UPLOAD TESTS
# =============================================================================


class TestUploadFile:
    """Tests for file upload."""

    @pytest.mark.asyncio
    async def test_upload_success(self, configured_provider, mock_github):
        """Test successful file upload."""
        mock_github.contents.create_or_update_file = AsyncMock(
            return_value={
                "commit": {"sha": "abc123"},
                "content": {
                    "sha": "def456",
                    "html_url": "https://github.com/...",
                    "download_url": "https://raw.githubusercontent.com/...",
                },
            }
        )

        file_data = BytesIO(b"Hello World")
        result = await configured_provider.upload_file(
            file_data, "test.txt", content_type="text/plain"
        )

        assert result.success is True
        assert result.key == "test.txt"
        assert result.size == 11
        assert result.version_id == "abc123"

    @pytest.mark.asyncio
    async def test_upload_with_metadata(self, configured_provider, mock_github):
        """Test upload with custom commit message."""
        mock_github.contents.create_or_update_file = AsyncMock(
            return_value={
                "commit": {"sha": "abc123"},
                "content": {"sha": "def456"},
            }
        )

        file_data = BytesIO(b"Content")
        result = await configured_provider.upload_file(
            file_data,
            "test.txt",
            metadata={"commit_message": "Custom commit message"},
        )

        assert result.success is True
        # Verify custom message was used
        call_args = mock_github.contents.create_or_update_file.call_args
        assert call_args.kwargs["message"] == "Custom commit message"

    @pytest.mark.asyncio
    async def test_upload_failure(self, configured_provider, mock_github):
        """Test upload failure handling."""
        mock_github.contents.create_or_update_file = AsyncMock(
            side_effect=GitHubAPIError("Permission denied", status_code=403)
        )

        file_data = BytesIO(b"Content")
        result = await configured_provider.upload_file(file_data, "test.txt")

        assert result.success is False
        assert "Permission denied" in result.error_message


# =============================================================================
# DOWNLOAD TESTS
# =============================================================================


class TestDownloadFile:
    """Tests for file download."""

    @pytest.mark.asyncio
    async def test_download_success(self, configured_provider, mock_github):
        """Test successful file download."""
        mock_github.contents.get_file_content = AsyncMock(return_value=b"Hello World")

        result = await configured_provider.download_file("test.txt")

        assert result is not None
        assert result.read() == b"Hello World"

    @pytest.mark.asyncio
    async def test_download_not_found(self, configured_provider, mock_github):
        """Test download of non-existent file."""
        mock_github.contents.get_file_content = AsyncMock(
            side_effect=GitHubAPIError("Not found", status_code=404)
        )

        result = await configured_provider.download_file("nonexistent.txt")

        assert result is None


# =============================================================================
# DELETE TESTS
# =============================================================================


class TestDeleteFile:
    """Tests for file deletion."""

    @pytest.mark.asyncio
    async def test_delete_success(self, configured_provider, mock_github):
        """Test successful file deletion."""
        mock_file = MagicMock()
        mock_file.sha = "abc123"
        mock_github.contents.get_file = AsyncMock(return_value=mock_file)
        mock_github.contents.delete_file = AsyncMock(return_value={})

        result = await configured_provider.delete_file("test.txt")

        assert result is True

    @pytest.mark.asyncio
    async def test_delete_not_found(self, configured_provider, mock_github):
        """Test deletion of non-existent file returns True."""
        mock_github.contents.get_file = AsyncMock(
            side_effect=GitHubAPIError("Not found", status_code=404)
        )

        result = await configured_provider.delete_file("nonexistent.txt")

        assert result is True  # Already deleted


# =============================================================================
# FILE EXISTS TESTS
# =============================================================================


class TestFileExists:
    """Tests for file existence check."""

    @pytest.mark.asyncio
    async def test_file_exists_true(self, configured_provider, mock_github):
        """Test file exists returns True."""
        mock_github.contents.file_exists = AsyncMock(return_value=True)

        result = await configured_provider.file_exists("test.txt")

        assert result is True

    @pytest.mark.asyncio
    async def test_file_exists_false(self, configured_provider, mock_github):
        """Test file exists returns False."""
        mock_github.contents.file_exists = AsyncMock(return_value=False)

        result = await configured_provider.file_exists("nonexistent.txt")

        assert result is False


# =============================================================================
# FILE INFO TESTS
# =============================================================================


class TestGetFileInfo:
    """Tests for file info retrieval."""

    @pytest.mark.asyncio
    async def test_get_file_info_success(self, configured_provider, mock_github):
        """Test successful file info retrieval."""
        mock_file = MagicMock()
        mock_file.size = 1024
        mock_file.sha = "abc123"
        mock_file.html_url = "https://github.com/..."
        mock_file.download_url = "https://raw.githubusercontent.com/..."
        mock_file.git_url = "https://api.github.com/..."
        mock_github.contents.get_file = AsyncMock(return_value=mock_file)

        result = await configured_provider.get_file_info("test.txt")

        assert result is not None
        assert result.key == "test.txt"
        assert result.size == 1024
        assert result.etag == "abc123"

    @pytest.mark.asyncio
    async def test_get_file_info_not_found(self, configured_provider, mock_github):
        """Test file info for non-existent file."""
        mock_github.contents.get_file = AsyncMock(
            side_effect=GitHubAPIError("Not found", status_code=404)
        )

        result = await configured_provider.get_file_info("nonexistent.txt")

        assert result is None


# =============================================================================
# LIST FILES TESTS
# =============================================================================


class TestListFiles:
    """Tests for file listing."""

    @pytest.mark.asyncio
    async def test_list_files_success(self, configured_provider, mock_github):
        """Test successful file listing."""
        mock_file1 = MagicMock()
        mock_file1.type = ContentType.FILE
        mock_file1.name = "file1.txt"
        mock_file1.path = "file1.txt"
        mock_file1.size = 100
        mock_file1.sha = "abc"
        mock_file1.html_url = "https://..."

        mock_file2 = MagicMock()
        mock_file2.type = ContentType.FILE
        mock_file2.name = "file2.txt"
        mock_file2.path = "file2.txt"
        mock_file2.size = 200
        mock_file2.sha = "def"
        mock_file2.html_url = "https://..."

        mock_github.contents.get_content = AsyncMock(
            return_value=[mock_file1, mock_file2]
        )

        result = await configured_provider.list_files()

        assert len(result) == 2
        assert result[0].key == "file1.txt"
        assert result[1].key == "file2.txt"

    @pytest.mark.asyncio
    async def test_list_files_empty_directory(self, configured_provider, mock_github):
        """Test listing empty directory."""
        mock_github.contents.get_content = AsyncMock(
            side_effect=GitHubAPIError("Not found", status_code=404)
        )

        result = await configured_provider.list_files()

        assert result == []


# =============================================================================
# COPY/MOVE TESTS
# =============================================================================


class TestCopyMove:
    """Tests for copy and move operations."""

    @pytest.mark.asyncio
    async def test_copy_file_success(self, configured_provider, mock_github):
        """Test successful file copy."""
        # Mock download
        mock_github.contents.get_file_content = AsyncMock(return_value=b"Content")

        # Mock upload
        mock_github.contents.create_or_update_file = AsyncMock(
            return_value={
                "commit": {"sha": "abc"},
                "content": {"sha": "def"},
            }
        )

        result = await configured_provider.copy_file("source.txt", "dest.txt")

        assert result is True

    @pytest.mark.asyncio
    async def test_copy_file_source_not_found(self, configured_provider, mock_github):
        """Test copy when source doesn't exist."""
        mock_github.contents.get_file_content = AsyncMock(
            side_effect=GitHubAPIError("Not found", status_code=404)
        )

        result = await configured_provider.copy_file("nonexistent.txt", "dest.txt")

        assert result is False

    @pytest.mark.asyncio
    async def test_move_file_success(self, configured_provider, mock_github):
        """Test successful file move."""
        # Mock download
        mock_github.contents.get_file_content = AsyncMock(return_value=b"Content")

        # Mock upload
        mock_github.contents.create_or_update_file = AsyncMock(
            return_value={
                "commit": {"sha": "abc"},
                "content": {"sha": "def"},
            }
        )

        # Mock delete
        mock_file = MagicMock()
        mock_file.sha = "abc123"
        mock_github.contents.get_file = AsyncMock(return_value=mock_file)
        mock_github.contents.delete_file = AsyncMock(return_value={})

        result = await configured_provider.move_file("source.txt", "dest.txt")

        assert result is True


# =============================================================================
# PRESIGNED URL TESTS
# =============================================================================


class TestPresignedUrl:
    """Tests for presigned URL generation."""

    @pytest.mark.asyncio
    async def test_get_presigned_url_success(self, configured_provider, mock_github):
        """Test getting presigned URL."""
        mock_file = MagicMock()
        mock_file.download_url = "https://raw.githubusercontent.com/owner/repo/main/test.txt"
        mock_github.contents.get_file = AsyncMock(return_value=mock_file)

        url = await configured_provider.get_presigned_url("test.txt")

        assert url == "https://raw.githubusercontent.com/owner/repo/main/test.txt"

    @pytest.mark.asyncio
    async def test_get_presigned_url_not_found(self, configured_provider, mock_github):
        """Test presigned URL for non-existent file."""
        mock_github.contents.get_file = AsyncMock(
            side_effect=GitHubAPIError("Not found", status_code=404)
        )

        url = await configured_provider.get_presigned_url("nonexistent.txt")

        assert url is None


# =============================================================================
# HEALTH CHECK TESTS
# =============================================================================


class TestHealthCheck:
    """Tests for health check."""

    @pytest.mark.asyncio
    async def test_health_check_success(self, configured_provider, mock_github):
        """Test successful health check."""
        mock_repo = MagicMock()
        mock_github.contents.get_repository = AsyncMock(return_value=mock_repo)

        result = await configured_provider.health_check()

        assert result is True

    @pytest.mark.asyncio
    async def test_health_check_failure(self, configured_provider, mock_github):
        """Test failed health check."""
        mock_github.contents.get_repository = AsyncMock(
            side_effect=Exception("Connection failed")
        )

        result = await configured_provider.health_check()

        assert result is False

    @pytest.mark.asyncio
    async def test_health_check_not_configured(self, storage_provider):
        """Test health check when not configured."""
        result = await storage_provider.health_check()

        assert result is False
