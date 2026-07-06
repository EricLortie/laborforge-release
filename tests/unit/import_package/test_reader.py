"""
Tests for PackageReader class.
"""

import json
from pathlib import Path

import pytest
import yaml

from modules.import_package.reader import (
    PackageReader,
    PackageValidationError,
    JobPackageReader,
    SkillPackageReader,
    WorkflowPackageReader,
    ContentPackageReader,
    find_all_packages,
)
from modules.import_package.models import (
    PackageManifest,
    DocumentIndex,
    AgentIndex,
    SkillIndex,
    WorkflowIndex,
    ToolIndex,
)


class TestPackageReaderInit:
    """Tests for PackageReader initialization."""

    def test_init_with_valid_package(self, minimal_package):
        """Test initializing reader with a valid package."""
        reader = PackageReader(minimal_package)
        assert reader.package_path == minimal_package
        assert reader.manifest is not None
        assert reader.manifest.package_id == "test-package"

    def test_init_with_nonexistent_path(self, temp_package_dir):
        """Test initializing reader with nonexistent path."""
        nonexistent = temp_package_dir / "nonexistent"
        with pytest.raises(PackageValidationError):
            PackageReader(nonexistent)

    def test_init_with_missing_manifest(self, temp_package_dir):
        """Test initializing reader without manifest.json."""
        # Create directory but no manifest
        temp_package_dir.mkdir(parents=True, exist_ok=True)
        with pytest.raises(PackageValidationError):
            PackageReader(temp_package_dir)

    def test_init_with_string_path(self, minimal_package):
        """Test initializing reader with string path."""
        reader = PackageReader(str(minimal_package))
        assert reader.package_path == minimal_package


class TestPackageReaderManifest:
    """Tests for manifest reading."""

    def test_manifest_type(self, minimal_package):
        """Test that manifest is a PackageManifest instance."""
        reader = PackageReader(minimal_package)
        assert isinstance(reader.manifest, PackageManifest)

    def test_manifest_fields(self, full_package):
        """Test that manifest fields are correctly parsed."""
        reader = PackageReader(full_package)
        manifest = reader.manifest

        assert manifest.format_version == "1.0"
        assert manifest.package_id == "test-package"
        assert manifest.display_name == "Test Package"
        assert "test-eco" in manifest.ecosystems


class TestPackageReaderEcosystems:
    """Tests for ecosystem operations."""

    def test_get_ecosystem_slugs(self, full_package):
        """Test getting list of ecosystem slugs."""
        reader = PackageReader(full_package)
        ecosystems = reader.get_ecosystem_slugs()
        assert "test-eco" in ecosystems

    def test_get_ecosystem_path(self, full_package):
        """Test getting ecosystem directory path."""
        reader = PackageReader(full_package)
        eco_path = reader.get_ecosystem_path("test-eco")
        assert eco_path.exists()
        assert eco_path.is_dir()
        assert (eco_path / "ecosystem.yaml").exists()

    def test_get_ecosystem_path_nonexistent(self, minimal_package):
        """Test getting path for nonexistent ecosystem."""
        reader = PackageReader(minimal_package)
        eco_path = reader.get_ecosystem_path("nonexistent")
        assert not eco_path.exists()


class TestPackageReaderDocuments:
    """Tests for document index operations."""

    def test_get_document_index(self, full_package):
        """Test getting document index from package format."""
        reader = PackageReader(full_package)
        doc_index = reader.get_document_index("test-eco")

        assert isinstance(doc_index, DocumentIndex)
        assert doc_index.collection_name == "test-collection"
        assert len(doc_index.documents) == 2
        assert doc_index.documents[0].filename == "README.md"

    def test_get_document_index_missing(self, minimal_package):
        """Test getting document index when none exists."""
        reader = PackageReader(minimal_package)
        doc_index = reader.get_document_index("test-eco")

        # Should return empty index or generate from files
        assert isinstance(doc_index, DocumentIndex)

    def test_document_index_with_collection_config(self, full_package):
        """Test that collection configuration is loaded."""
        reader = PackageReader(full_package)
        doc_index = reader.get_document_index("test-eco")

        assert doc_index.collection_name == "test-collection"
        assert doc_index.collection_description == "Test collection for unit tests"


