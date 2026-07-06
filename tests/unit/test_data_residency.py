"""Data-residency / region-pinning tests (Phase 6.4).

The Canadian-government strategic target named in the launch plan
requires data-residency guarantees: tenant data lives in Canadian
GCP regions (northamerica-northeast1 etc.), and cross-region calls
are rejected at the network boundary.

The platform has a data-residency MODEL — `DataResidencyPolicy` and
`EcosystemDataResidencyConfig` in modules/_models_core.py — but the
ENFORCEMENT layer (a service that gates cross-region storage / API
calls) hasn't been built yet. These tests:

  1. Pin the data model contract so the schema can't silently regress.
  2. Verify the data model supports the Canadian-government residency
     shape (region pinning + cross-region rejection strategy).
  3. Document the absence of an enforcement service as a known gap.

Per-call enforcement tests belong with the service implementation
when it lands. The MVP here is "the data model is ready for the
enforcement work."

Run:
    docker exec laborforge-dev-api-1 pytest tests/unit/test_data_residency.py -v
"""

from __future__ import annotations

import uuid

import pytest


# ---------------------------------------------------------------------------
# Schema contract
# ---------------------------------------------------------------------------


class TestResidencyModels:
    def test_data_residency_policy_imports(self):
        from modules.models import DataResidencyPolicy
        assert DataResidencyPolicy is not None

    def test_ecosystem_residency_config_imports(self):
        from modules.models import EcosystemDataResidencyConfig
        assert EcosystemDataResidencyConfig is not None

    def test_policy_has_required_columns(self):
        from modules.models import DataResidencyPolicy
        cols = {c.name for c in DataResidencyPolicy.__table__.columns}
        required = {
            "policy_name",
            "display_name",
            "policy_type",
            "default_strategy",
            "strategy_config",  # JSONB for region lists, fallback behavior, etc.
            "is_system_default",
            "is_active",
        }
        missing = required - cols
        assert not missing, f"DataResidencyPolicy missing columns: {missing}"

    def test_ecosystem_config_links_to_policy_and_ecosystem(self):
        from modules.models import EcosystemDataResidencyConfig
        cols = {c.name for c in EcosystemDataResidencyConfig.__table__.columns}
        assert "ecosystem_id" in cols
        assert "data_residency_policy_id" in cols
        assert "custom_strategy_config" in cols, (
            "custom_strategy_config is required so individual ecosystems "
            "can override per-policy defaults (e.g. tighter region list "
            "than the policy's baseline)"
        )

    def test_ecosystem_config_is_unique_per_ecosystem(self):
        """Each ecosystem should have AT MOST ONE residency config.
        Without uniqueness, conflicting policies could attach to the
        same ecosystem and the active policy becomes ambiguous."""
        from modules.models import EcosystemDataResidencyConfig
        # The model declares unique=True on ecosystem_id (per
        # modules/_models_core.py:11385). Verify it's enforced via the
        # Column.unique flag.
        for col in EcosystemDataResidencyConfig.__table__.columns:
            if col.name == "ecosystem_id":
                assert col.unique, (
                    "ecosystem_id must be unique on "
                    "ecosystem_data_residency_configs"
                )


# ---------------------------------------------------------------------------
# Canadian-government policy shape — can the data model express it?
# ---------------------------------------------------------------------------


class TestCanadianGovernmentPolicyShape:
    """Verify a residency policy carrying Canadian region pins can be
    stored, retrieved, and applied to an ecosystem end-to-end."""

    def test_can_create_canadian_residency_policy_with_region_list(self):
        from modules.database import SessionLocal
        from modules.models import DataResidencyPolicy

        db = SessionLocal()
        name = f"canada-gov-test-{uuid.uuid4().hex[:8]}"
        policy = DataResidencyPolicy(
            policy_name=name,
            display_name="Canadian Government",
            description="Tenant data confined to Canadian GCP regions",
            policy_type="region_pin",
            default_strategy="reject_cross_region",
            strategy_config={
                "allowed_regions": [
                    "northamerica-northeast1",
                    "northamerica-northeast2",
                ],
                "denied_regions": "*",  # everything not on the allow-list
                "on_violation": "reject",  # alternative: "log_only", "warn"
                "compliance_frameworks": ["PIPEDA", "ITSG-33"],
            },
            is_system_default=False,
            is_active=True,
        )
        db.add(policy)
        db.commit()

        try:
            reloaded = (
                db.query(DataResidencyPolicy)
                .filter(DataResidencyPolicy.policy_name == name)
                .first()
            )
            assert reloaded is not None
            cfg = reloaded.strategy_config
            assert "northamerica-northeast1" in cfg["allowed_regions"]
            assert cfg["on_violation"] == "reject"
            assert "PIPEDA" in cfg["compliance_frameworks"]
        finally:
            db.delete(policy)
            db.commit()
            db.close()

    def test_can_attach_policy_to_ecosystem(self):
        from modules.database import SessionLocal
        from modules.models import (
            DataResidencyPolicy,
            Ecosystem,
            EcosystemDataResidencyConfig,
        )

        db = SessionLocal()
        eco = Ecosystem(
            name=f"Residency-Test-{uuid.uuid4().hex[:8]}",
            slug=f"residency-test-{uuid.uuid4().hex[:8]}",
            description="ephemeral",
            is_active=True,
        )
        policy = DataResidencyPolicy(
            policy_name=f"attach-test-{uuid.uuid4().hex[:8]}",
            display_name="Attach Test",
            policy_type="region_pin",
            default_strategy="reject_cross_region",
            strategy_config={"allowed_regions": ["northamerica-northeast1"]},
        )
        db.add(eco)
        db.add(policy)
        db.flush()

        cfg = EcosystemDataResidencyConfig(
            ecosystem_id=eco.id,
            data_residency_policy_id=policy.id,
            custom_strategy_config=None,
        )
        db.add(cfg)
        db.commit()

        try:
            reloaded_eco = (
                db.query(Ecosystem).filter(Ecosystem.id == eco.id).first()
            )
            assert reloaded_eco.data_residency_config is not None
            assert (
                reloaded_eco.data_residency_config.data_residency_policy_id
                == policy.id
            )
        finally:
            db.delete(cfg)
            db.delete(eco)
            db.delete(policy)
            db.commit()
            db.close()


