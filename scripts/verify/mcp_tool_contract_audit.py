#!/usr/bin/env python3
"""
MCP Tool Contract Audit (seed/reset gate)

Runs inside the API container and verifies:
- Required tool sets from standalone MCP server packages
- Tools referenced by standalone job packages
exist in the discovered MCP tool cache for an ecosystem.

Exit codes:
  0 = passed
  2 = failed (contract missing/mismatched)
  3 = internal error
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ecosystem-id", type=int, default=1)
    parser.add_argument("--all-ecosystems", action="store_true", default=False)
    parser.add_argument("--imports-dir", type=str, default="imports")
    parser.add_argument("--strict", action="store_true", default=False)
    parser.add_argument("--enforce-all-internal-servers", action="store_true", default=False)
    args = parser.parse_args()

    strict = bool(args.strict or (os.getenv("MCP_CONTRACT_STRICT", "0").strip().lower() in ("1", "true", "yes")))

    try:
        from modules.database import SessionLocal
        from modules.mcp.contract_audit import audit_mcp_tool_contract
        from modules.models import Ecosystem

        db = SessionLocal()
        try:
            if args.all_ecosystems:
                ecos = db.query(Ecosystem).all()
                reports = []
                ok_all = True
                for eco in ecos:
                    rep = audit_mcp_tool_contract(
                        db,
                        imports_dir=Path(args.imports_dir),
                        ecosystem_id=int(eco.id),
                        strict=strict,
                        enforce_all_internal_servers=bool(args.enforce_all_internal_servers),
                    )
                    ok_all = ok_all and bool(rep.get("success"))
                    reports.append(rep)
                report = {"success": ok_all, "reports": reports}
            else:
                report = audit_mcp_tool_contract(
                    db,
                    imports_dir=Path(args.imports_dir),
                    ecosystem_id=int(args.ecosystem_id),
                    strict=strict,
                    enforce_all_internal_servers=bool(args.enforce_all_internal_servers),
                )
        finally:
            db.close()

        print(json.dumps(report, indent=2, sort_keys=False))
        if report.get("success"):
            return 0
        return 2 if strict else 0
    except Exception as e:
        print(json.dumps({"success": False, "error": str(e)}, indent=2))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())


