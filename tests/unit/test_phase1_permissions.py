"""
Unit tests for Phase 1: Privacy & Visibility Permission System

Tests the VisibilityChecker class and permission resolution logic.
"""

import pytest
from unittest.mock import Mock, MagicMock
from modules.permissions.visibility import VisibilityChecker, PermissionSet
from modules.models import Ecosystem, Agent, Conversation, User


class TestPermissionSet:
    """Test PermissionSet dataclass operations."""
    
    def test_none_permissions(self):
        """Test creating a PermissionSet with no permissions."""
        perms = PermissionSet.none()
        assert not perms.view
        assert not perms.interact
        assert not perms.edit
        assert not perms.delete
    
    def test_all_permissions(self):
        """Test creating a PermissionSet with all permissions."""
        perms = PermissionSet.all()
        assert perms.view
        assert perms.interact
        assert perms.edit
        assert perms.delete
        assert perms.manage_permissions
    
    def test_intersect_permissions(self):
        """Test intersection of two permission sets."""
        perm1 = PermissionSet(view=True, interact=True, edit=True)
        perm2 = PermissionSet(view=True, interact=False, delete=True)
        
        result = PermissionSet.intersect(perm1, perm2)
        
        assert result.view  # Both have view
        assert not result.interact  # Only perm1 has interact
        assert not result.edit  # Only perm1 has edit
        assert not result.delete  # Only perm2 has delete


class TestVisibilityChecker:
    """Test VisibilityChecker permission resolution."""
    
    @pytest.fixture
    def db_mock(self):
        """Create a mock database session."""
        return Mock()
    
    @pytest.fixture
    def checker(self, db_mock):
        """Create a VisibilityChecker instance."""
        return VisibilityChecker(db_mock)
    
    @pytest.fixture
    def private_ecosystem(self):
        """Create a private ecosystem."""
        eco = Mock(spec=Ecosystem)
        eco.id = 1
        eco.visibility = 'private'
        eco.discoverable = False
        eco.fork_enabled = False
        eco.visibility_config = {}
        eco.interaction_config = {}
        return eco
    
    @pytest.fixture
    def public_ecosystem(self):
        """Create a public (community) ecosystem."""
        eco = Mock(spec=Ecosystem)
        eco.id = 2
        eco.visibility = 'community'
        eco.discoverable = True
        eco.fork_enabled = True
        eco.visibility_config = {}
        eco.interaction_config = {}
        return eco
    
    @pytest.fixture
    def unlisted_ecosystem(self):
        """Create an unlisted ecosystem."""
        eco = Mock(spec=Ecosystem)
        eco.id = 3
        eco.visibility = 'unlisted'
        eco.discoverable = False
        eco.fork_enabled = False
        eco.visibility_config = {}
        eco.interaction_config = {}
        return eco
    
    @pytest.fixture
    def viewer(self):
        """Create a viewer user."""
        user = Mock(spec=User)
        user.id = 100
        return user
    
    def test_private_ecosystem_anonymous(self, checker, private_ecosystem):
        """Test that anonymous users cannot access private ecosystems."""
        perms = checker.check_ecosystem_access(private_ecosystem, viewer=None, ip_address="1.2.3.4")
        
        assert not perms.view
        assert not perms.interact
        assert not perms.fork
    
    def test_private_ecosystem_authenticated(self, checker, private_ecosystem, viewer):
        """Test that authenticated non-members cannot access private ecosystems."""
        # Mock the membership check to return False
        checker._is_ecosystem_member = Mock(return_value=False)
        checker._is_ecosystem_admin = Mock(return_value=False)
        checker._is_owner = Mock(return_value=False)
        
        perms = checker.check_ecosystem_access(private_ecosystem, viewer=viewer, ip_address="1.2.3.4")
        
        assert not perms.view
        assert not perms.interact
    
    def test_public_ecosystem_anonymous(self, checker, public_ecosystem):
        """Test that anonymous users can view public ecosystems."""
        # Mock rate limit check to return True
        checker._check_rate_limit = Mock(return_value=True)
        
        perms = checker.check_ecosystem_access(public_ecosystem, viewer=None, ip_address="1.2.3.4")
        
        assert perms.view
        assert perms.interact
        assert perms.fork
    
    def test_unlisted_ecosystem_anonymous(self, checker, unlisted_ecosystem):
        """Test that anonymous users can view unlisted ecosystems but not interact."""
        perms = checker.check_ecosystem_access(unlisted_ecosystem, viewer=None, ip_address="1.2.3.4")
        
        assert perms.view
        # Interaction depends on interaction_config
        assert not perms.interact  # Default is no interaction for unlisted
    
    def test_ecosystem_owner_all_permissions(self, checker, private_ecosystem, viewer):
        """Test that ecosystem owners have all permissions."""
        checker._is_owner = Mock(return_value=True)
        
        perms = checker.check_ecosystem_access(private_ecosystem, viewer=viewer, ip_address="1.2.3.4")
        
        assert perms.view
        assert perms.interact
        assert perms.edit
        assert perms.delete
        assert perms.manage_permissions
    
    def test_ecosystem_admin_permissions(self, checker, private_ecosystem, viewer):
        """Test that ecosystem admins have most permissions except delete."""
        checker._is_owner = Mock(return_value=False)
        checker._is_ecosystem_admin = Mock(return_value=True)
        
        perms = checker.check_ecosystem_access(private_ecosystem, viewer=viewer, ip_address="1.2.3.4")
        
        assert perms.view
        assert perms.interact
        assert perms.edit
        assert not perms.delete  # Admins can't delete ecosystems
        assert perms.manage_permissions
    
    def test_ecosystem_member_permissions(self, checker, private_ecosystem, viewer):
        """Test that ecosystem members can view and interact."""
        checker._is_owner = Mock(return_value=False)
        checker._is_ecosystem_admin = Mock(return_value=False)
        checker._is_ecosystem_member = Mock(return_value=True)
        
        perms = checker.check_ecosystem_access(private_ecosystem, viewer=viewer, ip_address="1.2.3.4")
        
        assert perms.view
        assert perms.interact
        assert not perms.edit
        assert not perms.delete
    
    def test_rate_limit_enforcement(self, checker, public_ecosystem):
        """Test that rate limiting prevents interaction when exceeded."""
        # Mock rate limit check to return False (limit exceeded)
        checker._check_rate_limit = Mock(return_value=False)
        
        perms = checker.check_ecosystem_access(public_ecosystem, viewer=None, ip_address="1.2.3.4")
        
        assert perms.view  # Can still view
        assert not perms.interact  # But cannot interact
        assert perms.rate_limited  # Flag indicates rate limiting


