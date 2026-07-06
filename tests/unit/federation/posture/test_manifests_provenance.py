"""Provenance verification against the real on-disk signed manifests.

Exercises the platform-signature chain end to end using the committed
``imports/packages/agents/*/manifest.json`` and ``keys/manifest_public.pem``.
"""

from __future__ import annotations

import pytest

from modules.federation.posture._paths import (
    PACKAGES_DIR,
    PLATFORM_PUBLIC_KEY_PATH,
)
from modules.federation.posture.manifests import ManifestIndex

GOVERNANCE_SLUGS = ["ethicist", "philosopher", "robopsychologist"]


pytestmark = pytest.mark.skipif(
    not (PACKAGES_DIR.exists() and PLATFORM_PUBLIC_KEY_PATH.exists()),
    reason="requires on-disk agent packages and platform public key",
)


@pytest.mark.parametrize("slug", GOVERNANCE_SLUGS)
def test_seed_governance_agent_provenance_verifies(slug):
    prov = ManifestIndex().provenance(slug)
    assert prov.found, f"no canonical package found for {slug}"
    assert prov.signed, f"{slug} manifest is unsigned"
    assert prov.self_verified, (
        f"{slug} manifest signature did not verify: {prov.self_verification_error}"
    )
    assert prov.package_id == slug
    assert prov.key_fingerprint
    assert isinstance(prov.manifest, dict)
    # Phase 1: manifests don't yet carry a content digest.
    assert prov.content_digest is None


def test_unknown_slug_is_not_found():
    prov = ManifestIndex().provenance("definitely-not-a-real-agent-xyz")
    assert not prov.found
    assert not prov.signed
    assert prov.manifest is None
