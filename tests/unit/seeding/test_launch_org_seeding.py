from pathlib import Path
from uuid import uuid4

import pytest

from modules.api.access import require_ecosystem_admin_or_superuser
from modules.database import SessionLocal
from modules.models import (
    Ecosystem,
    EcosystemMembershipRole,
    OrgRole,
    OrgRoleAssignment,
    Team,
    TeamMembership,
    User,
    UserEcosystemMembership,
)
from modules.seed_org_roles import _seed_role_assignment
from modules.yaml_seeder import YAMLSeeder


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def _create_ecosystem(session, slug: str) -> Ecosystem:
    ecosystem = Ecosystem(
        name=slug.title(),
        slug=slug,
        description=f"Test ecosystem {slug}",
        is_active=True,
    )
    session.add(ecosystem)
    session.commit()
    session.refresh(ecosystem)
    return ecosystem


def _create_user(session, email: str, username: str, *, is_superuser: bool = False) -> User:
    user = User(
        email=email,
        username=username,
        is_active=True,
        is_superuser=is_superuser,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def test_seed_role_assignment_accepts_user_email(db):
    suffix = uuid4().hex[:8]
    ecosystem = _create_ecosystem(db, f"seed-eco-{suffix}")
    user = _create_user(db, f"user-{suffix}@example.com", f"user_{suffix}")
    db.add(
        UserEcosystemMembership(
            user_id=user.id,
            ecosystem_id=ecosystem.id,
            role="member",
        )
    )
    role = OrgRole(
        slug=f"primary-contact-{suffix}",
        display_name="Primary Contact",
        description="Test role",
        scope="ecosystem",
        temporal_layer="strategic",
        authority_config={},
        routing_config={},
        required_jobs=[],
        visibility="ecosystem",
        is_system=True,
        is_active=True,
    )
    db.add(role)
    db.commit()
    db.refresh(role)

    results = {"assignments_created": 0}
    _seed_role_assignment(
        db,
        role,
        {
            "ecosystem_slug": ecosystem.slug,
            "user_email": user.email,
            "assignment_type": "primary",
        },
        results,
    )

    assignment = (
        db.query(OrgRoleAssignment)
        .filter(
            OrgRoleAssignment.ecosystem_id == ecosystem.id,
            OrgRoleAssignment.user_id == user.id,
        )
        .first()
    )
    assert assignment is not None
    assert assignment.agent_id is None
    assert results["assignments_created"] == 1


def test_seeded_user_affiliations_apply_membership_roles_org_roles_and_team_memberships(db):
    suffix = uuid4().hex[:8]
    ecosystem = _create_ecosystem(db, f"launch-eco-{suffix}")
    user = _create_user(db, f"human-{suffix}@example.com", f"human_{suffix}")

    membership = UserEcosystemMembership(
        user_id=user.id,
        ecosystem_id=ecosystem.id,
        role="member",
    )
    db.add(membership)

    membership_role = EcosystemMembershipRole(
        slug=f"principal-{suffix}",
        display_name="Principal",
        description="Test role",
        access_tier="admin",
        ecosystem_id=ecosystem.id,
        is_system=False,
        is_active=True,
    )
    db.add(membership_role)

    org_role = OrgRole(
        slug=f"creative-{suffix}",
        display_name="Creative",
        description="Creative lead",
        scope="ecosystem",
        temporal_layer="tactical",
        authority_config={},
        routing_config={},
        required_jobs=[],
        visibility="ecosystem",
        is_system=True,
        is_active=True,
    )
    db.add(org_role)

    team = Team(
        ecosystem_id=ecosystem.id,
        slug=f"editorial-{suffix}",
        display_name="Editorial",
        description="Editorial team",
        team_type="team",
    )
    db.add(team)
    db.commit()

    seeder = YAMLSeeder(Path("imports"))
    seeder.db.close()
    seeder.db = db

    apply_affiliations = getattr(seeder, "_apply_seeded_user_affiliations")
    result = apply_affiliations(
        [
            {
                "email": user.email,
                "ecosystem_name": ecosystem.slug,
                "membership_role_slug": membership_role.slug,
                "org_role_assignments": [
                    {
                        "role_slug": org_role.slug,
                        "assignment_type": "backup",
                        "priority": -1,
                    }
                ],
                "team_memberships": [
                    {
                        "team_slug": team.slug,
                        "role": "member",
                    }
                ],
            }
        ]
    )

    db.refresh(membership)
    assert membership.membership_role_id == membership_role.id
    assert membership.role == "admin"

    org_assignment = (
        db.query(OrgRoleAssignment)
        .filter(
            OrgRoleAssignment.ecosystem_id == ecosystem.id,
            OrgRoleAssignment.user_id == user.id,
        )
        .first()
    )
    assert org_assignment is not None
    assert org_assignment.assignment_type == "backup"

    team_membership = (
        db.query(TeamMembership)
        .filter(
            TeamMembership.team_id == team.id,
            TeamMembership.user_id == user.id,
        )
        .first()
    )
    assert team_membership is not None
    assert team_membership.membership_role == "member"

    assert result["membership_roles_applied"] == 1
    assert result["org_role_assignments_applied"] == 1
    assert result["team_memberships_applied"] == 1


def test_access_helpers_use_effective_access_tier(db):
    suffix = uuid4().hex[:8]
    ecosystem = _create_ecosystem(db, f"access-eco-{suffix}")
    user = _create_user(db, f"adminish-{suffix}@example.com", f"adminish_{suffix}")

    membership_role = EcosystemMembershipRole(
        slug=f"steward-{suffix}",
        display_name="Steward",
        description="Admin-like role",
        access_tier="admin",
        ecosystem_id=ecosystem.id,
        is_system=False,
        is_active=True,
    )
    db.add(membership_role)
    db.commit()
    db.refresh(membership_role)

    membership = UserEcosystemMembership(
        user_id=user.id,
        ecosystem_id=ecosystem.id,
        role="member",
        membership_role_id=membership_role.id,
    )
    db.add(membership)
    db.commit()

    resolved_membership = require_ecosystem_admin_or_superuser(db, user, ecosystem.id)
    assert resolved_membership is not None
    assert resolved_membership.effective_access_tier == "admin"


def test_apply_seeded_user_affiliations_from_config_uses_imported_users(db, monkeypatch):
    seeder = YAMLSeeder(Path("imports"))
    seeder.db.close()
    seeder.db = db

    imported_users = [
        {
            "email": "human@example.com",
            "ecosystem_name": "demo",
        }
    ]

    monkeypatch.setattr(
        seeder.importer,
        "import_all",
        lambda ecosystem_slugs=None: {"users": imported_users, "ecosystems": []},
    )

    applied_payloads = []

    def _capture(users_data):
        applied_payloads.append(users_data)
        return {
            "membership_roles_applied": 0,
            "org_role_assignments_applied": len(users_data),
            "team_memberships_applied": 0,
        }

    monkeypatch.setattr(seeder, "_apply_seeded_user_affiliations", _capture)

    result = seeder.apply_seeded_user_affiliations_from_config(["demo"])

    assert applied_payloads == [imported_users]
    assert result["org_role_assignments_applied"] == 1
