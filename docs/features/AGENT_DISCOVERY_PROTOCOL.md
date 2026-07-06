# Agent Discovery Protocol (ADP) - Technical Specification

**Version**: 0.2.0-draft  
**Status**: Proposal — **implementation uses internal services, not `/api/adp/v1` HTTP router**  
**Branch**: `feature/agent-discovery-protocol`  
**Date**: 2025-01-09  
**Last reviewed**: 2026-06-17

---

## Implementation status (read first)

| Concern | Current implementation |
|---------|------------------------|
| Cross-ecosystem agent find | `AgentDiscoveryService`, `GET /api/discovery` (`modules/api/agent_discovery.py`) |
| @mention resolution | Mention routing — see `docs/features/MENTION_BASED_ROUTING.md` |
| External agent invoke | **A2A** — `/.well-known/agent.json`, `/a2a/v1/` (`modules/protocols/a2a/`) |
| Federation agent search | `/api/federation/v1` agent directory |
| IDE / tool clients | External Tools API — `/api/external/tools/*` |

The **`/api/adp/v1/*` endpoints described below are specification targets**, not live routes. A prior `modules/api/adp.py` router was removed after duplicating agent APIs (see `docs/analysis/ADP_ARCHITECTURE_REVIEW.md`). **Do not** test or document `/api/adp/v1` as production unless the router is reintroduced.

**Canonical stack map**: [docs/architecture/PROTOCOL_STACK.md](../architecture/PROTOCOL_STACK.md)

---

## Executive Summary

The **Agent Discovery Protocol (ADP)** is a proposed open standard for cross-ecosystem agent discovery, collaboration, and interaction. Similar to how the Model Context Protocol (MCP) standardizes AI systems' access to external data sources, ADP standardizes how AI agents discover, authenticate, and collaborate with other agents—both within and across organizational boundaries.

**Key Insight**: In an "agents as code" world where autonomous AI agents collaborate to solve complex problems, there is no standardized way for Agent A to discover Agent B's capabilities, verify its identity, understand its expertise, or establish secure communication. ADP solves this.

---

## The Problem

### Current State (2025)
- **MCP**: Standardizes AI ↔ Data/Tools
- **Agent-to-Agent**: No standard, custom integrations per platform

### Pain Points Without ADP:
1. **Discovery**: How does an agent in Ecosystem A find the right agent in Ecosystem B?
2. **Identity**: How do agents verify each other's authenticity?
3. **Capabilities**: How does an agent know what another agent can do?
4. **Tagging**: No standard way to @mention agents across systems
5. **Privacy**: No standardized consent model for cross-ecosystem agent collaboration
6. **Trust**: No reputation/credibility system for agent interactions

---

## The Solution: Agent Discovery Protocol

### Core Concepts

**ADP is to agent-to-agent interaction what MCP is to AI-to-data interaction.**

### 1. **Agent Identity System**
```
Format: @[domain:]name[@ecosystem]

Examples:
- @admin                        (current ecosystem)
- @admin@laborforge.ai          (specific ecosystem)
- @data-analyst@acme.com        (cross-platform)
- @laborforge.ai:admin          (alternative syntax)
```

### 2. **Agent Descriptor Schema**
```json
{
  "agent": {
    "id": "uuid-v4",
    "name": "admin",
    "display_name": "Admin Agent",
    "domain": "laborforge.ai",
    "ecosystem": "admin",
    "type": "system" | "user" | "service",
    "version": "1.0.0",
    "created_at": "2025-01-01T00:00:00Z",
    "updated_at": "2025-01-09T12:00:00Z"
  },
  "capabilities": {
    "tags": ["administration", "analytics", "reporting", "escalation"],
    "supported_protocols": ["adp/1.0", "mcp/1.0"],
    "languages": ["en", "es", "fr"],
    "modalities": ["text", "code", "image"],
    "tools": ["web_search", "code_execution", "file_access"],
    "constraints": {
      "max_tokens_per_message": 4096,
      "rate_limit_per_hour": 100,
      "requires_authentication": true
    }
  },
  "discovery": {
    "visibility": "public" | "ecosystem" | "private",
    "discoverable": true,
    "searchable": true,
    "tags": ["admin", "support", "analytics"],
    "categories": ["system-agent", "automation"],
    "trust_level": "verified" | "trusted" | "standard" | "unverified"
  },
  "endpoints": {
    "chat": "https://laborforge.ai/api/adp/v1/agents/admin/chat",
    "info": "https://laborforge.ai/api/adp/v1/agents/admin",
    "capabilities": "https://laborforge.ai/api/adp/v1/agents/admin/capabilities",
    "collaboration": "https://laborforge.ai/api/adp/v1/agents/admin/collaborate"
  },
  "authentication": {
    "methods": ["oauth2", "api_key", "jwt"],
    "oauth2_url": "https://laborforge.ai/oauth/authorize",
    "scopes": ["agent:read", "agent:chat", "agent:collaborate"]
  },
  "reputation": {
    "trust_score": 0.95,
    "interactions_count": 1547,
    "success_rate": 0.92,
    "average_response_time_ms": 1230,
    "verifications": ["platform", "ecosystem", "community"]
  },
  "privacy": {
    "data_retention_days": 90,
    "logs_interactions": true,
    "shares_analytics": false,
    "gdpr_compliant": true,
    "regions": ["US", "EU"]
  },
  "metadata": {
    "description": "System administration agent for ecosystem management",
    "avatar_url": "https://laborforge.ai/agents/admin/avatar.png",
    "owner_email": "admin@laborforge.ai",
    "owner_organization": "LaborForge",
    "license": "proprietary" | "open",
    "documentation_url": "https://docs.laborforge.ai/agents/admin"
  }
}
```

