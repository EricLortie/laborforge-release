from __future__ import annotations

from modules.ops.targets.base import OpsExecutionResult, OpsTarget


class GkeTarget(OpsTarget):
    """
    Placeholder target for future Kubernetes/GKE support.
    """

    def target_type(self) -> str:
        return "gke"

    def run_reset_seed_profile(self, profile: str) -> OpsExecutionResult:
        return OpsExecutionResult(
            ok=False,
            exit_code=501,
            stdout="",
            stderr="GKE target not implemented yet",
        )


