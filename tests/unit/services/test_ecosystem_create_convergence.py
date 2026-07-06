"""Create path sets per-eco convergence without platform phase."""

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


def test_runtime_create_starts_ecosystem_convergence():
    eco = SimpleNamespace(id=2, slug="acme")
    s, i, b = _patch_setup_hooks()
    with s, i, b, patch(
        "modules.services.activity_readiness.mark_ecosystem_provisioning"
    ), patch(
        "modules.launch.lifecycle.mark_ecosystem_create_convergence"
    ) as mark_conv:
        svc = _svc(False)
        svc._run_post_create_hooks(eco)
    mark_conv.assert_called_once()
    assert mark_conv.call_args.args[1] == 2
    assert mark_conv.call_args.kwargs.get("slug") == "acme"
