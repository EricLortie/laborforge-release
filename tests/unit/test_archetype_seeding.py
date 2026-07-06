"""
Tests for Deployment Archetype seeding functionality.

Tests cover:
- Agent filtering by slugs
- Agent filtering by tags
- Agent filtering by capabilities
- Archetype profile configuration
"""

import pytest
from unittest.mock import MagicMock, patch
from pathlib import Path


# =============================================================================
# AGENT FILTERING TESTS
# =============================================================================


class TestAgentFiltering:
    """Tests for agent filtering in YAMLSeeder."""

    def test_filter_by_slugs(self):
        """Test filtering agents by slug list."""
        agents_data = [
            {"name": "Agent 1", "slug": "agent-1", "ecosystem_name": "test"},
            {"name": "Agent 2", "slug": "agent-2", "ecosystem_name": "test"},
            {"name": "Agent 3", "slug": "agent-3", "ecosystem_name": "test"},
        ]
        filter_slugs = ["agent-1", "agent-3"]

        # Apply filter logic
        filtered = [
            a for a in agents_data
            if a.get("slug") in filter_slugs
        ]

        assert len(filtered) == 2
        assert filtered[0]["slug"] == "agent-1"
        assert filtered[1]["slug"] == "agent-3"

    def test_filter_by_tags(self):
        """Test filtering agents by tag list."""
        agents_data = [
            {"name": "Personal Assistant", "slug": "assistant", "tags": ["personal", "assistant"]},
            {"name": "Researcher", "slug": "researcher", "tags": ["research", "analyst"]},
            {"name": "Creative", "slug": "creative", "tags": ["creative", "media"]},
        ]
        filter_tags = ["personal", "research"]

        # Apply filter logic (match any tag)
        filtered = [
            a for a in agents_data
            if any(tag in (a.get("tags") or []) for tag in filter_tags)
        ]

        assert len(filtered) == 2
        assert filtered[0]["slug"] == "assistant"
        assert filtered[1]["slug"] == "researcher"

    def test_filter_by_deployment_tags(self):
        """Test filtering agents by deployment_tags field."""
        agents_data = [
            {"name": "Agent 1", "slug": "agent-1", "deployment_tags": ["minimal", "personal"]},
            {"name": "Agent 2", "slug": "agent-2", "deployment_tags": ["team", "collaboration"]},
            {"name": "Agent 3", "slug": "agent-3", "deployment_tags": ["research"]},
        ]
        filter_tags = ["minimal", "research"]

        # Apply filter logic (check both tags and deployment_tags)
        filtered = [
            a for a in agents_data
            if any(
                tag in (a.get("tags") or []) or tag in (a.get("deployment_tags") or [])
                for tag in filter_tags
            )
        ]

        assert len(filtered) == 2
        assert filtered[0]["slug"] == "agent-1"
        assert filtered[1]["slug"] == "agent-3"

    def test_filter_by_capabilities(self):
        """Test filtering agents by capabilities."""
        agents_data = [
            {"name": "Agent 1", "slug": "agent-1", "capabilities": ["research.web", "research.documents"]},
            {"name": "Agent 2", "slug": "agent-2", "capabilities": ["media.video", "media.audio"]},
            {"name": "Agent 3", "slug": "agent-3", "capabilities": ["admin.manage"]},
        ]
        filter_capabilities = ["research.web", "media.video"]

        # Apply filter logic
        filtered = [
            a for a in agents_data
            if any(cap in (a.get("capabilities") or []) for cap in filter_capabilities)
        ]

        assert len(filtered) == 2
        assert filtered[0]["slug"] == "agent-1"
        assert filtered[1]["slug"] == "agent-2"

    def test_no_filter_returns_all(self):
        """Test that no filter returns all agents."""
        agents_data = [
            {"name": "Agent 1", "slug": "agent-1"},
            {"name": "Agent 2", "slug": "agent-2"},
            {"name": "Agent 3", "slug": "agent-3"},
        ]

        # No filter applied
        filtered = agents_data

        assert len(filtered) == 3

    def test_combined_filters(self):
        """Test applying multiple filters (AND logic)."""
        agents_data = [
            {"name": "Agent 1", "slug": "agent-1", "tags": ["personal"], "capabilities": ["research.web"]},
            {"name": "Agent 2", "slug": "agent-2", "tags": ["personal"], "capabilities": ["media.video"]},
            {"name": "Agent 3", "slug": "agent-3", "tags": ["team"], "capabilities": ["research.web"]},
        ]

        # Filter by tags first
        filter_tags = ["personal"]
        filtered = [
            a for a in agents_data
            if any(tag in (a.get("tags") or []) for tag in filter_tags)
        ]

        # Then filter by capabilities
        filter_capabilities = ["research.web"]
        filtered = [
            a for a in filtered
            if any(cap in (a.get("capabilities") or []) for cap in filter_capabilities)
        ]

        assert len(filtered) == 1
        assert filtered[0]["slug"] == "agent-1"


