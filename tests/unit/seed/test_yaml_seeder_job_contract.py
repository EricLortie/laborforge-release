"""Seeder-boundary regression tests for job_contract threading.

The original dormant-defaults bug lived exactly here: ``_seed_jobs`` called
the JobService builders with an explicit kwarg list that omitted
``job_contract``, so the authored job.yaml block never reached
``JobRelease.manifest_json`` and every consumer of
``manifest_json["job_contract"]`` (per-schedule defaults in
``modules/jobs/scheduling.py``, the integrity required-tools check) saw {}.

These tests pin the seeder -> service kwarg hand-off for both branches:
net-new template (create_template_with_initial_release) and existing
template (create_release_for_template).
"""

from unittest.mock import MagicMock, patch

from modules.yaml_seeder import YAMLSeeder


JOB_CONTRACT = {
    "required_tools": ["create_post", "get_ecosystem_feed"],
    "outcome_contract": {
        "durable_outcomes": ["public_post", "structured_blocker"],
        "public_artifact_expected": True,
    },
    "blocker_policy": {"allow_blocker_record": True, "max_retries_per_reason": 1},
}


def _job_data():
    return {
        "slug": "contract-job",
        "display_name": "Contract Job",
        "description": "Pin job_contract threading",
        "version": "1.0.0",
        "owner_scope": "system",
        "visibility": "system",
        "assignability": "any_agent",
        "job_contract": dict(JOB_CONTRACT),
    }


def _seeder_with_mock_db(existing_template):
    # Bypass __init__ -- it opens a real SessionLocal and runs the
    # local-models overlay; _seed_jobs only needs .db.
    seeder = YAMLSeeder.__new__(YAMLSeeder)
    seeder.db = MagicMock()
    # Template lookup chain for a system-scoped job:
    # query(JobTemplate).filter(slug).filter(owner is None).first()
    (
        seeder.db.query.return_value
        .filter.return_value
        .filter.return_value
        .first
    ).return_value = existing_template
    return seeder


@patch("modules.services.entity_management.JobService")
def test_seed_jobs_forwards_job_contract_on_create(mock_service_cls):
    seeder = _seeder_with_mock_db(existing_template=None)

    svc = mock_service_cls.return_value
    template = MagicMock(id=1, published_at=None)
    release = MagicMock(id=2)
    create_result = MagicMock(success=True, entity=template)
    create_result.raw = {"release": release}
    svc.create_template_with_initial_release.return_value = create_result

    results = seeder._seed_jobs([_job_data()])

    assert results and results[0].get("status") == "seeded", results
    kwargs = svc.create_template_with_initial_release.call_args.kwargs
    assert kwargs["job_contract"] == JOB_CONTRACT


@patch("modules.services.entity_management.JobService")
def test_seed_jobs_forwards_job_contract_on_existing_template(mock_service_cls):
    existing_template = MagicMock(id=1)
    seeder = _seeder_with_mock_db(existing_template=existing_template)

    svc = mock_service_cls.return_value
    release = MagicMock(id=2)
    svc.create_release_for_template.return_value = MagicMock(
        success=True, entity=release
    )

    results = seeder._seed_jobs([_job_data()])

    assert results and results[0].get("status") == "seeded", results
    kwargs = svc.create_release_for_template.call_args.kwargs
    assert kwargs["job_contract"] == JOB_CONTRACT
