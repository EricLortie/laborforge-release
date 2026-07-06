from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict


@dataclass(frozen=True)
class OpsExecutionResult:
    ok: bool
    exit_code: int
    stdout: str = ""
    stderr: str = ""


class OpsTarget:
    """
    Execute ops actions on a target environment.

    The initial target is a single host running Docker Compose (GCE VM).
    """

    def target_type(self) -> str:
        raise NotImplementedError

    def run_reset_seed_profile(self, profile: str) -> OpsExecutionResult:
        raise NotImplementedError

    # --- Non-destructive read-only ops (safe by default) ---
    def run_triage(self, *, tail_lines: int = 200) -> OpsExecutionResult:
        """
        Collect a standard triage snapshot (compose ps, key health checks, recent logs).
        """
        raise NotImplementedError

    def run_logs_tail(self, *, service: str, tail_lines: int = 200) -> OpsExecutionResult:
        """
        Fetch recent logs for a service.
        """
        raise NotImplementedError

    # --- Deployment (guarded by env flags) ---
    def run_git_deploy(self, *, repo_url: str, repo_ref: str, timeout_seconds: int = 1800) -> OpsExecutionResult:
        """
        Pull latest code on the target host and rebuild/restart the stack.
        """
        raise NotImplementedError

    # --- Shell execution (guarded by CLOUD_OPS_ENABLE_SHELL) ---
    def run_shell_exec(self, *, command: str, timeout_seconds: int = 60, working_dir: str = "") -> OpsExecutionResult:
        """
        Execute an arbitrary shell command on the target host.
        """
        raise NotImplementedError


