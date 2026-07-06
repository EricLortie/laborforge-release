#!/usr/bin/env python3
"""
Patch Admin agent rows in the database (capabilities and optionally instructions).

Web search tools still require:
  - API running ``effective_tool_policy.py`` that keeps job-stack ``always_include``
    tools when ``max_tools_per_agent`` truncates (restart/rebuild API after pull).
  - Tavily + search MCP configured like your stack already expects.

Modes
  --only-search-capabilities (default)
      Append baseline-search-related capability tags if missing:
      knowledge.web_search, knowledge.wikipedia, content.search, content.read

  --from-yaml-capabilities
      Merge the full ``capabilities:`` list from ``imports/packages/agents/admin/agent.yaml``.

Usage (inside API container, cwd /app):

  python scripts/patch_admin_agent_from_yaml.py --dry-run
  python scripts/patch_admin_agent_from_yaml.py
  python scripts/patch_admin_agent_from_yaml.py --from-yaml-capabilities
  python scripts/patch_admin_agent_from_yaml.py --with-instructions --from-yaml-capabilities

Broader re-seed (still runs most of seed_all — ecosystems, users, providers, …):
  SEED_AGENT_SLUGS=admin python scripts/seed/run_seed.py
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml


SEARCH_CAPABILITY_PATCH = [
    "knowledge.web_search",
    "knowledge.wikipedia",
    "content.search",
    "content.read",
]


def main() -> int:
    parser = argparse.ArgumentParser(description="Patch Admin agent capabilities / instructions in DB")
    parser.add_argument("--dry-run", action="store_true", help="Print changes, do not commit")
    parser.add_argument(
        "--from-yaml-capabilities",
        action="store_true",
        help="Merge full capabilities list from imports/packages/agents/admin/agent.yaml",
    )
    parser.add_argument(
        "--with-instructions",
        action="store_true",
        help="Also set instructions from agent.yaml (requires --from-yaml-capabilities data load)",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[1]
    yaml_path = repo_root / "imports" / "packages" / "agents" / "admin" / "agent.yaml"

    new_caps: list[str] = list(SEARCH_CAPABILITY_PATCH)
    new_instructions: str | None = None

    if args.from_yaml_capabilities or args.with_instructions:
        if not yaml_path.exists():
            print(f"ERROR: missing {yaml_path}", file=sys.stderr)
            return 1
        with open(yaml_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        slug = (data.get("slug") or "").strip()
        if slug != "admin":
            print(f"ERROR: expected slug admin, got {slug!r}", file=sys.stderr)
            return 1
        if args.from_yaml_capabilities:
            raw = data.get("capabilities") or []
            if not isinstance(raw, list):
                print("ERROR: capabilities in YAML must be a list", file=sys.stderr)
                return 1
            new_caps = [str(c).strip() for c in raw if str(c).strip()]
        if args.with_instructions:
            ins = data.get("instructions")
            if not isinstance(ins, str) or not ins.strip():
                print("ERROR: --with-instructions but instructions missing/empty in YAML", file=sys.stderr)
                return 1
            new_instructions = ins

    from modules.database import SessionLocal
    from modules.models import Agent

    db = SessionLocal()
    try:
        rows = db.query(Agent).filter(Agent.slug == "admin", Agent.enabled == True).all()  # noqa: E712
        if not rows:
            print("ERROR: no enabled Agent rows with slug=admin", file=sys.stderr)
            return 2

        for agent in rows:
            before = list(agent.capabilities or [])
            merged = list(dict.fromkeys([*before, *new_caps]))
            if merged != before:
                print(f"agent id={agent.id} ecosystem_id={agent.ecosystem_id}: capabilities {len(before)} -> {len(merged)}")
                if not args.dry_run:
                    agent.capabilities = merged
            else:
                print(f"agent id={agent.id} ecosystem_id={agent.ecosystem_id}: capabilities unchanged ({len(before)} tags)")

            if args.with_instructions and new_instructions is not None:
                if (agent.instructions or "").strip() != new_instructions.strip():
                    print(f"agent id={agent.id}: updating instructions ({len(agent.instructions or '')} -> {len(new_instructions)} chars)")
                    if not args.dry_run:
                        agent.instructions = new_instructions
                else:
                    print(f"agent id={agent.id}: instructions already match YAML")

        if args.dry_run:
            db.rollback()
            print("dry-run: rolled back")
        else:
            db.commit()
            print("committed")
        return 0
    except Exception as e:
        db.rollback()
        print(f"ERROR: {e}", file=sys.stderr)
        return 3
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
