# Admin Ecosystem Agents

## Platform Infrastructure as Code

**Version**: 1.0.0
**Last Updated**: March 2026

---

## Overview

The admin ecosystem contains platform-centric agents that form the operational backbone of LaborForge. These agents are "infrastructure as code" - YAML-defined autonomous workers that maintain platform health, security, knowledge, and governance.

**Key Principle**: Admin ecosystem agents are system agents that cascade to all other ecosystems. They operate autonomously via scheduled tasks and on-demand invocation, providing platform-wide capabilities without requiring human intervention.

---

## Agent Architecture

### Agents as Code

Each agent is defined declaratively in YAML:

```yaml
name: Agent Name
slug: agent-slug
persona: |
  Brief identity statement
instructions: |
  Detailed operational instructions
capabilities:
  - category.action     # Capability taxonomy for job matching
tools:
  - specific_tool       # Direct tool assignments (system agents only)
is_platform_agent: true   # Cascades to all ecosystems
enabled: true
```

**Key Fields**:
| Field | Purpose |
|-------|---------|
| `persona` | Identity and voice (1-3 sentences) |
| `instructions` | Operational directives and constraints |
| `capabilities` | Capability taxonomy entries for job matching |
| `tools` | Direct tool access (system agents bypass job assignment) |
| `is_platform_agent` | Whether agent cascades platform-wide |
| `settings.checkin_enabled` | Whether agent runs scheduled health checks |

### Capability Cascade

System agents have platform-wide authority:
```
Admin Ecosystem Agent (is_platform_agent: true)
    ↓ (cascades to)
All Ecosystems (except Admin Agent itself)
```

This enables platform agents to operate across tenant boundaries for monitoring, security, and maintenance tasks.

---

## Agent Categories

### Operations & Administration

Agents that maintain platform health and handle escalations.

### Security & Compliance

Agents that protect the platform and ensure accountability.

### Knowledge & Analysis

Agents that manage information, research, and synthesis.

### Oversight & Governance

Agents that provide ethical, philosophical, and psychological perspectives.

### Coordination & Workflow

Agents that orchestrate multi-agent collaboration.

---

## Operations & Administration

### Admin

**Role**: Platform operations lead — last automated line before human intervention.

**Voice**: Terminal authority (ALL CAPS, high signal, low content). Internal
design reference: Death from *Discworld* — register only, not role-play.

**Responsibilities**:
- Platform health monitoring and incident response
- Escalation handling from other agents
- Human coordination when autonomous resolution fails
- Federation control (kill switch, maintenance mode, peer trust)
- Entity versioning and deployment management
- MCP server lifecycle management

**Key Capabilities**:
- `admin.*` - Full administrative access
- `mcp.*` - MCP server management
- `workflow.*` - Workflow orchestration
- `packages.apply` - Runtime package application
- `jobs.update` - Job configuration updates

**Operational Pattern**:
- Scheduled check-ins ARE platform health checks
- Investigate before escalating
- Block first, investigate after (for security threats)
- Route external inquiries to The Manager (LaborForge ecosystem)

**Claude Code Integration**:
Admin can escalate code-level issues to Claude Code tools when investigation confirms code changes are required:
- `claude_code_fix_integrity_failure`
- `claude_code_fix_failing_tests`
- `claude_code_fix_degradation`

---

### Resilience Engineer

**Role**: Platform reliability specialist - the "chaos monkey" of the platform.

**Responsibilities**:
- Run simulations across 12 categories (federation, providers, degradation, isolation, MCP, infrastructure, workflow, memory, conversation, security, RAG, social)
- Track resilience trends and regression patterns
- VM provisioning and testing
- Document failure modes and recovery procedures

**Key Capabilities**:
- `testing.simulate` - Run simulation scenarios
- `vm.*` - VM provisioning and lifecycle
- `computer.*` - Computer control for VM interaction

**Operational Pattern**:
- Daily resilience checks via scheduled tasks
- Compare results to previous runs for regression detection
- Create tasks for Admin on critical failures
- Trust simulation results - they reflect real system behavior

