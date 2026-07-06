"""
Unit tests for Skills MCP Server tools.

Tests the MCP tool methods for skill discovery, execution, and authoring.
"""

import pytest
import asyncio
from unittest.mock import MagicMock, patch
from sqlalchemy.orm import Session

from modules.models import Skill, Ecosystem
from modules.database import SessionLocal
from modules.mcp_servers.skills.server import SkillsServer


@pytest.fixture
def db():
    """Database session for tests."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.rollback()
        db.close()


@pytest.fixture
def test_ecosystem(db: Session):
    """Get or create a test ecosystem."""
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == "test-skill-mcp").first()
    if not ecosystem:
        ecosystem = Ecosystem(
            name="Test Skill MCP Ecosystem",
            slug="test-skill-mcp",
            description="Ecosystem for skill MCP testing",
            access_level="private",
            is_active=True
        )
        db.add(ecosystem)
        db.commit()
        db.refresh(ecosystem)
    return ecosystem


@pytest.fixture
def skills_server():
    """Create a SkillsServer instance."""
    return SkillsServer()


@pytest.fixture
def sample_skill(db: Session, test_ecosystem):
    """Create a sample skill for testing."""
    skill = Skill(
        slug="mcp-test-skill",
        name="MCP Test Skill",
        description="A skill for MCP testing",
        category="testing",
        prompt_template="Process {{input}} and return result",
        input_schema={
            "type": "object",
            "properties": {
                "input": {"type": "string", "description": "Input value"}
            },
            "required": ["input"]
        },
        ecosystem_id=test_ecosystem.id,
        visibility="ecosystem",
        is_active=True
    )
    db.add(skill)
    db.commit()
    db.refresh(skill)
    yield skill
    # Cleanup
    try:
        db.delete(skill)
        db.commit()
    except Exception:
        db.rollback()


class TestSkillsMCPDiscovery:
    """Tests for skill discovery MCP tools."""

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_list_available_skills(self, skills_server, test_ecosystem, sample_skill):
        """Test list_available_skills returns skills."""
        result = await skills_server._list_available_skills(
            ecosystem_id=test_ecosystem.id
        )

        assert result["status"] == "success"
        assert "skills" in result
        assert "count" in result
        assert result["count"] >= 1

        # Check sample skill is in results
        skill_slugs = [s["slug"] for s in result["skills"]]
        assert sample_skill.slug in skill_slugs

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_list_available_skills_with_category(self, skills_server, test_ecosystem, sample_skill):
        """Test filtering skills by category."""
        result = await skills_server._list_available_skills(
            ecosystem_id=test_ecosystem.id,
            category="testing"
        )

        assert result["status"] == "success"
        for skill in result["skills"]:
            assert skill["category"] == "testing"

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_list_available_skills_with_search(self, skills_server, test_ecosystem, sample_skill):
        """Test searching skills."""
        result = await skills_server._list_available_skills(
            ecosystem_id=test_ecosystem.id,
            search="mcp"
        )

        assert result["status"] == "success"
        assert any("mcp" in s["slug"].lower() or "mcp" in s["name"].lower()
                   for s in result["skills"])

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_list_available_skills_no_ecosystem(self, skills_server):
        """Test error when ecosystem_id missing."""
        result = await skills_server._list_available_skills()

        assert result["status"] == "error"
        assert "ecosystem_id is required" in result["error"]

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_get_skill_details(self, skills_server, test_ecosystem, sample_skill):
        """Test get_skill_details returns full skill info."""
        result = await skills_server._get_skill_details(
            skill_slug=sample_skill.slug,
            ecosystem_id=test_ecosystem.id
        )

        assert result["status"] == "success"
        assert "skill" in result
        assert result["skill"]["slug"] == sample_skill.slug
        assert result["skill"]["name"] == sample_skill.name
        assert result["skill"]["prompt_template"] == sample_skill.prompt_template
        assert "parameters" in result["skill"]

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_get_skill_details_not_found(self, skills_server, test_ecosystem):
        """Test error for non-existent skill."""
        result = await skills_server._get_skill_details(
            skill_slug="nonexistent-skill",
            ecosystem_id=test_ecosystem.id
        )

        assert result["status"] == "error"
        assert "not found" in result["error"]

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_list_skill_categories(self, skills_server, test_ecosystem, sample_skill):
        """Test listing skill categories."""
        result = await skills_server._list_skill_categories(
            ecosystem_id=test_ecosystem.id
        )

        assert result["status"] == "success"
        assert "categories" in result
        assert "testing" in result["categories"]


class TestSkillsMCPAuthoring:
    """Tests for skill authoring MCP tools."""

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_create_skill(self, skills_server, test_ecosystem, db):
        """Test creating a new skill."""
        result = await skills_server._create_skill(
            name="MCP Created Skill",
            prompt_template="Do {{action}} with {{target}}",
            description="A skill created via MCP",
            category="testing",
            input_schema={
                "type": "object",
                "properties": {
                    "action": {"type": "string"},
                    "target": {"type": "string"}
                },
                "required": ["action"]
            },
            ecosystem_id=test_ecosystem.id
        )

        assert result["status"] == "success"
        assert "skill" in result
        assert result["skill"]["name"] == "MCP Created Skill"
        assert result["skill"]["slug"] == "mcp-created-skill"

        # Cleanup
        skill = db.query(Skill).filter(Skill.slug == "mcp-created-skill").first()
        if skill:
            db.delete(skill)
            db.commit()

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_create_skill_missing_name(self, skills_server, test_ecosystem):
        """Test error when name missing."""
        result = await skills_server._create_skill(
            name="",
            prompt_template="Template",
            ecosystem_id=test_ecosystem.id
        )

        assert result["status"] == "error"
        assert "name is required" in result["error"]

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_create_skill_missing_template(self, skills_server, test_ecosystem):
        """Test error when prompt_template missing."""
        result = await skills_server._create_skill(
            name="Test Skill",
            prompt_template="",
            ecosystem_id=test_ecosystem.id
        )

        assert result["status"] == "error"
        assert "prompt_template is required" in result["error"]

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_update_skill(self, skills_server, test_ecosystem, sample_skill):
        """Test updating a skill."""
        result = await skills_server._update_skill(
            skill_slug=sample_skill.slug,
            name="Updated MCP Skill Name",
            description="Updated via MCP tool",
            ecosystem_id=test_ecosystem.id
        )

        assert result["status"] == "success"
        assert result["skill"]["name"] == "Updated MCP Skill Name"

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_update_skill_not_found(self, skills_server, test_ecosystem):
        """Test error updating non-existent skill."""
        result = await skills_server._update_skill(
            skill_slug="nonexistent-skill",
            name="Won't Work",
            ecosystem_id=test_ecosystem.id
        )

        assert result["status"] == "error"
        assert "not found" in result["error"]

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_fork_skill(self, skills_server, test_ecosystem, sample_skill, db):
        """Test forking a skill."""
        result = await skills_server._fork_skill(
            skill_slug=sample_skill.slug,
            new_name="My Forked Skill",
            ecosystem_id=test_ecosystem.id
        )

        assert result["status"] == "success"
        assert result["skill"]["name"] == "My Forked Skill"
        assert result["skill"]["source_skill_id"] == sample_skill.id

        # Cleanup
        forked = db.query(Skill).filter(Skill.id == result["skill"]["id"]).first()
        if forked:
            db.delete(forked)
            db.commit()

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_fork_skill_not_found(self, skills_server, test_ecosystem):
        """Test error forking non-existent skill."""
        result = await skills_server._fork_skill(
            skill_slug="nonexistent-skill",
            ecosystem_id=test_ecosystem.id
        )

        assert result["status"] == "error"
        assert "not found" in result["error"]

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_delete_skill(self, skills_server, test_ecosystem, db):
        """Test deleting a skill."""
        # Create skill to delete
        create_result = await skills_server._create_skill(
            name="To Delete",
            prompt_template="Delete me",
            ecosystem_id=test_ecosystem.id
        )

        assert create_result["status"] == "success"
        slug = create_result["skill"]["slug"]

        # Delete it
        result = await skills_server._delete_skill(
            skill_slug=slug,
            ecosystem_id=test_ecosystem.id
        )

        assert result["status"] == "success"
        assert "Deleted" in result["message"]

        # Verify gone
        skill = db.query(Skill).filter(Skill.slug == slug).first()
        assert skill is None

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_delete_skill_not_found(self, skills_server, test_ecosystem):
        """Test error deleting non-existent skill."""
        result = await skills_server._delete_skill(
            skill_slug="nonexistent-skill",
            ecosystem_id=test_ecosystem.id
        )

        assert result["status"] == "error"
        assert "not found" in result["error"]


class TestSkillsMCPPreview:
    """Tests for skill preview MCP tool."""

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_preview_skill(self, skills_server, test_ecosystem, sample_skill):
        """Test previewing a skill with parameters."""
        result = await skills_server._preview_skill(
            skill_slug=sample_skill.slug,
            parameters={"input": "test value"},
            ecosystem_id=test_ecosystem.id
        )

        assert result["status"] == "success"
        assert "resolved_prompt" in result
        assert "test value" in result["resolved_prompt"]

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_preview_skill_not_found(self, skills_server, test_ecosystem):
        """Test error previewing non-existent skill."""
        result = await skills_server._preview_skill(
            skill_slug="nonexistent-skill",
            parameters={},
            ecosystem_id=test_ecosystem.id
        )

        assert result["status"] == "error"
        assert "not found" in result["error"]


class TestSkillsMCPExecution:
    """Tests for skill execution MCP tool."""

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_execute_skill_not_found(self, skills_server, test_ecosystem):
        """Test error executing non-existent skill."""
        result = await skills_server._execute_skill(
            skill_slug="nonexistent-skill",
            parameters={},
            ecosystem_id=test_ecosystem.id
        )

        assert result["status"] == "error"
        assert "not found" in result["error"]

    # Note: Full execution tests would require mocking the LLM provider
    # and are better suited for integration tests


class TestSkillsMCPHistory:
    """Tests for skill execution history MCP tool."""

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_get_skill_execution_history(self, skills_server, test_ecosystem):
        """Test getting execution history."""
        result = await skills_server._get_skill_execution_history(
            ecosystem_id=test_ecosystem.id,
            limit=10
        )

        assert result["status"] == "success"
        assert "executions" in result
        assert "count" in result
        assert isinstance(result["executions"], list)

    @pytest.mark.asyncio
    @pytest.mark.unit
    async def test_get_skill_execution_history_filtered(self, skills_server, test_ecosystem, sample_skill):
        """Test getting execution history filtered by skill."""
        result = await skills_server._get_skill_execution_history(
            skill_slug=sample_skill.slug,
            ecosystem_id=test_ecosystem.id
        )

        assert result["status"] == "success"
        # All executions should be for this skill (if any exist)
        for exec in result["executions"]:
            assert exec["skill_id"] == sample_skill.id
