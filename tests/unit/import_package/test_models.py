"""
Tests for import package Pydantic models.
"""

import pytest
from datetime import date

from modules.import_package.models import (
    PackageManifest,
    DocumentEntry,
    DocumentIndex,
    AgentEntry,
    AgentIndex,
    JobEntry,
    JobIndex,
    EcosystemConfig,
    ContentPackageManifest,
    SkillEntry,
    SkillIndex,
    SkillPackageManifest,
    WorkflowEntry,
    WorkflowIndex,
    WorkflowPackageManifest,
    ToolEntry,
    MCPServerEntry,
    ToolIndex,
    ToolPackageManifest,
)


class TestPackageManifest:
    """Tests for PackageManifest model."""

    def test_minimal_manifest(self):
        """Test creating a manifest with only required fields."""
        manifest = PackageManifest(
            format_version="1.0",
            package_id="test",
            display_name="Test Package",
            description="A test package",
            version="1.0.0",
        )
        assert manifest.package_id == "test"
        assert manifest.package_type == "ecosystem"  # default
        assert manifest.requires == []
        assert manifest.ecosystems == []

    def test_full_manifest(self, sample_manifest):
        """Test creating a manifest with all fields."""
        manifest = PackageManifest(**sample_manifest)
        assert manifest.package_id == "test-package"
        assert manifest.package_type == "platform"
        assert manifest.author == "Test Author"
        assert "test-eco" in manifest.ecosystems
        assert manifest.components["agents"] == 2

    def test_manifest_date_parsing(self):
        """Test that date strings are parsed correctly."""
        manifest = PackageManifest(
            format_version="1.0",
            package_id="test",
            display_name="Test",
            description="Test",
            version="1.0.0",
            created_at="2025-01-15",
        )
        assert manifest.created_at == date(2025, 1, 15)

    def test_manifest_with_date_object(self):
        """Test that date objects are preserved."""
        manifest = PackageManifest(
            format_version="1.0",
            package_id="test",
            display_name="Test",
            description="Test",
            version="1.0.0",
            created_at=date(2025, 1, 15),
        )
        assert manifest.created_at == date(2025, 1, 15)


class TestDocumentEntry:
    """Tests for DocumentEntry model."""

    def test_minimal_entry(self):
        """Test creating an entry with only required fields."""
        entry = DocumentEntry(
            filename="test.md",
            title="Test Document",
        )
        assert entry.filename == "test.md"
        assert entry.title == "Test Document"
        assert entry.category is None
        assert entry.tags == []
        assert entry.rag_enabled is None

    def test_full_entry(self):
        """Test creating an entry with all fields."""
        entry = DocumentEntry(
            filename="guide.md",
            title="User Guide",
            subtitle="Getting started with the platform",
            category="guides",
            tags=["tutorial", "beginner"],
            agent_slug="helper-agent",
            post_date="2025-01-15",
            author="Test Author",
            summary="A guide for new users",
            word_count=1000,
            rag_enabled=True,
            featured=True,
            sort_order=1,
        )
        assert entry.category == "guides"
        assert "tutorial" in entry.tags
        assert entry.post_date == date(2025, 1, 15)
        assert entry.featured is True


class TestDocumentIndex:
    """Tests for DocumentIndex model."""

    def test_minimal_index(self):
        """Test creating an index with defaults."""
        index = DocumentIndex()
        assert index.default_category == "documentation"
        assert index.default_rag_enabled is True
        assert index.documents == []
        assert index.collection_name is None

    def test_full_index(self, sample_document_index):
        """Test creating an index with all fields."""
        index = DocumentIndex(**sample_document_index)
        assert index.default_category == "documentation"
        assert index.collection_name == "test-collection"
        assert index.collection_description == "Test collection for unit tests"
        assert len(index.documents) == 2
        assert index.documents[0].filename == "README.md"

    def test_index_with_collection_config(self):
        """Test collection configuration fields."""
        index = DocumentIndex(
            collection_name="custom-collection",
            collection_description="Custom collection",
            embedding_model="openai:text-embedding-3-small",
            chunk_size=1000,
            chunk_overlap=200,
        )
        assert index.collection_name == "custom-collection"
        assert index.embedding_model == "openai:text-embedding-3-small"
        assert index.chunk_size == 1000
        assert index.chunk_overlap == 200


