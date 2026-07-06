"""Unit tests for per-schedule model_tier authoring on job scheduled tasks.

``_effective_tasks_for_install`` reads a job release's manifest and produces
``EffectiveScheduledTask`` rows that the fan-out turns into agent tasks. A
schedule may declare a ``model_tier`` (e.g. "background") to steer that work to
a cost tier; a job-level default can live under ``job_contract.model_tier``.
The value is normalized (strip + lowercase) and is otherwise carried verbatim —
it is resolved + policy-gated downstream in graph_factory, not here.

Pure-unit: the function only reads ``install.install_config_overrides`` /
``install.id`` / ``release.manifest_json``, so SimpleNamespace stands in for the
ORM rows (no DB).
"""

from __future__ import annotations

from types import SimpleNamespace

from modules.jobs.scheduling import _effective_tasks_for_install


def _release(scheduled_tasks, job_contract=None):
    manifest = {"template": {"slug": "demo-job"}, "scheduled_tasks": scheduled_tasks}
    if job_contract is not None:
        manifest["job_contract"] = job_contract
    return SimpleNamespace(manifest_json=manifest)


def _install():
    return SimpleNamespace(id=1, install_config_overrides=None)


def _task(key, **extra):
    base = {
        "key": key,
        "cadence": {"cron": "0 * * * *"},
        "prompt": "do x",
        "enabled": True,
    }
    base.update(extra)
    return base


def _one(scheduled_tasks, job_contract=None):
    out = _effective_tasks_for_install(
        install=_install(), release=_release(scheduled_tasks, job_contract)
    )
    return out[0] if out else None


def test_per_schedule_tier_flows():
    assert _one([_task("a", model_tier="background")]).model_tier == "background"


def test_absent_tier_is_none():
    assert _one([_task("a")]).model_tier is None


def test_job_contract_default_applies_when_item_omits_it():
    sched = _one([_task("a")], job_contract={"model_tier": "economy"})
    assert sched.model_tier == "economy"


def test_per_schedule_overrides_job_contract_default():
    sched = _one(
        [_task("a", model_tier="working")], job_contract={"model_tier": "background"}
    )
    assert sched.model_tier == "working"


def test_tier_is_normalized_strip_and_lowercase():
    assert _one([_task("a", model_tier="  Background ")]).model_tier == "background"


def test_blank_tier_falls_back_to_none():
    assert _one([_task("a", model_tier="   ")]).model_tier is None


def test_non_string_tier_ignored():
    assert _one([_task("a", model_tier=123)]).model_tier is None
