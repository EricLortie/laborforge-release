#!/usr/bin/env python
"""Operating-mode context-default report (Capability A — verify + observe).

Run via:
  docker exec laborforge-dev-api-1 python scripts/diagnostics/operating_mode_report.py
  docker exec laborforge-dev-api-1 python scripts/diagnostics/operating_mode_report.py --assert-eric

For each active ecosystem, prints the cascaded ``operating_modes`` config and the mode a
sample agent actually resolves to for a PUBLIC vs PRIVATE turn — the operator's view of
what the public/private defaults do after seeding (the cascade -> resolve path of
docs/architecture/OPERATING_MODE_DEFAULTS.md). Also reports the seeded mode catalog and
per-mode spend (the "are modes showing up in the economy" signal — cost records are tagged
with the resolved mode in graph_executor).

Doubles as a post-seed verification gate: ``--assert-eric`` exits non-zero unless eric's
public default resolves to ``converse`` (pinned) — the launch's first rollout.
"""
import sys
from types import SimpleNamespace


def main() -> int:
    from sqlalchemy import text
    from modules.database import SessionLocal
    from modules.models import Ecosystem, Agent, OperatingMode
    from modules.cascading_config import CascadingConfigManager
    from modules.conversations.operating_mode_resolver import resolve_context_default_mode

    assert_eric = "--assert-eric" in sys.argv
    db = SessionLocal()
    try:
        ccm = CascadingConfigManager(db)
        ecos = db.query(Ecosystem).filter(Ecosystem.is_active.is_(True)).order_by(Ecosystem.id).all()
        print(f"=== operating-mode context defaults — {len(ecos)} active ecosystems ===")
        eric_public = None
        for e in ecos:
            cfg = ccm.get_operating_modes_config(e.id) or {}
            dpub, dpriv = cfg.get("default_public"), cfg.get("default_private")
            agent = (
                db.query(Agent)
                .filter(Agent.ecosystem_id == e.id, Agent.enabled.is_(True))
                .order_by(Agent.id)
                .first()
            )
            resolved = ""
            if agent is not None:
                pub = SimpleNamespace(access_level="public", conversation_metadata={}, conversation_type="user-agent")
                prv = SimpleNamespace(access_level="private", conversation_metadata={}, conversation_type="user-agent")
                pm, pp = resolve_context_default_mode(db, agent, pub)
                vm, _vp = resolve_context_default_mode(db, agent, prv)
                resolved = f"  ->  public={getattr(pm, 'slug', None)}(pinned={pp}) private={getattr(vm, 'slug', None)}"
                if e.slug == "eric":
                    eric_public = (getattr(pm, "slug", None), bool(pp))
            print(f"  [{e.id:>2}] {e.slug:20} cfg_public={dpub} cfg_private={dpriv}{resolved}")

        modes = sorted(
            m.slug for m in db.query(OperatingMode).filter(OperatingMode.owner_ecosystem_id.is_(None)).all()
        )
        print(f"\n=== system modes seeded ({len(modes)}) ===\n  {modes}")
        print(f"  converse present: {'converse' in modes}")

        print("\n=== spend by resolved operating mode (unified_cost_records) ===")
        rows = db.execute(
            text(
                "SELECT request_metadata->>'operating_mode' AS mode, count(*) n, "
                "coalesce(sum(cost_usd), 0) c FROM unified_cost_records "
                "WHERE request_metadata->>'operating_mode' IS NOT NULL GROUP BY 1 ORDER BY c DESC"
            )
        ).fetchall()
        if rows:
            for r in rows:
                print(f"  {str(r[0]):20} calls={r[1]:>5} ${float(r[2]):.4f}")
        else:
            print("  (no turns tagged with an operating mode yet — expected until public chats run)")

        if assert_eric:
            ok = eric_public == ("converse", True)
            status = "PASS" if ok else f"FAIL (got {eric_public})"
            print(f"\nASSERT eric public -> converse(pinned): {status}")
            return 0 if ok else 1
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
