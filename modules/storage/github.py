"""
GitHub Storage Provider

Storage provider implementation using GitHub repositories as a file storage backend.
Uses the unified GitHub provider from modules/providers/github.

Features:
- Store files in GitHub repositories with commit history
- Automatic branching and commit messages
- Full file versioning via Git history
- Support for large files via Git LFS (where configured)
"""

import io
import logging
from datetime import datetime, timezone
from typing import Any, BinaryIO, Dict, List, Optional

from modules.providers.github import GitHub, GitHubAPIError
from modules.storage.base import BaseStorageProvider, StorageObjectRef, UploadResult

logger = logging.getLogger(__name__)


class GitHubStorageProvider(BaseStorageProvider):
    """
    Storage provider using GitHub repository contents API.

    Files are stored in a GitHub repository with full version history.
    Each upload creates a commit, providing audit trail and rollback capabilities.
    """

    def __init__(self):
        super().__init__()
        self.name = "GitHubStorage"

        # GitHub-specific capabilities
        self.supports_multipart = False  # GitHub doesn't support multipart
        self.supports_versioning = True  # Git provides versioning
        self.max_file_size = 100 * 1024 * 1024  # 100MB GitHub limit
        self.supports_encryption = False  # Encryption at rest depends on GitHub
        self.supports_compression = False

        # GitHub client and config
        self._github: Optional[GitHub] = None
        self._owner: Optional[str] = None
        self._repo: Optional[str] = None
        self._branch: Optional[str] = None
        self._base_path: str = ""
        self._committer: Optional[Dict[str, str]] = None

    async def configure(self, config: Dict[str, Any]) -> None:
        """
        Configure the GitHub storage provider.

        Required config:
            access_token: GitHub personal access token
            owner: Repository owner (user or organization)
            repo: Repository name

        Optional config:
            branch: Branch to use (default: repository default branch)
            base_path: Base path prefix for all files (default: "")
            committer_name: Name for commits (default: "LaborForge Storage")
            committer_email: Email for commits (default: "storage@laborforge.ai")
        """
        self.config = config
        self._validate_config(["access_token", "owner", "repo"])

        self._owner = config["owner"]
        self._repo = config["repo"]
        self._branch = config.get("branch")
        self._base_path = config.get("base_path", "").strip("/")

        self._committer = {
            "name": config.get("committer_name", "LaborForge Storage"),
            "email": config.get("committer_email", "storage@laborforge.ai"),
        }

        # Initialize GitHub client
        self._github = GitHub(
            access_token=config["access_token"],
            owner=self._owner,
            repo=self._repo,
        )

        # Get default branch if not specified
        if not self._branch:
            repo_info = await self._github.contents.get_repository()
            self._branch = repo_info.default_branch

        self.is_configured = True
        logger.info(
            f"GitHub storage configured: {self._owner}/{self._repo}@{self._branch}"
        )

    def _full_path(self, key: str) -> str:
        """Get full path including base_path prefix."""
        key = self._sanitize_key(key)
        if self._base_path:
            return f"{self._base_path}/{key}"
        return key

    async def upload_file(
        self,
        file_data: BinaryIO,
        key: str,
        content_type: str = None,
        metadata: Dict[str, str] = None,
    ) -> UploadResult:
        """
        Upload a file to GitHub repository.

        Creates a commit with the file content.
        """
        self._start_operation()

        try:
            full_path = self._full_path(key)
            content = file_data.read()

            if isinstance(content, str):
                content = content.encode("utf-8")

            # Generate commit message
            message = f"Upload {key}"
            if metadata and metadata.get("commit_message"):
                message = metadata["commit_message"]

            # Create or update file
            result = await self._github.contents.create_or_update_file(
                path=full_path,
                content=content,
                message=message,
                branch=self._branch,
                committer=self._committer,
            )

            # Extract commit info
            commit_sha = result.get("commit", {}).get("sha", "")
            content_info = result.get("content", {})

            self._end_operation(success=True)

            return UploadResult(
                success=True,
                key=key,
                size=len(content),
                etag=content_info.get("sha"),
                version_id=commit_sha,
                metadata={
                    "path": full_path,
                    "html_url": content_info.get("html_url"),
                    "download_url": content_info.get("download_url"),
                },
            )

        except GitHubAPIError as e:
            self._end_operation(success=False)
            logger.error(f"GitHub upload failed: {e}")
            return UploadResult(
                success=False,
                key=key,
                size=0,
                error_message=str(e),
            )
        except Exception as e:
            self._end_operation(success=False)
            logger.error(f"Upload failed: {e}")
            return UploadResult(
                success=False,
                key=key,
                size=0,
                error_message=str(e),
            )

    async def download_file(self, key: str) -> Optional[BinaryIO]:
        """
        Download a file from GitHub repository.

        Returns file content as BytesIO.
        """
        self._start_operation()

        try:
            full_path = self._full_path(key)
            content = await self._github.contents.get_file_content(
                full_path, ref=self._branch
            )

            self._end_operation(success=True)
            return io.BytesIO(content)

        except GitHubAPIError as e:
            self._end_operation(success=False)
            if e.status_code == 404:
                logger.debug(f"File not found: {key}")
            else:
                logger.error(f"Download failed: {e}")
            return None
        except Exception as e:
            self._end_operation(success=False)
            logger.error(f"Download failed: {e}")
            return None

    async def delete_file(self, key: str) -> bool:
        """
        Delete a file from GitHub repository.

        Creates a commit that removes the file.
        """
        self._start_operation()

        try:
            full_path = self._full_path(key)

            # Get current file SHA (required for deletion)
            file_info = await self._github.contents.get_file(
                full_path, ref=self._branch
            )

            if not file_info or not file_info.sha:
                self._end_operation(success=False)
                return False

            # Delete file
            await self._github.contents.delete_file(
                path=full_path,
                message=f"Delete {key}",
                sha=file_info.sha,
                branch=self._branch,
                committer=self._committer,
            )

            self._end_operation(success=True)
            return True

        except GitHubAPIError as e:
            self._end_operation(success=False)
            if e.status_code == 404:
                return True  # Already deleted
            logger.error(f"Delete failed: {e}")
            return False
        except Exception as e:
            self._end_operation(success=False)
            logger.error(f"Delete failed: {e}")
            return False

    async def file_exists(self, key: str) -> bool:
        """Check if a file exists in the repository."""
        try:
            full_path = self._full_path(key)
            return await self._github.contents.file_exists(full_path, ref=self._branch)
        except Exception:
            return False

    async def get_file_info(self, key: str) -> Optional[StorageObjectRef]:
        """Get metadata for a file."""
        try:
            full_path = self._full_path(key)
            content = await self._github.contents.get_file(full_path, ref=self._branch)

            if not content:
                return None

            # Determine content type from filename
            content_type = self._get_content_type(key)

            return StorageObjectRef(
                key=key,
                size=content.size or 0,
                content_type=content_type,
                last_modified=datetime.now(timezone.utc),  # GitHub doesn't provide this
                etag=content.sha,
                metadata={
                    "html_url": content.html_url,
                    "download_url": content.download_url,
                    "git_url": content.git_url,
                },
            )

        except Exception as e:
            logger.error(f"Get file info failed: {e}")
            return None

    async def list_files(
        self, prefix: str = "", limit: int = 1000
    ) -> List[StorageObjectRef]:
        """
        List files in the repository.

        Note: GitHub API doesn't support true pagination for contents,
        so this recursively lists directory contents.
        """
        try:
            full_prefix = self._full_path(prefix) if prefix else self._base_path

            # Handle empty path
            if not full_prefix:
                full_prefix = ""

            contents = await self._github.contents.get_content(
                full_prefix, ref=self._branch
            )

            results = []

            if isinstance(contents, list):
                for item in contents:
                    if len(results) >= limit:
                        break

                    # Calculate key relative to base_path
                    item_path = item.path
                    if self._base_path and item_path.startswith(self._base_path + "/"):
                        key = item_path[len(self._base_path) + 1 :]
                    else:
                        key = item_path

                    if item.type.value == "file":
                        results.append(
                            StorageObjectRef(
                                key=key,
                                size=item.size or 0,
                                content_type=self._get_content_type(item.name),
                                last_modified=datetime.now(timezone.utc),
                                etag=item.sha,
                                metadata={
                                    "type": item.type.value,
                                    "html_url": item.html_url,
                                },
                            )
                        )
                    elif item.type.value == "dir":
                        # Recursively list directory
                        subfiles = await self.list_files(key, limit - len(results))
                        results.extend(subfiles)

            return results[:limit]

        except GitHubAPIError as e:
            if e.status_code == 404:
                return []  # Path doesn't exist
            logger.error(f"List files failed: {e}")
            return []
        except Exception as e:
            logger.error(f"List files failed: {e}")
            return []

    async def copy_file(self, source_key: str, dest_key: str) -> bool:
        """
        Copy a file within the repository.

        Downloads and re-uploads since GitHub doesn't have a copy API.
        """
        try:
            # Download source
            content = await self.download_file(source_key)
            if not content:
                return False

            # Upload to destination
            result = await self.upload_file(
                content,
                dest_key,
                metadata={"commit_message": f"Copy {source_key} to {dest_key}"},
            )

            return result.success

        except Exception as e:
            logger.error(f"Copy failed: {e}")
            return False

    async def move_file(self, source_key: str, dest_key: str) -> bool:
        """
        Move a file within the repository.

        Copy then delete since GitHub doesn't have a move API.
        """
        try:
            # Copy to destination
            if not await self.copy_file(source_key, dest_key):
                return False

            # Delete source
            return await self.delete_file(source_key)

        except Exception as e:
            logger.error(f"Move failed: {e}")
            return False

    async def get_presigned_url(
        self, key: str, operation: str = "GET", expires_in: int = 3600
    ) -> Optional[str]:
        """
        Get a URL for direct access.

        Returns the raw download URL (doesn't expire but requires auth for private repos).
        """
        try:
            full_path = self._full_path(key)
            content = await self._github.contents.get_file(full_path, ref=self._branch)

            if content and content.download_url:
                return content.download_url

            return None

        except Exception:
            return None

    async def get_file_history(
        self, key: str, limit: int = 10
    ) -> List[Dict[str, Any]]:
        """
        Get commit history for a file.

        GitHub-specific method for version history.
        """
        try:
            full_path = self._full_path(key)
            commits = await self._github.contents.list_commits(path=full_path)

            history = []
            for commit in commits[:limit]:
                history.append(
                    {
                        "sha": commit.sha,
                        "message": commit.message,
                        "author": commit.author.login if commit.author else None,
                        "date": commit.author_date.isoformat() if commit.author_date else None,
                    }
                )

            return history

        except Exception as e:
            logger.error(f"Get history failed: {e}")
            return []

    async def get_file_at_version(
        self, key: str, version_id: str
    ) -> Optional[BinaryIO]:
        """
        Get file content at a specific commit.

        GitHub-specific method for version retrieval.
        """
        try:
            full_path = self._full_path(key)
            content = await self._github.contents.get_file_content(
                full_path, ref=version_id
            )

            return io.BytesIO(content)

        except Exception as e:
            logger.error(f"Get version failed: {e}")
            return None

    async def health_check(self) -> bool:
        """Check if the storage provider is healthy."""
        try:
            if not self._github:
                return False

            # Try to get repository info
            await self._github.contents.get_repository()
            return True

        except Exception as e:
            logger.error(f"Health check failed: {e}")
            return False

    async def close(self) -> None:
        """Close the GitHub client."""
        if self._github:
            await self._github.close()
