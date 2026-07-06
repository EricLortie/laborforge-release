"""
Unit tests for OrganizationIdentityService.

Tests organization initialization, enrollment tokens, and membership verification.
"""

import pytest
from datetime import datetime, timezone, timedelta
from sqlalchemy.orm import Session
from unittest.mock import MagicMock, patch

from modules.models import (
    Ecosystem,
    OrganizationIdentity,
    EnvironmentEnrollment,
    EnrollmentToken,
    FederatedPeer,
)
from modules.services.organization_identity_service import (
    OrganizationIdentityService,
    OrganizationMembership,
    EnrollmentResult,
)
from modules.services.platform_instance_service import PlatformInstanceService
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
def admin_ecosystem(db: Session):
    """Ensure admin ecosystem exists for tests that need it."""
    # Check if admin ecosystem already exists
    admin_eco = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    if not admin_eco:
        admin_eco = Ecosystem(
            id=ADMIN_ECOSYSTEM_ID,
            name="Admin",
            slug="admin",
            description="Test admin ecosystem",
            is_active=True,
        )
        db.add(admin_eco)
        db.commit()
        db.refresh(admin_eco)
    yield admin_eco


@pytest.fixture
def clean_org_state(db: Session, admin_ecosystem):
    """Clean up any existing organization state before test."""
    db.query(EnrollmentToken).delete()
    db.query(EnvironmentEnrollment).delete()
    db.query(OrganizationIdentity).delete()
    # Clear linked environment flags from peers
    db.query(FederatedPeer).update({
        FederatedPeer.is_linked_environment: False,
        FederatedPeer.linked_org_id: None,
    })
    db.commit()
    yield
    # Cleanup after test
    db.query(EnrollmentToken).delete()
    db.query(EnvironmentEnrollment).delete()
    db.query(OrganizationIdentity).delete()
    db.commit()


@pytest.fixture
def org_service(db: Session):
    """Create an OrganizationIdentityService instance."""
    return OrganizationIdentityService(db)


@pytest.fixture
def platform_service(db: Session):
    """Create a PlatformInstanceService instance."""
    return PlatformInstanceService(db)


class TestOrganizationInitialization:
    """Tests for organization initialization."""

    def test_initialize_organization_success(self, db, org_service, clean_org_state):
        """Test successful organization initialization."""
        success, org, error = org_service.initialize_organization(
            org_id="test-org",
            display_name="Test Organization",
            domain="test.laborforge.io",
            environment_role="production",
            environment_name="Test Production",
        )

        assert success is True
        assert org is not None
        assert org.org_id == "test-org"
        assert org.display_name == "Test Organization"
        assert org.domain == "test.laborforge.io"
        assert org.is_root_instance is True
        assert org.our_env_role == "production"
        assert org.our_membership_signature is not None
        assert error is None

    def test_initialize_organization_already_exists(self, db, org_service, clean_org_state):
        """Test that initialization fails if org already exists."""
        # First initialization should succeed
        success1, _, _ = org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )
        assert success1 is True

        # Second initialization should fail
        success2, org2, error = org_service.initialize_organization(
            org_id="another-org",
            environment_role="production",
        )
        assert success2 is False
        assert org2 is None
        assert "already initialized" in error.lower()

    def test_initialize_organization_invalid_org_id(self, db, org_service, clean_org_state):
        """Test that initialization fails with invalid org_id."""
        # Too short
        success, org, error = org_service.initialize_organization(
            org_id="ab",
            environment_role="production",
        )
        assert success is False
        assert "invalid org_id" in error.lower()

        # Invalid characters
        success, org, error = org_service.initialize_organization(
            org_id="test@org",
            environment_role="production",
        )
        assert success is False
        assert "invalid org_id" in error.lower()

    def test_get_organization(self, db, org_service, clean_org_state):
        """Test retrieving organization info."""
        # Initially no org
        assert org_service.get_organization() is None

        # After initialization
        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )
        org = org_service.get_organization()
        assert org is not None
        assert org.org_id == "test-org"

    def test_is_organization_member(self, db, org_service, clean_org_state):
        """Test organization membership check."""
        assert org_service.is_organization_member() is False

        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )
        assert org_service.is_organization_member() is True

    def test_is_organization_root(self, db, org_service, clean_org_state):
        """Test root instance check."""
        assert org_service.is_organization_root() is False

        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )
        assert org_service.is_organization_root() is True