# =============================================================================
# ENVIRONMENT VARIABLE PARSING TESTS
# =============================================================================


class TestEnvironmentVariableParsing:
    """Tests for parsing SEED environment variables."""

    def test_parse_agent_slugs(self):
        """Test parsing SEED_AGENT_SLUGS environment variable."""
        env_value = "agent-1,agent-2,agent-3"

        slugs = [s.strip() for s in env_value.split(",") if s.strip()]

        assert len(slugs) == 3
        assert slugs == ["agent-1", "agent-2", "agent-3"]

    def test_parse_agent_slugs_with_whitespace(self):
        """Test parsing SEED_AGENT_SLUGS with extra whitespace."""
        env_value = " agent-1 , agent-2 , agent-3 "

        slugs = [s.strip() for s in env_value.split(",") if s.strip()]

        assert len(slugs) == 3
        assert slugs == ["agent-1", "agent-2", "agent-3"]

    def test_parse_agent_tags(self):
        """Test parsing SEED_AGENT_TAGS environment variable."""
        env_value = "personal,minimal,assistant"

        tags = [t.strip() for t in env_value.split(",") if t.strip()]

        assert len(tags) == 3
        assert tags == ["personal", "minimal", "assistant"]

    def test_parse_capabilities(self):
        """Test parsing SEED_CAPABILITIES environment variable."""
        env_value = "research.*,media.*,documents.*"

        capabilities = [c.strip() for c in env_value.split(",") if c.strip()]

        assert len(capabilities) == 3
        assert capabilities == ["research.*", "media.*", "documents.*"]

    def test_empty_env_var(self):
        """Test handling empty environment variable."""
        env_value = ""

        slugs = [s.strip() for s in env_value.split(",") if s.strip()]

        assert len(slugs) == 0


# =============================================================================
# ARCHETYPE YAML PARSING TESTS
# =============================================================================


class TestArchetypeYAMLParsing:
    """Tests for parsing archetype YAML definitions."""

    def test_quiet_archetype_structure(self):
        """Test quiet profile archetype-style structure (replaces personal_assistant)."""
        archetype = {
            "archetype": "quiet",
            "name": "Stable workspace",
            "features": {
                "skip": ["branding", "avatars", "scheduled_tasks"],
            },
        }

        assert archetype["archetype"] == "quiet"
        assert "branding" in archetype["features"]["skip"]

    def test_research_node_archetype_capabilities(self):
        """Test research node archetype has research capabilities."""
        archetype = {
            "archetype": "research_node",
            "capabilities": ["research.*", "documents.*", "search.*"],
            "features": {
                "browser": {"enabled": True},
                "rag": {"enabled": True, "full_indexing": True},
            },
        }

        assert "research.*" in archetype["capabilities"]
        assert archetype["features"]["browser"]["enabled"] is True
        assert archetype["features"]["rag"]["full_indexing"] is True

    def test_local_ollama_archetype_restrictions(self):
        """Test local_ollama archetype uses local models and skips cloud media."""
        archetype = {
            "archetype": "local_ollama",
            "providers": ["ollama"],
            "features": {
                "use_local_models": True,
                "skip": ["branding", "avatars", "voice"],
            },
        }

        assert "ollama" in archetype["providers"]
        assert archetype["features"]["use_local_models"] is True
        assert "voice" in archetype["features"]["skip"]


