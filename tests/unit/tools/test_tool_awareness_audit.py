"""The awareness audit answers "did the agent declare capabilities no usable tool
backs?". The pure piece is ``capability_backed`` (the ``category.action`` wildcard
matching); the DB-backed ``audit_agent_awareness`` verifies in the stack pass.
"""
from modules.tools.tool_awareness_audit import capability_backed


def test_exact_match_is_backed():
    assert capability_backed("content.read", {"content.read"}) is True


def test_declared_wildcard_or_category_backed_by_any_in_category():
    assert capability_backed("content.*", {"content.summarize"}) is True
    assert capability_backed("content", {"content.summarize"}) is True


def test_provided_wildcard_or_category_backs_specific_declared():
    assert capability_backed("content.read", {"content.*"}) is True
    assert capability_backed("content.read", {"content"}) is True


def test_different_action_is_phantom():
    # declared content.read, but only content.summarize usable -> not backed
    assert capability_backed("content.read", {"content.summarize"}) is False


def test_different_category_is_phantom():
    # the Eric shape: declared social.post, only knowledge/content tools usable
    assert capability_backed("social.post", {"knowledge.web_search", "content.read"}) is False


def test_empty_and_junk_are_not_backed():
    assert capability_backed("", {"content.read"}) is False
    assert capability_backed("content.read", set()) is False
    assert capability_backed("content.read", {"", "  "}) is False
