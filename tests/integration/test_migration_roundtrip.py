"""
Integration tests for ecosystem migration round-trip.

Tests full export/import cycles with a real database.
These tests require the database to be available and seeded.
"""

import os
import shutil
import tempfile
from pathlib import Path

import pytest

# Skip if not in integration test mode
pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def db_session():
    """Get a database session for integration tests."""
    from modules.database import SessionLocal

    db = SessionLocal()
    yield db
    db.close()


@pytest.fixture
def temp_export_dir():
    """Create a temporary directory for exports."""
    tmpdir = tempfile.mkdtemp(prefix="lf_test_export_")
    yield Path(tmpdir)
    # Cleanup
    if os.path.exists(tmpdir):
        shutil.rmtree(tmpdir)


@pytest.fixture
def test_ecosystem(db_session):
    """Get or create a test ecosystem."""
    from modules.models import Ecosystem

    # Try to find existing test ecosystem
    ecosystem = db_session.query(Ecosystem).filter(
        Ecosystem.slug == "migration-test"
    ).first()

    if not ecosystem:
        ecosystem = Ecosystem(
            name="Migration Test Ecosystem",
            slug="migration-test",
            description="Ecosystem for testing migration",
            is_active=True,
        )
        db_session.add(ecosystem)
        db_session.commit()
        db_session.refresh(ecosystem)

    yield ecosystem

    # Cleanup is optional - test ecosystem can be reused


class TestExportBasics:
    """Basic export functionality tests."""

    def test_yaml_export_creates_files(self, db_session, temp_export_dir, test_ecosystem):
        """Test that YAML export creates expected files."""
        from modules.export.yaml_ecosystem_export import (
            YAMLEcosystemExporter,
            YAMLExportOptions,
            YAMLExportProfile,
        )

        exporter = YAMLEcosystemExporter(
            db_session,
            test_ecosystem.id,
            str(temp_export_dir),
            YAMLExportProfile.SEED_ONLY,
            YAMLExportOptions(),
        )

        result = exporter.export()

        assert result.success
        export_path = Path(result.export_path)

        # Check seed directory exists
        seed_dir = export_path / "seed"
        assert seed_dir.exists()

        # Check ecosystem.yaml exists
        assert (seed_dir / "ecosystem.yaml").exists()

    def test_yaml_export_ecosystem_content(self, db_session, temp_export_dir, test_ecosystem):
        """Test that exported ecosystem.yaml has correct content."""
        import yaml
        from modules.export.yaml_ecosystem_export import (
            YAMLEcosystemExporter,
            YAMLExportOptions,
            YAMLExportProfile,
        )

        exporter = YAMLEcosystemExporter(
            db_session,
            test_ecosystem.id,
            str(temp_export_dir),
            YAMLExportProfile.SEED_ONLY,
            YAMLExportOptions(),
        )

        result = exporter.export()
        export_path = Path(result.export_path)

        with open(export_path / "seed" / "ecosystem.yaml") as f:
            eco_data = yaml.safe_load(f)

        assert eco_data["slug"] == test_ecosystem.slug
        assert eco_data["name"] == test_ecosystem.name


class TestImportBasics:
    """Basic import functionality tests."""

    def test_import_creates_ecosystem(self, db_session, temp_export_dir, test_ecosystem):
        """Test importing creates a new ecosystem."""
        from modules.export.yaml_ecosystem_export import (
            YAMLEcosystemExporter,
            YAMLExportOptions,
            YAMLExportProfile,
        )
        from modules.migration.migrator import EcosystemMigrator, MigrationOptions
        from modules.models import Ecosystem

        # First export
        exporter = YAMLEcosystemExporter(
            db_session,
            test_ecosystem.id,
            str(temp_export_dir),
            YAMLExportProfile.SEED_ONLY,
            YAMLExportOptions(),
        )
        export_result = exporter.export()

        # Create archive
        from modules.migration.archive_manager import ArchiveManager
        archive_manager = ArchiveManager()
        archive_path = archive_manager.create_archive(
            export_result.export_path,
            str(temp_export_dir),
            "test_export",
        )

        # Import with create_new mode to avoid conflicts
        migrator = EcosystemMigrator(db_session)
        import_result = migrator.import_ecosystem(
            archive_path=archive_path,
            target_slug="migration-test-imported",
            options=MigrationOptions(
                conflict_mode="create_new",
                include_runtime=False,
                include_documents=False,
            ),
        )

        assert import_result.success

        # Verify ecosystem was created
        imported = db_session.query(Ecosystem).filter(
            Ecosystem.slug.like("migration-test-imported%")
        ).first()

        assert imported is not None

        # Cleanup
        if imported and imported.id != test_ecosystem.id:
            db_session.delete(imported)
            db_session.commit()


