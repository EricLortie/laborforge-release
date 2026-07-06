"""Unit tests for the deterministic conversation-title helpers."""

import pytest

from modules.conversations.title_utils import (
    derive_conversation_title,
    is_default_title,
)


class TestIsDefaultTitle:
    @pytest.mark.parametrize(
        "title",
        [
            None,
            "",
            "   ",
            "Conversation with Atlas",
            "conversation with atlas",  # case-insensitive
            "Conversation #42",
            "Chat with Agent 7",
            "New Conversation",
            "Copy of Conversation 3",
            "Untitled",
            "  Conversation with Spaced  ",  # leading/trailing space tolerated
        ],
    )
    def test_recognizes_platform_defaults(self, title):
        assert is_default_title(title) is True

    @pytest.mark.parametrize(
        "title",
        [
            "Quarterly planning sync",
            "How do I deploy to prod?",
            "Atlas conversation notes",  # 'conversation' not at the start
            "My conversation with the bank",  # default phrase not a prefix
        ],
    )
    def test_preserves_real_titles(self, title):
        assert is_default_title(title) is False


class TestDeriveConversationTitle:
    def test_returns_none_for_empty(self):
        assert derive_conversation_title(None) is None
        assert derive_conversation_title("") is None
        assert derive_conversation_title("   \n  \t ") is None

    def test_uses_first_nonempty_line(self):
        assert derive_conversation_title("\n\n  Help me plan a trip\nmore text") == "Help me plan a trip"

    def test_collapses_internal_whitespace(self):
        assert derive_conversation_title("hello    there\tworld") == "hello there world"

    def test_keeps_short_titles_intact(self):
        assert derive_conversation_title("short one") == "short one"

    def test_truncates_on_word_boundary_with_ellipsis(self):
        text = "the quick brown fox jumps over the lazy dog and keeps on running far away"
        result = derive_conversation_title(text, max_len=20)
        assert result.endswith("…")
        # Trimmed to a word boundary within the 20-char budget (no partial word).
        assert len(result) <= 21  # 20 chars + ellipsis
        assert " " in result and not result[:-1].endswith(" ")

    def test_hard_cut_when_first_word_exceeds_budget(self):
        result = derive_conversation_title("supercalifragilisticexpialidocious", max_len=10)
        assert result == "supercalif…"