class TestEnrollmentTokens:
    """Tests for enrollment token management."""

    def test_create_enrollment_token_success(self, db, org_service, clean_org_state):
        """Test successful token creation."""
        # Initialize org first
        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )

        success, token, error = org_service.create_enrollment_token(
            intended_role="development",
            intended_name="Dev Environment",
            expires_in_hours=24,
            max_uses=1,
        )

        assert success is True
        assert token is not None
        assert token.startswith("lf_enroll_")
        assert error is None

    def test_create_enrollment_token_not_root(self, db, org_service, clean_org_state):
        """Test that non-root cannot create tokens."""
        # No org initialized
        success, token, error = org_service.create_enrollment_token(
            intended_role="development",
        )

        assert success is False
        assert token is None
        assert "no organization" in error.lower()

    def test_list_enrollment_tokens(self, db, org_service, clean_org_state):
        """Test listing enrollment tokens."""
        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )

        # Create some tokens
        org_service.create_enrollment_token(intended_role="development")
        org_service.create_enrollment_token(intended_role="staging")

        tokens = org_service.list_enrollment_tokens()
        assert len(tokens) == 2

    def test_revoke_enrollment_token(self, db, org_service, clean_org_state):
        """Test revoking an enrollment token."""
        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )

        # Create token
        org_service.create_enrollment_token(intended_role="development")
        tokens = org_service.list_enrollment_tokens()
        token_id = tokens[0].id

        # Revoke it
        result = org_service.revoke_enrollment_token(token_id)
        assert result is True

        # Should not appear in list anymore
        tokens = org_service.list_enrollment_tokens()
        assert len(tokens) == 0


class TestEnrollmentProcess:
    """Tests for the enrollment process."""

    def test_process_enrollment_request_success(self, db, org_service, clean_org_state, platform_service):
        """Test successful enrollment processing."""
        # Initialize org
        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )

        # Create token
        success, token_string, _ = org_service.create_enrollment_token(
            intended_role="development",
            intended_name="Dev Environment",
        )

        # Process enrollment
        result = org_service.process_enrollment_request(
            requesting_instance_id="test-instance-123",
            requesting_public_key_b64="test-public-key-b64",
            token_string=token_string,
            requested_name="My Dev Machine",
        )

        assert result.success is True
        assert result.membership is not None
        assert result.membership.org_id == "test-org"
        assert result.membership.environment_role == "development"
        assert result.error is None

    def test_process_enrollment_request_invalid_token(self, db, org_service, clean_org_state):
        """Test enrollment with invalid token."""
        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )

        result = org_service.process_enrollment_request(
            requesting_instance_id="test-instance-123",
            requesting_public_key_b64="test-public-key-b64",
            token_string="lf_enroll_invalid_token",
        )

        assert result.success is False
        assert result.error is not None

    def test_process_enrollment_request_already_enrolled(self, db, org_service, clean_org_state):
        """Test enrollment fails if instance already enrolled."""
        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )

        # Create token and enroll first time
        success, token_string, _ = org_service.create_enrollment_token(
            intended_role="development",
            max_uses=2,  # Allow multiple uses
        )

        result1 = org_service.process_enrollment_request(
            requesting_instance_id="test-instance-123",
            requesting_public_key_b64="test-public-key-b64",
            token_string=token_string,
        )
        assert result1.success is True

        # Try to enroll same instance again
        result2 = org_service.process_enrollment_request(
            requesting_instance_id="test-instance-123",
            requesting_public_key_b64="test-public-key-b64",
            token_string=token_string,
        )
        assert result2.success is False
        assert "already enrolled" in result2.error.lower()


class TestOrganizationBlock:
    """Tests for Instance Card organization block."""

    def test_get_organization_block_not_member(self, db, org_service, clean_org_state):
        """Test org block when not a member."""
        block = org_service.get_organization_block()
        assert block is None

    def test_get_organization_block_as_root(self, db, org_service, clean_org_state):
        """Test org block for root instance."""
        org_service.initialize_organization(
            org_id="test-org",
            display_name="Test Org",
            environment_role="production",
            environment_name="Production",
        )

        block = org_service.get_organization_block()
        assert block is not None
        assert block["org_id"] == "test-org"
        assert block["environment_role"] == "production"
        assert block["environment_name"] == "Production"
        assert block["org_signature"] is not None
        assert "linked_environments" in block  # Root includes linked envs


