# Federation & ADP Enhancement Roadmap

> **⚠️ Partially historical (2026-06-17)** — ADP HTTP endpoints (`/api/adp/v1/*`) were **not** kept as the external surface; use [PROTOCOL_STACK.md](PROTOCOL_STACK.md) for current layers. A2A + `/api/discovery` + federation API are live. Endpoint tables in this doc may reference removed routes.

## Executive Summary

LaborForge has a solid foundation for federated agent communication with the Agent Discovery Protocol (ADP) and Instance Card system. This document analyzes the current state, identifies polish items, and maps out high-value enhancements for platform-to-platform connectivity.

**Vision**: A federated network where LaborForge agents can discover, authenticate, and invoke each other across platform boundaries—and interoperate with the broader AI agent ecosystem via industry-standard protocols.

---

## Protocol Architecture Strategy

### The Hybrid Approach

LaborForge uses a layered protocol architecture where each layer solves a distinct problem:

```
┌─────────────────────────────────────────────────────────────────┐
│                      External World                             │
│        (Other AI platforms, A2A-compatible agents)              │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│                    A2A Gateway Layer                            │
│  • /.well-known/agent.json (Agent Card)                         │
│  • /a2a/v1/ endpoints (Tasks, Messages)                         │
│  • Industry standard - 150+ organizations                       │
│  • Maps external requests → internal invocations                │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│                    Federation Layer                             │
│  • Instance Cards (cryptographic identity)                      │
│  • FederatedPeer (trust levels, reputation, permissions)        │
│  • Signed requests between known instances                      │
│  • Trust management that A2A explicitly defers                  │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│                    Discovery Layer (ADP)                        │
│  • Agent discovery with rich metadata                           │
│  • Ecosystem-aware agent listings                               │
│  • Cache for fast autocomplete                                  │
│  • Source of truth → generates A2A Agent Cards                  │
└────────────────────────────┬────────────────────────────────────┘
                             │
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│                    Tool Layer (MCP)                             │
│  • Anthropic's Model Context Protocol                           │
│  • Agent ↔ Tool communication                                   │
│  • A2A explicitly complements MCP                               │
└─────────────────────────────────────────────────────────────────┘
```

### Why Each Layer Exists

| Layer | Protocol | Problem Solved | Why Not Remove? |
|-------|----------|----------------|-----------------|
| **A2A** | Google/Linux Foundation | External agent interop | Industry standard; isolation without it |
| **Federation** | LaborForge | Trust between instances | A2A punts on trust ("handle auth out of band") |
| **ADP** | LaborForge | Agent discovery | Optimized for internal use; generates A2A cards |
| **MCP** | Anthropic | Tool execution | A2A says "MCP is for tools, we're for agents" |

### Key Design Decisions

1. **ADP is the source of truth** for agent metadata; A2A Agent Cards are derived from ADP
2. **Federation handles trust** that A2A explicitly doesn't address
3. **A2A is the external interface** for non-LaborForge agents
4. **MCP remains unchanged** - it's complementary, not competing

### Protocol Comparison

```
                    A2A Agent Card          LaborForge ADP
                    ──────────────          ──────────────
Identity            name                    slug + display_name
Description         description             tagline + description
Capabilities        skills[]                capabilities{}
Invocation URL      supportedInterfaces[]   invoke_endpoint
Auth                securitySchemes[]       (via Federation layer)
Discovery           /.well-known/agent.json /api/adp/v1/agents
```

**Transformation**: `ADP Agent → A2A Agent Card` is straightforward:

```python
def adp_to_a2a_skill(agent: ADPAgent) -> dict:
    return {
        "id": agent.slug,
        "name": agent.display_name,
        "description": agent.tagline,
        "tags": list(agent.capabilities.keys()),
        "examples": [agent.system_prompt_excerpt] if agent.system_prompt_excerpt else []
    }
```

---

## Part 1: Current State Analysis

### What Exists Today

#### 1. Agent Discovery Protocol (ADP)

**Location**: `modules/protocols/adp/`

| Component | File | Purpose |
|-----------|------|---------|
| Models | `models.py` | Portable, platform-agnostic Pydantic models |
| Collector | `collector.py` | Transforms LaborForge agents → ADP format |
| Server | `server.py` | FastAPI router exposing ADP endpoints |