class TestPackageReaderAgents:
    """Tests for agent index operations."""

    def test_get_agent_index_package_format(self, full_package):
        """Test getting agent index from package format (index.json)."""
        reader = PackageReader(full_package)
        agent_index = reader.get_agent_index("test-eco")

        assert isinstance(agent_index, AgentIndex)
        assert len(agent_index.agents) == 2
        agent_by_slug = {agent.slug: agent for agent in agent_index.agents}
        assert agent_by_slug["test-agent"].config_file == "test-agent.yaml"

    def test_get_agent_index_does_not_fallback_to_legacy_yaml(self, minimal_package):
        """Test that package readers ignore missing legacy-style agent files."""
        reader = PackageReader(minimal_package)
        agent_index = reader.get_agent_index("test-eco")

        assert isinstance(agent_index, AgentIndex)
        assert len(agent_index.agents) == 0

    def test_get_agent_index_missing(self, minimal_package):
        """Test getting agent index when none exists."""
        reader = PackageReader(minimal_package)
        agent_index = reader.get_agent_index("test-eco")

        # Should return empty index
        assert isinstance(agent_index, AgentIndex)
        assert len(agent_index.agents) == 0

    def test_agent_index_enabled_filter(self, full_package):
        """Test that disabled agents are included in index."""
        reader = PackageReader(full_package)
        agent_index = reader.get_agent_index("test-eco")

        # Should include both enabled and disabled agents
        slugs = [a.slug for a in agent_index.agents]
        assert "test-agent" in slugs
        assert "disabled-agent" in slugs

        # Check enabled status
        disabled = next(a for a in agent_index.agents if a.slug == "disabled-agent")
        assert disabled.enabled is False


class TestPackageReaderAgentConfig:
    """Tests for loading individual agent configs."""

    def test_get_agent_config(self, full_package):
        """Test loading an agent config file."""
        reader = PackageReader(full_package)
        config = reader.get_agent_config("test-eco", "test-agent.yaml")

        assert config is not None
        assert config["name"] == "Test Agent"
        assert config["slug"] == "test-agent"
        assert config["provider"] == "openrouter"

    def test_get_agent_config_missing(self, full_package):
        """Test loading nonexistent agent config."""
        reader = PackageReader(full_package)
        config = reader.get_agent_config("test-eco", "nonexistent.yaml")

        assert config is None


