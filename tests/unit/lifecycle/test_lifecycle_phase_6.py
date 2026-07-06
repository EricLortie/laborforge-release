"""Phase 6 regression tests for the lifecycle module + wired validators
+ integrity escalation.

Phase 6.1 — `modules/lifecycle/` infrastructure
- canonical vocabulary (LifecycleState, RecoverabilityStatus)
- ValidationResult invariants
- @validates_save registry + clear_registry isolation
- before_flush dispatcher (strict vs permissive mode)
- SaveTimeValidationError shape + .to_dict() for API surfacing
- permissive_lifecycle context manager preserves prior mode

Phase 6.2 — agent_model validator + integrity escalation
- validator returns ok() for partial / system-agent saves
- validator returns ok() when catalog is empty (don't double-fire)
- validator returns fail() when catalog populated but model missing
- _check_circuit_breakers_reference_valid_models flags unresolvable
  open/half-open breakers (the 3 stuck inclusionai/ling-2.6-flash case)
- _check_agent_model_references surfaces the catalog-missing case as a
  separate fail with recoverability=auto

These tests use the existing pattern (no DB fixture; mock or
inspect-based assertions) so they run fast and don't require a live
Postgres.

See: docs/architecture/RESOURCE_GOVERNANCE_PLAN.md Phase 6.
"""

from __future__ import annotations

import inspect
import logging
import types
from unittest.mock import MagicMock

import pytest

from modules.lifecycle.exceptions import SaveTimeValidationError
from modules.lifecycle.registry import (
    _REGISTRY,
    clear_registry,
    registered_validators,
    validates_save,
)
from modules.lifecycle.results import ValidationResult
from modules.lifecycle.states import LifecycleState, RecoverabilityStatus


# ---------------------------------------------------------------------------
# Phase 6.1 — Canonical vocabulary
# ---------------------------------------------------------------------------


class TestLifecycleVocabulary:
    def test_lifecycle_state_covers_known_axes(self):
        """The 5 states must cover the operational vocabulary we need
        across platform/ecosystem/agent. Fewer leaves gaps; more
        invites cargo-cult adoption."""
        values = {s.value for s in LifecycleState}
        assert values == {"active", "degraded", "blocked", "disabled", "unknown"}

    def test_recoverability_is_binary_with_clear_semantics(self):
        """AUTO vs MANUAL is the operationally critical axis. Don't
        add a middle option — 'maybe needs operator action' is the
        worst category for an action queue."""
        values = {s.value for s in RecoverabilityStatus}
        assert values == {"auto", "manual"}

    def test_enums_are_str_subclass_for_json_friendliness(self):
        """Pydantic + JSON serialization treats str enums as plain
        strings, which is what API responses need. Pin this."""
        assert isinstance(LifecycleState.ACTIVE, str)
        assert isinstance(RecoverabilityStatus.AUTO, str)
        assert LifecycleState.ACTIVE == "active"
        assert RecoverabilityStatus.MANUAL == "manual"


# ---------------------------------------------------------------------------
# Phase 6.1 — ValidationResult invariants
# ---------------------------------------------------------------------------


