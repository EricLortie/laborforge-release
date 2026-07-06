"""Post-seed federation peering (e.g. dev -> prod discovery peer).

A ``FederatedPeer`` row needs the remote instance's ``instance_id`` and
``public_key``, which are FETCHED from the live remote at registration time —
they can't be hardcoded in a seed. So peering runs as a post-seed step, not a
static seed row: for each peer the active seed contract declares under
``federation.seed_peers`` (see ``seed_contracts.py``), verify the remote's
Instance Card and create a verified ``FederatedPeer``.

Design notes:
- **Fail-open**: if the remote is unreachable / unverifiable, log and skip — the
  seed must never fail because prod was briefly down. Dev simply isn't linked
  yet; re-run this module (or the next reset) to establish the link.
- **Idempotent**: skips peers that already exist (by base_url or instance_id),
  so it's safe to run on every reset.
- Mirrors the field set of ``modules/api/federation.py::add_peer`` (the proven
  REST path) so a seeded peer is bit-identical to a manually-added one.

Run standalone (after a seed):  python -m modules.seeding.seed_federation_peers
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def resolve_federation_seed_peers(
    contract_peers: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Merge contract-declared peers with optional FEDERATION_SEED_PEERS env override.

    FEDERATION_SEED_PEERS is a comma-separated list of base URLs for ad-hoc
    reciprocal registration (e.g. prod registering a tunnel URL for local dev).
    Each env URL is registered as verified unless the contract entry specifies
    a trust_level.
    """
    peers: List[Dict[str, Any]] = list(contract_peers or [])
    raw = (os.getenv("FEDERATION_SEED_PEERS") or "").strip()
    if not raw:
        return peers

    seen = {str(p.get("base_url") or "").strip().rstrip("/") for p in peers}
    for entry in raw.split(","):
        base_url = entry.strip().rstrip("/")
        if not base_url or base_url in seen:
            continue
        peers.append({"base_url": base_url, "trust_level": "verified"})
        seen.add(base_url)
    return peers


def seed_federation_peers(
    db,
    peers: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Register the active seed contract's ``federation.seed_peers`` as peers.

    Args:
        db: SQLAlchemy session.
        peers: Explicit peer list (each needs ``base_url``); when None, read
            from the active seed contract's ``federation_seed_peers``.

    Returns a summary dict (registered / skipped_existing / unreachable / errors).
    """
    from modules.models import FederatedPeer
    from modules.services.platform_instance_service import PlatformInstanceService

    if peers is None:
        try:
            from modules.seeding.seed_contracts import get_active_seed_contract

            contract_peers = get_active_seed_contract().federation_seed_peers
            peers = resolve_federation_seed_peers(contract_peers)
        except Exception as exc:  # contract unreadable — nothing to do, fail open
            logger.warning("[FED_SEED] could not load seed contract: %s", exc)
            peers = resolve_federation_seed_peers([])

    result: Dict[str, Any] = {
        "registered": [],
        "skipped_existing": [],
        "unreachable": [],
        "errors": [],
    }
    if not peers:
        return result

    svc = PlatformInstanceService(db)
    for peer in peers:
        base_url = str((peer or {}).get("base_url") or "").strip().rstrip("/")
        if not base_url:
            continue
        try:
            existing = db.query(FederatedPeer).filter(FederatedPeer.base_url == base_url).first()
            if existing:
                requested = str(peer.get("trust_level") or "verified").strip().lower()
                if requested == "trusted" and existing.trust_level == "verified":
                    existing.trust_level = "trusted"
                    db.commit()
                    result["registered"].append(f"{base_url} (trust upgraded)")
                else:
                    result["skipped_existing"].append(base_url)
                continue

            is_valid, card, error = svc.verify_remote_instance(base_url=base_url, timeout=15.0)
            if not is_valid or not card:
                logger.warning(
                    "[FED_SEED] peer %s unreachable/unverified (seed proceeds): %s",
                    base_url, error,
                )
                result["unreachable"].append(base_url)
                continue

            instance_id = card.get("instance_id")
            if instance_id and db.query(FederatedPeer).filter(
                FederatedPeer.instance_id == instance_id
            ).first():
                result["skipped_existing"].append(base_url)
                continue

            now = datetime.now(timezone.utc)
            requested = str(peer.get("trust_level") or "verified").strip().lower()
            # We only reach here when the Instance Card verified, so "unknown"
            # upgrades to "verified" (mirrors add_peer auto-promotion); any other
            # explicit level (e.g. "trusted") is honoured.
            trust = "verified" if requested in ("", "unknown", "verified") else requested

            db.add(FederatedPeer(
                instance_id=instance_id,
                display_name=peer.get("display_name"),
                base_url=base_url,
                public_key=card.get("public_key"),
                key_version=card.get("key_version", 1),
                trust_level=trust,
                last_verified=now,
                last_seen=now,
                is_reachable=True,
                capabilities=card.get("capabilities", {}),
                added_by="seed",
            ))
            db.commit()
            result["registered"].append(base_url)
            logger.info(
                "[FED_SEED] registered federation peer %s (instance_id=%s, trust=%s)",
                base_url, instance_id, trust,
            )
        except Exception as exc:
            try:
                db.rollback()
            except Exception:
                pass
            logger.warning("[FED_SEED] failed to register peer %s (seed proceeds): %s", base_url, exc)
            result["errors"].append(f"{base_url}: {exc}")

    return result


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    from modules.database import SessionLocal

    _db = SessionLocal()
    try:
        summary = seed_federation_peers(_db)
        print(summary)
    finally:
        _db.close()
