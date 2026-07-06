"""
CLI entry point for provider isolation audit.
"""

from __future__ import annotations

import json

from modules.database import SessionLocal
from modules.services.provider_isolation_audit_service import ProviderIsolationAuditService


def main() -> int:
    db = SessionLocal()
    try:
        report = ProviderIsolationAuditService(db).run()
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0 if report.get("ok") else 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