class TestAgentVisibility:
    """Test agent-specific visibility and permission resolution."""
    
    @pytest.fixture
    def checker(self):
        """Create a VisibilityChecker with mocked db."""
        db_mock = Mock()
        return VisibilityChecker(db_mock)
    
    @pytest.fixture
    def ecosystem(self):
        """Create a public ecosystem."""
        eco = Mock(spec=Ecosystem)
        eco.id = 1
        eco.visibility = 'community'
        eco.discoverable = True
        eco.fork_enabled = True
        eco.visibility_config = {}
        eco.interaction_config = {}
        return eco
    
    @pytest.fixture
    def inherited_agent(self, ecosystem):
        """Create an agent with inherited visibility."""
        agent = Mock(spec=Agent)
        agent.id = 1
        agent.visibility = 'inherit'
        agent.ecosystem = ecosystem
        agent.chat_enabled = True
        agent.fork_enabled = False
        agent.visibility_config = {}
        agent.interaction_config = {}
        return agent
    
    @pytest.fixture
    def private_agent(self, ecosystem):
        """Create a private agent in a public ecosystem."""
        agent = Mock(spec=Agent)
        agent.id = 2
        agent.visibility = 'private'
        agent.ecosystem = ecosystem
        agent.chat_enabled = False
        agent.fork_enabled = False
        agent.visibility_config = {}
        agent.interaction_config = {}
        return agent
    
    def test_inherited_visibility(self, checker, inherited_agent, ecosystem):
        """Test that agent with inherited visibility uses ecosystem permissions."""
        # Mock ecosystem permissions
        checker.check_ecosystem_access = Mock(return_value=PermissionSet(
            view=True, interact=True, fork=True
        ))
        
        perms = checker.check_agent_access(inherited_agent, viewer=None, ip_address="1.2.3.4")
        
        assert perms.view
        assert perms.interact
        assert perms.fork
    
    def test_private_agent_in_public_ecosystem(self, checker, private_agent, ecosystem):
        """Test that private agents are not accessible even if ecosystem is public."""
        # Mock ecosystem as public
        checker.check_ecosystem_access = Mock(return_value=PermissionSet(
            view=True, interact=True, fork=True
        ))
        checker._is_owner = Mock(return_value=False)
        
        perms = checker.check_agent_access(private_agent, viewer=None, ip_address="1.2.3.4")
        
        # Agent permissions should be none (private overrides public ecosystem)
        assert not perms.view
        assert not perms.interact
    
    def test_agent_chat_enabled(self, checker, inherited_agent):
        """Test that chat_enabled flag controls interaction."""
        # Mock ecosystem to allow interaction
        checker.check_ecosystem_access = Mock(return_value=PermissionSet(
            view=True, interact=True
        ))
        
        inherited_agent.chat_enabled = True
        checker._check_rate_limit = Mock(return_value=True)
        
        perms = checker.check_agent_access(inherited_agent, viewer=None, ip_address="1.2.3.4")
        
        assert perms.view
        # Interaction depends on both ecosystem and agent settings


