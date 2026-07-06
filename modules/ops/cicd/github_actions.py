from __future__ import annotations

import json
import os
import urllib.request
import urllib.error
from typing import Any, Dict

from modules.ops.cicd.base import CiCdTriggerProvider, CiCdTriggerResult


class GithubActionsTrigger(CiCdTriggerProvider):
    """
    Trigger a GitHub Actions workflow_dispatch.

    Configuration via environment variables:
    - OPS_GITHUB_OWNER
    - OPS_GITHUB_REPO
    - OPS_GITHUB_WORKFLOW_ID (file name or workflow ID)
    - OPS_GITHUB_REF (optional, default: main)
    - OPS_GITHUB_TOKEN (PAT or GitHub App token)
    """

    def provider_name(self) -> str:
        return "github_actions"

    def trigger(self, payload: Dict[str, Any]) -> CiCdTriggerResult:
        owner = (os.getenv("OPS_GITHUB_OWNER") or "").strip()
        repo = (os.getenv("OPS_GITHUB_REPO") or "").strip()
        workflow = (os.getenv("OPS_GITHUB_WORKFLOW_ID") or "").strip()
        ref = (os.getenv("OPS_GITHUB_REF") or "main").strip()
        token = (os.getenv("OPS_GITHUB_TOKEN") or "").strip()

        if not owner or not repo or not workflow or not token:
            return CiCdTriggerResult(
                ok=False,
                status_code=500,
                message="GitHub trigger not configured (missing env vars)",
                data=None,
            )

        url = f"https://api.github.com/repos/{owner}/{repo}/actions/workflows/{workflow}/dispatches"
        body = {"ref": ref, "inputs": payload or {}}
        data = json.dumps(body).encode("utf-8")

        req = urllib.request.Request(
            url=url,
            data=data,
            method="POST",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
                "User-Agent": "laborforge-ops",
            },
        )

        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                # workflow_dispatch typically returns 204 No Content
                return CiCdTriggerResult(ok=True, status_code=resp.getcode(), message="Triggered", data=None)
        except urllib.error.HTTPError as e:
            try:
                body = e.read().decode("utf-8", errors="ignore")
            except Exception:
                body = str(e)
            return CiCdTriggerResult(ok=False, status_code=getattr(e, "code", 0) or 0, message=body, data=None)
        except Exception as e:
            return CiCdTriggerResult(ok=False, status_code=0, message=str(e), data=None)


