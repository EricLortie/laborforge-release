"""
Unit tests for the checkpoint system.

Tests the CheckpointManager class for resumable import operations.
"""

import json
import os
import tempfile
from pathlib import Path
from unittest.mock import Mock

import pytest

from modules.import_migration.checkpoint import (
    CheckpointManager,
    EntityProgress,
    find_existing_checkpoint,
    get_checkpoint_path,
)


class TestCheckpointManager:
    """Tests for CheckpointManager class."""

    @pytest.fixture
    def temp_dir(self):
        """Create a temporary directory for checkpoint files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    @pytest.fixture
    def checkpoint(self, temp_dir):
        """Create a checkpoint manager for testing."""
        checkpoint_path = temp_dir / ".checkpoint.json"
        return CheckpointManager(checkpoint_path)

    def test_initialize_new_checkpoint(self, temp_dir):
        """Test creating a new checkpoint."""
        checkpoint_path = temp_dir / ".checkpoint.json"
        checkpoint = CheckpointManager(checkpoint_path)

        assert checkpoint.import_id is not None
        assert checkpoint.status == "initialized"
        assert checkpoint.data["version"] == "1.0"

    def test_initialize_with_custom_import_id(self, temp_dir):
        """Test creating checkpoint with custom import ID."""
        checkpoint_path = temp_dir / ".checkpoint.json"
        checkpoint = CheckpointManager(checkpoint_path, import_id="custom-id-123")

        assert checkpoint.import_id == "custom-id-123"

    def test_save_and_load_checkpoint(self, temp_dir):
        """Test saving and loading a checkpoint."""
        checkpoint_path = temp_dir / ".checkpoint.json"

        # Create and save
        checkpoint1 = CheckpointManager(checkpoint_path)
        checkpoint1.set_metadata(target_ecosystem_id=42)
        checkpoint1.init_entity("conversations", total=100)
        checkpoint1.update_progress("conversations", line_number=50, source_id=25)
        checkpoint1.save()

        # Load in new instance
        checkpoint2 = CheckpointManager(checkpoint_path)

        assert checkpoint2.data["target_ecosystem_id"] == 42
        progress = checkpoint2.get_entity_progress("conversations")
        assert progress["total"] == 100
        assert progress["processed"] == 1
        assert progress["last_line_number"] == 50
        assert progress["last_source_id"] == 25

    def test_entity_progress_tracking(self, checkpoint):
        """Test tracking progress for entities."""
        checkpoint.init_entity("messages", total=1000)

        # Process some records
        for i in range(1, 11):
            checkpoint.update_progress("messages", line_number=i, source_id=i)

        progress = checkpoint.get_entity_progress("messages")
        assert progress["processed"] == 10
        assert progress["last_line_number"] == 10
        assert progress["last_source_id"] == 10
        assert not progress["completed"]

    def test_mark_completed(self, checkpoint):
        """Test marking an entity as completed."""
        checkpoint.init_entity("conversations")
        checkpoint.update_progress("conversations", line_number=100)
        checkpoint.mark_completed("conversations")

        assert checkpoint.is_completed("conversations")
        progress = checkpoint.get_entity_progress("conversations")
        assert progress["completed"] is True

    def test_can_resume(self, checkpoint):
        """Test can_resume logic."""
        # New entity - can't resume
        checkpoint.init_entity("conversations")
        assert not checkpoint.can_resume("conversations")

        # After processing some - can resume
        checkpoint.update_progress("conversations", line_number=50)
        assert checkpoint.can_resume("conversations")

        # After completion - can't resume
        checkpoint.mark_completed("conversations")
        assert not checkpoint.can_resume("conversations")

    def test_get_resume_line(self, checkpoint):
        """Test getting resume line number."""
        # Non-existent entity
        assert checkpoint.get_resume_line("unknown") == 0

        # Entity with progress
        checkpoint.init_entity("messages")
        checkpoint.update_progress("messages", line_number=500)
        assert checkpoint.get_resume_line("messages") == 500

    def test_id_mapping_registration(self, checkpoint):
        """Test registering ID mappings."""
        checkpoint.register_id_mapping("conversation", 1, 101)
        checkpoint.register_id_mapping("conversation", 2, 102)
        checkpoint.register_id_mapping("agent", 5, 205)

        mappings = checkpoint.get_id_mappings("conversation")
        assert mappings == {1: 101, 2: 102}

        agent_mappings = checkpoint.get_id_mappings("agent")
        assert agent_mappings == {5: 205}

    def test_restore_id_mappings(self, checkpoint):
        """Test restoring ID mappings to an IDMapper."""
        checkpoint.register_id_mapping("conversation", 1, 101)
        checkpoint.register_id_mapping("agent", 5, 205)

        # Mock IDMapper
        mock_mapper = Mock()
        checkpoint.restore_id_mappings(mock_mapper)

        # Verify calls
        mock_mapper.register.assert_any_call("conversation", 1, 101)
        mock_mapper.register.assert_any_call("agent", 5, 205)

    def test_error_tracking(self, checkpoint):
        """Test error recording."""
        checkpoint.add_error("messages", "Failed to parse JSON", record_id=123)
        checkpoint.add_error("messages", "Missing conversation_id", record_id=456)

        assert len(checkpoint.data["errors"]) == 2
        assert checkpoint.data["errors"][0]["entity_type"] == "messages"
        assert checkpoint.data["errors"][0]["record_id"] == 123

    def test_error_limit(self, checkpoint):
        """Test error list is limited to 1000."""
        for i in range(1100):
            checkpoint.add_error("test", f"Error {i}", record_id=i)

        assert len(checkpoint.data["errors"]) == 1000
        # Should keep the last 1000
        assert checkpoint.data["errors"][0]["error"] == "Error 100"

    def test_skip_and_error_counts(self, checkpoint):
        """Test tracking skipped and error counts."""
        checkpoint.init_entity("messages")

        # Process normally
        checkpoint.update_progress("messages", line_number=1)
        checkpoint.update_progress("messages", line_number=2)

        # Skip some
        checkpoint.update_progress("messages", line_number=3, processed=0, skipped=1)
        checkpoint.update_progress("messages", line_number=4, processed=0, skipped=1)

        # Error
        checkpoint.update_progress("messages", line_number=5, processed=0, errors=1)

        progress = checkpoint.get_entity_progress("messages")
        assert progress["processed"] == 2
        assert progress["skipped"] == 2
        assert progress["errors"] == 1

    def test_auto_save_interval(self, temp_dir):
        """Test auto-save triggers at interval."""
        checkpoint_path = temp_dir / ".checkpoint.json"
        checkpoint = CheckpointManager(checkpoint_path, auto_save_interval=5)
        checkpoint.init_entity("test")

        # Process 4 records - shouldn't save
        for i in range(1, 5):
            checkpoint.update_progress("test", line_number=i)

        # File shouldn't exist yet (initial state not saved)
        initial_mtime = checkpoint_path.stat().st_mtime if checkpoint_path.exists() else 0

        # 5th record should trigger save
        checkpoint.update_progress("test", line_number=5)

        # Force check by reloading
        checkpoint2 = CheckpointManager(checkpoint_path)
        progress = checkpoint2.get_entity_progress("test")
        assert progress["last_line_number"] == 5

    def test_get_summary(self, checkpoint):
        """Test getting checkpoint summary."""
        checkpoint.set_metadata(target_ecosystem_id=1)
        checkpoint.set_status("in_progress")
        checkpoint.init_entity("conversations", total=100)
        checkpoint.update_progress("conversations", line_number=50)
        checkpoint.mark_completed("conversations")
        checkpoint.init_entity("messages", total=1000)
        checkpoint.update_progress("messages", line_number=100)

        summary = checkpoint.get_summary()

        assert summary["status"] == "in_progress"
        assert summary["target_ecosystem_id"] == 1
        assert summary["entities"]["conversations"]["completed"] is True
        assert summary["entities"]["messages"]["completed"] is False

    def test_delete_checkpoint(self, temp_dir):
        """Test deleting checkpoint file."""
        checkpoint_path = temp_dir / ".checkpoint.json"
        checkpoint = CheckpointManager(checkpoint_path)
        checkpoint.save()

        assert checkpoint_path.exists()
        checkpoint.delete()
        assert not checkpoint_path.exists()

    def test_atomic_save(self, temp_dir):
        """Test that save is atomic (uses temp file + rename)."""
        checkpoint_path = temp_dir / ".checkpoint.json"
        checkpoint = CheckpointManager(checkpoint_path)
        checkpoint.init_entity("test")
        checkpoint.update_progress("test", line_number=100)
        checkpoint.save()

        # Verify no .tmp file left behind
        tmp_path = checkpoint_path.with_suffix(".tmp")
        assert not tmp_path.exists()
        assert checkpoint_path.exists()


class TestCheckpointHelpers:
    """Tests for checkpoint helper functions."""

    @pytest.fixture
    def temp_dir(self):
        """Create a temporary directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            yield Path(tmpdir)

    def test_get_checkpoint_path_default(self, temp_dir):
        """Test default checkpoint path generation."""
        path = get_checkpoint_path(temp_dir)
        assert path == temp_dir / ".checkpoint.json"

    def test_get_checkpoint_path_with_import_id(self, temp_dir):
        """Test checkpoint path with specific import ID."""
        path = get_checkpoint_path(temp_dir, import_id="abc123")
        assert path == temp_dir / ".checkpoint_abc123.json"

    def test_find_existing_checkpoint_default(self, temp_dir):
        """Test finding default checkpoint."""
        # No checkpoint
        assert find_existing_checkpoint(temp_dir) is None

        # Create default checkpoint
        default_path = temp_dir / ".checkpoint.json"
        default_path.write_text("{}")

        assert find_existing_checkpoint(temp_dir) == default_path

    def test_find_existing_checkpoint_named(self, temp_dir):
        """Test finding named checkpoint."""
        named_path = temp_dir / ".checkpoint_import123.json"
        named_path.write_text("{}")

        found = find_existing_checkpoint(temp_dir)
        assert found == named_path

    def test_find_existing_checkpoint_prefers_default(self, temp_dir):
        """Test that default checkpoint is preferred over named."""
        default_path = temp_dir / ".checkpoint.json"
        named_path = temp_dir / ".checkpoint_import123.json"

        default_path.write_text("{}")
        named_path.write_text("{}")

        # Should return default
        found = find_existing_checkpoint(temp_dir)
        assert found == default_path


class TestEntityProgress:
    """Tests for EntityProgress dataclass."""

    def test_default_values(self):
        """Test default values for EntityProgress."""
        progress = EntityProgress()

        assert progress.total == 0
        assert progress.processed == 0
        assert progress.skipped == 0
        assert progress.errors == 0
        assert progress.last_source_id is None
        assert progress.last_line_number == 0
        assert progress.completed is False

    def test_custom_values(self):
        """Test creating EntityProgress with custom values."""
        progress = EntityProgress(
            total=1000,
            processed=500,
            skipped=10,
            errors=5,
            last_source_id=500,
            last_line_number=515,
            completed=False,
        )

        assert progress.total == 1000
        assert progress.processed == 500
        assert progress.skipped == 10
        assert progress.errors == 5
        assert progress.last_source_id == 500
        assert progress.last_line_number == 515