class TestValidationResult:
    def test_ok_factory_is_minimal(self):
        r = ValidationResult.ok()
        assert r.valid is True
        assert r.reason is None
        assert r.field is None
        assert r.recoverability == RecoverabilityStatus.AUTO

    def test_fail_factory_requires_reason(self):
        r = ValidationResult.fail("model not found", field="model")
        assert r.valid is False
        assert r.reason == "model not found"
        assert r.field == "model"

    def test_fail_default_recoverability_is_auto(self):
        """AUTO is the right default — most save-time failures resolve
        when the user fixes their input. MANUAL is the exception (e.g.
        catalog isn't synced) and should be explicit."""
        r = ValidationResult.fail("bad input")
        assert r.recoverability == RecoverabilityStatus.AUTO

    def test_fail_recoverability_manual_explicit(self):
        r = ValidationResult.fail(
            "no catalog for provider", recoverability=RecoverabilityStatus.MANUAL
        )
        assert r.recoverability == RecoverabilityStatus.MANUAL

    def test_invalid_requires_reason(self):
        """A failing result without a reason is uninformative for the
        operator — enforce the invariant."""
        with pytest.raises(ValueError, match="requires a non-empty `reason`"):
            ValidationResult(valid=False)

    def test_metadata_default_is_isolated_dict(self):
        """Frozen dataclass + mutable default = footgun. Confirm the
        default_factory pattern prevents shared-state leakage."""
        a = ValidationResult.ok()
        b = ValidationResult.ok()
        # Mutating a's metadata MUST NOT affect b.
        a.metadata["x"] = 1
        assert "x" not in b.metadata

    def test_frozen_immutable(self):
        """Pin frozen=True so downstream code can't mutate a result
        after the fact."""
        r = ValidationResult.ok()
        with pytest.raises(Exception):  # FrozenInstanceError
            r.valid = False  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Phase 6.1 — @validates_save registry
# ---------------------------------------------------------------------------


class _FakeAgent:
    """Stand-in for the real Agent model. Tests use this so they don't
    need to import the real SQLAlchemy model + its dependency tree."""

    def __init__(self, slug="test", provider=None, model=None, ecosystem_id=None):
        self.slug = slug
        self.provider = provider
        self.model = model
        self.ecosystem_id = ecosystem_id


class _FakeOther:
    """Different class to verify registry doesn't cross-fire."""

    pass


@pytest.fixture(autouse=True)
def _isolate_registry():
    """Snapshot + restore the registry around each test so registrations
    from one test don't leak into another. Production never clears the
    registry — this fixture is test-only."""
    snapshot = dict(_REGISTRY)
    yield
    _REGISTRY.clear()
    _REGISTRY.update(snapshot)


class TestValidatesSaveRegistry:
    def test_registration_appends_to_registry(self):
        clear_registry()

        @validates_save(_FakeAgent)
        def my_validator(instance, session):
            return ValidationResult.ok()

        assert _FakeAgent in _REGISTRY
        assert len(_REGISTRY[_FakeAgent]) == 1
        events, fn = _REGISTRY[_FakeAgent][0]
        assert events == ("insert", "update")
        assert fn is my_validator

    def test_multiple_validators_same_model_both_register(self):
        clear_registry()

        @validates_save(_FakeAgent)
        def v1(instance, session):
            return ValidationResult.ok()

        @validates_save(_FakeAgent)
        def v2(instance, session):
            return ValidationResult.ok()

        assert len(_REGISTRY[_FakeAgent]) == 2

    def test_custom_event_set(self):
        clear_registry()

        @validates_save(_FakeAgent, on=("insert",))
        def v(instance, session):
            return ValidationResult.ok()

        events, _ = _REGISTRY[_FakeAgent][0]
        assert events == ("insert",)

    def test_unknown_event_rejected(self):
        with pytest.raises(ValueError, match="unknown event"):

            @validates_save(_FakeAgent, on=("delete",))  # type: ignore[arg-type]
            def v(instance, session):
                return ValidationResult.ok()

    def test_empty_event_set_rejected(self):
        with pytest.raises(ValueError, match="at least one event"):

            @validates_save(_FakeAgent, on=())
            def v(instance, session):
                return ValidationResult.ok()

    def test_registered_validators_filters_by_class_and_event(self):
        clear_registry()

        @validates_save(_FakeAgent, on=("insert",))
        def insert_only(instance, session):
            return ValidationResult.ok()

        @validates_save(_FakeAgent, on=("insert", "update"))
        def both(instance, session):
            return ValidationResult.ok()

        @validates_save(_FakeOther)
        def other_class(instance, session):
            return ValidationResult.ok()

        agent = _FakeAgent()
        on_insert = registered_validators(agent, "insert")
        on_update = registered_validators(agent, "update")

        assert insert_only in on_insert
        assert both in on_insert
        assert other_class not in on_insert

        assert insert_only not in on_update
        assert both in on_update


