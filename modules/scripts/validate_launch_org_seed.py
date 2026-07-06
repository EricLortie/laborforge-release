"""
Validate the launch org seed package after a limited dev reset.

Usage (inside the API container):
    python -m modules.scripts.validate_launch_org_seed
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import List

from modules.database import SessionLocal
from modules.services.integrity_audit_helpers import (
    validate_launch_seed_configuration,
    validate_launch_seed_database_state,
)


def validate_launch_seed_database() -> List[str]:
    db = SessionLocal()
    try:
        return validate_launch_seed_database_state(db)
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate launch org seed configuration/state")
    parser.add_argument(
        "--config-dir",
        default="imports",
        help="Path to the imports directory",
    )
    parser.add_argument(
        "--skip-db",
        action="store_true",
        help="Only validate YAML/import references and skip seeded DB checks",
    )
    args = parser.parse_args()

    errors: List[str] = []
    errors.extend(validate_launch_seed_configuration(Path(args.config_dir)))
    if not args.skip_db:
        errors.extend(validate_launch_seed_database())

    if errors:
        print("Launch org seed validation failed:")
        for error in errors:
            print(f"- {error}")
        return 1

    print("Launch org seed validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
