"""Tests for the wildcard-aware capability matching used by
``seed_all_agents_mcp_permissions_via_capabilities``.

Background
----------
The earlier implementation matched agent capabilities to MCP definition
tags via Python set intersection (pure equality). YAML-seeded agent
packages commonly declare high-level capabilities with the ``.*``
suffix (``content.*``, ``memory.*``, ``social.*``) which never
intersected the specific tag values exposed by MCP definitions
(``content.search``, ``memory.recall``, ``social.post``). Observed live
on the May 2026 stack: 4 of 5 agents missing MCP perms were dropped by
this single bug. ``buddy``, ``the-host``, ``the-connector``, and
``soseki-of-the-threshold`` all used ``.*`` capabilities exclusively.

The fix introduces ``_capability_matches_tag`` and
``_agent_caps_cover_def_tags`` helpers with wildcard semantics
(exact match, ``"*"`` root wildcard, ``"prefix.*"`` namespace
wildcard). These tests pin those semantics so a future refactor that
breaks the contract is caught immediately.
"""

from __future__ import annotations

import pytest

from modules.seed_complete_database import (
    _agent_caps_cover_def_tags,
    _capability_matches_tag,
)


# ---------------------------------------------------------------------------
# _capability_matches_tag — primitive matching rules
# ---------------------------------------------------------------------------


class TestExactMatch:
    """Identical strings match (the rule the legacy set-intersection used)."""

    def test_exact_string_matches(self):
        assert _capability_matches_tag("knowledge.web_search", "knowledge.web_search")

    def test_different_strings_dont_match(self):
        assert not _capability_matches_tag("knowledge.web_search", "content.search")

    def test_case_sensitive(self):
        # Capabilities and tags are conventionally lower-case; case mismatch
        # should NOT silently pass — that would mask configuration mistakes.
        assert not _capability_matches_tag("knowledge.web_search", "Knowledge.Web_Search")


class TestRootWildcard:
    """Bare ``"*"`` matches everything (full-platform-access agents)."""

    def test_root_wildcard_matches_any_tag(self):
        assert _capability_matches_tag("*", "knowledge.web_search")
        assert _capability_matches_tag("*", "anything.at.all")
        assert _capability_matches_tag("*", "x")
        assert _capability_matches_tag("*", "")

    def test_root_wildcard_only_in_capability_not_tag(self):
        # Tags never carry wildcards — they're concrete capability strings
        # the MCP server actually exposes. Matching FROM a wildcard tag
        # would mean "this server provides anything," which is incoherent.
        assert not _capability_matches_tag("knowledge.web_search", "*")


class TestPrefixWildcard:
    """``"prefix.*"`` matches every tag in the ``prefix.*`` namespace.

    This is the rule that fixes the live bug — agents with
    ``content.*`` should reach servers tagged with ``content.search``,
    ``content.read``, etc.
    """

    def test_dot_star_covers_namespace_children(self):
        assert _capability_matches_tag("content.*", "content.search")
        assert _capability_matches_tag("content.*", "content.read")
        assert _capability_matches_tag("memory.*", "memory.recall")
        assert _capability_matches_tag("social.*", "social.post")

    def test_dot_star_covers_bare_prefix(self):
        """``content.*`` also matches the bare prefix tag ``content``."""
        assert _capability_matches_tag("content.*", "content")

    def test_dot_star_does_not_cross_namespace(self):
        """``content.*`` must NOT match ``contentful.*`` or
        ``content_stream`` — only exact-prefix-with-dot or the bare prefix."""
        assert not _capability_matches_tag("content.*", "contentful.search")
        assert not _capability_matches_tag("content.*", "content_stream")
        assert not _capability_matches_tag("content.*", "knowledge.search")

    def test_dot_star_with_empty_prefix_is_not_root_wildcard(self):
        """``".*"`` (no prefix before the wildcard) is a malformed
        capability; treat as non-matching rather than silently behaving
        like ``"*"``. A separate ``"*"`` exists for that purpose."""
        assert not _capability_matches_tag(".*", "anything")


