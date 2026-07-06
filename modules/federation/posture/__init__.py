"""
Federation Posture Attestation

A node emits a signed, versioned *posture document* describing how it is
configured, so federation peers can weigh its governance robustness. The
document is an extensible list of *facets*; the first is ``governance_agents``
(which oversight/governance agents the node runs, active, in their default
branch, with verifiable package provenance).

Trust model — two independent signatures compose:

1. **Platform manifest signature** (well-known ``keys/manifest_public.pem``,
   shared across every LaborForge install): travels *with* each agent package
   and proves a package is the genuine, platform-authored canonical artifact.
2. **Node instance signature** (per-install identity from
   ``PlatformInstanceService``, the same key that signs the Instance Card):
   proves *this* node asserts this posture now, binding the claim to the
   node's persistent reputation.

A receiving peer verifies the node signature (authentic self-assertion bound
to a known identity) and then re-verifies each agent's embedded platform
manifest signature (genuine canonical package), and reads the node-asserted
live-state claims (active / default branch).

See ``docs/architecture/FEDERATION_POSTURE_ATTESTATION.md``.
"""

from modules.federation.posture.schema import (  # noqa: F401
    FACET_GOVERNANCE_AGENTS,
    GOVERNANCE_AGENTS_SCHEMA_VERSION,
    POSTURE_VERSION,
)
from modules.federation.posture.service import PostureService  # noqa: F401
from modules.federation.posture.verifier import (  # noqa: F401
    PostureVerificationResult,
    verify_posture_document,
)

__all__ = [
    "PostureService",
    "verify_posture_document",
    "PostureVerificationResult",
    "POSTURE_VERSION",
    "FACET_GOVERNANCE_AGENTS",
    "GOVERNANCE_AGENTS_SCHEMA_VERSION",
]