**Endpoints**:
- `GET /api/adp/v1/agents` - Platform-wide public agents
- `GET /api/adp/v1/agents/{slug}` - Single public agent
- `GET /api/adp/v1/ecosystems/{eco}/agents` - Per-ecosystem agents
- `GET /api/adp/v1/ecosystems/{eco}/agents/{slug}` - Single ecosystem agent
- `POST /api/adp/v1/ecosystems/{eco}/agents/{slug}/invoke` - Agent invocation
- `GET /api/adp/v1/resolve` - @mention resolution

**Key Features**:
- ✅ Portable protocol (no LaborForge dependencies in models)
- ✅ Pre-computed cache for sub-10ms responses (ADPCache table)
- ✅ Redis front-cache with 60s TTL
- ✅ Per-ecosystem and platform-level caching
- ✅ Search/filter support
- ✅ Agent invocation endpoint (creates conversation, executes turn)
- ✅ @mention resolution

**Ecosystem Configuration** (in Ecosystem model):
- `adp_enabled` - Enable ADP for ecosystem
- `adp_public_discovery` - Include in platform-wide listings
- `adp_public_agent_ids` - Which agents to expose publicly
- `adp_require_auth` - Require auth for ecosystem-level ADP

#### 2. Instance Card & Platform Identity

**Location**: `modules/services/platform_instance_service.py`

**What it provides**:
- Ed25519 keypair generation and storage
- Unique instance_id per installation
- Signed Instance Card for identity verification
- Public metadata for ADP responses

**Endpoint**: `GET /api/public/instance`

**Instance Card Fields**:
```json
{
  "card_version": "v1",
  "generated_at": "2025-01-15T...",
  "instance_id": "uuid",
  "public_key": "base64-ed25519",
  "key_version": 1,
  "endpoints": {
    "instance_card_url": "/api/public/instance",
    "adp_base": "/api/adp/v1"
  },
  "signature_algorithm": "ed25519",
  "signature": "base64-signature",
  "notes": {
    "identity_rotates_on_reset": true,
    "no_network_registration_by_default": true
  }
}
```

**ADP Integration**:
- All ADP responses include `metadata.instance` block
- `metadata.instance_card_url` points to verification endpoint

### What's Solid

1. **Protocol Design** - ADP models are clean, portable, well-documented
2. **Performance** - Pre-computed cache strategy is sound
3. **Cryptographic Foundation** - Ed25519 signing is industry standard
4. **Minimal Footprint** - No "phone home" behavior by default
5. **Ecosystem Granularity** - Fine-grained control per ecosystem

### Gaps & Polish Needs

| Area | Issue | Impact |
|------|-------|--------|
| **Capability Detection** | Hardcoded `supports_streaming=False`, etc. | Inaccurate agent capabilities |
| **Base URL** | Often empty, causing relative paths | Cross-instance discovery broken |
| **Cache Freshness** | No invalidation on agent changes | Stale data up to 5 minutes |
| **Error Handling** | Generic 500s on invoke failures | Poor debugging experience |
| **Rate Limiting** | No protection on public endpoints | DoS vulnerability |
| **Signature Verification** | No utility to verify Instance Cards | Trust establishment incomplete |
| **Network Discovery** | No peer registration | Islands, not network |

---

## Part 2: Polish Items (Quick Wins)

### 2.1 Fix Capability Detection in Collector

**File**: `modules/protocols/adp/collector.py:59-67`

```python
# CURRENT (hardcoded)
capabilities = ADPCapabilities(
    tools=tools,
    languages=["en"],
    max_context_length=4096,
    supports_streaming=False,
    supports_images=False,
    supports_files=True,
)

# IMPROVED (detected from agent/provider config)
def _detect_capabilities(agent: Agent, db: Session) -> ADPCapabilities:
    # Detect streaming from provider
    supports_streaming = agent.provider in ("openai", "anthropic", "google")

    # Detect multimodal from model
    multimodal_models = {"gpt-4o", "gpt-4-turbo", "claude-3", "gemini"}
    supports_images = any(m in (agent.model or "").lower() for m in multimodal_models)

    # Get context length from provider config
    max_context = _get_model_context_length(agent.provider, agent.model, db)

    return ADPCapabilities(
        tools=tools,
        languages=_detect_languages(agent),
        max_context_length=max_context,
        supports_streaming=supports_streaming,
        supports_images=supports_images,
        supports_files=True,
    )
```

### 2.2 Base URL Configuration

Add to environment/config:

```python
# config/app_config.yaml or environment
LABORFORGE_PUBLIC_BASE_URL: "https://laborforge.io"
```

Update collector to use it:

```python
# modules/protocols/adp/collector.py
import os

def _get_base_url() -> str:
    return os.getenv("LABORFORGE_PUBLIC_BASE_URL", "").rstrip("/")
```

### 2.3 Cache Invalidation Hook

**File**: `modules/api/agents.py` (after agent create/update/delete)

```python
from modules.tasks.adp_tasks import invalidate_adp_cache

# In agent CRUD operations:
background_tasks.add_task(invalidate_adp_cache, ecosystem_id=agent.ecosystem_id)
```

**File**: `modules/tasks/adp_tasks.py` (new)

```python
def invalidate_adp_cache(ecosystem_id: int):
    """Mark ecosystem cache as stale, triggering immediate regeneration."""
    from modules.protocols.adp.collector import ADPDataCollector
    # Either regenerate immediately or mark for next scheduled run
```

### 2.4 Rate Limiting on Public Endpoints

**File**: `modules/protocols/adp/server.py`

```python
from fastapi_limiter.depends import RateLimiter

@router.get("/agents", response_model=ADPAgentList)
async def list_platform_agents(
    ...,
    _: None = Depends(RateLimiter(times=60, seconds=60)),  # 60 req/min
):
```

### 2.5 Instance Card Verification Utility

**File**: `modules/services/platform_instance_service.py` (add method)

```python
def verify_instance_card(self, card: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
    """
    Verify an Instance Card's signature.

    Returns:
        (is_valid, error_message)
    """
    try:
        public_key_b64 = card.get("public_key", "")
        signature_b64 = card.get("signature", "")

        # Reconstruct unsigned payload
        unsigned = {k: v for k, v in card.items()
                   if k not in ("signature", "signature_algorithm", "notes")}

        # Verify
        public_key = Ed25519PublicKey.from_public_bytes(self._b64decode(public_key_b64))
        canonical = self._canonical_json(unsigned)
        public_key.verify(self._b64decode(signature_b64), canonical)

        return True, None
    except Exception as e:
        return False, str(e)
```

---

## Part 3: High-Value Enhancements

### 3.1 Federated Directory (Network Registry)

**Concept**: A voluntary, decentralized directory of LaborForge instances.

**Architecture Options**:

| Option | Pros | Cons |
|--------|------|------|
| **Central Registry** | Simple, single source of truth | Single point of failure |
| **DHT (Distributed Hash Table)** | Truly decentralized | Complex, requires coordination |
| **DNS-Based** | Standard, no new infra | Limited metadata |
| **Hybrid: Seed Servers** | Best of both | Slightly complex |

**Recommended**: Hybrid with Seed Servers

```
┌─────────────────┐      ┌─────────────────┐
│ laborforge.io   │◄────►│ other-instance  │
│ (seed server)   │      │                 │
└────────┬────────┘      └────────┬────────┘
         │                        │
         ▼                        ▼
┌─────────────────────────────────────────┐
│         Federated Directory             │
│  (replicated across participating nodes) │
└─────────────────────────────────────────┘
```

**Data Model**:

```python
class FederatedPeer(Base):
    """Known peer instances in the federation."""
    __tablename__ = "federated_peers"

    id = Column(Integer, primary_key=True)
    instance_id = Column(String, unique=True, nullable=False)
    display_name = Column(String, nullable=True)
    base_url = Column(String, nullable=False)
    public_key = Column(String, nullable=False)
    key_version = Column(Integer, default=1)

    # Discovery metadata
    last_seen = Column(DateTime, nullable=True)
    last_verified = Column(DateTime, nullable=True)
    trust_level = Column(String, default="unknown")  # unknown, verified, trusted, blocked

    # Cached capabilities
    adp_enabled = Column(Boolean, default=True)
    public_agent_count = Column(Integer, default=0)

    # Relationship tracking
    added_by = Column(String, nullable=True)  # manual, discovery, referral
    referrer_instance_id = Column(String, nullable=True)
```

**Endpoints**:

```python
# GET /api/federation/v1/directory
# List known peers (with optional filters)

# POST /api/federation/v1/register
# Register this instance with a seed server

# POST /api/federation/v1/peers
# Manually add a peer

# GET /api/federation/v1/peers/{instance_id}
# Get peer details

# POST /api/federation/v1/peers/{instance_id}/verify
# Verify peer's Instance Card
```

### 3.2 Cross-Instance Agent Invocation

**Concept**: Invoke agents on remote instances via ADP.

**Flow**:

```
Local User → Local Agent → ADP Invoke → Remote Instance → Remote Agent
                               │
                               ▼
                    [Signed Request with Instance Card]
```

