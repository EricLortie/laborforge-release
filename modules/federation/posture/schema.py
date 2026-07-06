"""
Posture document contract (the wire format).

Built as plain dataclasses with explicit ``to_dict()`` so the JSON we sign is
fully under our control (deterministic, no Pydantic v1/v2 ambiguity). The
signed envelope around these facets is assembled in ``builder.py`` and signed
in ``PlatformInstanceService.sign_posture_document``.

A facet is ``{type, schema_version, data}``. Receivers MUST ignore facet
``type``s they don't recognise — that is the forward-compatibility contract
that lets new facets ship without breaking older peers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

POSTURE_VERSION = "v1"

FACET_GOVERNANCE_AGENTS = "governance_agents"
GOVERNANCE_AGENTS_SCHEMA_VERSION = 1


@dataclass
class AgentProvenance:
    """Evidence that an agent is the genuine, platform-authored package.

    ``manifest`` carries the FULL signed manifest so a peer can independently
    re-verify the platform signature; ``self_verified`` is only what the
    emitting node found (informational — peers do their own check).
    """

    found: bool
    package_id: Optional[str] = None
    version: Optional[str] = None
    signed: bool = False
    signer: Optional[str] = None
    key_fingerprint: Optional[str] = None
    self_verified: bool = False
    self_verification_error: Optional[str] = None
    # Phase 2: sha256 of agent.yaml, present once manifests are re-signed to
    # include it. Until then ``None`` → "content not attested" (identity and
    # capabilities are still attested by the manifest signature).
    content_digest: Optional[str] = None
    manifest: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "found": self.found,
            "package_id": self.package_id,
            "version": self.version,
            "signed": self.signed,
            "signer": self.signer,
            "key_fingerprint": self.key_fingerprint,
            "self_verified": self.self_verified,
            "self_verification_error": self.self_verification_error,
            "content_digest": self.content_digest,
            "manifest": self.manifest,
        }


@dataclass
class GovernanceAgentEntry:
    slug: str
    display_name: str
    roles: List[str]
    capabilities: List[str]
    is_platform_agent: bool
    active: bool
    degradation_status: str
    default_branch: bool
    provenance: AgentProvenance
    canonical_id: Optional[str] = None
    ecosystem: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "slug": self.slug,
            "canonical_id": self.canonical_id,
            "display_name": self.display_name,
            "ecosystem": self.ecosystem,
            "roles": list(self.roles),
            "capabilities": list(self.capabilities),
            "is_platform_agent": self.is_platform_agent,
            "active": self.active,
            "degradation_status": self.degradation_status,
            "default_branch": self.default_branch,
            "provenance": self.provenance.to_dict(),
        }


@dataclass
class GovernanceAgentsFacetData:
    roles_present: List[str] = field(default_factory=list)
    agents: List[GovernanceAgentEntry] = field(default_factory=list)

    def summary(self) -> Dict[str, int]:
        return {
            "total": len(self.agents),
            "active": sum(1 for a in self.agents if a.active),
            "default_branch": sum(1 for a in self.agents if a.default_branch),
            "provenance_verified": sum(
                1 for a in self.agents if a.provenance.self_verified
            ),
            "content_attested": sum(
                1 for a in self.agents if a.provenance.content_digest
            ),
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "roles_present": list(self.roles_present),
            "summary": self.summary(),
            "agents": [a.to_dict() for a in self.agents],
        }


@dataclass
class PostureFacet:
    type: str
    schema_version: int
    data: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": self.type,
            "schema_version": self.schema_version,
            "data": self.data,
        }