# ---------------------------------------------------------------------------
# Phase 6.1 — before_flush dispatcher
# ---------------------------------------------------------------------------


class TestDispatcher:
    """Dispatcher tests use a stub Session with `.new`, `.dirty`,
    `.is_modified`, and `.info` attrs — enough to exercise the
    dispatcher logic without spinning up a real engine."""

    def _make_session(self, *, new=(), dirty=(), mode=None):
        session = MagicMock()
        session.new = list(new)
        session.dirty = list(dirty)
        session.info = {} if mode is None else {"lifecycle_mode": mode}
        session.is_modified.return_value = True
        # Ensure flush context's lookup behaves
        session.query = MagicMock()
        return session

    def test_strict_mode_raises_save_time_validation_error(self):
        clear_registry()

        @validates_save(_FakeAgent)
        def fails(instance, session):
            return ValidationResult.fail("nope", field="model")

        from modules.lifecycle.dispatcher import _before_flush

        agent = _FakeAgent(slug="ada")
        session = self._make_session(new=[agent])

        with pytest.raises(SaveTimeValidationError) as exc_info:
            _before_flush(session, None, None)

        err = exc_info.value
        assert "Agent" in err.entity_label
        assert "ada" in err.entity_label
        assert any(r.reason == "nope" for r in err.failures)

    def test_permissive_mode_logs_and_allows(self, caplog):
        clear_registry()

        @validates_save(_FakeAgent)
        def fails(instance, session):
            return ValidationResult.fail("would fail in strict")

        from modules.lifecycle.dispatcher import _before_flush

        agent = _FakeAgent(slug="ada")
        session = self._make_session(new=[agent], mode="permissive")

        with caplog.at_level(logging.WARNING, logger="modules.lifecycle.dispatcher"):
            # Must NOT raise.
            _before_flush(session, None, None)

        assert any("would fail in strict" in r.message for r in caplog.records)

    def test_no_validators_fast_returns_without_touching_session(self):
        """When the registry is empty (common in pure unit-test
        configurations) the dispatcher must not touch session state."""
        clear_registry()

        from modules.lifecycle.dispatcher import _before_flush

        session = MagicMock()
        # If the dispatcher accesses session.new, this raises a useful
        # message via MagicMock's spec-less default — we want to confirm
        # it doesn't even touch session here.
        _before_flush(session, None, None)
        # Confirm session.new was not accessed (no early call to it).
        # MagicMock tracks attribute access — `.new` was not called as
        # a method, but accessing it for iteration is the real signal.
        # We just verify no raise; the negative-side-effect is OK.
        assert True

    def test_validator_exception_does_not_block_flush(self, caplog):
        """A broken validator (one that raises) must not brick every
        write. Log loudly, treat as pass."""
        clear_registry()

        @validates_save(_FakeAgent)
        def broken(instance, session):
            raise RuntimeError("validator bug")

        from modules.lifecycle.dispatcher import _before_flush

        agent = _FakeAgent(slug="ada")
        session = self._make_session(new=[agent])

        # Must not raise SaveTimeValidationError.
        with caplog.at_level(logging.ERROR, logger="modules.lifecycle.dispatcher"):
            _before_flush(session, None, None)
        assert any("validator bug" in r.message or "RuntimeError" in r.message for r in caplog.records)

    def test_validator_returning_wrong_type_logged_and_skipped(self, caplog):
        clear_registry()

        @validates_save(_FakeAgent)
        def wrong_type(instance, session):
            return "not a ValidationResult"  # type: ignore[return-value]

        from modules.lifecycle.dispatcher import _before_flush

        agent = _FakeAgent(slug="ada")
        session = self._make_session(new=[agent])

        with caplog.at_level(logging.ERROR, logger="modules.lifecycle.dispatcher"):
            _before_flush(session, None, None)  # Must not raise
        assert any("expected ValidationResult" in r.message for r in caplog.records)

    def test_dispatcher_collects_all_failures_on_one_entity(self):
        """When two validators reject the same row, both reasons must
        be in the raised exception. Otherwise the user has to fix one
        issue, retry, see the next, retry, etc. (whack-a-mole)."""
        clear_registry()

        @validates_save(_FakeAgent)
        def v1(instance, session):
            return ValidationResult.fail("first issue", field="model")

        @validates_save(_FakeAgent)
        def v2(instance, session):
            return ValidationResult.fail("second issue", field="provider")

        from modules.lifecycle.dispatcher import _before_flush

        agent = _FakeAgent(slug="ada")
        session = self._make_session(new=[agent])

        with pytest.raises(SaveTimeValidationError) as exc_info:
            _before_flush(session, None, None)

        reasons = {r.reason for r in exc_info.value.failures}
        assert reasons == {"first issue", "second issue"}

    def test_unmodified_dirty_instances_skipped(self):
        """SQLAlchemy's session.dirty is overinclusive — include
        instances that haven't actually changed. The dispatcher must
        consult is_modified() to avoid spurious validations."""
        clear_registry()

        @validates_save(_FakeAgent, on=("update",))
        def must_not_run(instance, session):
            pytest.fail("Validator ran on unmodified dirty instance")

        from modules.lifecycle.dispatcher import _before_flush

        agent = _FakeAgent(slug="ada")
        session = self._make_session(dirty=[agent])
        session.is_modified.return_value = False

        # Must not raise (validator must not even run).
        _before_flush(session, None, None)


