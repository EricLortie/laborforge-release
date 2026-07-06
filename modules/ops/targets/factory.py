from __future__ import annotations

import os
from pathlib import Path

from modules.ops.targets.base import OpsTarget
from modules.ops.targets.local_compose import LocalComposeTarget
from modules.ops.targets.gke import GkeTarget
from modules.ops.targets.runner_sidecar import RunnerSidecarTarget


class OpsTargetFactory:
    @staticmethod
    def get_target(project_root: Path) -> OpsTarget:
        target_type = (os.getenv("CLOUD_OPS_TARGET_TYPE") or "local_compose").strip().lower()
        if target_type in ("runner_sidecar", "gce_compose_runner", "gce_runner", "compose_runner"):
            return RunnerSidecarTarget(project_root=project_root)
        if target_type in ("local_compose", "gce_compose", "gce"):
            return LocalComposeTarget(project_root=project_root)
        if target_type in ("gke", "k8s", "kubernetes"):
            return GkeTarget()
        return LocalComposeTarget(project_root=project_root)


