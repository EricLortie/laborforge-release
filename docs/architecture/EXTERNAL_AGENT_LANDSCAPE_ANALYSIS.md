# External Agent Landscape Analysis

> **Stack reference (2026-06-17)**: Live protocol map in [PROTOCOL_STACK.md](PROTOCOL_STACK.md). Internal discovery is `/api/discovery` + `AgentDiscoveryService` — not `/api/adp/v1`.

## Purpose

This document analyzes the broader landscape of external agent providers and protocols to evaluate whether the architecture proposed in `EXTERNAL_AGENT_INTEGRATION_ROADMAP.md` is sufficiently scalable and dynamic for LaborForge's vision as "SaaS for Agents."

---

## Executive Summary

**Key Finding**: The initial OpenClaw-focused roadmap is directionally correct but needs to be restructured around the **A2A (Agent2Agent) protocol** as the primary integration standard. A2A is emerging as the industry standard for agent interoperability with backing from Google, Microsoft, AWS, SAP, Salesforce, and 50+ other technology partners.

**Recommended Changes**:
1. Make A2A the **native protocol** for all external agent communication
2. Treat specific providers (OpenClaw, ElevenLabs, etc.) as **A2A-compatible adapters**
3. Leverage existing **internal discovery (ADP semantics) + federation** as the foundation — see [PROTOCOL_STACK.md](PROTOCOL_STACK.md)
4. Build **protocol bridges** for providers that don't natively support A2A

---

## Part 1: External Agent Provider Landscape

### Provider Categories

| Category | Examples | Integration Pattern | A2A Support |
|----------|----------|---------------------|-------------|
| **Autonomous Agents** | OpenClaw, AutoGPT, CrewAI | Gateway/Runtime | Via adapter |
| **Conversational Agents** | ElevenLabs (voice or text) | WebSocket + REST | Via adapter |
| **Workflow Platforms** | n8n, Dify, Wordware | HTTP API | Via adapter |
| **Cloud Agent Services** | Vertex AI Agent Engine, Bedrock Agents, Azure AI Foundry | REST + gRPC | Native |
| **Agent SDKs** | Claude Agent SDK, Microsoft Agent Framework | Library + HTTP | Native (MS) |
| **Federation** | LaborForge ↔ LaborForge | A2A Protocol | Native |

### Detailed Provider Analysis

#### 1. OpenClaw (Autonomous Runtime)

**Type**: Self-hosted autonomous agent gateway

**Integration Model**:
- Gateway runs 24/7 on user infrastructure
- HTTP API for message passing
- WebSocket for streaming responses
- Config-based agent registration

**A2A Compatibility**: Not native, requires adapter
- OpenClaw uses custom JSON-RPC API
- Would need A2A → OpenClaw translation layer

**Unique Value**: Autonomous multi-step execution, browser automation, file system access

