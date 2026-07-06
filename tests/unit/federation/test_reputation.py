"""Composable peer reputation assessment from verified-credential summaries."""

from __future__ import annotations

from modules.federation.reputation import assess_peer_credentials


def _posture(ok, total, prov_verified, root_pinned):
    return {
        "ok": ok,
        "governance_agents": {
            "total": total,
            "provenance_verified": prov_verified,
            "root_pinned": root_pinned,
        },
    }


def test_verified_governed_signal():
    a = assess_peer_credentials(
        posture_summary=_posture(True, 3, 3, True),
        provenance_summaries=[
            {"manifest_provenance_verified": True, "subject": "did:web:x:agents:ethicist"}
        ],
    )
    assert a.trust_signal() == "verified_governed"
    assert a.governance_agents_total == 3
    assert a.provenance_verified == 1


def test_authentic_when_not_root_pinned():
    a = assess_peer_credentials(posture_summary=_posture(True, 2, 2, False))
    assert a.trust_signal() == "authentic"


def test_authentic_minimal_without_governance_agents():
    a = assess_peer_credentials(posture_summary=_posture(True, 0, 0, None))
    assert a.trust_signal() == "authentic_minimal"


def test_unverified_when_posture_fails():
    a = assess_peer_credentials(posture_summary=_posture(False, 3, 3, True))
    assert a.trust_signal() == "unverified"


def test_revoked_subjects_counted():
    a = assess_peer_credentials(
        posture_summary=_posture(True, 1, 1, True),
        provenance_summaries=[
            {"manifest_provenance_verified": True, "subject": "did:web:x:agents:bad"}
        ],
        revoked_subjects=["did:web:x:agents:bad"],
    )
    assert a.provenance_revoked == 1


def test_to_dict_carries_trust_signal():
    d = assess_peer_credentials(posture_summary=_posture(True, 1, 1, True)).to_dict()
    assert d["trust_signal"] == "verified_governed"
    assert d["posture_ok"] is True
    assert d["root_pinned"] is True


def test_no_posture_is_none_ok():
    a = assess_peer_credentials()
    assert a.posture_ok is None
    assert a.trust_signal() == "unverified"