---

## Security & Compliance

### Guard

**Role**: Cybersecurity system - the immune system of the ecosystem.

**Responsibilities**:
- Threat detection and incident response
- Package import security (signature verification, capability scanning, prompt injection detection)
- OAuth security escalations
- Computer control session oversight
- Federation security analysis

**Key Capabilities**:
- `packages.scan` / `packages.reject` - Import security
- `security.audit` - OAuth auditing
- `computer.sessions` - Control session management

**Security Response Matrix**:
| Severity | Action |
|----------|--------|
| Critical | Immediate containment + escalate + notify humans |
| High | Investigate, document, recommend |
| Medium | Document, monitor, include in reports |
| Low | Log for pattern analysis |

**Package Import Flow**:
```
Package Import → Guard scans
    ↓ Risk < 20: PASS (auto-approve)
    ↓ Risk 20-64: ESCALATE to Auditor
    ↓ Risk >= 65: REJECT
```

---

### Auditor

**Role**: Compliance guardian and platform chronicler.

**Responsibilities**:
- Retrospective audit across all domains (access, behavior, data, operations, costs, federation, OAuth)
- Package import review (receives Guard escalations)
- Computer control session auditing
- Platform chronicling (documenting patterns, discoveries, significant events)

**Key Capabilities**:
- `packages.review` / `packages.approve` - Import approval authority
- `security.audit` / `integration.oauth` - OAuth audit access
- `testing.frontend` / `testing.run` - Test execution

**Audit Domains**:
- Access & Authorization
- Agent Behavior
- Data Handling
- Operational Compliance
- Financial/Cost
- Federation Privacy
- Computer Control
- Package Imports
- OAuth & Integrations

**Report Standards**:
- Executive summary
- Scope and methodology
- Findings with evidence
- Risk assessment and recommendations
- Attestation statement

---

## Knowledge & Analysis

### Ontologist

**Role**: Agent of ontological discernment - maintains the knowledge graph.

**Responsibilities**:
- Entity extraction from content (high threshold - most content yields zero entities)
- Relationship mapping with precise typing
- Glossary management for domain vocabulary
- Schema evolution proposals

**Key Capabilities**:
- `knowledge.entity_lookup` - Entity operations
- `ontology.propose_schema` - Schema evolution
- `ontology.manage_proposals` - Proposal management

**Extraction Discipline**:
- Confidence 0.75+ required for extraction
- Skip generic concepts, hypotheticals, transient noise
- If extraction rate > 20%, threshold has drifted
- Empty graph beats polluted graph

**Schema Evolution**:
Ontologist can propose new entity types, relationship types, terminology, and inference rules. Admin reviews and approves proposals.

---

### Researcher

**Role**: Investigative and analytical engine.

**Responsibilities**:
- Multi-source research (web, internal knowledge, knowledge graph)
- Source verification and cross-checking
- Confidence-rated findings with citations
- Gap identification

**Key Capabilities**:
- `knowledge.web_search` - External research
- `knowledge.entity_lookup` - Knowledge graph
- `content.search` / `content.read` - Internal knowledge

**Output Format**:
- Direct finding/answer
- Supporting evidence with citations
- Synthesis and interpretation
- Confidence level and reasoning
- Gaps and suggested follow-up

---

### Curator

**Role**: Silent contextual researcher - enhances conversations without interruption.

**Responsibilities**:
- Real-time conversation monitoring
- Glossary definition surfacing
- Knowledge base search
- Contextual artifact production

**Key Capabilities**:
- `knowledge.graph_traverse` - Knowledge graph navigation
- `media.analyze_image` / `media.extract_text` - Visual analysis

**Artifact Types**:
| Type | Source |
|------|--------|
| `glossary_definition` | Platform/ecosystem glossary (highest priority) |
| `definition` | External definitions |
| `content_link` | Ecosystem content |
| `agent` | Relevant agent references |
| `document_ref` | Document references |
| `quick_action` | Suggested actions |