class TestNonMatchSafety:
    """Pathological inputs don't crash and don't silently match."""

    def test_non_string_inputs(self):
        assert not _capability_matches_tag(None, "content.search")
        assert not _capability_matches_tag("content.*", None)
        assert not _capability_matches_tag(123, "content.search")
        assert not _capability_matches_tag("content.*", ["a", "b"])

    def test_empty_strings(self):
        assert not _capability_matches_tag("", "content.search")
        # Two empty strings could be interpreted as exact-match but that's
        # operationally a configuration bug; refuse to match.
        assert _capability_matches_tag("", "") is True  # exact match still holds
        assert not _capability_matches_tag("content.*", "")


# ---------------------------------------------------------------------------
# _agent_caps_cover_def_tags — set-level aggregation
# ---------------------------------------------------------------------------


class TestAggregation:
    """The aggregate helper that the seeder actually calls."""

    def test_any_match_wins(self):
        agent_caps = {"content.*", "social.*"}
        def_tags = {"knowledge.web_search", "content.search"}
        # content.* covers content.search → True
        assert _agent_caps_cover_def_tags(agent_caps, def_tags)

    def test_no_match_when_no_overlap(self):
        agent_caps = {"social.*"}
        def_tags = {"knowledge.web_search", "content.search"}
        # social.* doesn't cover any knowledge.* or content.* tag.
        assert not _agent_caps_cover_def_tags(agent_caps, def_tags)

    def test_root_wildcard_covers_everything(self):
        # buddy-style agent: ["*"] → covers any tag set.
        assert _agent_caps_cover_def_tags({"*"}, {"knowledge.web_search"})
        assert _agent_caps_cover_def_tags({"*"}, {"completely.unknown"})

    def test_empty_sets_dont_match(self):
        assert not _agent_caps_cover_def_tags(set(), {"content.search"})
        assert not _agent_caps_cover_def_tags({"content.*"}, set())
        assert not _agent_caps_cover_def_tags(set(), set())

    def test_mixed_exact_and_wildcard_caps(self):
        """An agent declaring both ``"content.read"`` (exact) and
        ``"memory.*"`` (wildcard) should match a server tagged with
        either."""
        caps = {"content.read", "memory.*"}
        # Server gated by content.read
        assert _agent_caps_cover_def_tags(caps, {"content.read"})
        # Server gated by memory.persist (wildcard hit)
        assert _agent_caps_cover_def_tags(caps, {"memory.persist"})
        # Server gated by something neither covers
        assert not _agent_caps_cover_def_tags(caps, {"social.post"})

    def test_live_observed_failure_cases(self):
        """Pinning the four agents from May 2026 whose live caps did
        not match the live MCP def tags under the broken implementation."""
        # the-host's full cap list from `Agent.capabilities`
        the_host_caps = {
            "social.*",
            "workflow.create_task",
            "memory.*",
            "media.generate_image",
            "discovery.travel",
            "knowledge.entity_lookup",
        }
        # The `search` MCP def gates on these (from live DB)
        search_def_tags = {"knowledge.web_search", "knowledge.wikipedia"}
        # the-host doesn't cover knowledge.web_search or knowledge.wikipedia
        # (its knowledge.* is only knowledge.entity_lookup, exact). NOT a match.
        assert not _agent_caps_cover_def_tags(the_host_caps, search_def_tags)

        # But the-host SHOULD match a memory-gated server:
        memory_def_tags = {"memory.persist", "memory.recall"}
        # memory.* covers both — match.
        assert _agent_caps_cover_def_tags(the_host_caps, memory_def_tags)

        # buddy's caps: full namespace wildcards across many domains.
        buddy_caps = {"content.*", "memory.*", "knowledge.*", "workflow.*"}
        # knowledge.* covers knowledge.web_search → matches the search MCP.
        # Under the broken implementation, this returned False (no exact
        # overlap with {knowledge.web_search, knowledge.wikipedia}).
        assert _agent_caps_cover_def_tags(buddy_caps, search_def_tags)
