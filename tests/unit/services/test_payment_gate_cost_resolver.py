"""Pay-gate cost resolution cascade.

Tests :func:`resolve_payment_cost` against a fake cascading-config
result so we don't need DB/seed infrastructure for these. The
resolver order is:

1. caller override (inner-gate path)
2. cascading config ``tools.<name>`` / ``actions.<key>``
3. decorator default
4. ``action_costs.py`` static table
5. zero fallback

Each test pins one layer.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from modules.services.payment_gate_service import resolve_payment_cost


class _FakeConfig:
    """Stand-in for CascadingConfigManager.get_payments_config."""

    def __init__(self, payments_config):
        self._cfg = payments_config

    def get_payments_config(self, ecosystem_id):
        return dict(self._cfg), "ecosystem", False


def _fake_cascading(payments_config):
    """Patch the CascadingConfigManager constructor to return a fake
    that returns the given payments_config."""
    return patch(
        "modules.cascading_config.CascadingConfigManager",
        lambda db: _FakeConfig(payments_config),
    )


DEFAULT_CFG = {
    "enabled": True,
    "placeholder_only": True,
    "default_currency": "usd",
    "min_cents": None,
    "max_cents": None,
    "markup_pct": 0,
    "tools": {},
    "actions": {},
}


class TestResolverCascade:
    def test_caller_override_wins(self):
        cfg = dict(DEFAULT_CFG, tools={"foo": {"cents": 100}})
        with _fake_cascading(cfg):
            resolved = resolve_payment_cost(
                db=None,
                ecosystem_id=42,
                tool_name="foo",
                output_key=None,
                decorator_cents=999,
                decorator_currency="usd",
                decorator_basis="tool_cost",
                override_cents=7,
            )
        assert resolved.amount_cents == 7
        assert resolved.basis == "dynamic"
        assert "caller override" in resolved.basis_detail

    def test_ecosystem_tool_override_beats_decorator(self):
        cfg = dict(
            DEFAULT_CFG,
            tools={"foo": {"cents": 250, "basis": "tool_cost"}},
        )
        with _fake_cascading(cfg):
            resolved = resolve_payment_cost(
                db=None,
                ecosystem_id=42,
                tool_name="foo",
                output_key=None,
                decorator_cents=999,
                decorator_currency="usd",
                decorator_basis="tool_cost",
            )
        assert resolved.amount_cents == 250
        assert "ecosystem cascading_config override" in resolved.basis_detail

    def test_ecosystem_action_override_beats_decorator(self):
        cfg = dict(
            DEFAULT_CFG,
            actions={"premium_action": {"cents": 75, "basis": "flat"}},
        )
        with _fake_cascading(cfg):
            resolved = resolve_payment_cost(
                db=None,
                ecosystem_id=42,
                tool_name=None,
                output_key="premium_action",
                decorator_cents=999,
                decorator_currency="usd",
                decorator_basis="tool_cost",
            )
        assert resolved.amount_cents == 75
        assert "action:premium_action" in resolved.basis_detail

    def test_decorator_default_when_no_overrides(self):
        with _fake_cascading(dict(DEFAULT_CFG)):
            resolved = resolve_payment_cost(
                db=None,
                ecosystem_id=42,
                tool_name="not_in_config",
                output_key=None,
                decorator_cents=42,
                decorator_currency="cad",
                decorator_basis="decorator_default",
            )
        assert resolved.amount_cents == 42
        assert resolved.currency_code == "cad"
        assert resolved.basis == "decorator_default"
        assert "decorator default" in resolved.basis_detail

    def test_action_costs_fallback(self):
        # No override, no decorator default, but tool exists in
        # action_costs.py DEFAULT_TOOL_COSTS (e.g. "generate_image").
        with _fake_cascading(dict(DEFAULT_CFG)):
            resolved = resolve_payment_cost(
                db=None,
                ecosystem_id=42,
                tool_name="generate_image",
                output_key=None,
                decorator_cents=None,
                decorator_currency=None,
                decorator_basis=None,
            )
        assert resolved.amount_cents > 0
        assert resolved.basis == "tool_cost"
        assert "action_costs.py default" in resolved.basis_detail

    def test_zero_fallback_when_no_data(self):
        with _fake_cascading(dict(DEFAULT_CFG)):
            resolved = resolve_payment_cost(
                db=None,
                ecosystem_id=42,
                tool_name="totally_unknown_tool_xyz",
                output_key=None,
                decorator_cents=None,
                decorator_currency=None,
                decorator_basis=None,
            )
        assert resolved.amount_cents == 0
        assert resolved.basis == "flat"
        assert "no pricing data" in resolved.basis_detail


class TestResolverModifiers:
    def test_markup_pct_inflates_cost(self):
        cfg = dict(DEFAULT_CFG, markup_pct=20)
        with _fake_cascading(cfg):
            resolved = resolve_payment_cost(
                db=None,
                ecosystem_id=42,
                tool_name="foo",
                output_key=None,
                decorator_cents=100,
                decorator_currency="usd",
                decorator_basis="flat",
            )
        # 100 cents + 20% markup → 120.
        assert resolved.amount_cents == 120
        assert "20% markup" in resolved.basis_detail

    def test_min_cents_floor_enforced(self):
        cfg = dict(DEFAULT_CFG, min_cents=50)
        with _fake_cascading(cfg):
            resolved = resolve_payment_cost(
                db=None,
                ecosystem_id=42,
                tool_name="foo",
                output_key=None,
                decorator_cents=10,
                decorator_currency="usd",
                decorator_basis="flat",
            )
        assert resolved.amount_cents == 50
        assert "bumped to min" in resolved.basis_detail

    def test_max_cents_ceiling_enforced(self):
        cfg = dict(DEFAULT_CFG, max_cents=200)
        with _fake_cascading(cfg):
            resolved = resolve_payment_cost(
                db=None,
                ecosystem_id=42,
                tool_name="foo",
                output_key=None,
                decorator_cents=1000,
                decorator_currency="usd",
                decorator_basis="flat",
            )
        assert resolved.amount_cents == 200
        assert "capped at max" in resolved.basis_detail

    def test_currency_normalized_to_lowercase(self):
        with _fake_cascading(dict(DEFAULT_CFG, default_currency="USD")):
            resolved = resolve_payment_cost(
                db=None,
                ecosystem_id=42,
                tool_name="foo",
                output_key=None,
                decorator_cents=10,
                decorator_currency="CAD",
                decorator_basis="flat",
            )
        assert resolved.currency_code == "cad"