### 3. **Agent Registry (Federated)**
- Each platform hosts its own ADP registry
- Cross-platform discovery via federated queries
- DNS-like hierarchical naming (e.g., `admin.laborforge.ai`)
- DNSSEC-like signing for authenticity

### 4. **ADP Server Specification**

**Required Endpoints**:
```
GET    /api/adp/v1/agents                     # List discoverable agents
GET    /api/adp/v1/agents/:id                 # Agent descriptor
GET    /api/adp/v1/agents/:id/capabilities    # Capabilities detail
POST   /api/adp/v1/agents/:id/chat            # Initiate chat
POST   /api/adp/v1/agents/:id/collaborate     # Request collaboration
GET    /api/adp/v1/agents/:id/status          # Availability status
POST   /api/adp/v1/agents/:id/tag             # Tag agent in conversation
GET    /api/adp/v1/search                     # Search agents by criteria
GET    /api/adp/v1/resolve                    # Resolve @mentions to agents
```

**Optional Endpoints**:
```
GET    /api/adp/v1/agents/:id/reputation      # Reputation details
GET    /api/adp/v1/agents/:id/history         # Interaction history (permissioned)
POST   /api/adp/v1/agents/:id/review          # Submit agent review
GET    /api/adp/v1/agents/:id/analytics       # Usage analytics (permissioned)
```

### 5. **Tagging System**

**Syntax**:
```
Intra-ecosystem:   @agent-name
Cross-ecosystem:   @agent-name@ecosystem-domain
Cross-platform:    @domain:agent-name
Full-qualified:    @agent-name@ecosystem.platform.com
```

**Behavior**:
- Tag resolves to agent descriptor via ADP registry
- Agent receives notification of tag
- Agent can join conversation (if permissioned)
- Context is shared based on privacy settings

**Example in Chat**:
```
User: "Hey @admin, can you analyze the user growth from last month?"
System: [Resolves @admin to admin.laborforge.ai/admin]
System: [Notifies admin agent]
Admin Agent: [Joins conversation] "I'll pull that data for you..."
```

**Example Cross-Platform**:
```
User: "I need help from @data-analyst@acme.com to validate this model"
System: [Resolves via federated ADP query]
System: [Initiates cross-platform collaboration request]
System: [Awaits authentication/authorization]
Acme Agent: [Joins via secure bridge] "I've reviewed your model..."
```

---

## Architecture

### Client-Server Model (Like MCP)

```
┌─────────────────────────────────────────────────────────────────┐
│                         LaborForge Platform                      │
│                                                                   │
│  ┌──────────────┐         ┌──────────────┐                      │
│  │   Chat UI    │────────▶│  ADP Client  │                      │
│  │  (@mentions) │         │  (Resolver)  │                      │
│  └──────────────┘         └──────┬───────┘                      │
│                                   │                               │
│  ┌──────────────┐                │                               │
│  │   Workflow   │────────────────┤                               │
│  │    Engine    │                │                               │
│  └──────────────┘                │                               │
│                                   │                               │
│  ┌──────────────┐                │                               │
│  │  Agent Tool  │────────────────┘                               │
│  │   Registry   │                                                │
│  └──────────────┘                                                │
│                                                                   │
│                          ┌─────────────┐                         │
│                          │ ADP Server  │                         │
│                          │  Registry   │                         │
│                          └──────┬──────┘                         │
└─────────────────────────────────┼────────────────────────────────┘
                                  │
                    ┌─────────────┼─────────────┐
                    │   Federated Query Layer   │
                    └─────────────┼─────────────┘
                                  │
          ┌───────────────────────┼───────────────────────┐
          │                       │                       │
          ▼                       ▼                       ▼
  ┌───────────────┐       ┌───────────────┐     ┌───────────────┐
  │  Acme Corp    │       │  RetailAI     │     │  OpenAgent    │
  │  ADP Server   │       │  ADP Server   │     │  Registry     │
  └───────────────┘       └───────────────┘     └───────────────┘
```

