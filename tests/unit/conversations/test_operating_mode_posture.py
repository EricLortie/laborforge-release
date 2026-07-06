"""Unit tests for the operating-mode prompt posture section (Capability A / A7p3).

Exercises ``UnifiedPromptBuilder._build_operating_mode_posture`` by calling it as
an unbound method against a lightweight fake ``self`` (the method only reads
``self.conversation``/``self.agent``/``self.db`` and the resolved mode), with the
resolver patched to control the resolved OperatingMode. Runs in CI (importing the
builder needs the full backend); the pure rendering shape is also checked on the
host during development.
"""

from types import SimpleNamespace
from unittest.mock import patch

from modules.conversations.unified_prompt_builder import UnifiedPromptBuilder


def _self(meta=None, conversation=True, agent=True, db=True):
    return SimpleNamespace(
        conversation=SimpleNamespace(conversation_metadata=meta or {}) if conversation else None,
        agent=SimpleNamespace(id=1, ecosystem_id=1, settings={}) if agent else None,
        db=object() if db else None,
    )


def _mode(slug="investigate", display="Investigate", enforcement="strict", addition="Read and analyze only."):
    return SimpleNamespace(
        slug=slug, display_name=display, enforcement=enforcement, prompt_addition=addition
    )


_RESOLVE = "modules.conversations.operating_mode_resolver.resolve_operating_mode"


def test_posture_empty_when_no_mode():
    with patch(_RESOLVE, return_value=None):
        out = UnifiedPromptBuilder._build_operating_mode_posture(_self({"operating_mode": "x"}), None)
    assert out == ""


def test_posture_empty_when_self_incomplete():
    # missing conversation/agent/db short-circuits before the resolver is consulted
    with patch(_RESOLVE, return_value=_mode()) as m:
        assert UnifiedPromptBuilder._build_operating_mode_posture(_self(conversation=False), None) == ""
        assert UnifiedPromptBuilder._build_operating_mode_posture(_self(agent=False), None) == ""
        assert UnifiedPromptBuilder._build_operating_mode_posture(_self(db=False), None) == ""
        m.assert_not_called()


def test_posture_strict_mode_renders_scope_frame():
    with patch(_RESOLVE, return_value=_mode(enforcement="strict", addition="Do not write.")):
        out = UnifiedPromptBuilder._build_operating_mode_posture(_self({"operating_mode": "investigate"}), None)
    assert "## Operating Mode: Investigate" in out
    assert "scoped mode" in out
    assert "narrowed" in out
    assert "Do not write." in out


def test_posture_advisory_mode_renders_advisory_frame():
    with patch(_RESOLVE, return_value=_mode(enforcement="advisory", addition="Prefer brevity.")):
        out = UnifiedPromptBuilder._build_operating_mode_posture(_self({"operating_mode": "x"}), None)
    assert "advisory mode" in out
    assert "Prefer brevity." in out
    assert "narrowed" not in out  # advisory does not claim the tool surface was scoped


def test_posture_bounds_long_prompt_addition():
    big = "x" * 5000
    with patch(_RESOLVE, return_value=_mode(addition=big)):
        out = UnifiedPromptBuilder._build_operating_mode_posture(_self({"operating_mode": "x"}), None)
    # bounded well under the 400-token protected budget; ends with an ellipsis marker
    assert len(out) < 1600
    assert out.rstrip().endswith("…")


def test_posture_falls_back_to_slug_when_no_display_name():
    with patch(_RESOLVE, return_value=_mode(display=None, slug="audit")):
        out = UnifiedPromptBuilder._build_operating_mode_posture(_self({"operating_mode": "audit"}), None)
    assert "## Operating Mode: audit" in out