class TestAgentEntry:
    """Tests for AgentEntry model."""

    def test_minimal_entry(self):
        """Test creating an entry with only required fields."""
        entry = AgentEntry(
            slug="test-agent",
            config_file="test-agent.yaml",
        )
        assert entry.slug == "test-agent"
        assert entry.config_file == "test-agent.yaml"
        assert entry.enabled is True  # default

    def test_disabled_entry(self):
        """Test creating a disabled agent entry."""
        entry = AgentEntry(
            slug="disabled-agent",
            config_file="disabled.yaml",
            enabled=False,
            sort_order=10,
        )
        assert entry.enabled is False
        assert entry.sort_order == 10


class TestAgentIndex:
    """Tests for AgentIndex model."""

    def test_empty_index(self):
        """Test creating an empty agent index."""
        index = AgentIndex()
        assert index.agents == []

    def test_index_with_agents(self, sample_agent_index):
        """Test creating an index with agents."""
        index = AgentIndex(agents=sample_agent_index["agents"])
        assert len(index.agents) == 2
        assert index.agents[0].slug == "test-agent"
        assert index.agents[1].enabled is False


class TestJobEntry:
    """Tests for JobEntry model."""

    def test_minimal_entry(self):
        """Test creating a job entry."""
        entry = JobEntry(
            slug="daily-check",
            display_name="Daily Health Check",
        )
        assert entry.slug == "daily-check"
        assert entry.display_name == "Daily Health Check"
        assert entry.enabled is True


class TestJobIndex:
    """Tests for JobIndex model."""

    def test_empty_index(self):
        """Test creating an empty job index."""
        index = JobIndex()
        assert index.jobs == []


class TestEcosystemConfig:
    """Tests for EcosystemConfig model."""

    def test_minimal_config(self):
        """Test creating an ecosystem config."""
        config = EcosystemConfig(slug="test-eco")
        assert config.slug == "test-eco"
        assert config.config_file == "ecosystem.yaml"  # default
        assert config.enabled is True


class TestContentPackageManifest:
    """Tests for ContentPackageManifest model."""

    def test_minimal_manifest(self):
        """Test creating a content package manifest."""
        manifest = ContentPackageManifest(
            format_version="1.0",
            package_id="newsletter-archive",
            display_name="Newsletter Archive",
            description="Archive of past newsletters",
            version="1.0.0",
        )
        assert manifest.package_type == "content"
        assert manifest.content_type == "documentation"  # default
        assert manifest.collection_name is None

    def test_newsletter_manifest(self):
        """Test creating a newsletter content package."""
        manifest = ContentPackageManifest(
            format_version="1.0",
            package_id="sonder-archive",
            display_name="Sonder Uncertainly Archive",
            description="Complete archive of Sonder Uncertainly newsletter",
            version="1.0.0",
            content_type="newsletter",
            author="The Sonder",
            author_url="https://sonder.example.com",
            collection_name="sonder-newsletter",
            collection_description="Sonder Uncertainly newsletter archive",
            target_ecosystem="laborforge",
            requires=["platform"],
            author_agent="agent/sonder.yaml",
            tags=["newsletter", "archive", "sonder"],
        )
        assert manifest.content_type == "newsletter"
        assert manifest.collection_name == "sonder-newsletter"
        assert manifest.target_ecosystem == "laborforge"
        assert manifest.author_agent == "agent/sonder.yaml"
        assert "newsletter" in manifest.tags


# =============================================================================
# SKILL MODELS
# =============================================================================


class TestSkillEntry:
    """Tests for SkillEntry model."""

    def test_minimal_entry(self):
        """Test creating a skill entry with only required fields."""
        entry = SkillEntry(
            slug="commit-changes",
            name="Commit Changes",
        )
        assert entry.slug == "commit-changes"
        assert entry.name == "Commit Changes"
        assert entry.category == "general"  # default
        assert entry.visibility == "system"  # default
        assert entry.enabled is True

    def test_full_entry(self):
        """Test creating a skill entry with all fields."""
        entry = SkillEntry(
            slug="review-code",
            name="Review Code",
            description="Perform thorough code review",
            category="coding",
            visibility="public",
            config_file="coding/review-code.yaml",
            enabled=True,
            tags=["code-review", "quality"],
        )
        assert entry.category == "coding"
        assert entry.visibility == "public"
        assert entry.config_file == "coding/review-code.yaml"
        assert "code-review" in entry.tags


