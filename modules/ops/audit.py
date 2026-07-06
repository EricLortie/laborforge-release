from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict


def write_ops_audit_event(event: Dict[str, Any]) -> None:
    """
    Append a JSON line to logs/ops_audit.log.

    Uses file logging (not DB) to avoid migrations for this rollout.
    """
    try:
        project_root = Path.cwd()
        logs_dir = project_root / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        audit_path = logs_dir / "ops_audit.log"

        record = dict(event)
        record.setdefault("ts", time.time())
        record.setdefault("ts_iso", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(record["ts"])))
        record.setdefault("environment", (os.getenv("ENVIRONMENT") or "").strip().lower() or "unknown")

        audit_path.open("a", encoding="utf-8").write(json.dumps(record, ensure_ascii=True) + "\n")
    except Exception:
        # Audit logging must never crash the API
        return


