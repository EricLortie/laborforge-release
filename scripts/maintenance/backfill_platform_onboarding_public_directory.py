#!/usr/bin/env python3
"""
Backfill public directory fields for agent onboarding conversations in platform ecosystems.

Aligns existing rows with AgentOnboardingService.initiate_onboarding (platform ecosystems):
  access_level=public, public_directory_listed=True, share_link_token_hash minted when missing.

Updated for chunk-2 token hashing: ``share_link_token`` (plaintext) was
dropped and replaced with ``share_link_token_hash``. The script now mints
a new raw token + hash via ``modules.security.token_security.generate_share_token``
and stores only the hash. The raw URL is printed once at apply time so
operators can capture it; it cannot be recovered later.

Usage (from project root, inside API container):
  docker exec laborforge-dev-api-1 python scripts/maintenance/backfill_platform_onboarding_public_directory.py
  docker exec laborforge-dev-api-1 python scripts/maintenance/backfill_platform_onboarding_public_directory.py --apply
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent.resolve()
PROJECT_ROOT = SCRIPT_DIR.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy.exc import IntegrityError  # noqa: E402

from modules.database import SessionLocal  # noqa: E402
from modules.models import Conversation, Ecosystem  # noqa: E402
from modules.security.token_security import generate_share_token  # noqa: E402


def _iter_platform_onboarding_conversations(db):
    q = (
        db.query(Conversation)
        .join(Ecosystem, Conversation.ecosystem_id == Ecosystem.id)
        .filter(Ecosystem.is_platform == True)  # noqa: E712
    )
    for conv in q.all():
        meta = conv.conversation_metadata if isinstance(conv.conversation_metadata, dict) else {}
        if meta.get("purpose") != "agent_onboarding":
            continue
        yield conv


def run(apply: bool) -> int:
    db = SessionLocal()
    updated = 0
    skipped_ok = 0
    minted_tokens: list[tuple[int, str, str]] = []
    try:
        for conv in _iter_platform_onboarding_conversations(db):
            had_token = conv.share_link_token_hash is not None
            needs = (
                conv.access_level != "public"
                or not conv.public_directory_listed
                or not had_token
            )
            if not needs:
                skipped_ok += 1
                continue

            # Mint a new raw token + hash. The raw URL is one-shot — printed
            # below at apply time, then unrecoverable. The hash is what gets
            # persisted; uniqueness is enforced by the column's unique index
            # so we don't need a manual collision check.
            raw_token, token_hash = (
                generate_share_token() if not had_token else (None, conv.share_link_token_hash)
            )

            print(
                f"{'APPLY' if apply else 'DRY-RUN'} id={conv.id} "
                f"slug={getattr(conv, 'slug', None)} "
                f"eco_id={conv.ecosystem_id} "
                f"access={conv.access_level!r} -> 'public' "
                f"listed={conv.public_directory_listed} -> True "
                f"token={'keep' if had_token else 'new'}"
            )

            if apply:
                conv.access_level = "public"
                conv.public_directory_listed = True
                if not had_token:
                    conv.share_link_token_hash = token_hash
                try:
                    db.commit()
                except IntegrityError:
                    db.rollback()
                    print(f"ERROR: commit failed for conversation id={conv.id} (integrity); fix data and retry.")
                    return 1
                if raw_token is not None:
                    minted_tokens.append((conv.id, getattr(conv, "slug", None) or "", raw_token))
            updated += 1

        print(
            f"\nDone. updated={updated} already_ok={skipped_ok} apply={apply}"
        )
        if apply and minted_tokens:
            print("\nNewly-minted share URLs (record these; they cannot be recovered later):")
            for conv_id, slug, raw_token in minted_tokens:
                print(f"  conversation_id={conv_id} slug={slug} share_url=/share/conversation/{raw_token}")
        return 0
    finally:
        db.close()


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--apply",
        action="store_true",
        help="Persist changes (default is dry-run: print planned updates only).",
    )
    args = p.parse_args()
    if not args.apply:
        print("Dry run (no DB writes). Pass --apply to commit.\n")
    return run(apply=args.apply)


if __name__ == "__main__":
    raise SystemExit(main())
