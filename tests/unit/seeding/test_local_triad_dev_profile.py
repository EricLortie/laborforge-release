from pathlib import Path

from modules.seeding.seed_contracts import (
    get_active_seed_contract,
    load_seed_contract,
    resolve_active_seed_profile,
)


def test_resolve_triad_strategy_maps_to_local_triad_dev(monkeypatch):
    monkeypatch.delenv("SEED_PROFILE", raising=False)
    monkeypatch.setenv("SEEDING_STRATEGY", "triad-dev")
    assert resolve_active_seed_profile() == "local_triad_dev"


def test_local_triad_dev_contract_scopes_ecosystems_and_jobs(monkeypatch):
    load_seed_contract.cache_clear()
    monkeypatch.setenv("SEED_PROFILE", "local_triad_dev")

    contract = get_active_seed_contract(config_dir=Path("imports"))

    assert contract.ecosystem_slugs == ["admin", "brand", "social"]
    assert "content-freshness" in contract.job_slugs("social_launch")
    assert "social-weaving" not in contract.job_slugs("social_launch")
    assert "content-engagement-cycle" not in contract.job_slugs("critical_activity")
    assert contract.content_audit_strict is True
    assert "launch.proof_matrix" in contract.final_gate.block_check_keys


def test_local_triad_dev_declares_scheduling_posture(monkeypatch):
    load_seed_contract.cache_clear()
    monkeypatch.setenv("SEED_PROFILE", "local_triad_dev")

    contract = get_active_seed_contract(config_dir=Path("imports"))
    scheduling = contract.raw.get("scheduling") or {}

    assert scheduling.get("job_schedule_runner_interval") == "interval:30m"
    assert scheduling.get("job_schedule_runner_max_fanout_tasks") == 4
    assert "content-freshness" in (scheduling.get("job_scheduled_task_overrides") or {})