**Authentication Options**:

1. **Instance-to-Instance Trust**: Signed requests between known peers
2. **User Token Forwarding**: Pass user credentials (OAuth delegation)
3. **API Key Exchange**: Pre-shared keys between instances

**Implementation**:

```python
class RemoteAgentClient:
    """Client for invoking agents on remote instances."""

    def __init__(self, peer: FederatedPeer, local_instance_service: PlatformInstanceService):
        self.peer = peer
        self.local_svc = local_instance_service

    async def invoke(
        self,
        ecosystem_slug: str,
        agent_slug: str,
        message: str,
        context: Dict[str, Any] = None,
    ) -> ADPInvokeResponse:
        """Invoke a remote agent with signed request."""

        # Build signed request
        request_payload = {
            "message": message,
            "context": context or {},
            "invoker": {
                "instance_id": self.local_svc.ensure_instance_identity().instance_id,
                "type": "instance",
            },
            "timestamp": datetime.utcnow().isoformat(),
        }

        # Sign the request
        signature = self.local_svc._sign_payload(
            self.local_svc.ensure_instance_identity(),
            request_payload
        )

        # Send to remote
        url = f"{self.peer.base_url}/api/adp/v1/ecosystems/{ecosystem_slug}/agents/{agent_slug}/invoke"
        headers = {
            "X-LaborForge-Instance-ID": self.local_svc.ensure_instance_identity().instance_id,
            "X-LaborForge-Signature": signature,
        }

        response = await httpx.post(url, json=request_payload, headers=headers)
        return ADPInvokeResponse(**response.json())
```

### 3.3 Agent Mesh / Multi-Hop Routing

**Concept**: Agent A can invoke Agent B, which invokes Agent C on another instance.

```
User → AgentA(local) → AgentB(local) → AgentC(remote) → AgentD(remote2)
```

**Requirements**:
- Request tracing (correlation IDs)
- Hop counting (prevent infinite loops)
- Permission propagation
- Cost attribution across instances

**Data Model**:

```python
class FederatedInvocationTrace(Base):
    """Track cross-instance invocation chains."""
    __tablename__ = "federated_invocation_traces"

    id = Column(Integer, primary_key=True)
    trace_id = Column(String, unique=True, nullable=False)  # Correlation ID

    # Origin
    origin_instance_id = Column(String, nullable=False)
    origin_user_id = Column(Integer, nullable=True)
    origin_agent_id = Column(Integer, nullable=True)

    # This hop
    hop_number = Column(Integer, default=0)
    local_agent_id = Column(Integer, nullable=True)
    local_conversation_id = Column(Integer, nullable=True)

    # Next hop (if forwarded)
    next_instance_id = Column(String, nullable=True)
    next_agent_slug = Column(String, nullable=True)

    # Timing
    received_at = Column(DateTime, nullable=False)
    completed_at = Column(DateTime, nullable=True)

    # Status
    status = Column(String, default="pending")  # pending, completed, failed, timeout
```

### 3.4 Federated Search

**Concept**: Search agents across all known peers in parallel.

**Implementation**:

```python
async def federated_agent_search(
    query: str,
    db: Session,
    include_local: bool = True,
    include_peers: bool = True,
    timeout: float = 5.0,
) -> List[ADPAgent]:
    """Search agents across local and federated instances."""

    results = []

    # Local search
    if include_local:
        local_agents = get_adp_cache(db, ecosystem_slug=None)
        if local_agents:
            results.extend(_filter_by_query(local_agents.agents, query))

    # Federated search (parallel)
    if include_peers:
        peers = db.query(FederatedPeer).filter(
            FederatedPeer.trust_level.in_(["verified", "trusted"]),
            FederatedPeer.adp_enabled == True,
        ).all()

        async with httpx.AsyncClient(timeout=timeout) as client:
            tasks = [
                _search_peer(client, peer, query)
                for peer in peers
            ]
            peer_results = await asyncio.gather(*tasks, return_exceptions=True)

            for peer, result in zip(peers, peer_results):
                if isinstance(result, list):
                    # Mark agents with source instance
                    for agent in result:
                        agent.metadata["source_instance"] = peer.instance_id
                        agent.metadata["source_url"] = peer.base_url
                    results.extend(result)

    return results
```

### 3.5 Trust & Reputation System

**Concept**: Build trust over time based on behavior.

**Trust Levels**:

| Level | Description | Capabilities |
|-------|-------------|--------------|
| `unknown` | Never verified | View only |
| `verified` | Instance Card validated | Search, limited invoke |
| `trusted` | Manually approved + good history | Full invoke, mesh routing |
| `blocked` | Explicitly blocked | Nothing |

**Reputation Factors**:

```python
class PeerReputationMetrics:
    uptime_percentage: float  # How often is it available?
    response_latency_p95: float  # How fast?
    error_rate: float  # How reliable?
    abuse_reports: int  # Community feedback
    verified_by_count: int  # How many others trust it?
    age_days: int  # How long has it been around?
```

### 3.6 Capability Negotiation

**Concept**: Instances advertise and negotiate capabilities.

**Extended Instance Card**:

```json
{
  "card_version": "v2",
  "instance_id": "...",
  "capabilities": {
    "protocols": ["adp/v1", "adp/v2"],
    "features": ["federated_search", "mesh_routing", "streaming"],
    "rate_limits": {
      "public_requests_per_minute": 60,
      "authenticated_requests_per_minute": 600
    },
    "supported_auth": ["instance_signature", "oauth2", "api_key"]
  },
  "policies": {
    "allows_anonymous_discovery": true,
    "allows_anonymous_invoke": false,
    "requires_peer_registration": true
  }
}
```

---

## Part 4: Implementation Phases

### Phase 1: Foundation Polish (1-2 weeks effort)

- [ ] Fix capability detection in ADP collector
- [ ] Add LABORFORGE_PUBLIC_BASE_URL configuration
- [ ] Add cache invalidation hooks
- [ ] Add rate limiting on public endpoints
- [ ] Add Instance Card verification utility
- [ ] Add comprehensive logging for ADP operations
- [ ] Write unit tests for ADP models and collector

### Phase 2: Peer Management (2-3 weeks effort)

- [x] Create FederatedPeer model and migrations
- [x] Create `/api/federation/v1/` router
- [x] Implement manual peer addition/removal
- [x] Implement peer verification (fetch + verify Instance Card)
- [x] Add directory sharing endpoints (gossip protocol foundation)
- [x] Add CLI commands for peer directory (ops_cli.py)
- [x] Create scheduled task for peer health checks
- [ ] Add admin UI for peer management (optional - backend-first)

### Phase 3: Cross-Instance Invoke (2-3 weeks effort) ✅

- [x] Create RemoteAgentClient (`modules/federation/remote_client.py`)
- [x] Add signed request support to ADP invoke endpoint (`modules/federation/signing.py`)
- [x] Implement request signature verification (`modules/federation/auth.py`)
- [x] Add invocation tracing (FederatedInvocationTrace model)
- [x] Add hop limiting and loop detection
- [x] Create MCP tool for remote agent invocation (`modules/mcp_servers/federation/`)

### Phase 3.5: A2A Gateway - Agent Card (1-2 weeks effort) ✅

Publish A2A-compatible Agent Card so external agents can discover us.

- [x] Create `/.well-known/agent.json` endpoint (`modules/protocols/a2a/server.py`)
- [x] Generate Agent Card from ADP agent listings (`modules/protocols/a2a/generator.py`)
- [x] Include skills derived from public agents
- [x] Add supportedInterfaces pointing to A2A task endpoint
- [x] Sign Agent Card using Instance Card keys (JWS per RFC 7515)
- [x] Add protocol version negotiation (`/a2a/v1/versions`)

**Agent Card Structure**:
```json
{
  "protocolVersions": ["1.0"],
  "name": "LaborForge Instance",
  "description": "AI agent platform",
  "supportedInterfaces": [
    {"protocol": "json-rpc", "url": "/a2a/v1/"}
  ],
  "capabilities": {
    "streaming": true,
    "pushNotifications": false
  },
  "skills": [
    {"id": "analyst", "name": "Research Analyst", "description": "..."}
  ],
  "securitySchemes": {
    "laborforge_federation": {
      "type": "custom",
      "description": "Instance Card signature verification"
    }
  }
}
```

### Phase 4: A2A Gateway - Task Execution (2-3 weeks effort) ✅

Implement A2A task lifecycle so external agents can invoke our agents.

- [x] Create `/a2a/v1/` router with JSON-RPC 2.0 binding (`modules/protocols/a2a/server.py`)
- [x] Implement `SendMessage` → creates task, invokes agent
- [x] Implement `GetTask` → returns task state and history
- [x] Implement `CancelTask` → cancels running invocation
- [x] Implement `ListTasks` → list tasks with filtering
- [x] Map A2A tasks to internal conversations (`modules/protocols/a2a/task_executor.py`)
- [x] Track A2A task → conversation mapping in DB (`A2ATask` model)
- [x] Add streaming support via Server-Sent Events (`/a2a/v1/tasks/{id}/stream`, `/a2a/v1/stream`)
- [x] Integrate with Federation layer for trust checks (caller identity extraction)

