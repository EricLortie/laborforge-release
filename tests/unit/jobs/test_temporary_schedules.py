"""Unit tests for temporary / self-retiring job schedules.

Pins the bound evaluation (`until` / `expires_at` / `max_runs`), the retirement
record written to the install's config overrides, and the package-reader
validation of the new cadence fields. Runtime wiring lives in
`modules/jobs/scheduling.py`.
"""

import json
from datetime import datetime, timezone
from unittest.mock import MagicMock

import yaml

from modules.jobs import scheduling
from modules.import_package.reader import JobPackageReader


NOW = datetime(2026, 6, 14, 12, 0, 0, tzinfo=timezone.utc)


# --- bound evaluation -------------------------------------------------------

def test_parse_iso_deadline_variants():
    assert scheduling._parse_iso_deadline("2026-06-14T12:00:00Z") == NOW
    assert scheduling._parse_iso_deadline("2026-06-14T12:00:00") == NOW  # naive -> UTC
    assert scheduling._parse_iso_deadline(None) is None
    assert scheduling._parse_iso_deadline("not-a-date") is None
    assert scheduling._parse_iso_deadline("") is None


def test_until_and_expires_at_passed():
    assert scheduling._schedule_retirement_reason(
        NOW, {"cron": "0 9 * * *", "until": "2026-06-01T00:00:00Z"}, None
    ) == "until_passed"
    assert scheduling._schedule_retirement_reason(
        NOW, {"interval_minutes": 60, "expires_at": "2026-06-14T11:59:59Z"}, None
    ) == "expires_at_passed"


def test_deadline_in_future_not_retired():
    assert scheduling._schedule_retirement_reason(
        NOW, {"cron": "0 9 * * *", "until": "2026-12-31T00:00:00Z"}, None
    ) is None


def test_max_runs_boundary():
    cadence = {"cron": "0 9 * * *", "max_runs": 3}
    assert scheduling._schedule_retirement_reason(NOW, cadence, 2) is None
    assert scheduling._schedule_retirement_reason(NOW, cadence, 3) == "max_runs_exceeded"
    assert scheduling._schedule_retirement_reason(NOW, cadence, 4) == "max_runs_exceeded"
    # No count available (caller didn't count) => cannot be over the cap yet.
    assert scheduling._schedule_retirement_reason(NOW, cadence, None) is None


def test_unbounded_schedule_never_retires():
    cadence = {"cron": "0 9 * * *"}
    assert scheduling._schedule_retirement_reason(NOW, cadence, None) is None
    assert scheduling._schedule_retirement_reason(NOW, cadence, 9999) is None


def test_deadline_takes_precedence_over_max_runs():
    cadence = {"cron": "0 9 * * *", "until": "2026-06-01T00:00:00Z", "max_runs": 99}
    assert scheduling._schedule_retirement_reason(NOW, cadence, 0) == "until_passed"


# --- retirement record ------------------------------------------------------

def test_retire_schedule_reassigns_overrides_and_preserves_existing():
    install = MagicMock()
    install.install_config_overrides = {"existing": "kept"}
    db = MagicMock()

    scheduling._retire_schedule(db, install, "weekly_pulse", NOW, "max_runs_exceeded")

    ov = install.install_config_overrides
    assert ov["existing"] == "kept"  # didn't clobber other overrides
    assert ov["retired_schedules"]["weekly_pulse"]["reason"] == "max_runs_exceeded"
    assert ov["retired_schedules"]["weekly_pulse"]["retired_at"] == NOW.isoformat()
    db.add.assert_called_once_with(install)


def test_retire_schedule_handles_none_overrides():
    install = MagicMock()
    install.install_config_overrides = None
    scheduling._retire_schedule(MagicMock(), install, "k", NOW, "until_passed")
    assert install.install_config_overrides["retired_schedules"]["k"]["reason"] == "until_passed"


# --- package-reader validation ---------------------------------------------

def _write_job_pkg(tmp_path, cadence):
    pkg = tmp_path / "tmpjob"
    pkg.mkdir()
    (pkg / "manifest.json").write_text(
        json.dumps(
            {
                "format_version": "1.0",
                "package_id": "tmpjob",
                "package_type": "job",
                "display_name": "Tmp Job",
                "description": "Temp job for cadence-validation tests",
                "job_slug": "tmpjob",
                "job_display_name": "Tmp Job",
                "version": "1.0.0",
            }
        ),
        encoding="utf-8",
    )
    (pkg / "job.yaml").write_text(
        yaml.safe_dump(
            {
                "slug": "tmpjob",
                "display_name": "Tmp Job",
                "scheduled_tasks": [{"key": "t1", "cadence": cadence, "prompt": "x"}],
            }
        ),
        encoding="utf-8",
    )
    return pkg


def test_reader_rejects_bad_until(tmp_path):
    pkg = _write_job_pkg(tmp_path, {"cron": "0 9 * * *", "until": "not-a-date"})
    errors = JobPackageReader(str(pkg)).validate()
    assert any("until" in e and "ISO" in e for e in errors), errors


def test_reader_rejects_nonpositive_max_runs(tmp_path):
    pkg = _write_job_pkg(tmp_path, {"cron": "0 9 * * *", "max_runs": 0})
    errors = JobPackageReader(str(pkg)).validate()
    assert any("max_runs" in e for e in errors), errors


def test_reader_accepts_valid_bounds(tmp_path):
    pkg = _write_job_pkg(
        tmp_path, {"cron": "0 9 * * *", "until": "2026-12-31T00:00:00Z", "max_runs": 5}
    )
    errors = JobPackageReader(str(pkg)).validate()
    assert not any(("max_runs" in e) or ("until" in e) or ("cadence" in e) for e in errors), errors
