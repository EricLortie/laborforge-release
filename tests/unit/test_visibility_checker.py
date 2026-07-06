"""
Unit tests for VisibilityChecker permissions system.

Tests the privacy and visibility logic that determines
who can access what resources.
"""

import pytest
from sqlalchemy.orm import Session

from modules.models import Ecosystem, Agent, User, UserEcosystemMembership
from modules.permissions.visibility import VisibilityChecker, PermissionSet
from modules.database import SessionLocal


@pytest.fixture
def db():
    """Database session for tests."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def superuser(db: Session):
    """Create a superuser for testing."""
    user = User(
        email="super@test.com",
        username="superuser",
        is_superuser=True,
        is_active=True
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@pytest.fixture
def normal_user(db: Session):
    """Create a normal user for testing."""
    user = User(
        email="user@test.com",
        username="normaluser",
        is_superuser=False,
        is_active=True
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@pytest.fixture
def private_ecosystem(db: Session):
    """Create a private ecosystem."""
    ecosystem = Ecosystem(
        name="Private Ecosystem",
        slug="private-test",
        description="A private ecosystem",
        visibility="private",
        discoverable=False,
        is_active=True
    )
    db.add(ecosystem)
    db.commit()
    db.refresh(ecosystem)
    return ecosystem


@pytest.fixture
def public_ecosystem(db: Session):
    """Create a public interactive ecosystem."""
    ecosystem = Ecosystem(
        name="Public Ecosystem",
        slug="public-test",
        description="A public ecosystem",
        visibility="interactive",
        discoverable=True,
        is_active=True
    )
    db.add(ecosystem)
    db.commit()
    db.refresh(ecosystem)
    return ecosystem


@pytest.fixture
def member_user(db: Session, private_ecosystem):
    """Create a user who is a member of the private ecosystem."""
    user = User(
        email="member@test.com",
        username="memberuser",
        is_superuser=False,
        is_active=True
    )
    db.add(user)
    db.commit()
    
    # Add membership
    membership = UserEcosystemMembership(
        user_id=user.id,
        ecosystem_id=private_ecosystem.id,
        role="member"
    )
    db.add(membership)
    db.commit()
    db.refresh(user)
    return user


class TestEcosystemPermissions:
    """Test permission checks for ecosystems."""
    
    def test_private_ecosystem_anonymous(self, db, private_ecosystem):
        """Anonymous user cannot view private ecosystem."""
        checker = VisibilityChecker(db)
        perms = checker.check_ecosystem_access(private_ecosystem, None, "127.0.0.1")
        
        assert not perms.view
        assert not perms.interact
        assert not perms.edit
        assert not perms.fork
    
    def test_private_ecosystem_member(self, db, private_ecosystem, member_user):
        """Member can view and interact with private ecosystem."""
        checker = VisibilityChecker(db)
        perms = checker.check_ecosystem_access(private_ecosystem, member_user)
        
        assert perms.view
        assert perms.interact
        # Member cannot edit (needs admin role)
        assert not perms.edit
    
    def test_private_ecosystem_superuser(self, db, private_ecosystem, superuser):
        """Superuser can access any ecosystem."""
        checker = VisibilityChecker(db)
        perms = checker.check_ecosystem_access(private_ecosystem, superuser)
        
        assert perms.view
        assert perms.interact
        assert perms.edit
        assert perms.delete
        assert perms.manage_permissions
    
    def test_public_ecosystem_anonymous(self, db, public_ecosystem):
        """Anonymous user can view and interact with public ecosystem."""
        checker = VisibilityChecker(db)
        perms = checker.check_ecosystem_access(public_ecosystem, None, "127.0.0.1")
        
        assert perms.view
        assert perms.interact
        assert not perms.edit
        assert not perms.delete
    
    def test_public_ecosystem_authenticated(self, db, public_ecosystem, normal_user):
        """Authenticated user can view, interact, and potentially fork public ecosystem."""
        checker = VisibilityChecker(db)
        
        # Enable forking
        public_ecosystem.fork_enabled = True
        db.commit()
        
        perms = checker.check_ecosystem_access(public_ecosystem, normal_user)
        
        assert perms.view
        assert perms.interact
        assert perms.fork
        assert not perms.edit
    
    def test_unlisted_ecosystem_by_link(self, db):
        """Unlisted ecosystem accessible by direct link."""
        unlisted = Ecosystem(
            name="Unlisted",
            slug="unlisted",
            description="Unlisted but accessible",
            visibility="unlisted",
            discoverable=False,
            is_active=True
        )
        db.add(unlisted)
        db.commit()
        
        checker = VisibilityChecker(db)
        perms = checker.check_ecosystem_access(unlisted, None, "127.0.0.1")
        
        # Can view but not interact (unlisted is view-only by default)
        assert perms.view
        # Unlisted should allow interaction if configured
        assert perms.interact  # Will depend on implementation
    
    def test_read_only_ecosystem(self, db):
        """Read-only ecosystem allows viewing but not interaction."""
        readonly = Ecosystem(
            name="Read Only",
            slug="readonly",
            description="Read only ecosystem",
            visibility="read-only",
            discoverable=True,
            is_active=True
        )
        db.add(readonly)
        db.commit()
        
        checker = VisibilityChecker(db)
        perms = checker.check_ecosystem_access(readonly, None, "127.0.0.1")
        
        assert perms.view
        assert not perms.interact


class TestAgentPermissions:
    """Test permission checks for agents."""
    
    def test_private_agent(self, db, public_ecosystem):
        """Private agent not accessible even in public ecosystem."""
        agent = Agent(
            name="Private Agent",
            slug="private-agent",
            ecosystem_id=public_ecosystem.id,
            provider="openai",
            model="test-model",
            persona="Private",
            visibility="private",
            chat_enabled=False
        )
        db.add(agent)
        db.commit()
        
        checker = VisibilityChecker(db)
        perms = checker.check_agent_access(agent, None, "127.0.0.1")
        
        assert not perms.view
        assert not perms.interact
    
    def test_public_agent_chat_enabled(self, db, public_ecosystem):
        """Public agent with chat enabled allows interaction."""
        agent = Agent(
            name="Chat Agent",
            slug="chat-agent",
            ecosystem_id=public_ecosystem.id,
            provider="openai",
            model="test-model",
            persona="Helpful",
            visibility="interactive",
            chat_enabled=True
        )
        db.add(agent)
        db.commit()
        
        checker = VisibilityChecker(db)
        perms = checker.check_agent_access(agent, None, "127.0.0.1")
        
        assert perms.view
        assert perms.interact  # Because chat_enabled = True
    
    def test_anonymous_chat_respects_agent_config(self, db, public_ecosystem):
        """Anonymous viewers should honor agent anonymous chat configuration."""
        agent = Agent(
            name="Restricted Chat Agent",
            slug="restricted-chat-agent",
            ecosystem_id=public_ecosystem.id,
            provider="openai",
            model="test-model",
            persona="Helpful",
            visibility="interactive",
            chat_enabled=True,
            interaction_config={"anonymous_chat_allowed": False}
        )
        db.add(agent)
        db.commit()

        checker = VisibilityChecker(db)
        perms = checker.check_agent_access(agent, None, "127.0.0.1")

        assert perms.view
        assert not perms.interact
    
    def test_agent_inherits_ecosystem_visibility(self, db, private_ecosystem):
        """Agent with 'inherit' visibility inherits from ecosystem."""
        agent = Agent(
            name="Inheriting Agent",
            slug="inherit-agent",
            ecosystem_id=private_ecosystem.id,
            provider="openai",
            model="test-model",
            persona="Inherits",
            visibility="inherit",
            chat_enabled=True
        )
        db.add(agent)
        db.commit()
        
        checker = VisibilityChecker(db)
        perms = checker.check_agent_access(agent, None, "127.0.0.1")
        
        # Should inherit private visibility
        assert not perms.view
        assert not perms.interact


class TestSanitization:
    """Test data sanitization for public views."""
    
    def test_sanitize_ecosystem_for_anonymous(self, db, public_ecosystem):
        """Test ecosystem data is sanitized for anonymous users."""
        checker = VisibilityChecker(db)
        perms = checker.check_ecosystem_access(public_ecosystem, None, "127.0.0.1")
        
        sanitized = checker.sanitize_for_public(public_ecosystem, 'ecosystem', perms)
        
        # Should include public data
        assert "name" in sanitized
        assert "description" in sanitized
        assert "slug" in sanitized
        
        # Should NOT include sensitive data
        assert "settings" not in sanitized  # Internal settings
        assert "system_prompt" not in sanitized  # Internal prompts
    
    def test_sanitize_agent_hides_system_prompt(self, db, public_ecosystem):
        """Test that agent system prompts are never exposed."""
        agent = Agent(
            name="Test Agent",
            slug="test-agent",
            ecosystem_id=public_ecosystem.id,
            provider="openai",
            model="test-model",
            persona="Internal system prompt should be hidden",
            visibility="interactive",
            chat_enabled=True,
            public_description="This is the public description"
        )
        db.add(agent)
        db.commit()
        
        checker = VisibilityChecker(db)
        perms = checker.check_agent_access(agent, None, "127.0.0.1")
        
        sanitized = checker.sanitize_for_public(agent, 'agent', perms)
        
        # Should show public description
        assert "public_description" in sanitized
        # Should NOT show internal persona/system_prompt
        assert "persona" not in sanitized or sanitized["persona"] == sanitized.get("public_description")
        assert "system_prompt" not in sanitized


class TestPermissionSet:
    """Test PermissionSet dataclass."""
    
    def test_permission_set_defaults(self):
        """Test default permission set denies everything."""
        perms = PermissionSet()
        
        assert not perms.view
        assert not perms.interact
        assert not perms.edit
        assert not perms.delete
        assert not perms.fork
        assert not perms.rate
        assert not perms.manage_permissions
    
    def test_permission_set_custom(self):
        """Test custom permission set."""
        perms = PermissionSet(
            view=True,
            interact=True,
            fork=True
        )
        
        assert perms.view
        assert perms.interact
        assert perms.fork
        assert not perms.edit
        assert not perms.delete


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


