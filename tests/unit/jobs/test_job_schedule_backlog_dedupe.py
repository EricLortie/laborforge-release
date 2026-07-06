from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from modules.jobs.schedule_backlog import (
    fetch_scheduled_job_backlog_tasks,
    find_active_backlog_task,
    partition_scheduled_job_backlog,
    select_tasks_to_supersede,
    supersede_tasks,
)
from modules.jobs.scheduling import run_job_schedule_runner
from modules.models import Agent, AgentJobAssignment, Ecosystem, JobInstall, JobRelease, JobTemplate, Task


@pytest.fixture()
def db():
    from modules.database import SessionLocal

    session = SessionLocal()
    slug = f"backlog-dedupe-{uuid.uuid4().hex[:8]}"
    try:
        _cleanup_fixture(session, slug)
        yield session, slug
        session.rollback()
    finally:
        _cleanup_fixture(session, slug)
        session.close()


def _cleanup_fixture(db, slug: str) -> None:
    try:
        eco_ids = tuple(
            row[0]
            for row in db.execute(
                text("SELECT id FROM ecosystems WHERE slug = :slug"),
                {"slug": slug},
            ).fetchall()
        )
        if not eco_ids:
            db.rollback()
            return
        params = {"ids": eco_ids}
        for stmt in (
            "DELETE FROM tasks WHERE ecosystem_id IN :ids",
            "DELETE FROM agent_job_assignments WHERE job_install_id IN (SELECT id FROM job_installs WHERE ecosystem_id IN :ids)",
            "DELETE FROM job_installs WHERE ecosystem_id IN :ids",
            "DELETE FROM job_releases WHERE template_id IN (SELECT id FROM job_templates WHERE owner_ecosystem_id IN :ids)",
            "DELETE FROM job_templates WHERE owner_ecosystem_id IN :ids",
            "DELETE FROM agents WHERE ecosystem_id IN :ids",
            "DELETE FROM ecosystems WHERE id IN :ids",
        ):
            db.execute(text(stmt), params)
        db.commit()
    except Exception:
        db.rollback()
        raise


def _create_scheduled_job_fixture(db, slug: str):
    ecosystem = Ecosystem(name=f"{slug} Ecosystem", slug=slug, is_active=True)
    db.add(ecosystem)
    db.flush()

    agent_a = Agent(slug=f"{slug}-a", name="Agent A", ecosystem_id=ecosystem.id, enabled=True)
    agent_b = Agent(slug=f"{slug}-b", name="Agent B", ecosystem_id=ecosystem.id, enabled=True)
    db.add_all([agent_a, agent_b])
    db.flush()

    template = JobTemplate(
        owner_ecosystem_id=ecosystem.id,
        slug=f"{slug}-job",
        display_name="Backlog Dedupe Job",
        description="Test job",
        visibility="system",
        assignability="any_agent",
        is_published=True,
        mcp_requirements={"requirements": []},
        tool_policy={"always_include": ["list_social_rooms"], "always_exclude": [], "fallback_to_all": False},
        workflow_policy={"always_include": [], "always_exclude": [], "categories_allowed": []},
    )
    db.add(template)
    db.flush()

    manifest = {
        "template": {"slug": f"{slug}-job"},
        "tool_policy": template.tool_policy,
        "mcp_requirements": template.mcp_requirements,
        "workflow_policy": template.workflow_policy,
        "scheduled_tasks": [
            {
                "key": "every_minute",
                "display_name": "Every minute",
                "description": "Test schedule",
                "prompt": "Do scheduled work.",
                "enabled": True,
                "cadence": {"interval_minutes": 1},
                "delivery": {"dedupe_window_minutes": 1},
            }
        ],
    }
    release = JobRelease(template_id=template.id, version="1.0.0", manifest_json=manifest)
    db.add(release)
    db.flush()

    install = JobInstall(ecosystem_id=ecosystem.id, release_id=release.id, status="installed")
    db.add(install)
    db.flush()

    db.add_all(
        [
            AgentJobAssignment(agent_id=agent_a.id, job_install_id=install.id, stack_order=0, is_active=True),
            AgentJobAssignment(agent_id=agent_b.id, job_install_id=install.id, stack_order=1, is_active=True),
        ]
    )
    db.commit()

    return {
        "ecosystem": ecosystem,
        "agent_a": agent_a,
        "agent_b": agent_b,
        "install": install,
        "schedule_key": "every_minute",
    }


def _make_job_sched_task(
    db,
    *,
    ecosystem_id: int,
    install_id: int,
    schedule_key: str,
    agent_id: int,
    window_id: str,
    status: str = "scheduled",
    job_slug: str = "test-job",
) -> Task:
    task_id = (
        f"job_sched:{ecosystem_id}:install:{install_id}:"
        f"{schedule_key}:{window_id}:agent:{agent_id}"
    )
    task = Task(
        task_id=task_id,
        ecosystem_id=ecosystem_id,
        created_by="system",
        provider="system",
        action_type="agent_conversation",
        description="Existing scheduled job work",
        input_data={
            "agent_id": agent_id,
            "target_agent_id": agent_id,
            "job_install_id": install_id,
            "job_slug": job_slug,
            "schedule_key": schedule_key,
            "schedule_window_id": window_id,
            "scheduled_job_work": True,
        },
        scheduled_for=datetime.now(timezone.utc),
        status=status,
        task_type="job_scheduled_work",
        task_category="workflow",
        target_agent_id=agent_id,
        function_name="execute_agent_task",
        function_params={"target_agent_id": agent_id, "task_type": "job_scheduled_work"},
    )
    db.add(task)
    db.commit()
    return task


