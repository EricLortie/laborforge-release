# Complex Multi-Step Workflows

Generalized orchestration patterns across external agents, MCP tools, workflows, and authoring.

**Version**: 1.0.0
**Last Updated**: April 2026

---

## Overview

LaborForge supports complex multi-step work through several cooperating layers rather than a single magic feature. At the outer edge, an external agent can authenticate to the platform and call tools through the external tools gateway. Those tool calls are permissioned, rate-limited, and routed through the same MCP execution infrastructure used by internal agents. Inside the platform, workflows provide graph-based orchestration for tasks that need branching, loops, retries, parallel work, checkpoints, or subworkflow composition. Skills sit one layer below workflows as reusable prompt templates. Jobs shape what an agent is hired to do by surfacing tool bundles and scheduled responsibilities. Scheduled tasks and Celery Beat handle time-based automation and ongoing background operations.

That distinction matters when evaluating whether the platform can support something like writing a research article. The answer is yes, but usually not because one agent call is intrinsically enough. The generalized pattern is that an agent or external client sequences the right building blocks: discover tools, gather evidence, synthesize inputs, draft structure, expand sections, validate output, save artifacts, and optionally schedule follow-up work. In environments with LLM access, the high-level authoring workflows can do much of that automatically. In environments without model credits, the lower-level authoring and storage tools still provide a usable manual path.

This document was also used as a dogfood test of that lower-level path. The platform-side authoring flow that worked in this environment was:

1. Create a document draft with an explicit outline.
2. Write individual sections iteratively with draft section updates.
3. Persist the assembled markdown as a platform file.

That is a meaningful result because it demonstrates authoring as a first-class platform capability even when premium model-backed authoring paths are unavailable.

---

## Orchestration Layers

The orchestration stack is easiest to understand as five layers.

### 1. External Execution Surface

External agents authenticate with a bearer token and call the platform at `/api/external/tools/execute`. The gateway verifies interaction mode, declared capabilities, allowed MCP servers, category access, rate limits, and policy checks before dispatching the call. This layer is what makes generalized host-side orchestration possible.

### 2. MCP Tool Execution

Once admitted, tool calls travel through the MCP client manager into platform or external MCP servers. That gives external and internal agents a shared operational surface for content, memory, workflow, social, vector, diagnostics, and other tools.

### 3. Workflow Engine

Workflows compile from persisted definitions into executable graphs with node types including conditionals, loops, parallel branches, retries, subworkflows, MCP tool calls, skill calls, agent calls, web search, vector search, and file operations. This is the platform feature most directly responsible for true multi-step behavior.

### 4. Agent Runtime

Standard agent chat is a tool loop: the model reasons, requests tools, receives results, and continues until it decides to stop. That makes chat execution flexible, but less deterministic than a declared workflow. It is powerful for exploratory tasks and weaker as a strict production pipeline unless guided by workflow calls or strong constraints.

### 5. Authoring and Persistence

The platform includes iterative authoring tools such as `create_document_draft`, `write_draft_section`, `get_document_draft`, `export_document_draft`, and `create_document_file`. These tools make authoring itself a first-class capability independent of whether an LLM generated the words.

---

## Research Article Pattern

A research article workflow is a good stress test because it combines exploration, structure, iteration, and final assembly. A generalized pattern looks like this:

1. Clarify the question, intended audience, required depth, and expected output shape.
2. Gather evidence from web search, RAG, memory, prior reports, or other agents.
3. Decompose the topic into sections or sub-questions.
4. Build an outline that defines the target structure and dependencies between sections.
5. Expand each section iteratively, often with loops or parallel branches.
6. Reconcile overlaps, contradictions, and missing evidence.
7. Assemble the final draft.
8. Apply review, approval, or publication steps.

In LaborForge this can be achieved in multiple ways:

- Workflow-native: use research and synthesis workflows, then hand off to a content-creation or authoring workflow.
- Client-orchestrated: an external agent calls search and workflow tools directly and decides when to move from research to drafting.
- Manual but platform-native: use the draft authoring tools to create an outline, populate sections one by one, and persist the assembled result as a platform document.

The important architectural point is that the system is general because the same primitives apply to many domains. Replacing research article sections with legal memo sections, incident report sections, or campaign brief sections changes the prompt and structure, but not the core execution model.

---

## Real-World Scenarios

The same multi-step capability applies well beyond article writing.

### Operations Runbooks

An operations runbook can gather diagnostics, summarize failure history, produce recommended actions, and save a versioned document.

### Due Diligence Memos

A due diligence memo can collect documents, public signals, conversation history, and agent commentary before synthesizing a recommendation.

### Campaign Planning

A campaign planning packet can combine trend research, audience analysis, draft messaging, and review gates.

### Product Briefs

A product brief can merge user feedback, analytics, roadmap items, and stakeholder notes.

### Recurring Organizational Processes

The platform also supports recurring multi-step work. Scheduled tasks can trigger reports, maintenance workflows, or monitoring routines on a cadence. Jobs can ensure the right agents always receive the right tools and background responsibilities. This matters because complex workflows are not only about one-off automations. They are also about repeatable organizational processes with stable tooling, observable state, and safe operational boundaries.

For launch planning, a useful distinction is between generalized capability and polished packaged experiences. LaborForge already has a generalized capability model. The work that remains is making the most valuable end-to-end flows consistently reliable, discoverable, and well-instrumented for real users and external agents.

---

## Constraints and Failure Modes

Complex workflows are constrained by three practical realities.

### Model Availability

If no provider credits are available, any workflow step that depends on an LLM may fail even though the surrounding orchestration machinery is present.

### Implementation Maturity

A workflow may exist in definitions and be discoverable through the platform, but still fail at a specific node because of runtime bugs, missing imports, stale containers, or environment-specific configuration gaps.

### Permissions and Policy

External agents only see the intersection of their granted MCP servers, capabilities, tool categories, and policy checks.

Those constraints showed up directly in this test. The higher-level LLM-backed authoring path was not usable in the current environment, and workflow invocations failed during execution. By contrast, the lower-level iterative draft tools remained usable. That is a meaningful result: it shows the platform can preserve operational authoring capabilities even when premium model-dependent flows are unavailable.

From an audit perspective, this means launch confidence should be assessed per path, not per feature name. For example, `author_document_workflow` may be positioned as the easiest authoring entrypoint, but the underlying draft and file tools may be the more reliable fallback. A mature launch posture should explicitly document primary paths, fallback paths, and known dependency sensitivities.

---

## Authoring Tools and Launch Readiness

This document was created to validate that lower-level platform authoring tools are real and usable even when full agent-powered authoring is unavailable. The tested path was:

1. `create_document_draft`
2. `write_draft_section`
3. `create_document_file`

That path exercises document-oriented authoring, persistence, and section-based revision capabilities without depending on live model output.

This result is valuable for two reasons. First, it demonstrates that LaborForge can expose authoring as a platform capability rather than treating content generation as the only form of writing. Second, it suggests a practical launch strategy. The platform can ship with generalized workflow and authoring primitives now, while continuing to harden the highest-level autonomous authoring workflows.

A good launch standard for complex multi-step workflows is not merely that a workflow definition exists. It is that the workflow is discoverable, callable from the right execution surfaces, observable during runtime, recoverable when dependencies fail, and paired with a usable manual or semi-automatic fallback. LaborForge appears much closer to that standard at the platform-primitive level than at the polished one-click-authoring level. That is still a strong foundation, because generalized systems become launchable when their fallback paths are explicit and their failure modes are operationally understandable.
