"""
Fixtures for import package tests.
"""

import json
import tempfile
from pathlib import Path
from typing import Generator

import pytest
import yaml


@pytest.fixture
def temp_package_dir() -> Generator[Path, None, None]:
    """Create a temporary directory for package testing."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def sample_manifest() -> dict:
    """Sample package manifest data."""
    return {
        "format_version": "1.0",
        "package_id": "test-package",
        "display_name": "Test Package",
        "description": "A test package for unit testing",
        "version": "1.0.0",
        "package_type": "platform",
        "author": "Test Author",
        "ecosystems": ["test-eco"],
        "components": {
            "ecosystems": 1,
            "agents": 2,
            "documents": 3,
        },
    }


@pytest.fixture
def sample_document_index() -> dict:
    """Sample document index data."""
    return {
        "default_category": "documentation",
        "default_rag_enabled": True,
        "collection_name": "test-collection",
        "collection_description": "Test collection for unit tests",
        "documents": [
            {
                "filename": "README.md",
                "title": "README",
                "category": "documentation",
                "tags": ["readme", "intro"],
                "word_count": 100,
            },
            {
                "filename": "GUIDE.md",
                "title": "User Guide",
                "category": "guides",
                "tags": ["guide", "tutorial"],
                "word_count": 500,
            },
        ],
    }


@pytest.fixture
def sample_agent_index() -> dict:
    """Sample agent index data."""
    return {
        "description": "Test agents",
        "source_file": "agents.yaml",
        "agents": [
            {
                "slug": "test-agent",
                "config_file": "test-agent.yaml",
                "name": "Test Agent",
                "provider": "openrouter",
                "model": "test/model",
                "enabled": True,
            },
            {
                "slug": "disabled-agent",
                "config_file": "disabled-agent.yaml",
                "name": "Disabled Agent",
                "enabled": False,
            },
        ],
    }


@pytest.fixture
def sample_agent_config() -> dict:
    """Sample agent YAML config."""
    return {
        "name": "Test Agent",
        "slug": "test-agent",
        "provider": "openrouter",
        "model": "test/model",
        "persona": "I am a test agent.",
        "instructions": "You are a helpful test agent.",
        "enabled": True,
        "capabilities": [],  # Required field
    }


@pytest.fixture
def sample_ecosystem_config() -> dict:
    """Sample ecosystem YAML config."""
    return {
        "name": "Test Ecosystem",
        "slug": "test-eco",
        "description": "A test ecosystem",
        "is_active": True,
    }


@pytest.fixture
def minimal_package(temp_package_dir: Path, sample_manifest: dict) -> Path:
    """Create a minimal valid package structure."""
    # Create manifest
    manifest_path = temp_package_dir / "manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(sample_manifest, f)

    # Create ecosystems directory
    eco_dir = temp_package_dir / "ecosystems" / "test-eco"
    eco_dir.mkdir(parents=True)

    # Create ecosystem.yaml
    eco_config = {"name": "Test Ecosystem", "slug": "test-eco"}
    with open(eco_dir / "ecosystem.yaml", "w", encoding="utf-8") as f:
        yaml.dump(eco_config, f)

    return temp_package_dir


@pytest.fixture
def full_package(
    temp_package_dir: Path,
    sample_manifest: dict,
    sample_document_index: dict,
    sample_agent_index: dict,
    sample_agent_config: dict,
    sample_ecosystem_config: dict,
) -> Path:
    """Create a full package structure with all components."""
    # Create manifest
    manifest_path = temp_package_dir / "manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(sample_manifest, f)

    # Create ecosystem directory
    eco_dir = temp_package_dir / "ecosystems" / "test-eco"
    eco_dir.mkdir(parents=True)

    # Create ecosystem.yaml
    with open(eco_dir / "ecosystem.yaml", "w", encoding="utf-8") as f:
        yaml.dump(sample_ecosystem_config, f)

    # Create agents directory with index and agent files
    agents_dir = eco_dir / "agents"
    agents_dir.mkdir()

    with open(agents_dir / "index.json", "w", encoding="utf-8") as f:
        json.dump(sample_agent_index, f)

    with open(agents_dir / "test-agent.yaml", "w", encoding="utf-8") as f:
        yaml.dump(sample_agent_config, f)

    disabled_config = sample_agent_config.copy()
    disabled_config["name"] = "Disabled Agent"
    disabled_config["slug"] = "disabled-agent"
    disabled_config["enabled"] = False
    disabled_config["capabilities"] = []  # Ensure required field is present
    with open(agents_dir / "disabled-agent.yaml", "w", encoding="utf-8") as f:
        yaml.dump(disabled_config, f)

    # Create documents directory with index
    docs_dir = eco_dir / "documents"
    docs_dir.mkdir()

    with open(docs_dir / "index.json", "w", encoding="utf-8") as f:
        json.dump(sample_document_index, f)

    # Create sample document files
    with open(docs_dir / "README.md", "w", encoding="utf-8") as f:
        f.write("# README\n\nThis is a test readme.")

    with open(docs_dir / "GUIDE.md", "w", encoding="utf-8") as f:
        f.write("# User Guide\n\nThis is a test guide with more content.")

    return temp_package_dir


@pytest.fixture
def sample_skill_index() -> dict:
    """Sample skill index data."""
    return {
        "description": "Test skills",
        "default_visibility": "system",
        "categories": ["coding", "research"],
        "skills": [
            {
                "slug": "commit-changes",
                "name": "Commit Changes",
                "description": "Create a git commit",
                "category": "coding",
                "visibility": "system",
                "enabled": True,
                "tags": ["git", "version-control"],
                "config_file": "coding/commit-changes.yaml",
            },
            {
                "slug": "deep-research",
                "name": "Deep Research",
                "description": "Perform comprehensive research",
                "category": "research",
                "visibility": "system",
                "enabled": True,
                "tags": ["research", "analysis"],
                "config_file": "research/deep-research.yaml",
            },
        ],
    }


@pytest.fixture
def sample_workflow_index() -> dict:
    """Sample workflow index data."""
    return {
        "description": "Test workflows",
        "workflows": [
            {
                "slug": "document-pipeline",
                "name": "Document Pipeline",
                "description": "Process documents",
                "is_active": True,
                "is_public": False,
                "config_file": "content/document-pipeline.yaml",
            },
            {
                "slug": "research-pipeline",
                "name": "Research Pipeline",
                "description": "Multi-agent research",
                "is_active": True,
                "is_public": False,
                "config_file": "research/research-pipeline.yaml",
            },
        ],
    }


@pytest.fixture
def sample_tool_index() -> dict:
    """Sample tool/MCP server index data."""
    return {
        "description": "MCP servers",
        "server_count": 2,
        "tool_count": 4,
        "servers": [
            {
                "slug": "admin",
                "display_name": "Admin MCP Server",
                "description": "Platform administration tools",
                "transport_type": "sse",
                "scope": "platform",
                "is_internal": True,
                "enabled": True,
                "tools": [
                    {"name": "get_stats", "description": "Get platform stats"},
                    {"name": "sync_models", "required_params": ["provider"]},
                ],
                "config_file": "internal/admin.yaml",
            },
            {
                "slug": "search",
                "display_name": "Search MCP Server",
                "description": "Search tools",
                "transport_type": "sse",
                "scope": "platform",
                "is_internal": True,
                "enabled": True,
                "tools": [
                    {"name": "search_docs", "description": "Search documents"},
                    {"name": "search_agents", "description": "Search agents"},
                ],
                "config_file": "internal/search.yaml",
            },
        ],
    }


@pytest.fixture
def package_with_system(
    temp_package_dir: Path,
    sample_manifest: dict,
    sample_ecosystem_config: dict,
    sample_skill_index: dict,
    sample_workflow_index: dict,
    sample_tool_index: dict,
) -> Path:
    """Create a package with system directory containing skills, workflows, and tools."""
    # Create manifest
    manifest_path = temp_package_dir / "manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(sample_manifest, f)

    # Create ecosystem directory
    eco_dir = temp_package_dir / "ecosystems" / "test-eco"
    eco_dir.mkdir(parents=True)

    # Create ecosystem.yaml
    with open(eco_dir / "ecosystem.yaml", "w", encoding="utf-8") as f:
        yaml.dump(sample_ecosystem_config, f)

    # Create system directory structure
    system_dir = temp_package_dir / "system"

    # Create skills
    skills_dir = system_dir / "skills"
    skills_dir.mkdir(parents=True)
    with open(skills_dir / "index.json", "w", encoding="utf-8") as f:
        json.dump(sample_skill_index, f)

    # Create skill category directories and files
    coding_dir = skills_dir / "coding"
    coding_dir.mkdir()
    with open(coding_dir / "commit-changes.yaml", "w", encoding="utf-8") as f:
        yaml.dump({
            "slug": "commit-changes",
            "name": "Commit Changes",
            "prompt_template": "Create a git commit for the changes.",
        }, f)

    research_dir = skills_dir / "research"
    research_dir.mkdir()
    with open(research_dir / "deep-research.yaml", "w", encoding="utf-8") as f:
        yaml.dump({
            "slug": "deep-research",
            "name": "Deep Research",
            "prompt_template": "Perform comprehensive research on the topic.",
        }, f)

    # Create workflows
    workflows_dir = system_dir / "workflows"
    workflows_dir.mkdir(parents=True)
    with open(workflows_dir / "index.json", "w", encoding="utf-8") as f:
        json.dump(sample_workflow_index, f)

    content_dir = workflows_dir / "content"
    content_dir.mkdir()
    with open(content_dir / "document-pipeline.yaml", "w", encoding="utf-8") as f:
        yaml.dump({
            "slug": "document-pipeline",
            "name": "Document Pipeline",
            "reactflow_definition": {"nodes": [], "edges": []},
        }, f)

    research_workflows_dir = workflows_dir / "research"
    research_workflows_dir.mkdir()
    with open(research_workflows_dir / "research-pipeline.yaml", "w", encoding="utf-8") as f:
        yaml.dump({
            "slug": "research-pipeline",
            "name": "Research Pipeline",
            "reactflow_definition": {"nodes": [], "edges": []},
        }, f)

    # Create tools
    tools_dir = system_dir / "tools"
    tools_dir.mkdir(parents=True)
    with open(tools_dir / "index.json", "w", encoding="utf-8") as f:
        json.dump(sample_tool_index, f)

    internal_dir = tools_dir / "internal"
    internal_dir.mkdir()
    with open(internal_dir / "admin.yaml", "w", encoding="utf-8") as f:
        yaml.dump({
            "slug": "admin",
            "display_name": "Admin MCP Server",
            "transport_type": "sse",
            "tools": [
                {"name": "get_stats", "description": "Get platform stats"},
                {"name": "sync_models", "required_params": ["provider"]},
            ],
        }, f)

    with open(internal_dir / "search.yaml", "w", encoding="utf-8") as f:
        yaml.dump({
            "slug": "search",
            "display_name": "Search MCP Server",
            "transport_type": "sse",
            "tools": [
                {"name": "search_docs", "description": "Search documents"},
                {"name": "search_agents", "description": "Search agents"},
            ],
        }, f)

    return temp_package_dir