**Sources**: [OpenClaw Docs](https://docs.openclaw.ai/), [GitHub](https://github.com/openclaw/openclaw)

---

#### 2. ElevenLabs Conversational AI

**Type**: Conversational agent platform (managed service) - supports voice OR text agents

**Integration Model**:
- WebSocket API for real-time streaming (voice or text)
- REST API for configuration
- 400+ pre-built integrations
- Native RAG support

**A2A Compatibility**: Not native, requires adapter
- WebSocket streaming protocols
- Text-only mode available for lower latency text agents
- Voice mode for full voice I/O

**Unique Value**: Sub-second latency, emotional TTS (voice mode), multilingual, integrated RAG, flexible voice/text modes

**Sources**: [ElevenLabs Agents Platform](https://elevenlabs.io/docs/agents-platform/overview), [Conversational AI](https://elevenlabs.io/conversational-ai)

---

#### 3. AutoGPT Platform

**Type**: Autonomous agent framework (self-hosted or cloud)

**Integration Model**:
- Block-based workflow visual builder
- REST API for agent invocation
- Continuous agents with triggers
- Multi-LLM support (OpenAI, Anthropic, Groq, Llama)

**A2A Compatibility**: Not native, requires adapter
- Custom workflow trigger API
- Would need task mapping to A2A task lifecycle

**Unique Value**: No-code agent building, continuous background operation

**Sources**: [AutoGPT Platform](https://agpt.co/blog/introducing-the-autogpt-platform), [GitHub](https://github.com/Significant-Gravitas/AutoGPT)

---

#### 4. CrewAI

**Type**: Multi-agent orchestration framework

**Integration Model**:
- Python framework (pip install)
- Can deploy as Flask/FastAPI API
- AWS Bedrock integration available
- "Flows" for enterprise deployment

**A2A Compatibility**: Not native, likely to adopt
- Framework-level, not protocol-level
- AWS integration suggests future A2A support

**Unique Value**: Role-playing agents, collaborative intelligence, enterprise-grade with AWS

**Sources**: [CrewAI](https://www.crewai.com/), [GitHub](https://github.com/crewAIInc/crewAI), [AWS Integration](https://docs.aws.amazon.com/prescriptive-guidance/latest/agentic-ai-frameworks/crewai.html)

---

#### 5. Microsoft Agent Framework (AutoGen successor)

**Type**: Enterprise agent SDK (.NET + Python)

**Integration Model**:
- SDK with local development
- Deploy to Azure AI Foundry
- Native A2A support
- Native MCP support

**A2A Compatibility**: **Native** (announced May 2025)
- Full A2A protocol implementation
- Copilot Studio can invoke any A2A agent

**Unique Value**: Enterprise-grade, Azure integration, convergence of AutoGen + Semantic Kernel

**Timeline**: GA targeted Q1 2026

**Sources**: [Microsoft Agent Framework](https://learn.microsoft.com/en-us/agent-framework/overview/agent-framework-overview), [Azure Blog](https://azure.microsoft.com/en-us/blog/introducing-microsoft-agent-framework/)

---

#### 6. Google Vertex AI Agent Engine

**Type**: Managed agent deployment platform

**Integration Model**:
- Deploy agents from ADK or any Python framework
- REST + gRPC APIs
- Interactions API for multimodal I/O
- 100+ enterprise connectors via Apigee

**A2A Compatibility**: **Native** (co-creator of A2A)
- Full A2A protocol implementation
- Agent Engine Runtime supports A2A deployment
- Sessions, Memory Bank GA as of 2026

**Unique Value**: Google Cloud integration, enterprise scale, multimodal support

**Sources**: [Vertex AI Agent Builder](https://cloud.google.com/products/agent-builder), [Agent Engine](https://docs.cloud.google.com/agent-builder/agent-engine/overview)

---

#### 7. Amazon Bedrock AgentCore

**Type**: Managed agent infrastructure

**Integration Model**:
- AgentCore Gateway: Zero-code MCP server creation
- AgentCore Runtime: A2A protocol support
- AgentCore Identity: OAuth 2.0 for third-party auth
- VPC connectivity for private resources

**A2A Compatibility**: **Native** (announced 2025)
- Full A2A protocol implementation in Runtime
- Gateway converts APIs → MCP servers automatically

**Unique Value**: AWS ecosystem integration, managed OAuth, VPC security

**Sources**: [Bedrock Agents](https://aws.amazon.com/bedrock/agents/), [AgentCore](https://aws.amazon.com/bedrock/agentcore/)

---

#### 8. Claude Agent SDK (Anthropic)

**Type**: Agent development SDK (TypeScript + Python)

**Integration Model**:
- SDK for building agents with Claude Code capabilities
- Shell access, file system, web browsing
- Programmatic control of agent loop
- Streaming execution events

**A2A Compatibility**: Not native, requires adapter
- SDK-level, not protocol-level
- Would run as backend for an A2A-compatible server

**Unique Value**: Claude Code's power programmable, sandboxed shell access

**Sources**: [Claude Agent SDK](https://docs.claude.com/en/api/agent-sdk/overview), [Engineering Blog](https://www.anthropic.com/engineering/building-agents-with-the-claude-agent-sdk)

---

#### 9. Dify.ai

**Type**: Open-source agentic workflow platform

**Integration Model**:
- Self-hosted or cloud
- Deploy workflows as APIs
- Convert workflows to MCP servers
- Plugin system for extensions

**A2A Compatibility**: Not native, MCP-focused
- Strong MCP support
- Workflows can become MCP servers

**Unique Value**: Visual workflow builder, RAG pipelines, 50+ built-in tools

**Sources**: [Dify.ai](https://dify.ai/), [GitHub](https://github.com/langgenius/dify)

---

#### 10. n8n

**Type**: Workflow automation with AI agents

**Integration Model**:
- LangChain-based agent nodes
- 500+ integrations
- MCP Server support
- Queue mode for horizontal scaling

**A2A Compatibility**: Not native, MCP-focused
- Can call n8n workflows via MCP Server
- Would need A2A adapter

**Unique Value**: Production workflow automation, extensive integrations

**Sources**: [n8n AI Agents](https://n8n.io/ai-agents/), [GitHub](https://github.com/n8n-io/n8n)

---

#### 11. LangGraph Platform

**Type**: Agent deployment infrastructure

**Integration Model**:
- Deploy LangGraph as REST API
- Multiple deployment options (Cloud, BYOC, Self-hosted)
- Built-in persistence, caching, retries
- Long-term memory APIs

**A2A Compatibility**: Likely to adopt
- LangChain involved in A2A consortium
- Platform designed for agent interop

**Unique Value**: LangChain ecosystem, streaming support, cron/webhooks

**Sources**: [LangGraph Platform](https://www.langchain.com/langgraph), [Deployment Options](https://changelog.langchain.com/announcements/langgraph-platform-new-deployment-options-for-agent-infrastructure)

---

#### 12. Wordware

**Type**: Natural language agent IDE

**Integration Model**:
- One-click API deployment
- Every workflow is both app and API
- Versioned releases
- HTTP request integration

**A2A Compatibility**: Not native, requires adapter
- Simple HTTP API pattern
- Would need A2A task lifecycle wrapper

**Unique Value**: 20x faster iteration, natural language programming

**Sources**: [Wordware](https://www.wordware.ai/), [Docs](https://docs.wordware.ai/deploy)

---

## Part 2: The A2A Protocol Standard

### Why A2A is the Answer

The Agent2Agent (A2A) protocol, now under Linux Foundation governance, is emerging as **the** standard for agent interoperability:

| Factor | Evidence |
|--------|----------|
| **Industry Backing** | Google, Microsoft, AWS, SAP, Salesforce, ServiceNow, 50+ partners |
| **Cloud Native Support** | Azure AI Foundry, Vertex AI, Bedrock AgentCore all native |
| **Complementary to MCP** | A2A for agents, MCP for tools - designed to work together |
| **Open Standard** | Linux Foundation governance, no vendor lock-in |
| **Production Ready** | V0.2 released, enterprises already deploying |

### A2A Protocol Summary

**Transport Options**:
- JSON-RPC 2.0 over HTTP
- gRPC with Protocol Buffers
- HTTP+REST with JSON

**Core Concepts**:

```
┌─────────────────────────────────────────────────────────────────────┐
│                         A2A Protocol                                 │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  Agent Card                    Task Lifecycle                        │
│  ┌─────────────────┐          ┌─────────────────────────────────┐  │
│  │ name, version   │          │ working → completed/failed       │  │
│  │ capabilities    │          │         → canceled/rejected      │  │
│  │ skills[]        │          │         → input_required         │  │
│  │ securitySchemes │          │         → auth_required          │  │
│  │ interfaces      │          └─────────────────────────────────┘  │
│  │ signature       │                                                │
│  └─────────────────┘          Message Structure                     │
│                               ┌─────────────────────────────────┐  │
│  Discovery                    │ role: "user" | "agent"           │  │
│  ┌─────────────────┐          │ parts: [TextPart, FilePart,     │  │
│  │ GET /agent.json │          │         DataPart]                │  │
│  │ (well-known)    │          └─────────────────────────────────┘  │
│  └─────────────────┘                                                │
│                               Streaming                             │
│  Operations                   ┌─────────────────────────────────┐  │
│  ┌─────────────────┐          │ SendStreamingMessage             │  │
│  │ SendMessage     │          │ SubscribeToTask                  │  │
│  │ GetTask         │          │ → TaskStatusUpdateEvent          │  │
│  │ ListTasks       │          │ → TaskArtifactUpdateEvent        │  │
│  │ CancelTask      │          └─────────────────────────────────┘  │
│  │ Subscribe       │                                                │
│  └─────────────────┘          Push Notifications (Webhooks)        │
│                               ┌─────────────────────────────────┐  │
│  Authentication               │ CreatePushNotificationConfig     │  │
│  ┌─────────────────┐          │ → Async task updates to client   │  │
│  │ API Key         │          └─────────────────────────────────┘  │
│  │ OAuth 2.0       │                                                │
│  │ OpenID Connect  │                                                │
│  │ Mutual TLS      │                                                │
│  └─────────────────┘                                                │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

**Key Principle**: Agents don't need access to each other's internal state, memory, or tools—they communicate through well-defined task interfaces.

**Sources**: [A2A Protocol](https://a2a-protocol.org/latest/), [Specification](https://a2a-protocol.org/latest/specification/), [Linux Foundation Announcement](https://www.linuxfoundation.org/press/linux-foundation-launches-the-agent2agent-protocol-project-to-enable-secure-intelligent-communication-between-ai-agents)

---

## Part 3: LaborForge Architecture Gap Analysis

### What the Current Roadmap Gets Right

| Aspect | Current Approach | Assessment |
|--------|------------------|------------|
| **Provider Abstraction** | `ExternalAgentProvider` base class | ✅ Correct pattern |
| **Single Container Multi-Agent** | OpenClaw agents in one gateway | ✅ Resource efficient |
| **Security Layers** | 5-layer security model | ✅ Comprehensive |
| **MCP Integration** | LaborForge MCP bridge skill | ✅ Important capability |
| **Seeding Pattern** | YAML-based agent registration | ✅ Consistent with stack |

### What Needs to Change

| Gap | Current Approach | Recommended Change |
|-----|------------------|-------------------|
| **Protocol Layer** | OpenClaw-specific API | **A2A as primary protocol** |
| **Discovery** | Custom registration | **A2A Agent Cards + `/api/discovery` (ADP semantics)** |
| **Task Lifecycle** | Custom session model | **A2A Task states** |
| **Streaming** | OpenClaw SSE | **A2A streaming protocol** |
| **Federation** | Separate from external agents | **Unified under A2A** |

### Existing LaborForge Infrastructure to Leverage

LaborForge already has significant infrastructure that aligns with A2A:

```
┌─────────────────────────────────────────────────────────────────────┐
│                 Existing LaborForge Infrastructure                   │
├─────────────────────────────────────────────────────────────────────┤
│                                                                      │
│  Internal discovery (ADP semantics)      Instance Card               │
│  modules/conversations/agent_discovery.py  modules/api/federation.py   │
│  modules/api/agent_discovery.py          modules/services/           │
│  ┌─────────────────────────┐            ┌───────────────────────┐   │
│  │ GET /api/discovery/     │            │ Ed25519 keypair       │   │
│  │     agents/available    │            │ Signed identity       │   │
│  │ AgentDiscoveryService   │            │ GET /api/federation/  │   │
│  │ Per-ecosystem scoping   │            │     v1/instance-card  │   │
│  └─────────────────────────┘            └───────────────────────┘   │
│           │                                       │                  │
│           │    A2ACardGenerator (modules/protocols/a2a/)              │
│           └──────────────────────────────────────►│                  │
│                    A2A Agent Cards + /.well-known/agent.json           │
│                                                                      │
│  Federation Models                       MCP Infrastructure          │
│  modules/models.py                       modules/mcp/                │
│  ┌─────────────────────────┐            ┌───────────────────────┐   │
│  │ FederatedPeer           │            │ MCP servers (20+)     │   │
│  │ FederationMessage       │            │ Tool execution        │   │
│  │ Trust levels            │            │ Multi-tenant scoping  │   │
│  │ Kill switch             │            │                       │   │
│  └─────────────────────────┘            └───────────────────────┘   │
│                                                                      │
└─────────────────────────────────────────────────────────────────────┘
```

**Key Insight**: Agent ORM → A2A Agent Card generation is **shipped** via `A2ACardGenerator`. LaborForge is an **A2A-native platform** at the external boundary; internal discovery uses `/api/discovery`.

---

## Part 4: Recommended Architecture

### Unified External Agent Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              LaborForge Platform                             │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                         A2A Gateway Layer                            │   │
│  │                    (Primary External Agent Interface)                │   │
│  ├─────────────────────────────────────────────────────────────────────┤   │
│  │                                                                      │   │
│  │  Inbound (LaborForge as A2A Server)                                 │   │
│  │  ┌────────────────────────────────────────────────────────────┐    │   │
│  │  │ /.well-known/agent.json  → Agent Cards for LF agents       │    │   │
│  │  │ /a2a/v1/tasks            → External agents invoke LF agents│    │   │
│  │  │ /a2a/v1/tasks/{id}       → Task status & artifacts         │    │   │
│  │  │ /a2a/v1/tasks/stream     → Streaming responses             │    │   │
│  │  └────────────────────────────────────────────────────────────┘    │   │
│  │                                                                      │   │
│  │  Outbound (LaborForge as A2A Client)                                │   │
│  │  ┌────────────────────────────────────────────────────────────┐    │   │
│  │  │ Invoke remote A2A agents (other LaborForge instances,      │    │   │
│  │  │ Vertex AI, Bedrock, Azure AI, etc.)                        │    │   │
│  │  └────────────────────────────────────────────────────────────┘    │   │
│  │                                                                      │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                      │                                      │
│                                      ▼                                      │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                      Protocol Adapter Layer                          │   │
│  │              (For providers that don't speak A2A natively)           │   │
│  ├─────────────────────────────────────────────────────────────────────┤   │
│  │                                                                      │   │
│  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐              │   │
│  │  │   OpenClaw   │  │  ElevenLabs  │  │   AutoGPT    │              │   │
│  │  │   Adapter    │  │   Adapter    │  │   Adapter    │              │   │
│  │  ├──────────────┤  ├──────────────┤  ├──────────────┤              │   │
│  │  │ A2A Task ←→  │  │ A2A Task ←→  │  │ A2A Task ←→  │              │   │
│  │  │ OpenClaw     │  │ WebSocket    │  │ Workflow     │              │   │
│  │  │ Session      │  │ Voice Stream │  │ Trigger      │              │   │
│  │  └──────────────┘  └──────────────┘  └──────────────┘              │   │
│  │                                                                      │   │
│  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐              │   │
│  │  │   CrewAI     │  │    Dify      │  │   Claude     │              │   │
│  │  │   Adapter    │  │   Adapter    │  │  Agent SDK   │              │   │
│  │  ├──────────────┤  ├──────────────┤  ├──────────────┤              │   │
│  │  │ A2A Task ←→  │  │ A2A Task ←→  │  │ A2A Task ←→  │              │   │
│  │  │ Crew Run     │  │ Workflow API │  │ SDK Stream   │              │   │
│  │  └──────────────┘  └──────────────┘  └──────────────┘              │   │
│  │                                                                      │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                      │                                      │
│                                      ▼                                      │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                    External Agent Runtimes                           │   │
│  ├─────────────────────────────────────────────────────────────────────┤   │
│  │                                                                      │   │
│  │  Local Containers              Managed Services                      │   │
│  │  ┌──────────────────┐         ┌──────────────────────────────────┐ │   │
│  │  │ openclaw         │         │ ElevenLabs API (cloud)           │ │   │
│  │  │ (laborforge-dev- │         │ Vertex AI Agent Engine           │ │   │
│  │  │  openclaw-1)     │         │ Bedrock AgentCore                │ │   │
│  │  └──────────────────┘         │ Azure AI Foundry                 │ │   │
│  │                               └──────────────────────────────────┘ │   │
│  │  Remote Instances                                                   │   │
│  │  ┌──────────────────────────────────────────────────────────────┐ │   │
│  │  │ Other LaborForge instances (federation via A2A)              │ │   │
│  │  └──────────────────────────────────────────────────────────────┘ │   │
│  │                                                                      │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Provider Type Taxonomy

```python
class ExternalAgentProviderType(Enum):
    """Types of external agent providers based on integration pattern."""

    # Native A2A - direct protocol communication
    A2A_NATIVE = "a2a_native"          # Vertex AI, Bedrock, Azure AI, LaborForge federation

    # Local Runtime - container running alongside LaborForge
    LOCAL_RUNTIME = "local_runtime"     # OpenClaw, AutoGPT (self-hosted)

    # Managed Service - cloud API
    MANAGED_SERVICE = "managed_service" # ElevenLabs, Wordware

    # Framework - SDK that we host
    FRAMEWORK = "framework"             # Claude Agent SDK, CrewAI
```

### Base Protocol Interface (A2A-Aligned)

```python
# modules/protocols/a2a/client.py

from abc import ABC, abstractmethod
from enum import Enum
from typing import AsyncIterator, Optional
from dataclasses import dataclass

class A2ATaskState(Enum):
    """A2A protocol task states."""
    WORKING = "working"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"
    REJECTED = "rejected"
    INPUT_REQUIRED = "input_required"
    AUTH_REQUIRED = "auth_required"

@dataclass
class A2AAgentCard:
    """A2A Agent Card for discovery."""
    name: str
    version: str
    description: str
    capabilities: dict  # streaming, pushNotifications, etc.
    skills: list[dict]  # name, description, inputSchema
    security_schemes: dict
    interfaces: list[str]  # ["JSON-RPC", "HTTP"]
    url: str
    signature: Optional[str] = None

@dataclass
class A2AMessage:
    """A2A protocol message."""
    role: str  # "user" or "agent"
    parts: list[dict]  # TextPart, FilePart, DataPart

@dataclass
class A2ATask:
    """A2A protocol task."""
    id: str
    context_id: Optional[str]
    state: A2ATaskState
    messages: list[A2AMessage]
    artifacts: list[dict]
    metadata: dict

class A2AClient(ABC):
    """
    A2A protocol client interface.

    All external agent communication goes through A2A semantics,
    whether the provider supports A2A natively or via adapter.
    """

    @abstractmethod
    async def get_agent_card(self) -> A2AAgentCard:
        """Fetch agent's capability card."""
        pass

    @abstractmethod
    async def send_message(
        self,
        message: A2AMessage,
        context_id: Optional[str] = None,
        configuration: Optional[dict] = None
    ) -> A2ATask:
        """Send message, returns task."""
        pass

    @abstractmethod
    async def send_streaming_message(
        self,
        message: A2AMessage,
        context_id: Optional[str] = None,
        configuration: Optional[dict] = None
    ) -> AsyncIterator[dict]:
        """Send message with streaming response."""
        pass

    @abstractmethod
    async def get_task(self, task_id: str) -> A2ATask:
        """Get task status and artifacts."""
        pass

    @abstractmethod
    async def cancel_task(self, task_id: str) -> bool:
        """Request task cancellation."""
        pass

    @abstractmethod
    async def subscribe_to_task(
        self,
        task_id: str
    ) -> AsyncIterator[dict]:
        """Stream updates for existing task."""
        pass
```

### Adapter Pattern for Non-A2A Providers

```python
# modules/providers/external_agents/adapters/openclaw.py

class OpenClawA2AAdapter(A2AClient):
    """
    Adapts OpenClaw's native API to A2A protocol semantics.

    Translates:
    - A2A Tasks ↔ OpenClaw Sessions
    - A2A Messages ↔ OpenClaw Messages
    - A2A States ↔ OpenClaw Session States
    """

    def __init__(self, gateway_url: str, token: str):
        self.gateway_url = gateway_url
        self.token = token
        self._native_client = OpenClawNativeClient(gateway_url, token)

    async def send_message(
        self,
        message: A2AMessage,
        context_id: Optional[str] = None,
        configuration: Optional[dict] = None
    ) -> A2ATask:
        # Translate A2A message to OpenClaw format
        openclaw_message = self._to_openclaw_message(message)

        # Send via native client
        session = await self._native_client.send(
            agent_id=configuration.get("agent_id"),
            message=openclaw_message,
            session_id=context_id  # A2A context_id maps to OpenClaw session
        )

        # Translate response back to A2A task
        return self._to_a2a_task(session)

    def _to_a2a_task(self, session: OpenClawSession) -> A2ATask:
        """Map OpenClaw session to A2A task."""
        state_map = {
            "active": A2ATaskState.WORKING,
            "completed": A2ATaskState.COMPLETED,
            "error": A2ATaskState.FAILED,
            "waiting": A2ATaskState.INPUT_REQUIRED,
        }
        return A2ATask(
            id=session.id,
            context_id=session.id,  # OpenClaw sessions are contexts
            state=state_map.get(session.status, A2ATaskState.WORKING),
            messages=[self._to_a2a_message(m) for m in session.messages],
            artifacts=session.artifacts or [],
            metadata={"openclaw_session": session.id}
        )
```

### LaborForge ↔ LaborForge Federation via A2A

```python
# modules/providers/external_agents/federation.py

class LaborForgeFederationClient(A2AClient):
    """
    A2A client for communicating with other LaborForge instances.

    Uses existing Federation infrastructure:
    - FederatedPeer for trust management
    - Instance Cards for identity verification
    - Ed25519 signatures for request signing
    """

    def __init__(self, peer: FederatedPeer, db: Session):
        self.peer = peer
        self.db = db
        self._signer = get_platform_instance_service(db)

    async def get_agent_card(self) -> A2AAgentCard:
        """Fetch remote agent card from peer's A2A endpoint."""
        # Verify peer trust level
        if self.peer.trust_level == TrustLevel.BLOCKED:
            raise FederationBlockedError(f"Peer {self.peer.instance_id} is blocked")

        # Fetch from remote /.well-known/agent.json
        response = await self._signed_request(
            "GET",
            f"{self.peer.base_url}/.well-known/agent.json"
        )
        return A2AAgentCard(**response.json())

    async def send_message(
        self,
        message: A2AMessage,
        context_id: Optional[str] = None,
        configuration: Optional[dict] = None
    ) -> A2ATask:
        """Send A2A message to federated peer."""
        # Build A2A SendMessageRequest
        payload = {
            "message": asdict(message),
            "configuration": configuration or {},
            "metadata": {
                "source_instance": self._signer.get_instance_id(),
                "ecosystem_id": configuration.get("ecosystem_id"),
            }
        }

        # Sign and send
        response = await self._signed_request(
            "POST",
            f"{self.peer.base_url}/a2a/v1/tasks",
            json=payload
        )

        return A2ATask(**response.json())

    async def _signed_request(self, method: str, url: str, **kwargs) -> Response:
        """Make request signed with instance key."""
        signature = self._signer.sign_request(method, url, kwargs.get("json"))
        headers = kwargs.pop("headers", {})
        headers["X-LaborForge-Signature"] = signature
        headers["X-LaborForge-Instance-ID"] = self._signer.get_instance_id()

        return await httpx.AsyncClient().request(method, url, headers=headers, **kwargs)
```

---

## Part 5: Revised Implementation Phases

### Phase 0: A2A Protocol Foundation (Week 1-2)

**Goal**: Implement A2A protocol layer as the foundation

| Task | Description |
|------|-------------|
| 0.1 | A2A data models (Task, Message, AgentCard) |
| 0.2 | A2A client interface (base class) |
| 0.3 | A2A server endpoints (LaborForge as A2A server) |
| 0.4 | Agent ORM → A2A Agent Card (`A2ACardGenerator`) — **shipped** |
| 0.5 | A2A ↔ native conversation bridging |

**Deliverable**: LaborForge agents discoverable and invocable via A2A

### Phase 1: OpenClaw Adapter (Week 2-3)

**Goal**: OpenClaw as first non-native A2A provider

| Task | Description |
|------|-------------|
| 1.1 | Docker setup (as per original roadmap) |
| 1.2 | OpenClaw native client |
| 1.3 | OpenClaw → A2A adapter |
| 1.4 | Agent registration via seeding |
| 1.5 | Integration tests |

**Deliverable**: OpenClaw agents invocable via A2A interface

### Phase 2: Federation via A2A (Week 3-4)

**Goal**: LaborForge ↔ LaborForge uses A2A

| Task | Description |
|------|-------------|
| 2.1 | Federation client implements A2AClient |
| 2.2 | Peer discovery includes A2A capability |
| 2.3 | Cross-instance agent invocation |
| 2.4 | Trust level enforcement |
| 2.5 | E2E federation tests |

**Deliverable**: Federated instances communicate via A2A

### Phase 3: ElevenLabs Adapter (Week 4-5)

**Goal**: ElevenLabs integration (voice and text agents)

| Task | Description |
|------|-------------|
| 3.1 | ElevenLabs API client |
| 3.2 | Voice/text mode handling |
| 3.3 | A2A adapter (task = conversation session) |
| 3.4 | WebSocket streaming → A2A streaming |
| 3.5 | Agent seeding (voice + text modes) |

**Deliverable**: ElevenLabs agents (voice or text) via A2A

### Phase 4: Cloud Provider Adapters (Week 5-6)

**Goal**: Native A2A cloud services

| Task | Description |
|------|-------------|
| 4.1 | Vertex AI Agent Engine client |
| 4.2 | Bedrock AgentCore client |
| 4.3 | Azure AI Foundry client (when GA) |
| 4.4 | Dynamic cloud agent discovery |
| 4.5 | Provider health monitoring |

**Deliverable**: Cloud-hosted agents accessible via same interface

### Phase 5: Security & Governance (Week 6-7)

**Goal**: Production-ready security

| Task | Description |
|------|-------------|
| 5.1 | A2A authentication schemes |
| 5.2 | Per-ecosystem agent access policies |
| 5.3 | Rate limiting per external agent |
| 5.4 | Audit logging for all A2A traffic |
| 5.5 | Kill switch for external agents |

**Deliverable**: Enterprise-grade security for external agents

### Phase 6: Platform Access (SaaS for Agents) (Week 7-8)

**Goal**: External agents consume LaborForge capabilities

| Task | Description |
|------|-------------|
| 6.1 | A2A skill for MCP tool access |
| 6.2 | Memory system access via A2A |
| 6.3 | RAG access via A2A |
| 6.4 | Usage metering & billing hooks |
| 6.5 | Developer portal for external agents |

**Deliverable**: Full "SaaS for Agents" capability

---

## Part 6: Comparison Summary

### Original Roadmap vs. Recommended

| Aspect | Original Roadmap | Recommended |
|--------|------------------|-------------|
| **Primary Protocol** | Custom per-provider | **A2A for all** |
| **Provider Interface** | `ExternalAgentProvider` | **`A2AClient` + adapters** |
| **Federation** | Separate system | **Unified under A2A** |
| **Discovery** | Custom registration | **A2A Agent Cards** |
| **Task Model** | Sessions | **A2A Tasks** |
| **Streaming** | Provider-specific | **A2A streaming** |
| **Cloud Providers** | Not covered | **Native A2A** |
| **Voice Agents** | Mentioned for future | **Explicit adapter pattern** |

### Benefits of A2A-First Approach

1. **Interoperability**: Any A2A-compatible agent (Vertex AI, Bedrock, Azure, other LaborForge instances) works immediately

2. **Future-Proof**: As more providers adopt A2A, no additional work needed

3. **Simpler Adapters**: Non-A2A providers only need one translation layer

4. **Unified Federation**: Cross-instance communication uses same protocol as external agents

5. **Industry Alignment**: Google, Microsoft, AWS all converging on A2A

6. **Cleaner Architecture**: One protocol to rule them all, not N custom integrations

---

## Part 7: Provider-Specific Notes

### OpenClaw

- **Integration**: A2A adapter over native JSON-RPC API
- **Runtime**: Local container (`laborforge-dev-openclaw-1`)
- **Multi-tenancy**: Native `agents.list[]` with namespace isolation
- **Special Capabilities**: Browser automation, file system, code execution

### ElevenLabs

- **Integration**: A2A adapter over WebSocket API
- **Runtime**: Cloud managed service
- **Agent Modes**: Voice agents OR text-only agents (configurable)
- **Multi-tenancy**: Per-ecosystem API key or shared with billing tracking
- **Special Capabilities**: Real-time voice I/O, emotional TTS, text-only mode for lower latency

### LaborForge Federation

- **Integration**: Native A2A (LaborForge implements A2A server)
- **Runtime**: Remote LaborForge instances
- **Multi-tenancy**: Per-ecosystem federation policies
- **Special Capabilities**: Full agent collaboration, shared memories

### Vertex AI / Bedrock / Azure

- **Integration**: Native A2A (they implement A2A)
- **Runtime**: Cloud managed services
- **Multi-tenancy**: Per-ecosystem cloud credentials
- **Special Capabilities**: Enterprise scale, managed infrastructure

### Claude Agent SDK

- **Integration**: A2A adapter; SDK runs inside LaborForge container
- **Runtime**: Local (SDK-based, not separate container)
- **Multi-tenancy**: Per-agent sandbox configuration
- **Special Capabilities**: Shell access, code execution, web browsing

---

## Appendix: Decision Matrix

### Which Providers to Prioritize?

| Provider | Strategic Value | Implementation Effort | Recommended Priority |
|----------|-----------------|----------------------|---------------------|
| **A2A Protocol Core** | Critical | Medium | **P0** |
| **OpenClaw** | High (autonomous, popular) | Medium | **P1** |
| **Federation** | High (platform network) | Low (uses A2A) | **P1** |
| **ElevenLabs** | High (voice + text agents) | Medium | **P2** |
| **Vertex AI** | Medium (GCP users) | Low (native A2A) | **P2** |
| **Bedrock** | Medium (AWS users) | Low (native A2A) | **P2** |
| **Azure AI** | Medium (enterprise) | Low (native A2A) | **P3** (wait for GA) |
| **Claude Agent SDK** | Medium (Anthropic alignment) | Medium | **P3** |
| **CrewAI** | Low (niche) | Medium | **P4** |
| **AutoGPT** | Low (declining interest) | Medium | **P4** |
| **Dify/n8n** | Low (workflow, not agent) | Low | **P5** |

---

## References

- [A2A Protocol Specification](https://a2a-protocol.org/latest/specification/)
- [Google A2A Announcement](https://developers.googleblog.com/en/a2a-a-new-era-of-agent-interoperability/)
- [Microsoft A2A Support](https://www.microsoft.com/en-us/microsoft-cloud/blog/2025/05/07/empowering-multi-agent-apps-with-the-open-agent2agent-a2a-protocol/)
- [AWS Bedrock AgentCore A2A](https://aws.amazon.com/blogs/machine-learning/introducing-agent-to-agent-protocol-support-in-amazon-bedrock-agentcore-runtime/)
- [Linux Foundation A2A Project](https://www.linuxfoundation.org/press/linux-foundation-launches-the-agent2agent-protocol-project-to-enable-secure-intelligent-communication-between-ai-agents)
- [ElevenLabs Agents Platform](https://elevenlabs.io/docs/agents-platform/overview)
- [OpenClaw Documentation](https://docs.openclaw.ai/)
- [Microsoft Agent Framework](https://learn.microsoft.com/en-us/agent-framework/overview/agent-framework-overview)
- [Claude Agent SDK](https://docs.claude.com/en/api/agent-sdk/overview)
- [Vertex AI Agent Engine](https://docs.cloud.google.com/agent-builder/agent-engine/overview)
