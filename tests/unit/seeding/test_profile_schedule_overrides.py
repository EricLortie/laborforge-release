from types import SimpleNamespace
from unittest.mock import MagicMock

from modules.seeding.profile_schedule_overrides import (
    apply_profile_job_schedule_overrides,
    merge_profile_platform_task_overrides,
    resolve_job_schedule_runner_max_fanout,
    resolve_job_schedule_runner_interval,
    resolve_keep_runtime_autonomy,
)
from modules.seeding.seed_contracts import SeedContract


def _contract(**raw):
    return SeedContract(
        profile="local_triad_dev",
        source_path=None,
        raw=raw,
        package_root=MagicMock(),
    )


def test_resolve_keep_runtime_autonomy_defaults_false():
    # Static/bare profiles stay operator-gated after a reduced-autonomy reset.
    assert resolve_keep_runtime_autonomy(_contract()) is False
    assert resolve_keep_runtime_autonomy(_contract(scheduling={"cadence_multiplier": 2.0})) is False


def test_resolve_keep_runtime_autonomy_true_for_autonomous_profile():
    # local_active sets this so it chugs along without `lf autonomy resume`.
    contract = _contract(scheduling={"keep_runtime_autonomy": True})
    assert resolve_keep_runtime_autonomy(contract) is True


def test_resolve_job_schedule_runner_interval_defaults():
    contract = _contract()
    assert resolve_job_schedule_runner_interval(contract) == "interval:10m"


def test_resolve_job_schedule_runner_interval_from_contract():
    contract = _contract(scheduling={"job_schedule_runner_interval": "interval:30m"})
    assert resolve_job_schedule_runner_interval(contract) == "interval:30m"


def test_resolve_job_schedule_runner_max_fanout_defaults():
    contract = _contract()
    assert resolve_job_schedule_runner_max_fanout(contract) == 200


def test_resolve_job_schedule_runner_max_fanout_from_contract():
    contract = _contract(scheduling={"job_schedule_runner_max_fanout_tasks": 4})
    assert resolve_job_schedule_runner_max_fanout(contract) == 4


def test_resolve_job_schedule_runner_max_fanout_ignores_invalid_values():
    assert resolve_job_schedule_runner_max_fanout(
        _contract(scheduling={"job_schedule_runner_max_fanout_tasks": 0})
    ) == 200
    assert resolve_job_schedule_runner_max_fanout(
        _contract(scheduling={"job_schedule_runner_max_fanout_tasks": "bad"})
    ) == 200


def test_merge_profile_platform_task_overrides_layers_on_ecosystem_yaml():
    contract = _contract(
        ecosystems=["admin", "brand"],
        scheduling={
            "platform_task_overrides": {
                "memory-extraction-every-15-minutes": {
                    "schedule_override": "0 */30 * * *",
                }
            }
        },
    )
    merged = merge_profile_platform_task_overrides(
        "brand",
        {"memory-extraction-every-15-minutes": {"enabled": True}},
        contract=contract,
    )
    assert merged["memory-extraction-every-15-minutes"]["enabled"] is True
    assert merged["memory-extraction-every-15-minutes"]["schedule_override"] == "0 */30 * * *"


def test_merge_profile_platform_task_overrides_skips_out_of_scope_ecosystem():
    contract = _contract(
        ecosystems=["admin"],
        scheduling={
            "platform_task_overrides": {
                "memory-extraction-every-15-minutes": {"schedule_override": "0 */30 * * *"}
            }
        },
    )
    merged = merge_profile_platform_task_overrides(
        "brand",
        {"memory-extraction-every-15-minutes": {"enabled": True}},
        contract=contract,
    )
    assert merged == {"memory-extraction-every-15-minutes": {"enabled": True}}


def test_apply_profile_job_schedule_overrides_patches_install():
    from modules.models import Ecosystem, JobInstall

    contract = _contract(
        ecosystems=["social"],
        scheduling={
            "job_scheduled_task_overrides": {
                "content-freshness": [
                    {
                        "key": "public_content_check",
                        "cadence": {"cron": "0 */6 * * *"},
                    }
                ]
            }
        },
    )

    install = SimpleNamespace(
        id=42,
        ecosystem_id=7,
        install_config_overrides={},
    )

    eco_q = MagicMock()
    eco_q.filter.return_value.all.return_value = [(7,)]

    install_q = MagicMock()
    install_q.join.return_value.join.return_value.filter.return_value.all.return_value = [
        (install, "content-freshness", {})
    ]

    db = MagicMock()

    def query_side_effect(*models):
        if len(models) > 1:
            return install_q
        model = models[0]
        if model is Ecosystem or getattr(model, "class_", None) is Ecosystem:
            return eco_q
        return eco_q

    db.query.side_effect = query_side_effect

    result = apply_profile_job_schedule_overrides(db, contract=contract)

    assert result["applied"] == 1
    overrides = install.install_config_overrides["scheduled_tasks"]
    assert overrides[0]["key"] == "public_content_check"
    assert overrides[0]["cadence"]["cron"] == "0 */6 * * *"
    db.commit.assert_called_once()
