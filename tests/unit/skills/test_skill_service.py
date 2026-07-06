"""
Unit tests for the SkillService.

Tests skill CRUD operations, resolution, and forking.
"""

import pytest
from sqlalchemy.orm import Session

from modules.models import Skill, Ecosystem
from modules.services.skill_service import SkillService
from modules.database import SessionLocal
from modules.constants import ADMIN_ECOSYSTEM_ID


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
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == "test-skill-service").first()
    if not ecosystem:
        ecosystem = Ecosystem(
            name="Test Skill Service Ecosystem",
            slug="test-skill-service",
            description="Ecosystem for skill service testing",
            access_level="private",
            is_active=True
        )
        db.add(ecosystem)
        db.commit()
        db.refresh(ecosystem)
    return ecosystem


@pytest.fixture
def skill_service(db: Session, test_ecosystem):
    """Create a SkillService instance."""
    return SkillService(db, test_ecosystem.id)


@pytest.fixture
def sample_skill(db: Session, test_ecosystem):
    """Create a sample skill for testing."""
    skill = Skill(
        slug="sample-skill-for-service-test",
        name="Sample Skill",
        description="A sample skill for service testing",
        category="testing",
        prompt_template="Process this: {{input}}",
        input_schema={
            "type": "object",
            "properties": {
                "input": {"type": "string", "description": "Input to process"}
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


class TestSkillServiceCreate:
    """Tests for SkillService.create_skill."""

    @pytest.mark.unit
    def test_create_skill_basic(self, db: Session, skill_service):
        """Test creating a basic skill."""
        skill = skill_service.create_skill(
            name="Test Create Skill",
            prompt_template="Do something with {{param}}",
            description="A test skill",
            category="testing"
        )

        try:
            assert skill.id is not None
            assert skill.slug == "test-create-skill"
            assert skill.name == "Test Create Skill"
            assert skill.prompt_template == "Do something with {{param}}"
            assert skill.category == "testing"
            assert skill.visibility == "ecosystem"
            assert skill.is_active is True
        finally:
            db.delete(skill)
            db.commit()

    @pytest.mark.unit
    def test_create_skill_with_custom_slug(self, db: Session, skill_service):
        """Test creating a skill with custom slug."""
        skill = skill_service.create_skill(
            name="Custom Slug Skill",
            prompt_template="Template",
            slug="my-custom-slug"
        )

        try:
            assert skill.slug == "my-custom-slug"
        finally:
            db.delete(skill)
            db.commit()

    @pytest.mark.unit
    def test_create_skill_with_input_schema(self, db: Session, skill_service):
        """Test creating a skill with input schema."""
        input_schema = {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "Report date"},
                "format": {"type": "string", "enum": ["markdown", "json"]}
            },
            "required": ["date"]
        }

        skill = skill_service.create_skill(
            name="Schema Test Skill",
            prompt_template="Generate report for {{date}} in {{format}}",
            input_schema=input_schema
        )

        try:
            assert skill.input_schema == input_schema
            assert skill.input_schema["properties"]["date"]["type"] == "string"
        finally:
            db.delete(skill)
            db.commit()

    @pytest.mark.unit
    def test_create_skill_duplicate_slug_raises(self, db: Session, skill_service, sample_skill):
        """Test that creating a skill with duplicate slug raises error."""
        with pytest.raises(ValueError, match="already exists"):
            skill_service.create_skill(
                name="Duplicate Slug Skill",
                prompt_template="Template",
                slug=sample_skill.slug
            )


class TestSkillServiceResolve:
    """Tests for SkillService.resolve_skill."""

    @pytest.mark.unit
    def test_resolve_own_skill(self, skill_service, sample_skill):
        """Test resolving a skill in the same ecosystem."""
        resolved = skill_service.resolve_skill(sample_skill.slug)

        assert resolved is not None
        assert resolved.id == sample_skill.id
        assert resolved.slug == sample_skill.slug

    @pytest.mark.unit
    def test_resolve_nonexistent_skill(self, skill_service):
        """Test resolving a non-existent skill returns None."""
        resolved = skill_service.resolve_skill("nonexistent-skill-slug")

        assert resolved is None

    @pytest.mark.unit
    def test_resolve_inactive_skill(self, db: Session, skill_service, sample_skill):
        """Test that inactive skills are not resolved by default."""
        sample_skill.is_active = False
        db.commit()

        resolved = skill_service.resolve_skill(sample_skill.slug)
        assert resolved is None

        # But can resolve inactive with flag
        resolved = skill_service.resolve_skill(sample_skill.slug, active_only=False)
        assert resolved is not None


class TestSkillServiceUpdate:
    """Tests for SkillService.update_skill."""

    @pytest.mark.unit
    def test_update_skill_name(self, db: Session, skill_service, sample_skill):
        """Test updating skill name."""
        updated = skill_service.update_skill(
            sample_skill.id,
            name="Updated Skill Name"
        )

        assert updated is not None
        assert updated.name == "Updated Skill Name"

    @pytest.mark.unit
    def test_update_skill_prompt_template(self, db: Session, skill_service, sample_skill):
        """Test updating skill prompt template."""
        new_template = "New template with {{new_param}}"

        updated = skill_service.update_skill(
            sample_skill.id,
            prompt_template=new_template
        )

        assert updated.prompt_template == new_template

    @pytest.mark.unit
    def test_update_skill_multiple_fields(self, db: Session, skill_service, sample_skill):
        """Test updating multiple fields at once."""
        updated = skill_service.update_skill(
            sample_skill.id,
            name="Multi-Update Skill",
            description="Updated description",
            category="updated",
            tags=["new", "tags"]
        )

        assert updated.name == "Multi-Update Skill"
        assert updated.description == "Updated description"
        assert updated.category == "updated"
        assert updated.tags == ["new", "tags"]

    @pytest.mark.unit
    def test_update_nonexistent_skill(self, skill_service):
        """Test updating non-existent skill returns None."""
        updated = skill_service.update_skill(
            99999,
            name="Won't Work"
        )

        assert updated is None


class TestSkillServiceFork:
    """Tests for SkillService.fork_skill."""

    @pytest.mark.unit
    def test_fork_skill_basic(self, db: Session, skill_service, sample_skill):
        """Test forking a skill creates a copy."""
        forked = skill_service.fork_skill(sample_skill.id)

        try:
            assert forked is not None
            assert forked.id != sample_skill.id
            assert forked.slug == f"{sample_skill.slug}-fork"
            assert forked.name == f"{sample_skill.name} (Fork)"
            assert forked.prompt_template == sample_skill.prompt_template
            assert forked.source_skill_id == sample_skill.id
        finally:
            db.delete(forked)
            db.commit()

    @pytest.mark.unit
    def test_fork_skill_custom_name(self, db: Session, skill_service, sample_skill):
        """Test forking with custom name."""
        forked = skill_service.fork_skill(
            sample_skill.id,
            new_name="My Custom Fork"
        )

        try:
            assert forked.name == "My Custom Fork"
        finally:
            db.delete(forked)
            db.commit()

    @pytest.mark.unit
    def test_fork_skill_custom_slug(self, db: Session, skill_service, sample_skill):
        """Test forking with custom slug."""
        forked = skill_service.fork_skill(
            sample_skill.id,
            new_slug="my-forked-skill"
        )

        try:
            assert forked.slug == "my-forked-skill"
        finally:
            db.delete(forked)
            db.commit()

    @pytest.mark.unit
    def test_fork_skill_slug_collision(self, db: Session, skill_service, sample_skill):
        """Test that forking handles slug collision by appending counter."""
        # First fork
        fork1 = skill_service.fork_skill(sample_skill.id)

        try:
            # Second fork should get -1 suffix
            fork2 = skill_service.fork_skill(sample_skill.id)

            try:
                assert fork2.slug == f"{sample_skill.slug}-fork-1"
            finally:
                db.delete(fork2)
                db.commit()
        finally:
            db.delete(fork1)
            db.commit()

    @pytest.mark.unit
    def test_fork_nonexistent_skill(self, skill_service):
        """Test forking non-existent skill returns None."""
        forked = skill_service.fork_skill(99999)

        assert forked is None


class TestSkillServiceDelete:
    """Tests for SkillService.delete_skill."""

    @pytest.mark.unit
    def test_delete_skill(self, db: Session, skill_service, test_ecosystem):
        """Test deleting a skill."""
        # Create skill to delete
        skill = skill_service.create_skill(
            name="To Be Deleted",
            prompt_template="Delete me"
        )
        skill_id = skill.id

        # Delete it
        result = skill_service.delete_skill(skill_id)

        assert result is True

        # Verify it's gone
        deleted = db.query(Skill).filter(Skill.id == skill_id).first()
        assert deleted is None

    @pytest.mark.unit
    def test_delete_nonexistent_skill(self, skill_service):
        """Test deleting non-existent skill returns False."""
        result = skill_service.delete_skill(99999)

        assert result is False


class TestSkillServiceDiscovery:
    """Tests for skill discovery methods."""

    @pytest.mark.unit
    def test_get_accessible_skills(self, skill_service, sample_skill):
        """Test getting accessible skills includes ecosystem skills."""
        skills = skill_service.get_accessible_skills()

        # Should include our sample skill
        skill_slugs = [s.slug for s in skills]
        assert sample_skill.slug in skill_slugs

    @pytest.mark.unit
    def test_get_accessible_skills_category_filter(self, skill_service, sample_skill):
        """Test filtering skills by category."""
        skills = skill_service.get_accessible_skills(category="testing")

        for skill in skills:
            assert skill.category == "testing"

    @pytest.mark.unit
    def test_get_accessible_skills_search(self, skill_service, sample_skill):
        """Test searching skills by name/description."""
        skills = skill_service.get_accessible_skills(search="sample")

        skill_names = [s.name.lower() for s in skills]
        assert any("sample" in name for name in skill_names)

    @pytest.mark.unit
    def test_get_categories(self, skill_service, sample_skill):
        """Test getting available categories."""
        categories = skill_service.get_categories()

        assert isinstance(categories, list)
        assert "testing" in categories

    @pytest.mark.unit
    def test_count_accessible_skills(self, skill_service, sample_skill):
        """Test counting accessible skills."""
        count = skill_service.count_accessible_skills()

        assert count >= 1  # At least our sample skill