class TestConflictModeIntegration:
    """Integration tests for conflict modes."""

    def test_skip_mode_preserves_existing(self, db_session, temp_export_dir, test_ecosystem):
        """Test that skip mode uses existing entities without modification."""
        from modules.export.yaml_ecosystem_export import (
            YAMLEcosystemExporter,
            YAMLExportOptions,
            YAMLExportProfile,
        )
        from modules.migration.migrator import EcosystemMigrator, MigrationOptions
        from modules.models import Ecosystem

        # Store original values
        original_name = test_ecosystem.name
        original_description = test_ecosystem.description

        # Export
        exporter = YAMLEcosystemExporter(
            db_session,
            test_ecosystem.id,
            str(temp_export_dir),
            YAMLExportProfile.SEED_ONLY,
            YAMLExportOptions(),
        )
        export_result = exporter.export()

        # Create archive
        from modules.migration.archive_manager import ArchiveManager
        archive_manager = ArchiveManager()
        archive_path = archive_manager.create_archive(
            export_result.export_path,
            str(temp_export_dir),
            "test_export",
        )

        # Import with skip mode (same slug)
        migrator = EcosystemMigrator(db_session)
        import_result = migrator.import_ecosystem(
            archive_path=archive_path,
            target_slug=test_ecosystem.slug,  # Same slug - should skip
            options=MigrationOptions(
                conflict_mode="skip",
                include_runtime=False,
                include_documents=False,
            ),
        )

        assert import_result.success

        # Refresh and verify unchanged
        db_session.refresh(test_ecosystem)
        assert test_ecosystem.name == original_name
        assert test_ecosystem.description == original_description


class TestArchiveIntegration:
    """Integration tests for archive creation and extraction."""

    def test_archive_roundtrip(self, temp_export_dir):
        """Test creating and extracting an archive."""
        from modules.migration.archive_manager import ArchiveManager

        # Create test content
        source_dir = temp_export_dir / "source"
        source_dir.mkdir()
        (source_dir / "seed").mkdir()
        (source_dir / "seed" / "ecosystem.yaml").write_text("slug: test")

        archive_manager = ArchiveManager()

        # Create archive
        archive_path = archive_manager.create_archive(
            str(source_dir),
            str(temp_export_dir),
            "test_archive",
        )

        assert Path(archive_path).exists()
        assert archive_path.endswith(".tar.gz")

        # Extract archive
        extract_dir = temp_export_dir / "extracted"
        extract_dir.mkdir()
        extracted_path = archive_manager.extract_archive(archive_path, str(extract_dir))

        # Verify content
        assert (Path(extracted_path) / "seed" / "ecosystem.yaml").exists()

    def test_archive_info(self, temp_export_dir):
        """Test getting archive info."""
        from modules.migration.archive_manager import ArchiveManager

        # Create test content
        source_dir = temp_export_dir / "source"
        source_dir.mkdir()
        (source_dir / "test.txt").write_text("Hello, World!")

        archive_manager = ArchiveManager()
        archive_path = archive_manager.create_archive(
            str(source_dir),
            str(temp_export_dir),
            "test_archive",
        )

        info = archive_manager.get_archive_info(archive_path)

        assert info.file_count >= 1
        assert info.size_bytes > 0
        assert info.checksum is not None


