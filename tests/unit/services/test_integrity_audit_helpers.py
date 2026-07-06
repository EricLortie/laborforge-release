from unittest.mock import MagicMock
from modules.services.integrity_audit_helpers import (
    evaluate_comms_strategy_contract,
    evaluate_credit_pause_contracts,
    get_audit_boundary_definition,
)


def test_get_audit_boundary_definition_splits_runtime_and_advisory_dimensions():
    boundary = get_audit_boundary_definition()

    assert "runtime_integrity" in boundary
    assert "advisory_only" in boundary
    assert "seed/reset invariants" in boundary["runtime_integrity"]
    assert "visual UX scoring" in boundary["advisory_only"]


def test_evaluate_credit_pause_contracts_returns_paused_retryable_responses():
    result = evaluate_credit_pause_contracts()

    assert result["all_passed"] is True
    assert result["failure_count"] == 0

    for operation, payload in result["responses"].items():
        assert payload["status"] == "error", operation
        assert payload["paused"] is True, operation
        assert payload["retryable"] is True, operation
        assert payload["reason"] == "Provider credits exhausted", operation


def test_evaluate_comms_strategy_contract_detects_missing_executor_registry(monkeypatch):
    import modules.services.comms_strategy_service as comms_service_module

    class _FakeQuery:
        def order_by(self, *_args, **_kwargs):
            return self

        def first(self):
            return MagicMock(id=1)

    fake_db = MagicMock()
    fake_db.query.return_value = _FakeQuery()

    class _FakeCommsStrategyService:
        def __init__(self, _db):
            pass

        def get_config(self, _ecosystem_id):
            return {
                "ecosystem_id": 1,
                "source": "admin",
                "is_inherited": True,
                "config": {
                    "strategy_slug": "test",
                    "phase": "launch",
                    "channel_policies": {},
                    "cadence_lanes": {},
                    "watch_events": {},
                },
            }

        def get_summary(self, _ecosystem_id):
            return {
                "ecosystem_id": 1,
                "config": self.get_config(1)["config"],
                "preview": {"due_count": 0, "intents": []},
                "recent_executions": [],
                "executors": {"notifications": {}, "social": {}},
            }

    monkeypatch.setattr(comms_service_module, "CommsStrategyService", _FakeCommsStrategyService)

    result = evaluate_comms_strategy_contract(fake_db)

    assert result["all_passed"] is False
    assert any("executor registry missing 'content'" in failure for failure in result["failures"])
    assert any("executor registry missing 'email'" in failure for failure in result["failures"])
