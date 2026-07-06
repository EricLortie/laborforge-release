from __future__ import annotations

import json
import os
import urllib.request
import urllib.error
from pathlib import Path
from typing import Any, Dict, Optional

from modules.ops.targets.base import OpsExecutionResult, OpsTarget


class RunnerSidecarTarget(OpsTarget):
    """
    Ops target that delegates privileged host operations to an internal "ops-runner" sidecar.

    Why:
    - The main API container should not need docker CLI, docker socket access, or /opt/laborforge.
    - The ops-runner container can be tightly scoped and only expose a small internal API.
    """

    def __init__(self, project_root: Path):
        self.project_root = project_root
        self._base_url = (os.getenv("CLOUD_OPS_RUNNER_URL") or "http://ops-runner:8099").rstrip("/")
        self._shared_secret = (os.getenv("CLOUD_OPS_RUNNER_SHARED_SECRET") or "").strip()

    def target_type(self) -> str:
        return "runner_sidecar"

    def _request(self, path: str, payload: Optional[Dict[str, Any]] = None, timeout: int = 60) -> OpsExecutionResult:
        url = f"{self._base_url}{path if path.startswith('/') else '/' + path}"
        headers = {"Content-Type": "application/json"}
        if self._shared_secret:
            headers["X-LaborForge-Ops-Runner-Key"] = self._shared_secret

        data: Optional[bytes] = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")

        req = urllib.request.Request(url=url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                try:
                    decoded = raw.decode("utf-8", errors="replace")
                except Exception:
                    decoded = ""
                try:
                    obj = json.loads(decoded) if decoded else {}
                except Exception:
                    obj = {}

                ok = bool(obj.get("ok", False))
                exit_code = int(obj.get("exit_code", 1) or 1)
                stdout = str(obj.get("stdout", "") or "")
                stderr = str(obj.get("stderr", "") or "")
                return OpsExecutionResult(ok=ok, exit_code=exit_code, stdout=stdout, stderr=stderr)
        except urllib.error.HTTPError as e:
            try:
                body = e.read() or b""
                decoded = body.decode("utf-8", errors="replace")
            except Exception:
                decoded = ""
            return OpsExecutionResult(ok=False, exit_code=getattr(e, "code", 1) or 1, stdout="", stderr=decoded or str(e))
        except Exception as e:
            return OpsExecutionResult(ok=False, exit_code=1, stdout="", stderr=str(e))

    # Existing destructive/dev action (optional; may be unsupported by sidecar)
    def run_reset_seed_profile(self, profile: str) -> OpsExecutionResult:
        return self._request("/v1/reset_seed", {"profile": (profile or "").strip()}, timeout=3600)

    def run_triage(self, *, tail_lines: int = 200) -> OpsExecutionResult:
        return self._request("/v1/triage", {"tail_lines": int(tail_lines)}, timeout=120)

    def run_logs_tail(self, *, service: str, tail_lines: int = 200) -> OpsExecutionResult:
        return self._request(
            "/v1/logs_tail",
            {"service": (service or "").strip(), "tail_lines": int(tail_lines)},
            timeout=120,
        )

    def run_git_deploy(self, *, repo_url: str, repo_ref: str, timeout_seconds: int = 1800) -> OpsExecutionResult:
        return self._request(
            "/v1/git_deploy",
            {
                "repo_url": (repo_url or "").strip(),
                "repo_ref": (repo_ref or "main").strip() or "main",
                "timeout_seconds": int(timeout_seconds),
            },
            timeout=max(30, int(timeout_seconds) + 30),
        )

    def run_shell_exec(self, *, command: str, timeout_seconds: int = 60, working_dir: str = "") -> OpsExecutionResult:
        return self._request(
            "/v1/shell_exec",
            {
                "command": (command or "").strip(),
                "timeout_seconds": int(timeout_seconds),
                "working_dir": (working_dir or "").strip(),
            },
            timeout=max(30, int(timeout_seconds) + 30),
        )