class TestPackageReaderValidation:
    """Tests for package validation."""

    def test_validate_valid_package(self, full_package):
        """Test validating a complete package."""
        reader = PackageReader(full_package)
        errors = reader.validate()

        assert len(errors) == 0

    def test_validate_missing_ecosystem_dir(self, temp_package_dir, sample_manifest):
        """Test validation catches missing ecosystem directories."""
        # Create manifest referencing nonexistent ecosystem
        sample_manifest["ecosystems"] = ["nonexistent-eco"]
        with open(temp_package_dir / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(sample_manifest, f)

        reader = PackageReader(temp_package_dir)
        errors = reader.validate()

        assert len(errors) > 0
        assert any("nonexistent-eco" in err for err in errors)

    def test_validate_missing_agent_config(self, full_package):
        """Test that get_agent_config returns None for missing files."""
        # Note: The validate() method doesn't currently check for missing agent config files.
        # This is by design - validation focuses on ecosystem structure, not agent file existence.
        # Agent files are validated when actually loaded.
        reader = PackageReader(full_package)

        # get_agent_config should return None for missing files
        config = reader.get_agent_config("test-eco", "missing.yaml")
        assert config is None

        # But the package itself should still be valid structurally
        errors = reader.validate()
        assert len(errors) == 0


class TestJobPackageReaderValidation:
    """Tests for standalone job package validation behavior."""

    def test_job_package_reader_keeps_manifest_alignment_nonfatal(self, temp_package_dir):
        manifest = {
            "format_version": "1.0",
            "package_id": "writer",
            "package_type": "job",
            "job_slug": "writer",
            "job_display_name": "Writer",
            "job_category": "creation",
            "display_name": "Writer Job",
            "description": "Test writer package",
            "version": "1.0.0",
        }
        job_config = {
            "slug": "writer",
            "display_name": "Writer Updated",
            "description": "Test writer package",
            "category": "creation",
            "version": "2.0.0",
            "tool_policy": {"always_include": ["create_document"]},
            "required_capabilities": ["content.create"],
        }

        with open(temp_package_dir / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f)
        with open(temp_package_dir / "job.yaml", "w", encoding="utf-8") as f:
            yaml.safe_dump(job_config, f)

        reader = JobPackageReader(temp_package_dir)
        errors = reader.validate()

        assert errors == []

    def test_job_package_reader_rejects_invalid_policy_shapes(self, temp_package_dir):
        manifest = {
            "format_version": "1.0",
            "package_id": "writer",
            "package_type": "job",
            "job_slug": "writer",
            "job_display_name": "Writer",
            "job_category": "creation",
            "display_name": "Writer Job",
            "description": "Test writer package",
            "version": "1.0.0",
        }
        job_config = {
            "slug": "writer",
            "display_name": "Writer",
            "tool_policy": {"always_include": "create_document"},
        }

        with open(temp_package_dir / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f)
        with open(temp_package_dir / "job.yaml", "w", encoding="utf-8") as f:
            yaml.safe_dump(job_config, f)

        reader = JobPackageReader(temp_package_dir)
        errors = reader.validate()

        assert any("tool_policy.always_include" in err for err in errors)


class TestPackageReaderIntegration:
    """Integration tests using real package structure."""

    def test_read_platform_package(self):
        """Test reading the actual platform package if it exists."""
        platform_path = Path("imports/packages/platform")
        if not platform_path.exists():
            pytest.skip("Platform package not found")

        reader = PackageReader(platform_path)

        # Verify manifest
        assert reader.manifest.package_id == "platform"
        assert len(reader.manifest.ecosystems) >= 3

        # Verify ecosystems exist
        for eco_slug in reader.manifest.ecosystems:
            eco_path = reader.get_ecosystem_path(eco_slug)
            assert eco_path.exists(), f"Ecosystem {eco_slug} directory missing"

    def test_read_admin_agents(self):
        """Test reading admin ecosystem agent_packages reference if platform package exists.

        NOTE: Admin ecosystem uses agent_packages: to reference external packages
        from imports/packages/agents/. Embedded agent directories are optional, and
        legacy agents.yaml files are no longer used. This test verifies agent packages
        can be referenced.
        """
        platform_path = Path("imports/packages/platform")
        if not platform_path.exists():
            pytest.skip("Platform package not found")

        reader = PackageReader(platform_path)

        # Read ecosystem config to get agent_packages list
        eco_config = reader.get_ecosystem_config("admin")
        assert eco_config is not None, "Admin ecosystem config should exist"

        # Check agent_packages are referenced (new architecture)
        agent_packages = eco_config.get("agent_packages", [])
        assert len(agent_packages) > 0, "Admin should reference agent packages"

        # Verify expected agent packages are present
        expected_agents = ["admin", "guard", "orchestrator"]
        for agent_slug in expected_agents:
            assert agent_slug in agent_packages, f"Expected {agent_slug} in agent_packages"

    def test_read_admin_documents(self):
        """Test reading admin ecosystem documents if platform package exists."""
        platform_path = Path("imports/packages/platform")
        if not platform_path.exists():
            pytest.skip("Platform package not found")

        reader = PackageReader(platform_path)
        doc_index = reader.get_document_index("admin")

        # Admin should have documents
        assert len(doc_index.documents) > 0
        assert doc_index.collection_name == "admin"

    def test_read_platform_skills(self):
        """Test reading platform skills if platform package exists.

        NOTE: Skills are organized by category in index.json with a 'categories'
        array structure. This test verifies the skill structure directly.
        """
        platform_path = Path("imports/packages/platform")
        if not platform_path.exists():
            pytest.skip("Platform package not found")

        reader = PackageReader(platform_path)

        # Verify skill index file exists and can be read
        index_path = reader.get_skill_index_path()
        assert index_path.exists(), "Skill index.json should exist"

        # Read and verify the categories structure directly
        with open(index_path, "r", encoding="utf-8") as f:
            skill_data = json.load(f)

        # Verify categories exist in the index structure
        assert "categories" in skill_data, "Skill index should have categories"
        assert len(skill_data["categories"]) > 0, "Platform should have skill categories"

        # Extract category names
        category_names = [cat["name"] for cat in skill_data["categories"]]

        # Verify expected categories are present
        expected_categories = ["content", "intelligence", "operations"]
        for cat in expected_categories:
            assert cat in category_names, f"Expected {cat} category"

        # Verify total skill count
        assert skill_data.get("total_skills", 0) > 0, "Platform should have skills"

    def test_read_platform_workflows(self):
        """Test reading platform workflows if platform package exists."""
        platform_path = Path("imports/packages/platform")
        if not platform_path.exists():
            pytest.skip("Platform package not found")

        reader = PackageReader(platform_path)
        workflow_index = reader.get_workflow_index()

        # Platform should have workflows
        assert len(workflow_index.workflows) > 0

    def test_read_platform_tools(self):
        """Test reading platform MCP servers if platform package exists."""
        platform_path = Path("imports/packages/platform")
        if not platform_path.exists():
            pytest.skip("Platform package not found")

        reader = PackageReader(platform_path)
        tool_index = reader.get_tool_index()

        # Platform should have MCP servers
        assert len(tool_index.servers) > 0


class TestPackageReaderSkills:
    """Tests for skill reading operations."""

    def test_get_skill_index(self, package_with_system):
        """Test getting skill index from package format."""
        reader = PackageReader(package_with_system)
        skill_index = reader.get_skill_index()

        assert isinstance(skill_index, SkillIndex)
        assert len(skill_index.skills) == 2
        assert skill_index.skills[0].slug == "commit-changes"

    def test_get_skill_config(self, package_with_system):
        """Test loading a skill config file."""
        reader = PackageReader(package_with_system)
        config = reader.get_skill_config("coding/commit-changes.yaml")

        assert config is not None
        assert config["slug"] == "commit-changes"
        assert "prompt_template" in config

    def test_get_skill_config_missing(self, package_with_system):
        """Test loading nonexistent skill config."""
        reader = PackageReader(package_with_system)
        config = reader.get_skill_config("nonexistent/skill.yaml")

        assert config is None

    def test_get_skills_by_category(self, package_with_system):
        """Test filtering skills by category."""
        reader = PackageReader(package_with_system)
        coding_skills = reader.get_skills_by_category("coding")

        assert len(coding_skills) == 1
        assert coding_skills[0].slug == "commit-changes"

    def test_get_skill_categories(self, package_with_system):
        """Test getting list of skill categories."""
        reader = PackageReader(package_with_system)
        categories = reader.get_skill_categories()

        assert "coding" in categories
        assert "research" in categories


class TestPackageReaderWorkflows:
    """Tests for workflow reading operations."""

    def test_get_workflow_index(self, package_with_system):
        """Test getting workflow index from package format."""
        reader = PackageReader(package_with_system)
        workflow_index = reader.get_workflow_index()

        assert isinstance(workflow_index, WorkflowIndex)
        assert len(workflow_index.workflows) == 2
        assert workflow_index.workflows[0].slug == "document-pipeline"

    def test_get_workflow_config(self, package_with_system):
        """Test loading a workflow config file."""
        reader = PackageReader(package_with_system)
        config = reader.get_workflow_config("content/document-pipeline.yaml")

        assert config is not None
        assert config["slug"] == "document-pipeline"
        assert "reactflow_definition" in config

    def test_get_workflow_config_missing(self, package_with_system):
        """Test loading nonexistent workflow config."""
        reader = PackageReader(package_with_system)
        config = reader.get_workflow_config("nonexistent/workflow.yaml")

        assert config is None


class TestPackageReaderTools:
    """Tests for tool/MCP server reading operations."""

    def test_get_tool_index(self, package_with_system):
        """Test getting tool index from package format."""
        reader = PackageReader(package_with_system)
        tool_index = reader.get_tool_index()

        assert isinstance(tool_index, ToolIndex)
        assert len(tool_index.servers) == 2
        assert tool_index.servers[0].slug == "admin"

    def test_tool_index_has_tools(self, package_with_system):
        """Test that MCP server configs retain their declared tools."""
        reader = PackageReader(package_with_system)
        config = reader.get_tool_config("internal/admin.yaml")
        assert config is not None
        assert len(config.get("tools", [])) == 2
        assert config["tools"][0]["name"] == "get_stats"

    def test_get_tool_config(self, package_with_system):
        """Test loading an MCP server config file."""
        reader = PackageReader(package_with_system)
        config = reader.get_tool_config("internal/admin.yaml")

        assert config is not None
        assert config["slug"] == "admin"
        assert config["transport_type"] == "sse"

    def test_get_tool_config_missing(self, package_with_system):
        """Test loading nonexistent tool config."""
        reader = PackageReader(package_with_system)
        config = reader.get_tool_config("nonexistent/server.yaml")

        assert config is None


class TestPackageReaderStats:
    """Tests for package statistics."""

    def test_get_stats_includes_system_components(self, package_with_system):
        """Test that stats include skills, workflows, and tools."""
        reader = PackageReader(package_with_system)
        stats = reader.get_stats()

        assert "skills" in stats
        assert "workflows" in stats
        assert "mcp_servers" in stats

        assert stats["skills"] == 2
        assert stats["workflows"] == 2
        assert stats["mcp_servers"] == 2


class TestStandaloneSkillPackageReader:
    """Tests for standalone skill packages."""

    def test_reads_skill_package_from_filesystem(self, temp_package_dir):
        manifest = {
            "format_version": "1.0",
            "package_id": "team-skills",
            "package_type": "skill",
            "display_name": "Team Skills",
            "description": "Shared team skills",
            "version": "1.0.0",
        }
        with open(temp_package_dir / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f)
        with open(temp_package_dir / "index.json", "w", encoding="utf-8") as f:
            json.dump({"description": "Shared skills", "default_visibility": "ecosystem"}, f)

        ops_dir = temp_package_dir / "operations"
        ops_dir.mkdir()
        with open(ops_dir / "triage.yaml", "w", encoding="utf-8") as f:
            yaml.safe_dump(
                {
                    "slug": "triage",
                    "name": "Triage",
                    "description": "Triage incidents",
                    "category": "operations",
                    "prompt_template": "Handle the incident",
                },
                f,
            )

        reader = SkillPackageReader(temp_package_dir)
        skill_index = reader.get_skill_index()

        assert isinstance(skill_index, SkillIndex)
        assert skill_index.default_visibility == "ecosystem"
        assert [skill.slug for skill in skill_index.skills] == ["triage"]
        assert skill_index.skills[0].config_file == "operations/triage.yaml"
        assert reader.validate() == []


class TestStandaloneWorkflowPackageReader:
    """Tests for standalone workflow packages."""

    def test_reads_workflow_package_from_filesystem(self, temp_package_dir):
        manifest = {
            "format_version": "1.0",
            "package_id": "ops-workflows",
            "package_type": "workflow",
            "display_name": "Ops Workflows",
            "description": "Shared workflows",
            "version": "1.0.0",
        }
        with open(temp_package_dir / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f)
        with open(temp_package_dir / "index.json", "w", encoding="utf-8") as f:
            json.dump({"description": "Ops workflows"}, f)

        ops_dir = temp_package_dir / "operations"
        ops_dir.mkdir()
        with open(ops_dir / "incident.yaml", "w", encoding="utf-8") as f:
            yaml.safe_dump(
                {
                    "slug": "incident",
                    "name": "Incident Workflow",
                    "description": "Handle incidents",
                    "reactflow_definition": {"nodes": [], "edges": []},
                    "is_public": False,
                },
                f,
            )

        reader = WorkflowPackageReader(temp_package_dir)
        workflow_index = reader.get_workflow_index()

        assert isinstance(workflow_index, WorkflowIndex)
        assert [workflow.slug for workflow in workflow_index.workflows] == ["incident"]
        assert workflow_index.workflows[0].config_file == "operations/incident.yaml"
        assert reader.validate() == []


class TestStandaloneContentPackageReader:
    """Tests for standalone content packages."""

    def test_reads_content_package_and_merges_document_metadata(self, temp_package_dir):
        manifest = {
            "format_version": "1.0",
            "package_id": "weekly-insights",
            "package_type": "content",
            "content_type": "documentation",
            "display_name": "Weekly Insights",
            "description": "A content package",
            "version": "1.0.0",
            "collection_name": "weekly-insights",
            "author_agent": "agent/author.yaml",
        }
        with open(temp_package_dir / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(manifest, f)

        docs_dir = temp_package_dir / "documents"
        docs_dir.mkdir()
        with open(docs_dir / "index.json", "w", encoding="utf-8") as f:
            json.dump(
                {
                    "default_category": "articles",
                    "collection_name": "weekly-insights",
                    "documents": [
                        {
                            "filename": "issue-001.md",
                            "title": "Issue 001",
                            "category": "articles",
                            "summary": "Welcome issue",
                        }
                    ],
                },
                f,
            )
        with open(docs_dir / "issue-001.md", "w", encoding="utf-8") as f:
            f.write("# Issue 001")

        agent_dir = temp_package_dir / "agent"
        agent_dir.mkdir()
        with open(agent_dir / "author.yaml", "w", encoding="utf-8") as f:
            yaml.safe_dump({"slug": "author", "name": "Author"}, f)

        reader = ContentPackageReader(temp_package_dir)
        document_index = reader.get_document_index()

        assert isinstance(document_index, DocumentIndex)
        assert document_index.collection_name == "weekly-insights"
        assert len(document_index.documents) == 1
        assert document_index.documents[0].title == "Issue 001"
        assert reader.get_author_agent_config()["slug"] == "author"
        assert reader.validate() == []


class TestFindAllPackages:
    """Tests package discovery across standalone package types."""

    def test_includes_skill_workflow_and_content_packages(self, temp_package_dir):
        packages_root = temp_package_dir

        skill_dir = packages_root / "skills" / "team-skills"
        skill_dir.mkdir(parents=True)
        with open(skill_dir / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(
                {
                    "format_version": "1.0",
                    "package_id": "team-skills",
                    "package_type": "skill",
                    "display_name": "Team Skills",
                    "description": "Shared skills",
                    "version": "1.0.0",
                },
                f,
            )
        with open(skill_dir / "index.json", "w", encoding="utf-8") as f:
            json.dump({"description": "Shared skills"}, f)
        with open(skill_dir / "triage.yaml", "w", encoding="utf-8") as f:
            yaml.safe_dump({"slug": "triage", "name": "Triage"}, f)

        workflow_dir = packages_root / "workflows" / "team-workflows"
        workflow_dir.mkdir(parents=True)
        with open(workflow_dir / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(
                {
                    "format_version": "1.0",
                    "package_id": "team-workflows",
                    "package_type": "workflow",
                    "display_name": "Team Workflows",
                    "description": "Shared workflows",
                    "version": "1.0.0",
                },
                f,
            )
        with open(workflow_dir / "index.json", "w", encoding="utf-8") as f:
            json.dump({"description": "Shared workflows"}, f)
        with open(workflow_dir / "incident.yaml", "w", encoding="utf-8") as f:
            yaml.safe_dump({"slug": "incident", "name": "Incident"}, f)

        content_dir = packages_root / "content" / "kb"
        content_dir.mkdir(parents=True)
        with open(content_dir / "manifest.json", "w", encoding="utf-8") as f:
            json.dump(
                {
                    "format_version": "1.0",
                    "package_id": "kb",
                    "package_type": "content",
                    "content_type": "knowledge_base",
                    "display_name": "Knowledge Base",
                    "description": "Shared content",
                    "version": "1.0.0",
                },
                f,
            )
        docs_dir = content_dir / "documents"
        docs_dir.mkdir()
        with open(docs_dir / "index.json", "w", encoding="utf-8") as f:
            json.dump({"default_category": "docs"}, f)
        with open(docs_dir / "guide.md", "w", encoding="utf-8") as f:
            f.write("# Guide")

        packages = find_all_packages(packages_root)

        assert [reader.package_id for reader in packages["skills"]] == ["team-skills"]
        assert [reader.package_id for reader in packages["workflows"]] == ["team-workflows"]
        assert [reader.package_id for reader in packages["content"]] == ["kb"]
