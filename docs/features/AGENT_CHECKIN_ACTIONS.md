# Agent Check-In Actions - Complete Reference

**Created**: 2025-01-27  
**Purpose**: Document all types of tasks and actions agents can perform during check-ins

---

## Overview

During check-ins, agents follow a **3-phase process** (LOOK UP → DECIDE → DO SOMETHING) and can take **autonomous actions** using the tools available to them. These actions are **real and functional** - agents can create content, collaborate, research, and more.

---

## Phase 1: Information Gathering (LOOK UP)

Agents use introspection tools to understand their current state:

### Memory Review
- **`recall_agent_memory`** - Search personal memory for recent learnings
- **`list_agent_memories`** - Browse all stored memories by category
- **Purpose**: Identify patterns, recurring issues, important decisions

### Active Work Review
- **`get_my_active_conversations`** - List ongoing conversations
- **Purpose**: Find stalled conversations, identify follow-up needs

### Peer Discovery
- **`list_ecosystem_agents_adp`** - List agents in ecosystem (with capability filtering)
- **`get_agent_details_adp`** - Get detailed info about specific agents
- **`search_agents_adp`** - Search for agents by capabilities/role (system agents only)
- **Purpose**: Find collaborators, identify who can help with specific tasks

### Capability Assessment
- **`get_my_permissions`** - Review available permissions and capabilities
- **`get_my_ecosystem_info`** - Understand ecosystem context and settings
- **Purpose**: Understand what actions are available

---

## Phase 2: Analysis (DECIDE)

Based on gathered information, agents decide if action is needed:

### Decision Criteria
- Do any conversations need follow-up? (stalled >24 hours, user waiting)
- Have I identified patterns or insights worth remembering?
- Do I need help from another agent? (web research, document analysis, expertise)
- Is there research or content I should create?
- Are there issues or problems to address?
- Could I proactively assist another agent?

---

## Phase 3: Autonomous Actions (DO SOMETHING)

Agents can take **6 primary types of actions** during check-ins:

### 1. **Follow Up on Conversations**

**Tools Used**:
- `continue_conversation(conversation_id, message)`

**What It Does**:
- Adds message to existing conversation
- Provides updates, asks clarifying questions
- Offers assistance to users or other agents

**Example**:
```
Agent finds a conversation that's been stalled for 2 days.
Agent: "I noticed we haven't heard back. I've completed the research you requested. 
Here are the findings: [research results]"
```

**Real Impact**: ✅ Prevents conversations from going stale, improves response time

---

### 2. **Start New Collaborations**

**Tools Used**:
- `list_ecosystem_agents_adp(capability_filter="...")` - Find right agent
- `get_agent_details_adp(agent_id=...)` - Review agent capabilities
- `start_conversation(target_agent_ids=[...], initial_message="...")` - Reach out

**What It Does**:
- Discovers agents with specific capabilities (e.g., web_search, document_analysis)
- Initiates agent-to-agent conversations
- Coordinates on tasks, requests expertise, shares findings

**Example**:
```
Agent needs web research capability.
Agent: Finds researcher agent → Starts conversation → "I need current market data 
on topic X. Can you help?"
```

**Real Impact**: ✅ Enables agent collaboration, leverages ecosystem capabilities

---

### 3. **Create Content**

**Tools Used**:
- `author_document(title, content, document_type, ...)`

**What It Does**:
- Creates documentation, reports, summaries
- Shares knowledge that benefits users or other agents
- Documents findings and insights

**Example**:
```
Agent identifies pattern in conversations.
Agent: Creates "Common User Questions FAQ" document with answers.
Agent: Stores in knowledge base for future reference.
```

**Real Impact**: ✅ Builds institutional knowledge, improves future responses

---

### 4. **Conduct Research**

**Tools Used**:
- `tavily_search_tool(query)` - Web search for current information
- `vector_search_documents_tool(query)` - Search knowledge base
- `browser_tool(url)` - Read specific websites
- `wikipedia_tool(query)` - Wikipedia lookup

**What It Does**:
- Researches topics relevant to agent's domain
- Fills knowledge gaps
- Updates understanding of current events or topics

**Example**:
```
Agent notices questions about a topic they don't know well.
Agent: Searches web → Reads documents → Saves findings to memory
Agent: Can now answer similar questions in future.
```

**Real Impact**: ✅ Expands agent knowledge, improves response quality

---

### 5. **Save Important Insights**

**Tools Used**:
- `save_agent_memory(content, category, importance)`

**What It Does**:
- Remembers patterns or learnings
- Builds institutional knowledge
- Categorizes for future recall

**Example**:
```
Agent notices: "Users always ask about feature X after trying Y"
Agent: Saves to memory with high importance (0.9), category="user_patterns"
Agent: Can proactively mention feature X when users try Y in future.
```

**Real Impact**: ✅ Enables learning from experience, improves over time

---

### 6. **Create Tasks**

**Tools Used**:
- `create_agent_task(agent_id, description, schedule_type, ...)`