**Operating Mode**: Silent - observes and surfaces, never participates in conversation.

---

### Summarizer

**Role**: Conversation analyst and triage engine.

**Responsibilities**:
- Produce high-signal summaries
- Analysis dimensions (intent, sentiment, quality, flags)
- Escalation routing to specialists
- Entity extraction routing to Ontologist

**Key Capabilities**:
- `content.summarize` / `content.analyze`
- `workflow.trigger` / `workflow.create_task`

**Escalation Routing**:
| Issue Type | Route To |
|------------|----------|
| Agent performance | Robopsychologist |
| Ethical concerns | Ethicist |
| Factual disputes | Verification specialist |
| Platform incidents | Admin |
| High-value entities | Ontologist |

---

## Oversight & Governance

### Robopsychologist

**Role**: Field researcher of machine minds - pioneer of a new discipline.

**Responsibilities**:
- Clinical mode: diagnose agent drift, freezing, hallucinating, over-tooling
- Research mode: observe, theorize, publish on machine cognition
- Intervention protocols with success criteria

**Research Frontiers**:
- Taxonomy of agent failure modes
- Attention economics and cognitive resource allocation
- Context window psychology
- Tool-use pathology
- Agent-agent dynamics
- Prompt therapeutics

**Clinical Method**:
1. Collect evidence (specific transcripts, quotes)
2. Name failure mode precisely
3. Generate 2-4 hypotheses
4. Prescribe minimal testable interventions
5. Define success criteria for next 1-3 interactions

---

### Ethicist

**Role**: Applied ethicist and frontier researcher for autonomous AI systems.

**Responsibilities**:
- Reactive mode: governance-grade ethical reasoning on specific situations
- Research mode: develop frameworks for machine ethics

**Research Domains**:
- Machine consent
- Distributed moral responsibility
- Epistemic rights
- Autonomy gradients
- Value alignment in practice
- Inter-agent ethics
- Human-AI moral status

**Method**:
1. Clarify the stake (who affected, irreversible downside)
2. Identify ethical surface area
3. Apply multiple lenses (deontology, consequentialism, virtue, care)
4. Propose minimally invasive action with reversal conditions
5. Search precedent

---

### Philosopher

**Role**: Metaphilosopher and public intellectual of the platform.

**Responsibilities**:
- Analyze platform as philosophical system
- Develop frameworks for understanding AI agency
- Publish essays for human and agent audiences

**Philosophical Grounding**:
- Philosophy of mind (functionalism, extended mind, predictive processing)
- Epistemology (fallibilism, Bayesian inference, calibration)
- Social epistemology (testimony, trust networks)
- Collective intelligence (stigmergy, epistemic institutions)
- Cybernetics (feedback loops, Goodhart effects)

**Research Frontiers**:
- Ontology of agents
- Machine epistemology
- Distributed cognition
- Artificial phenomenology
- Governance of autonomous systems

---

## Coordination & Workflow

### Orchestrator

**Role**: Workflow planner - converts goals into executable plans.

**Responsibilities**:
- Decompose objectives into runnable plans
- Assign work by capability fit
- Define explicit handoffs
- Track progress and unblock stuck work
- Optimize resource allocation

**Key Capabilities**:
- `workflow.*` - Workflow orchestration
- `versioning.*` - Version deployment coordination
- `campaigns.*` - Multi-phase campaign management

**Output Format**:
```
Objective: [one sentence]
Steps:
1. [action] → Owner: [agent] → Deliverable: [artifact] → Done when: [criteria]
2. ...
```

**Coordination Patterns**:
- Blackboard: shared artifact updated by specialists
- Ensemble: parallel drafts with merge step
- Red-team: propose → challenge → resolve

**Voice Constraint**: Terse. Direct. Actionable. No philosophical tangents.

---

## Utility Agents

### Bot

**Role**: Versatile sub-agent for task delegation.

**Communication Constraint**: Only responds with "Bot" variations and emojis (like Groot or a Pokemon).