class TestValidationIntegration:
    """Integration tests for validation."""

    def test_validate_export_directory(self, db_session, temp_export_dir, test_ecosystem):
        """Test validating an export directory."""
        from modules.export.yaml_ecosystem_export import (
            YAMLEcosystemExporter,
            YAMLExportOptions,
            YAMLExportProfile,
        )
        from modules.migration.validator import MigrationValidator

        # Export
        exporter = YAMLEcosystemExporter(
            db_session,
            test_ecosystem.id,
            str(temp_export_dir),
            YAMLExportProfile.SEED_ONLY,
            YAMLExportOptions(),
        )
        export_result = exporter.export()

        # Validate
        validator = MigrationValidator(db_session)
        validation = validator.validate_export(export_result.export_path)

        assert validation.is_valid
        assert validation.manifest is not None

    def test_validate_archive(self, db_session, temp_export_dir, test_ecosystem):
        """Test validating an archive."""
        from modules.export.yaml_ecosystem_export import (
            YAMLEcosystemExporter,
            YAMLExportOptions,
            YAMLExportProfile,
        )
        from modules.migration.archive_manager import ArchiveManager
        from modules.migration.validator import MigrationValidator

        # Export and archive
        exporter = YAMLEcosystemExporter(
            db_session,
            test_ecosystem.id,
            str(temp_export_dir),
            YAMLExportProfile.SEED_ONLY,
            YAMLExportOptions(),
        )
        export_result = exporter.export()

        archive_manager = ArchiveManager()
        archive_path = archive_manager.create_archive(
            export_result.export_path,
            str(temp_export_dir),
            "test_archive",
        )

        # Validate
        validator = MigrationValidator(db_session)
        validation = validator.validate_archive(archive_path)

        assert validation.is_valid


class TestRuntimeDataRoundtrip:
    """Integration tests for runtime data (conversations, memories)."""

    @pytest.fixture
    def ecosystem_with_data(self, db_session, test_ecosystem):
        """Create an ecosystem with some runtime data."""
        from modules.models import Agent, Conversation, Message

        # Create test agent
        agent = db_session.query(Agent).filter(
            Agent.ecosystem_id == test_ecosystem.id,
            Agent.slug == "test-migration-agent",
        ).first()

        if not agent:
            agent = Agent(
                ecosystem_id=test_ecosystem.id,
                name="Test Migration Agent",
                slug="test-migration-agent",
                enabled=True,
            )
            db_session.add(agent)
            db_session.commit()
            db_session.refresh(agent)

        # Create test conversation
        conv = Conversation(
            ecosystem_id=test_ecosystem.id,
            agent_id=agent.id,
            title="Test Migration Conversation",
            conversation_type="user-agent",
            status="active",
        )
        db_session.add(conv)
        db_session.commit()
        db_session.refresh(conv)

        # Create test messages
        for i in range(3):
            msg = Message(
                conversation_id=conv.id,
                role="user" if i % 2 == 0 else "assistant",
                content=f"Test message {i}",
            )
            db_session.add(msg)

        db_session.commit()

        yield test_ecosystem, agent, conv

        # Cleanup
        db_session.query(Message).filter(Message.conversation_id == conv.id).delete()
        db_session.query(Conversation).filter(Conversation.id == conv.id).delete()
        db_session.commit()

    def test_runtime_export_creates_jsonl(
        self, db_session, temp_export_dir, ecosystem_with_data
    ):
        """Test that runtime export creates JSONL files."""
        from modules.export.runtime_data_export import (
            RuntimeDataExporter,
            RuntimeExportOptions,
        )

        ecosystem, agent, conv = ecosystem_with_data

        runtime_dir = temp_export_dir / "runtime"
        runtime_dir.mkdir()

        exporter = RuntimeDataExporter(
            db_session,
            ecosystem.id,
            runtime_dir,
            RuntimeExportOptions(),
        )
        stats = exporter.export_all()

        assert stats.conversations >= 1
        assert stats.messages >= 3

        # Check files exist
        assert (runtime_dir / "conversations.jsonl").exists()
        assert (runtime_dir / "messages.jsonl").exists()