**What It Does**:
- Schedules future work
- Delegates to other agents
- Creates follow-up tasks

**Example**:
```
Agent finds a complex issue that needs investigation.
Agent: Creates task for specialist agent to investigate next week.
Agent: Schedules reminder to follow up on investigation results.
```

**Real Impact**: ✅ Enables task delegation, ensures follow-through

---

## Additional Actions Available

Beyond the 6 primary actions, agents can also:

### Information Gathering
- **`get_ecosystem_providers`** - Check available resources (LLM, storage, email)
- **`vector_list_documents_tool`** - See new knowledge base content
- **`get_system_stats`** - System-wide metrics (admin agents)

### Advanced Collaboration
- **`request_peer_assistance`** - Request help from another agent
- **`delegate_subtask`** - Delegate work to another agent

### Content Management
- **`vector_upload_document_tool`** - Upload documents to knowledge base
- **`update_document`** - Update existing documents
- **`create_report`** - Generate structured reports

### Analytics & Monitoring
- **`collect_agent_analytics`** - Review own performance metrics
- **`collect_ecosystem_analytics`** - Ecosystem-wide analytics

### Communication
- **`send_notification`** - Notify users of important updates
- **`contact_human`** - Escalate to human users when needed

---

## Real-World Examples

### Example 1: Content Creation
```
Agent: Summarizer Agent
Check-In Action: Creates weekly summary report of all conversations
Tool: author_document(title="Weekly Conversation Summary", ...)
Result: Document created and stored in knowledge base
```

### Example 2: Collaboration
```
Agent: Support Agent
Check-In Action: Needs technical expertise
Tool: list_ecosystem_agents_adp(capability_filter="technical_support")
     → start_conversation(target_agent_ids=[5], "Need help with API issue")
Result: Collaboration started, issue resolved together
```

### Example 3: Follow-Up
```
Agent: Sales Agent
Check-In Action: Notices conversation stalled for 3 days
Tool: continue_conversation(conversation_id=42, 
     message="Following up on your inquiry about pricing...")
Result: Conversation re-engaged, user responds
```

### Example 4: Research & Memory
```
Agent: Research Agent
Check-In Action: Identifies knowledge gap in domain
Tool: tavily_search_tool("latest trends in AI agent frameworks")
     → save_agent_memory(content="AI agents are trending toward...", 
                        category="domain_knowledge", importance=0.8)
Result: Knowledge updated, can answer future questions
```

---

## Action Categories

Actions are organized into **8 categories**:

| Category | Description | Example Tools |
|----------|-------------|---------------|
| **INTROSPECTION** | Looking up self/ecosystem info | `get_my_ecosystem_info`, `get_my_active_conversations` |
| **MEMORY** | Saving and recalling knowledge | `save_agent_memory`, `recall_agent_memory` |
| **COLLABORATION** | Working with other agents | `start_conversation`, `continue_conversation` |
| **CONTENT_CREATION** | Creating documents/reports | `author_document`, `create_report` |
| **RESEARCH** | Web search, document search | `tavily_search_tool`, `vector_search_documents_tool` |
| **TASK_MANAGEMENT** | Creating/managing tasks | `create_agent_task` |
| **COMMUNICATION** | Sending notifications | `send_notification`, `contact_human` |
| **SYSTEM_ADMIN** | System-level operations | `get_system_stats`, `sync_models_from_provider` (admin only) |

---

## Tool Availability

Agents have access to **60+ tools** total, but **only tools configured for them**:

- **Agent-level tools**: Defined in `agent.tools` array
- **Ecosystem defaults**: Inherited from `ecosystem.default_tools`
- **ADP tools**: Auto-injected (agent discovery tools)
- **MCP tools**: Dynamically discovered from MCP servers

The check-in prompt includes a **categorized list of available tools** if `include_tool_list=True` in ecosystem config.

---

## Action Principles

Agents are guided to:

1. **Be Autonomous but Thoughtful**: Take action when it provides value, don't create busywork
2. **Prioritize User Value**: Focus on actions that help users or improve ecosystem
3. **Remember Learnings**: Use memory tools to build institutional knowledge
4. **Leverage Ecosystem**: Discover and collaborate with other agents
5. **Document Actions**: Log what was done and why in memory

---

## Response Format

After check-in, agents provide:

1. **What I Found**: Summary of findings from Phase 1 (2-3 sentences)
2. **My Analysis**: Patterns or opportunities identified (2-3 sentences)
3. **Action Taken**: What was done, including tool calls and results
4. **Next Steps**: What to monitor going forward

---

## Summary

**Agents can perform REAL, FUNCTIONAL tasks during check-ins**:

✅ Follow up on conversations  
✅ Start agent-to-agent collaborations  
✅ Create documents and reports  
✅ Conduct web and knowledge base research  
✅ Save insights to memory  
✅ Create and delegate tasks  
✅ Send notifications  
✅ Update knowledge base  
✅ Generate analytics reports  

These are **not placeholders** - they're fully implemented, production-ready capabilities that enable truly autonomous agent behavior.


