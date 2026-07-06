"""Receiver-side posture verification, using a synthetic node key and the real
platform-signed manifest as embedded provenance evidence."""

from __future__ import annotations

import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

from modules.federation.doc_signing import b64encode, sign_document
from modules.federation.posture._paths import (
    PACKAGES_DIR,
    PLATFORM_PUBLIC_KEY_PATH,
)
from modules.federation.posture.manifests import ManifestIndex
from modules.federation.posture.schema import (
    FACET_GOVERNANCE_AGENTS,
    GOVERNANCE_AGENTS_SCHEMA_VERSION,
)
from modules.federation.posture.verifier import verify_posture_document


def _node_keypair():
    priv = Ed25519PrivateKey.generate()
    priv_b64 = b64encode(priv.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()))
    pub_b64 = b64encode(priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
    return priv_b64, pub_b64


def _doc_with_agent(priv_b64, pub_b64, agent_entry):
    payload = {
        "posture_version": "v1",
        "instance_id": "node-A",
        "public_key": pub_b64,
        "generated_at": "2026-06-15T00:00:00+00:00",
        "facets": [
            {
                "type": FACET_GOVERNANCE_AGENTS,
                "schema_version": GOVERNANCE_AGENTS_SCHEMA_VERSION,
                "data": {"roles_present": agent_entry["roles"], "agents": [agent_entry]},
            }
        ],
    }
    return sign_document(payload, priv_b64)


def test_valid_doc_with_identity_binding():
    priv_b64, pub_b64 = _node_keypair()
    doc = _doc_with_agent(
        priv_b64,
        pub_b64,
        {"slug": "x", "roles": ["ethics_oversight"], "active": True, "default_branch": True, "provenance": {}},
    )
    wire = json.loads(json.dumps(doc))

    result = verify_posture_document(wire, expected_instance_id="node-A", expected_public_key=pub_b64)
    assert result.signature_valid
    assert result.identity_bound is True
    assert result.ok


def test_unknown_identity_flagged():
    priv_b64, pub_b64 = _node_keypair()
    doc = _doc_with_agent(priv_b64, pub_b64, {"slug": "x", "roles": [], "provenance": {}})
    _, other_pub = _node_keypair()

    result = verify_posture_document(doc, expected_public_key=other_pub)
    # Signature itself is valid, but the key isn't the one we expected.
    assert result.signature_valid
    assert result.identity_bound is False
    assert not result.ok


def test_tampered_document_fails():
    priv_b64, pub_b64 = _node_keypair()
    doc = _doc_with_agent(priv_b64, pub_b64, {"slug": "x", "roles": [], "provenance": {}})
    doc["facets"][0]["data"]["agents"][0]["active"] = True  # tamper after signing

    result = verify_posture_document(doc, expected_public_key=pub_b64)
    assert not result.signature_valid
    assert not result.ok


@pytest.mark.skipif(
    not (PACKAGES_DIR.exists() and PLATFORM_PUBLIC_KEY_PATH.exists()),
    reason="requires on-disk agent packages and platform public key",
)
def test_embedded_manifest_provenance_is_reverified():
    priv_b64, pub_b64 = _node_keypair()
    prov = ManifestIndex().provenance("ethicist")
    assert prov.manifest is not None

    entry = {
        "slug": "ethicist",
        "roles": ["ethics_oversight"],
        "active": True,
        "default_branch": True,
        "provenance": prov.to_dict(),
    }
    doc = _doc_with_agent(priv_b64, pub_b64, entry)

    result = verify_posture_document(doc, expected_public_key=pub_b64)
    assert result.ok
    gov = result.governance_agents
    assert len(gov) == 1
    assert gov[0].provenance_verified, gov[0].provenance_error
    assert gov[0].key_fingerprint_ok is True
    # No pinned release root key in this env → integrity-only (model B not yet
    # provisioned). Falls back to the per-env key and says so honestly.
    assert result.provenance_root_pinned is False


def test_explicit_key_path_is_treated_as_root_pinned():
    """A caller that supplies an authoritative key (e.g. a peer's pinned key or
    the release root) gets root_pinned=True."""
    priv_b64, pub_b64 = _node_keypair()
    prov = ManifestIndex().provenance("ethicist")
    entry = {
        "slug": "ethicist",
        "roles": ["ethics_oversight"],
        "active": True,
        "default_branch": True,
        "provenance": prov.to_dict(),
    }
    doc = _doc_with_agent(priv_b64, pub_b64, entry)

    result = verify_posture_document(
        doc,
        expected_public_key=pub_b64,
        platform_public_key_path=PLATFORM_PUBLIC_KEY_PATH,
    )
    assert result.provenance_root_pinned is True
    assert result.governance_agents[0].provenance_verified


@pytest.mark.skipif(
    not (PACKAGES_DIR.exists() and PLATFORM_PUBLIC_KEY_PATH.exists()),
    reason="requires on-disk agent packages and platform public key",
)
def test_forged_manifest_provenance_rejected():
    priv_b64, pub_b64 = _node_keypair()
    prov = ManifestIndex().provenance("ethicist")
    forged = prov.to_dict()
    # Forge a stronger capability claim while keeping the real signature.
    forged["manifest"] = dict(forged["manifest"])
    forged["manifest"]["capabilities"] = ["ethics", "root", "everything"]

    entry = {"slug": "ethicist", "roles": ["ethics_oversight"], "active": True, "default_branch": True, "provenance": forged}
    doc = _doc_with_agent(priv_b64, pub_b64, entry)

    result = verify_posture_document(doc, expected_public_key=pub_b64)
    # The node signature is fine, but the platform manifest signature no longer
    # covers the mutated content → provenance must fail.
    assert result.signature_valid
    assert result.governance_agents[0].provenance_verified is False
