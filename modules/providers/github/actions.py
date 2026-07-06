"""
GitHub Actions Module

GitHub Actions workflow dispatch, runs, and artifacts management.
"""

import logging
from typing import Any, Dict, List, Optional

from .client import GitHubClient, GitHubClientMixin, parse_datetime
from .types import (
    GitHubWorkflow,
    GitHubWorkflowRun,
    WorkflowRunConclusion,
    WorkflowRunStatus,
)

logger = logging.getLogger(__name__)


class GitHubActionsClient(GitHubClientMixin):
    """
    GitHub Actions API client.

    Handles workflow dispatch, run management, and artifacts.
    """

    def __init__(self, client: GitHubClient):
        """
        Initialize actions client.

        Args:
            client: Authenticated GitHubClient instance
        """
        self.client = client

    def _parse_workflow(self, data: Dict) -> GitHubWorkflow:
        """Parse workflow data."""
        return GitHubWorkflow(
            id=data["id"],
            name=data["name"],
            path=data["path"],
            state=data.get("state", "active"),
            created_at=parse_datetime(data.get("created_at")),
            updated_at=parse_datetime(data.get("updated_at")),
            html_url=data.get("html_url"),
            badge_url=data.get("badge_url"),
        )

    def _parse_workflow_run(self, data: Dict) -> GitHubWorkflowRun:
        """Parse workflow run data."""
        status = None
        if data.get("status"):
            try:
                status = WorkflowRunStatus(data["status"])
            except ValueError:
                status = WorkflowRunStatus.QUEUED

        conclusion = None
        if data.get("conclusion"):
            try:
                conclusion = WorkflowRunConclusion(data["conclusion"])
            except ValueError:
                conclusion = None

        return GitHubWorkflowRun(
            id=data["id"],
            name=data.get("name"),
            head_branch=data.get("head_branch"),
            head_sha=data.get("head_sha"),
            run_number=data.get("run_number", 0),
            event=data.get("event"),
            status=status,
            conclusion=conclusion,
            workflow_id=data.get("workflow_id"),
            html_url=data.get("html_url"),
            created_at=parse_datetime(data.get("created_at")),
            updated_at=parse_datetime(data.get("updated_at")),
            run_started_at=parse_datetime(data.get("run_started_at")),
            jobs_url=data.get("jobs_url"),
            logs_url=data.get("logs_url"),
            artifacts_url=data.get("artifacts_url"),
        )

    # -------------------------------------------------------------------------
    # Workflow Operations
    # -------------------------------------------------------------------------

    async def list_workflows(
        self,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        per_page: int = 30,
        max_pages: Optional[int] = None,
    ) -> List[GitHubWorkflow]:
        """
        List repository workflows.

        Args:
            owner: Repository owner
            repo: Repository name
            per_page: Results per page
            max_pages: Maximum pages to fetch

        Returns:
            List of workflows
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.paginate(
            f"/repos/{repo_path}/actions/workflows",
            per_page=per_page,
            max_pages=max_pages,
        )

        # Response wraps workflows in a "workflows" key
        if isinstance(data, dict) and "workflows" in data:
            data = data["workflows"]

        return [self._parse_workflow(item) for item in data]

    async def get_workflow(
        self,
        workflow_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> GitHubWorkflow:
        """
        Get a workflow.

        Args:
            workflow_id: Workflow ID
            owner: Repository owner
            repo: Repository name

        Returns:
            Workflow details
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.get(
            f"/repos/{repo_path}/actions/workflows/{workflow_id}"
        )
        return self._parse_workflow(data)

    async def dispatch_workflow(
        self,
        workflow_id: int,
        ref: str,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        inputs: Optional[Dict[str, str]] = None,
    ) -> bool:
        """
        Dispatch a workflow run.

        Args:
            workflow_id: Workflow ID or workflow file name
            ref: Branch or tag to run workflow on
            owner: Repository owner
            repo: Repository name
            inputs: Workflow input parameters

        Returns:
            True if dispatched successfully
        """
        repo_path = self._repo_path(owner, repo)
        payload: Dict[str, Any] = {"ref": ref}

        if inputs:
            payload["inputs"] = inputs

        await self.client.post(
            f"/repos/{repo_path}/actions/workflows/{workflow_id}/dispatches",
            json=payload,
        )
        return True

    async def enable_workflow(
        self,
        workflow_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> None:
        """
        Enable a workflow.

        Args:
            workflow_id: Workflow ID
            owner: Repository owner
            repo: Repository name
        """
        repo_path = self._repo_path(owner, repo)
        await self.client.put(
            f"/repos/{repo_path}/actions/workflows/{workflow_id}/enable"
        )

    async def disable_workflow(
        self,
        workflow_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> None:
        """
        Disable a workflow.

        Args:
            workflow_id: Workflow ID
            owner: Repository owner
            repo: Repository name
        """
        repo_path = self._repo_path(owner, repo)
        await self.client.put(
            f"/repos/{repo_path}/actions/workflows/{workflow_id}/disable"
        )

    # -------------------------------------------------------------------------
    # Workflow Run Operations
    # -------------------------------------------------------------------------

    async def list_workflow_runs(
        self,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        workflow_id: Optional[int] = None,
        actor: Optional[str] = None,
        branch: Optional[str] = None,
        event: Optional[str] = None,
        status: Optional[WorkflowRunStatus] = None,
        created: Optional[str] = None,
        per_page: int = 30,
        max_pages: Optional[int] = None,
    ) -> List[GitHubWorkflowRun]:
        """
        List workflow runs.

        Args:
            owner: Repository owner
            repo: Repository name
            workflow_id: Filter by workflow
            actor: Filter by user who triggered
            branch: Filter by branch
            event: Filter by event (push, pull_request, etc.)
            status: Filter by status
            created: Filter by created date range
            per_page: Results per page
            max_pages: Maximum pages to fetch

        Returns:
            List of workflow runs
        """
        repo_path = self._repo_path(owner, repo)

        if workflow_id:
            endpoint = f"/repos/{repo_path}/actions/workflows/{workflow_id}/runs"
        else:
            endpoint = f"/repos/{repo_path}/actions/runs"

        params: Dict[str, Any] = {}
        if actor:
            params["actor"] = actor
        if branch:
            params["branch"] = branch
        if event:
            params["event"] = event
        if status:
            params["status"] = status.value
        if created:
            params["created"] = created

        data = await self.client.paginate(
            endpoint,
            params=params if params else None,
            per_page=per_page,
            max_pages=max_pages,
        )

        # Response wraps runs in a "workflow_runs" key
        if isinstance(data, dict) and "workflow_runs" in data:
            data = data["workflow_runs"]

        return [self._parse_workflow_run(item) for item in data]

    async def get_workflow_run(
        self,
        run_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> GitHubWorkflowRun:
        """
        Get a workflow run.

        Args:
            run_id: Run ID
            owner: Repository owner
            repo: Repository name

        Returns:
            Workflow run details
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.get(f"/repos/{repo_path}/actions/runs/{run_id}")
        return self._parse_workflow_run(data)

    async def rerun_workflow(
        self,
        run_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        enable_debug_logging: bool = False,
    ) -> bool:
        """
        Re-run a workflow.

        Args:
            run_id: Run ID
            owner: Repository owner
            repo: Repository name
            enable_debug_logging: Enable debug logging

        Returns:
            True if re-run initiated
        """
        repo_path = self._repo_path(owner, repo)
        payload = {}
        if enable_debug_logging:
            payload["enable_debug_logging"] = True

        await self.client.post(
            f"/repos/{repo_path}/actions/runs/{run_id}/rerun",
            json=payload if payload else None,
        )
        return True

    async def rerun_failed_jobs(
        self,
        run_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        enable_debug_logging: bool = False,
    ) -> bool:
        """
        Re-run only failed jobs in a workflow.

        Args:
            run_id: Run ID
            owner: Repository owner
            repo: Repository name
            enable_debug_logging: Enable debug logging

        Returns:
            True if re-run initiated
        """
        repo_path = self._repo_path(owner, repo)
        payload = {}
        if enable_debug_logging:
            payload["enable_debug_logging"] = True

        await self.client.post(
            f"/repos/{repo_path}/actions/runs/{run_id}/rerun-failed-jobs",
            json=payload if payload else None,
        )
        return True

    async def cancel_workflow_run(
        self,
        run_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> bool:
        """
        Cancel a workflow run.

        Args:
            run_id: Run ID
            owner: Repository owner
            repo: Repository name

        Returns:
            True if cancelled
        """
        repo_path = self._repo_path(owner, repo)
        await self.client.post(f"/repos/{repo_path}/actions/runs/{run_id}/cancel")
        return True

    async def delete_workflow_run(
        self,
        run_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> None:
        """
        Delete a workflow run.

        Args:
            run_id: Run ID
            owner: Repository owner
            repo: Repository name
        """
        repo_path = self._repo_path(owner, repo)
        await self.client.delete(f"/repos/{repo_path}/actions/runs/{run_id}")

    async def download_run_logs(
        self,
        run_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> str:
        """
        Download workflow run logs.

        Note: Returns redirect URL to download logs.

        Args:
            run_id: Run ID
            owner: Repository owner
            repo: Repository name

        Returns:
            Download URL for logs
        """
        repo_path = self._repo_path(owner, repo)
        # This endpoint returns a 302 redirect
        data = await self.client.get(f"/repos/{repo_path}/actions/runs/{run_id}/logs")
        return data

    async def delete_run_logs(
        self,
        run_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> None:
        """
        Delete workflow run logs.

        Args:
            run_id: Run ID
            owner: Repository owner
            repo: Repository name
        """
        repo_path = self._repo_path(owner, repo)
        await self.client.delete(f"/repos/{repo_path}/actions/runs/{run_id}/logs")

    # -------------------------------------------------------------------------
    # Job Operations
    # -------------------------------------------------------------------------

    async def list_jobs_for_run(
        self,
        run_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        filter_status: Optional[str] = None,
        per_page: int = 30,
        max_pages: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        List jobs for a workflow run.

        Args:
            run_id: Run ID
            owner: Repository owner
            repo: Repository name
            filter_status: Filter by status (latest, all)
            per_page: Results per page
            max_pages: Maximum pages to fetch

        Returns:
            List of jobs
        """
        repo_path = self._repo_path(owner, repo)
        params = {}
        if filter_status:
            params["filter"] = filter_status

        data = await self.client.paginate(
            f"/repos/{repo_path}/actions/runs/{run_id}/jobs",
            params=params if params else None,
            per_page=per_page,
            max_pages=max_pages,
        )

        # Response wraps jobs in a "jobs" key
        if isinstance(data, dict) and "jobs" in data:
            return data["jobs"]
        return data

    async def get_job(
        self,
        job_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Get a job.

        Args:
            job_id: Job ID
            owner: Repository owner
            repo: Repository name

        Returns:
            Job details
        """
        repo_path = self._repo_path(owner, repo)
        return await self.client.get(f"/repos/{repo_path}/actions/jobs/{job_id}")

    async def download_job_logs(
        self,
        job_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> str:
        """
        Download job logs.

        Args:
            job_id: Job ID
            owner: Repository owner
            repo: Repository name

        Returns:
            Log content
        """
        repo_path = self._repo_path(owner, repo)
        return await self.client.request(
            "GET",
            f"/repos/{repo_path}/actions/jobs/{job_id}/logs",
            raw_response=True,
        )

    # -------------------------------------------------------------------------
    # Artifact Operations
    # -------------------------------------------------------------------------

    async def list_artifacts(
        self,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        run_id: Optional[int] = None,
        per_page: int = 30,
        max_pages: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        List artifacts.

        Args:
            owner: Repository owner
            repo: Repository name
            run_id: Filter by run ID
            per_page: Results per page
            max_pages: Maximum pages to fetch

        Returns:
            List of artifacts
        """
        repo_path = self._repo_path(owner, repo)

        if run_id:
            endpoint = f"/repos/{repo_path}/actions/runs/{run_id}/artifacts"
        else:
            endpoint = f"/repos/{repo_path}/actions/artifacts"

        data = await self.client.paginate(
            endpoint,
            per_page=per_page,
            max_pages=max_pages,
        )

        # Response wraps artifacts in an "artifacts" key
        if isinstance(data, dict) and "artifacts" in data:
            return data["artifacts"]
        return data

    async def get_artifact(
        self,
        artifact_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Get an artifact.

        Args:
            artifact_id: Artifact ID
            owner: Repository owner
            repo: Repository name

        Returns:
            Artifact details
        """
        repo_path = self._repo_path(owner, repo)
        return await self.client.get(
            f"/repos/{repo_path}/actions/artifacts/{artifact_id}"
        )

    async def download_artifact(
        self,
        artifact_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
        archive_format: str = "zip",
    ) -> str:
        """
        Download an artifact.

        Args:
            artifact_id: Artifact ID
            owner: Repository owner
            repo: Repository name
            archive_format: Format (zip)

        Returns:
            Download URL
        """
        repo_path = self._repo_path(owner, repo)
        return await self.client.get(
            f"/repos/{repo_path}/actions/artifacts/{artifact_id}/{archive_format}"
        )

    async def delete_artifact(
        self,
        artifact_id: int,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> None:
        """
        Delete an artifact.

        Args:
            artifact_id: Artifact ID
            owner: Repository owner
            repo: Repository name
        """
        repo_path = self._repo_path(owner, repo)
        await self.client.delete(
            f"/repos/{repo_path}/actions/artifacts/{artifact_id}"
        )

    # -------------------------------------------------------------------------
    # Secrets Operations (limited without admin permissions)
    # -------------------------------------------------------------------------

    async def list_repo_secrets(
        self,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        List repository secrets (names only, not values).

        Args:
            owner: Repository owner
            repo: Repository name

        Returns:
            List of secret names and metadata
        """
        repo_path = self._repo_path(owner, repo)
        data = await self.client.get(f"/repos/{repo_path}/actions/secrets")
        return data.get("secrets", [])

    async def get_repo_public_key(
        self,
        owner: Optional[str] = None,
        repo: Optional[str] = None,
    ) -> Dict[str, str]:
        """
        Get repository public key for encrypting secrets.

        Args:
            owner: Repository owner
            repo: Repository name

        Returns:
            Public key info {key_id, key}
        """
        repo_path = self._repo_path(owner, repo)
        return await self.client.get(f"/repos/{repo_path}/actions/secrets/public-key")
