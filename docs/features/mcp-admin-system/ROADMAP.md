# MCP Admin System - Implementation Roadmap

## Vision

Create a **self-maintaining AI platform** where system agents use MCP (Model Context Protocol) servers to autonomously maintain infrastructure, update knowledge, and ensure data quality.

## Current State (v0.4.10)

- **✅ Manual capability detection** via provider APIs
- **✅ Heuristic-based capability inference** (pattern matching)
- **❌ No curated capability data**
- **❌ No automated capability research**
- **❌ No MCP servers**
- **❌ No system agents**

## Target State

- **✅ Hybrid capability detection** (curated + dynamic + agent-researched)
- **✅ MCP Admin Server** for infrastructure management
- **✅ System Admin Agent** with research capabilities
- **✅ Scheduled tasks** for automated updates
- **✅ Audit logging** for all capability changes
- **✅ Multi-MCP ecosystem** (admin, docs, users, tools)

---

## Phase 1: Foundation (Week 1)

**Goal**: Establish curated capability data system with fallback hierarchy

### Tasks

- [x] Create `modules/providers/capability_data/` module
- [x] Implement `CapabilityDataManager` class
- [x] Seed `canonical_capabilities.yaml` with Gemini/Gemma data
- [x] Create `provider_overrides.yaml` for pattern matching
- [ ] Integrate into `modules/api/conversations.py` routing
- [ ] Integrate into provider `list_models()` methods
- [ ] Add tests for capability manager
- [ ] Document usage in provider documentation

### Deliverables

- Working capability data system
- Gemini/Gemma function calling issue resolved
- Foundation for agent-driven updates

### Success Criteria

- No more "function calling not enabled for gemma-*" errors
- All Gemini models correctly identified
- Fallback hierarchy working as designed

---

## Phase 2: MCP Admin Server (Week 2-3)

**Goal**: Create MCP server that exposes admin tools to agents

### Tasks

- [ ] **MCP Server Scaffolding**
  - [ ] Create `modules/mcp_servers/admin/` directory
  - [ ] Implement MCP protocol server base class
  - [ ] Add tool registration system
  - [ ] Add resource endpoint system

- [ ] **Core Tools**
  - [ ] `update_model_capabilities`: Update capability data
  - [ ] `validate_provider_config`: Check provider health
  - [ ] `sync_models_from_api`: Fetch latest models
  - [ ] `audit_capability_changes`: Review update history

- [ ] **Resource Endpoints**
  - [ ] `canonical_capabilities://provider/model`
  - [ ] `provider_configs://provider`
  - [ ] `audit_logs://admin/capabilities`

- [ ] **Security & Auth**
  - [ ] Agent-only authorization
  - [ ] Rate limiting
  - [ ] Audit logging
  - [ ] Manual approval workflow (optional)

### Deliverables

- Fully functional MCP Admin Server
- Tool documentation
- Security implementation
- Integration tests

### Success Criteria

- MCP server responds to tool calls
- Tools successfully update YAML files
- All operations are audited
- Authorization prevents unauthorized access

---

## Phase 3: Admin Agent Configuration (Week 3-4)

**Goal**: Create and configure system admin agent with MCP + search tools

### Tasks

- [ ] **Agent Creation**
  - [ ] Create system admin agent in database
  - [ ] Configure with GPT-4o (or most reliable model)
  - [ ] Enable Tavily search tool
  - [ ] Enable MCP admin server tools

- [ ] **Prompt Engineering**
  - [ ] Design system prompt for capability research
  - [ ] Add examples of good capability updates
  - [ ] Add citation requirements
  - [ ] Add conservative bias (when unsure, assume false)

- [ ] **Testing**
  - [ ] Manual test: "Research gemini-1.5-flash capabilities"
  - [ ] Manual test: "Validate OpenRouter configuration"
  - [ ] Manual test: "Sync Anthropic models"
  - [ ] Refine prompts based on results

### Deliverables

- Configured admin agent
- Refined system prompt
- Test results and documentation

### Success Criteria

- Agent successfully researches model capabilities
- Agent cites official documentation
- Agent uses MCP tools correctly
- Updates include verification URLs

---

## Phase 4: Scheduled Tasks (Week 4-5)

**Goal**: Automate capability research through scheduled agent tasks

### Tasks

- [ ] **Task Infrastructure**
  - [ ] Create `modules/tasks/capability_research.py`
  - [ ] Create `modules/tasks/provider_health_check.py`
  - [ ] Add task scheduling system (if not exists)
  - [ ] Add task monitoring dashboard