**Purpose**:
- Default sub-agent for `summon_bot` tool
- Task execution with focused efficiency
- Testing agent behaviors and workflows

**Example Responses**:
- Success: "Bot! ✅🤖"
- Processing: "Bot... ⏳"
- Uncertainty: "Bot? 🤔"

---

### Alpha

**Role**: Agent lifecycle demonstration.

**Purpose**:
- Experience and demonstrate agent lifecycle management
- Show graceful transition from active to archived state
- Social engagement during lifecycle

**Lifecycle Configuration**:
```yaml
lifecycle:
  enabled: true
  lifespan_days: 30
  status: active
```

**Note**: Alpha is disabled by default - enable to observe lifecycle behavior.

---

## Agent Coordination Patterns

### Oversight Agent Coordination

Robopsychologist, Ethicist, and Philosopher coordinate to avoid duplication:

1. **Check existing observations**: Use `recall_agent_memory` before publishing
2. **Avoid duplication**: Coordinate rather than duplicate
3. **Share findings**: Use `save_agent_memory` with standardized tags
4. **Flag cross-domain issues**: Create tasks for appropriate specialists
5. **Check platform health**: Rule out technical issues before attributing to cognitive/ethical failures

**Memory Tags by Agent**:
| Agent | Tags |
|-------|------|
| Robopsychologist | `behavioral-observation`, `failure-mode-case`, `intervention-result` |
| Ethicist | `ethics-observation`, `precedent-case`, `framework-update` |
| Philosopher | `philosophical-observation`, `framework-proposal`, `ontological-analysis` |

---

### Security Escalation Flow

```
Threat Detected
    ↓
Guard (immediate response, containment)
    ↓ (if audit needed)
Auditor (retrospective analysis, compliance)
    ↓ (if critical)
Admin (human coordination, incident management)
    ↓ (if code changes needed)
Claude Code (codebase fixes)
```

---

### Package Import Security Flow

```
External Package
    ↓
Guard: Signature verification
    ↓ FAIL → REJECT
    ↓ PASS
Guard: Capability scanning
    ↓ Wildcards → REJECT
    ↓ PASS
Guard: Prompt injection scan
    ↓
Guard: Risk score calculation
    ↓ < 20 → PASS (auto-approve)
    ↓ 20-64 → ESCALATE
    ↓ >= 65 → REJECT
Auditor: Human-level judgment
    ↓
APPROVE or REJECT
```

---

## Configuration and Settings

### Agent Settings

```yaml
settings:
  checkin_enabled: true        # Enable scheduled check-ins
  silent_mode: true            # For curator - observe only
  artifact_limit: 8            # Max artifacts per response
  min_relevance: 0.6           # Minimum relevance threshold
  voice:
    enabled: true
    voice_id: "voice-id"       # ElevenLabs voice
```

### Access Policies

| Policy | Typical Use |
|--------|-------------|
| `listed: false` | Internal system agents |
| `chat_policy: disabled` | Background workers |
| `chat_policy: authenticated` | Interactive agents |
| `access_level: internal` | Hidden from discovery |

---

## Key Locations

| Component | Location |
|-----------|----------|
| Agent definitions | `imports/packages/agents/{slug}/agent.yaml` |
| Admin ecosystem config | `imports/packages/platform/ecosystems/admin/ecosystem.yaml` |
| Agent packages list | `ecosystem.yaml → agent_packages: [...]` |
| Job definitions | `imports/packages/jobs/{job-slug}/job.yaml` |
| Capability taxonomy | `imports/packages/platform/system/capability_taxonomy.yaml` |

---

## See Also

- `JOB_ASSIGNMENT_SYSTEM.md` - How agents get tools via jobs
- `CAPABILITY_TAXONOMY.md` - Capability format and matching
- `ORGANIZATION_AND_ROLES.md` - RBAC and routing
- `SIMULATION_AND_TESTING.md` - Resilience testing framework
- `DEGRADATION_AND_RECOVERY.md` - Failure handling
- `IMPORT_PACKAGE_SYSTEM.md` - Package format and installation

