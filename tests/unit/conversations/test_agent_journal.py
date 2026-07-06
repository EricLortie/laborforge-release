"""
Tests for agent_journal.py

Covers:
- get_journal_config() for predefined and dynamic journal types
- Journal type routing and fallback behavior
"""

import pytest

from modules.conversations.agent_journal import (
    get_journal_config,
    JOURNAL_TYPES,
)


class TestGetJournalConfig:
    """Tests for get_journal_config() function."""

    @pytest.mark.unit
    def test_predefined_reflection_type(self):
        """Predefined 'reflection' type returns correct config."""
        config = get_journal_config("reflection")

        assert config == JOURNAL_TYPES["reflection"]
        assert "{agent_name}" in config["title_template"]
        assert config["max_age_days"] is None  # Never expires

    @pytest.mark.unit
    def test_predefined_planning_type(self):
        """Predefined 'planning' type returns correct config."""
        config = get_journal_config("planning")

        assert config == JOURNAL_TYPES["planning"]
        assert "Planning" in config["title_template"]

    @pytest.mark.unit
    def test_predefined_autonomy_type(self):
        """Predefined 'autonomy' type returns correct config."""
        config = get_journal_config("autonomy")

        assert config == JOURNAL_TYPES["autonomy"]
        assert "Autonomy" in config["title_template"]

    @pytest.mark.unit
    def test_predefined_social_type(self):
        """Predefined 'social' type returns correct config with expiration."""
        config = get_journal_config("social")

        assert config == JOURNAL_TYPES["social"]
        assert config["max_age_days"] == 90  # Expires after 90 days

    @pytest.mark.unit
    def test_dynamic_task_type_simple(self):
        """Dynamic task_* type generates appropriate config."""
        config = get_journal_config("task_daily_entity_extraction")

        assert "{agent_name}" in config["title_template"]
        assert "Daily Entity Extraction" in config["title_template"]
        assert "Scheduled task execution log" in config["description"]
        assert config["max_age_days"] == 30

    @pytest.mark.unit
    def test_dynamic_task_type_with_underscores(self):
        """Dynamic task type with multiple underscores formats correctly."""
        config = get_journal_config("task_weekly_ontology_audit")

        assert "Weekly Ontology Audit" in config["title_template"]
        assert "Weekly Ontology Audit" in config["description"]

    @pytest.mark.unit
    def test_dynamic_task_type_single_word(self):
        """Dynamic task type with single word after prefix."""
        config = get_journal_config("task_cleanup")

        assert "Cleanup" in config["title_template"]
        assert config["max_age_days"] == 30

    @pytest.mark.unit
    def test_unknown_type_falls_back_to_reflection(self):
        """Unknown journal type falls back to reflection config."""
        config = get_journal_config("some_unknown_type")

        assert config == JOURNAL_TYPES["reflection"]

    @pytest.mark.unit
    def test_empty_string_falls_back_to_reflection(self):
        """Empty string falls back to reflection config."""
        config = get_journal_config("")

        assert config == JOURNAL_TYPES["reflection"]

    @pytest.mark.unit
    def test_task_prefix_only_generates_empty_name(self):
        """Just 'task_' prefix generates config with empty task name."""
        config = get_journal_config("task_")

        # Should still work, just with empty task name
        assert "{agent_name}" in config["title_template"]
        assert config["max_age_days"] == 30

    @pytest.mark.unit
    def test_all_predefined_types_have_required_keys(self):
        """All predefined journal types have required config keys."""
        required_keys = {"title_template", "description", "max_age_days"}

        for journal_type, config in JOURNAL_TYPES.items():
            assert required_keys.issubset(config.keys()), \
                f"Journal type '{journal_type}' missing keys: {required_keys - config.keys()}"

    @pytest.mark.unit
    def test_dynamic_type_has_required_keys(self):
        """Dynamic task types have all required config keys."""
        config = get_journal_config("task_test_task")

        assert "title_template" in config
        assert "description" in config
        assert "max_age_days" in config

    @pytest.mark.unit
    def test_title_template_is_formattable(self):
        """Title templates can be formatted with agent_name."""
        for journal_type in list(JOURNAL_TYPES.keys()) + ["task_test"]:
            config = get_journal_config(journal_type)

            # Should not raise
            formatted = config["title_template"].format(agent_name="TestAgent")
            assert "TestAgent" in formatted
