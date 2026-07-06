#!/usr/bin/env python3
"""Bulk-assign distinct local (Piper) voices to an ecosystem's agents.

Round-robins the curated roster (``modules/voice/piper_voices.RECOMMENDED_ROSTER``)
across agents so a multi-speaker agent "podcast" has differentiated local voices,
writing ``settings.voice.providers.openai_compatible`` through ``AgentService`` —
the write spine, never direct ORM. The ElevenLabs (cloud) voice is left untouched;
this only fills the local provider slot.

Idempotent: agents that already have a local voice are skipped unless ``--force``.
A stable per-ecosystem round-robin (agents ordered by id) makes re-runs assign the
same agent -> voice. An explicit per-agent gender hint at
``settings.voice.gender`` ("male"/"female") narrows the pool to matching voices.

Run in the api container:
  docker exec laborforge-dev-api-1 python scripts/assign_agent_voices.py --ecosystem <slug|id>
  docker exec laborforge-dev-api-1 python scripts/assign_agent_voices.py --all --force
  docker exec laborforge-dev-api-1 python scripts/assign_agent_voices.py --ecosystem admin --dry-run

See docs/architecture/MULTIPROVIDER_AGENT_VOICE.md.
"""
import argparse
import sys

from modules.database import SessionLocal
from modules.models import Agent, Ecosystem
from modules.services.entity_management.agent_service import AgentService
from modules.voice.piper_voices import RECOMMENDED_ROSTER, parse_piper_model_id

LOCAL_PROVIDER = "openai_compatible"


def _gender_buckets(roster):
    buckets = {}
    for mid in roster:
        g = parse_piper_model_id(mid).get("gender") or "neutral"
        buckets.setdefault(g, []).append(mid)
    return buckets


def _voice_block(agent):
    s = agent.settings if isinstance(agent.settings, dict) else {}
    v = s.get("voice")
    return v if isinstance(v, dict) else {}


def _existing_local_model(agent):
    provs = _voice_block(agent).get("providers")
    if isinstance(provs, dict) and isinstance(provs.get(LOCAL_PROVIDER), dict):
        return provs[LOCAL_PROVIDER].get("model")
    return None


def _agent_gender_hint(agent):
    g = (_voice_block(agent).get("gender") or "").strip().lower()
    return g if g in ("male", "female") else None


def assign_for_ecosystem(db, eco, roster, buckets, force, dry_run):
    agents = (
        db.query(Agent)
        .filter(Agent.ecosystem_id == eco.id)
        .order_by(Agent.id)
        .all()
    )
    counters = {}
    changed = skipped = 0
    for agent in agents:
        if _existing_local_model(agent) and not force:
            skipped += 1
            continue

        hint = _agent_gender_hint(agent)
        pool = buckets.get(hint) if (hint and buckets.get(hint)) else roster
        key = hint if (hint and buckets.get(hint)) else "any"
        idx = counters.get(key, 0)
        model = pool[idx % len(pool)]
        counters[key] = idx + 1
        meta = parse_piper_model_id(model)
        label = meta["label"]

        if dry_run:
            print(f"  [dry] {agent.slug or agent.id} -> {label} ({model})")
            changed += 1
            continue

        settings = dict(agent.settings) if isinstance(agent.settings, dict) else {}
        voice = dict(_voice_block(agent))
        providers = dict(voice.get("providers")) if isinstance(voice.get("providers"), dict) else {}
        providers[LOCAL_PROVIDER] = {
            "provider": LOCAL_PROVIDER,
            "model": model,
            "voice_name": label,
        }
        voice["providers"] = providers
        voice.setdefault("enabled", True)

        svc = AgentService(
            db=db,
            ecosystem_id=eco.id,
            user_id=None,
            skip_versioning=True,
            system_bootstrap=True,
            auto_commit=True,
        )
        result = svc.update(agent.id, merge_settings=True, settings={"voice": voice})
        if result.success:
            print(f"  {agent.slug or agent.id} -> {label} ({model})")
            changed += 1
        else:
            print(f"  ! {agent.slug or agent.id}: {result.error}")
    return changed, skipped


def main():
    ap = argparse.ArgumentParser(
        description="Bulk-assign distinct local Piper voices to agents."
    )
    grp = ap.add_mutually_exclusive_group(required=True)
    grp.add_argument("--ecosystem", help="ecosystem slug or id")
    grp.add_argument("--all", action="store_true", help="every ecosystem")
    ap.add_argument("--force", action="store_true", help="overwrite existing local voices")
    ap.add_argument("--dry-run", action="store_true", help="print assignments, write nothing")
    args = ap.parse_args()

    roster = list(RECOMMENDED_ROSTER)
    if not roster:
        sys.exit("RECOMMENDED_ROSTER is empty")
    buckets = _gender_buckets(roster)

    db = SessionLocal()
    try:
        if args.all:
            ecos = db.query(Ecosystem).order_by(Ecosystem.id).all()
        elif args.ecosystem.isdigit():
            ecos = db.query(Ecosystem).filter(Ecosystem.id == int(args.ecosystem)).all()
        else:
            ecos = db.query(Ecosystem).filter(Ecosystem.slug == args.ecosystem).all()
        if not ecos:
            sys.exit(f"No ecosystem matched {args.ecosystem!r}")

        total = 0
        for eco in ecos:
            print(f"\nEcosystem {eco.slug} (id={eco.id})")
            c, s = assign_for_ecosystem(db, eco, roster, buckets, args.force, args.dry_run)
            print(f"  assigned {c}, skipped {s}")
            total += c
        suffix = " (dry-run)" if args.dry_run else ""
        print(f"\nTotal agents assigned: {total}{suffix}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
