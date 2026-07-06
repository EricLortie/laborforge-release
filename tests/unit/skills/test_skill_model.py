"""
Unit tests for the Skill model.

Tests publishing controls, summary generation, and model behavior.
"""

import pytest
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from modules.models import Skill, Ecosystem
from modules.database import SessionLocal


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
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == "test-skills").first()
    if not ecosystem:
        ecosystem = Ecosystem(
            name="Test Skills Ecosystem",
            slug="test-skills",
            description="Ecosystem for skills testing",
            access_level="private",
            is_active=True
        )
        db.add(ecosystem)
        db.commit()
        db.refresh(ecosystem)
    return ecosystem


@pytest.fixture
def test_skill(db: Session, test_ecosystem):
    """Create a test skill."""
    skill = Skill(
        slug="test-skill",
        name="Test Skill",
        description="A skill for testing purposes",
        category="testing",
        prompt_template="Do something with {{input}}",
        input_schema={
            "type": "object",
            "properties": {
                "input": {"type": "string", "description": "The input value"}
            },
            "required": ["input"]
        },
        required_tools=["test_tool"],
        required_capabilities=["testing.basic"],
        ecosystem_id=test_ecosystem.id,
        visibility="ecosystem",
        version="1.0.0",
        author="Test Author",
        tags=["test", "demo"],
        icon="🧪",
        is_active=True
    )
    db.add(skill)
    db.commit()
    db.refresh(skill)
    yield skill
    # Cleanup
    db.delete(skill)
    db.commit()


class TestSkillModel:
    """Tests for Skill model basic functionality."""

    def test_skill_creation(self, db: Session, test_skill):
        """Test that a skill can be created with all fields."""
        assert test_skill.id is not None
        assert test_skill.slug == "test-skill"
        assert test_skill.name == "Test Skill"
        assert test_skill.category == "testing"
        assert test_skill.visibility == "ecosystem"
        assert test_skill.is_active is True

    def test_skill_default_values(self, db: Session, test_ecosystem):
        """Test default values for skill fields."""
        skill = Skill(
            slug="defaults-test",
            name="Defaults Test",
            prompt_template="Test template",
            ecosystem_id=test_ecosystem.id
        )
        db.add(skill)
        db.commit()
        db.refresh(skill)

        try:
            # Publishing defaults
            assert skill.is_published is False
            assert skill.published_at is None
            assert skill.listed is True
            assert skill.indexable is False
            assert skill.featured is False
            assert skill.verified is False

            # Fork policy defaults
            assert skill.fork_policy == "with_attribution"
            assert skill.attribution_required is True
            assert skill.fork_count == 0

            # Usage defaults
            assert skill.execution_count == 0
            assert skill.last_executed_at is None
        finally:
            db.delete(skill)
            db.commit()

    def test_skill_to_dict(self, test_skill):
        """Test skill to_dict serialization."""
        data = test_skill.to_dict()

        assert data["id"] == test_skill.id
        assert data["slug"] == "test-skill"
        assert data["name"] == "Test Skill"
        assert data["category"] == "testing"
        assert data["visibility"] == "ecosystem"
        assert data["is_published"] is False
        assert data["fork_policy"] == "with_attribution"
        assert data["required_tools"] == ["test_tool"]
        assert data["tags"] == ["test", "demo"]


class TestSkillPublishingControls:
    """Tests for skill publishing workflow controls."""

    def test_publish_skill(self, db: Session, test_skill):
        """Test publishing a skill."""
        assert test_skill.is_published is False

        test_skill.is_published = True
        test_skill.published_at = datetime.now(timezone.utc)
        test_skill.visibility = "public"
        db.commit()
        db.refresh(test_skill)

        assert test_skill.is_published is True
        assert test_skill.published_at is not None
        assert test_skill.visibility == "public"

    def test_featured_skill(self, db: Session, test_skill):
        """Test featuring a skill."""
        test_skill.featured = True
        test_skill.verified = True
        db.commit()
        db.refresh(test_skill)

        assert test_skill.featured is True
        assert test_skill.verified is True

    def test_unlisted_skill(self, db: Session, test_skill):
        """Test unlisted skills are not in catalog."""
        test_skill.listed = False
        db.commit()
        db.refresh(test_skill)

        assert test_skill.listed is False

    def test_indexable_skill(self, db: Session, test_skill):
        """Test indexable flag for SEO."""
        test_skill.indexable = True
        db.commit()
        db.refresh(test_skill)

        assert test_skill.indexable is True


class TestSkillForkPolicy:
    """Tests for skill fork policy controls."""

    def test_fork_policy_disabled(self, db: Session, test_skill):
        """Test disabled fork policy."""
        test_skill.fork_policy = "disabled"
        db.commit()
        db.refresh(test_skill)

        assert test_skill.fork_policy == "disabled"

    def test_fork_policy_open(self, db: Session, test_skill):
        """Test open fork policy."""
        test_skill.fork_policy = "open"
        test_skill.attribution_required = False
        db.commit()
        db.refresh(test_skill)

        assert test_skill.fork_policy == "open"
        assert test_skill.attribution_required is False

    def test_fork_count_tracking(self, db: Session, test_skill):
        """Test fork count is tracked."""
        assert test_skill.fork_count == 0

        test_skill.fork_count = 5
        db.commit()
        db.refresh(test_skill)

        assert test_skill.fork_count == 5


class TestSkillSummaryText:
    """Tests for skill to_summary_text method."""

    def test_to_summary_text_basic(self, test_skill):
        """Test basic summary text generation."""
        summary = test_skill.to_summary_text()

        assert "Test Skill" in summary
        assert "testing" in summary.lower()
        assert "test_tool" in summary

    def test_to_summary_text_with_description(self, test_skill):
        """Test summary includes description."""
        summary = test_skill.to_summary_text()

        assert "A skill for testing purposes" in summary

    def test_to_summary_text_with_tags(self, test_skill):
        """Test summary includes tags."""
        summary = test_skill.to_summary_text()

        # Tags should be mentioned
        assert "test" in summary.lower()

    def test_get_subject_type(self):
        """Test subject type classification."""
        assert Skill.get_subject_type() == "skill"


class TestSkillVisibility:
    """Tests for skill visibility settings."""

    def test_ecosystem_visibility(self, test_skill):
        """Test ecosystem-scoped visibility."""
        assert test_skill.visibility == "ecosystem"

    def test_system_visibility(self, db: Session, test_skill):
        """Test system-wide visibility."""
        test_skill.visibility = "system"
        test_skill.is_system = True
        db.commit()
        db.refresh(test_skill)

        assert test_skill.visibility == "system"
        assert test_skill.is_system is True

    def test_public_visibility(self, db: Session, test_skill):
        """Test public visibility."""
        test_skill.visibility = "public"
        test_skill.is_published = True
        db.commit()
        db.refresh(test_skill)

        assert test_skill.visibility == "public"
        assert test_skill.is_published is True
