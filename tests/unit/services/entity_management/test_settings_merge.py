"""
Unit tests for settings_merge utilities.
"""

import pytest

from modules.services.entity_management.settings_merge import (
    deep_merge_dicts,
    merge_settings_from_yaml,
    apply_settings_patch,
    merge_list_fields,
    SETTINGS_TO_SYNC,
)


class TestDeepMergeDicts:
    """Tests for deep_merge_dicts function."""

    def test_simple_merge(self):
        """Test merging flat dictionaries."""
        base = {"a": 1, "b": 2}
        override = {"b": 3, "c": 4}
        result = deep_merge_dicts(base, override)

        assert result == {"a": 1, "b": 3, "c": 4}
        # Original dicts should not be modified
        assert base == {"a": 1, "b": 2}
        assert override == {"b": 3, "c": 4}

    def test_nested_merge(self):
        """Test deep merging of nested dictionaries."""
        base = {
            "level1": {
                "level2": {
                    "x": 1,
                    "y": 2,
                }
            }
        }
        override = {
            "level1": {
                "level2": {
                    "y": 3,
                    "z": 4,
                }
            }
        }
        result = deep_merge_dicts(base, override)

        assert result["level1"]["level2"] == {"x": 1, "y": 3, "z": 4}

    def test_override_replaces_non_dict(self):
        """Test that non-dict values are replaced entirely."""
        base = {"a": [1, 2, 3], "b": "string"}
        override = {"a": [4, 5], "b": "new_string"}
        result = deep_merge_dicts(base, override)

        assert result["a"] == [4, 5]
        assert result["b"] == "new_string"

    def test_empty_base(self):
        """Test merging into empty base."""
        base = {}
        override = {"a": 1, "b": {"c": 2}}
        result = deep_merge_dicts(base, override)

        assert result == override

    def test_empty_override(self):
        """Test merging empty override."""
        base = {"a": 1, "b": {"c": 2}}
        override = {}
        result = deep_merge_dicts(base, override)

        assert result == base


class TestMergeSettingsFromYaml:
    """Tests for merge_settings_from_yaml function."""

    def test_merge_with_whitelist(self):
        """Test that only whitelisted keys are merged."""
        existing = {"feature_flags": {"old": True}}
        yaml_settings = {
            "feature_flags": {"new": True},
            "secret_key": "should_be_ignored",
        }

        result, updated_keys = merge_settings_from_yaml(
            existing,
            yaml_settings,
            settings_whitelist=["feature_flags"],
        )

        assert "feature_flags" in result
        assert result["feature_flags"]["new"] == True
        assert "secret_key" not in result
        assert "feature_flags" in updated_keys

    def test_deep_merge_in_whitelist(self):
        """Test that whitelisted dict values are deep merged."""
        existing = {"session_config": {"timeout": 30, "retries": 3}}
        yaml_settings = {"session_config": {"timeout": 60}}

        result, updated_keys = merge_settings_from_yaml(
            existing,
            yaml_settings,
            settings_whitelist=["session_config"],
        )

        assert result["session_config"]["timeout"] == 60
        assert result["session_config"]["retries"] == 3
        assert "session_config" in updated_keys

    def test_default_whitelist(self):
        """Test that SETTINGS_TO_SYNC is used as default whitelist."""
        # This just verifies the list is populated
        assert len(SETTINGS_TO_SYNC) > 0
        assert "feature_flags" in SETTINGS_TO_SYNC
        assert "session_config" in SETTINGS_TO_SYNC
        assert "knowledge_vault" in SETTINGS_TO_SYNC

    def test_avatar_block_is_whitelisted(self):
        """
        Regression: ``settings.avatar.*`` must round-trip from ecosystem
        YAML into ``Ecosystem.settings``. ``YAMLSeeder._generate_agent_avatar``
        reads ``avatar.default_family`` / ``default_visualizer_type`` /
        ``default_color_scheme`` via the cascading-config manager when
        generating per-agent avatars. If the key is dropped from this
        whitelist, the entire per-tenant identity portfolio collapses
        back to weighted-random defaults and PR #498's variety story
        dies on arrival — observed in DB row inspection after a 2026-06-02
        reset where ``ecosystem.settings.avatar`` was missing for all
        four configured tenants despite the YAML being present and
        correctly indented.
        """
        existing = {}
        yaml_settings = {
            "avatar": {
                "default_family": "visualizer",
                "default_visualizer_type": "blocks",
                "default_color_scheme": "monochrome",
            }
        }

        result, updated_keys = merge_settings_from_yaml(existing, yaml_settings)

        assert "avatar" in SETTINGS_TO_SYNC, (
            "`avatar` must stay in SETTINGS_TO_SYNC — see comment at the "
            "definition site. Removing it silently breaks tenant-default "
            "avatar identities."
        )
        assert result.get("avatar", {}).get("default_visualizer_type") == "blocks"
        assert result["avatar"]["default_color_scheme"] == "monochrome"
        assert "avatar" in updated_keys

    def test_assistant_orientation_is_whitelisted(self):
        """
        Regression: ``settings.assistant_orientation`` must round-trip from
        ecosystem YAML into ``Ecosystem.settings``. The orientation seeder
        (``ecosystem_assistant_orientation_task_seeder``) reads it to decide
        whether to create the one-shot "coming online" task. Observed dropped
        after a 2026-06-14 reseed — PR #863's eric opt-in was silently lost
        because the key wasn't in SETTINGS_TO_SYNC, so orientation never fired
        despite the YAML being present and correctly indented.
        """
        existing = {}
        yaml_settings = {"assistant_orientation": True}

        result, updated_keys = merge_settings_from_yaml(existing, yaml_settings)

        assert "assistant_orientation" in SETTINGS_TO_SYNC, (
            "`assistant_orientation` must stay in SETTINGS_TO_SYNC — removing "
            "it silently drops the orientation opt-in and the task never seeds."
        )
        assert result.get("assistant_orientation") is True
        assert "assistant_orientation" in updated_keys


