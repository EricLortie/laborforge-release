"""Unit tests for the slash-command catalog service.

Pure-logic tests — no DB or MCP needed. Builds the catalog with mocked
sub-services so we can verify ranking, filtering, and source labels.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from modules.schemas.chat_commands import CommandCatalogItem
from modules.services.command_catalog import (
    CommandCatalogService,
    _BUILTINS,
    builtin_refs,
)


# ---------------------------------------------------------------------------
# Built-in registry
# ---------------------------------------------------------------------------

def test_builtin_registry_has_expected_commands():
    refs = {(b.kind, b.ref) for b in _BUILTINS}
    # Phase 4 set — at minimum these have to be there.
    assert ("control", "help") in refs
    assert ("control", "clear") in refs
    assert ("control", "config") in refs
    assert ("control", "agent") in refs
    assert ("memory", "recall") in refs
    assert ("memory", "save") in refs
    assert ("memory", "forget") in refs


def test_builtin_refs_returns_set_of_pairs():
    refs = builtin_refs()
    assert ("control", "help") in refs
    assert ("memory", "save") in refs
    assert isinstance(refs, set)


# ---------------------------------------------------------------------------
# Ranking
# ---------------------------------------------------------------------------

def _item(kind: str, ref: str, name: str | None = None) -> CommandCatalogItem:
    return CommandCatalogItem(
        kind=kind,  # type: ignore[arg-type]
        ref=ref,
        name=name or ref,
        source="test",
    )


def test_rank_with_empty_query_floats_controls_then_memory_then_skills():
    items = [
        _item("tool", "web.fetch"),
        _item("skill", "summarize"),
        _item("workflow", "research"),
        _item("memory", "recall"),
        _item("control", "help"),
    ]
    ranked = CommandCatalogService._rank(items, query=None)
    kinds = [i.kind for i in ranked]
    assert kinds.index("control") < kinds.index("memory")
    assert kinds.index("memory") < kinds.index("skill")
    assert kinds.index("skill") < kinds.index("workflow")
    assert kinds.index("workflow") < kinds.index("tool")


def test_rank_with_query_prefers_exact_then_prefix_then_substring():
    items = [
        _item("skill", "summarize-document", name="Summarize document"),
        _item("skill", "summary-report", name="Summary report"),
        _item("skill", "auto-summarizer", name="Auto summarizer"),
        _item("control", "help"),
    ]
    ranked = CommandCatalogService._rank(items, query="summar")
    refs = [i.ref for i in ranked]
    # prefix-on-ref items come before substring-only items
    assert refs.index("summarize-document") < refs.index("auto-summarizer")
    assert refs.index("summary-report") < refs.index("auto-summarizer")
    # And the unrelated control command sinks to the bottom
    assert refs.index("help") > refs.index("auto-summarizer")


def test_rank_with_query_exact_ref_match_wins():
    items = [
        _item("skill", "summarize-document"),
        _item("skill", "summarize", name="Summarize anything"),
    ]
    ranked = CommandCatalogService._rank(items, query="summarize")
    assert ranked[0].ref == "summarize"


# ---------------------------------------------------------------------------
# build() composition (with mocked sub-loaders)
# ---------------------------------------------------------------------------

class _FakeSkill(SimpleNamespace):
    pass


class _FakeWorkflow(SimpleNamespace):
    pass


@pytest.fixture
def fake_skill():
    return _FakeSkill(
        id=1,
        slug="summarize-document",
        name="Summarize document",
        description="Condense a long document.",
        icon="summarize",
        category="content",
        tags=["content"],
        input_schema={"type": "object"},
        ecosystem_id=42,
        is_system=False,
    )


@pytest.fixture
def fake_workflow():
    return _FakeWorkflow(
        id=11,
        slug="research-topic",
        name="Research a topic",
        description="Multi-step research.",
        ecosystem_id=42,
        is_active=True,
        workflow_category="research",
        tags=["research"],
        input_schema=None,
    )


def test_build_merges_all_kinds_and_sets_source_labels(fake_skill, fake_workflow):
    fake_tools = [
        {
            "id": 7,
            "server_id": 99,
            "name": "web.fetch",
            "description": "Fetch a URL.",
            "input_schema": {"type": "object"},
            "enabled": True,
        }
    ]

    with patch(
        "modules.services.command_catalog.SkillService"
    ) as MockSkillSvc, patch(
        "modules.services.command_catalog.get_available_workflows",
        return_value=[fake_workflow],
    ), patch(
        "modules.services.command_catalog.get_tool_discovery_service"
    ) as mock_discovery:
        MockSkillSvc.return_value.get_accessible_skills.return_value = [fake_skill]
        mock_discovery.return_value.get_all_mcp_tools.return_value = fake_tools

        svc = CommandCatalogService(db=object(), ecosystem_id=42)
        items = svc.build(agent_id=1, query=None, limit=100)

    kinds_present = {i.kind for i in items}
    assert {"skill", "workflow", "tool", "control", "memory"}.issubset(kinds_present)

    by_kind = {(i.kind, i.ref): i for i in items}
    assert by_kind[("skill", "summarize-document")].source == "catalog:skill:ecosystem"
    assert by_kind[("workflow", "research-topic")].source == "catalog:workflow:ecosystem"
    assert by_kind[("tool", "web.fetch")].source == "mcp:99"
    assert by_kind[("control", "help")].source == "builtin"


def test_build_respects_query_filter(fake_skill, fake_workflow):
    with patch(
        "modules.services.command_catalog.SkillService"
    ) as MockSkillSvc, patch(
        "modules.services.command_catalog.get_available_workflows",
        return_value=[fake_workflow],
    ), patch(
        "modules.services.command_catalog.get_tool_discovery_service"
    ) as mock_discovery:
        # SkillService is responsible for its own filter — return only matching
        MockSkillSvc.return_value.get_accessible_skills.return_value = []
        mock_discovery.return_value.get_all_mcp_tools.return_value = []

        svc = CommandCatalogService(db=object(), ecosystem_id=42)
        items = svc.build(agent_id=1, query="research", limit=100)

    # Only the workflow whose name/desc matches "research" should make it through
    refs = [i.ref for i in items if i.kind == "workflow"]
    assert refs == ["research-topic"]
    # Built-ins filter on the same query — none of them mention "research"
    assert not any(i.kind == "control" for i in items)


def test_build_respects_limit(fake_skill):
    # Build a fleet of skills well beyond the limit
    many = [
        _FakeSkill(
            id=i,
            slug=f"skill-{i}",
            name=f"Skill {i}",
            description=None,
            icon=None,
            category=None,
            tags=[],
            input_schema=None,
            ecosystem_id=42,
            is_system=False,
        )
        for i in range(20)
    ]
    with patch(
        "modules.services.command_catalog.SkillService"
    ) as MockSkillSvc, patch(
        "modules.services.command_catalog.get_available_workflows",
        return_value=[],
    ), patch(
        "modules.services.command_catalog.get_tool_discovery_service"
    ) as mock_discovery:
        MockSkillSvc.return_value.get_accessible_skills.return_value = many
        mock_discovery.return_value.get_all_mcp_tools.return_value = []

        svc = CommandCatalogService(db=object(), ecosystem_id=42)
        items = svc.build(agent_id=None, query=None, limit=5)

    assert len(items) == 5