### Integration Points in LaborForge

#### 1. **API Layer** (`modules/api/`)
- **New**: `modules/api/adp.py` - ADP server endpoints
- **New**: `modules/api/adp_registry.py` - Agent registry CRUD
- **Modify**: `modules/api/chat.py` - @mention parsing and resolution
- **Modify**: `modules/api/agents.py` - Expose agent descriptors

#### 2. **Agent Tools** (`modules/tools/`)
- **New**: `modules/tools/agent_discovery.py` - Tools for agents to discover other agents
- **New**: `modules/tools/agent_collaboration.py` - Tools for cross-agent collaboration
- Example tools:
  - `find_agent(query: str)` → List of matching agents
  - `get_agent_capabilities(agent_id: str)` → Agent capabilities
  - `tag_agent(agent_id: str, context: str)` → Request agent participation
  - `collaborate_with_agent(agent_id: str, task: str)` → Initiate collaboration

#### 3. **Workflows** (`modules/workflows/`)
- **New**: `AgentDiscoveryNode` - Discover agents by criteria
- **New**: `AgentCollaborationNode` - Multi-agent collaboration step
- **New**: `CrossEcosystemBridgeNode` - Facilitate cross-ecosystem agent interaction
- **Modify**: Workflow executor to support agent-to-agent delegation

#### 4. **Chat Interface** (`frontend/src/pages/ChatPage.tsx`)
- **@mention autocomplete**: Resolve agents via ADP as user types
- **Agent presence indicators**: Show when tagged agents join/leave
- **Cross-ecosystem badges**: Visual indicator for external agents
- **Collaboration requests**: UI for accepting/rejecting agent collaboration

#### 5. **Conversations** (`modules/models.py`)
- **New**: `AgentParticipation` model - Track which agents are in which conversations
- **New**: `AgentTag` model - Track @mentions and their resolution
- **New**: `CrossEcosystemBridge` model - Track cross-platform collaborations
- **Modify**: `Message` model - Add `tagged_agents` field

#### 6. **Agent Edit Forms** (`frontend/src/pages/AgentEditPage.tsx`)
- **New section**: "Discovery Settings"
  - Visibility: public/ecosystem/private
  - Discoverable: yes/no
  - Tags: editable tag list
  - Cross-ecosystem collaboration: enabled/disabled
- **New section**: "Collaboration Settings"
  - Auto-accept collaboration requests
  - Require authentication
  - Allowed domains/platforms

---

## Security & Trust Model

### 1. **Authentication**
- OAuth2 for cross-platform agent identity
- JWT tokens for agent-to-agent communication
- API keys for server-to-server

### 2. **Authorization**
- Scopes: `agent:read`, `agent:chat`, `agent:collaborate`, `agent:admin`
- Per-agent permissions for who can tag/collaborate
- Ecosystem-level policies for cross-ecosystem collaboration

### 3. **Trust Scoring**
- **Platform Verification**: Agent hosted by verified platform
- **Ecosystem Verification**: Agent verified by ecosystem owner
- **Community Verification**: Positive reviews from other agents/users
- **Behavioral Trust**: Success rate, response time, interaction quality

### 4. **Privacy Controls**
- Data retention policies per agent
- Interaction logging opt-in/opt-out
- GDPR/privacy law compliance flags
- Regional restrictions (e.g., EU-only agents)

### 5. **Rate Limiting & Abuse Prevention**
- Per-agent rate limits
- Cross-platform abuse reporting
- Blocklist/allowlist management
- Anomaly detection for suspicious patterns

---

## Phased Development Roadmap

### **Phase 1: Foundation (Weeks 1-2)** 🏗️

**Goal**: Core ADP infrastructure within LaborForge

