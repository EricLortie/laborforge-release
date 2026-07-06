"""Phase 4: EcosystemService.create provisioning parity.

A runtime-created tenant is marked provisioning via the post-create hook; seed/
import (skip_lifecycle_hooks=True) and the admin control plane are not.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from modules.services.entity_management.ecosystem_service import EcosystemService


def _svc(skip_hooks):
    return EcosystemService(
        db=MagicMock(), user_id=1, skip_versioning=True, skip_lifecycle_hooks=skip_hooks
    )


def _patch_setup_hooks():
    return (
        patch("modules.services.summary_trigger_service.trigger_summary_if_needed"),
        patch(
            "modules.services.ecosystem_initialization_service.initialize_new_ecosystem",
            return_value={},
        ),
        patch("modules.conversations.bootstrap_orchestrator.bootstrap_active_ecosystems"),
    )


def test_runtime_create_marks_provisioning():
    eco = SimpleNamespace(id=2, slug="acme")
    s, i, b = _patch_setup_hooks()
    with s, i, b, patch(
        "modules.services.activity_readiness.mark_ecosystem_provisioning"
    ) as mark:
        _svc(False)._run_post_create_hooks(eco)
    mark.assert_called_once()
    assert mark.call_args.args[1] == 2  # ecosystem id


def test_seed_path_skips_provisioning_mark():
    eco = SimpleNamespace(id=2, slug="acme")
    with patch(
        "modules.services.activity_readiness.mark_ecosystem_provisioning"
    ) as mark:
        _svc(True)._run_post_create_hooks(eco)  # skip_lifecycle_hooks short-circuits
    mark.assert_not_called()


def test_admin_ecosystem_not_marked():
    eco = SimpleNamespace(id=1, slug="admin")
    s, i, b = _patch_setup_hooks()
    with s, i, b, patch(
        "modules.services.activity_readiness.mark_ecosystem_provisioning"
    ) as mark:
        _svc(False)._run_post_create_hooks(eco)
    mark.assert_not_called()
