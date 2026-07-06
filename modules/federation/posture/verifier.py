"""
Posture document verification (receiver side).

Treats the document as UNTRUSTED peer input: never crashes, always returns a
structured result. Verification is layered:

1. **Node signature** — proves the document was signed by the key it carries.
2. **Identity binding** — the caller supplies the ``expected_public_key`` /
   ``expected_instance_id`` it learned from the peer's Instance Card, so a
   valid-but-unknown key is flagged (``identity_bound=False``).
3. **Per-facet evidence** — for ``governance_agents``, each agent's embedded
   platform-signed manifest is re-verified against the well-known platform
   public key (``keys/manifest_public.pem``). This is independent of whatever
   the emitting node claimed.

Live-state claims (active / default_branch) are node-asserted: surfaced, not
independently provable from a single document.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from modules.federation.doc_signing import verify_signed_document
from modules.federation.posture._paths import (
    PLATFORM_PUBLIC_KEY_PATH,
    PLATFORM_ROOT_PUBLIC_KEY_PATH,
)
from modules.federation.posture.schema import FACET_GOVERNANCE_AGENTS

logger = logging.getLogger(__name__)


@dataclass
class AgentClaimVerification:
    slug: str
    roles: List[str] = field(default_factory=list)
    active: bool = False  # node-asserted
    default_branch: bool = False  # node-asserted
    provenance_verified: bool = False  # we re-verified the platform signature
    provenance_error: Optional[str] = None
    key_fingerprint_ok: Optional[bool] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "slug": self.slug,
            "roles": self.roles,
            "active": self.active,
            "default_branch": self.default_branch,
            "provenance_verified": self.provenance_verified,
            "provenance_error": self.provenance_error,
            "key_fingerprint_ok": self.key_fingerprint_ok,
        }


@dataclass
class FacetVerification:
    type: str
    schema_version: Optional[int]
    ok: bool
    error: Optional[str] = None


@dataclass
class PostureVerificationResult:
    signature_valid: bool
    signature_error: Optional[str]
    instance_id: Optional[str]
    public_key: Optional[str]
    identity_bound: Optional[bool]
    posture_version: Optional[str]
    facets: List[FacetVerification] = field(default_factory=list)
    governance_agents: List[AgentClaimVerification] = field(default_factory=list)
    # True  → embedded manifests verified against the pinned platform release
    #         root key (canonical-authenticity provenance, trust model B).
    # False → verified against a per-environment key (integrity only — dev, or
    #         a node whose bundle isn't release-signed).
    # None  → no governance facet / no key available.
    provenance_root_pinned: Optional[bool] = None

    @property
    def ok(self) -> bool:
        """Document is authentic, well-formed, and from the expected identity.

        Does NOT require every agent's provenance to verify — that is content
        the receiver weighs, surfaced in ``governance_agents``.
        """
        return (
            self.signature_valid
            and self.identity_bound is not False
            and all(f.ok for f in self.facets)
        )

    def summary(self) -> Dict[str, Any]:
        gov = self.governance_agents
        return {
            "ok": self.ok,
            "signature_valid": self.signature_valid,
            "signature_error": self.signature_error,
            "instance_id": self.instance_id,
            "identity_bound": self.identity_bound,
            "posture_version": self.posture_version,
            "facets": [
                {"type": f.type, "schema_version": f.schema_version, "ok": f.ok, "error": f.error}
                for f in self.facets
            ],
            "governance_agents": {
                "total": len(gov),
                "provenance_verified": sum(1 for a in gov if a.provenance_verified),
                "root_pinned": self.provenance_root_pinned,
                "active": sum(1 for a in gov if a.active),
                "default_branch": sum(1 for a in gov if a.default_branch),
                "agents": [a.to_dict() for a in gov],
            },
        }


def _load_manifest_verifier(public_key_path: Optional[Path]):
    """Resolve the key used to verify embedded manifests (trust model B).

    Resolution order:
      1. explicit ``public_key_path`` (caller-supplied authority — e.g. a peer's
         pinned key) → treated as root-pinned
      2. the pinned platform release root key → root-pinned
      3. the per-environment key → NOT root-pinned (integrity only; dev)

    Returns ``(verifier, error, root_pinned)``.
    """
    if public_key_path is not None:
        path, root_pinned = Path(public_key_path), True
    elif PLATFORM_ROOT_PUBLIC_KEY_PATH.exists():
        path, root_pinned = PLATFORM_ROOT_PUBLIC_KEY_PATH, True
    elif PLATFORM_PUBLIC_KEY_PATH.exists():
        path, root_pinned = PLATFORM_PUBLIC_KEY_PATH, False
    else:
        return None, "no platform public key available", False
    try:
        from modules.import_package.signature_verifier import (
            ManifestSignatureVerifier,
        )

        return ManifestSignatureVerifier(public_key_path=path), None, root_pinned
    except Exception as e:  # pragma: no cover - defensive
        return None, f"could not load platform verifier: {e}", False


def _verify_governance_facet(
    data: Dict[str, Any], public_key_path: Optional[Path]
) -> Tuple[List[AgentClaimVerification], bool]:
    verifier, load_err, root_pinned = _load_manifest_verifier(public_key_path)
    expected_fp = verifier.get_key_fingerprint() if verifier else None

    out: List[AgentClaimVerification] = []
    for entry in (data.get("agents") or []):
        if not isinstance(entry, dict):
            continue
        prov = entry.get("provenance") or {}
        manifest = prov.get("manifest") if isinstance(prov, dict) else None

        provenance_verified = False
        provenance_error: Optional[str] = None
        fingerprint_ok: Optional[bool] = None

        if verifier is None:
            provenance_error = load_err
        elif not isinstance(manifest, dict):
            provenance_error = "no manifest evidence embedded"
        else:
            ok, err = verifier.verify_manifest_dict(manifest)
            provenance_verified = ok
            provenance_error = err
            claimed_fp = (manifest.get("signature_metadata") or {}).get(
                "key_fingerprint"
            )
            if expected_fp and claimed_fp:
                fingerprint_ok = expected_fp == claimed_fp

        out.append(
            AgentClaimVerification(
                slug=str(entry.get("slug") or "?"),
                roles=list(entry.get("roles") or []),
                active=bool(entry.get("active")),
                default_branch=bool(entry.get("default_branch")),
                provenance_verified=provenance_verified,
                provenance_error=provenance_error,
                key_fingerprint_ok=fingerprint_ok,
            )
        )
    return out, root_pinned


def verify_posture_document(
    document: Any,
    *,
    platform_public_key_path: Optional[Path] = None,
    expected_instance_id: Optional[str] = None,
    expected_public_key: Optional[str] = None,
) -> PostureVerificationResult:
    if not isinstance(document, dict):
        return PostureVerificationResult(
            signature_valid=False,
            signature_error="document is not an object",
            instance_id=None,
            public_key=None,
            identity_bound=None,
            posture_version=None,
        )

    sig_ok, sig_err = verify_signed_document(document)
    instance_id = document.get("instance_id")
    public_key = document.get("public_key")

    identity_bound: Optional[bool] = None
    if expected_public_key is not None or expected_instance_id is not None:
        identity_bound = True
        if expected_public_key is not None and public_key != expected_public_key:
            identity_bound = False
        if expected_instance_id is not None and instance_id != expected_instance_id:
            identity_bound = False

    result = PostureVerificationResult(
        signature_valid=sig_ok,
        signature_error=sig_err,
        instance_id=instance_id,
        public_key=public_key,
        identity_bound=identity_bound,
        posture_version=document.get("posture_version"),
    )

    for facet in (document.get("facets") or []):
        if not isinstance(facet, dict):
            result.facets.append(FacetVerification("?", None, False, "malformed facet"))
            continue
        ftype = facet.get("type") or "?"
        fver = facet.get("schema_version")
        # A well-formed facet is structurally ok; unknown types are tolerated
        # (forward compatibility) — we just don't deep-verify them.
        result.facets.append(FacetVerification(ftype, fver, True, None))
        if ftype == FACET_GOVERNANCE_AGENTS:
            data = facet.get("data") or {}
            if isinstance(data, dict):
                claims, root_pinned = _verify_governance_facet(
                    data, platform_public_key_path
                )
                result.governance_agents = claims
                result.provenance_root_pinned = root_pinned

    return result