class TestSkillIndex:
    """Tests for SkillIndex model."""

    def test_empty_index(self):
        """Test creating an empty skill index."""
        index = SkillIndex()
        assert index.skills == []
        assert index.default_visibility == "system"

    def test_index_with_skills(self):
        """Test creating an index with skills."""
        skills = [
            SkillEntry(slug="skill-1", name="Skill 1", category="coding"),
            SkillEntry(slug="skill-2", name="Skill 2", category="research"),
        ]
        index = SkillIndex(
            description="Test skills",
            skills=skills,
        )
        assert len(index.skills) == 2
        assert index.skills[0].category == "coding"


class TestSkillPackageManifest:
    """Tests for SkillPackageManifest model."""

    def test_minimal_manifest(self):
        """Test creating a skill package manifest."""
        manifest = SkillPackageManifest(
            format_version="1.0",
            package_id="coding-skills",
            display_name="Coding Skills Pack",
            description="Skills for code development",
            version="1.0.0",
        )
        assert manifest.package_type == "skill"
        assert manifest.requires == []
        assert manifest.categories == []

    def test_full_manifest(self):
        """Test creating a full skill package manifest."""
        manifest = SkillPackageManifest(
            format_version="1.0",
            package_id="advanced-coding",
            display_name="Advanced Coding Skills",
            description="Advanced skills for software development",
            version="2.0.0",
            author="LaborForge",
            license="MIT",
            requires=["platform"],
            required_capabilities=["coding.review", "coding.refactor"],
            components={"skills": 10},
            categories=["coding", "debugging"],
            tags=["advanced", "coding"],
        )
        assert manifest.package_type == "skill"
        assert "coding.review" in manifest.required_capabilities
        assert "coding" in manifest.categories


# =============================================================================
# WORKFLOW MODELS
# =============================================================================


class TestWorkflowEntry:
    """Tests for WorkflowEntry model."""

    def test_minimal_entry(self):
        """Test creating a workflow entry with only required fields."""
        entry = WorkflowEntry(
            slug="document-pipeline",
            name="Document Pipeline",
        )
        assert entry.slug == "document-pipeline"
        assert entry.name == "Document Pipeline"
        assert entry.is_active is True
        assert entry.is_public is False
        assert entry.schedule_cron is None

    def test_scheduled_workflow(self):
        """Test creating a scheduled workflow entry."""
        entry = WorkflowEntry(
            slug="daily-report",
            name="Daily Report",
            description="Generate daily summary report",
            is_active=True,
            is_public=False,
            schedule_cron="0 8 * * *",
            tags=["scheduled", "report"],
        )
        assert entry.schedule_cron == "0 8 * * *"
        assert "scheduled" in entry.tags


class TestWorkflowIndex:
    """Tests for WorkflowIndex model."""

    def test_empty_index(self):
        """Test creating an empty workflow index."""
        index = WorkflowIndex()
        assert index.workflows == []

    def test_index_with_workflows(self):
        """Test creating an index with workflows."""
        workflows = [
            WorkflowEntry(slug="workflow-1", name="Workflow 1"),
            WorkflowEntry(slug="workflow-2", name="Workflow 2", is_public=True),
        ]
        index = WorkflowIndex(
            description="Test workflows",
            workflows=workflows,
        )
        assert len(index.workflows) == 2
        assert index.workflows[1].is_public is True