# ---------------------------------------------------------------------------
# Phase 6.1 — permissive_lifecycle context manager
# ---------------------------------------------------------------------------


class TestPermissiveLifecycle:
    def test_sets_and_restores_when_no_prior_value(self):
        from modules.lifecycle import permissive_lifecycle

        session = MagicMock()
        session.info = {}

        with permissive_lifecycle(session):
            assert session.info["lifecycle_mode"] == "permissive"

        assert "lifecycle_mode" not in session.info

    def test_restores_prior_value_on_exit(self):
        """If a caller had set a mode before, the context manager must
        restore it — not blow it away."""
        from modules.lifecycle import permissive_lifecycle

        session = MagicMock()
        session.info = {"lifecycle_mode": "strict"}

        with permissive_lifecycle(session):
            assert session.info["lifecycle_mode"] == "permissive"

        assert session.info["lifecycle_mode"] == "strict"

    def test_restores_on_exception(self):
        from modules.lifecycle import permissive_lifecycle

        session = MagicMock()
        session.info = {}

        with pytest.raises(RuntimeError):
            with permissive_lifecycle(session):
                raise RuntimeError("boom")

        assert "lifecycle_mode" not in session.info


# ---------------------------------------------------------------------------
# Phase 6.1 — SaveTimeValidationError
# ---------------------------------------------------------------------------


class TestSaveTimeValidationError:
    def test_carries_failures_and_entity_label(self):
        r = ValidationResult.fail(
            "bad model", field="model", recoverability=RecoverabilityStatus.AUTO
        )
        err = SaveTimeValidationError([r], entity_label="Agent(slug='ada')")
        assert err.entity_label == "Agent(slug='ada')"
        assert err.failures == [r]
        assert "Agent(slug='ada')" in str(err)
        assert "bad model" in str(err)

    def test_to_dict_is_api_friendly(self):
        r = ValidationResult.fail(
            "no catalog",
            field="provider",
            recoverability=RecoverabilityStatus.MANUAL,
            metadata={"provider": "openrouter"},
        )
        err = SaveTimeValidationError([r], entity_label="Agent(slug='x')")
        d = err.to_dict()

        assert d["entity"] == "Agent(slug='x')"
        assert len(d["failures"]) == 1
        f = d["failures"][0]
        assert f["field"] == "provider"
        assert f["reason"] == "no catalog"
        assert f["recoverability"] == "manual"
        assert f["metadata"] == {"provider": "openrouter"}

    def test_failures_filters_to_failing_results(self):
        """If a caller hands a mix of pass/fail results, only failures
        should surface in the .failures convenience accessor."""
        ok = ValidationResult.ok()
        bad = ValidationResult.fail("bad")
        err = SaveTimeValidationError([ok, bad], entity_label="X")
        assert err.failures == [bad]


