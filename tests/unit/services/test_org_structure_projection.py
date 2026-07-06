from uuid import uuid4

import pytest

from modules.database import SessionLocal
from modules.models import (
    Ecosystem,
    OrgRole,
    OrgRoleAssignment,
    OrgRoleInstall,
    Team,
    User,
)
from modules.services.org_structure_service import OrgStructureService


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


def _create_user(session, suffix: str) -> User:
    user = User(
        email=f"user-{suffix}@example.com",
        username=f"user_{suffix}",
        is_active=True,
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _create_role(session, suffix: str, slug: str) -> OrgRole:
    role = OrgRole(
        slug=f"{slug}-{suffix}",
        display_name=slug.replace("-", " ").title(),
        description="Projection test role",
        scope="ecosystem",
        temporal_layer="tactical",
        authority_config={},
        routing_config={},
        required_jobs=[],
        visibility="ecosystem",
        is_system=False,
        is_active=True,
    )
    session.add(role)
    session.commit()
    session.refresh(role)
    return role


def test_org_projection_uses_shared_role_semantics_and_excludes_team_scoped_installs(db):
    suffix = uuid4().hex[:8]
    ecosystem = _create_ecosystem(db, f"projection-eco-{suffix}")
    user = _create_user(db, suffix)
    covered_role = _create_role(db, suffix, "covered-role")
    understaffed_role = _create_role(db, suffix, "understaffed-role")
    team_only_role = _create_role(db, suffix, "team-role")

    covered_install = OrgRoleInstall(ecosystem_id=ecosystem.id, role_id=covered_role.id, status="active")
    understaffed_install = OrgRoleInstall(ecosystem_id=ecosystem.id, role_id=understaffed_role.id, status="active")
    db.add_all([covered_install, understaffed_install])
    db.commit()
    db.refresh(covered_install)
    db.refresh(understaffed_install)

    team = Team(
        ecosystem_id=ecosystem.id,
        slug=f"ops-{suffix}",
        display_name="Ops",
        description="Ops team",
        team_type="team",
    )
    db.add(team)
    db.commit()
    db.refresh(team)

    team_install = OrgRoleInstall(
        ecosystem_id=ecosystem.id,
        role_id=team_only_role.id,
        team_id=team.id,
        status="active",
    )
    db.add(team_install)
    db.commit()
    db.refresh(team_install)

    db.add_all(
        [
            OrgRoleAssignment(
                user_id=user.id,
                role_install_id=covered_install.id,
                ecosystem_id=ecosystem.id,
                assignment_type="primary",
                is_active=True,
            ),
            OrgRoleAssignment(
                user_id=user.id,
                role_install_id=understaffed_install.id,
                ecosystem_id=ecosystem.id,
                assignment_type="backup",
                is_active=True,
            ),
            OrgRoleAssignment(
                user_id=user.id,
                role_install_id=team_install.id,
                ecosystem_id=ecosystem.id,
                assignment_type="primary",
                is_active=True,
            ),
        ]
    )
    db.commit()

    projection = OrgStructureService(db, ecosystem.id).get_org_projection()

    assert projection["stats"]["total_roles"] == 2
    assert projection["stats"]["filled_count"] == 1
    assert projection["stats"]["covered_count"] == 2
    assert projection["stats"]["understaffed_count"] == 1
    assert projection["stats"]["vacant_count"] == 0

    statuses = {role["slug"]: role["status"] for role in projection["roles"]}
    assert statuses[covered_role.slug] == "covered"
    assert statuses[understaffed_role.slug] == "understaffed"
    assert team_only_role.slug not in statuses


def test_platform_org_metrics_use_same_staffing_semantics(db):
    suffix = uuid4().hex[:8]
    ecosystem = _create_ecosystem(db, f"projection-metrics-{suffix}")
    user = _create_user(db, suffix)
    filled_role = _create_role(db, suffix, "filled-role")
    understaffed_role = _create_role(db, suffix, "backup-only-role")

    filled_install = OrgRoleInstall(ecosystem_id=ecosystem.id, role_id=filled_role.id, status="active")
    understaffed_install = OrgRoleInstall(ecosystem_id=ecosystem.id, role_id=understaffed_role.id, status="active")
    db.add_all([filled_install, understaffed_install])
    db.commit()
    db.refresh(filled_install)
    db.refresh(understaffed_install)

    db.add_all(
        [
            OrgRoleAssignment(
                user_id=user.id,
                role_install_id=filled_install.id,
                ecosystem_id=ecosystem.id,
                assignment_type="primary",
                is_active=True,
            ),
            OrgRoleAssignment(
                user_id=user.id,
                role_install_id=understaffed_install.id,
                ecosystem_id=ecosystem.id,
                assignment_type="backup",
                is_active=True,
            ),
        ]
    )
    db.commit()

    metrics = OrgStructureService(db).get_platform_org_metrics()

    assert metrics["org_role_installs"] >= 2
    assert metrics["org_filled_roles"] >= 1
    assert metrics["org_covered_roles"] >= 2
    assert metrics["org_understaffed_roles"] >= 1
