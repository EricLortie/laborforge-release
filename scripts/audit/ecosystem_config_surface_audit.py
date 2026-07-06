#!/usr/bin/env python3
"""
Ecosystem config surface audit (read-only).

Scans CascadingConfigManager for ecosystem-scoped getters and optionally
counts API / MCP references. Re-run after adding getters or new surfaces.

Usage (from repo root, host Python is fine — no DB):
  python scripts/audit/ecosystem_config_surface_audit.py
  python scripts/audit/ecosystem_config_surface_audit.py --grep
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CASCADING = ROOT / "modules" / "cascading_config.py"


def _extract_config_getters(py_path: Path) -> list[str]:
    tree = ast.parse(py_path.read_text(encoding="utf-8"))
    out: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "CascadingConfigManager":
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name.startswith("get_"):
                    out.append(item.name)
    return sorted(out)


def _grep_count(pattern: str, subdir: str) -> int:
    try:
        proc = subprocess.run(
            ["rg", "-c", pattern, str(ROOT / subdir)],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except FileNotFoundError:
        return -1
    if proc.returncode not in (0, 1):
        return -1
    # ripgrep -c prints file:count per line; sum counts
    total = 0
    for line in (proc.stdout or "").strip().splitlines():
        if ":" in line:
            try:
                total += int(line.rsplit(":", 1)[-1])
            except ValueError:
                pass
    return total


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--grep", action="store_true", help="Run optional rg counts (requires ripgrep)")
    ap.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    args = ap.parse_args()

    getters = _extract_config_getters(CASCADING)
    payload = {
        "cascading_config_manager_getters": getters,
        "getter_count": len(getters),
        "notes": {
            "storage": "Tenant columns on Ecosystem ORM + JSON ecosystems.settings (merged with admin in get_all_settings_for_ecosystem).",
            "discover_public_detail": "modules/api/public/discovery.py get_public_ecosystem",
            "discover_auth_list": "modules/api/discover.py enrich_ecosystem(s)",
            "privacy_editor": "modules/api/privacy.py GET/PUT ecosystems/{id}/settings",
            "settings_blob": "modules/api/settings.py GET ecosystems/{id}/settings -> get_all_settings_for_ecosystem",
        },
    }

    if args.grep:
        payload["rg_counts"] = {
            "get_participation_config(modules)": _grep_count(r"get_participation_config", "modules"),
            "get_brand_palette_config(modules)": _grep_count(r"get_brand_palette_config", "modules"),
            "get_all_settings_for_ecosystem": _grep_count(r"get_all_settings_for_ecosystem", "modules"),
            "CascadingConfigManager(mcp_servers)": _grep_count(r"CascadingConfigManager", "modules/mcp_servers"),
            "/api/public/ecosystems(frontend)": _grep_count(r"/api/public/ecosystems", "frontend/src"),
            "/api/discover/ecosystems(frontend)": _grep_count(r"/api/discover/ecosystems", "frontend/src"),
            "getEcosystemAccessPolicy(frontend)": _grep_count(r"getEcosystemAccessPolicy", "frontend/src"),
        }

    if args.json:
        print(json.dumps(payload, indent=2))
        return 0

    print(f"CascadingConfigManager methods ({len(getters)}):", file=sys.stderr)
    for name in getters:
        print(name)
    if args.grep:
        print("\n--- rg_counts (-1 = rg missing/error) ---", file=sys.stderr)
        for k, v in payload.get("rg_counts", {}).items():
            print(f"{k}: {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