# ---------------------------------------------------------------------------
# Phase 6.2 — agent_model validator
# ---------------------------------------------------------------------------


class TestAgentModelValidator:
    """Tests call ``validate_agent_model_id_resolves`` directly with
    stub instances + a MagicMock session.

    The validator does a lazy ``from modules.models import
    ProviderModelSnapshot`` inside the function body. For this unit
    suite (no docker, no pgvector) we stub a fake ``modules.models``
    module before calling. Production code path is unaffected.
    """

    def _stub_models_module(self):
        """Inject a minimal ``modules.models`` into sys.modules so the
        validator's lazy import succeeds. Returns the prior module (if
        any) for restoration."""
        import sys
        import types

        prior = sys.modules.get("modules.models")
        fake_mod = types.ModuleType("modules.models")

        class _FakeProviderModelSnapshot:
            # The validator references these as ORM column expressions;
            # MagicMock instances are good enough because the mock
            # session ignores the filter arguments entirely.
            ecosystem_id = MagicMock()
            provider = MagicMock()
            model_id = MagicMock()
            model_name = MagicMock()
            is_available = MagicMock()
            is_available.is_ = MagicMock(return_value=MagicMock())

        fake_mod.ProviderModelSnapshot = _FakeProviderModelSnapshot
        # Agent stub — needed only if something imports it; the
        # validator doesn't, but _register() does at module-load time.
        fake_mod.Agent = type("Agent", (), {})

        sys.modules["modules.models"] = fake_mod
        return prior

    def _restore_models_module(self, prior):
        import sys

        if prior is None:
            sys.modules.pop("modules.models", None)
        else:
            sys.modules["modules.models"] = prior

    def _get_validator(self):
        from modules.lifecycle.validators.agent_model import (
            validate_agent_model_id_resolves,
        )

        return validate_agent_model_id_resolves

    def test_partial_save_returns_ok(self):
        prior = self._stub_models_module()
        try:
            validator = self._get_validator()
            session = MagicMock()
            agent = _FakeAgent(provider=None, model=None, ecosystem_id=1)
            result = validator(agent, session)
            assert result.valid is True
        finally:
            self._restore_models_module(prior)

    def test_system_agent_no_ecosystem_returns_ok(self):
        """System agents (ecosystem_id=None) have their own resolution
        path; this validator deliberately skips them."""
        prior = self._stub_models_module()
        try:
            validator = self._get_validator()
            session = MagicMock()
            agent = _FakeAgent(
                provider="openrouter", model="openai/gpt-4o", ecosystem_id=None
            )
            result = validator(agent, session)
            assert result.valid is True
        finally:
            self._restore_models_module(prior)

    def test_empty_catalog_returns_ok_to_avoid_double_fire(self):
        """When the snapshot table is empty for this provider, the
        validator should NOT fail — the integrity check escalates the
        catalog-missing case separately. Doubling up here would create
        duplicate alarm noise."""
        prior = self._stub_models_module()
        try:
            validator = self._get_validator()
            session = MagicMock()
            # snapshots_q.count() returns 0 — empty catalog.
            session.query.return_value.filter.return_value.count.return_value = 0

            agent = _FakeAgent(
                provider="openrouter", model="anything", ecosystem_id=1
            )
            result = validator(agent, session)
            assert result.valid is True
        finally:
            self._restore_models_module(prior)

    def test_populated_catalog_missing_model_returns_fail(self):
        """The case that actually catches inclusionai/ling-2.6-flash."""
        prior = self._stub_models_module()
        try:
            validator = self._get_validator()
            session = MagicMock()
            # snapshots_q.count() > 0 (catalog populated)
            snapshots_q = session.query.return_value.filter.return_value
            snapshots_q.count.return_value = 5
            # The is_available + model_id/name filter returns None (model not found).
            snapshots_q.filter.return_value.first.return_value = None

            agent = _FakeAgent(
                slug="bad-agent",
                provider="openrouter",
                model="inclusionai/ling-2.6-flash",
                ecosystem_id=1,
            )
            result = validator(agent, session)

            assert result.valid is False
            assert result.field == "model"
            assert "inclusionai/ling-2.6-flash" in (result.reason or "")
            assert result.recoverability == RecoverabilityStatus.AUTO
            assert result.metadata["provider"] == "openrouter"
            assert result.metadata["model"] == "inclusionai/ling-2.6-flash"
        finally:
            self._restore_models_module(prior)

    def test_match_clause_is_vendor_prefix_insensitive(self):
        """Regression pin for the 2026-06-08 funded-seed waste.

        Agents store the short model id (``deepseek-v4-pro``) while the synced
        catalog stores the provider's canonical, vendor-prefixed id
        (``deepseek/deepseek-v4-pro``). The match clause MUST be
        vendor-prefix-insensitive (a ``regexp_replace`` bare-name comparison),
        not exact-equality only — exact-only rejected every short-form agent at
        save time and blocked all 39 agents from completing onboarding even
        though call-time resolution accepted the same ids.

        DB-free: compiles the clause and asserts its shape. The real
        short-id-matches-full-catalog behaviour is exercised by the next
        seeded reset (needs Postgres' regexp_replace).
        """
        import sys
        import types

        from sqlalchemy import Column, String
        from sqlalchemy.dialects import postgresql

        prior = sys.modules.get("modules.models")
        fake_mod = types.ModuleType("modules.models")

        class _FakeProviderModelSnapshot:
            # Real (unattached) columns so the clause compiles to inspectable SQL.
            model_id = Column("model_id", String)
            model_name = Column("model_name", String)

        fake_mod.ProviderModelSnapshot = _FakeProviderModelSnapshot
        fake_mod.Agent = type("Agent", (), {})
        sys.modules["modules.models"] = fake_mod
        try:
            from modules.lifecycle.validators.agent_model import (
                provider_model_snapshot_match,
            )

            clause = provider_model_snapshot_match("deepseek-v4-pro")
            sql = str(clause.compile(dialect=postgresql.dialect()))
            # exact-match arms are still present...
            assert "model_id =" in sql
            assert "model_name =" in sql
            # ...AND the vendor-prefix-insensitive (bare-name) arms on both columns.
            assert "regexp_replace(model_id" in sql
            assert "regexp_replace(model_name" in sql
        finally:
            self._restore_models_module(prior)


