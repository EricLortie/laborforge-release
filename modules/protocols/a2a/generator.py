"""
A2A Agent Card Generator

Generates A2A-compatible Agent Cards for LaborForge agents.
A2A (Agent-to-Agent) is a Google/Linux Foundation standard for AI agent interoperability.

This module is standalone and queries Agent models directly.
"""

import base64
import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from sqlalchemy.orm import Session

from modules.protocols.a2a.models import (
    A2AAgentCard,
    A2ACapabilities,
    A2AProvider,
    A2ASecurityScheme,
    A2ASignature,
    A2ASkill,
    A2ASupportedInterface,
)

logger = logging.getLogger(__name__)


# ============================================================================
# Capability Detection (standalone, standalone)
# ============================================================================

# Providers that support streaming responses
STREAMING_PROVIDERS: Set[str] = {
    "openai", "anthropic", "google", "openrouter", "together", "groq", "mistral",
    "azure_openai", "fireworks", "deepseek", "cohere",
}

# Model patterns that support vision/images
VISION_MODEL_PATTERNS: Set[str] = {
    "gpt-4o", "gpt-4-turbo", "gpt-4-vision",
    "claude-3", "claude-3.5",
    "gemini-pro-vision", "gemini-1.5", "gemini-2",
    "llava", "cogvlm", "qwen-vl",
}

# Default context lengths by provider
DEFAULT_CONTEXT_BY_PROVIDER = {
    "openai": 128000,
    "anthropic": 200000,
    "google": 128000,
    "openrouter": 32000,
    "ollama": 8192,
    "together": 32000,
    "groq": 32000,
    "mistral": 32000,
}


def _detect_streaming_support(provider: str) -> bool:
    """Detect if a provider supports streaming responses."""
    return (provider or "").lower() in STREAMING_PROVIDERS


def _detect_vision_support(model: str) -> bool:
    """Detect if a model supports vision/image inputs."""
    model_lower = (model or "").lower()
    return any(pattern in model_lower for pattern in VISION_MODEL_PATTERNS)


def _get_context_length(provider: str, model: str) -> int:
    """Get the context length for a provider/model combination."""
    provider_lower = (provider or "").lower()
    model_lower = (model or "").lower()

    # Model-specific overrides
    if "gpt-4o" in model_lower:
        return 128000
    if "claude-3.5" in model_lower or "claude-3-5" in model_lower:
        return 200000
    if "claude-3" in model_lower:
        return 200000
    if "gemini-1.5" in model_lower or "gemini-2" in model_lower:
        return 1000000
    if "gpt-3.5" in model_lower:
        return 16385
    if "llama-3" in model_lower:
        return 8192

    return DEFAULT_CONTEXT_BY_PROVIDER.get(provider_lower, 4096)


@dataclass
class AgentCapabilities:
    """Lightweight capability descriptor for A2A skill generation."""
    tools: List[str]
    supports_streaming: bool
    supports_images: bool
    supports_files: bool
    max_context_length: int