- [ ] **Capability Research Task**
  - [ ] Weekly schedule
  - [ ] Iterate through all providers
  - [ ] Research latest model lists
  - [ ] Research capability changes
  - [ ] Generate summary report

- [ ] **Health Check Task**
  - [ ] Daily schedule
  - [ ] Validate all provider configs
  - [ ] Check API connectivity
  - [ ] Report issues to admin

### Deliverables

- Automated capability updates
- Health monitoring system
- Task logs and reports

### Success Criteria

- Tasks run on schedule without intervention
- Capability data stays current (< 7 days old)
- Provider issues are detected proactively
- Admin receives actionable reports

---

## Phase 5: Multi-MCP Ecosystem (Week 6-8)

**Goal**: Expand MCP server architecture to other domains

### MCP Servers to Create

1. **Document Management MCP**
   - Tools: `add_document`, `search_documents`, `update_metadata`
   - Resources: `documents://collection/doc-id`

2. **User Management MCP**
   - Tools: `create_user`, `update_permissions`, `audit_access`
   - Resources: `users://user-id`, `permissions://role`

3. **Tool Registry MCP**
   - Tools: `register_tool`, `deprecate_tool`, `list_tools`
   - Resources: `tools://tool-name`

4. **Agent Configuration MCP**
   - Tools: `create_agent`, `update_agent`, `configure_mcp_servers`
   - Resources: `agents://agent-id`

### Agent MCP Server Configuration

Allow agents to specify which MCP servers they can access:

```yaml
agent:
  name: "Research Assistant"
  mcp_servers:
    - admin (read-only)
    - documents (full access)
    - tools (read-only)
```

### Deliverables

- 4+ MCP servers implemented
- Agent MCP configuration system
- MCP server registry/discovery
- Documentation for creating custom MCP servers

---

## Phase 6: Advanced Features (Week 9-12)

### A. Multi-Agent Collaboration

- Admin agent delegates to specialist agents
- Provider-specific agents (Gemini expert, OpenAI expert)
- Peer review system (2 agents must agree on updates)

### B. Continuous Learning

- Track update success/failure rates
- Improve prompts based on outcomes
- Build knowledge base of common patterns

### C. Community Contributions

- Users can suggest capability updates
- Agents verify and merge suggestions
- Voting system for disputed capabilities

### D. A/B Testing

- Test capability assumptions in production
- Compare agent routing decisions
- Optimize based on real-world performance

---

## Success Metrics

### Phase 1-2 Metrics
- **Accuracy**: 95%+ of capability data matches official docs
- **Coverage**: 80%+ of models have complete capability data
- **Error Reduction**: 0 "function calling not supported" errors

### Phase 3-4 Metrics
- **Automation**: 80%+ of updates made by agent vs manual
- **Freshness**: All provider data < 7 days old
- **Reliability**: 95%+ of agent updates are accurate

### Phase 5-6 Metrics
- **MCP Adoption**: 5+ MCP servers in production
- **Agent Efficiency**: 50%+ reduction in manual admin tasks
- **System Health**: 99%+ uptime for critical services

---

## Dependencies

### External
- MCP protocol implementation (existing or build)
- Tavily search API (already integrated)
- LangGraph for agent orchestration (already integrated)

### Internal
- Scheduled task system
- Agent tool calling framework
- Audit logging system
- YAML file management

---

## Risks & Mitigation

| Risk | Impact | Mitigation |
|------|--------|------------|
| Agent provides incorrect data | HIGH | Manual review workflow, audit logs, rollback capability |
| MCP server downtime | MEDIUM | Graceful degradation to static data, monitoring alerts |
| API rate limits during research | LOW | Caching, distributed research across days |
| Security breach via MCP tools | HIGH | Strong authorization, audit all operations, read-only mode |

---

## Open Questions

1. **Should we use an existing MCP server implementation or build our own?**
   - Pros of existing: Faster, standardized
   - Pros of custom: Full control, tight integration

2. **Should capability updates require manual approval?**
   - Pros: Safety, human oversight
   - Cons: Less autonomous, slower updates

3. **How do we handle conflicting information?**
   - Multiple sources disagree on capabilities
   - Agent suggests change but verification fails

4. **What's the rollback strategy for bad updates?**
   - Git-based versioning of YAML files?
   - Database snapshots?
   - Audit log replay?

---

## Next Steps (Immediate)

1. ✅ Complete Phase 1 foundation (this PR)
2. Review MCP protocol specifications
3. Design MCP server architecture
4. Create proof-of-concept MCP tool
5. Test agent calling MCP tool manually

---

**Last Updated**: 2025-09-30  
**Status**: Phase 1 In Progress  
**Owner**: System Architecture Team