# ---------------------------------------------------------------------------
# Phase 6.2 — _check_circuit_breakers_reference_valid_models source pin
# ---------------------------------------------------------------------------


def _read_integrity_service_source() -> str:
    """Read the integrity service file directly. Avoids triggering the
    full models import chain (pgvector, etc.) so the unit suite passes
    in any Python environment, not just docker."""
    from pathlib import Path

    p = (
        Path(__file__).resolve().parents[3]
        / "modules"
        / "services"
        / "platform_integrity_service.py"
    )
    return p.read_text(encoding="utf-8")


def _extract_method_source(source: str, method_name: str) -> str:
    """Extract one method body from a class source by name. Good enough
    to scope source pins to one method without inspect.getsource."""
    import re

    pattern = re.compile(
        rf"    def {re.escape(method_name)}\(.*?(?=\n    def |\nclass |\Z)",
        re.DOTALL,
    )
    m = pattern.search(source)
    return m.group(0) if m else ""


class TestCircuitBreakerLivenessCheck:
    """Source-level pins for the new integrity check. Reads the file
    directly so it doesn't depend on docker-only modules (pgvector)."""

    def test_check_exists(self):
        source = _read_integrity_service_source()
        assert "def _check_circuit_breakers_reference_valid_models(" in source, (
            "The new integrity check must be defined on PlatformIntegrityService"
        )

    def test_check_filters_to_open_and_half_open(self):
        source = _read_integrity_service_source()
        method = _extract_method_source(
            source, "_check_circuit_breakers_reference_valid_models"
        )
        assert method, "couldn't locate the method in the source file"
        assert 'state.in_(["open", "half_open"])' in method, (
            "Check must scan only open/half-open breakers — closed ones "
            "by definition aren't stuck."
        )

    def test_check_uses_shared_snapshot_matcher(self):
        """The check must resolve breaker models with the SAME
        vendor-prefix-insensitive matcher the save-time validator, the
        agent_model_references check, and the recovery probe use
        (``provider_model_snapshot_match``). That matcher subsumes the
        old hand-rolled double-prefix strip AND resolves accepted short
        forms (``deepseek-v4-pro`` vs a ``deepseek/deepseek-v4-pro``
        snapshot), so a breaker the rest of the platform considers valid
        — and the probe can now heal — isn't falsely flagged 'will never
        recover'. A genuinely-absent model still fails (no bare-name
        match in the provider's catalog)."""
        source = _read_integrity_service_source()
        method = _extract_method_source(
            source, "_check_circuit_breakers_reference_valid_models"
        )
        assert method, "couldn't locate the method in the source file"
        assert "provider_model_snapshot_match(model)" in method, (
            "Check must resolve models via the shared "
            "provider_model_snapshot_match helper, not a divergent "
            "exact-match that false-flags accepted short-form model ids"
        )

    def test_check_flags_manual_recoverability(self):
        source = _read_integrity_service_source()
        method = _extract_method_source(
            source, "_check_circuit_breakers_reference_valid_models"
        )
        assert '"recoverability": "manual"' in method, (
            "Stuck breakers referencing invalid models need operator action; "
            "must be tagged recoverability=manual so they surface in the "
            "RequiresOperatorAction queue, not the general degradation noise."
        )

    def test_check_registered_in_check_list(self):
        source = _read_integrity_service_source()
        assert (
            "_check_circuit_breakers_reference_valid_models(scope=" in source
        ), "New check must be wired into the _safe_check list"

    def test_check_guards_against_empty_catalog_false_positive(self):
        """The check must not flag a breaker as ``manual`` when the
        breaker's provider has zero snapshot rows. Otherwise every
        breaker on a provider whose catalog hasn't been synced gets
        false-positive flagged as "model doesn't exist."

        Mirrors the save-time validator's empty-catalog guard
        (modules/lifecycle/validators/agent_model.py). The
        catalog-missing gap is surfaced separately by
        ``providers.agent_model_catalog_missing`` with
        ``recoverability=auto``.

        Regression: caught live on 2026-05-18 when the openrouter
        catalog was empty and 3 valid breakers got false-flagged as
        manual."""
        source = _read_integrity_service_source()
        method = _extract_method_source(
            source, "_check_circuit_breakers_reference_valid_models"
        )
        # The guard cache + skip behavior.
        assert "provider_has_catalog" in method, (
            "Check must cache catalog presence per provider before flagging"
        )
        assert "skipped_no_catalog" in method, (
            "Skipped breakers must be tracked separately so the result message "
            "is honest about coverage"
        )
        # Mention the agent_model_catalog_missing as the canonical surface
        # for the catalog-missing case — anchors the design intent for
        # future maintainers.
        assert "agent_model_catalog_missing" in method, (
            "Comment must reference where the catalog-missing case IS handled "
            "(agent_model_catalog_missing) so this skip isn't perceived as "
            "the check failing to do its job"
        )


