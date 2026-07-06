"""Pay-gate metadata stamping on the @mcp_tool decorator.

Pure metadata tests — no DB, no MCP framework wiring. These pin the
contract between the decorator and the dispatcher/inner-gate helpers
that read ``_mcp_payment_*`` attributes off the callable.
"""

from __future__ import annotations

import pytest

from modules.mcp_servers._framework.decorators import mcp_tool


class TestPaymentDecoratorMetadata:
    def test_unflagged_tool_has_payment_required_false(self):
        @mcp_tool(name="example")
        async def _tool(self, x: str) -> str:
            return x

        assert _tool._mcp_payment_required is False
        assert _tool._mcp_payment_cents is None
        assert _tool._mcp_payment_currency is None
        assert _tool._mcp_payment_description is None
        assert _tool._mcp_payment_basis is None
        assert _tool._mcp_payment_tags == []

    def test_flagged_tool_carries_decorator_defaults(self):
        @mcp_tool(
            name="paid_tool",
            payment_required=True,
            payment_cents=500,
            payment_currency="USD",
            payment_description="Generate full report",
            payment_basis="tool_cost",
            payment_tags=["output", "premium"],
        )
        async def _tool(self) -> str:
            return "ok"

        assert _tool._mcp_payment_required is True
        assert _tool._mcp_payment_cents == 500
        # Currency normalized to lowercase ISO 4217.
        assert _tool._mcp_payment_currency == "usd"
        assert _tool._mcp_payment_description == "Generate full report"
        # Basis lowercased.
        assert _tool._mcp_payment_basis == "tool_cost"
        assert _tool._mcp_payment_tags == ["output", "premium"]

    def test_payment_metadata_mirrors_to_wrapper(self):
        # The decorator wraps the callable; introspection at dispatch
        # time may inspect the wrapper rather than __wrapped__. Both
        # paths must agree.
        @mcp_tool(
            name="paid",
            payment_required=True,
            payment_cents=250,
            payment_basis="flat",
        )
        async def _tool(self) -> str:
            return "ok"

        # Wrapper is the visible callable; func is wrapped internally.
        assert getattr(_tool, "_mcp_payment_required") is True
        assert getattr(_tool, "_mcp_payment_cents") == 250
        assert getattr(_tool, "_mcp_payment_basis") == "flat"

    def test_payment_cents_none_when_unspecified(self):
        @mcp_tool(payment_required=True)
        async def _tool(self) -> str:
            return "ok"

        # ``payment_required=True`` without an explicit cents is
        # legal — cost resolution will fall through to cascading
        # config / decorator defaults / action_costs.py.
        assert _tool._mcp_payment_required is True
        assert _tool._mcp_payment_cents is None

    def test_currency_normalization_is_idempotent(self):
        @mcp_tool(
            payment_required=True,
            payment_currency="CAD",
            payment_basis="LLM_COST",
        )
        async def _tool(self) -> str:
            return "ok"

        assert _tool._mcp_payment_currency == "cad"
        assert _tool._mcp_payment_basis == "llm_cost"


class TestPaymentMetadataExtractor:
    def test_extract_payment_metadata_reads_decorator_fields(self):
        from modules.services.payment_gate import extract_payment_metadata

        @mcp_tool(
            name="extract_me",
            payment_required=True,
            payment_cents=999,
            payment_currency="eur",
            payment_description="please pay",
            payment_basis="dynamic",
            payment_tags=["a", "b"],
        )
        async def _tool(self) -> str:
            return "ok"

        meta = extract_payment_metadata(_tool, server_name="some-server")
        assert meta.tool_name == "extract_me"
        assert meta.server_name == "some-server"
        assert meta.payment_required is True
        assert meta.payment_cents == 999
        assert meta.payment_currency == "eur"
        assert meta.payment_description == "please pay"
        assert meta.payment_basis == "dynamic"
        assert meta.payment_tags == ["a", "b"]

    def test_extract_payment_metadata_tolerates_undecorated_callable(self):
        # Tools that predate the decorator (or are stub callables in
        # tests) must not crash the extractor — they read as
        # "not flagged for payment."
        from modules.services.payment_gate import extract_payment_metadata

        def _bare_tool(self):
            return "ok"

        meta = extract_payment_metadata(_bare_tool)
        assert meta.payment_required is False
        assert meta.payment_cents is None
        assert meta.payment_tags == []
        assert meta.tool_name == "_bare_tool"
