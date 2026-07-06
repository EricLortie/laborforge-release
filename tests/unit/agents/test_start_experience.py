"""Unit tests for the per-agent start-experience precedence (pure logic)."""
from modules.agents.start_experience import (
    DEFAULT_START_EXPERIENCE,
    normalize_start_experience,
    resolve_start_experience,
)


class TestNormalize:
    def test_valid_values(self):
        assert normalize_start_experience("text") == "text"
        assert normalize_start_experience("launchpad") == "launchpad"

    def test_case_and_whitespace(self):
        assert normalize_start_experience("  Launchpad ") == "launchpad"

    def test_invalid_returns_none(self):
        assert normalize_start_experience("nope") is None
        assert normalize_start_experience("") is None
        assert normalize_start_experience(None) is None
        assert normalize_start_experience(123) is None


class TestResolvePrecedence:
    def test_default_when_nothing_set(self):
        assert resolve_start_experience(None, None) == DEFAULT_START_EXPERIENCE == "launchpad"

    def test_agent_wins(self):
        assert resolve_start_experience("launchpad", "text") == "launchpad"

    def test_ecosystem_used_when_agent_unset(self):
        assert resolve_start_experience(None, "launchpad") == "launchpad"

    def test_agent_invalid_falls_through_to_ecosystem(self):
        assert resolve_start_experience("bogus", "launchpad") == "launchpad"

    def test_both_invalid_falls_through_to_default(self):
        assert resolve_start_experience("bogus", "alsobad") == "launchpad"

    def test_custom_default(self):
        assert resolve_start_experience(None, None, default="launchpad") == "launchpad"