class TestMembershipVerification:
    """Tests for organization membership verification."""

    def test_verify_organization_membership_same_org(self, db, org_service, clean_org_state, platform_service):
        """Test verifying membership from same org."""
        # Initialize org
        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )

        # Get our own instance card (will have org block)
        instance_card = platform_service.get_instance_card()

        # Should verify as linked
        is_linked, env_role, error = org_service.verify_organization_membership(instance_card)
        assert is_linked is True
        assert env_role == "production"
        assert error is None

    def test_verify_organization_membership_no_org_block(self, db, org_service, clean_org_state):
        """Test verifying card without org block."""
        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )

        # Card without org block
        instance_card = {
            "instance_id": "other-instance",
            "public_key": "some-key",
        }

        is_linked, env_role, error = org_service.verify_organization_membership(instance_card)
        assert is_linked is False
        assert "no organization block" in error.lower()

    def test_should_auto_trust_linked_env(self, db, org_service, clean_org_state, platform_service):
        """Test auto-trust determination for linked environments."""
        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )

        instance_card = platform_service.get_instance_card()

        should_trust, permissions = org_service.should_auto_trust(instance_card)
        assert should_trust is True
        assert permissions.get("allow_agent_migration") is True
        assert permissions.get("allow_data_sync") is True


class TestEnvironmentManagement:
    """Tests for enrolled environment management."""

    def test_list_enrolled_environments(self, db, org_service, clean_org_state):
        """Test listing enrolled environments."""
        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )

        # Root should see itself
        envs = org_service.list_enrolled_environments()
        assert len(envs) == 1
        assert envs[0]["role"] == "production"
        assert envs[0]["is_current"] is True

    def test_revoke_environment(self, db, org_service, clean_org_state):
        """Test revoking an environment's enrollment."""
        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )

        # Create token and enroll another instance
        _, token_string, _ = org_service.create_enrollment_token(
            intended_role="development",
        )
        org_service.process_enrollment_request(
            requesting_instance_id="dev-instance-123",
            requesting_public_key_b64="dev-public-key",
            token_string=token_string,
        )

        # Should have 2 environments now
        envs = org_service.list_enrolled_environments()
        assert len(envs) == 2

        # Revoke the dev instance
        success, error = org_service.revoke_environment("dev-instance-123")
        assert success is True

        # Should only have 1 environment now
        envs = org_service.list_enrolled_environments()
        assert len(envs) == 1

    def test_cannot_revoke_self(self, db, org_service, clean_org_state):
        """Test that root cannot revoke itself."""
        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )

        org = org_service.get_organization()
        success, error = org_service.revoke_environment(org.our_instance_id)
        assert success is False
        assert "cannot revoke self" in error.lower()


