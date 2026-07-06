from __future__ import annotations

import os

from modules.ops.cicd.base import CiCdTriggerProvider
from modules.ops.cicd.github_actions import GithubActionsTrigger


class CiCdTriggerFactory:
    @staticmethod
    def get_provider() -> CiCdTriggerProvider:
        name = (os.getenv("CLOUD_OPS_CICD_PROVIDER") or "github_actions").strip().lower()
        if name == "github_actions":
            return GithubActionsTrigger()
        return GithubActionsTrigger()


