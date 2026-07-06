"""
W3C Bitstring Status List v1.0 — revocation/suspension for federation VCs.

A status list is itself a Verifiable Credential whose ``credentialSubject``
carries a GZIP-compressed, multibase-base64url bitstring; each issued credential
references it via a ``credentialStatus`` (BitstringStatusListEntry) and a
``statusListIndex``. Bit set (1) = status true (revoked/suspended).

Refs: https://www.w3.org/TR/vc-bitstring-status-list/
"""

from __future__ import annotations

import base64
import gzip
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

# 16 KB minimum uncompressed bitstring (herd privacy), per the spec.
DEFAULT_LENGTH_BITS = 131072
VALID_PURPOSES = ("revocation", "suspension")

STATUS_LIST_CREDENTIAL_TYPE = "BitstringStatusListCredential"
STATUS_LIST_SUBJECT_TYPE = "BitstringStatusList"
STATUS_LIST_ENTRY_TYPE = "BitstringStatusListEntry"

# admin-ecosystem settings key holding the revoked-index sets per purpose.
SETTINGS_KEY = "federation_status_list"


def _b64url_nopad(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def encode_bitstring(set_indices: Iterable[int], length: int = DEFAULT_LENGTH_BITS) -> str:
    """Indices set → multibase('u') base64url-no-pad of GZIP(bitstring).

    Index 0 is the most-significant bit of byte 0 (left-to-right). GZIP mtime is
    pinned to 0 so the output is deterministic (the status list VC is signed).
    """
    buf = bytearray((length + 7) // 8)
    for i in set_indices:
        if 0 <= i < length:
            buf[i // 8] |= 1 << (7 - (i % 8))
    compressed = gzip.compress(bytes(buf), compresslevel=9, mtime=0)
    return "u" + _b64url_nopad(compressed)


def decode_bitstring(encoded: str) -> Tuple[Set[int], int]:
    """Return (set-bit indices, bit length)."""
    if encoded.startswith("u"):
        encoded = encoded[1:]
    raw = gzip.decompress(_b64url_decode(encoded))
    indices: Set[int] = set()
    for byte_index, byte in enumerate(raw):
        for bit in range(8):
            if byte & (1 << (7 - bit)):
                indices.add(byte_index * 8 + bit)
    return indices, len(raw) * 8


def is_set(encoded: str, index: int) -> bool:
    if encoded.startswith("u"):
        encoded = encoded[1:]
    raw = gzip.decompress(_b64url_decode(encoded))
    if index < 0 or index >= len(raw) * 8:
        return False
    return bool(raw[index // 8] & (1 << (7 - (index % 8))))


def status_list_url(base_url: str, purpose: str) -> str:
    return f"{base_url.rstrip('/')}/.well-known/laborforge/status/{purpose}"


def status_list_entry(base_url: str, purpose: str, index: int) -> Dict[str, Any]:
    """The ``credentialStatus`` object an issued credential embeds."""
    url = status_list_url(base_url, purpose)
    return {
        "id": f"{url}#{index}",
        "type": STATUS_LIST_ENTRY_TYPE,
        "statusPurpose": purpose,
        "statusListIndex": str(index),
        "statusListCredential": url,
    }


def check_status(status_list_credential: Dict[str, Any], index: int) -> bool:
    """True if ``index`` is set (revoked/suspended) in the status list VC."""
    encoded = (status_list_credential.get("credentialSubject") or {}).get("encodedList", "")
    return is_set(encoded, index) if encoded else False


def build_status_list_credential(
    db: Session,
    *,
    base_url: str,
    purpose: str,
    revoked_indices: Iterable[int],
    created: Optional[datetime] = None,
    length: int = DEFAULT_LENGTH_BITS,
) -> Dict[str, Any]:
    """Build + sign a BitstringStatusListCredential for a status purpose."""
    from modules.federation.identity.did_web import instance_did
    from modules.federation.vc.data_integrity import add_proof
    from modules.federation.vc.posture_credential import LABORFORGE_CONTEXT, VC_V2_CONTEXT
    from modules.services.platform_instance_service import PlatformInstanceService

    if purpose not in VALID_PURPOSES:
        raise ValueError(f"unsupported status purpose: {purpose}")

    did = instance_did(base_url)
    url = status_list_url(base_url, purpose)
    created = created or datetime.now(timezone.utc)
    valid_from = created.isoformat()

    vc: Dict[str, Any] = {
        "@context": [VC_V2_CONTEXT, LABORFORGE_CONTEXT],
        "type": ["VerifiableCredential", STATUS_LIST_CREDENTIAL_TYPE],
        "issuer": did,
        "validFrom": valid_from,
        "credentialSubject": {
            "id": f"{url}#list",
            "type": STATUS_LIST_SUBJECT_TYPE,
            "statusPurpose": purpose,
            "encodedList": encode_bitstring(revoked_indices, length),
        },
    }
    identity = PlatformInstanceService(db).ensure_instance_identity()
    return add_proof(
        vc,
        private_key_b64=identity.private_key_b64,
        verification_method=f"{did}#key-1",
        created=valid_from,
    )


# ---------------------------------------------------------------------------
# Revoked-index store (admin-ecosystem settings; operator action, not a GET).
# ---------------------------------------------------------------------------
def get_revoked_indices(db: Session, purpose: str) -> List[int]:
    from modules.constants import ADMIN_ECOSYSTEM_ID
    from modules.models import Ecosystem

    admin = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    settings = (admin.settings or {}) if admin else {}
    return list((settings.get(SETTINGS_KEY) or {}).get(purpose) or [])


def set_credential_status(db: Session, *, purpose: str, index: int, revoked: bool = True) -> List[int]:
    """Revoke/restore a credential index. Persists to admin settings."""
    from modules.constants import ADMIN_ECOSYSTEM_ID
    from modules.models import Ecosystem

    if purpose not in VALID_PURPOSES:
        raise ValueError(f"unsupported status purpose: {purpose}")
    admin = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    if not admin:
        raise ValueError("admin ecosystem not found")
    settings = dict(admin.settings or {})
    store = dict(settings.get(SETTINGS_KEY) or {})
    current = set(store.get(purpose) or [])
    if revoked:
        current.add(int(index))
    else:
        current.discard(int(index))
    store[purpose] = sorted(current)
    settings[SETTINGS_KEY] = store
    admin.settings = settings
    db.add(admin)
    db.commit()
    return store[purpose]