class TestWorkflowPackageManifest:
    """Tests for WorkflowPackageManifest model."""

    def test_minimal_manifest(self):
        """Test creating a workflow package manifest."""
        manifest = WorkflowPackageManifest(
            format_version="1.0",
            package_id="content-workflows",
            display_name="Content Workflows",
            description="Workflows for content processing",
            version="1.0.0",
        )
        assert manifest.package_type == "workflow"
        assert manifest.requires == []

    def test_full_manifest(self):
        """Test creating a full workflow package manifest."""
        manifest = WorkflowPackageManifest(
            format_version="1.0",
            package_id="research-workflows",
            display_name="Research Workflows",
            description="Multi-agent research workflows",
            version="1.0.0",
            author="LaborForge",
            requires=["platform"],
            required_agents=["researcher", "analyst", "writer"],
            components={"workflows": 5, "scheduled": 2},
            tags=["research", "multi-agent"],
        )
        assert "researcher" in manifest.required_agents
        assert manifest.components["scheduled"] == 2


# =============================================================================
# TOOL/MCP SERVER MODELS
# =============================================================================


class TestToolEntry:
    """Tests for ToolEntry model."""

    def test_minimal_entry(self):
        """Test creating a tool entry."""
        entry = ToolEntry(name="get_status")
        assert entry.name == "get_status"
        assert entry.required_params == []
        assert entry.optional_params == []

    def test_full_entry(self):
        """Test creating a full tool entry."""
        entry = ToolEntry(
            name="sync_models",
            description="Sync models from provider",
            required_params=["provider"],
            optional_params=["force"],
            returns="sync_results",
        )
        assert "provider" in entry.required_params
        assert entry.returns == "sync_results"


class TestMCPServerEntry:
    """Tests for MCPServerEntry model."""

    def test_minimal_entry(self):
        """Test creating an MCP server entry with only required fields."""
        entry = MCPServerEntry(
            slug="admin",
            display_name="Admin Server",
        )
        assert entry.slug == "admin"
        assert entry.transport_type == "sse"  # default
        assert entry.scope == "platform"  # default
        assert entry.is_official is False
        assert entry.is_internal is False
        assert entry.enabled is True

    def test_internal_server(self):
        """Test creating an internal MCP server entry."""
        tools = [
            ToolEntry(name="get_stats", description="Get platform stats"),
            ToolEntry(name="sync_models", required_params=["provider"]),
        ]
        entry = MCPServerEntry(
            slug="admin",
            display_name="Admin MCP Server",
            description="Platform administration tools",
            transport_type="sse",
            scope="platform",
            is_internal=True,
            required_secrets=[],
            default_capability_tags=["admin.platform_stats"],
            tools=tools,
        )
        assert entry.is_internal is True
        assert len(entry.tools) == 2
        assert entry.tools[0].name == "get_stats"


class TestToolIndex:
    """Tests for ToolIndex model."""

    def test_empty_index(self):
        """Test creating an empty tool index."""
        index = ToolIndex()
        assert index.servers == []

    def test_index_with_servers(self):
        """Test creating an index with MCP servers."""
        servers = [
            MCPServerEntry(slug="admin", display_name="Admin"),
            MCPServerEntry(slug="search", display_name="Search", is_official=True),
        ]
        index = ToolIndex(
            description="MCP servers",
            servers=servers,
        )
        assert len(index.servers) == 2
        assert index.servers[1].is_official is True


class TestToolPackageManifest:
    """Tests for ToolPackageManifest model."""

    def test_minimal_manifest(self):
        """Test creating a tool package manifest."""
        manifest = ToolPackageManifest(
            format_version="1.0",
            package_id="github-tools",
            display_name="GitHub Tools",
            description="MCP servers for GitHub integration",
            version="1.0.0",
        )
        assert manifest.package_type == "tool"
        assert manifest.requires == []
        assert manifest.required_secrets == []

    def test_full_manifest(self):
        """Test creating a full tool package manifest."""
        manifest = ToolPackageManifest(
            format_version="1.0",
            package_id="external-integrations",
            display_name="External Integrations",
            description="MCP servers for external service integrations",
            version="1.0.0",
            author="LaborForge",
            requires=["platform"],
            components={"servers": 5, "tools": 25},
            required_secrets=["GITHUB_TOKEN", "JIRA_API_KEY"],
            tags=["integrations", "external"],
        )
        assert "GITHUB_TOKEN" in manifest.required_secrets
        assert manifest.components["tools"] == 25
