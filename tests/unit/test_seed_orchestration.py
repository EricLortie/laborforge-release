from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from modules.database import SessionLocal
from modules.models import Agent, Ecosystem, Team
from modules.seed_content_freshness_bootstrap import _find_eligible_agents
from modules.seed_teams import seed_team_job_assignments, seed_teams
from modules.services.task_registration_service import TaskRegistrationService
from scripts.seed.run_seed import _collect_critical_seed_errors, _final_integrity_gate_blockers


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def test_seed_teams_defers_job_assignments_until_jobs_phase(db, monkeypatch):
    suffix = uuid4().hex[:8]
    ecosystem = Ecosystem(
        name=f"Seed Order {suffix}",
        slug=f"seed-order-{suffix}",
        description="Seed orchestration test ecosystem",
        is_active=True,
        settings={},
    )
    db.add(ecosystem)
    db.commit()
    db.refresh(ecosystem)

    config = {
        "slug": ecosystem.slug,
        "teams": [
            {
                "slug": "ops",
                "display_name": "Ops",
                "members": [],
                "jobs": ["reviewer-job"],
            }
        ],
    }
    monkeypatch.setattr("modules.seed_teams.find_ecosystem_directories", lambda: [Path("dummy")])
    monkeypatch.setattr("modules.seed_teams.load_ecosystem_yaml", lambda _path: config)

    job_calls = []

    def _capture_team_job_assignment(*, team_id, ecosystem_id, job_slug, results, **_kwargs):
        job_calls.append((team_id, ecosystem_id, job_slug))
        results["job_assignments_created"] += 1

    monkeypatch.setattr("modules.seed_teams._seed_team_job_assignment", _capture_team_job_assignment)

    initial_result = seed_teams(db, include_job_assignments=False)

    assert initial_result["teams_created"] == 1
    assert job_calls == []

    deferred_result = seed_team_job_assignments(db)
    created_team = db.query(Team).filter(Team.ecosystem_id == ecosystem.id, Team.slug == "ops").first()

    assert created_team is not None
    assert deferred_result["job_assignments_created"] == 1
    assert job_calls == [(created_team.id, ecosystem.id, "reviewer-job")]


def test_task_registration_skips_cleanly_before_migrations(monkeypatch):
    class _Inspector:
        @staticmethod
        def has_table(_name):
            return False

    mock_db = MagicMock()
    mock_db.bind = MagicMock()
    monkeypatch.setattr("modules.services.task_registration_service.sa_inspect", lambda _bind: _Inspector())

    service = TaskRegistrationService(mock_db)
    result = service.sync_platform_tasks({"task-a": {"task": "modules.tasks.example.run"}})

    assert result["skipped"] is True
    assert result["reason"] == "platform_task_definitions_missing"
    assert result["total_tasks"] == 1


def test_collect_critical_seed_errors_flags_core_section_failures():
    errors = _collect_critical_seed_errors(
        {
            "org_roles": {"error": "reference validation failed"},
            "platform_tasks": {"total_tasks": 0, "errors": []},
            "team_job_assignments": {"errors": ["missing install"]},
        }
    )

    assert any("org_roles" in error for error in errors)
    assert any("team_job_assignments" in error for error in errors)
    assert any("platform_tasks" in error for error in errors)


def test_final_integrity_gate_blocks_deterministic_contract_warnings(monkeypatch):
    from modules.seeding.seed_contracts import load_seed_contract

    load_seed_contract.cache_clear()
    monkeypatch.setenv("SEED_PROFILE", "local_launch_dev")
    report = MagicMock()
    report.checks = [
        {"check_key": "provider.health_status", "status": "fail", "message": "No credits"},
        {"check_key": "launch.proof_matrix", "status": "warn", "message": "missing memories"},
    ]

    blockers = _final_integrity_gate_blockers(report)

    assert blockers == [
        {
            "check_key": "launch.proof_matrix",
            "status": "warn",
            "message": "missing memories",
            "seed_profile": "local_launch_dev",
        }
    ]


def test_content_freshness_falls_back_to_python_capability_matching(db):
    suffix = uuid4().hex[:8]
    ecosystem = Ecosystem(
        name=f"Freshness {suffix}",
        slug=f"freshness-{suffix}",
        description="Content freshness fallback test ecosystem",
        is_active=True,
        settings={},
    )
    db.add(ecosystem)
    db.commit()
    db.refresh(ecosystem)

    db.add_all(
        [
            Agent(
                slug=f"social-{suffix}",
                name="Social Agent",
                ecosystem_id=ecosystem.id,
                enabled=True,
                capabilities=["social.post"],
                is_platform_agent=False,
            ),
            Agent(
                slug=f"wildcard-{suffix}",
                name="Wildcard Agent",
                ecosystem_id=ecosystem.id,
                enabled=True,
                capabilities=["social.*"],
                is_platform_agent=True,
            ),
            Agent(
                slug=f"writer-{suffix}",
                name="Writer Agent",
                ecosystem_id=ecosystem.id,
                enabled=True,
                capabilities=["content.create"],
                is_platform_agent=False,
            ),
        ]
    )
    db.commit()

    eligible_agents = _find_eligible_agents(db, ecosystem.id)
    eligible_slugs = [agent.slug for agent in eligible_agents]

    assert f"wildcard-{suffix}" in eligible_slugs
    assert f"social-{suffix}" in eligible_slugs
    assert f"writer-{suffix}" not in eligible_slugs