**Endpoints Implemented**:
| Endpoint | Method | Description |
|----------|--------|-------------|
| `/a2a/v1/` | POST | JSON-RPC 2.0 (SendMessage, GetTask, ListTasks, CancelTask) |
| `/a2a/v1/tasks/{id}/stream` | GET | SSE stream for task updates |
| `/a2a/v1/stream` | POST | Streaming message send |
| `/a2a/v1/health` | GET | Health check with task stats |
| `/a2a/v1/versions` | GET | Protocol version negotiation |

**A2A Task Model** (implemented in `modules/models.py`):
```python
class A2ATask(Base):
    """Maps A2A tasks to internal conversations."""
    __tablename__ = "a2a_tasks"

    id = Column(Integer, primary_key=True)
    task_id = Column(String(64), unique=True, nullable=False)
    context_id = Column(String(64), nullable=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"))
    agent_id = Column(Integer, ForeignKey("agents.id"))
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"))
    caller_instance_id = Column(String(64), nullable=True)
    caller_agent_id = Column(String(255), nullable=True)
    caller_ip = Column(String(45), nullable=True)
    status = Column(String(20), default="submitted")
    # States: submitted, working, completed, failed, cancelled, input_required, rejected, auth_required
    skill_id = Column(String(255), nullable=True)
    message_count = Column(Integer, default=0)
    artifacts = Column(JSONB, nullable=True)
    push_notification_url = Column(String(2048), nullable=True)
    # ... timestamps and metadata
```

### Phase 5: Federated Discovery (2-3 weeks effort) ✅

- [x] Implement federated search endpoint (`modules/api/federation.py`)
- [x] Add peer agent caching (`PeerAgentCache` model)
- [x] Create seed server registration flow
- [x] Implement gossip protocol for peer discovery
- [x] Add federated search to Federation MCP server
- [ ] Add UI for federated agent search (optional - backend-first)

### Phase 6: Content Access for External Agents (2-3 weeks effort) ✅

Enable external agents to interact with content (documents, conversations).

- [x] Add `federated_access` field to Content model
- [x] Add `federated_access_policy` JSONB for fine-grained control
- [x] Create FederatedContentAccess table for audit logging
- [x] Expose content access as A2A skills (platform:content_search, platform:content_rag, platform:content_read)
- [x] Add remote participant tracking to Conversation model (`remote_participants` JSONB)
- [x] Add remote agent attribution to Message model (`remote_instance_id`, `remote_agent_id`, `is_federated`)
- [x] Implement content RAG as A2A skill (ContentRag method)
- [x] Implement conversation participation (JoinConversation, SendRemoteMessage methods)

**Content Federation Fields** (implemented in `modules/models.py`):
```python
class Content:
    # Existing: visibility = private | ecosystem | public

    # New: Federated access control
    federated_access = Column(String(20), default="none")
    # none | discoverable | readable | writable

    federated_access_policy = Column(JSONB)
    # {
    #   "allowed_instances": ["*"] or ["instance_id_1", ...],
    #   "allowed_trust_levels": ["trusted", "verified"],
    #   "require_attribution": true,
    #   "rate_limit_per_day": 100,
    #   "allowed_operations": ["search", "read", "summarize", "rag_query"],
    #   "redact_fields": ["author_email"]
    # }
```

**Conversation Federation Fields**:
```python
class Conversation:
    federated_access = Column(String(20), default="none")
    # none | observable | participatory | collaborative
    remote_participants = Column(JSONB, default=[])
    federated_message_count = Column(Integer, default=0)
    allow_remote_invocation = Column(Boolean, default=False)
```

**Message Federation Attribution**:
```python
class Message:
    remote_instance_id = Column(String(64), nullable=True)
    remote_agent_id = Column(String(255), nullable=True)
    remote_agent_name = Column(String(255), nullable=True)
    remote_instance_name = Column(String(255), nullable=True)
    federation_trace_id = Column(String(64), nullable=True)
    is_federated = Column(Boolean, default=False)
```

**A2A Platform Skills**:
| Method | Description |
|--------|-------------|
| `ContentSearch` | Search federated content |
| `ContentRag` | RAG query against federated content |
| `ContentRead` | Read specific content |
| `JoinConversation` | Join a conversation as remote agent |
| `SendRemoteMessage` | Send message as remote agent |

