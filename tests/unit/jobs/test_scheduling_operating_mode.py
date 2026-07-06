"""Unit tests for per-schedule operating_mode authoring on job scheduled tasks (A5).

``_effective_tasks_for_install`` reads a job release's manifest and produces
``EffectiveScheduledTask`` rows that the fan-out turns into agent tasks. A schedule
may declare an ``operating_mode`` (e.g. "investigate") to scope that work to a
mode's tool subset + posture; a job-level default can live under
``job_contract.operating_mode``. The value is normalized (strip + lowercase, since
it is a slug) and otherwise carried verbatim — it is resolved + mode_policy-gated
downstream in graph_factory / the prompt builder (resolve_operating_mode), not here.

Mirrors test_scheduling_model_tier.py — operating_mode threads through the exact
same seams as model_tier.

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


def test_per_schedule_mode_flows():
    assert _one([_task("a", operating_mode="investigate")]).operating_mode == "investigate"


def test_absent_mode_is_none():
    assert _one([_task("a")]).operating_mode is None


def test_job_contract_default_applies_when_item_omits_it():
    sched = _one([_task("a")], job_contract={"operating_mode": "audit"})
    assert sched.operating_mode == "audit"


def test_per_schedule_overrides_job_contract_default():
    sched = _one(
        [_task("a", operating_mode="plan")], job_contract={"operating_mode": "audit"}
    )
    assert sched.operating_mode == "plan"


def test_mode_is_normalized_strip_and_lowercase():
    assert _one([_task("a", operating_mode="  Content_Creation ")]).operating_mode == "content_creation"


def test_blank_mode_falls_back_to_none():
    assert _one([_task("a", operating_mode="   ")]).operating_mode is None


def test_non_string_mode_ignored():
    assert _one([_task("a", operating_mode=123)]).operating_mode is None


def test_mode_and_tier_coexist_independently():
    # the two per-schedule knobs are orthogonal — both thread through together
    sched = _one([_task("a", operating_mode="investigate", model_tier="background")])
    assert sched.operating_mode == "investigate"
    assert sched.model_tier == "background"
