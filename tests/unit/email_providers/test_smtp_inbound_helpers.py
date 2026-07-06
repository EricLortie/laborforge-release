"""Tests for the SMTP/IMAP inbound-poll configuration helpers.

The helpers were extracted from ``poll_inbound_emails`` so the folder
list and sender-filter behaviour can be validated without spinning up
a real IMAP server. They are pure functions of the JSONB
``inbound_config`` payload.

Pinned behaviours:
  - Default folder is ``["INBOX"]`` (legacy compatibility).
  - ``from_patterns`` is accept-all when missing/empty.
  - Bad regex doesn't crash the whole poll; it's logged and skipped.
"""

from __future__ import annotations

import re

from modules.email_providers.smtp import SMTPEmailProvider


# ---------------------------------------------------------------------------
# _resolve_imap_folders
# ---------------------------------------------------------------------------

class TestResolveImapFolders:

    def test_defaults_to_inbox_when_missing(self):
        assert SMTPEmailProvider._resolve_imap_folders({}) == ["INBOX"]

    def test_defaults_to_inbox_on_empty_list(self):
        assert SMTPEmailProvider._resolve_imap_folders({"imap_folders": []}) == [
            "INBOX"
        ]

    def test_defaults_to_inbox_on_non_list(self):
        # A string or dict shouldn't crash — fall back to legacy default.
        assert SMTPEmailProvider._resolve_imap_folders(
            {"imap_folders": "INBOX"}
        ) == ["INBOX"]
        assert SMTPEmailProvider._resolve_imap_folders(
            {"imap_folders": {"a": "b"}}
        ) == ["INBOX"]

    def test_returns_configured_folders(self):
        cfg = {"imap_folders": ["INBOX", "[Gmail]/All Mail", "Updates"]}
        assert SMTPEmailProvider._resolve_imap_folders(cfg) == [
            "INBOX",
            "[Gmail]/All Mail",
            "Updates",
        ]

    def test_drops_empty_entries(self):
        cfg = {"imap_folders": ["INBOX", "", None, "Promotions"]}
        assert SMTPEmailProvider._resolve_imap_folders(cfg) == [
            "INBOX",
            "Promotions",
        ]

    def test_coerces_non_string_entries(self):
        cfg = {"imap_folders": [123, "INBOX"]}
        assert SMTPEmailProvider._resolve_imap_folders(cfg) == ["123", "INBOX"]


# ---------------------------------------------------------------------------
# _compile_from_patterns
# ---------------------------------------------------------------------------

class TestCompileFromPatterns:

    def test_empty_when_missing(self):
        assert SMTPEmailProvider._compile_from_patterns({}) == []

    def test_empty_when_empty_list(self):
        assert SMTPEmailProvider._compile_from_patterns({"from_patterns": []}) == []

    def test_compiles_valid_patterns(self):
        cfg = {"from_patterns": [r"substack\.com$", r"github"]}
        patterns = SMTPEmailProvider._compile_from_patterns(cfg)
        assert len(patterns) == 2
        assert all(isinstance(p, re.Pattern) for p in patterns)

    def test_is_case_insensitive(self):
        cfg = {"from_patterns": ["SUBSTACK"]}
        patterns = SMTPEmailProvider._compile_from_patterns(cfg)
        assert patterns[0].search("hello@substack.com")

    def test_skips_invalid_regex_keeps_valid(self):
        cfg = {"from_patterns": [r"valid", r"["]}  # second is invalid
        patterns = SMTPEmailProvider._compile_from_patterns(cfg)
        assert len(patterns) == 1
        assert patterns[0].search("alice@valid.com")

    def test_drops_falsey_entries(self):
        cfg = {"from_patterns": [None, "", "real"]}
        patterns = SMTPEmailProvider._compile_from_patterns(cfg)
        assert len(patterns) == 1

    def test_ignores_non_list_input(self):
        # An operator might shove a string in by accident — don't crash.
        assert SMTPEmailProvider._compile_from_patterns(
            {"from_patterns": "substack"}
        ) == []


# ---------------------------------------------------------------------------
# _matches_from_patterns
# ---------------------------------------------------------------------------

class TestMatchesFromPatterns:

    def test_no_patterns_means_accept_all(self):
        """Legacy behaviour: empty pattern list is accept-everything."""
        assert SMTPEmailProvider._matches_from_patterns("anyone@anywhere.com", []) is True
        assert SMTPEmailProvider._matches_from_patterns("", []) is True

    def test_matches_single_pattern(self):
        patterns = [re.compile(r"substack\.com$", re.IGNORECASE)]
        assert SMTPEmailProvider._matches_from_patterns("noreply@substack.com", patterns)
        assert not SMTPEmailProvider._matches_from_patterns("alice@github.com", patterns)

    def test_matches_any_pattern_or_logic(self):
        patterns = [
            re.compile(r"substack", re.IGNORECASE),
            re.compile(r"github", re.IGNORECASE),
        ]
        assert SMTPEmailProvider._matches_from_patterns("noreply@substack.com", patterns)
        assert SMTPEmailProvider._matches_from_patterns("noreply@github.com", patterns)
        assert not SMTPEmailProvider._matches_from_patterns("noreply@stripe.com", patterns)

    def test_empty_from_email_rejected_when_filter_active(self):
        """A missing From header shouldn't slip past a configured filter."""
        patterns = [re.compile(r"substack", re.IGNORECASE)]
        assert SMTPEmailProvider._matches_from_patterns("", patterns) is False
        assert SMTPEmailProvider._matches_from_patterns(None, patterns) is False