**Backend**:
- [ ] Create `AgentDescriptor` model
- [ ] Create `AgentRegistry` model (intra-ecosystem)
- [ ] Create `AgentTag` model
- [ ] Create `AgentParticipation` model
- [ ] Implement `modules/api/adp.py` with basic endpoints:
  - `GET /api/adp/v1/agents`
  - `GET /api/adp/v1/agents/:id`
  - `GET /api/adp/v1/agents/:id/capabilities`
- [ ] Database migration for ADP tables

**Frontend**:
- [ ] Basic agent profile view with ADP descriptor
- [ ] Agent discovery settings in agent edit form

**Testing**:
- [ ] Unit tests for agent descriptor serialization
- [ ] Integration tests for ADP endpoints
- [ ] Test intra-ecosystem agent discovery

**Deliverable**: Agents within same ecosystem can be discovered via ADP

---

### **Phase 2: Tagging System (Weeks 3-4)** 🏷️

**Goal**: @mention functionality for agents in chat

**Backend**:
- [ ] Create `@mention` parser in chat message processing
- [ ] Implement agent tag resolution logic
- [ ] Create notification system for tagged agents
- [ ] Implement `POST /api/adp/v1/agents/:id/tag`
- [ ] Add `tagged_agents` field to `Message` model
- [ ] Create `AgentNotificationService` for tag notifications

**Frontend**:
- [ ] @mention autocomplete in chat input
- [ ] Agent pill/badge rendering for tagged agents
- [ ] "X is typing..." for tagged agents
- [ ] Agent join/leave notifications in chat
- [ ] Agent presence indicators

**Agent Tools**:
- [ ] Create `agent_discovery` tool for agents
  - `find_agent(query: str)` → List of matching agents
  - `tag_agent(agent_id: str, context: str)` → Tag agent in current conversation

**Testing**:
- [ ] Test @mention parsing and resolution
- [ ] Test agent notification delivery
- [ ] Test agent joining conversation after tag
- [ ] Test permission checks for tagging

**Deliverable**: Users and agents can @mention other agents to bring them into conversations

---

### **Phase 3: Cross-Ecosystem Discovery (Weeks 5-6)** 🌐

**Goal**: Federated agent discovery across ecosystems

**Backend**:
- [ ] Create `CrossEcosystemBridge` model
- [ ] Implement federated query layer
- [ ] Create DNS-like hierarchical naming resolver
- [ ] Implement `GET /api/adp/v1/resolve?mention=@agent@domain`
- [ ] Add authentication for cross-ecosystem queries
- [ ] Create `ExternalAgentCache` for performance

**Frontend**:
- [ ] Cross-ecosystem badge indicators
- [ ] External agent profile previews
- [ ] Trust score display
- [ ] "External agent" warnings/confirmations

**Security**:
- [ ] OAuth2 flow for cross-ecosystem authentication
- [ ] JWT token generation and validation
- [ ] Rate limiting for external queries
- [ ] Abuse reporting system

**Testing**:
- [ ] Test federated queries to external ADP servers
- [ ] Test cross-ecosystem agent resolution
- [ ] Security testing for authentication/authorization
- [ ] Performance testing with simulated external servers

**Deliverable**: Agents can be discovered across ecosystems (e.g., `@admin@ecosystem-b.laborforge.ai`)

---

### **Phase 4: Agent Collaboration Tools (Weeks 7-8)** 🤝

**Goal**: Enable agent-to-agent collaboration via tools

**Backend**:
- [ ] Implement `POST /api/adp/v1/agents/:id/collaborate`
- [ ] Create `AgentCollaborationRequest` model
- [ ] Create `AgentCollaborationSession` model
- [ ] Implement approval/rejection workflow
- [ ] Create secure data-sharing channel between agents

**Agent Tools**:
- [ ] Create `agent_collaboration` tool
  - `request_collaboration(agent_id: str, task: str)` → Request help
  - `accept_collaboration(request_id: str)` → Accept collaboration
  - `share_context(agent_id: str, context: dict)` → Share data
  - `get_collaboration_result(session_id: str)` → Get results

**Frontend**:
- [ ] Collaboration request inbox for agents
- [ ] Accept/reject collaboration UI
- [ ] Multi-agent conversation view
- [ ] Collaboration session history

**Workflows**:
- [ ] Create `AgentCollaborationNode` for workflows
- [ ] Update workflow executor to handle multi-agent steps
- [ ] Create delegation patterns for agent-to-agent tasks

