from datetime import datetime, timezone
import uuid

import pytest
from sqlalchemy import text


@pytest.fixture()
def db():
    from modules.database import SessionLocal

    session = SessionLocal()
    try:
        _cleanup_resolution_fixtures(session)
        yield session
        session.rollback()
    finally:
        _cleanup_resolution_fixtures(session)
        session.close()


def _slug(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _cleanup_resolution_fixtures(db) -> None:
    """Remove rows from this test file if schema isolation is unavailable."""
    try:
        ids = tuple(
            row[0]
            for row in db.execute(
                text("SELECT id FROM ecosystems WHERE slug LIKE :prefix"),
                {"prefix": "resolution-%"},
            ).fetchall()
        )
        if not ids:
            db.rollback()
            return

        params = {"ids": ids}
        statements = [
            "DELETE FROM report_generations WHERE ecosystem_id IN :ids OR content_id IN (SELECT id FROM content WHERE ecosystem_id IN :ids)",
            "DELETE FROM tasks WHERE ecosystem_id IN :ids OR target_agent_id IN (SELECT id FROM agents WHERE ecosystem_id IN :ids) OR created_by_agent_id IN (SELECT id FROM agents WHERE ecosystem_id IN :ids)",
            "DELETE FROM content WHERE ecosystem_id IN :ids OR agent_id IN (SELECT id FROM agents WHERE ecosystem_id IN :ids) OR created_by_agent_id IN (SELECT id FROM agents WHERE ecosystem_id IN :ids)",
            "DELETE FROM agent_job_assignments WHERE job_install_id IN (SELECT ji.id FROM job_installs ji JOIN job_releases jr ON jr.id = ji.release_id JOIN job_templates jt ON jt.id = jr.template_id WHERE jt.owner_ecosystem_id IN :ids)",
            "DELETE FROM agent_job_assignments WHERE agent_id IN (SELECT id FROM agents WHERE ecosystem_id IN :ids)",
            "DELETE FROM agent_job_assignments WHERE team_id IN (SELECT id FROM teams WHERE ecosystem_id IN :ids)",
            "DELETE FROM agent_job_assignments WHERE org_role_id IN (SELECT id FROM org_roles WHERE owner_ecosystem_id IN :ids)",
            "DELETE FROM org_role_assignments WHERE ecosystem_id IN :ids OR role_install_id IN (SELECT id FROM org_role_installs WHERE ecosystem_id IN :ids)",
            "DELETE FROM org_role_installs WHERE ecosystem_id IN :ids OR role_id IN (SELECT id FROM org_roles WHERE owner_ecosystem_id IN :ids)",
            "DELETE FROM team_memberships WHERE team_id IN (SELECT id FROM teams WHERE ecosystem_id IN :ids) OR agent_id IN (SELECT id FROM agents WHERE ecosystem_id IN :ids)",
            "DELETE FROM teams WHERE ecosystem_id IN :ids",
            "DELETE FROM job_installs WHERE ecosystem_id IN :ids",
            "DELETE FROM job_releases WHERE template_id IN (SELECT id FROM job_templates WHERE owner_ecosystem_id IN :ids)",
            "DELETE FROM job_templates WHERE owner_ecosystem_id IN :ids",
            "DELETE FROM org_roles WHERE owner_ecosystem_id IN :ids",
            "DELETE FROM agents WHERE ecosystem_id IN :ids",
            "DELETE FROM ecosystems WHERE id IN :ids",
        ]
        for stmt in statements:
            db.execute(text(stmt), params)
        db.commit()
    except Exception:
        db.rollback()
        raise


def _create_job_stack(db, ecosystem, slug: str, *, tool_name: str, scheduled: bool = False):
    from modules.models import JobInstall, JobRelease, JobTemplate

    template = JobTemplate(
        owner_ecosystem_id=ecosystem.id,
        slug=slug,
        display_name=slug.replace("-", " ").title(),
        description=f"Job {slug}",
        visibility="system",
        assignability="any_agent",
        is_published=True,
        mcp_requirements={"requirements": []},
        tool_policy={"always_include": [tool_name], "always_exclude": [], "fallback_to_all": False},
        workflow_policy={"always_include": [], "always_exclude": [], "categories_allowed": []},
    )
    db.add(template)
    db.flush()

    manifest = {
        "template": {"slug": slug},
        "tool_policy": template.tool_policy,
        "mcp_requirements": template.mcp_requirements,
        "workflow_policy": template.workflow_policy,
        "scheduled_tasks": [],
    }
    if scheduled:
        manifest["scheduled_tasks"] = [
            {
                "key": "every_minute",
                "display_name": "Every minute",
                "description": "Test schedule",
                "prompt": "Do scheduled work.",
                "enabled": True,
                "cadence": {"interval_minutes": 1},
                "delivery": {"dedupe_window_minutes": 1},
            }
        ]

    release = JobRelease(template_id=template.id, version="1.0.0", manifest_json=manifest)
    db.add(release)
    db.flush()

    install = JobInstall(ecosystem_id=ecosystem.id, release_id=release.id, status="installed")
    db.add(install)
    db.flush()
    return template, release, install


def _create_resolution_fixture(db):
    from modules.models import (
        Agent,
        AgentJobAssignment,
        Ecosystem,
        OrgRole,
        OrgRoleAssignment,
        OrgRoleInstall,
        Team,
        TeamMembership,
    )

    ecosystem = Ecosystem(name=_slug("Resolution Ecosystem"), slug=_slug("resolution"), is_active=True)
    db.add(ecosystem)
    db.flush()

    agent = Agent(slug=_slug("agent"), name="Resolution Agent", ecosystem_id=ecosystem.id, enabled=True)
    direct_agent = Agent(slug=_slug("direct"), name="Direct Agent", ecosystem_id=ecosystem.id, enabled=True)
    team_agent = Agent(slug=_slug("team"), name="Team Agent", ecosystem_id=ecosystem.id, enabled=True)
    parent_team_agent = Agent(slug=_slug("parent-team"), name="Parent Team Agent", ecosystem_id=ecosystem.id, enabled=True)
    role_agent = Agent(slug=_slug("role"), name="Role Agent", ecosystem_id=ecosystem.id, enabled=True)
    db.add_all([agent, direct_agent, team_agent, parent_team_agent, role_agent])
    db.flush()

    direct_template, _, direct_install = _create_job_stack(db, ecosystem, _slug("direct-job"), tool_name="direct_tool")
    team_template, _, team_install = _create_job_stack(db, ecosystem, _slug("team-job"), tool_name="team_tool")
    parent_template, _, parent_install = _create_job_stack(db, ecosystem, _slug("parent-job"), tool_name="parent_tool")
    role_template, _, role_install = _create_job_stack(db, ecosystem, _slug("role-job"), tool_name="role_tool", scheduled=True)

    parent_team = Team(slug=_slug("parent"), display_name="Parent", ecosystem_id=ecosystem.id, is_active=True)
    child_team = Team(slug=_slug("child"), display_name="Child", ecosystem_id=ecosystem.id, parent_team=parent_team, is_active=True)
    db.add_all([parent_team, child_team])
    db.flush()
    db.add_all([
        TeamMembership(team_id=child_team.id, agent_id=agent.id, is_active=True),
        TeamMembership(team_id=child_team.id, agent_id=parent_team_agent.id, is_active=True),
        TeamMembership(team_id=parent_team.id, agent_id=team_agent.id, is_active=True),
    ])

    role = OrgRole(
        owner_ecosystem_id=ecosystem.id,
        slug=_slug("role"),
        display_name="Role",
        scope="ecosystem",
        visibility="system",
    )
    db.add(role)
    db.flush()
    role_install_row = OrgRoleInstall(ecosystem_id=ecosystem.id, role_id=role.id, status="active")
    db.add(role_install_row)
    db.flush()
    db.add_all([
        OrgRoleAssignment(agent_id=agent.id, role_install_id=role_install_row.id, ecosystem_id=ecosystem.id, is_active=True),
        OrgRoleAssignment(agent_id=role_agent.id, role_install_id=role_install_row.id, ecosystem_id=ecosystem.id, is_active=True),
    ])

    db.add_all([
        AgentJobAssignment(agent_id=agent.id, job_install_id=direct_install.id, stack_order=10, is_active=True),
        AgentJobAssignment(agent_id=agent.id, job_install_id=team_install.id, stack_order=11, is_active=True),
        AgentJobAssignment(agent_id=direct_agent.id, job_install_id=direct_install.id, stack_order=0, is_active=True),
        AgentJobAssignment(team_id=child_team.id, job_install_id=team_install.id, stack_order=0, is_active=True),
        AgentJobAssignment(team_id=parent_team.id, job_install_id=parent_install.id, stack_order=0, is_active=True),
        AgentJobAssignment(org_role_id=role.id, job_install_id=role_install.id, stack_order=0, is_active=True),
    ])
    db.commit()

    return {
        "ecosystem": ecosystem,
        "agent": agent,
        "direct_agent": direct_agent,
        "team_agent": team_agent,
        "parent_team_agent": parent_team_agent,
        "role_agent": role_agent,
        "templates": {
            "direct": direct_template,
            "team": team_template,
            "parent": parent_template,
            "role": role_template,
        },
        "installs": {
            "direct": direct_install,
            "team": team_install,
            "parent": parent_install,
            "role": role_install,
        },
    }


def test_effective_job_assignments_include_direct_team_parent_team_and_role(db):
    from modules.tools.effective_tool_policy import (
        get_effective_agent_ids_for_job_install,
        get_effective_job_assignments,
    )

    fx = _create_resolution_fixture(db)

    assignments = get_effective_job_assignments(db, fx["agent"])
    install_ids = [assignment.job_install_id for assignment in assignments]

    assert install_ids == [
        fx["installs"]["role"].id,
        fx["installs"]["team"].id,
        fx["installs"]["parent"].id,
        fx["installs"]["direct"].id,
    ]
    assert len(install_ids) == len(set(install_ids))
    team_assignment = next(
        assignment
        for assignment in assignments
        if assignment.job_install_id == fx["installs"]["team"].id
    )
    assert team_assignment.agent_id == fx["agent"].id

    assert get_effective_agent_ids_for_job_install(db, job_install_id=fx["installs"]["direct"].id) == [
        fx["agent"].id,
        fx["direct_agent"].id,
    ]
    assert get_effective_agent_ids_for_job_install(db, job_install_id=fx["installs"]["team"].id) == [
        fx["agent"].id,
        fx["parent_team_agent"].id,
    ]
    assert get_effective_agent_ids_for_job_install(db, job_install_id=fx["installs"]["parent"].id) == [
        fx["agent"].id,
        fx["team_agent"].id,
        fx["parent_team_agent"].id,
    ]
    assert get_effective_agent_ids_for_job_install(db, job_install_id=fx["installs"]["role"].id) == [
        fx["agent"].id,
        fx["role_agent"].id,
    ]


def test_graph_runtime_job_policy_uses_inherited_assignments(db):
    from modules.conversations.graph_factory import _resolve_job_stack_tool_policy

    fx = _create_resolution_fixture(db)

    policy = _resolve_job_stack_tool_policy(db, fx["agent"], fx["ecosystem"].id)

    assert "direct_tool" in policy["job_always_include"]
    assert "team_tool" in policy["job_always_include"]
    assert "parent_tool" in policy["job_always_include"]
    assert "role_tool" in policy["job_always_include"]


def test_scheduler_fans_out_to_effective_assignment_holders(db):
    from modules.jobs.scheduling import run_job_schedule_runner
    from modules.models import Task

    fx = _create_resolution_fixture(db)

    result = run_job_schedule_runner(
        db,
        ecosystem_id=fx["ecosystem"].id,
        now=datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc),
    )

    assert result["tasks_created"] == 2
    target_agent_ids = {
        task.target_agent_id
        for task in db.query(Task).all()
        if (task.input_data or {}).get("job_install_id") == fx["installs"]["role"].id
    }
    assert target_agent_ids == {fx["agent"].id, fx["role_agent"].id}