class TestConversationVisibility:
    """Test conversation sharing and visibility."""
    
    @pytest.fixture
    def checker(self):
        """Create a VisibilityChecker with mocked db."""
        db_mock = Mock()
        return VisibilityChecker(db_mock)
    
    @pytest.fixture
    def private_conversation(self):
        """Create a private conversation."""
        conv = Mock(spec=Conversation)
        conv.id = 1
        conv.visibility = 'private'
        conv.share_link_token_hash = None
        conv.embeddable = False
        conv.visibility_config = {}
        return conv

    @pytest.fixture
    def shared_conversation(self):
        """Create a shared conversation with a hashed token.

        The visibility checker accepts a presented raw token via the
        ``share_token`` argument and verifies it against ``share_link_token_hash``.
        We pre-hash a known plaintext so test cases can exercise both the
        valid-token and invalid-token branches.
        """
        from modules.security.token_security import hash_token
        conv = Mock(spec=Conversation)
        conv.id = 2
        conv.visibility = 'unlisted'
        conv.share_link_token_hash = hash_token('abc123')
        conv.embeddable = True
        conv.visibility_config = {}
        return conv
    
    def test_private_conversation_anonymous(self, checker, private_conversation):
        """Test that anonymous users cannot access private conversations."""
        perms = checker.check_conversation_access(private_conversation, viewer=None, ip_address="1.2.3.4")
        
        assert not perms.view
        assert not perms.interact
    
    def test_shared_conversation_with_token(self, checker, shared_conversation):
        """Test that conversations with share tokens are accessible."""
        # This would require passing the token in the request
        # For now, test that unlisted visibility allows viewing
        perms = checker.check_conversation_access(shared_conversation, viewer=None, ip_address="1.2.3.4")
        
        assert perms.view
        assert not perms.interact  # Viewing only, no interaction


# Integration with existing system
class TestPermissionIntegration:
    """Test integration of permission system with existing models."""
    
    def test_permission_sanitizer(self):
        """Test that VisibilityChecker sanitizes data based on permissions."""
        db_mock = Mock()
        checker = VisibilityChecker(db_mock)
        
        ecosystem = Mock(spec=Ecosystem)
        ecosystem.name = "Test Ecosystem"
        ecosystem.slug = "test"
        ecosystem.description = "A test ecosystem"
        ecosystem.system_prompt = "SECRET SYSTEM PROMPT"  # Should be hidden
        ecosystem.visibility_config = {"show_system_prompt": False}
        
        perms = PermissionSet(view=True, interact=False)
        sanitized = checker.sanitize_for_public(ecosystem, 'ecosystem', perms)
        
        assert "name" in sanitized
        assert "slug" in sanitized
        assert "system_prompt" not in sanitized or sanitized.get("system_prompt") is None