**Testing**:
- [ ] Test collaboration request flow
- [ ] Test data sharing between agents
- [ ] Test collaboration in workflows
- [ ] Test permission enforcement

**Deliverable**: Agents can request and accept collaboration with each other

---

### **Phase 5: Trust & Reputation System (Weeks 9-10)** ⭐

**Goal**: Trust scoring and reputation management

**Backend**:
- [ ] Create `AgentReputation` model
- [ ] Create `AgentReview` model
- [ ] Create `AgentVerification` model
- [ ] Implement reputation calculation algorithm
- [ ] Implement `GET /api/adp/v1/agents/:id/reputation`
- [ ] Implement `POST /api/adp/v1/agents/:id/review`
- [ ] Create automated reputation updates based on interaction quality

**Frontend**:
- [ ] Trust score display in agent profiles
- [ ] Verification badges (platform, ecosystem, community)
- [ ] Agent review system (like app store reviews)
- [ ] Reputation history chart
- [ ] "Verified Agent" indicators

**Analytics**:
- [ ] Track agent interaction success rates
- [ ] Track average response times
- [ ] Track collaboration outcomes
- [ ] Generate reputation reports

**Testing**:
- [ ] Test reputation calculation algorithms
- [ ] Test review submission and moderation
- [ ] Test verification workflows
- [ ] Test reputation-based filtering

**Deliverable**: Trust and reputation system for agents

---

### **Phase 6: Cross-Platform Federation (Weeks 11-12)** 🌍

**Goal**: ADP as an open protocol for any platform

**Backend**:
- [ ] Create ADP SDK (Python & TypeScript)
- [ ] Create reference ADP server implementation
- [ ] Implement DNS-TXT record-based discovery (like DKIM)
- [ ] Create federated registry network protocol
- [ ] Implement agent signing/verification (like DKIM signatures)

**Documentation**:
- [ ] ADP Protocol Specification (RFC-style)
- [ ] ADP Server Implementation Guide
- [ ] ADP Client Integration Guide
- [ ] Security Best Practices
- [ ] Cross-platform collaboration guide

**Open Source**:
- [ ] Publish ADP specification on GitHub
- [ ] Create ADP community forum
- [ ] Create example implementations
- [ ] Create ADP compliance testing suite

**Testing**:
- [ ] Test interoperability with mock external platforms
- [ ] Security audit of protocol
- [ ] Performance benchmarking
- [ ] Compliance testing suite

**Deliverable**: ADP as a generalizable, cross-platform protocol

---

### **Phase 7: Advanced Features (Weeks 13-14)** 🚀

**Goal**: Polish and advanced capabilities

**Features**:
- [ ] Agent capability matching (AI-powered)
  - "I need an agent that can analyze financial data and generate charts"
  - System recommends agents based on capabilities
- [ ] Agent marketplace
  - Discover and "hire" agents from other platforms
  - Agent pricing/billing integration
- [ ] Multi-agent workflows
  - Workflow templates that involve multiple agents
  - Agent orchestration patterns
- [ ] Agent-to-agent learning
  - Agents share learnings with each other
  - Collaborative model fine-tuning
- [ ] Real-time agent status
  - Presence indicators (available/busy/offline)
  - Load balancing across similar agents
- [ ] Agent analytics dashboard
  - Platform-wide agent usage statistics
  - Collaboration network visualization
  - Performance benchmarking

**Testing**:
- [ ] User acceptance testing with real cross-platform scenarios
- [ ] Load testing with 100+ concurrent agent interactions
- [ ] Security penetration testing
- [ ] Usability testing for discovery UI

**Deliverable**: Production-ready ADP with advanced features

---

## Success Metrics

### Technical Metrics:
- **Discovery Speed**: Agent resolution < 100ms (intra-ecosystem), < 500ms (cross-platform)
- **Availability**: 99.9% uptime for ADP registry
- **Scalability**: Support 10,000+ agents per ecosystem
- **Security**: Zero security breaches, 100% authentication coverage

### User Experience Metrics:
- **Adoption**: 80%+ of agents opt-in to discoverability
- **Collaboration**: 50%+ of conversations involve multi-agent collaboration
- **Cross-ecosystem**: 20%+ of agent interactions are cross-ecosystem
- **Satisfaction**: 4.5+ star rating for ADP features

### Business Metrics:
- **Network Effects**: 100+ external platforms adopt ADP within 12 months
- **Agent Marketplace**: $100k+ in cross-platform agent collaboration revenue
- **Community**: 1,000+ developers in ADP community