# ---------------------------------------------------------------------------
# Enforcement — the gap is closed; assert the contract
# ---------------------------------------------------------------------------
# These were the TestEnforcementGap gap-doc tests. The enforcement service
# landed at modules/services/data_residency_service.py (AEP Phase 2), so —
# per the old tests' own instructions — they are upgraded to real
# cross-region rejection coverage. Pure-unit: the DB is mocked.


def _service_with(policy_strategy, custom=None):
    """A DataResidencyService whose tenant carries the given policy."""
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from modules.services.data_residency_service import DataResidencyService

    row = SimpleNamespace(
        policy=SimpleNamespace(
            policy_name="test-policy",
            is_active=True,
            strategy_config=policy_strategy,
        ),
        custom_strategy_config=custom,
    )
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = row
    return DataResidencyService(db, ecosystem_id=7)


CANADA_PIN = {
    "allowed_regions": ["northamerica-northeast1", "northamerica-northeast2"],
    "denied_regions": "*",
    "on_violation": "reject",
    "compliance_frameworks": ["PIPEDA", "ITSG-33"],
}


class TestEnforcement:
    def test_cross_region_transfer_rejected(self):
        decision = _service_with(CANADA_PIN).check_region("us-east1")
        assert decision.violation and not decision.allowed and decision.enforced

    def test_in_region_transfer_allowed(self):
        decision = _service_with(CANADA_PIN).check_region("northamerica-northeast1")
        assert decision.allowed and not decision.violation

    def test_unknown_destination_rejected_under_pin(self):
        """A region-pin policy demands provable compliance — an unknown
        destination is a violation, not a pass."""
        decision = _service_with(CANADA_PIN).check_region(None)
        assert decision.violation and not decision.allowed

    def test_warn_mode_surfaces_violation_but_proceeds(self):
        strategy = {**CANADA_PIN, "on_violation": "warn"}
        decision = _service_with(strategy).check_region("us-east1")
        assert decision.violation and decision.allowed and not decision.enforced

    def test_no_policy_is_unconstrained(self):
        from unittest.mock import MagicMock

        from modules.services.data_residency_service import DataResidencyService

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        decision = DataResidencyService(db, ecosystem_id=7).check_region("anywhere")
        assert decision.allowed and not decision.violation

    def test_custom_overlay_tightens_policy(self):
        decision = _service_with(
            CANADA_PIN,
            custom={"allowed_regions": ["northamerica-northeast1"]},
        ).check_region("northamerica-northeast2")
        assert decision.violation  # custom overlay narrowed the pin

    def test_assertion_carries_frameworks(self):
        assertion = _service_with(CANADA_PIN).get_assertion()
        assert assertion.has_policy
        assert "PIPEDA" in assertion.compliance_frameworks
        assert assertion.on_violation == "reject"

    def test_read_failure_fails_closed(self):
        from unittest.mock import MagicMock

        from modules.services.data_residency_service import DataResidencyService

        db = MagicMock()
        db.query.side_effect = RuntimeError("db down")
        decision = DataResidencyService(db, ecosystem_id=7).check_region(
            "northamerica-northeast1"
        )
        assert not decision.allowed and decision.enforced

    def test_instance_check_uses_instance_region(self):
        from unittest.mock import patch

        with patch(
            "modules.services.data_residency_service.get_instance_region",
            return_value="northamerica-northeast2",
        ):
            decision = _service_with(CANADA_PIN).check_instance()
        assert decision.allowed
        with patch(
            "modules.services.data_residency_service.get_instance_region",
            return_value="europe-west1",
        ):
            decision = _service_with(CANADA_PIN).check_instance()
        assert decision.violation and not decision.allowed

    def test_unasserted_instance_region_violates_pin(self):
        from unittest.mock import patch

        with patch(
            "modules.services.data_residency_service.get_instance_region",
            return_value=None,
        ):
            decision = _service_with(CANADA_PIN).check_instance()
        assert decision.violation

    def test_fleet_sweep_reports_violations(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock, patch

        from modules.services.data_residency_service import (
            check_instance_residency_all,
        )

        db = MagicMock()
        db.query.return_value.all.return_value = [(7,)]
        row = SimpleNamespace(
            policy=SimpleNamespace(
                policy_name="test-policy", is_active=True,
                strategy_config=CANADA_PIN,
            ),
            custom_strategy_config=None,
        )
        db.query.return_value.filter.return_value.first.return_value = row
        with patch(
            "modules.services.data_residency_service.get_instance_region",
            return_value="europe-west1",
        ):
            violations = check_instance_residency_all(db)
        assert len(violations) == 1
        assert violations[0]["ecosystem_id"] == 7
        assert violations[0]["enforced"] is True