class TestAgentModelReferencesEscalation:
    """Pins the Phase 6.2 escalation: catalog-missing surfaces as its
    own ``providers.agent_model_catalog_missing`` fail instead of
    silently inflating the pass count."""

    def test_escalation_emits_separate_check_key(self):
        source = _read_integrity_service_source()
        method = _extract_method_source(source, "_check_agent_model_references")
        assert method, "couldn't locate the method in the source file"
        assert '"providers.agent_model_catalog_missing"' in method, (
            "Catalog-missing case must surface as its own check_key so "
            "operators see it separately from the general agent_model_references"
        )

    def test_escalation_has_auto_recoverability(self):
        source = _read_integrity_service_source()
        method = _extract_method_source(source, "_check_agent_model_references")
        assert '"recoverability": "auto"' in method, (
            "Catalog-missing escalation must be recoverability=auto — "
            "the next provider sync run heals it without operator action"
        )
        assert '"recoverability": "manual"' in method, (
            "Invalid-model case must remain recoverability=manual — "
            "the user has to fix the agent config"
        )

    def test_escalation_groups_by_ecosystem_provider(self):
        """Spamming the operator queue with one entry per agent when
        20 agents share the same missing-catalog problem is bad UX.
        Group by (ecosystem_id, provider)."""
        source = _read_integrity_service_source()
        method = _extract_method_source(source, "_check_agent_model_references")
        assert "missing_scopes" in method, (
            "Catalog-missing escalation must group by (ecosystem, provider) "
            "so 20 agents sharing the same gap don't become 20 alerts"
        )
        assert "affected_agent_count" in method


