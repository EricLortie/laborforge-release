from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import List

from modules.ops.targets.base import OpsExecutionResult, OpsTarget


class LocalComposeTarget(OpsTarget):
    """
    Target implementation for a single host that has the LaborForge repo checked out
    and runs the stack via Docker Compose.
    """

    def __init__(self, project_root: Path):
        self.project_root = project_root

    def target_type(self) -> str:
        return "local_compose"

    def _run(self, cmd: List[str], timeout: int = 3600) -> OpsExecutionResult:
        try:
            result = subprocess.run(
                cmd,
                cwd=self.project_root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
            return OpsExecutionResult(
                ok=result.returncode == 0,
                exit_code=result.returncode,
                stdout=result.stdout or "",
                stderr=result.stderr or "",
            )
        except subprocess.TimeoutExpired as e:
            return OpsExecutionResult(ok=False, exit_code=124, stdout="", stderr=f"Timed out: {e}")
        except Exception as e:
            return OpsExecutionResult(ok=False, exit_code=1, stdout="", stderr=str(e))

    def run_reset_seed_profile(self, profile: str) -> OpsExecutionResult:
        """
        Supported profiles:
        - reset-dev-limited: uses installer reset-dev (limited documents)
        - reset-full: uses installer reset (full wipe+reseed)
        - seed-only: uses installer seed
        """
        profile = (profile or "").strip()
        if profile == "reset-dev-limited":
            cmd = [
                "python",
                "-m",
                "installer",
                "reset-dev",
                "--docker-compose-file",
                "docker-compose.dev.yml",
                "--no-test-data",
                "--use-migration-bootstrap",
            ]
            return self._run(cmd, timeout=3600)

        if profile == "reset-full":
            cmd = [
                "python",
                "-m",
                "installer",
                "reset",
                "--no-interactive",
                "--docker-compose-file",
                "docker-compose.dev.yml",
            ]
            return self._run(cmd, timeout=3600)

        if profile == "seed-only":
            cmd = [
                "python",
                "-m",
                "installer",
                "seed",
                "--no-interactive",
                "--seeding-strategy",
                "full",
                "--docker-compose-file",
                "docker-compose.dev.yml",
            ]
            return self._run(cmd, timeout=1800)

        return OpsExecutionResult(ok=False, exit_code=2, stdout="", stderr=f"Unknown profile: {profile}")

    def run_triage(self, *, tail_lines: int = 200) -> OpsExecutionResult:
        # LocalComposeTarget may not have docker available (depends on image/host).
        # We keep this best-effort to avoid 500s if the target type is misconfigured.
        return OpsExecutionResult(
            ok=False,
            exit_code=501,
            stdout="",
            stderr="triage is not supported on local_compose target (use CLOUD_OPS_TARGET_TYPE=runner_sidecar).",
        )

    def run_logs_tail(self, *, service: str, tail_lines: int = 200) -> OpsExecutionResult:
        return OpsExecutionResult(
            ok=False,
            exit_code=501,
            stdout="",
            stderr=f"logs_tail is not supported on local_compose target (service={service}). Use CLOUD_OPS_TARGET_TYPE=runner_sidecar.",
        )

    def run_git_deploy(self, *, repo_url: str, repo_ref: str, timeout_seconds: int = 1800) -> OpsExecutionResult:
        return OpsExecutionResult(
            ok=False,
            exit_code=501,
            stdout="",
            stderr="git_deploy is not supported on local_compose target (use CLOUD_OPS_TARGET_TYPE=runner_sidecar).",
        )

    def run_shell_exec(self, *, command: str, timeout_seconds: int = 60, working_dir: str = "") -> OpsExecutionResult:
        return OpsExecutionResult(
            ok=False,
            exit_code=501,
            stdout="",
            stderr="shell_exec is not supported on local_compose target (use CLOUD_OPS_TARGET_TYPE=runner_sidecar).",
        )


