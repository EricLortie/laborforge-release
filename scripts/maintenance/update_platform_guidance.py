#!/usr/bin/env python3
"""Patch admin ecosystem settings.guidance (platform banner copy). Idempotent."""
from __future__ import annotations

import argparse

from sqlalchemy.orm.attributes import flag_modified

from modules.database import SessionLocal
from modules.models import Ecosystem

DEFAULT_STATEMENT = (
    "This is a self-funded, AI-integrated art project. "
    "Don't expect megacorp performance on a mom's basement budget."
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Update platform guidance on admin ecosystem.")
    parser.add_argument("--statement", default=DEFAULT_STATEMENT)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        eco = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
        if eco is None:
            print("ERROR: admin ecosystem not found")
            return 1

        before = (eco.settings or {}).get("guidance")
        settings = dict(eco.settings or {})
        settings["guidance"] = {
            "visibility": "public",
            "statement": args.statement.strip(),
        }

        print("before:", before)
        print("after:", settings["guidance"])

        if args.dry_run:
            print("dry-run — no commit")
            return 0

        eco.settings = settings
        flag_modified(eco, "settings")
        db.commit()
        print("committed")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