def test_same_window_uses_existing_task_id_dedupe(db):
    session, slug = db
    fx = _create_scheduled_job_fixture(session, slug)
    now = datetime(2026, 6, 18, 12, 0, tzinfo=timezone.utc)

    first = run_job_schedule_runner(session, ecosystem_id=fx["ecosystem"].id, now=now)
    second = run_job_schedule_runner(session, ecosystem_id=fx["ecosystem"].id, now=now)

    assert first["tasks_created"] == 2
    assert second["tasks_created"] == 0
    assert second["tasks_skipped_existing"] == 2
    assert second["tasks_skipped_backlog"] == 0


def test_different_window_skips_when_backlog_exists(db):
    session, slug = db
    fx = _create_scheduled_job_fixture(session, slug)
    now = datetime(2026, 6, 18, 12, 0, tzinfo=timezone.utc)
    old_window = "interval:1:2026-06-18T11:00:00+00:00"

    _make_job_sched_task(
        session,
        ecosystem_id=fx["ecosystem"].id,
        install_id=fx["install"].id,
        schedule_key=fx["schedule_key"],
        agent_id=fx["agent_a"].id,
        window_id=old_window,
        status="scheduled",
    )

    result = run_job_schedule_runner(session, ecosystem_id=fx["ecosystem"].id, now=now)

    assert result["tasks_created"] == 1
    assert result["tasks_skipped_backlog"] == 1
    assert (
        session.query(Task)
        .filter(
            Task.ecosystem_id == fx["ecosystem"].id,
            Task.task_type == "job_scheduled_work",
            Task.status == "scheduled",
        )
        .count()
        == 2
    )


def test_new_window_allowed_after_terminal_prior_task(db):
    session, slug = db
    fx = _create_scheduled_job_fixture(session, slug)
    now = datetime(2026, 6, 18, 12, 0, tzinfo=timezone.utc)
    old_window = "interval:1:2026-06-18T11:00:00+00:00"

    for status in ("completed", "skipped", "failed"):
        _cleanup_fixture(session, slug)
        fx = _create_scheduled_job_fixture(session, slug)
        _make_job_sched_task(
            session,
            ecosystem_id=fx["ecosystem"].id,
            install_id=fx["install"].id,
            schedule_key=fx["schedule_key"],
            agent_id=fx["agent_a"].id,
            window_id=old_window,
            status=status,
        )

        result = run_job_schedule_runner(session, ecosystem_id=fx["ecosystem"].id, now=now)

        assert result["tasks_skipped_backlog"] == 0, status
        assert result["tasks_created"] == 2, status


def test_two_agents_both_receive_tasks_without_cross_agent_dedupe(db):
    session, slug = db
    fx = _create_scheduled_job_fixture(session, slug)
    now = datetime(2026, 6, 18, 12, 0, tzinfo=timezone.utc)

    result = run_job_schedule_runner(session, ecosystem_id=fx["ecosystem"].id, now=now)

    assert result["tasks_created"] == 2
    agent_ids = {
        task.target_agent_id
        for task in session.query(Task).filter(Task.task_type == "job_scheduled_work").all()
    }
    assert agent_ids == {fx["agent_a"].id, fx["agent_b"].id}


def test_find_active_backlog_task_matches_input_data_fields(db):
    session, slug = db
    fx = _create_scheduled_job_fixture(session, slug)
    _make_job_sched_task(
        session,
        ecosystem_id=fx["ecosystem"].id,
        install_id=fx["install"].id,
        schedule_key=fx["schedule_key"],
        agent_id=fx["agent_a"].id,
        window_id="interval:1:2026-06-18T10:00:00+00:00",
    )

    found = find_active_backlog_task(
        session,
        ecosystem_id=fx["ecosystem"].id,
        job_install_id=fx["install"].id,
        schedule_key=fx["schedule_key"],
        agent_id=fx["agent_a"].id,
    )

    assert found is not None
    assert found.target_agent_id == fx["agent_a"].id


def test_cleanup_grouping_keeps_newest_and_supersedes_extras(db):
    session, slug = db
    fx = _create_scheduled_job_fixture(session, slug)

    windows = [
        "interval:1:2026-06-18T08:00:00+00:00",
        "interval:1:2026-06-18T09:00:00+00:00",
        "interval:1:2026-06-18T10:00:00+00:00",
    ]
    tasks = [
        _make_job_sched_task(
            session,
            ecosystem_id=fx["ecosystem"].id,
            install_id=fx["install"].id,
            schedule_key=fx["schedule_key"],
            agent_id=fx["agent_a"].id,
            window_id=window,
        )
        for window in windows
    ]

    scheduled = fetch_scheduled_job_backlog_tasks(session, ecosystem_id=fx["ecosystem"].id)
    groups = partition_scheduled_job_backlog(scheduled)
    to_keep, to_supersede = select_tasks_to_supersede(groups, keep="newest")

    assert len(to_keep) == 1
    assert len(to_supersede) == 2
    assert to_keep[0].task_id == tasks[-1].task_id
    assert supersede_tasks(session, to_supersede) == 2
    session.commit()

    refreshed = session.query(Task).filter(Task.id == to_supersede[0].id).one()
    assert refreshed.status == "skipped"
    assert "backlog dedupe" in (refreshed.error or "").lower()