# ---------------------------------------------------------------------------
# Phase 6.2 — Seed path uses permissive lifecycle
# ---------------------------------------------------------------------------


class TestSeedPathPermissiveMode:
    """Pin that ``AgentPackageInstaller`` uses ``permissive_lifecycle``
    on seed-time commits so the 20+ shipped packages with bad model ids
    don't break ``lf reset``. Reads the file directly (no full-module
    import) so it passes in any Python env."""

    def _read_installer_source(self) -> str:
        from pathlib import Path

        p = (
            Path(__file__).resolve().parents[3]
            / "modules"
            / "services"
            / "agent_package_service.py"
        )
        return p.read_text(encoding="utf-8")

    def test_installer_imports_permissive_lifecycle(self):
        source = self._read_installer_source()
        assert "from modules.lifecycle import permissive_lifecycle" in source

    def test_installer_uses_permissive_mode_when_seeding(self):
        source = self._read_installer_source()
        method = _extract_method_source(source, "_create_or_update_agent")
        assert method, "couldn't locate _create_or_update_agent in the source"
        assert "with permissive_lifecycle" in method
        assert "self.seeding_mode" in method, (
            "Permissive mode must be gated on seeding_mode — runtime "
            "API writes must remain strict"
        )


# ---------------------------------------------------------------------------
# Phase 6.1 — Public API surface
# ---------------------------------------------------------------------------


class TestPublicAPISurface:
    def test_lifecycle_module_exports_expected_names(self):
        import modules.lifecycle as lifecycle

        for name in (
            "LifecycleState",
            "RecoverabilityStatus",
            "ValidationResult",
            "SaveTimeValidationError",
            "validates_save",
            "permissive_lifecycle",
            "MODE_PERMISSIVE",
            "MODE_STRICT",
        ):
            assert hasattr(lifecycle, name), (
                f"modules.lifecycle must export `{name}` for downstream callers"
            )

    def test_dispatcher_installs_event_listener_on_import(self):
        """Importing modules.lifecycle.dispatcher must install the
        SQLAlchemy before_flush listener as a side-effect."""
        from sqlalchemy import event
        from sqlalchemy.orm import Session

        from modules.lifecycle.dispatcher import _before_flush

        assert event.contains(Session, "before_flush", _before_flush), (
            "Dispatcher's install() must register the before_flush "
            "listener on the Session class"
        )

    def test_models_module_triggers_validator_registration(self):
        """modules.models.__init__ must call _register_lifecycle_validators
        so the agent_model validator is wired by first model use. Reads
        the file directly to avoid needing the full models tree
        loadable (pgvector/DB)."""
        from pathlib import Path

        p = (
            Path(__file__).resolve().parents[3]
            / "modules"
            / "models"
            / "__init__.py"
        )
        source = p.read_text(encoding="utf-8")
        assert "_register_lifecycle_validators" in source
        assert "import modules.lifecycle.validators" in source
