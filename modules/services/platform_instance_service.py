"""
Platform Instance Identity + Instance Card

This module provides a minimal foundation for federation:
- A per-installation identity (instance_id + signing keypair)
- A signed, public "Instance Card" describing the installation

Design constraints for the initial rollout:
- No network registration/discovery by default
- Identity is stored in the database (admin ecosystem settings), so it rotates on DB reset/reseed
"""

from __future__ import annotations

import base64
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat
from sqlalchemy.orm import Session

from modules.models import Ecosystem
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PlatformInstanceIdentity:
    instance_id: str
    created_at: datetime
    key_version: int
    public_key_b64: str
    private_key_b64: str
    algorithm: str = "ed25519"


class PlatformInstanceService:
    """
    DB-backed instance identity service.

    Storage location: Ecosystem(id=1).settings["platform_instance"]
    """

    SETTINGS_KEY = "platform_instance"
    CARD_VERSION = "v1"
    SIGNATURE_ALGORITHM = "ed25519"

    def __init__(self, db: Session):
        self.db = db

    # ---------------------------------------------------------------------
    # Public API
    # ---------------------------------------------------------------------
    def ensure_instance_identity(self) -> PlatformInstanceIdentity:
        """
        Ensure the platform instance identity exists (create if missing).
        Identity is stored in admin ecosystem settings, and will rotate on DB reset.
        """
        admin = self.db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        if not admin:
            # This should not happen in seeded environments, but we keep this explicit
            # to prevent silently creating identities in the wrong place.
            raise ValueError("Admin ecosystem (id=1) not found; cannot store platform instance identity")

        settings = admin.settings or {}
        existing = settings.get(self.SETTINGS_KEY)
        parsed = self._parse_identity(existing)
        if parsed:
            return parsed

        identity = self._generate_identity()
        settings = dict(settings)
        settings[self.SETTINGS_KEY] = self._serialize_identity(identity)
        admin.settings = settings
        self.db.add(admin)
        self.db.commit()

        return identity

    def get_instance_card(
        self,
        *,
        base_url: Optional[str] = None,
        include_instance_metadata: bool = True,
        include_organization: bool = True,
    ) -> Dict[str, Any]:
        """
        Build and sign an Instance Card payload.

        Returned dict includes signature material and is safe to publish (no private key).

        Args:
            base_url: Optional base URL for endpoint construction
            include_instance_metadata: Include notes about identity behavior
            include_organization: Include organization membership block (if enrolled)
        """
        identity = self.ensure_instance_identity()
        unsigned_payload = self._build_unsigned_instance_card(identity, base_url=base_url)
        signature_b64 = self._sign_payload(identity, unsigned_payload)

        out: Dict[str, Any] = dict(unsigned_payload)
        out["signature_algorithm"] = self.SIGNATURE_ALGORITHM
        out["signature"] = signature_b64

        if include_instance_metadata:
            out["notes"] = {
                "identity_rotates_on_reset": True,
                "no_network_registration_by_default": True,
            }

        # Include organization membership if enrolled
        if include_organization:
            org_block = self._get_organization_block()
            if org_block:
                out["organization"] = org_block

        return out

    def _get_organization_block(self) -> Optional[Dict[str, Any]]:
        """
        Get organization membership block for inclusion in Instance Card.

        Deferred import to avoid circular dependency.
        """
        try:
            from modules.services.organization_identity_service import OrganizationIdentityService
            org_service = OrganizationIdentityService(self.db)
            return org_service.get_organization_block()
        except Exception as e:
            logger.warning(f"Could not get organization block: {e}")
            return None

    def get_public_instance_metadata(self, *, base_url: Optional[str] = None) -> Dict[str, Any]:
        """
        Small metadata block intended for inclusion in other public responses (e.g., A2A).
        """
        identity = self.ensure_instance_identity()

        instance_card_url, a2a_base = self._compute_public_endpoints(base_url=base_url)

        return {
            "instance_id": identity.instance_id,
            "created_at": identity.created_at.isoformat(),
            "public_key": identity.public_key_b64,
            "key_version": identity.key_version,
            "signature_algorithm": identity.algorithm,
            "instance_card_url": instance_card_url,
            "a2a_base": a2a_base,
            "identity_rotates_on_reset": True,
        }

    def sign_posture_document(self, document: Dict[str, Any]) -> Dict[str, Any]:
        """
        Sign a federation posture document with this node's instance key.

        Embeds ``instance_id`` / ``public_key`` / ``key_version`` (so peers can
        verify against the identity they learned from the Instance Card) and
        signs with the same Ed25519 key and canonical scheme as the card. The
        actual scheme lives in ``modules.federation.doc_signing`` so emitter and
        receiver cannot drift.
        """
        from modules.federation.doc_signing import sign_document

        identity = self.ensure_instance_identity()
        payload = {
            **document,
            "instance_id": identity.instance_id,
            "public_key": identity.public_key_b64,
            "key_version": identity.key_version,
        }
        return sign_document(payload, identity.private_key_b64)

    # ---------------------------------------------------------------------
    # Identity storage helpers
    # ---------------------------------------------------------------------
    def _parse_identity(self, raw: Any) -> Optional[PlatformInstanceIdentity]:
        if not isinstance(raw, dict):
            return None

        try:
            instance_id = str(raw.get("instance_id") or "").strip()
            public_key_b64 = str(raw.get("public_key_b64") or "").strip()
            private_key_b64 = str(raw.get("private_key_b64") or "").strip()
            algorithm = str(raw.get("algorithm") or "").strip() or self.SIGNATURE_ALGORITHM
            key_version = int(raw.get("key_version") or 1)
            created_at_raw = raw.get("created_at")

            if not instance_id or not public_key_b64 or not private_key_b64:
                return None
            if algorithm != self.SIGNATURE_ALGORITHM:
                logger.warning("Unsupported platform_instance algorithm: %s", algorithm)
                return None

            created_at = self._parse_datetime(created_at_raw) or datetime.now(timezone.utc)

            return PlatformInstanceIdentity(
                instance_id=instance_id,
                created_at=created_at,
                key_version=key_version,
                public_key_b64=public_key_b64,
                private_key_b64=private_key_b64,
                algorithm=algorithm,
            )
        except Exception:
            return None

    def _serialize_identity(self, identity: PlatformInstanceIdentity) -> Dict[str, Any]:
        return {
            "instance_id": identity.instance_id,
            "created_at": identity.created_at.isoformat(),
            "key_version": identity.key_version,
            "public_key_b64": identity.public_key_b64,
            "private_key_b64": identity.private_key_b64,
            "algorithm": identity.algorithm,
        }

    def _generate_identity(self) -> PlatformInstanceIdentity:
        private_key = Ed25519PrivateKey.generate()
        public_key = private_key.public_key()

        public_bytes = public_key.public_bytes(encoding=Encoding.Raw, format=PublicFormat.Raw)
        private_bytes = private_key.private_bytes(
            encoding=Encoding.Raw,
            format=PrivateFormat.Raw,
            encryption_algorithm=NoEncryption(),
        )

        return PlatformInstanceIdentity(
            instance_id=str(uuid4()),
            created_at=datetime.now(timezone.utc),
            key_version=1,
            public_key_b64=self._b64(public_bytes),
            private_key_b64=self._b64(private_bytes),
            algorithm=self.SIGNATURE_ALGORITHM,
        )

    # ---------------------------------------------------------------------
    # Signing helpers
    # ---------------------------------------------------------------------
    def _sign_payload(self, identity: PlatformInstanceIdentity, payload: Dict[str, Any]) -> str:
        private_key = self._load_private_key(identity.private_key_b64)
        canonical = self._canonical_json(payload)
        signature = private_key.sign(canonical)
        return self._b64(signature)

    def _sign_raw(self, identity: PlatformInstanceIdentity, data: bytes) -> bytes:
        """
        Sign raw bytes with the instance's Ed25519 key.

        Used for JWS signatures where the signing input is pre-formatted.

        Args:
            identity: Platform instance identity with private key
            data: Raw bytes to sign

        Returns:
            Raw signature bytes (not base64 encoded)
        """
        private_key = self._load_private_key(identity.private_key_b64)
        return private_key.sign(data)

    def _load_private_key(self, private_key_b64: str) -> Ed25519PrivateKey:
        raw = self._b64decode(private_key_b64)
        return Ed25519PrivateKey.from_private_bytes(raw)

    # ---------------------------------------------------------------------
    # Instance Card construction
    # ---------------------------------------------------------------------
    def _build_unsigned_instance_card(self, identity: PlatformInstanceIdentity, *, base_url: Optional[str]) -> Dict[str, Any]:
        instance_card_url, a2a_base = self._compute_public_endpoints(base_url=base_url)
        posture_url = (
            f"{base_url.rstrip('/')}/api/public/posture"
            if base_url
            else "/api/public/posture"
        )
        now = datetime.now(timezone.utc)
        return {
            "card_version": self.CARD_VERSION,
            "generated_at": now.isoformat(),
            "instance_id": identity.instance_id,
            "public_key": identity.public_key_b64,
            "key_version": identity.key_version,
            "endpoints": {
                "instance_card_url": instance_card_url,
                "a2a_base": a2a_base,
                # Signed-document posture attestation (federation node posture).
                # Peers that don't recognise this key simply ignore it.
                "posture_url": posture_url,
            },
        }

    def _compute_public_endpoints(self, *, base_url: Optional[str]) -> Tuple[str, str]:
        if base_url:
            b = base_url.rstrip("/")
            return f"{b}/api/public/instance", f"{b}/a2a/v1"

        # Relative paths are always valid; callers can choose to present absolute URLs.
        return "/api/public/instance", "/a2a/v1"

    # ---------------------------------------------------------------------
    # Instance Card Verification (for validating remote instances)
    # ---------------------------------------------------------------------
    def verify_instance_card(self, card: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
        """
        Verify an Instance Card's signature.

        This is used to validate Instance Cards from remote instances during
        federation handshakes.

        Args:
            card: The Instance Card JSON payload to verify

        Returns:
            Tuple of (is_valid, error_message).
            If valid: (True, None)
            If invalid: (False, "error description")
        """
        try:
            # Extract required fields
            public_key_b64 = card.get("public_key", "")
            signature_b64 = card.get("signature", "")
            signature_algorithm = card.get("signature_algorithm", "")

            if not public_key_b64:
                return False, "Missing public_key field"
            if not signature_b64:
                return False, "Missing signature field"
            if signature_algorithm != self.SIGNATURE_ALGORITHM:
                return False, f"Unsupported signature algorithm: {signature_algorithm}"

            # Reconstruct the unsigned payload (everything except signature fields and notes)
            unsigned = {
                k: v for k, v in card.items()
                if k not in ("signature", "signature_algorithm", "notes")
            }

            # Verify the signature
            public_key = Ed25519PublicKey.from_public_bytes(self._b64decode(public_key_b64))
            canonical = self._canonical_json(unsigned)
            signature_bytes = self._b64decode(signature_b64)

            public_key.verify(signature_bytes, canonical)

            return True, None

        except InvalidSignature:
            return False, "Signature verification failed"
        except ValueError as e:
            return False, f"Invalid key or signature format: {e}"
        except Exception as e:
            logger.warning(f"Instance Card verification error: {e}", exc_info=True)
            return False, f"Verification error: {e}"

    def verify_remote_instance(self, base_url: str, timeout: float = 10.0) -> Tuple[bool, Optional[Dict[str, Any]], Optional[str]]:
        """
        Fetch and verify an Instance Card from a remote instance.

        Args:
            base_url: Base URL of the remote instance (e.g., "https://other.laborforge.io")
            timeout: HTTP timeout in seconds

        Returns:
            Tuple of (is_valid, instance_card, error_message).
            If valid: (True, card_dict, None)
            If invalid: (False, None, "error description")
        """
        import urllib.request
        import urllib.error

        url = f"{base_url.rstrip('/')}/api/public/instance"

        try:
            req = urllib.request.Request(url=url, method="GET")
            req.add_header("Accept", "application/json")

            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                card = json.loads(raw.decode("utf-8", errors="replace"))

                # Verify the card
                is_valid, error = self.verify_instance_card(card)
                if not is_valid:
                    return False, None, f"Invalid Instance Card: {error}"

                return True, card, None

        except urllib.error.URLError as e:
            return False, None, f"Failed to fetch Instance Card: {e}"
        except json.JSONDecodeError as e:
            return False, None, f"Invalid JSON response: {e}"
        except Exception as e:
            logger.warning(f"Remote instance verification error for {base_url}: {e}", exc_info=True)
            return False, None, f"Verification error: {e}"

    # ---------------------------------------------------------------------
    # Utilities
    # ---------------------------------------------------------------------
    def _canonical_json(self, payload: Dict[str, Any]) -> bytes:
        """Delegate to the canonical federation signing encoder."""
        from modules.federation.doc_signing import canonical_json
        return canonical_json(payload)

    def _parse_datetime(self, raw: Any) -> Optional[datetime]:
        if isinstance(raw, datetime):
            return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
        if isinstance(raw, str) and raw.strip():
            try:
                dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except Exception:
                return None
        return None

    def _b64(self, raw: bytes) -> str:
        from modules.federation.doc_signing import b64encode
        return b64encode(raw)

    def _b64decode(self, text: str) -> bytes:
        padded = text + ("=" * (-len(text) % 4))
        return base64.urlsafe_b64decode(padded.encode("ascii"))


