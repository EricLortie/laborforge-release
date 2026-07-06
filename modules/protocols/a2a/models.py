"""
A2A Protocol Models

Pydantic models for the A2A (Agent-to-Agent) protocol.
Based on the A2A specification: https://a2a-protocol.org/latest/specification/

These models are designed to be spec-compliant and portable.
"""

from typing import List, Optional, Dict, Any, Literal
from pydantic import BaseModel, Field
from enum import Enum


# ============================================================================
# Enums
# ============================================================================

class ProtocolBinding(str, Enum):
    """Supported protocol bindings for A2A interfaces."""
    JSONRPC = "JSONRPC"
    GRPC = "GRPC"
    HTTP_JSON = "HTTP+JSON"


class SecuritySchemeType(str, Enum):
    """Supported security scheme types per A2A spec."""
    API_KEY = "apiKey"
    HTTP = "http"
    OAUTH2 = "oauth2"
    OPENID_CONNECT = "openIdConnect"
    MUTUAL_TLS = "mutualTLS"


# ============================================================================
# Security Schemes
# ============================================================================

class A2ASecurityScheme(BaseModel):
    """
    Security scheme definition per A2A spec.

    Supports API Key, HTTP auth, OAuth2, OpenID Connect, and mTLS.
    """
    type: str = Field(
        ...,
        description="Security scheme type"
    )
    description: Optional[str] = Field(
        None,
        description="Human-readable description of the scheme"
    )
    # API Key specific
    name: Optional[str] = Field(
        None,
        description="Name of the header, query, or cookie parameter (for apiKey)"
    )
    in_: Optional[str] = Field(
        None,
        alias="in",
        description="Location of the API key: header, query, or cookie"
    )
    # HTTP specific
    scheme: Optional[str] = Field(
        None,
        description="HTTP auth scheme (e.g., 'bearer', 'basic')"
    )
    bearer_format: Optional[str] = Field(
        None,
        alias="bearerFormat",
        description="Format hint for bearer tokens (e.g., 'JWT')"
    )
    # OAuth2/OIDC specific
    flows: Optional[Dict[str, Any]] = Field(
        None,
        description="OAuth2 flow configurations"
    )
    open_id_connect_url: Optional[str] = Field(
        None,
        alias="openIdConnectUrl",
        description="OpenID Connect discovery URL"
    )

    class Config:
        populate_by_name = True


# ============================================================================
# Provider Information
# ============================================================================

class A2AProvider(BaseModel):
    """
    Provider/organization information for the agent.
    """
    organization: str = Field(
        ...,
        description="Name of the organization providing the agent"
    )
    url: Optional[str] = Field(
        None,
        description="URL of the provider's website"
    )


# ============================================================================
# Supported Interface
# ============================================================================

class A2ASupportedInterface(BaseModel):
    """
    Interface endpoint definition per A2A spec.

    Describes how to connect to the agent.
    """
    url: str = Field(
        ...,
        description="HTTPS endpoint URL for this interface"
    )
    protocol_binding: str = Field(
        default="JSONRPC",
        alias="protocolBinding",
        description="Transport protocol: JSONRPC, GRPC, or HTTP+JSON"
    )
    tenant: Optional[str] = Field(
        None,
        description="Optional tenant identifier for multi-tenant deployments"
    )

    class Config:
        populate_by_name = True


# ============================================================================
# Capabilities
# ============================================================================

class A2ACapabilities(BaseModel):
    """
    Agent capability declarations per A2A spec.
    """
    streaming: bool = Field(
        default=False,
        description="Whether agent supports streaming responses"
    )
    push_notifications: bool = Field(
        default=False,
        alias="pushNotifications",
        description="Whether agent supports webhook-based notifications"
    )
    state_transition_history: bool = Field(
        default=False,
        alias="stateTransitionHistory",
        description="Whether agent tracks state transition history"
    )
    extended_agent_card: bool = Field(
        default=False,
        alias="extendedAgentCard",
        description="Whether an authenticated extended card is available"
    )
    extensions: List[str] = Field(
        default_factory=list,
        description="Supported protocol extensions"
    )

    class Config:
        populate_by_name = True


# ============================================================================
# Skills
# ============================================================================