class TestApplySettingsPatch:
    """Tests for apply_settings_patch function."""

    def test_shallow_merge(self):
        """Test shallow merge mode."""
        existing = {"a": {"b": 1, "c": 2}}
        patch = {"a": {"d": 3}}

        result = apply_settings_patch(existing, patch, deep=False)

        # Shallow merge replaces the entire "a" value
        assert result["a"] == {"d": 3}

    def test_deep_merge(self):
        """Test deep merge mode."""
        existing = {"a": {"b": 1, "c": 2}}
        patch = {"a": {"d": 3}}

        result = apply_settings_patch(existing, patch, deep=True)

        # Deep merge preserves existing nested values
        assert result["a"] == {"b": 1, "c": 2, "d": 3}

    def test_empty_patch(self):
        """Test with empty patch."""
        existing = {"a": 1}
        result = apply_settings_patch(existing, {})
        assert result == {"a": 1}

    def test_none_patch(self):
        """Test with None patch."""
        existing = {"a": 1}
        result = apply_settings_patch(existing, None)
        assert result == {"a": 1}


class TestMergeListFields:
    """Tests for merge_list_fields function."""

    def test_replace_mode(self):
        """Test replace mode replaces the entire list."""
        existing = ["a", "b", "c"]
        incoming = ["d", "e"]

        result = merge_list_fields(existing, incoming, "replace")
        assert result == ["d", "e"]

    def test_append_mode(self):
        """Test append mode adds new items."""
        existing = ["a", "b"]
        incoming = ["b", "c", "d"]

        result = merge_list_fields(existing, incoming, "append")
        assert result == ["a", "b", "c", "d"]

    def test_append_preserves_order(self):
        """Test that append preserves original order."""
        existing = ["z", "a"]
        incoming = ["b"]

        result = merge_list_fields(existing, incoming, "append")
        assert result == ["z", "a", "b"]

    def test_remove_mode(self):
        """Test remove mode removes specified items."""
        existing = ["a", "b", "c", "d"]
        incoming = ["b", "d"]

        result = merge_list_fields(existing, incoming, "remove")
        assert result == ["a", "c"]

    def test_empty_existing(self):
        """Test with empty existing list."""
        result = merge_list_fields([], ["a", "b"], "append")
        assert result == ["a", "b"]

    def test_none_existing(self):
        """Test with None existing list."""
        result = merge_list_fields(None, ["a", "b"], "append")
        assert result == ["a", "b"]

    def test_invalid_mode_raises(self):
        """Test that invalid mode raises ValueError."""
        with pytest.raises(ValueError, match="Unknown merge mode"):
            merge_list_fields(["a"], ["b"], "invalid")
