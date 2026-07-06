"""Unit tests for command_handlers — Phase 4 synthesizer.

No DB needed except for ``/help`` (which calls the catalog service); we
mock that path so these stay pure-logic.
"""

from __future__ import annotations

from unittest.mock import patch

from modules.schemas.chat_commands import CommandCatalogItem
from modules.services.command_handlers import (
    clear_session_overrides,
    get_session_overrides,
    synthesize_command_intent_prefix,
)


def test_no_commands_returns_none():
    assert (
        synthesize_command_intent_prefix(
            None, db=object(), ecosystem_id=1, conversation_id=1, agent_id=1
        )
        is None
    )
    assert (
        synthesize_command_intent_prefix(
            [], db=object(), ecosystem_id=1, conversation_id=1, agent_id=1
        )
        is None
    )


def test_skill_command_renders_as_hint():
    out = synthesize_command_intent_prefix(
        [{"kind": "skill", "ref": "summarize", "label": "Summarize", "params": {}}],
        db=object(),
        ecosystem_id=1,
        conversation_id=1,
        agent_id=1,
    )
    assert out is not None
    assert "[SLASH COMMANDS]" in out
    assert "[/SLASH COMMANDS]" in out
    assert "/skill summarize" in out
    assert "Summarize" in out


def test_clear_command_renders_explicit_instruction():
    out = synthesize_command_intent_prefix(
        [{"kind": "control", "ref": "clear", "label": "Clear context", "params": {}}],
        db=object(),
        ecosystem_id=1,
        conversation_id=1,
        agent_id=1,
    )
    assert out is not None
    assert "/clear" in out
    assert "background" in out.lower()


def test_recall_command_includes_query_text():
    out = synthesize_command_intent_prefix(
        [
            {
                "kind": "memory",
                "ref": "recall",
                "label": "Recall memory",
                "params": {"query": "last week's polling results"},
            }
        ],
        db=object(),
        ecosystem_id=1,
        conversation_id=42,
        agent_id=1,
    )
    assert out is not None
    assert "/recall" in out
    assert "last week's polling results" in out


def test_save_command_includes_scope_and_optional_content():
    out = synthesize_command_intent_prefix(
        [
            {
                "kind": "memory",
                "ref": "save",
                "label": "Save",
                "params": {"content": "remember this", "scope": "private"},
            }
        ],
        db=object(),
        ecosystem_id=1,
        conversation_id=42,
        agent_id=1,
    )
    assert out is not None
    assert "/save" in out
    assert "scope=private" in out
    assert "remember this" in out


def test_config_command_applies_session_override_and_is_visible_in_prefix():
    conv_id = 99
    clear_session_overrides(conv_id)
    out = synthesize_command_intent_prefix(
        [
            {
                "kind": "control",
                "ref": "config",
                "label": "Configure session",
                "params": {"model": "claude-opus-4-7", "temperature": 0.3},
            }
        ],
        db=object(),
        ecosystem_id=1,
        conversation_id=conv_id,
        agent_id=1,
    )
    assert out is not None
    assert "/config" in out
    overrides = get_session_overrides(conv_id)
    assert overrides == {"model": "claude-opus-4-7", "temperature": 0.3}
    clear_session_overrides(conv_id)


def test_help_command_renders_catalog_grouped_by_kind():
    fake_catalog = [
        CommandCatalogItem(
            kind="control", ref="help", id=None, name="Help", description="List commands",
            source="builtin",
        ),
        CommandCatalogItem(
            kind="skill", ref="summarize", id=1, name="Summarize",
            description="Condense text", source="catalog:skill:ecosystem",
        ),
    ]
    with patch("modules.services.command_handlers.CommandCatalogService") as MockSvc:
        MockSvc.return_value.build.return_value = fake_catalog
        out = synthesize_command_intent_prefix(
            [{"kind": "control", "ref": "help", "label": "Help", "params": {}}],
            db=object(),
            ecosystem_id=1,
            conversation_id=1,
            agent_id=1,
        )
    assert out is not None
    assert "/help" in out
    assert "[control]" in out
    assert "[skill]" in out
    assert "/summarize" in out


def test_multiple_commands_render_as_separate_lines():
    out = synthesize_command_intent_prefix(
        [
            {"kind": "control", "ref": "clear", "label": "Clear", "params": {}},
            {"kind": "skill", "ref": "summarize", "label": "Summarize", "params": {}},
        ],
        db=object(),
        ecosystem_id=1,
        conversation_id=1,
        agent_id=1,
    )
    assert out is not None
    assert "/clear" in out
    assert "/skill summarize" in out


def test_unknown_kind_is_silently_dropped_not_crashed():
    out = synthesize_command_intent_prefix(
        [{"kind": "garbage", "ref": "x", "label": "x", "params": {}}],
        db=object(),
        ecosystem_id=1,
        conversation_id=1,
        agent_id=1,
    )
    # Envelope-only output is suppressed — every command rendered to nothing.
    assert out is None
