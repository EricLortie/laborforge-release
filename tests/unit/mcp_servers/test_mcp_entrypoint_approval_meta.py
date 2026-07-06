"""Tests for _build_tool_meta — approval-gate propagation to meta block.

Pins the bug found in production: approval-gate metadata on a
@mcp_tool(approval_required=True) decoration was set correctly on the
function but never made it into the FastMCP tool's ``meta`` dict, so
``tool_discovery.py``'s sync read NULL out of the wire and
``mcp_discovered_tools.approval_required`` stayed False for every
tool. The dispatcher's gate check then short-circuited and never
called ``ApprovalGateService.gate_tool_call``. Effectively the gate
was off for every tool on the platform.

The fix threads approval_required / approval_tags / approval_context
through ``_build_tool_meta`` into ``meta["laborforge"]["approval"]``.

Coverage:
1. Approval block emitted when any field is set.
2. Approval block absent when nothing's set.
3. Approval block shape matches what tool_discovery.py reads.
4. Existing meta blocks (ui, laborforge ext, outputSchema) still emitted.
"""

from __future__ import annotations

import pytest

from modules.mcp_servers._framework.annotations import (
    DurationEstimate,
    ToolAnnotations,
)
from modules.mcp_servers._framework.mcp_entrypoint import _build_tool_meta


# ---------------------------------------------------------------------------
# Approval block emission
# ---------------------------------------------------------------------------


class TestApprovalBlockEmission:
    def test_approval_required_true_emits_block(self):
        meta = _build_tool_meta(
            lf_annotations=None,
            ui_resource=None,
            output_schema=None,
            approval_required=True,
        )
        assert meta is not None
        assert meta["laborforge"]["approval"]["required"] is True
        assert meta["laborforge"]["approval"]["tags"] == []

    def test_approval_tags_emit_block_even_when_required_false(self):
        meta = _build_tool_meta(
            lf_annotations=None,
            ui_resource=None,
            output_schema=None,
            approval_required=False,
            approval_tags=["destructive"],
        )
        assert meta is not None
        assert meta["laborforge"]["approval"]["required"] is False
        assert meta["laborforge"]["approval"]["tags"] == ["destructive"]

    def test_approval_context_emits_block(self):
        meta = _build_tool_meta(
            lf_annotations=None,
            ui_resource=None,
            output_schema=None,
            approval_context="About to do a destructive thing",
        )
        assert meta is not None
        assert (
            meta["laborforge"]["approval"]["context"]
            == "About to do a destructive thing"
        )

    def test_no_approval_no_block(self):
        meta = _build_tool_meta(
            lf_annotations=None,
            ui_resource=None,
            output_schema=None,
        )
        # No approval, no ui, no annotations, no outputSchema => meta None
        assert meta is None

    def test_approval_block_shape_matches_discovery_sync(self):
        """tool_discovery.py reads approval_block.get('required'),
        approval_block.get('tags'), approval_block.get('context').
        Pin the key names so a rename anywhere catches here.
        """
        meta = _build_tool_meta(
            lf_annotations=None,
            ui_resource=None,
            output_schema=None,
            approval_required=True,
            approval_tags=["consent", "human_required"],
            approval_context="reasoning",
        )
        block = meta["laborforge"]["approval"]
        assert set(block.keys()) == {"required", "tags", "context"}
        assert block["required"] is True
        assert block["tags"] == ["consent", "human_required"]
        assert block["context"] == "reasoning"


class TestApprovalCoexistsWithOtherMeta:
    """The fix must not regress the existing meta block fields."""

    def test_ui_resource_still_emitted(self):
        meta = _build_tool_meta(
            lf_annotations=None,
            ui_resource="ui://server/component",
            output_schema=None,
            approval_required=True,
        )
        assert meta["ui"]["resourceUri"] == "ui://server/component"
        assert meta["laborforge"]["approval"]["required"] is True

    def test_output_schema_still_emitted(self):
        meta = _build_tool_meta(
            lf_annotations=None,
            ui_resource=None,
            output_schema={"type": "object"},
            approval_required=True,
        )
        assert meta["outputSchema"] == {"type": "object"}

    def test_laborforge_extensions_coexist_with_approval(self):
        ann = ToolAnnotations(
            cacheable=True,
            tags=("foo",),
            estimatedDuration=DurationEstimate.MODERATE,
        )
        meta = _build_tool_meta(
            lf_annotations=ann,
            ui_resource=None,
            output_schema=None,
            approval_required=True,
            approval_tags=["destructive"],
        )
        # The non-approval LaborForge ext fields land alongside approval
        assert meta["laborforge"]["cacheable"] is True
        assert meta["laborforge"]["tags"] == ["foo"]
        assert meta["laborforge"]["estimatedDuration"] == "moderate"
        assert meta["laborforge"]["approval"]["required"] is True
        assert meta["laborforge"]["approval"]["tags"] == ["destructive"]
