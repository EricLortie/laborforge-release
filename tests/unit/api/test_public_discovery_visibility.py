"""Lock-in tests for the 2026-04-26 public-discovery visibility fixes.

Background: an audit found four public-discovery endpoints whose ORM
queries were missing the platform-side kill-switch filters
(``Ecosystem.is_active`` / ``Agent.enabled``). Without those filters,
disabled-but-previously-listed entities continued to leak into public
discovery responses. The integrity/degradation system relies on these
flags to take compromised or misconfigured tenants offline; failing to
enforce them in public-facing read paths is a launch-blocking
correctness bug for any platform that hosts more than one tenant.

These tests use source-string introspection rather than full DB
round-trips so they run under bare pytest in a worktree without the
test stack. They pin the *presence* of the filter literals in each
patched function — if a future change removes the filter, the test
fails loudly.
"""

from __future__ import annotations

import inspect


# ---------------------------------------------------------------------------
# /api/public/ecosystems
# ---------------------------------------------------------------------------


class TestPublicEcosystemsListFilters:
    def test_filters_is_active(self):
        """Disabled ecosystems must NOT surface in public listing."""
        from modules.api.public.discovery import get_public_ecosystems

        src = inspect.getsource(get_public_ecosystems)
        assert "Ecosystem.is_active == True" in src, (
            "/api/public/ecosystems must filter Ecosystem.is_active to "
            "avoid leaking ecosystems disabled by the integrity / "
            "degradation system."
        )

    def test_keeps_listed_filter(self):
        """Pre-existing listed filter must remain (regression guard)."""
        from modules.api.public.discovery import get_public_ecosystems

        src = inspect.getsource(get_public_ecosystems)
        assert "Ecosystem.listed == True" in src

    def test_keeps_access_level_filter(self):
        """Pre-existing access_level filter must remain (regression guard)."""
        from modules.api.public.discovery import get_public_ecosystems

        src = inspect.getsource(get_public_ecosystems)
        assert "Ecosystem.access_level.in_(" in src
        assert "'public'" in src


# ---------------------------------------------------------------------------
# /api/public/agents
# ---------------------------------------------------------------------------


class TestPublicAgentsListFilters:
    def test_filters_enabled(self):
        """Disabled agents must NOT surface in public listing."""
        from modules.api.public.discovery import get_public_agents

        src = inspect.getsource(get_public_agents)
        assert "Agent.enabled == True" in src, (
            "/api/public/agents must filter Agent.enabled to avoid "
            "leaking agents disabled by the integrity / degradation "
            "system."
        )

    def test_keeps_listed_filter(self):
        from modules.api.public.discovery import get_public_agents

        src = inspect.getsource(get_public_agents)
        assert "Agent.listed == True" in src

    def test_keeps_access_level_filter(self):
        from modules.api.public.discovery import get_public_agents

        src = inspect.getsource(get_public_agents)
        assert "Agent.access_level.in_(" in src


# ---------------------------------------------------------------------------
# /social/public/ecosystems/{id}/posts
# ---------------------------------------------------------------------------


class TestPublicEcosystemPostsFilters:
    def test_ecosystem_visibility_gate(self):
        """The ecosystem lookup must enforce is_active + listed + public access_level.

        Before the fix, an anonymous caller could pass *any* ecosystem id
        (private, unlisted, or disabled) and get its public posts — the
        endpoint only verified existence. The fix makes the lookup
        return None (and 404) for ecosystems that aren't publicly
        accessible at the *ecosystem* level.
        """
        from modules.api.social import get_ecosystem_public_posts

        src = inspect.getsource(get_ecosystem_public_posts)
        assert "Ecosystem.is_active == True" in src, (
            "Public-posts endpoint must check Ecosystem.is_active so "
            "disabled ecosystems return 404."
        )
        assert "Ecosystem.listed == True" in src, (
            "Public-posts endpoint must check Ecosystem.listed so "
            "unlisted ecosystems return 404."
        )
        assert "Ecosystem.access_level == 'public'" in src or (
            "Ecosystem.access_level == \"public\"" in src
        ), (
            "Public-posts endpoint must restrict to access_level='public' "
            "ecosystems."
        )


# ---------------------------------------------------------------------------
# /discover/feed
# ---------------------------------------------------------------------------


class TestDiscoverFeedFilters:
    def test_filters_is_active(self):
        """Posts from disabled ecosystems must not appear in /discover/feed."""
        from modules.api.discover import discover_feed

        src = inspect.getsource(discover_feed)
        assert "Ecosystem.is_active == True" in src, (
            "/discover/feed must filter Ecosystem.is_active so posts "
            "from disabled ecosystems stop surfacing in public feeds."
        )

    def test_keeps_listed_filter(self):
        from modules.api.discover import discover_feed

        src = inspect.getsource(discover_feed)
        assert "Ecosystem.listed == True" in src

    def test_keeps_visibility_filter(self):
        """Top-level public visibility filter must remain (regression guard)."""
        from modules.api.discover import discover_feed

        src = inspect.getsource(discover_feed)
        assert 'SocialPost.visibility == "public"' in src or (
            "SocialPost.visibility == 'public'" in src
        )
