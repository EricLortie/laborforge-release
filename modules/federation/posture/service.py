"""
PostureService — build, self-test (loopback), fetch+verify a peer, ingest.

Single-env testability is the point: ``self_test`` builds the local document,
round-trips it through JSON, and verifies it exactly as a peer would (using our
own Instance Card identity as the "expected" identity). That exercises the full
emit→verify path with one node. When a second instance exists,
``fetch_and_verify_remote`` runs the identical verification against the real
peer's ``/api/public/posture`` — no code change.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional, Tuple

from sqlalchemy.orm import Session

from modules.federation.posture.builder import build_unsigned_document
from modules.federation.posture.verifier import (
    PostureVerificationResult,
    verify_posture_document,
)

logger = logging.getLogger(__name__)

POSTURE_PATH = "/api/public/posture"


class PostureService:
    def __init__(self, db: Session):
        self.db = db

    # -- emit --------------------------------------------------------------
    def build_local(self, *, base_url: Optional[str] = None) -> Dict[str, Any]:
        """Build and node-sign this installation's posture document."""
        from modules.services.platform_instance_service import (
            PlatformInstanceService,
        )

        unsigned = build_unsigned_document(self.db, base_url=base_url)
        return PlatformInstanceService(self.db).sign_posture_document(unsigned)

    # -- local loopback self-test -----------------------------------------
    def self_test(self, *, base_url: Optional[str] = None) -> Dict[str, Any]:
        """Build → serialize → verify as a peer would, against our own identity.

        Returns ``{"ok", "document", "verification"}``. Lets a single dev
        instance prove the whole contract before any second node exists.
        """
        from modules.services.platform_instance_service import (
            PlatformInstanceService,
        )

        document = self.build_local(base_url=base_url)
        # Simulate the over-the-wire round trip.
        wire = json.loads(json.dumps(document))

        identity = PlatformInstanceService(self.db).ensure_instance_identity()
        result = verify_posture_document(
            wire,
            expected_instance_id=identity.instance_id,
            expected_public_key=identity.public_key_b64,
        )
        return {"ok": result.ok, "document": wire, "verification": result.summary()}

    # -- receive -----------------------------------------------------------
    def fetch_and_verify_remote(
        self,
        base_url: str,
        *,
        expected_instance_id: Optional[str] = None,
        expected_public_key: Optional[str] = None,
        timeout: float = 10.0,
    ) -> Tuple[Optional[Dict[str, Any]], PostureVerificationResult]:
        """Fetch ``/api/public/posture`` from a peer and verify it.

        ``expected_*`` should come from the peer's FederatedPeer row (learned
        from its Instance Card) so the node signature is bound to a known
        identity.
        """
        import urllib.error
        import urllib.request

        url = f"{base_url.rstrip('/')}{POSTURE_PATH}"
        try:
            req = urllib.request.Request(url=url, method="GET")
            req.add_header("Accept", "application/json")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                document = json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception as e:
            return None, PostureVerificationResult(
                signature_valid=False,
                signature_error=f"fetch failed: {e}",
                instance_id=None,
                public_key=None,
                identity_bound=None,
                posture_version=None,
            )

        result = verify_posture_document(
            document,
            expected_instance_id=expected_instance_id,
            expected_public_key=expected_public_key,
        )
        return document, result

    def ingest_into_peer(
        self,
        peer,
        document: Dict[str, Any],
        result: PostureVerificationResult,
    ) -> None:
        """Persist a verified posture summary onto a FederatedPeer.

        Stored in the existing ``capabilities`` JSONB (no migration). Peers'
        trust scoring can read ``capabilities['posture']`` to weight the node's
        governance robustness; we never write a self-assigned score.
        """
        caps = dict(peer.capabilities or {})
        caps["posture"] = {
            "posture_version": document.get("posture_version"),
            "generated_at": document.get("generated_at"),
            "verification": result.summary(),
        }
        peer.capabilities = caps
        self.db.add(peer)
        self.db.commit()