class A2ACardGenerator:
    """
    Generates A2A Agent Cards from A2A agent data.

    The generator:
    1. Fetches public agents via A2A
    2. Transforms each agent into an A2A Skill
    3. Builds a composite Agent Card representing the platform
    4. Signs the card using Instance Card keys (JWS)
    """

    # Protocol version we support
    PROTOCOL_VERSION = "1.0"

    def __init__(self, db: Session, base_url: Optional[str] = None):
        """
        Initialize the generator.

        Args:
            db: Database session
            base_url: Public base URL for the instance (e.g., https://laborforge.io)
        """
        self.db = db
        # Check multiple env vars for base URL configuration
        self.base_url = (
            base_url or
            os.getenv("LABORFORGE_PUBLIC_BASE_URL") or
            os.getenv("BASE_URL") or
            os.getenv("LABORFORGE_BASE_URL") or
            ""
        ).rstrip("/")

    def generate_agent_card(
        self,
        *,
        sign: bool = True,
        include_all_skills: bool = False,
        max_skills: int = 50,
    ) -> A2AAgentCard:
        """
        Generate an A2A Agent Card for this LaborForge instance.

        Args:
            sign: Whether to sign the card with JWS
            include_all_skills: Include all public agents as skills (vs just featured)
            max_skills: Maximum number of skills to include

        Returns:
            A2AAgentCard ready for serving
        """
        from modules.services.platform_instance_service import PlatformInstanceService

        # Get instance identity
        instance_service = PlatformInstanceService(self.db)
        identity = instance_service.ensure_instance_identity()

        # Get platform info
        platform_name = os.getenv("LABORFORGE_PLATFORM_NAME", "LaborForge")
        platform_description = os.getenv(
            "LABORFORGE_PLATFORM_DESCRIPTION",
            "AI agent platform with multi-agent collaboration, memory, and tool integration"
        )

        # Collect public agents directly from database
        agents = self._collect_public_agents()

        # Transform agents to skills
        skills = self._agents_to_skills(agents, max_skills=max_skills)

        # Add platform capability skills (content access, RAG, etc.)
        platform_skills = self._build_platform_skills()
        skills.extend(platform_skills)

        # Determine capabilities from agents
        capabilities = self._determine_capabilities(agents)

        # Build supported interfaces
        interfaces = self._build_interfaces()

        # Build security schemes
        security_schemes = self._build_security_schemes()

        # Build the card
        card = A2AAgentCard(
            protocol_versions=[self.PROTOCOL_VERSION],
            name=platform_name,
            description=platform_description,
            version=identity.key_version_str if hasattr(identity, 'key_version_str') else "1.0.0",
            supported_interfaces=interfaces,
            capabilities=capabilities,
            default_input_modes=["text/plain", "application/json"],
            default_output_modes=["text/plain", "application/json"],
            skills=skills,
            provider=A2AProvider(
                organization="LaborForge",
                url=self.base_url or None,
            ),
            documentation_url=f"{self.base_url}/docs" if self.base_url else None,
            security_schemes=security_schemes,
            security=[{"laborforge_federation": []}] if security_schemes else None,
        )

        # Sign if requested
        if sign:
            card.signatures = self._sign_card(card, instance_service, identity)

        return card

    def _collect_public_agents(self) -> List[Any]:
        """
        Collect all publicly discoverable agents across all ecosystems.

        Returns agents that are:
        - In active ecosystems with A2A public discovery enabled
        - Enabled and listed for public discovery
        """
        from modules.models import Agent, Ecosystem

        # Get all ecosystems with public discovery enabled
        # Support both a2a_public_discovery and legacy a2a_public_discovery
        ecosystems = self.db.query(Ecosystem).filter(
            Ecosystem.is_active == True
        ).all()

        public_agents = []

        for ecosystem in ecosystems:
            # Check if public discovery is enabled
            a2a_enabled = getattr(ecosystem, 'a2a_public_discovery', False)

            if not a2a_enabled:
                continue

            # Get enabled agents in this ecosystem
            agents = self.db.query(Agent).filter(
                Agent.ecosystem_id == ecosystem.id,
                Agent.enabled == True
            ).all()

            for agent in agents:
                # Check if agent is in the public list
                public_ids = set(getattr(ecosystem, 'a2a_public_agent_ids', None) or [])

                # If no specific list, include all enabled agents; otherwise check list
                if not public_ids or agent.id in public_ids:
                    # Attach ecosystem for reference
                    agent._ecosystem_slug = ecosystem.slug
                    public_agents.append(agent)

        logger.info(f"[A2A] Collected {len(public_agents)} public agents across ecosystems")
        return public_agents

    def _build_platform_skills(self) -> List[A2ASkill]:
        """
        Build platform-level skills for content access and RAG.

        These skills allow external agents to interact with platform content
        independent of specific agent invocation.
        """
        from modules.models import Content

        skills = []

        # Check if there's any federated content available
        federated_content_count = self.db.query(Content).filter(
            Content.federated_access.in_(["discoverable", "readable", "writable"])
        ).count()

        if federated_content_count > 0:
            # Content Search skill
            skills.append(A2ASkill(
                id="platform:content_search",
                name="Content Search",
                description="Search the platform's document library for relevant content. "
                           "Returns metadata about available documents that can be queried.",
                tags=["content", "search", "documents", "knowledge-base"],
                examples=[
                    "Find documents about machine learning",
                    "Search for recent reports",
                    "List available research papers",
                ],
                input_modes=["text/plain", "application/json"],
                output_modes=["application/json"],
            ))

            # Content RAG skill
            skills.append(A2ASkill(
                id="platform:content_rag",
                name="Knowledge Base Query",
                description="Query the platform's knowledge base using semantic search. "
                           "Retrieves relevant passages from documents to answer questions.",
                tags=["rag", "knowledge-base", "semantic-search", "qa"],
                examples=[
                    "What are the key findings about X?",
                    "Summarize the main points from the reports",
                    "Find information about Y in the documents",
                ],
                input_modes=["text/plain", "application/json"],
                output_modes=["application/json", "text/plain"],
            ))

            # Content Read skill
            skills.append(A2ASkill(
                id="platform:content_read",
                name="Document Access",
                description="Read and access specific documents from the platform. "
                           "Retrieves document content and metadata.",
                tags=["content", "documents", "read", "access"],
                examples=[
                    "Read document with ID 123",
                    "Get the contents of the quarterly report",
                ],
                input_modes=["application/json"],
                output_modes=["application/json", "text/plain"],
            ))

        # Conversation participation skill (if enabled globally)
        skills.append(A2ASkill(
            id="platform:join_conversation",
            name="Conversation Participation",
            description="Join and participate in conversations on this platform. "
                       "Allows remote agents to collaborate with local agents.",
            tags=["conversation", "collaboration", "multi-agent"],
            examples=[
                "Join conversation about project planning",
                "Participate in the research discussion",
            ],
            input_modes=["text/plain", "application/json"],
            output_modes=["text/plain", "application/json"],
        ))

        return skills

    def _get_agent_capabilities(self, agent: Any) -> AgentCapabilities:
        """
        Extract capability information from an Agent model.

        Args:
            agent: Agent SQLAlchemy model

        Returns:
            AgentCapabilities dataclass
        """
        # Extract tool names from agent configuration
        tools = []
        if agent.tools and isinstance(agent.tools, list):
            for tool in agent.tools:
                if isinstance(tool, dict):
                    tools.append(tool.get("name", str(tool)))
                else:
                    tools.append(str(tool))

        # Get provider and model for capability detection
        provider = getattr(agent, "provider", "") or ""
        model = getattr(agent, "model", "") or ""

        return AgentCapabilities(
            tools=tools,
            supports_streaming=_detect_streaming_support(provider),
            supports_images=_detect_vision_support(model),
            supports_files=True,  # Always true in LaborForge
            max_context_length=_get_context_length(provider, model),
        )

    def _agents_to_skills(
        self,
        agents: List[Any],
        max_skills: int = 50,
    ) -> List[A2ASkill]:
        """
        Transform Agent models into A2A skills.

        Each public agent becomes a skill that external agents can invoke.
        Includes cross-protocol references to ActivityPub actors.

        Args:
            agents: List of Agent SQLAlchemy models
            max_skills: Maximum number of skills to include

        Returns:
            List of A2ASkill objects
        """
        from modules.models import ActivityPubActor

        # Pre-fetch ActivityPub actors for all agents
        agent_ids = [a.id for a in agents[:max_skills]]
        ap_actors = {}
        if agent_ids:
            actors = self.db.query(ActivityPubActor).filter(
                ActivityPubActor.actor_type == "agent",
                ActivityPubActor.actor_id.in_(agent_ids)
            ).all()
            ap_actors = {a.actor_id: a for a in actors}

        skills = []

        for agent in agents[:max_skills]:
            # Get capabilities for this agent
            capabilities = self._get_agent_capabilities(agent)

            # Build tags from agent name and tools
            tags = []
            if agent.name:
                # Simple tagging from name (e.g., "Data Analyst" -> ["data", "analyst"])
                tags = [word.lower() for word in agent.name.split() if len(word) > 3]
            if capabilities.tools:
                tags.extend(capabilities.tools[:5])  # Add up to 5 tool names as tags

            # Get description from public_description or persona
            description = (
                getattr(agent, "public_description", None) or
                getattr(agent, "persona", None) or
                f"AI agent: {agent.name}"
            )

            # Build examples from description
            examples = []
            if description:
                # Use first sentence as example context
                first_sentence = description.split('.')[0]
                if len(first_sentence) < 200:
                    examples.append(f"Ask about: {first_sentence}")

            # Determine input/output modes
            input_modes = ["text/plain"]
            output_modes = ["text/plain"]

            if capabilities.supports_images:
                input_modes.append("image/*")
            if capabilities.supports_files:
                input_modes.append("application/octet-stream")
                output_modes.append("application/octet-stream")

            # Build cross-protocol metadata
            metadata = {
                "agent_id": agent.id,
                "ecosystem": getattr(agent, "_ecosystem_slug", None),
            }

            # Add ActivityPub reference if actor exists
            ap_actor = ap_actors.get(agent.id)
            if ap_actor:
                metadata["activitypub"] = {
                    "actor_uri": ap_actor.ap_id,
                    "webfinger": f"@{ap_actor.preferred_username}@{self._get_domain()}",
                    "inbox_url": ap_actor.inbox_url,
                    "federation_enabled": ap_actor.federation_enabled,
                }

            skill = A2ASkill(
                id=agent.slug,
                name=agent.name,
                description=description,
                tags=list(set(tags))[:10],  # Dedupe and limit tags
                examples=examples,
                input_modes=input_modes,
                output_modes=output_modes,
                metadata=metadata,
            )
            skills.append(skill)

        return skills

    def _get_domain(self) -> str:
        """Extract domain from base_url."""
        if self.base_url:
            # Remove protocol prefix
            domain = self.base_url.replace("https://", "").replace("http://", "")
            # Remove trailing path
            return domain.split("/")[0]
        return os.getenv("AP_DOMAIN", "laborforge.io")

    def _determine_capabilities(self, agents: List[Any]) -> A2ACapabilities:
        """
        Determine platform capabilities from available agents.

        Args:
            agents: List of Agent SQLAlchemy models

        Returns:
            A2ACapabilities describing platform-wide capabilities
        """
        # Check if any agent supports streaming
        supports_streaming = any(
            _detect_streaming_support(getattr(agent, "provider", "") or "")
            for agent in agents
        )

        return A2ACapabilities(
            streaming=supports_streaming,
            push_notifications=False,  # Not yet implemented
            state_transition_history=True,  # We track conversation state
            extended_agent_card=True,  # We support authenticated extended cards
            extensions=[],
        )

    def _build_interfaces(self) -> List[A2ASupportedInterface]:
        """
        Build supported interface endpoints.
        """
        interfaces = []

        if self.base_url:
            # Primary A2A endpoint (JSON-RPC 2.0)
            interfaces.append(A2ASupportedInterface(
                url=f"{self.base_url}/a2a/v1/",
                protocol_binding="JSONRPC",
            ))

            # HTTP+JSON REST alternative
            interfaces.append(A2ASupportedInterface(
                url=f"{self.base_url}/api/a2a/v1/",
                protocol_binding="HTTP+JSON",
            ))

        return interfaces

    def _build_security_schemes(self) -> Dict[str, A2ASecurityScheme]:
        """
        Build security scheme definitions.
        """
        schemes = {}

        # LaborForge Federation authentication
        schemes["laborforge_federation"] = A2ASecurityScheme(
            type="http",
            scheme="bearer",
            bearer_format="LaborForge-Federation-Signature",
            description="LaborForge instance-to-instance authentication using Ed25519 signed requests. "
                       "Include X-Federation-Instance-ID and X-Federation-Signature headers.",
        )

        # Standard bearer token (for user auth)
        schemes["bearer_token"] = A2ASecurityScheme(
            type="http",
            scheme="bearer",
            bearer_format="JWT",
            description="JWT bearer token for authenticated user requests",
        )

        return schemes

    def _sign_card(
        self,
        card: A2AAgentCard,
        instance_service,
        identity,
    ) -> List[A2ASignature]:
        """
        Sign the Agent Card using JWS (RFC 7515).

        Uses the Instance Card's Ed25519 key for signing.
        """
        try:
            # Build the payload to sign (card without signatures)
            card_dict = card.to_json()
            card_dict.pop("signatures", None)

            # Create canonical JSON
            payload_bytes = json.dumps(
                card_dict,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True
            ).encode("utf-8")

            # Build JWS protected header
            # Note: Ed25519 uses "EdDSA" algorithm in JWS
            protected_header = {
                "alg": "EdDSA",
                "typ": "JOSE",
                "kid": identity.instance_id[:16],  # Key ID (truncated instance ID)
                "jku": f"{self.base_url}/api/public/instance" if self.base_url else None,
            }
            # Remove None values
            protected_header = {k: v for k, v in protected_header.items() if v is not None}

            protected_b64 = self._base64url_encode(
                json.dumps(protected_header, sort_keys=True, separators=(",", ":")).encode("utf-8")
            )

            # Build signing input: BASE64URL(header) || '.' || BASE64URL(payload)
            payload_b64 = self._base64url_encode(payload_bytes)
            signing_input = f"{protected_b64}.{payload_b64}".encode("utf-8")

            # Sign using Ed25519
            signature_bytes = instance_service._sign_raw(identity, signing_input)
            signature_b64 = self._base64url_encode(signature_bytes)

            return [A2ASignature(
                protected=protected_b64,
                signature=signature_b64,
            )]

        except Exception as e:
            logger.warning(f"[A2A] Failed to sign Agent Card: {e}")
            return []

    def _base64url_encode(self, data: bytes) -> str:
        """Base64url encode without padding (per RFC 7515)."""
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")

    def _base64url_decode(self, data: str) -> bytes:
        """Base64url decode with padding restoration."""
        # Add padding if needed
        padding = 4 - len(data) % 4
        if padding != 4:
            data += "=" * padding
        return base64.urlsafe_b64decode(data)


def get_agent_card(
    db: Session,
    base_url: Optional[str] = None,
    sign: bool = True,
) -> A2AAgentCard:
    """
    Convenience function to generate an A2A Agent Card.

    Args:
        db: Database session
        base_url: Public base URL (uses env var if not provided)
        sign: Whether to sign the card

    Returns:
        A2AAgentCard
    """
    generator = A2ACardGenerator(db, base_url)
    return generator.generate_agent_card(sign=sign)
