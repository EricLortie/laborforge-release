"""
did:web identifiers and DID documents for the instance and its agents.

did:web maps an HTTPS origin (and optional path) to a DID:
  did:web:node.example.org            -> https://node.example.org/.well-known/did.json
  did:web:node.example.org:agents:foo -> https://node.example.org/agents/foo/did.json
Ports are percent-encoded (`:` -> `%3A`) per the did:web method spec.

The instance's Ed25519 key (from PlatformInstanceService — DB-backed, the same
key that signs the Instance Card and posture document) is published as the
DID's verification method, so the DID and the Instance Card are one identity.
"""

from __future__ import annotations

from typing import Any, Dict, Optional
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from modules.federation.doc_signing import b64decode
from modules.federation.identity.multikey import encode_ed25519_multikey

DID_CONTEXT = [
    "https://www.w3.org/ns/did/v1",
    "https://w3id.org/security/multikey/v1",
]


def _did_host(base_url: str) -> str:
    """Return the did:web host[+path] portion for a base URL.

    netloc port -> %3A; any base path becomes colon-joined did segments.
    """
    parts = urlsplit(base_url if "://" in base_url else f"https://{base_url}")
    host = parts.netloc.replace(":", "%3A")
    path = parts.path.strip("/")
    if path:
        host = host + ":" + ":".join(path.split("/"))
    return host


def instance_did(base_url: str) -> str:
    return "did:web:" + _did_host(base_url)


def agent_did(base_url: str, slug: str) -> str:
    return instance_did(base_url) + ":agents:" + slug


def user_did(base_url: str, user_id: int) -> str:
    return instance_did(base_url) + ":users:" + str(user_id)


def build_user_did_document(*, base_url: str, user_id: int) -> Dict[str, Any]:
    """Individual-tier (lean) DID document for a user.

    The user holds no own keypair yet, so the DID is controlled by the instance
    key (the node asserts on the user's behalf via the instance-issued role
    credential). Portable/credible-exit user keys are a deferred fast-follow.
    NOT served publicly — returned only to the authenticated user themselves to
    avoid leaking user enumeration.
    """
    did = user_did(base_url, user_id)
    inst = instance_did(base_url)
    return {
        "@context": DID_CONTEXT,
        "id": did,
        "controller": inst,
        "assertionMethod": [f"{inst}#key-1"],
    }


def build_instance_did_document(db: Session, *, base_url: str) -> Dict[str, Any]:
    """Build the instance DID document served at /.well-known/did.json."""
    from modules.services.platform_instance_service import PlatformInstanceService

    identity = PlatformInstanceService(db).ensure_instance_identity()
    raw_pub = b64decode(identity.public_key_b64)
    multikey = encode_ed25519_multikey(raw_pub)

    did = instance_did(base_url)
    vm_id = f"{did}#key-1"
    base = base_url.rstrip("/")

    return {
        "@context": DID_CONTEXT,
        "id": did,
        "verificationMethod": [
            {
                "id": vm_id,
                "type": "Multikey",
                "controller": did,
                "publicKeyMultibase": multikey,
            }
        ],
        "assertionMethod": [vm_id],
        "authentication": [vm_id],
        "service": [
            {"id": f"{did}#nodeinfo", "type": "NodeInfo",
             "serviceEndpoint": f"{base}/.well-known/nodeinfo"},
            {"id": f"{did}#posture", "type": "LaborForgePosture",
             "serviceEndpoint": f"{base}/api/public/posture"},
            {"id": f"{did}#posture-credential", "type": "LaborForgePostureCredential",
             "serviceEndpoint": f"{base}/.well-known/laborforge/posture"},
            {"id": f"{did}#instance-card", "type": "LaborForgeInstanceCard",
             "serviceEndpoint": f"{base}/api/public/instance"},
            {"id": f"{did}#a2a", "type": "A2A",
             "serviceEndpoint": f"{base}/a2a/v1"},
        ],
    }


def federation_base_url() -> str:
    """Public base URL for federation identity (matches the NodeInfo/Instance
    Card host). Reads AP_DOMAIN so did:web hosts are consistent across surfaces."""
    import os

    return f"https://{os.getenv('AP_DOMAIN', 'laborforge.io')}"


def agent_is_federatable(agent: Any) -> bool:
    """Only listed, active, publicly-accessible agents get a federated identity —
    internal/private agents must not leak a did:web document."""
    return (
        bool(getattr(agent, "listed", False))
        and bool(getattr(agent, "is_active", False))
        and getattr(agent, "access_level", None) in ("public", "authenticated", "inherit")
    )


def build_agent_directory(db: Session, *, base_url: str) -> Dict[str, Any]:
    """List the node's federatable agents with their DIDs and card URLs.

    Tier-3 discovery: peers resolve each agent's did:web document and (in
    Phase 4) its provenance credential. A2A represents agents as skills within
    the single composite Agent Card, so each entry links that card.
    """
    from modules.models import Agent

    base = base_url.rstrip("/")
    entries = []
    for agent in db.query(Agent).filter(Agent.listed == True).all():  # noqa: E712
        if not agent_is_federatable(agent):
            continue
        entries.append({
            "slug": agent.slug,
            "name": agent.name,
            "did": agent_did(base_url, agent.slug),
            "did_url": f"{base}/agents/{agent.slug}/did.json",
            "a2a_card_url": f"{base}/.well-known/agent.json",
            "provenance_url": f"{base}/agents/{agent.slug}/credentials/provenance",
        })
    entries.sort(key=lambda e: e["slug"])
    return {"agents": entries, "count": len(entries)}


def build_agent_did_document(
    *, base_url: str, slug: str, public_key_multibase: Optional[str] = None
) -> Dict[str, Any]:
    """Build an agent DID document (tier 3).

    Phase 1 stub: agents do not yet hold their own keypair, so by default the
    agent DID is controlled by the instance key (the node asserts on the agent's
    behalf). When per-agent keys land, pass ``public_key_multibase``.
    """
    did = agent_did(base_url, slug)
    inst = instance_did(base_url)
    base = base_url.rstrip("/")
    vm_id = f"{inst}#key-1"  # controlled by the instance key for now
    doc: Dict[str, Any] = {
        "@context": DID_CONTEXT,
        "id": did,
        "controller": inst,
        "assertionMethod": [vm_id],
        "service": [
            {"id": f"{did}#a2a-card", "type": "A2AAgentCard",
             "serviceEndpoint": f"{base}/.well-known/agent.json"},
            {"id": f"{did}#provenance", "type": "LaborForgeAgentProvenanceCredential",
             "serviceEndpoint": f"{base}/agents/{slug}/credentials/provenance"},
        ],
    }
    if public_key_multibase:
        agent_vm = f"{did}#key-1"
        doc["verificationMethod"] = [{
            "id": agent_vm, "type": "Multikey", "controller": did,
            "publicKeyMultibase": public_key_multibase,
        }]
        doc["assertionMethod"] = [agent_vm]
    return doc