class TestFederatedPeerIntegration:
    """Tests for FederatedPeer auto-trust integration."""

    def test_enrollment_creates_federated_peer(self, db, org_service, clean_org_state):
        """Test that processing enrollment creates a FederatedPeer on root."""
        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )

        # Create token and process enrollment
        _, token_string, _ = org_service.create_enrollment_token(
            intended_role="development",
            intended_name="Dev Environment",
        )

        result = org_service.process_enrollment_request(
            requesting_instance_id="dev-instance-456",
            requesting_public_key_b64="dev-public-key-456",
            token_string=token_string,
            requested_name="My Dev Machine",
        )

        assert result.success is True

        # Check that a FederatedPeer was created
        peer = db.query(FederatedPeer).filter(
            FederatedPeer.instance_id == "dev-instance-456"
        ).first()

        assert peer is not None
        assert peer.is_linked_environment is True
        assert peer.linked_org_id == "test-org"
        assert peer.linked_env_role == "development"
        assert peer.linked_env_name == "My Dev Machine"
        assert peer.trust_level == "trusted"
        assert peer.linked_allow_agent_migration is True
        assert peer.linked_allow_data_sync is True

    def test_enrollment_updates_existing_peer(self, db, org_service, clean_org_state):
        """Test that enrollment updates an existing FederatedPeer."""
        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )

        # Create an existing peer
        existing_peer = FederatedPeer(
            instance_id="dev-instance-789",
            base_url="https://dev.example.com",
            public_key="old-key",
            display_name="Old Name",
            trust_level="unknown",
            is_linked_environment=False,
        )
        db.add(existing_peer)
        db.commit()
        peer_id = existing_peer.id

        # Create token and process enrollment
        _, token_string, _ = org_service.create_enrollment_token(
            intended_role="staging",
        )

        result = org_service.process_enrollment_request(
            requesting_instance_id="dev-instance-789",
            requesting_public_key_b64="new-public-key",
            token_string=token_string,
        )

        assert result.success is True

        # Check that the existing peer was updated
        peer = db.query(FederatedPeer).filter(FederatedPeer.id == peer_id).first()
        assert peer is not None
        assert peer.is_linked_environment is True
        assert peer.linked_org_id == "test-org"
        assert peer.linked_env_role == "staging"
        assert peer.trust_level == "trusted"
        assert peer.public_key == "new-public-key"

    def test_update_peer_from_instance_card_linked(self, db, org_service, clean_org_state, platform_service):
        """Test updating/creating peer from Instance Card with org membership."""
        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )

        # Enroll another environment so we have a valid membership for it
        _, token_string, _ = org_service.create_enrollment_token(
            intended_role="staging",
        )
        result = org_service.process_enrollment_request(
            requesting_instance_id="staging-instance-card-test",
            requesting_public_key_b64="staging-public-key",
            token_string=token_string,
            requested_name="Staging Environment",
        )
        assert result.success is True

        # Build an instance card with valid org membership
        # (simulating what the staging instance would send)
        instance_card = {
            "instance_id": "staging-instance-card-test",
            "public_key": "staging-public-key",
            "base_url": "https://staging.example.com",
            "display_name": "Staging Environment",
            "organization": {
                "org_id": "test-org",
                "org_public_key": org_service.get_organization().public_key_b64,
                "environment_role": result.membership.environment_role,
                "environment_name": result.membership.environment_name,
                "enrolled_at": result.membership.enrolled_at.isoformat(),
                "enrolled_by_instance": result.membership.enrolled_by_instance_id,
                "org_signature": result.membership.signature_b64,
            }
        }

        # Delete the auto-created peer so we can test update_peer_from_instance_card
        db.query(FederatedPeer).filter(
            FederatedPeer.instance_id == "staging-instance-card-test"
        ).delete()
        db.commit()

        # Update peer from card
        success, peer, error = org_service.update_peer_from_instance_card(
            instance_card,
            auto_trust_if_linked=True,
        )

        assert success is True
        assert peer is not None
        assert peer.instance_id == "staging-instance-card-test"
        assert peer.is_linked_environment is True
        assert peer.trust_level == "trusted"
        assert peer.linked_org_id == "test-org"

    def test_update_peer_from_instance_card_not_linked(self, db, org_service, clean_org_state):
        """Test updating/creating peer from Instance Card without org membership."""
        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )

        # Card without org block
        instance_card = {
            "instance_id": "unlinked-instance",
            "public_key": "some-public-key",
            "base_url": "https://unlinked.example.com",
            "display_name": "Unlinked Instance",
        }

        # Update peer from card
        success, peer, error = org_service.update_peer_from_instance_card(
            instance_card,
            auto_trust_if_linked=True,
        )

        assert success is True
        assert peer is not None
        assert peer.instance_id == "unlinked-instance"
        assert peer.is_linked_environment is False
        assert peer.trust_level == "unknown"

    def test_revoke_environment_updates_peer(self, db, org_service, clean_org_state):
        """Test that revoking an environment updates the FederatedPeer."""
        org_service.initialize_organization(
            org_id="test-org",
            environment_role="production",
        )

        # Enroll an environment (creates peer)
        _, token_string, _ = org_service.create_enrollment_token(
            intended_role="development",
        )
        org_service.process_enrollment_request(
            requesting_instance_id="dev-to-revoke",
            requesting_public_key_b64="dev-key",
            token_string=token_string,
        )

        # Verify peer is trusted
        peer = db.query(FederatedPeer).filter(
            FederatedPeer.instance_id == "dev-to-revoke"
        ).first()
        assert peer.trust_level == "trusted"
        assert peer.is_linked_environment is True

        # Revoke the environment
        success, _ = org_service.revoke_environment("dev-to-revoke")
        assert success is True

        # Refresh and verify peer was updated
        db.refresh(peer)
        assert peer.trust_level == "unknown"
        assert peer.is_linked_environment is False
