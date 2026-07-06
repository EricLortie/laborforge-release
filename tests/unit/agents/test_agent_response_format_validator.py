"""Tests for the Agent.response_format SQLAlchemy validator.

The column accumulated three different vocabularies over time:
- DB column comment said 'react / natural / function_calling / auto'
- agent_template.yaml said 'auto / structured / streaming'
- GraphFactory._should_use_structured_output only handles 'text / json / auto'

The validator normalises drift at write time so a typo in seed YAML
produces a noisy log entry instead of an agent that silently runs in
text-mode.
"""

import logging

import pytest

from modules.models import Agent
from modules.models import AGENT_RESPONSE_FORMAT_CHOICES


class TestResponseFormatValidator:
    def test_accepts_canonical_values(self):
        """text, json, auto are the only values the graph builder honours."""
        for value in ("text", "json", "auto"):
            agent = Agent(slug=f"test-{value}")
            agent.response_format = value
            assert agent.response_format == value

    def test_accepts_none(self):
        """NULL is the legacy default and is treated as text-mode."""
        agent = Agent(slug="test-null")
        agent.response_format = None
        assert agent.response_format is None

    def test_lowercases_accepted_values(self):
        """Operators occasionally write 'JSON' or 'Auto'. Be lenient on case."""
        agent = Agent(slug="test-case")
        agent.response_format = "JSON"
        assert agent.response_format == "json"
        agent.response_format = "Auto"
        assert agent.response_format == "auto"
        agent.response_format = "TEXT"
        assert agent.response_format == "text"

    def test_strips_whitespace(self):
        agent = Agent(slug="test-whitespace")
        agent.response_format = "  json  "
        assert agent.response_format == "json"

    @pytest.mark.parametrize("placeholder", ["", "null", "none", "NULL", "None"])
    def test_normalizes_placeholders_to_none(self, placeholder):
        """YAML sometimes serialises null as the string 'null'."""
        agent = Agent(slug=f"test-placeholder-{placeholder or 'empty'}")
        agent.response_format = placeholder
        assert agent.response_format is None

    @pytest.mark.parametrize(
        "dead_value",
        [
            # From the old (incorrect) column comment
            "react",
            "natural",
            "function_calling",
            # From the old (incorrect) agent_template.yaml
            "structured",
            "streaming",
            # Free-form typos
            "JSon-Schema",
            "json_object",
            "yes",
        ],
    )
    def test_rejects_unknown_values_with_warning(self, dead_value, caplog):
        """Unknown values become None and emit a [AGENT] WARN log."""
        agent = Agent(slug=f"test-unknown-{dead_value}")
        with caplog.at_level(logging.WARNING, logger="modules._models_core"):
            agent.response_format = dead_value
        assert agent.response_format is None
        # The warning is grep-able with [AGENT] response_format=
        warns = [
            r for r in caplog.records
            if "[AGENT] response_format=" in r.message and r.levelno == logging.WARNING
        ]
        assert len(warns) >= 1, f"expected WARN log for {dead_value!r}"
        # The slug should appear in the log line so an operator can find
        # the offending seed/source.
        assert any(
            f"test-unknown-{dead_value}" in r.message for r in warns
        ), "slug missing from warning"

    def test_choices_constant_matches_graph_factory(self):
        """The constant must include exactly the values _should_use_structured_output
        actually branches on (a regression check — if someone adds a new
        case to the graph builder, the constant should grow to match)."""
        assert AGENT_RESPONSE_FORMAT_CHOICES == ("text", "json", "auto")
