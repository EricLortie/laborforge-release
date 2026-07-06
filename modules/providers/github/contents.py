"""
GitHub Contents Module

File and directory operations for repository content management.
Used by storage providers for GitHub-based file storage.
"""

import base64
import logging
from typing import Any, Dict, List, Optional, Union

from .client import GitHubClient, GitHubClientMixin, parse_datetime
from .types import (
    ContentType,
    GitHubCommit,
    GitHubContent,
    GitHubRepository,
    GitHubUser,
)

logger = logging.getLogger(__name__)


class GitHubContentsClient(GitHubClientMixin):
    """
    GitHub Contents API client.

    Handles file/directory CRUD, tree operations, and blob management.
    Designed for use as a storage backend.
    """

    def __init__(self, client: GitHubClient):
        """
        Initialize contents client.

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

    def _parse_content(self, data: Dict) -> GitHubContent:
        """Parse content data."""
        content_type = ContentType.FILE
        if data.get("type") == "dir":
            content_type = ContentType.DIRECTORY
        elif data.get("type") == "symlink":
            content_type = ContentType.SYMLINK
        elif data.get("type") == "submodule":
            content_type = ContentType.SUBMODULE

        return GitHubContent(
            type=content_type,
            name=data.get("name", ""),
            path=data.get("path", ""),
            sha=data.get("sha"),
            size=data.get("size"),
            content=data.get("content"),
            encoding=data.get("encoding"),
            url=data.get("url"),
            html_url=data.get("html_url"),
            git_url=data.get("git_url"),
            download_url=data.get("download_url"),
            target=data.get("target"),
            submodule_git_url=data.get("submodule_git_url"),
        )

    def _parse_commit(self, data: Dict) -> GitHubCommit:
        """Parse commit data."""
        commit_data = data.get("commit", {})
        return GitHubCommit(
            sha=data.get("sha", ""),
            message=commit_data.get("message", ""),
            author=self._parse_user(data.get("author")),
            committer=self._parse_user(data.get("committer")),
            author_date=parse_datetime(commit_data.get("author", {}).get("date")),
            committer_date=parse_datetime(commit_data.get("committer", {}).get("date")),
            html_url=data.get("html_url"),
            parents=[p.get("sha") for p in data.get("parents", [])],
        )

    def _parse_repository(self, data: Dict) -> GitHubRepository:
        """Parse repository data."""
        return GitHubRepository(
            id=data["id"],
            name=data["name"],
            full_name=data["full_name"],
            owner=self._parse_user(data.get("owner")),
            private=data.get("private", False),
            description=data.get("description"),
            default_branch=data.get("default_branch", "main"),
            html_url=data.get("html_url"),
            clone_url=data.get("clone_url"),
            ssh_url=data.get("ssh_url"),
            created_at=parse_datetime(data.get("created_at")),
            updated_at=parse_datetime(data.get("updated_at")),
            pushed_at=parse_datetime(data.get("pushed_at")),
        )

    # -------------------------------------------------------------------------
    # Repository Info
    # -------------------------------------------------------------------------

    async def get_repository(
        self,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> GitHubRepository:
        """
        Get repository information.

        Args:
            owner: Repository owner
            repo: Repository name

        Returns:
            Repository details
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.get(f"/repos/{repo_path}")
        return self._parse_repository(data)

    # -------------------------------------------------------------------------
    # Content Operations
    # -------------------------------------------------------------------------

    async def get_content(
        self,
        path: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        ref: Optional[str] = None,
    ) -> Union[GitHubContent, List[GitHubContent]]:
        """
        Get file or directory contents.

        Args:
            path: Path to file or directory
            owner: Repository owner
            repo: Repository name
            ref: Branch/tag/SHA to get contents from

        Returns:
            Single GitHubContent for files, list for directories
        """
        repo_path = self._repo_path(owner, repo)
        params = {}
        if ref:
            params["ref"] = ref

        data = await self.client.get(
            f"/repos/{repo_path}/contents/{path}",
            params=params if params else None,
        )

        if isinstance(data, list):
            return [self._parse_content(item) for item in data]
        return self._parse_content(data)

    async def get_file(
        self,
        path: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        ref: Optional[str] = None,
    ) -> GitHubContent:
        """
        Get file contents.

        Args:
            path: Path to file
            owner: Repository owner
            repo: Repository name
            ref: Branch/tag/SHA

        Returns:
            File content with base64 encoded content
        """
        result = await self.get_content(path, owner, repo, ref)
        if isinstance(result, list):
            raise ValueError(f"Path '{path}' is a directory, not a file")
        return result

    async def get_file_content(
        self,
        path: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        ref: Optional[str] = None,
    ) -> bytes:
        """
        Get decoded file content as bytes.

        Args:
            path: Path to file
            owner: Repository owner
            repo: Repository name
            ref: Branch/tag/SHA

        Returns:
            File content as bytes
        """
        content = await self.get_file(path, owner, repo, ref)
        if content.content and content.encoding == "base64":
            return base64.b64decode(content.content)
        raise ValueError(f"Unable to decode content for '{path}'")

    async def get_file_text(
        self,
        path: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        ref: Optional[str] = None,
        encoding: str = "utf-8",
    ) -> str:
        """
        Get file content as text.

        Args:
            path: Path to file
            owner: Repository owner
            repo: Repository name
            ref: Branch/tag/SHA
            encoding: Text encoding

        Returns:
            File content as string
        """
        content = await self.get_file_content(path, owner, repo, ref)
        return content.decode(encoding)

    async def list_directory(
        self,
        path: str = "",
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        ref: Optional[str] = None,
    ) -> List[GitHubContent]:
        """
        List directory contents.

        Args:
            path: Directory path (empty for root)
            owner: Repository owner
            repo: Repository name
            ref: Branch/tag/SHA

        Returns:
            List of files and directories
        """
        result = await self.get_content(path, owner, repo, ref)
        if isinstance(result, list):
            return result
        raise ValueError(f"Path '{path}' is a file, not a directory")

    async def file_exists(
        self,
        path: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        ref: Optional[str] = None,
    ) -> bool:
        """
        Check if a file exists.

        Args:
            path: Path to file
            owner: Repository owner
            repo: Repository name
            ref: Branch/tag/SHA

        Returns:
            True if file exists
        """
        try:
            await self.get_content(path, owner, repo, ref)
            return True
        except Exception:
            return False

    async def create_file(
        self,
        path: str,
        content: Union[str, bytes],
        message: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        branch: Optional[str] = None,
        committer: Optional[Dict[str, str]] = None,
        author: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """
        Create a new file.

        Args:
            path: Path for new file
            content: File content (string or bytes)
            message: Commit message
            owner: Repository owner
            repo: Repository name
            branch: Target branch
            committer: Committer info {name, email}
            author: Author info {name, email}

        Returns:
            Response with content and commit info
        """
        repo_path = self._repo_path(owner, repo)

        if isinstance(content, str):
            content = content.encode("utf-8")

        encoded_content = base64.b64encode(content).decode("ascii")

        payload: Dict[str, Any] = {
            "message": message,
            "content": encoded_content,
        }

        if branch:
            payload["branch"] = branch
        if committer:
            payload["committer"] = committer
        if author:
            payload["author"] = author

        return await self.client.put(
            f"/repos/{repo_path}/contents/{path}", json=payload
        )

    async def update_file(
        self,
        path: str,
        content: Union[str, bytes],
        message: str,
        sha: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        branch: Optional[str] = None,
        committer: Optional[Dict[str, str]] = None,
        author: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """
        Update an existing file.

        Args:
            path: Path to file
            content: New content
            message: Commit message
            sha: SHA of file being replaced
            owner: Repository owner
            repo: Repository name
            branch: Target branch
            committer: Committer info
            author: Author info

        Returns:
            Response with content and commit info
        """
        repo_path = self._repo_path(owner, repo)

        if isinstance(content, str):
            content = content.encode("utf-8")

        encoded_content = base64.b64encode(content).decode("ascii")

        payload: Dict[str, Any] = {
            "message": message,
            "content": encoded_content,
            "sha": sha,
        }

        if branch:
            payload["branch"] = branch
        if committer:
            payload["committer"] = committer
        if author:
            payload["author"] = author

        return await self.client.put(
            f"/repos/{repo_path}/contents/{path}", json=payload
        )

    async def create_or_update_file(
        self,
        path: str,
        content: Union[str, bytes],
        message: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        branch: Optional[str] = None,
        committer: Optional[Dict[str, str]] = None,
        author: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """
        Create or update a file.

        Automatically handles SHA lookup for updates.

        Args:
            path: Path to file
            content: File content
            message: Commit message
            owner: Repository owner
            repo: Repository name
            branch: Target branch
            committer: Committer info
            author: Author info

        Returns:
            Response with content and commit info
        """
        try:
            existing = await self.get_file(path, owner, repo, branch)
            return await self.update_file(
                path=path,
                content=content,
                message=message,
                sha=existing.sha,
                owner=owner,
                repo=repo,
                branch=branch,
                committer=committer,
                author=author,
            )
        except Exception:
            return await self.create_file(
                path=path,
                content=content,
                message=message,
                owner=owner,
                repo=repo,
                branch=branch,
                committer=committer,
                author=author,
            )

    async def delete_file(
        self,
        path: str,
        message: str,
        sha: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        branch: Optional[str] = None,
        committer: Optional[Dict[str, str]] = None,
        author: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """
        Delete a file.

        Args:
            path: Path to file
            message: Commit message
            sha: SHA of file to delete
            owner: Repository owner
            repo: Repository name
            branch: Target branch
            committer: Committer info
            author: Author info

        Returns:
            Response with commit info
        """
        repo_path = self._repo_path(owner, repo)

        payload: Dict[str, Any] = {
            "message": message,
            "sha": sha,
        }

        if branch:
            payload["branch"] = branch
        if committer:
            payload["committer"] = committer
        if author:
            payload["author"] = author

        return await self.client.delete(
            f"/repos/{repo_path}/contents/{path}", json=payload
        )

    # -------------------------------------------------------------------------
    # Tree Operations (for bulk operations)
    # -------------------------------------------------------------------------

    async def get_tree(
        self,
        tree_sha: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        recursive: bool = False,
    ) -> Dict[str, Any]:
        """
        Get a tree (directory structure).

        Args:
            tree_sha: SHA of tree or branch name
            owner: Repository owner
            repo: Repository name
            recursive: Recursively list all files

        Returns:
            Tree data with entries
        """
        repo_path = self._repo_path(owner, repo)
        params = {}
        if recursive:
            params["recursive"] = "1"

        return await self.client.get(
            f"/repos/{repo_path}/git/trees/{tree_sha}",
            params=params if params else None,
        )

    async def create_tree(
        self,
        tree: List[Dict[str, Any]],
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        base_tree: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Create a new tree.

        Args:
            tree: List of tree entries with path, mode, type, content/sha
            owner: Repository owner
            repo: Repository name
            base_tree: SHA of base tree to build upon

        Returns:
            Created tree object
        """
        repo_path = self._repo_path(owner, repo)
        payload: Dict[str, Any] = {"tree": tree}

        if base_tree:
            payload["base_tree"] = base_tree

        return await self.client.post(f"/repos/{repo_path}/git/trees", json=payload)

    async def create_blob(
        self,
        content: Union[str, bytes],
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        encoding: str = "utf-8",
    ) -> Dict[str, Any]:
        """
        Create a blob (for large files or binary).

        Args:
            content: File content
            owner: Repository owner
            repo: Repository name
            encoding: "utf-8" or "base64"

        Returns:
            Blob object with sha
        """
        repo_path = self._repo_path(owner, repo)

        if isinstance(content, bytes):
            content = base64.b64encode(content).decode("ascii")
            encoding = "base64"

        return await self.client.post(
            f"/repos/{repo_path}/git/blobs",
            json={"content": content, "encoding": encoding},
        )

    async def get_blob(
        self,
        blob_sha: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Get a blob.

        Args:
            blob_sha: SHA of blob
            owner: Repository owner
            repo: Repository name

        Returns:
            Blob data with content
        """
        repo_path = self._repo_path(owner, repo)
        return await self.client.get(f"/repos/{repo_path}/git/blobs/{blob_sha}")

    # -------------------------------------------------------------------------
    # Commit Operations
    # -------------------------------------------------------------------------

    async def get_commit(
        self,
        ref: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> GitHubCommit:
        """
        Get a commit.

        Args:
            ref: Commit SHA or branch name
            owner: Repository owner
            repo: Repository name

        Returns:
            Commit details
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.get(f"/repos/{repo_path}/commits/{ref}")
        return self._parse_commit(data)

    async def list_commits(
        self,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        sha: Optional[str] = None,
        path: Optional[str] = None,
        author: Optional[str] = None,
        since: Optional[str] = None,
        until: Optional[str] = None,
        per_page: int = 30,
        max_pages: Optional[int] = None,
    ) -> List[GitHubCommit]:
        """
        List commits.

        Args:
            owner: Repository owner
            repo: Repository name
            sha: SHA or branch to list from
            path: Only commits affecting this path
            author: Only commits by this author
            since: Only commits after this ISO 8601 timestamp
            until: Only commits before this timestamp
            per_page: Results per page
            max_pages: Maximum pages to fetch

        Returns:
            List of commits
        """
        repo_path = self._repo_path(owner, repo)
        params: Dict[str, Any] = {}

        if sha:
            params["sha"] = sha
        if path:
            params["path"] = path
        if author:
            params["author"] = author
        if since:
            params["since"] = since
        if until:
            params["until"] = until

        data = await self.client.paginate(
            f"/repos/{repo_path}/commits",
            params=params if params else None,
            per_page=per_page,
            max_pages=max_pages,
        )
        return [self._parse_commit(item) for item in data]

    async def create_commit(
        self,
        message: str,
        tree: str,
        parents: List[str],
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        author: Optional[Dict[str, str]] = None,
        committer: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """
        Create a commit.

        Args:
            message: Commit message
            tree: Tree SHA
            parents: List of parent commit SHAs
            owner: Repository owner
            repo: Repository name
            author: Author info {name, email, date}
            committer: Committer info

        Returns:
            Created commit object
        """
        repo_path = self._repo_path(owner, repo)
        payload: Dict[str, Any] = {
            "message": message,
            "tree": tree,
            "parents": parents,
        }

        if author:
            payload["author"] = author
        if committer:
            payload["committer"] = committer

        return await self.client.post(f"/repos/{repo_path}/git/commits", json=payload)

    # -------------------------------------------------------------------------
    # Branch Operations
    # -------------------------------------------------------------------------

    async def list_branches(
        self,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        protected: Optional[bool] = None,
        per_page: int = 30,
        max_pages: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        List branches.

        Args:
            owner: Repository owner
            repo: Repository name
            protected: Filter by protection status
            per_page: Results per page
            max_pages: Maximum pages to fetch

        Returns:
            List of branches
        """
        repo_path = self._repo_path(owner, repo)
        params = {}
        if protected is not None:
            params["protected"] = str(protected).lower()

        return await self.client.paginate(
            f"/repos/{repo_path}/branches",
            params=params if params else None,
            per_page=per_page,
            max_pages=max_pages,
        )

    async def get_branch(
        self,
        branch: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Get branch info.

        Args:
            branch: Branch name
            owner: Repository owner
            repo: Repository name

        Returns:
            Branch data
        """
        repo_path = self._repo_path(owner, repo)
        return await self.client.get(f"/repos/{repo_path}/branches/{branch}")

    async def create_branch(
        self,
        branch: str,
        sha: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Create a branch.

        Args:
            branch: New branch name
            sha: SHA to branch from
            owner: Repository owner
            repo: Repository name

        Returns:
            Reference object
        """
        repo_path = self._repo_path(owner, repo)
        return await self.client.post(
            f"/repos/{repo_path}/git/refs",
            json={"ref": f"refs/heads/{branch}", "sha": sha},
        )

    async def delete_branch(
        self,
        branch: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> None:
        """
        Delete a branch.

        Args:
            branch: Branch name
            owner: Repository owner
            repo: Repository name
        """
        repo_path = self._repo_path(owner, repo)
        await self.client.delete(f"/repos/{repo_path}/git/refs/heads/{branch}")

    async def update_branch(
        self,
        branch: str,
        sha: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        force: bool = False,
    ) -> Dict[str, Any]:
        """
        Update branch reference.

        Args:
            branch: Branch name
            sha: New SHA
            owner: Repository owner
            repo: Repository name
            force: Force update (non-fast-forward)

        Returns:
            Updated reference
        """
        repo_path = self._repo_path(owner, repo)
        return await self.client.patch(
            f"/repos/{repo_path}/git/refs/heads/{branch}",
            json={"sha": sha, "force": force},
        )

    # -------------------------------------------------------------------------
    # Bulk File Operations
    # -------------------------------------------------------------------------

    async def create_multiple_files(
        self,
        files: List[Dict[str, Union[str, bytes]]],
        message: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        branch: Optional[str] = None,
        committer: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """
        Create multiple files in a single commit.

        Args:
            files: List of {path, content} dicts
            message: Commit message
            owner: Repository owner
            repo: Repository name
            branch: Target branch
            committer: Committer info

        Returns:
            Commit result
        """
        repo_path = self._repo_path(owner, repo)

        # Get base branch info
        if branch is None:
            repo_info = await self.get_repository(owner, repo)
            branch = repo_info.default_branch

        branch_info = await self.get_branch(branch, owner, repo)
        base_tree_sha = branch_info["commit"]["commit"]["tree"]["sha"]
        parent_sha = branch_info["commit"]["sha"]

        # Create blobs for each file
        tree_entries = []
        for file_info in files:
            path = file_info["path"]
            content = file_info["content"]

            if isinstance(content, bytes):
                blob = await self.create_blob(content, owner, repo, encoding="base64")
            else:
                blob = await self.create_blob(content, owner, repo, encoding="utf-8")

            tree_entries.append(
                {
                    "path": path,
                    "mode": "100644",
                    "type": "blob",
                    "sha": blob["sha"],
                }
            )

        # Create tree
        new_tree = await self.create_tree(
            tree_entries, owner, repo, base_tree=base_tree_sha
        )

        # Create commit
        commit_payload: Dict[str, Any] = {
            "message": message,
            "tree": new_tree["sha"],
            "parents": [parent_sha],
        }
        if committer:
            commit_payload["committer"] = committer

        new_commit = await self.client.post(
            f"/repos/{repo_path}/git/commits", json=commit_payload
        )

        # Update branch reference
        await self.update_branch(branch, new_commit["sha"], owner, repo)

        return new_commit

    # -------------------------------------------------------------------------
    # Compare Operations
    # -------------------------------------------------------------------------

    async def compare(
        self,
        base: str,
        head: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Compare two commits, branches, or tags.

        Args:
            base: Base ref (branch, tag, or SHA)
            head: Head ref (branch, tag, or SHA)
            owner: Repository owner
            repo: Repository name

        Returns:
            Comparison data including status, ahead/behind counts,
            commits, and changed files
        """
        from .types import Comparison

        repo_path = self._repo_path(owner, repo)
        data = await self.client.get(f"/repos/{repo_path}/compare/{base}...{head}")
        return Comparison.from_api(data)

    async def get_diff(
        self,
        base: str,
        head: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> str:
        """
        Get the diff between two refs as a unified diff string.

        Args:
            base: Base ref (branch, tag, or SHA)
            head: Head ref (branch, tag, or SHA)
            owner: Repository owner
            repo: Repository name

        Returns:
            Unified diff as string
        """
        repo_path = self._repo_path(owner, repo)
        return await self.client.request(
            "GET",
            f"/repos/{repo_path}/compare/{base}...{head}",
            accept="application/vnd.github.diff",
            raw_response=True,
        )

    async def get_patch(
        self,
        base: str,
        head: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> str:
        """
        Get the patch between two refs.

        Args:
            base: Base ref (branch, tag, or SHA)
            head: Head ref (branch, tag, or SHA)
            owner: Repository owner
            repo: Repository name

        Returns:
            Patch format string
        """
        repo_path = self._repo_path(owner, repo)
        return await self.client.request(
            "GET",
            f"/repos/{repo_path}/compare/{base}...{head}",
            accept="application/vnd.github.patch",
            raw_response=True,
        )

    async def get_merge_status(
        self,
        base: str,
        head: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Check if head can be merged into base.

        Args:
            base: Base ref
            head: Head ref
            owner: Repository owner
            repo: Repository name

        Returns:
            Dict with mergeable status and any conflict info
        """
        comparison = await self.compare(base, head, owner, repo)
        return {
            "mergeable": comparison.status in ["ahead", "identical"],
            "status": comparison.status,
            "ahead_by": comparison.ahead_by,
            "behind_by": comparison.behind_by,
            "total_commits": comparison.total_commits,
            "files_changed": len(comparison.files),
        }
