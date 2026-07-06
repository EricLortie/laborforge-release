#!/usr/bin/env python
"""Tool-awareness audit -- read-only stack diagnostic for the big audit.

Sweeps the EffectiveToolState awareness audit across active ecosystems (or one)
and reports, per agent:
  * phantom capabilities -- declared on the agent but no *usable* tool backs them
    (the structural shape of "agent thinks it has tools it doesn't"), and
  * granted-but-unavailable tools -- granted but their service is down or the
    tool isn't present right now.

This is the runnable form of modules/tools/tool_awareness_audit.py. Read-only:
it computes effective tool state, it never writes.

Usage in the stack:
  docker exec laborforge-dev-api-1 python scripts/maintenance/audit_tool_awareness.py
  docker exec laborforge-dev-api-1 python scripts/maintenance/audit_tool_awareness.py --ecosystem 1
  docker exec laborforge-dev-api-1 python scripts/maintenance/audit_tool_awareness.py --json
  docker exec laborforge-dev-api-1 python scripts/maintenance/audit_tool_awareness.py --strict

Exit code is 0 by default (report-only). --strict exits 1 when any phantom
capability is found, so the big audit / CI can gate on it. Note: it resolves tool
discovery per agent, so a full sweep is O(agents) discovery calls -- expect it to
take a little while on a large platform.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Allow running as a bare script: python scripts/maintenance/audit_tool_awareness.py
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def main() -> int:
    parser = argparse.ArgumentParser(description="Tool-awareness audit (read-only).")
    parser.add_argument("--ecosystem", type=int, default=None,
                        help="Audit one ecosystem id (default: all active).")
    parser.add_argument("--json", action="store_true", help="Emit the full report as JSON.")
    parser.add_argument("--strict", action="store_true",
                        help="Exit 1 if any phantom capability is found.")
    parser.add_argument("--budget", type=str, default=None,
                        help="Path to a JSON budget file; exit 1 if phantom_capabilities "
                             "exceeds its max_phantom_capabilities (ratchet gate that fails "
                             "on regression without blocking the existing count).")
    args = parser.parse_args()

    from modules.database import SessionLocal
    from modules.models import Ecosystem, Agent
    from modules.tools.tool_awareness_audit import audit_ecosystem_awareness

    db = SessionLocal()
    try:
        if args.ecosystem is not None:
            ecosystems = db.query(Ecosystem).filter(Ecosystem.id == args.ecosystem).all()
        else:
            ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()  # noqa: E712

        slug_map = {a.id: a.slug for a in db.query(Agent).all()}
        report = {}
        totals = {
            "ecosystems": 0, "agents": 0, "errored": 0,
            "agents_with_phantoms": 0, "phantom_capabilities": 0,
            "agents_with_unavailable": 0,
        }

        for eco in ecosystems:
            rows = audit_ecosystem_awareness(db, ecosystem_id=eco.id)
            report[eco.slug] = rows
            totals["ecosystems"] += 1
            for r in rows:
                if r.get("error"):
                    totals["errored"] += 1
                    continue
                totals["agents"] += 1
                if r.get("phantom_capabilities"):
                    totals["agents_with_phantoms"] += 1
                    totals["phantom_capabilities"] += len(r["phantom_capabilities"])
                if r.get("granted_unavailable"):
                    totals["agents_with_unavailable"] += 1

        if args.json:
            print(json.dumps({"totals": totals, "ecosystems": report}, indent=2, default=str))
        else:
            _print_human(report, totals, slug_map)

        if args.strict and totals["phantom_capabilities"] > 0:
            return 1
        if args.budget:
            try:
                with open(args.budget) as bf:
                    budget = int(json.load(bf).get("max_phantom_capabilities", 0))
            except Exception as exc:  # noqa: BLE001 — a bad budget file must not block a deploy
                print(f"WARN: could not read budget {args.budget}: {exc}", file=sys.stderr)
                return 0
            if totals["phantom_capabilities"] > budget:
                print(
                    f"FAIL: phantom_capabilities={totals['phantom_capabilities']} exceeds budget "
                    f"{budget} (regression). Fix the new phantom(s), or — if intended — raise "
                    f"max_phantom_capabilities in {args.budget}.",
                    file=sys.stderr,
                )
                return 1
            print(f"OK: phantom_capabilities={totals['phantom_capabilities']} within budget {budget}.")
        return 0
    finally:
        db.close()


def _print_human(report, totals, slug_map):
    print("=== Tool-Awareness Audit (read-only) ===")
    print(f"ecosystems={totals['ecosystems']} agents={totals['agents']} errored={totals['errored']}")
    print(f"phantom_capabilities={totals['phantom_capabilities']} "
          f"agents_with_phantoms={totals['agents_with_phantoms']} "
          f"agents_with_unavailable={totals['agents_with_unavailable']}")

    for eco_slug, rows in report.items():
        interesting = [
            r for r in rows
            if r.get("phantom_capabilities") or r.get("granted_unavailable") or r.get("error")
        ]
        if not interesting:
            continue
        print(f"\n[{eco_slug}]")
        for r in interesting:
            aid = r.get("agent_id")
            who = f"{slug_map.get(aid, '?')} (id={aid})"
            if r.get("error"):
                print(f"  {who}: ERROR {r['error']}")
                continue
            print(f"  {who}: granted={r['granted_count']} "
                  f"available={r['available_count']} usable={r['usable_count']}")
            if r.get("phantom_capabilities"):
                print(f"      PHANTOM caps (declared, no usable tool): {r['phantom_capabilities']}")
            if r.get("granted_unavailable"):
                print(f"      UNAVAILABLE (granted, down/absent): {r['granted_unavailable']}")


if __name__ == "__main__":
    raise SystemExit(main())