def test_prompt_builder_capabilities_include_inherited_jobs(db):
    from modules.conversations.unified_prompt_builder import UnifiedPromptBuilder

    fx = _create_resolution_fixture(db)
    builder = UnifiedPromptBuilder(db, fx["agent"], conversation=None, budget_manager=None)

    capabilities = builder._build_agent_capabilities()

    assert fx["templates"]["direct"].display_name in capabilities
    assert fx["templates"]["team"].display_name in capabilities
    assert fx["templates"]["parent"].display_name in capabilities
    assert fx["templates"]["role"].display_name in capabilities


# Unlike the other tests in this file, this one drives PlatformIntegrityService's
# jobs-health check, which internally opens an AdminSessionLocal() (the BYPASSRLS
# `laborforge_admin` role) to run a cross-tenant aggregate over `agent_memories`
# (the launch-critical "activity readiness" signal). That admin-session read is
# the correct, RLS-preserving production behaviour — cross-tenant integrity reads
# must go through the BYPASSRLS role, never weaken RLS on the app role.
#
# It cannot run under the default schema-isolated unit mode: conftest's
# `_bootstrap_postgres_schema` creates the isolated-schema ORM tables under the
# `laborforge_app` engine, so `pytest_xxx.agent_memories` is OWNED by
# `laborforge_app` and never granted to `laborforge_admin`. The admin session
# then hits `permission denied for table agent_memories` (a table-level GRANT
# gap, independent of BYPASSRLS). Against the live seeded `public` schema both
# roles have the correct grants, so this test needs PYTEST_DB_MODE=shared.
@pytest.mark.requires_seeded_db
def test_integrity_reports_inherited_assignment_visibility(db):
    from modules.services.platform_integrity_service import PlatformIntegrityService

    _create_resolution_fixture(db)

    results = PlatformIntegrityService(db)._check_jobs_health(scope="platform", ecosystem_id=None)
    inherited = next(result for result in results if result.check_key == "jobs.inherited_assignment_visibility")

    assert inherited.status == "pass"
    assert inherited.details["inherited_assignment_rows"] >= 3
    assert inherited.details["agents_with_inherited_jobs"] >= 4
