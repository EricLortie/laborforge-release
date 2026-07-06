"""
Federation Module

Components for cross-instance communication and agent invocation.

- RemoteAgentClient: Invoke agents on remote LaborForge instances
- FederatedDiscoveryService: Search agents across federation
- FederatedContentAccessService: Control content access for remote agents
- FederationTrustService: Trust management, kill switch, reputation
- Request signing and verification utilities
- Invocation tracing and hop management
- Gossip protocol for peer discovery
"""

from modules.federation.remote_client import RemoteAgentClient
from modules.federation.signing import sign_federation_request, verify_federation_request
from modules.federation.discovery import FederatedDiscoveryService, get_discovery_service
from modules.federation.content_access import FederatedContentAccessService, get_content_access_service
from modules.federation.trust_service import FederationTrustService, get_trust_service

__all__ = [
    "RemoteAgentClient",
    "sign_federation_request",
    "verify_federation_request",
    "FederatedDiscoveryService",
    "get_discovery_service",
    "FederatedContentAccessService",
    "get_content_access_service",
    "FederationTrustService",
    "get_trust_service",
]