**Files Created/Modified**:
- `modules/models.py` - Added federation fields to Content, Conversation, Message
- `modules/models.py` - Added FederatedContentAccess audit table
- `modules/federation/content_access.py` - FederatedContentAccessService
- `modules/protocols/a2a/generator.py` - Platform skills generation
- `modules/protocols/a2a/server.py` - Platform skill handlers

### Phase 7: Trust & Reputation (2-3 weeks effort) ✅

- [x] Implement trust level system (in FederatedPeer model)
- [x] Create reputation metrics collection (scheduled task)
- [x] Add trust-based permission gating for A2A requests
- [x] Create admin controls for trust management (MCP tools)
- [x] Implement abuse reporting system
- [x] Add automatic trust demotion on repeated failures
- [x] Create federation kill switch (master enable/disable)
- [x] Add maintenance mode with user messaging
- [x] Create federation settings YAML for seeding

**Kill Switch & Control System** (implemented in `modules/federation/trust_service.py`):
- `FederationTrustService` - Central trust management service
- `activate_kill_switch(reason)` - Emergency disable all federation
- `deactivate_kill_switch()` - Re-enable federation
- `enable_maintenance_mode(message, end_time)` - Temporary disable with message
- `check_inbound_permission()` / `check_outbound_permission()` - Trust-gated access

**Federation Config Model** (implemented in `modules/models.py`):
```python
class FederationConfig(Base):
    federation_enabled = Column(Boolean, default=True)  # Kill switch
    kill_switch_reason = Column(Text)
    kill_switch_at = Column(DateTime)
    maintenance_mode = Column(Boolean, default=False)
    maintenance_message = Column(Text)
    inbound_settings = Column(JSONB)  # Per-operation controls
    outbound_settings = Column(JSONB)
    trust_settings = Column(JSONB)  # Demotion, auto-block thresholds
```

**Abuse Reporting** (implemented in `modules/models.py`):
```python
class FederationAbuseReport(Base):
    peer_id = Column(Integer, ForeignKey("federated_peers.id"))
    category = Column(String(50))  # spam, harassment, malicious, etc.
    severity = Column(String(20))  # low, medium, high, critical
    status = Column(String(20))  # open, investigating, resolved, dismissed
    resolution = Column(String(50))
    action_taken = Column(String(50))  # warned, demoted, blocked, none
```

**Admin MCP Tools** (added to `modules/mcp_servers/admin/server.py`):
| Tool | Description |
|------|-------------|
| `get_federation_status` | View current federation state |
| `activate_federation_kill_switch` | Emergency disable |
| `deactivate_federation_kill_switch` | Re-enable |
| `enable_federation_maintenance` | Temporary disable |
| `disable_federation_maintenance` | End maintenance |
| `set_peer_trust_level` | Manual trust adjustment |
| `block_peer` / `unblock_peer` | Peer blocking |
| `report_peer_abuse` | File abuse report |
| `resolve_abuse_report` | Resolve report |
| `list_abuse_reports` | View reports |
| `list_federation_peers` | View peer directory |

**Seeding Configuration** (`imports/system/federation_settings.yaml`):
```yaml
federation:
  master:
    enabled: true
    kill_switch_active: false
  trust:
    failure_demotion_threshold: 5
    auto_block_abuse_threshold: 3
    reputation_decay_rate: 0.02
```

**Scheduled Tasks** (added to `modules/tasks/federation_tasks.py`):
- `apply_reputation_decay` - Daily reputation decay toward baseline
- `refresh_peer_caches` - 6-hourly cache refresh
- `execute_gossip_protocol` - 6-hourly peer discovery

---

## Part 5: Protocol Considerations

### Wire Format Compatibility

Keep ADP portable:
- Use JSON exclusively
- Avoid platform-specific fields in core models
- Version all protocol changes
- Support graceful degradation

### Security

- All cross-instance communication over HTTPS
- Instance Card signatures verified on every trust-sensitive operation
- Rate limiting on all public endpoints
- Audit logging for federated operations
- Optional IP allowlisting for known peers

### Privacy

- Respect ecosystem `adp_public_discovery` flags
- Never expose private agents in federation
- Allow instances to opt-out of federation entirely
- Support data minimization in responses

### Resilience

- Graceful degradation when peers are unavailable
- Cache peer data locally
- Circuit breakers for failing peers
- Timeout handling on all remote calls

