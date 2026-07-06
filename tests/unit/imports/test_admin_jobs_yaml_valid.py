from pathlib import Path

import pytest

from modules.import_package.reader import find_job_packages


@pytest.mark.unit
@pytest.mark.jobs
def test_job_packages_validate_cleanly():
    """
    Prevent silent regressions where standalone job packages become unreadable or invalid.
    """
    repo_root = Path(__file__).resolve().parents[3]
    readers = find_job_packages(repo_root / "imports" / "packages" / "jobs")
    assert readers, "Expected standalone job packages under imports/packages/jobs"

    invalid_packages = {
        reader.package_id: reader.validate()
        for reader in readers
        if reader.validate()
    }
    assert not invalid_packages, f"Invalid job packages found: {invalid_packages}"


