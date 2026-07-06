"""Integration tests: JobService against a real Postgres DB.

Pins the Job entity-graph write spine:
  * create_template_with_initial_release writes both rows atomically.
  * workflow_policy lands on JobTemplate (was silently dropped pre-J4a).
  * install_release_to_ecosystem creates JobInstall rows with the
    canonical "installed" status (NOT "active") -- the rest of the
    platform's queries filter on that exact string in 30+ places.
  * Idempotent installs / assignments.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration


def test_create_template_with_initial_release_persists_both(
    rollback_session, fresh_ecosystem,
):
    from modules.models import JobTemplate, JobRelease
    from modules.services.entity_management import JobService

    service = JobService(rollback_session)
    result = service.create_template_with_initial_release(
        owner_ecosystem_id=fresh_ecosystem.id,
        slug="parity-job",
        display_name="Parity Job",
        description="Pin shape",
        category="discovery",
        visibility="ecosystem",
        assignability="any",
        mcp_requirements={"research": True},
        tool_policy={"deny": []},
        workflow_policy={"allow": ["w1"]},
        scheduled_tasks=[{"cron": "@daily"}],
        version="1.0.0",
        is_published=True,
    )
    assert result.success, result.error

    persisted_template = (
        rollback_session.query(JobTemplate)
        .filter(
            JobTemplate.owner_ecosystem_id == fresh_ecosystem.id,
            JobTemplate.slug == "parity-job",
        )
        .first()
    )
    assert persisted_template is not None
    assert persisted_template.display_name == "Parity Job"
    assert persisted_template.is_published is True
    # The J4a fix: workflow_policy must land on the template column.
    assert persisted_template.workflow_policy == {"allow": ["w1"]}

    persisted_release = (
        rollback_session.query(JobRelease)
        .filter(
            JobRelease.template_id == persisted_template.id,
            JobRelease.version == "1.0.0",
        )
        .first()
    )
    assert persisted_release is not None
    manifest = persisted_release.manifest_json or {}
    assert manifest.get("workflow_policy") == {"allow": ["w1"]}
    assert manifest.get("scheduled_tasks") == [{"cron": "@daily"}]


def test_job_contract_persists_in_release_manifest(rollback_session, fresh_ecosystem):
    """Both release builders must carry job_contract into manifest_json.

    The dormant-defaults bug: manifests were built from a key whitelist
    that omitted job_contract, so authored job-level defaults
    (required_tools / outcome_contract / blocker_policy / model_tier)
    never reached the consumers reading manifest_json["job_contract"].
    """
    from modules.models import JobRelease
    from modules.services.entity_management import JobService

    contract = {
        "required_tools": ["create_post"],
        "outcome_contract": {
            "durable_outcomes": ["public_post"],
            "public_artifact_expected": True,
        },
        "blocker_policy": {"allow_blocker_record": True, "max_retries_per_reason": 1},
    }

    service = JobService(rollback_session)
    result = service.create_template_with_initial_release(
        owner_ecosystem_id=fresh_ecosystem.id,
        slug="contract-job",
        display_name="Contract Job",
        job_contract=contract,
        version="1.0.0",
    )
    assert result.success, result.error
    template = result.entity

    # Initial release (the seeder's net-new-template branch).
    initial_release = result.raw["release"]
    assert (initial_release.manifest_json or {}).get("job_contract") == contract

    # Follow-up release built from the canonical default shape
    # (the seeder's existing-template branch).
    second = service.create_release_for_template(
        template_id=template.id,
        version="1.1.0",
        job_contract=contract,
    )
    assert second.success, second.error

    persisted = (
        rollback_session.query(JobRelease)
        .filter(
            JobRelease.template_id == template.id,
            JobRelease.version == "1.1.0",
        )
        .first()
    )
    assert persisted is not None
    assert (persisted.manifest_json or {}).get("job_contract") == contract


def test_install_release_canonical_status(rollback_session, fresh_ecosystem):
    from modules.models import JobInstall
    from modules.services.entity_management import JobService

    service = JobService(rollback_session)
    template_result = service.create_template_with_initial_release(
        owner_ecosystem_id=fresh_ecosystem.id,
        slug="installable-job",
        display_name="Installable Job",
    )
    assert template_result.success
    release = template_result.raw["release"]

    install_result = service.install_release_to_ecosystem(
        ecosystem_id=fresh_ecosystem.id,
        release_id=release.id,
    )
    assert install_result.success

    persisted_install = (
        rollback_session.query(JobInstall)
        .filter(
            JobInstall.ecosystem_id == fresh_ecosystem.id,
            JobInstall.release_id == release.id,
        )
        .first()
    )
    assert persisted_install is not None
    # J1 fix: status MUST be "installed" (the rest of the platform
    # filters on that exact string in 30+ places).
    assert persisted_install.status == "installed"


def test_install_blocked_status_passes_through(rollback_session, fresh_ecosystem):
    from modules.models import JobInstall
    from modules.services.entity_management import JobService

    service = JobService(rollback_session)
    template_result = service.create_template_with_initial_release(
        owner_ecosystem_id=fresh_ecosystem.id,
        slug="blocked-job",
        display_name="Blocked Job",
    )
    assert template_result.success
    release = template_result.raw["release"]

    install_result = service.install_release_to_ecosystem(
        ecosystem_id=fresh_ecosystem.id,
        release_id=release.id,
        status="blocked",
        install_config_overrides={"validation": {"status": "blocked"}},
    )
    assert install_result.success

    persisted_install = (
        rollback_session.query(JobInstall)
        .filter(
            JobInstall.ecosystem_id == fresh_ecosystem.id,
            JobInstall.release_id == release.id,
        )
        .first()
    )
    assert persisted_install.status == "blocked"
    assert persisted_install.install_config_overrides.get("validation") == {
        "status": "blocked"
    }


def test_install_idempotent(rollback_session, fresh_ecosystem):
    from modules.models import JobInstall
    from modules.services.entity_management import JobService

    service = JobService(rollback_session)
    template_result = service.create_template_with_initial_release(
        owner_ecosystem_id=fresh_ecosystem.id,
        slug="idem-job",
        display_name="Idempotent Job",
    )
    release = template_result.raw["release"]

    first = service.install_release_to_ecosystem(
        ecosystem_id=fresh_ecosystem.id, release_id=release.id,
    )
    second = service.install_release_to_ecosystem(
        ecosystem_id=fresh_ecosystem.id, release_id=release.id,
    )
    assert first.success and second.success

    rows = (
        rollback_session.query(JobInstall)
        .filter(
            JobInstall.ecosystem_id == fresh_ecosystem.id,
            JobInstall.release_id == release.id,
        )
        .all()
    )
    assert len(rows) == 1


def test_assign_install_to_agent(rollback_session, fresh_ecosystem):
    from modules.models import Agent, AgentJobAssignment
    from modules.services.entity_management import AgentService, JobService

    agent_service = AgentService(
        db=rollback_session,
        ecosystem_id=fresh_ecosystem.id,
        skip_versioning=True,
        skip_lifecycle_hooks=True,
    )
    agent_result = agent_service.create(name="Job Recipient", slug="job-recipient")
    assert agent_result.success
    agent = agent_result.entity

    job_service = JobService(rollback_session)
    template_result = job_service.create_template_with_initial_release(
        owner_ecosystem_id=fresh_ecosystem.id,
        slug="assign-job",
        display_name="Assign Job",
    )
    release = template_result.raw["release"]

    install_result = job_service.install_release_to_ecosystem(
        ecosystem_id=fresh_ecosystem.id, release_id=release.id,
    )
    install = install_result.entity

    assign_result = job_service.assign_install_to_agent(
        job_install_id=install.id,
        agent_id=agent.id,
        stack_order=3,
        assignment_overrides={"flag": True},
    )
    assert assign_result.success
    persisted_assignment = (
        rollback_session.query(AgentJobAssignment)
        .filter(
            AgentJobAssignment.job_install_id == install.id,
            AgentJobAssignment.agent_id == agent.id,
        )
        .first()
    )
    assert persisted_assignment is not None
    assert persisted_assignment.stack_order == 3
    assert persisted_assignment.assignment_overrides == {"flag": True}


def test_cross_ecosystem_assignment_rejected(
    rollback_session, fresh_ecosystem, fresh_admin_ecosystem,
):
    """An agent in ecosystem A must not be assigned an install from ecosystem B."""
    from modules.services.entity_management import AgentService, JobService

    # Agent lives in fresh_ecosystem
    agent_service = AgentService(
        db=rollback_session,
        ecosystem_id=fresh_ecosystem.id,
        skip_versioning=True,
        skip_lifecycle_hooks=True,
    )
    agent_result = agent_service.create(
        name="Stranger Bot", slug="stranger-bot",
    )
    assert agent_result.success

    # Install lives in fresh_admin_ecosystem
    job_service = JobService(rollback_session)
    template_result = job_service.create_template_with_initial_release(
        owner_ecosystem_id=fresh_admin_ecosystem.id,
        slug="cross-eco-job",
        display_name="Cross-Eco Job",
    )
    release = template_result.raw["release"]
    install_result = job_service.install_release_to_ecosystem(
        ecosystem_id=fresh_admin_ecosystem.id, release_id=release.id,
    )
    install = install_result.entity

    assign_result = job_service.assign_install_to_agent(
        job_install_id=install.id,
        agent_id=agent_result.entity.id,
    )
    assert not assign_result.success
    assert "cannot be" in (assign_result.error or "").lower()