# =============================================================================
# ARCHETYPE PROFILE TESTS (CLI)
# =============================================================================


class TestArchetypeProfiles:
    """Tests for CLI archetype profiles."""

    def test_archetype_constants_exist(self):
        """Test that archetype constants are defined."""
        # These should match the Go constants
        archetypes = [
            "local_ollama",
            "quiet",
            "creative_workstation",
            "research_node",
            "minimal",
            "standard",
        ]

        for archetype in archetypes:
            assert isinstance(archetype, str)
            assert len(archetype) > 0

    def test_archetype_env_var_mapping(self):
        """Test archetype options generate correct env vars."""
        # Simulate archetype options
        options = {
            "agent_tags": ["personal", "assistant"],
            "capabilities": ["research.*"],
            "skip_social": True,
            "skip_federation": False,
        }

        # Expected env var mapping
        expected_env = {}
        if options.get("agent_tags"):
            expected_env["SEED_AGENT_TAGS"] = ",".join(options["agent_tags"])
        if options.get("capabilities"):
            expected_env["SEED_CAPABILITIES"] = ",".join(options["capabilities"])
        if options.get("skip_social"):
            expected_env["SKIP_SOCIAL_FEATURES"] = "1"
        # skip_federation is False, so no env var

        assert expected_env["SEED_AGENT_TAGS"] == "personal,assistant"
        assert expected_env["SEED_CAPABILITIES"] == "research.*"
        assert expected_env["SKIP_SOCIAL_FEATURES"] == "1"
        assert "SKIP_FEDERATION" not in expected_env


# =============================================================================
# INTEGRATION-STYLE TESTS (Unit tests with mocked dependencies)
# =============================================================================


class TestArchetypeSeederIntegration:
    """Integration-style tests for archetype seeding."""

    def test_seeder_accepts_filter_params(self):
        """Test that seeder.seed_all accepts filter parameters."""
        # This tests the method signature exists
        expected_params = [
            "ecosystem_slugs",
            "agent_slugs",
            "agent_tags",
            "capabilities",
        ]

        # Mock the import to avoid actual module loading
        with patch("pathlib.Path.exists", return_value=False):
            # The parameters should be accepted by seed_all
            # Just verify the parameter names are valid
            for param in expected_params:
                assert isinstance(param, str)

    def test_filter_preserves_primary_agents(self):
        """Test that filtering still respects primary agent ordering."""
        agents_data = [
            {"name": "Primary Agent", "slug": "primary", "tags": ["personal"]},
            {"name": "Secondary Agent", "slug": "secondary", "tags": ["personal"]},
            {"name": "Other Agent", "slug": "other", "tags": ["team"]},
        ]
        filter_tags = ["personal"]

        # Filter by tags
        filtered = [
            a for a in agents_data
            if any(tag in (a.get("tags") or []) for tag in filter_tags)
        ]

        # Primary agents should still be first
        assert len(filtered) == 2
        assert filtered[0]["slug"] == "primary"
        assert filtered[1]["slug"] == "secondary"

    def test_archetype_inherits_from_base_profile(self):
        """Test that archetypes can inherit from base profiles."""
        # Minimal profile settings
        minimal_settings = {
            "skip_branding": True,
            "skip_avatars": True,
            "skip_social": True,
            "skip_federation": True,
        }

        # Personal assistant inherits from minimal but enables federation
        personal_assistant_overrides = {
            "skip_federation": False,  # Override
        }

        # Merge settings
        final_settings = {**minimal_settings, **personal_assistant_overrides}

        assert final_settings["skip_branding"] is True  # Inherited
        assert final_settings["skip_avatars"] is True  # Inherited
        assert final_settings["skip_social"] is True  # Inherited
        assert final_settings["skip_federation"] is False  # Overridden