class A2ASkill(BaseModel):
    """
    Skill definition per A2A spec.

    Describes a distinct capability the agent offers.
    """
    id: str = Field(
        ...,
        description="Unique identifier for the skill"
    )
    name: str = Field(
        ...,
        description="Human-readable skill name"
    )
    description: str = Field(
        ...,
        description="Description of what the skill does"
    )
    tags: List[str] = Field(
        default_factory=list,
        description="Tags for categorization and discovery"
    )
    examples: List[str] = Field(
        default_factory=list,
        description="Example prompts or use cases"
    )
    input_modes: List[str] = Field(
        default_factory=list,
        alias="inputModes",
        description="Accepted input content types for this skill"
    )
    output_modes: List[str] = Field(
        default_factory=list,
        alias="outputModes",
        description="Possible output content types for this skill"
    )
    security: Optional[List[Dict[str, List[str]]]] = Field(
        None,
        description="Security requirements for this skill"
    )
    # Extension: cross-protocol references
    metadata: Optional[Dict[str, Any]] = Field(
        None,
        description="Platform-specific metadata including cross-protocol references"
    )

    class Config:
        populate_by_name = True


# ============================================================================
# JWS Signature
# ============================================================================

class A2ASignature(BaseModel):
    """
    JWS signature per RFC 7515.

    Used to sign the Agent Card for authenticity verification.
    """
    protected: str = Field(
        ...,
        description="Base64url-encoded JWS Protected Header"
    )
    signature: str = Field(
        ...,
        description="Base64url-encoded signature value"
    )
    header: Optional[Dict[str, Any]] = Field(
        None,
        description="Unprotected JWS header (optional)"
    )


# ============================================================================
# Agent Card
# ============================================================================

class A2AAgentCard(BaseModel):
    """
    A2A Agent Card per specification.

    The complete agent descriptor served at /.well-known/agent.json.
    https://a2a-protocol.org/latest/specification/
    """
    # Required fields
    protocol_versions: List[str] = Field(
        default=["1.0"],
        alias="protocolVersions",
        description="A2A protocol versions supported"
    )
    name: str = Field(
        ...,
        description="Human-readable agent name"
    )
    description: str = Field(
        ...,
        description="Purpose and capabilities summary"
    )
    version: str = Field(
        default="1.0.0",
        description="Agent version identifier"
    )
    supported_interfaces: List[A2ASupportedInterface] = Field(
        ...,
        alias="supportedInterfaces",
        description="Available protocol endpoints"
    )
    capabilities: A2ACapabilities = Field(
        default_factory=A2ACapabilities,
        description="Feature support declarations"
    )
    default_input_modes: List[str] = Field(
        default=["text/plain", "application/json"],
        alias="defaultInputModes",
        description="Accepted content types"
    )
    default_output_modes: List[str] = Field(
        default=["text/plain", "application/json"],
        alias="defaultOutputModes",
        description="Supported response formats"
    )
    skills: List[A2ASkill] = Field(
        default_factory=list,
        description="Distinct capabilities the agent offers"
    )

    # Optional fields
    provider: Optional[A2AProvider] = Field(
        None,
        description="Organization providing the agent"
    )
    documentation_url: Optional[str] = Field(
        None,
        alias="documentationUrl",
        description="Link to agent documentation"
    )
    icon_url: Optional[str] = Field(
        None,
        alias="iconUrl",
        description="Visual identifier for the agent"
    )
    security_schemes: Optional[Dict[str, A2ASecurityScheme]] = Field(
        None,
        alias="securitySchemes",
        description="Authentication method definitions"
    )
    security: Optional[List[Dict[str, List[str]]]] = Field(
        None,
        description="Default security requirements"
    )
    signatures: Optional[List[A2ASignature]] = Field(
        None,
        description="JWS signatures for card authenticity"
    )

    class Config:
        populate_by_name = True

    def to_json(self, *, exclude_none: bool = True) -> Dict[str, Any]:
        """Export to JSON-serializable dict with proper field names."""
        return self.model_dump(by_alias=True, exclude_none=exclude_none)


# ============================================================================
# Extended Agent Card (for authenticated requests)
# ============================================================================

class A2AExtendedAgentCard(A2AAgentCard):
    """
    Extended Agent Card with additional details for authenticated clients.

    Available when capabilities.extendedAgentCard is true.
    """
    # Additional fields for authenticated clients
    rate_limits: Optional[Dict[str, Any]] = Field(
        None,
        alias="rateLimits",
        description="Rate limiting information"
    )
    usage_policies: Optional[Dict[str, Any]] = Field(
        None,
        alias="usagePolicies",
        description="Usage policies and restrictions"
    )
    contact: Optional[Dict[str, str]] = Field(
        None,
        description="Contact information for support"
    )

    class Config:
        populate_by_name = True
