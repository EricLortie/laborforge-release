"""Unit tests for CommandIntentService.

Validation-only — Phase 3 scope. Handler tests land in Phase 4.
"""

from __future__ import annotations

from modules.schemas.chat_commands import CommandCatalogItem
from modules.services.command_intent import CommandIntentService


def _catalog():
    return [
        CommandCatalogItem(
            kind="skill",
            ref="summarize",
            id=1,
            name="Summarize",
            source="catalog:skill:ecosystem",
        ),
        CommandCatalogItem(
            kind="control",
            ref="help",
            id=None,
            name="Help",
            source="builtin",
        ),
    ]


def test_resolve_passes_through_known_refs_and_attaches_canonical_metadata():
    raw = [{"kind": "skill", "ref": "summarize", "params": {"style": "brief"}}]
    result = CommandIntentService.resolve(raw, _catalog())
    assert result.rejected == []
    assert len(result.validated) == 1
    v = result.validated[0]
    assert v["kind"] == "skill"
    assert v["ref"] == "summarize"
    assert v["id"] == 1
    assert v["label"] == "Summarize"            # filled from catalog, ignoring client label
    assert v["source"] == "catalog:skill:ecosystem"
    assert v["params"] == {"style": "brief"}


def test_resolve_rejects_unknown_ref_with_reason():
    raw = [{"kind": "skill", "ref": "does-not-exist"}]
    result = CommandIntentService.resolve(raw, _catalog())
    assert result.validated == []
    assert len(result.rejected) == 1
    assert "not in catalog" in result.rejected[0]["reason"]


def test_resolve_rejects_unknown_kind_with_reason():
    raw = [{"kind": "skill", "ref": "help"}]  # 'help' is control, not skill
    result = CommandIntentService.resolve(raw, _catalog())
    assert result.validated == []
    assert "not in catalog" in result.rejected[0]["reason"]


def test_resolve_rejects_malformed_payload():
    raw = [{"missing": "fields"}]
    result = CommandIntentService.resolve(raw, _catalog())
    assert result.validated == []
    assert "schema" in result.rejected[0]["reason"]


def test_resolve_empty_input_returns_empty():
    result = CommandIntentService.resolve(None, _catalog())
    assert result.validated == []
    assert result.rejected == []


def test_resolve_partial_success_keeps_good_drops_bad():
    raw = [
        {"kind": "skill", "ref": "summarize"},
        {"kind": "skill", "ref": "ghost-skill"},
        {"kind": "control", "ref": "help"},
    ]
    result = CommandIntentService.resolve(raw, _catalog())
    assert len(result.validated) == 2
    assert len(result.rejected) == 1
    assert [v["ref"] for v in result.validated] == ["summarize", "help"]