---

## Appendix: Reference Implementations

### A2A Protocol (Google/Linux Foundation) ⭐ PRIMARY
- **Status**: Implementing as external gateway
- **Spec**: https://a2a-protocol.org/latest/specification/
- **GitHub**: https://github.com/a2aproject/A2A
- Agent-to-agent communication standard
- Task-based interaction model
- Agent Cards for capability discovery
- 150+ supporting organizations
- Relevant patterns: Agent Cards, Task lifecycle, Message parts, Skills

**Key A2A Concepts**:
| Concept | Description | LaborForge Mapping |
|---------|-------------|-------------------|
| Agent Card | JSON manifest at `/.well-known/agent.json` | Generated from ADP |
| Task | Work unit with lifecycle | Maps to Conversation |
| Message | Communication with parts (text/file/data) | Maps to Message |
| Skill | Agent capability | Maps to Agent capabilities |

### MCP (Model Context Protocol) ⭐ INTEGRATED
- **Status**: Already integrated
- Anthropic's tool/resource protocol
- Agent ↔ Tool communication
- A2A explicitly says it complements MCP
- Relevant patterns: capability negotiation, tool invocation

### ActivityPub (Mastodon)
- Federated social protocol
- Actor model similar to our agents
- WebFinger for discovery
- Relevant patterns: inbox/outbox, signatures, addressing

### Matrix Protocol
- Federated messaging
- Room-based (like our ecosystems)
- Event-based synchronization
- Relevant patterns: federation, identity, room aliases

### AT Protocol (Bluesky)
- Decentralized social
- DIDs for identity
- Lexicon for schema
- Relevant patterns: portable identity, schema versioning

---

## Summary

LaborForge implements a **hybrid protocol architecture** for maximum interoperability:

### Protocol Stack

| Layer | Protocol | Purpose | Status |
|-------|----------|---------|--------|
| External Gateway | **A2A** | Industry-standard agent interop | ✅ Phase 3.5-4 Complete |
| Content Access | **A2A Skills** | Content, RAG, conversations for external agents | ✅ Phase 6 Complete |
| Trust | **Federation** | Peer management, reputation, permissions, kill switch | ✅ Phase 2-3, 5, 7 Complete |
| Discovery | **ADP** | Internal agent discovery, generates A2A cards | ✅ Exists |
| Tools | **MCP** | Agent ↔ tool communication | ✅ Integrated |

### Why This Architecture?

1. **A2A** is the industry standard (150+ orgs, Linux Foundation) - we'd be isolated without it
2. **Federation** provides trust management that A2A explicitly punts on
3. **ADP** is optimized for internal use and serves as source of truth for A2A cards
4. **MCP** is complementary (A2A spec says so) - no overlap

### Implementation Path

1. **Phase 1-2** ✅: Foundation polish, peer management
2. **Phase 3** ✅: Cross-instance invoke between LaborForge instances
3. **Phase 3.5** ✅: A2A Agent Card discovery (/.well-known/agent.json)
4. **Phase 4** ✅: A2A task execution (SendMessage, GetTask, CancelTask, ListTasks, SSE streaming)
5. **Phase 5** ✅: Federated discovery across peers (search, caching, gossip, seed registration)
6. **Phase 6** ✅: Content access for external agents (content, conversations, RAG, attribution)
7. **Phase 7** ✅: Trust & reputation with kill switch, abuse reporting, admin controls

### End State

```
External Agent (ChatGPT, Claude, etc.)
         │
         │ A2A Protocol
         ▼
┌─────────────────────────┐
│   LaborForge Instance   │
│                         │
│  ┌───────────────────┐  │
│  │   A2A Gateway     │  │  ← External interface
│  └─────────┬─────────┘  │
│            │            │
│  ┌─────────▼─────────┐  │
│  │   Federation      │  │  ← Trust decisions
│  └─────────┬─────────┘  │
│            │            │
│  ┌─────────▼─────────┐  │
│  │   ADP + Agents    │  │  ← Internal routing
│  └─────────┬─────────┘  │
│            │            │
│  ┌─────────▼─────────┐  │
│  │   MCP Tools       │  │  ← Tool execution
│  └───────────────────┘  │
└─────────────────────────┘
```

This creates a federated network where:
- LaborForge instances discover and trust each other via Federation
- External agents interact via industry-standard A2A
- Internal agents use optimized ADP for discovery
- Tools are accessed via MCP
- Trust and reputation are managed centrally
- Content access is controlled per-instance with audit trails
