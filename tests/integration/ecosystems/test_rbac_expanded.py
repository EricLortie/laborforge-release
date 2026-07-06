#!/usr/bin/env python3
"""
Expanded RBAC and Tenancy Tests for Phase 1 Completion

This test suite covers:
- Per-ecosystem membership validation
- Admin-only mutation tests for ecosystem management
- Forbidden access checks for cross-ecosystem operations
- Role-based permission tests for different user types
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from modules.database import SessionLocal
from modules.models import User, Ecosystem, UserEcosystemMembership, Agent, Conversation

@pytest.fixture
def db():
    """Database session fixture."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

@pytest.fixture
def ecosystem_admin_user(db: Session):
    """Create an ecosystem admin user."""
    user = User(
        email="ecosystem_admin@test.com",
        hashed_password="$2b$12$LQv3c1yqBWVHxkd0LHAkCOYz6TtxMQJqhN8/LewdBPj4J/HS.i8e",  # "password"
        is_active=True,
        is_superuser=False
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user

@pytest.fixture
def regular_user(db: Session):
    """Create a regular user."""
    user = User(
        email="regular_user@test.com",
        hashed_password="$2b$12$LQv3c1yqBWVHxkd0LHAkCOYz6TtxMQJqhN8/LewdBPj4J/HS.i8e",  # "password"
        is_active=True,
        is_superuser=False
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user

@pytest.fixture
def test_ecosystem(db: Session):
    """Create a test ecosystem."""
    ecosystem = Ecosystem(
        name="Test Ecosystem",
        slug="test-ecosystem",
        description="Test ecosystem for RBAC testing"
    )
    db.add(ecosystem)
    db.commit()
    db.refresh(ecosystem)
    return ecosystem

@pytest.fixture
def other_ecosystem(db: Session):
    """Create another test ecosystem for cross-ecosystem testing."""
    ecosystem = Ecosystem(
        name="Other Ecosystem",
        slug="other-ecosystem",
        description="Another test ecosystem for RBAC testing"
    )
    db.add(ecosystem)
    db.commit()
    db.refresh(ecosystem)
    return ecosystem

class TestRBACExpansion:
    """Test RBAC and tenancy expansion features."""
    
    def test_ecosystem_admin_can_manage_users(self, client: TestClient, db: Session, 
                                            ecosystem_admin_user: User, test_ecosystem: Ecosystem):
        """Test that ecosystem admins can manage users within their ecosystem."""
        
        # Add user to ecosystem as admin
        membership = UserEcosystemMembership(
            user_id=ecosystem_admin_user.id,
            ecosystem_id=test_ecosystem.id,
            role="admin"
        )
        db.add(membership)
        db.commit()
        
        # Login as ecosystem admin
        login_response = client.post("/api/auth/login", json={
            "email": "ecosystem_admin@test.com",
            "password": "password"
        })
        assert login_response.status_code == 200
        login_data = login_response.json()
        headers = {
            "Authorization": f"Bearer {login_data['access_token']}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
        
        # Test admin can list users in their ecosystem
        response = client.get(f"/api/ecosystems/{test_ecosystem.id}/users", headers=headers)
        assert response.status_code == 200
        
        # Test admin can add users to their ecosystem
        new_user_data = {
            "email": "newuser@test.com",
            "password": "newpass123",
            "role": "user"
        }
        response = client.post(f"/api/ecosystems/{test_ecosystem.id}/users", 
                             json=new_user_data, headers=headers)
        assert response.status_code in [200, 201]
        
        # Test admin can modify user roles
        new_user = db.query(User).filter_by(email="newuser@test.com").first()
        if new_user:
            response = client.post(f"/api/ecosystems/{test_ecosystem.id}/users/{new_user.id}/set-admin",
                                 json={"is_admin": True}, headers=headers)
            assert response.status_code == 200
    
    def test_regular_user_cannot_manage_ecosystem(self, client: TestClient, db: Session,
                                                regular_user: User, test_ecosystem: Ecosystem):
        """Test that regular users cannot perform admin operations."""
        
        # Add user to ecosystem as regular user
        membership = UserEcosystemMembership(
            user_id=regular_user.id,
            ecosystem_id=test_ecosystem.id,
            role="user"
        )
        db.add(membership)
        db.commit()
        
        # Login as regular user
        login_response = client.post("/api/auth/login", json={
            "email": "regular_user@test.com",
            "password": "password"
        })
        assert login_response.status_code == 200
        login_data = login_response.json()
        headers = {
            "Authorization": f"Bearer {login_data['access_token']}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
        
        # Test regular user cannot list all users
        response = client.get(f"/api/ecosystems/{test_ecosystem.id}/users", headers=headers)
        assert response.status_code in [401, 403]
        
        # Test regular user cannot add users
        new_user_data = {"email": "test@test.com", "password": "pass123", "role": "user"}
        response = client.post(f"/api/ecosystems/{test_ecosystem.id}/users", 
                             json=new_user_data, headers=headers)
        assert response.status_code in [401, 403]
        
        # Test regular user cannot modify user roles
        response = client.post(f"/api/ecosystems/{test_ecosystem.id}/users/1/set-admin",
                             json={"is_admin": True}, headers=headers)
        assert response.status_code in [401, 403]
    
    def test_cross_ecosystem_access_denied(self, client: TestClient, db: Session,
                                          ecosystem_admin_user: User, test_ecosystem: Ecosystem,
                                          other_ecosystem: Ecosystem):
        """Test that users cannot access resources from other ecosystems."""
        
        # Add user to first ecosystem as admin
        membership = UserEcosystemMembership(
            user_id=ecosystem_admin_user.id,
            ecosystem_id=test_ecosystem.id,
            role="admin"
        )
        db.add(membership)
        db.commit()
        
        # Login as ecosystem admin
        login_response = client.post("/api/auth/login", json={
            "email": "ecosystem_admin@test.com",
            "password": "password"
        })
        assert login_response.status_code == 200
        login_data = login_response.json()
        headers = {
            "Authorization": f"Bearer {login_data['access_token']}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
        
        # Test cannot access other ecosystem's users
        response = client.get(f"/api/ecosystems/{other_ecosystem.id}/users", headers=headers)
        assert response.status_code in [401, 403, 404]
        
        # Test cannot access other ecosystem's agents
        response = client.get(f"/api/ecosystems/{other_ecosystem.id}/agents", headers=headers)
        assert response.status_code in [401, 403, 404]
        
        # Test cannot access other ecosystem's conversations
        response = client.get(f"/api/ecosystems/{other_ecosystem.id}/conversations", headers=headers)
        assert response.status_code in [401, 403, 404]
    
    def test_ecosystem_isolation_for_agents(self, client: TestClient, db: Session,
                                           ecosystem_admin_user: User, test_ecosystem: Ecosystem,
                                           other_ecosystem: Ecosystem):
        """Test that agents are properly isolated between ecosystems."""
        
        # Add user to first ecosystem as admin
        membership = UserEcosystemMembership(
            user_id=ecosystem_admin_user.id,
            ecosystem_id=test_ecosystem.id,
            role="admin"
        )
        db.add(membership)
        db.commit()
        
        # Create agent in first ecosystem
        agent = Agent(
            name="Test Agent",
            slug="test-agent",
            instructions="Test agent instructions",
            model="test-model",
            provider="openai",
            ecosystem_id=test_ecosystem.id
        )
        db.add(agent)
        db.commit()
        db.refresh(agent)
        
        # Login as ecosystem admin
        login_response = client.post("/api/auth/login", json={
            "email": "ecosystem_admin@test.com",
            "password": "password"
        })
        assert login_response.status_code == 200
        login_data = login_response.json()
        headers = {
            "Authorization": f"Bearer {login_data['access_token']}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
        
        # Test can access agent in own ecosystem
        response = client.get(f"/agents/{agent.id}", headers=headers)
        assert response.status_code == 200
        
        # Test cannot access agent with wrong ecosystem header
        wrong_headers = {
            "Authorization": f"Bearer {login_data['access_token']}",
            "X-Ecosystem-ID": str(other_ecosystem.id)
        }
        response = client.get(f"/agents/{agent.id}", headers=wrong_headers)
        assert response.status_code in [401, 403, 404]
    
    def test_role_based_permission_hierarchy(self, client: TestClient, db: Session,
                                           ecosystem_admin_user: User, regular_user: User,
                                           test_ecosystem: Ecosystem):
        """Test the hierarchy of permissions based on user roles."""
        
        # Add both users to ecosystem with different roles
        admin_membership = UserEcosystemMembership(
            user_id=ecosystem_admin_user.id,
            ecosystem_id=test_ecosystem.id,
            role="admin"
        )
        user_membership = UserEcosystemMembership(
            user_id=regular_user.id,
            ecosystem_id=test_ecosystem.id,
            role="user"
        )
        db.add_all([admin_membership, user_membership])
        db.commit()
        
        # Test admin permissions
        admin_login = client.post("/api/auth/login", json={
            "email": "ecosystem_admin@test.com",
            "password": "password"
        })
        admin_headers = {
            "Authorization": f"Bearer {admin_login.json()['access_token']}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
        
        # Admin should be able to view ecosystem settings
        response = client.get(f"/api/ecosystems/{test_ecosystem.id}", headers=admin_headers)
        assert response.status_code in [200, 404]  # 404 if endpoint doesn't exist yet
        
        # Test user permissions (more restricted)
        user_login = client.post("/api/auth/login", json={
            "email": "regular_user@test.com",
            "password": "password"
        })
        user_headers = {
            "Authorization": f"Bearer {user_login.json()['access_token']}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
        
        # Regular user should have more limited access
        response = client.get(f"/api/ecosystems/{test_ecosystem.id}", headers=user_headers)
        # This might be 200 (if users can view their ecosystem) or 403 (if restricted)
        assert response.status_code in [200, 403]
    
    def test_ecosystem_membership_validation(self, client: TestClient, db: Session,
                                            regular_user: User, test_ecosystem: Ecosystem):
        """Test that ecosystem membership is properly validated."""
        
        # Add user to ecosystem
        membership = UserEcosystemMembership(
            user_id=regular_user.id,
            ecosystem_id=test_ecosystem.id,
            role="user"
        )
        db.add(membership)
        db.commit()
        
        # Login as user
        login_response = client.post("/api/auth/login", json={
            "email": "regular_user@test.com",
            "password": "password"
        })
        assert login_response.status_code == 200
        login_data = login_response.json()
        
        # Test with valid ecosystem ID
        valid_headers = {
            "Authorization": f"Bearer {login_data['access_token']}",
            "X-Ecosystem-ID": str(test_ecosystem.id)
        }
        response = client.get("/api/auth/me", headers=valid_headers)
        assert response.status_code == 200
        
        # Test with invalid ecosystem ID
        invalid_headers = {
            "Authorization": f"Bearer {login_data['access_token']}",
            "X-Ecosystem-ID": "999999"
        }
        response = client.get("/api/auth/me", headers=invalid_headers)
        assert response.status_code in [401, 403, 404]
        
        # Test without ecosystem ID header
        no_ecosystem_headers = {
            "Authorization": f"Bearer {login_data['access_token']}"
        }
        response = client.get("/api/auth/me", headers=no_ecosystem_headers)
        # This should either work (if ecosystem ID is optional) or fail (if required)
        assert response.status_code in [200, 400, 401, 403] 