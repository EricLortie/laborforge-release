"""Tests for the canonical 'is this Message a real exchange?' classifier.

These tests pin down `is_real_message` behaviour in pure Python.
`real_message_filter` (the SQLAlchemy expression) is exercised end-to-end
by the conversation-counter integration test (when a debris row gets
inserted, `Conversation.message_count` does not increment).
"""

from types import SimpleNamespace

from modules.conversations.visibility import (
    is_internal_directory_title,
    is_real_message,
)


def _msg(**kwargs):
    base = dict(content="hello", message_metadata=None)
    base.update(kwargs)
    return SimpleNamespace(**base)


def test_real_when_content_is_present():
    assert is_real_message(_msg(content="Hello, world!")) is True


def test_not_real_when_content_is_empty_or_whitespace():
    assert is_real_message(_msg(content="")) is False
    assert is_real_message(_msg(content="   ")) is False
    assert is_real_message(_msg(content=None)) is False


def test_not_real_when_failure_intercepted_metadata_set():
    """The failure-intercept path tags rows it leaves behind for audit
    purposes. They are not a real exchange and must not be counted."""
    m = _msg(
        content="",
        message_metadata={
            "failure_intercepted": True,
            "failure_class": "generation_failed",
        },
    )
    assert is_real_message(m) is False


def test_real_when_metadata_is_unrelated():
    """Random metadata keys (is_voice_message, etc.) must not falsely
    classify a real message as debris."""
    m = _msg(content="real reply", message_metadata={"is_voice_message": True})
    assert is_real_message(m) is True


def test_real_when_role_is_system_but_content_is_substantive():
    """An explicit notice from the platform with real content (e.g. a
    moderation message) is still a real message — the classifier keys on
    metadata + content, not on role."""
    m = SimpleNamespace(
        content="This conversation has been moderated.",
        message_metadata=None,
        role="system",
    )
    assert is_real_message(m) is True


def test_handles_non_dict_metadata_safely():
    """Defensive: metadata occasionally lands as a list or None in legacy
    rows. Treat anything non-dict as 'no metadata' rather than crashing."""
    assert is_real_message(_msg(content="ok", message_metadata=None)) is True
    assert is_real_message(_msg(content="ok", message_metadata=[])) is True
    assert is_real_message(_msg(content="ok", message_metadata="weird")) is True


# ---------------------------------------------------------------------------
# Internal integration/dogfood title exclusion (curated public directory)
# ---------------------------------------------------------------------------


def test_internal_title_matches_ext_int_marker():
    """The external-integration harness mints "[ext-int] …" transcripts; these
    must be flagged out of the curated public directory."""
    assert is_internal_directory_title("[ext-int] Public Dogfood Conversation") is True
    assert is_internal_directory_title("[ext-int] Dogfood Conversation") is True


def test_internal_title_is_case_and_whitespace_insensitive():
    assert is_internal_directory_title("  [EXT-INT] something") is True


def test_internal_title_false_for_normal_titles():
    assert is_internal_directory_title("The Town Square") is False
    assert is_internal_directory_title("Daily Report: The Lofts") is False
    # The marker only counts as a leading prefix, not mid-title.
    assert is_internal_directory_title("Re: [ext-int] notes") is False


def test_internal_title_handles_empty_and_none():
    assert is_internal_directory_title(None) is False
    assert is_internal_directory_title("") is False
    assert is_internal_directory_title("   ") is False
