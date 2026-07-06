"""
Tests for YAMLImporter package format support.
"""

import json
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import yaml

from modules.yaml_importer import YAMLImporter, detect_import_format


class TestDetectImportFormat:
    """Tests for format detection."""

    def test_detect_package_format(self, temp_package_dir, sample_manifest):
        """Test detecting package format when manifest exists."""
        # Create package structure
        packages_dir = temp_package_dir / "packages" / "platform"
        packages_dir.mkdir(parents=True)

        with open(packages_dir / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(sample_manifest, f)

        format_type, base_path = detect_import_format(temp_package_dir)

        assert format_type == "package"
        assert base_path == packages_dir

    def test_rejects_legacy_only_imports(self, temp_package_dir):
        """Package-only cutover should reject legacy-only imports roots."""
        eco_dir = temp_package_dir / "ecosystems" / "admin"
        eco_dir.mkdir(parents=True)

        with open(eco_dir / "ecosystem.yaml", "w", encoding="utf-8") as f:
            yaml.dump({"name": "Admin", "slug": "admin"}, f)

        with pytest.raises(ValueError, match="Package-only imports require"):
            detect_import_format(temp_package_dir)

    def test_rejects_empty_dir(self, temp_package_dir):
        """Package-only cutover should reject empty import roots."""
        with pytest.raises(ValueError, match="Package-only imports require"):
            detect_import_format(temp_package_dir)


class TestYAMLImporterPackageFormat:
    """Tests for YAMLImporter with package format."""

    def test_import_agents_from_package(self, full_package):
        """Test importing agents from package format (index.json)."""
        # YAMLImporter expects config_dir to contain ecosystems/
        # In package format, we point to the package root which has ecosystems/
        importer = YAMLImporter(full_package)

        # Import agents for test-eco
        agents_dir = full_package / "ecosystems" / "test-eco" / "agents"
        agents = importer._import_agents_from_package(agents_dir, "test-eco")  # pylint: disable=protected-access

        assert len(agents) == 2
        assert agents[0]["name"] == "Test Agent"
        assert agents[0]["ecosystem_name"] == "test-eco"

    def test_rejects_legacy_importer_roots(self, temp_package_dir):
        """YAMLImporter should fail fast on legacy-only roots."""
        eco_dir = temp_package_dir / "ecosystems" / "test-eco"
        eco_dir.mkdir(parents=True)
        with open(eco_dir / "ecosystem.yaml", "w", encoding="utf-8") as f:
            yaml.dump({"name": "Test", "slug": "test-eco"}, f)

        with pytest.raises(ValueError, match="Package-only imports require"):
            YAMLImporter(temp_package_dir)

    def test_import_all_with_package_format(self, full_package):
        """Test import_all works with package format."""
        importer = YAMLImporter(full_package)

        # Mock validator to always pass
        with patch.object(importer.validator, 'validate_ecosystem') as mock_eco:
            with patch.object(importer.validator, 'validate_agent') as mock_agent:
                mock_eco.return_value = Mock(is_valid=True, warnings=[])
                mock_agent.return_value = Mock(is_valid=True, warnings=[])

                result = importer.import_all()

        assert "ecosystems" in result
        assert "agents" in result
        assert len(result["agents"]) == 2  # 2 agents in test-eco

    def test_import_ignores_legacy_agent_file_when_package_agents_exist(self, temp_package_dir, sample_agent_config):
        """Package importer should ignore leftover legacy agent files."""
        eco_dir = temp_package_dir / "ecosystems" / "test-eco"
        agents_dir = eco_dir / "agents"
        agents_dir.mkdir(parents=True)

        # Create package format (index.json)
        package_agent = sample_agent_config.copy()
        package_agent["name"] = "Package Agent"
        package_agent["slug"] = "package-agent"

        index = {
            "agents": [{"slug": "package-agent", "config_file": "package-agent.yaml"}]
        }
        with open(agents_dir / "index.json", "w", encoding="utf-8") as f:
            json.dump(index, f)

        with open(agents_dir / "package-agent.yaml", "w", encoding="utf-8") as f:
            yaml.dump(package_agent, f)

        # Create legacy format (agents.yaml)
        legacy_agent = sample_agent_config.copy()
        legacy_agent["name"] = "Legacy Agent"
        legacy_agent["slug"] = "legacy-agent"

        with open(eco_dir / "agents.yaml", "w", encoding="utf-8") as f:
            yaml.dump([legacy_agent], f)

        # Create ecosystem.yaml for import_all to work
        with open(eco_dir / "ecosystem.yaml", "w", encoding="utf-8") as f:
            yaml.dump({"name": "Test", "slug": "test-eco"}, f)

        packages_dir = temp_package_dir / "packages" / "platform"
        packages_dir.mkdir(parents=True)
        with open(packages_dir / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(
                {
                    "format_version": "1.0",
                    "package_id": "platform",
                    "display_name": "Platform",
                    "description": "Test platform",
                    "version": "1.0.0",
                    "package_type": "platform",
                    "ecosystems": ["test-eco"],
                },
                f,
            )

        target_eco_dir = packages_dir / "ecosystems" / "test-eco"
        target_eco_dir.mkdir(parents=True)
        with open(target_eco_dir / "ecosystem.yaml", "w", encoding="utf-8") as f:
            yaml.dump({"name": "Test", "slug": "test-eco"}, f)

        target_agents_dir = target_eco_dir / "agents"
        target_agents_dir.mkdir()
        with open(target_agents_dir / "index.json", "w", encoding="utf-8") as f:
            json.dump(index, f)
        with open(target_agents_dir / "package-agent.yaml", "w", encoding="utf-8") as f:
            yaml.dump(package_agent, f)

        with open(target_eco_dir / "agents.yaml", "w", encoding="utf-8") as f:
            yaml.dump([legacy_agent], f)

        importer = YAMLImporter(temp_package_dir)

        with patch.object(importer.validator, 'validate_ecosystem') as mock_eco:
            with patch.object(importer.validator, 'validate_agent') as mock_agent:
                mock_eco.return_value = Mock(is_valid=True, warnings=[])
                mock_agent.return_value = Mock(is_valid=True, warnings=[])

                result = importer.import_all()

        agent_names = [a["name"] for a in result["agents"]]
        assert "Package Agent" in agent_names
        assert "Legacy Agent" not in agent_names


class TestYAMLImporterValidation:
    """Tests for agent validation during import."""

    def test_invalid_agent_skipped(self, full_package):
        """Test that invalid agents are skipped."""
        importer = YAMLImporter(full_package)

        with patch.object(importer.validator, 'validate_ecosystem') as mock_eco:
            with patch.object(importer.validator, 'validate_agent') as mock_agent:
                mock_eco.return_value = Mock(is_valid=True, warnings=[])
                # First agent valid, second invalid
                mock_agent.side_effect = [
                    Mock(is_valid=True, warnings=[]),
                    Mock(is_valid=False, errors=["Invalid agent"]),
                ]

                result = importer.import_all()

        # Only valid agent should be imported
        assert len(result["agents"]) == 1

    def test_agent_ecosystem_assignment(self, full_package):
        """Test that agents get correct ecosystem_name assigned."""
        importer = YAMLImporter(full_package)

        with patch.object(importer.validator, 'validate_ecosystem') as mock_eco:
            with patch.object(importer.validator, 'validate_agent') as mock_agent:
                mock_eco.return_value = Mock(is_valid=True, warnings=[])
                mock_agent.return_value = Mock(is_valid=True, warnings=[])

                result = importer.import_all()

        for agent in result["agents"]:
            assert agent.get("ecosystem_name") == "test-eco"

    def test_import_all_rejects_unknown_user_team_reference(self, temp_package_dir):
        """Cross-file seed validation should fail on unknown team references."""
        platform_dir = temp_package_dir / "packages" / "platform"
        eco_dir = platform_dir / "ecosystems" / "test-eco"
        eco_dir.mkdir(parents=True)

        with open(platform_dir / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(
                {
                    "format_version": "1.0",
                    "package_id": "platform",
                    "display_name": "Platform",
                    "description": "Test platform",
                    "version": "1.0.0",
                    "package_type": "platform",
                    "ecosystems": ["test-eco"],
                },
                f,
            )

        with open(eco_dir / "ecosystem.yaml", "w", encoding="utf-8") as f:
            yaml.dump(
                {
                    "name": "Test Ecosystem",
                    "slug": "test-eco",
                    "description": "A test ecosystem",
                    "system_prompt": "Test system prompt",
                    "ecosystem_prompt": "Test ecosystem prompt",
                    "is_active": True,
                    "primary_agent_name": "Test Agent",
                },
                f,
            )

        with open(eco_dir / "users.yaml", "w", encoding="utf-8") as f:
            yaml.dump(
                [
                    {
                        "email": "person@example.com",
                        "username": "person",
                        "role": "member",
                        "team_memberships": [{"team_slug": "missing-team", "role": "member"}],
                    }
                ],
                f,
            )

        importer = YAMLImporter(temp_package_dir)

        with pytest.raises(ValueError, match="missing-team"):
            importer.import_all()


class TestYAMLImporterIntegration:
    """Integration tests with real imports directory."""

    def test_import_real_packages(self):
        """Test importing from real packages directory."""
        imports_path = Path("imports")
        if not imports_path.exists():
            pytest.skip("imports directory not found")

        # Detect format
        format_type, base_path = detect_import_format(imports_path)

        if format_type != "package":
            pytest.skip("Package format not detected")

        # Try to create importer
        importer = YAMLImporter(base_path)
        assert importer is not None

    def test_platform_package_agents_load(self):
        """Test that platform package references external agent packages.

        NOTE: Admin ecosystem uses agent_packages: to reference external packages
        from imports/packages/agents/. The embedded agents structure (agents/)
        is no longer used.
        """
        platform_path = Path("imports/packages/platform")
        if not platform_path.exists():
            pytest.skip("Platform package not found")

        # Check admin ecosystem config references agent packages
        admin_eco_config = platform_path / "ecosystems" / "admin" / "ecosystem.yaml"
        assert admin_eco_config.exists(), "Admin ecosystem.yaml missing"

        with open(admin_eco_config, "r", encoding="utf-8") as f:
            eco_config = yaml.safe_load(f)

        # Verify agent_packages are referenced
        agent_packages = eco_config.get("agent_packages", [])
        assert len(agent_packages) > 0, "Admin should reference agent packages"

        # Verify external agent packages directory exists
        agent_packages_dir = Path("imports/packages/agents")
        if agent_packages_dir.exists():
            # Check that referenced packages exist
            for pkg_slug in agent_packages[:3]:  # Check first 3
                pkg_path = agent_packages_dir / pkg_slug
                if pkg_path.exists():
                    assert (pkg_path / "agent.yaml").exists() or (pkg_path / "manifest.json").exists(), \
                        f"Agent package {pkg_slug} missing config file"