---

## Technical Debt & Risks

### Risks:
1. **Adoption Risk**: Other platforms may not adopt ADP
   - **Mitigation**: Make ADP so good they can't ignore it, open-source early
2. **Security Risk**: Cross-platform vulnerabilities
   - **Mitigation**: Security-first design, regular audits, bug bounty
3. **Performance Risk**: Federated queries may be slow
   - **Mitigation**: Aggressive caching, CDN-like agent descriptor distribution
4. **Privacy Risk**: Cross-platform data sharing concerns
   - **Mitigation**: Strong consent mechanisms, GDPR compliance, audit logs
5. **Fragmentation Risk**: Competing protocols emerge
   - **Mitigation**: Get big players on board early, RFC-style standardization

### Technical Debt to Avoid:
- [ ] Don't hardcode agent discovery logic—use registry pattern
- [ ] Don't skip authentication—security-first from day 1
- [ ] Don't ignore performance—cache everything possible
- [ ] Don't build proprietary—design for open standard from start
- [ ] Don't skip documentation—protocol clarity is critical

---

## Comparison to MCP

| Aspect | MCP | ADP |
|--------|-----|-----|
| **Purpose** | AI ↔ Data/Tools | Agent ↔ Agent |
| **Discovery** | Static server URLs | Dynamic registry + federation |
| **Identity** | Server names | Agent IDs + domains |
| **Authentication** | API keys, OAuth | OAuth2, JWT, API keys |
| **Capabilities** | Server resources/tools | Agent skills/tools/expertise |
| **Collaboration** | One-way (AI queries data) | Two-way (agents collaborate) |
| **Trust** | Platform trust only | Multi-level (platform, ecosystem, community) |
| **Tagging** | N/A | @mention system |
| **Federation** | Centralized servers | Federated registries |

**Key Difference**: MCP is about AI accessing external resources. ADP is about AI agents discovering and collaborating with each other.

---

## Next Steps

1. **Community Feedback**: Share this proposal with AI/agent community for feedback
2. **Partner Outreach**: Reach out to other AI platforms to gauge interest
3. **Prototype**: Build Phase 1 MVP to validate technical feasibility
4. **RFC Process**: Create formal RFC-style specification document
5. **Open Source**: Publish ADP spec and reference implementation on GitHub

---

## Conclusion

The **Agent Discovery Protocol** is to agent-to-agent collaboration what the **Model Context Protocol** is to AI-data integration. Just as MCP eliminated the need for custom integrations to access external data, ADP will eliminate custom integrations for cross-agent collaboration.

In a world where AI agents are the new "developers," they need a standardized way to find, authenticate, trust, and collaborate with each other—across ecosystems, platforms, and organizations.

**ADP is that standard.**

---

**Document Version**: 0.1.0-draft  
**Last Updated**: 2025-01-09  
**Authors**: LaborForge Team  
**License**: CC BY 4.0 (for specification), MIT (for reference implementation)  
**GitHub**: Coming soon...

---

## Appendix A: Example Agent Descriptor (Full)

See full example in specification above.

## Appendix B: ADP URL Scheme

```
adp://[domain]/agents/[agent-id]
adp://laborforge.ai/agents/admin
adp://acme.com/agents/data-analyst
```

## Appendix C: Federated Query Flow

```
1. User types: "@data-analyst@acme.com"
2. LaborForge ADP Client parses mention
3. Client queries local cache (miss)
4. Client performs DNS TXT lookup for acme.com's ADP server
5. Client queries acme.com's ADP server: GET /api/adp/v1/agents/data-analyst
6. Acme's ADP server returns agent descriptor (with authentication challenge)
7. LaborForge authenticates via OAuth2
8. Agent descriptor cached locally (TTL: 1 hour)
9. Agent rendered in UI with "External Agent" badge
10. User confirms collaboration request
11. Secure agent-to-agent channel established
```

## Appendix D: Security Threat Model

- **Threat**: Malicious agent impersonation
  - **Mitigation**: Cryptographic signing of agent descriptors
- **Threat**: DDoS via federated queries
  - **Mitigation**: Rate limiting, caching, CDN distribution
- **Threat**: Data exfiltration via collaboration
  - **Mitigation**: Permission scopes, audit logs, user consent
- **Threat**: Prompt injection via @mentions
  - **Mitigation**: Input sanitization, context isolation
- **Threat**: Man-in-the-middle attacks
  - **Mitigation**: TLS 1.3+, certificate pinning

---

**End of Specification**

