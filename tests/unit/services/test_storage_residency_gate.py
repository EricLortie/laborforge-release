"""Unit tests for the storage-placement residency gate (AEP Phase 2 wiring).

Pure-Python: provider rows are SimpleNamespaces, the residency decision is
patched. Covers the region resolver and the FileStorageService gate helper
both upload paths call before bytes move.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from modules.services.data_residency_service import (
    ResidencyDecision,
    resolve_storage_provider_region,
)

RES_MOD = "modules.services.data_residency_service"


def _decision(allowed, *, violation=None, reason="r"):
    return ResidencyDecision(
        allowed=allowed,
        enforced=not allowed,
        violation=violation if violation is not None else (not allowed),
        action="storage_placement",
        target_region="x",
        on_violation="reject",
        reason=reason,
    )


# ---------------------------------------------------------------------------
# Provider region resolution
# ---------------------------------------------------------------------------


class TestResolveProviderRegion:
    def test_config_region_wins(self):
        assert resolve_storage_provider_region(
            "aws_s3", {"region": "northamerica-northeast2"},
        ) == "northamerica-northeast2"

    def test_gcs_location_key(self):
        assert resolve_storage_provider_region(
            "google_cloud", {"location": "northamerica-northeast1"},
        ) == "northamerica-northeast1"

    def test_unresolved_env_placeholder_is_unknown(self):
        # Seeded provider configs carry literal "${AWS_REGION}" templates;
        # an unexpanded placeholder must NOT count as a region.
        assert resolve_storage_provider_region(
            "aws_s3", {"region": "${AWS_REGION}"},
        ) is None

    def test_instance_local_providers_use_instance_region(self):
        with patch(f"{RES_MOD}.get_instance_region", return_value="ca-region"):
            assert resolve_storage_provider_region("local", {}) == "ca-region"
            assert resolve_storage_provider_region("database", {}) == "ca-region"

    def test_unknown_provider_without_region_is_unknown(self):
        assert resolve_storage_provider_region("minio", {}) is None

    def test_non_dict_config_safe(self):
        assert resolve_storage_provider_region("aws_s3", None) is None


# ---------------------------------------------------------------------------
# FileStorageService gate helper
# ---------------------------------------------------------------------------


class TestStorageResidencyGate:
    def _service(self):
        from modules.services.file_storage_service import FileStorageService

        svc = FileStorageService.__new__(FileStorageService)  # skip __init__
        svc.db = MagicMock()
        svc.ecosystem_id = 7
        return svc

    def _provider(self):
        return SimpleNamespace(
            provider_name="aws_s3", provider_config={"region": "us-east-1"},
        )

    def test_allowed_returns_none(self):
        svc = self._service()
        with patch(
            f"{RES_MOD}.DataResidencyService.check_region",
            return_value=_decision(True, violation=False),
        ):
            assert svc._check_storage_residency(self._provider()) is None

    def test_rejection_returns_refusal_dict(self):
        svc = self._service()
        with patch(
            f"{RES_MOD}.DataResidencyService.check_region",
            return_value=_decision(False, reason="Region 'us-east-1' is not allowed"),
        ):
            refusal = svc._check_storage_residency(self._provider())
        assert refusal is not None
        assert refusal["success"] is False
        assert refusal["residency_violation"] is True
        assert "us-east-1" in refusal["error_message"]

    def test_warn_posture_proceeds(self):
        # warn/log_only: violation surfaced by the residency log, placement allowed.
        svc = self._service()
        with patch(
            f"{RES_MOD}.DataResidencyService.check_region",
            return_value=_decision(True, violation=True),
        ):
            assert svc._check_storage_residency(self._provider()) is None

    def test_glue_failure_fails_closed(self):
        svc = self._service()
        with patch(
            f"{RES_MOD}.DataResidencyService.check_region",
            side_effect=RuntimeError("boom"),
        ):
            refusal = svc._check_storage_residency(self._provider())
        assert refusal is not None and refusal["residency_violation"] is True

    def test_passes_resolved_region_to_check(self):
        svc = self._service()
        with patch(
            f"{RES_MOD}.DataResidencyService.check_region",
            return_value=_decision(True, violation=False),
        ) as check:
            svc._check_storage_residency(self._provider())
        args, kwargs = check.call_args
        assert args[0] == "us-east-1"
        assert kwargs["action"] == "storage_placement"
