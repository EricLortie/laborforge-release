"""Agent slug = readable name + short hash (the ChatGPT custom-GPT model).

`Agent.slug` is a GLOBAL unique namespace (agents are portable identities:
@mentions, email, federation). The old -1/-2 counter was both ugly and broken
cross-tenant — scoped to one ecosystem it returned a slug that then collided
against the global unique constraint, hard-failing the second tenant that wanted
a shared name. The hash suffix makes derived slugs unique by construction, so any
number of agents (across ecosystems, or successive versions of one agent) can
share a display name.
"""

import re

from modules.utils.slug_generator import (
    generate_agent_slug,
    generate_unique_agent_slug,
)

# name segments, then a final 6-char hash segment
_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*-[a-z0-9]{6}$")


def test_format_is_name_plus_hash():
    s = generate_agent_slug("Research Assistant")
    assert s.startswith("research-assistant-")
    assert _SLUG_RE.match(s), s


def test_same_name_yields_distinct_slugs():
    slugs = {generate_agent_slug("Editor") for _ in range(50)}
    # 6 chars from a 31-char alphabet => collisions are astronomically unlikely
    assert len(slugs) >= 49, slugs
    assert all(s.startswith("editor-") for s in slugs)


def test_empty_name_falls_back_to_agent():
    s = generate_agent_slug("")
    assert s.startswith("agent-")
    assert _SLUG_RE.match(s), s


def test_unicode_and_symbols_are_stripped_to_valid_slug():
    s = generate_agent_slug("Søren's Café Bot!!!")
    assert _SLUG_RE.match(s), s


def test_long_name_capped_before_hash():
    s = generate_agent_slug("x" * 200)
    base, _, h = s.rpartition("-")
    assert len(base) <= 40, base
    assert len(h) == 6, h


def test_unique_helper_retries_past_taken_slugs():
    calls = {"n": 0}

    def exists(_s):
        calls["n"] += 1
        return calls["n"] <= 2  # first two candidates are "taken"

    s = generate_unique_agent_slug(exists, "Editor")
    assert s.startswith("editor-")
    assert calls["n"] >= 3  # had to retry past the two taken ones


def test_unique_helper_returns_unused_slug():
    used = {generate_agent_slug("Bot") for _ in range(5)}
    s = generate_unique_agent_slug(lambda x: x in used, "Bot")
    assert s not in used
    assert s.startswith("bot-")
