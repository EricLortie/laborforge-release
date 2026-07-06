"""Unit tests for operating-mode cost attribution (Capability A / A7b)."""

from types import SimpleNamespace

from modules.conversations.mode_instrumentation import build_mode_cost_tags


def _mode(slug="investigate", enforcement="strict"):
    return SimpleNamespace(slug=slug, enforcement=enforcement)


def test_none_when_no_mode():
    assert build_mode_cost_tags(None) is None


def test_none_when_mode_has_no_slug():
    assert build_mode_cost_tags(SimpleNamespace(slug=None, enforcement="strict")) is None
    assert build_mode_cost_tags(SimpleNamespace(slug="", enforcement="strict")) is None


def test_tags_strict_mode():
    assert build_mode_cost_tags(_mode("audit", "strict")) == {
        "operating_mode": "audit",
        "mode_enforcement": "strict",
    }


def test_tags_omit_enforcement_when_absent():
    tags = build_mode_cost_tags(SimpleNamespace(slug="plan", enforcement=None))
    assert tags == {"operating_mode": "plan"}
    assert "mode_enforcement" not in tags


# --- the executor merge expression: {**(resume or {}), **(mode or {})} or None ---

def _merge(resume, mode):
    return {**(resume or {}), **(mode or {})} or None


def test_merge_none_when_neither():
    assert _merge(None, None) is None


def test_merge_resume_only():
    assert _merge({"resume_attempt": 2}, None) == {"resume_attempt": 2}


def test_merge_mode_only():
    assert _merge(None, {"operating_mode": "audit"}) == {"operating_mode": "audit"}


def test_merge_both_coexist():
    out = _merge({"resume_attempt": 1, "original_task_id": 9}, {"operating_mode": "audit", "mode_enforcement": "strict"})
    assert out == {
        "resume_attempt": 1,
        "original_task_id": 9,
        "operating_mode": "audit",
        "mode_enforcement": "strict",
    }
