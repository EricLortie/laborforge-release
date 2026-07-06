"""Unit tests for the cascade getter that supplies maturity thresholds.

Exercises ``CascadingConfigManager.get_capability_maturity_thresholds`` with a mock session and a
patched ``get_setting`` so the new defaults + override-merge logic is verified without a database.
"""
from unittest.mock import MagicMock

from modules.capability_expression import MaturityThresholds
from modules.cascading_config import CascadingConfigManager

_FIELDS = {
    "proven_once_min_executions",
    "proven_once_min_success_rate",
    "reliable_min_executions",
    "reliable_min_window_days",
    "reliable_min_success_rate",
    "reliable_min_consistency",
}


def _manager() -> CascadingConfigManager:
    # db is never queried — get_setting is patched per-test — but pass a mock so __init__ doesn't
    # open a real SessionLocal.
    return CascadingConfigManager(db=MagicMock())


def test_returns_authoritative_defaults_when_nothing_is_configured():
    cm = _manager()
    cm.get_setting = lambda ecosystem_id, key, default=None: default  # nothing set anywhere
    t = cm.get_capability_maturity_thresholds(1)
    assert set(t) == _FIELDS
    assert t["proven_once_min_executions"] == 5
    assert t["reliable_min_success_rate"] == 0.95
    assert t["reliable_min_consistency"] == 0.9


def test_tenant_override_merges_over_defaults():
    cm = _manager()
    cm.get_setting = lambda ecosystem_id, key, default=None: {"reliable_min_success_rate": 0.99}
    t = cm.get_capability_maturity_thresholds(42)
    assert t["reliable_min_success_rate"] == 0.99  # overridden
    assert t["proven_once_min_executions"] == 5    # default retained for unset keys


def test_partial_or_null_override_does_not_clobber_defaults():
    cm = _manager()
    # A null value in the override must not blank out a default.
    cm.get_setting = lambda ecosystem_id, key, default=None: {"reliable_min_executions": None}
    t = cm.get_capability_maturity_thresholds(1)
    assert t["reliable_min_executions"] == 30


def test_getter_output_constructs_a_valid_contract_thresholds():
    cm = _manager()
    cm.get_setting = lambda ecosystem_id, key, default=None: default
    t = MaturityThresholds.from_cascading_config(cm, ecosystem_id=1)
    assert t.reliable_min_consistency == 0.9
    assert t.proven_once_min_success_rate == 0.8
