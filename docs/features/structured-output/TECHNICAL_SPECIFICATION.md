# LaborForge Structured Output System - Technical Specification

**Version**: 0.10.2  
**Status**: Production Ready  
**Date**: 2025-10-15

---

## 1. SYSTEM OVERVIEW

### 1.1 Purpose
Transform agent responses from plain markdown text into structured, interactive UI components (tables, charts, code blocks) while maintaining backward compatibility with existing plain-text agents.

### 1.2 Architecture Pattern
```
┌─────────────────────────────────────────────────────────────────────────┐
│                         USER SENDS MESSAGE                               │
└─────────────────────────────────────────────────────────────────────────┘
                                    ↓
┌─────────────────────────────────────────────────────────────────────────┐
│                    PHASE 1: BACKEND - PROMPT BUILDING                    │
├─────────────────────────────────────────────────────────────────────────┤
│  1. Check: agent.settings['use_structured_output'] = True?              │
│     ├─ NO:  Use standard LLM → plain text response                      │
│     └─ YES: Continue to structured output flow ↓                        │
│                                                                          │
│  2. Build Enhanced System Prompt:                                       │
│     ┌─────────────────────────────────────────────────────────┐        │
│     │ Agent Base Instructions (persona)                        │        │
│     │ + Memory Context (what agent remembers)                 │        │
│     │ + Configuration Context (provider, model, ecosystem)    │        │
│     │ + Tool Categories (organized by category)               │        │
│     │ + Structured Output Instructions (15+ examples)         │        │
│     │ + JSON Schema Definition (AgentResponse)                │        │
│     └─────────────────────────────────────────────────────────┘        │
│                                                                          │
│  3. Wrap LLM with Pydantic Schema:                                      │
│     llm.with_structured_output(AgentResponse)                           │
│     ├─ Native mode (OpenAI, Anthropic): Uses function calling          │
│     └─ JSON mode (Ollama, others): Adds JSON instructions               │
│                                                                          │
│  4. Send to LangGraph ReAct Agent                                       │
└─────────────────────────────────────────────────────────────────────────┘
                                    ↓
┌─────────────────────────────────────────────────────────────────────────┐
│                    LLM GENERATES STRUCTURED RESPONSE                     │
├─────────────────────────────────────────────────────────────────────────┤
│  {                                                                       │
│    "message": "I found **5 tools** across 2 categories:",               │
│    "artifacts": [                                                        │
│      {                                                                   │
│        "artifact_id": "tools-table-1",                                   │
│        "display_type": "table",                                          │
│        "title": "Available Tools",                                       │
│        "data": {                                                         │
│          "headers": ["Tool", "Category", "Description"],                │
│          "rows": [                                                       │
│            ["get_weather", "External API", "Fetch weather"],            │
│            ["search_docs", "Search", "Search knowledge base"]           │
│          ],                                                              │
│          "sortable": true,                                               │
│          "filterable": true                                              │
│        }                                                                 │
│      }                                                                   │
│    ],                                                                    │
│    "tools_used": [],                                                     │
│    "confidence": 0.95                                                    │
│  }                                                                       │
└─────────────────────────────────────────────────────────────────────────┘
                                    ↓
┌─────────────────────────────────────────────────────────────────────────┐
│                  PHASE 2: BACKEND - DATABASE PERSISTENCE                 │
├─────────────────────────────────────────────────────────────────────────┤
│  1. LangGraph returns AIMessage with structured data                    │
│                                                                          │
│  2. MessageConverter.convert_to_db_message():                           │
│     ├─ Extract .message → Message.content                               │
│     ├─ Extract .artifacts → Message.artifacts (JSONB)                   │
│     ├─ Extract .tools_used → Message.tools_used (JSONB)                 │
│     ├─ Set Message.response_type = "AgentResponse"                      │
│     ├─ Store .suggested_actions → Message.suggested_actions (JSONB)     │
│     └─ Store .needs_followup → Message.needs_followup (Boolean)         │
│                                                                          │
│  3. Save to database:                                                    │
│     INSERT INTO messages (                                               │
│       content,              -- "I found **5 tools**..."                 │
│       response_type,        -- "AgentResponse"                          │
│       artifacts,            -- [{"artifact_id": "...", ...}]            │
│       display_hints,        -- null (reserved for future)               │
│       suggested_actions,    -- null (reserved for future)               │
│       needs_followup        -- false                                     │
│     ) VALUES (...)                                                       │
│                                                                          │
│  4. Return to API endpoint                                               │
└─────────────────────────────────────────────────────────────────────────┘
                                    ↓
┌─────────────────────────────────────────────────────────────────────────┐
│                   PHASE 3: FRONTEND - UI RENDERING                       │
├─────────────────────────────────────────────────────────────────────────┤
│  1. API returns message with artifacts:                                 │
│     {                                                                    │
│       sender: "agent",                                                   │
│       text: "I found **5 tools** across 2 categories:",                 │
│       artifacts: [ /* TableArtifact data */ ],                           │
│       response_type: "AgentResponse"                                     │
│     }                                                                    │
│                                                                          │
│  2. MessageRenderer checks:                                              │
│     if (!isUser && message.artifacts?.length > 0)                       │
│       render <ArtifactRenderer artifacts={message.artifacts} />         │
│                                                                          │
│  3. ArtifactRenderer routes by display_type:                            │
│     switch (artifact.display_type) {                                    │
│       case 'table':         → <TableArtifact />                         │
│       case 'chart':         → <ChartArtifact />                         │
│       case 'code':          → <CodeArtifact />                          │
│       case 'card_list':     → <CardListArtifact />                      │
│       case 'tool_output':   → <ToolOutputArtifact />                    │
│       case 'system_status': → <SystemStatusArtifact />                  │
│       default:              → <UnknownArtifact />                       │
│     }                                                                    │
│                                                                          │
│  4. TableArtifact renders:                                              │
│     - Paper container with title                                        │
│     - Filter search box (if filterable: true)                           │
│     - MUI Table with sortable headers                                   │
│     - Smart cell rendering (URLs, booleans, truncation)                 │
│     - Footer with row count                                             │
│                                                                          │
│  5. User interacts:                                                      │
│     - Click header → sort column                                        │
│     - Type in filter → filter rows                                      │
│     - Hover long text → see tooltip                                     │
└─────────────────────────────────────────────────────────────────────────┘
                                    ↓
                          USER SEES INTERACTIVE TABLE
```

---

## 2. DATA FLOW

### 2.1 Request Flow (Pseudocode)

```python
# ============================================================================
# ENTRY POINT: User sends chat message
# ============================================================================
def handle_chat_message(user_message: str, agent_id: int, conversation_id: int):
    """
    Main chat endpoint handler.
    
    Flow:
        1. Load agent from database
        2. Check if structured output enabled
        3. Build appropriate LLM
        4. Execute conversation turn
        5. Return response
    """
    # Load agent configuration
    agent = db.query(Agent).filter_by(id=agent_id).first()
    
    # Check structured output setting
    use_structured = agent.settings.get('use_structured_output', False)
    
    # Build conversation graph
    graph = ConversationGraphFactory.build_graph(agent, use_structured)
    
    # Execute turn
    result = graph.execute_turn(user_message, conversation_id)
    
    # Return to frontend
    return {
        "text": result.content,
        "artifacts": result.artifacts,
        "response_type": result.response_type
    }


# ============================================================================
# STEP 1: Build Enhanced System Prompt
# ============================================================================
def build_enhanced_system_prompt(agent: Agent) -> str:
    """
    Construct layered system prompt with structured output instructions.
    
    Layers:
        1. Agent base instructions (persona)
        2. Memory context (what agent remembers)
        3. Configuration context (provider, model, tools)
        4. Structured output instructions (schema + examples)
    """
    prompt_parts = []
    
    # Layer 1: Base instructions
    prompt_parts.append(agent.instructions)
    
    # Layer 2: Memory context
    if agent.memory_enabled:
        memories = fetch_relevant_memories(agent.id)
        prompt_parts.append(format_memory_context(memories))
    
    # Layer 3: Configuration context
    tool_categories = get_tool_categories(agent)
    config_context = f"""
    ## Your Configuration
    - Provider: {agent.provider}
    - Model: {agent.model}
    - Ecosystem ID: {agent.ecosystem_id}
    - Available Tools: {len(agent.tools)} tools across {len(tool_categories)} categories
    
    ### Tool Categories:
    {format_tool_categories(tool_categories)}
    """
    prompt_parts.append(config_context)
    
    # Layer 4: Structured output instructions
    structured_instructions = """
    ## Response Format Requirements
    
    You MUST respond using this JSON schema:
    
    {
      "message": "Natural language explanation (markdown supported)",
      "artifacts": [
        {
          "artifact_id": "unique-id",
          "display_type": "table|chart|code|card_list|tool_output|system_status",
          "title": "Display title",
          "data": { /* display_type specific structure */ }
        }
      ],
      "tools_used": ["tool1", "tool2"],
      "confidence": 0.95
    }
    
    ### Display Types:
    
    1. table - For lists, comparisons, inventories
       Example: [complete JSON example with headers, rows, sortable, filterable]
    
    2. code - For code blocks, scripts, configs
       Example: [complete JSON example with code, language, filename]
    
    3. chart - For data visualizations
       Example: [complete JSON example with chart_type, labels, datasets]
    
    [13 more display types with complete examples...]
    
    ### Best Practices:
    - Always include a message (never return artifacts alone)
    - Use artifacts for structured data, not narrative
    - Keep artifacts focused (one concept per artifact)
    - Match display_type to data structure
    - List tools you actually called in tools_used
    """
    prompt_parts.append(structured_instructions)
    
    # Combine all parts
    return "\n\n".join(prompt_parts)


# ============================================================================
# STEP 2: Wrap LLM with Structured Output
# ============================================================================
def get_structured_llm(provider: str, model: str, schema: Type[BaseModel]):
    """
    Create LLM instance with structured output enforcement.
    
    Approaches:
        - Native mode: Providers with function calling (OpenAI, Anthropic)
        - JSON mode: Providers requiring JSON instructions (Ollama, others)
    """
    # Get base LLM client
    llm = get_llm_client(provider, model)
    
    # Check if provider supports native structured output
    if provider in ['openai', 'anthropic', 'openrouter']:
        # Native mode: Use function calling
        structured_llm = llm.with_structured_output(
            schema=schema,
            method="function_calling"
        )
    else:
        # JSON mode: Add JSON instructions to prompt
        structured_llm = llm.with_structured_output(
            schema=schema,
            method="json_mode",
            include_raw=False
        )
    
    return structured_llm


# ============================================================================
# STEP 3: Execute LangGraph Turn
# ============================================================================
def execute_conversation_turn(graph, user_message: str, conversation_id: int):
    """
    Execute one turn of conversation through LangGraph.
    
    Returns:
        AIMessage with structured data or plain text
    """
    # Build state
    state = {
        "messages": [HumanMessage(content=user_message)],
        "conversation_id": conversation_id
    }
    
    # Execute graph (ReAct agent with tools)
    result = graph.invoke(state)
    
    # Extract final AI message
    final_message = result["messages"][-1]  # Last message is AI response
    
    return final_message


# ============================================================================
# STEP 4: Convert to Database Model (Phase 2)
# ============================================================================
def convert_ai_message_to_db(ai_message: AIMessage, agent: Agent) -> Message:
    """
    Convert LangGraph AIMessage to database Message model.
    
    Handles both structured and plain text responses.
    """
    db_message = Message()
    
    # Check if structured output
    if hasattr(ai_message, 'content') and isinstance(ai_message.content, dict):
        # Structured response
        structured_data = ai_message.content
        
        # Extract fields
        db_message.content = structured_data.get('message', '')
        db_message.response_type = 'AgentResponse'
        db_message.artifacts = structured_data.get('artifacts', [])
        db_message.tools_used = structured_data.get('tools_used', [])
        db_message.suggested_actions = structured_data.get('suggested_actions')
        db_message.needs_followup = structured_data.get('needs_followup', False)
        
    else:
        # Plain text response (backward compatible)
        db_message.content = str(ai_message.content)
        db_message.response_type = 'plain_text'
        db_message.artifacts = None
    
    # Common fields
    db_message.sender = 'agent'
    db_message.role = 'assistant'
    db_message.conversation_id = conversation_id
    db_message.model_used = agent.model
    db_message.provider_used = agent.provider
    
    return db_message


# ============================================================================
# STEP 5: Frontend Rendering (Phase 3)
# ============================================================================
def MessageRenderer({ message }) {
    """
    React component to render chat messages.
    
    Handles:
        - User messages
        - Agent text responses
        - Agent structured artifacts
    """
    const isUser = message.sender === 'user'
    const hasArtifacts = !isUser && message.artifacts?.length > 0
    
    return (
        <Box>
            {/* Avatar and metadata */}
            <Avatar>{isUser ? 'U' : 'A'}</Avatar>
            
            {/* Message content */}
            <Paper>
                {/* Text (markdown) */}
                <ReactMarkdown>{message.text}</ReactMarkdown>
                
                {/* Artifacts (interactive components) */}
                {hasArtifacts && (
                    <ArtifactRenderer artifacts={message.artifacts} />
                )}
            </Paper>
        </Box>
    )
}


def ArtifactRenderer({ artifacts }) {
    """
    Routes artifacts to specialized components by display_type.
    """
    return (
        <Box>
            {artifacts.map(artifact => {
                switch (artifact.display_type) {
                    case 'table':
                        return <TableArtifact artifact={artifact} />
                    case 'code':
                        return <CodeArtifact artifact={artifact} />
                    case 'chart':
                        return <ChartArtifact artifact={artifact} />
                    // ... 11 more types
                    default:
                        return <UnknownArtifact artifact={artifact} />
                }
            })}
        </Box>
    )
}


def TableArtifact({ artifact }) {
    """
    Interactive data table with sort and filter.
    """
    const [orderBy, setOrderBy] = useState(null)
    const [order, setOrder] = useState('asc')
    const [filterText, setFilterText] = useState('')
    
    // Extract data
    const { headers, rows, sortable, filterable } = artifact.data
    
    // Process rows (filter + sort)
    const processedRows = useMemo(() => {
        let result = [...rows]
        
        // Filter
        if (filterText && filterable) {
            result = result.filter(row =>
                row.some(cell => 
                    String(cell).toLowerCase().includes(filterText.toLowerCase())
                )
            )
        }
        
        // Sort
        if (orderBy !== null && sortable) {
            result.sort((a, b) => {
                const aVal = a[orderBy]
                const bVal = b[orderBy]
                
                if (typeof aVal === 'number') {
                    return order === 'asc' ? aVal - bVal : bVal - aVal
                } else {
                    const comparison = String(aVal).localeCompare(String(bVal))
                    return order === 'asc' ? comparison : -comparison
                }
            })
        }
        
        return result
    }, [rows, orderBy, order, filterText])
    
    return (
        <Paper>
            {/* Header */}
            <Box>
                <Typography>{artifact.title}</Typography>
                {filterable && <IconButton onClick={toggleFilter} />}
            </Box>
            
            {/* Filter input */}
            {showFilter && (
                <TextField 
                    value={filterText}
                    onChange={e => setFilterText(e.target.value)}
                    placeholder="Filter table..."
                />
            )}
            
            {/* Table */}
            <Table>
                <TableHead>
                    <TableRow>
                        {headers.map((header, index) => (
                            <TableCell>
                                {sortable ? (
                                    <TableSortLabel
                                        active={orderBy === index}
                                        direction={order}
                                        onClick={() => handleSort(index)}
                                    >
                                        {header}
                                    </TableSortLabel>
                                ) : header}
                            </TableCell>
                        ))}
                    </TableRow>
                </TableHead>
                <TableBody>
                    {processedRows.map((row, rowIndex) => (
                        <TableRow key={rowIndex}>
                            {row.map((cell, cellIndex) => (
                                <TableCell>{renderCell(cell)}</TableCell>
                            ))}
                        </TableRow>
                    ))}
                </TableBody>
            </Table>
            
            {/* Footer */}
            <Box>
                <Typography>{processedRows.length} rows</Typography>
            </Box>
        </Paper>
    )
}
```

---

## 3. DATABASE SCHEMA

### 3.1 Messages Table (Phase 2 Migration)

```sql
-- Existing columns (preserved)
CREATE TABLE messages (
    id SERIAL PRIMARY KEY,
    conversation_id INTEGER NOT NULL,
    sender VARCHAR NOT NULL,
    content TEXT NOT NULL,
    role VARCHAR NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    -- ... 20+ existing columns ...
    
    -- NEW: Structured Output Fields (v0.10.1)
    response_type VARCHAR,              -- "AgentResponse", "plain_text", etc.
    artifacts JSONB,                    -- Array of artifact objects
    display_hints JSONB,                -- Frontend rendering hints
    suggested_actions JSONB,            -- Action buttons for user
    needs_followup BOOLEAN DEFAULT FALSE -- Agent needs clarification
);

-- NEW: Index for filtering by response type
CREATE INDEX ix_messages_response_type ON messages(response_type);
```

### 3.2 Artifacts JSON Structure

```json
{
  "artifacts": [
    {
      "artifact_id": "unique-identifier-12345",
      "display_type": "table",
      "title": "Available Tools",
      "description": "All tools available to this agent",
      "priority": 1,
      "data": {
        "headers": ["Tool", "Category", "Description"],
        "rows": [
          ["get_weather", "External API", "Fetch weather data"],
          ["search_docs", "Search", "Search knowledge base"]
        ],
        "sortable": true,
        "filterable": true,
        "row_actions": [
          {"label": "View Details", "action": "view", "icon": "info"}
        ]
      },
      "metadata": {
        "source": "tool_registry",
        "generated_at": "2025-10-15T14:30:00Z"
      }
    }
  ]
}
```

---

## 4. CONFIGURATION

### 4.1 Agent Settings

```python
# Enable structured output for an agent
agent.settings = {
    "use_structured_output": True,  # Enable/disable structured output
    # ... other settings ...
}
```

### 4.2 Backward Compatibility

```python
# Default behavior (no breaking changes)
if not agent.settings.get('use_structured_output', False):
    # Use standard LLM
    llm = get_llm_client(provider, model)
    # Agent returns plain text
    # Frontend renders as markdown (existing behavior)
else:
    # Use structured LLM
    structured_llm = get_structured_llm(provider, model, AgentResponse)
    # Agent returns JSON with artifacts
    # Frontend renders interactive components
```

---

## 5. ARTIFACT TYPES

### 5.1 Complete Type Catalog

```typescript
type DisplayType =
  | 'table'           // Sortable, filterable data tables
  | 'chart'           // Data visualizations (bar, line, pie, etc.)
  | 'code'            // Syntax-highlighted code blocks
  | 'card_list'       // Grid/list of cards with actions
  | 'tool_output'     // Tool execution results
  | 'system_status'   // Health dashboard with metrics
  | 'video'           // Video player (future)
  | 'audio'           // Audio player (future)
  | 'image'           // Image display (future)
  | 'document'        // Document viewer (future)
  | 'timeline'        // Event timeline (future)
  | 'metrics'         // KPI dashboard (future)
  | 'form'            // Interactive forms (future)
  | 'map'             // Geographic maps (future)
```

### 5.2 Table Artifact Specification

```typescript
interface TableArtifact {
  artifact_id: string              // "tools-table-1"
  display_type: "table"
  title: string                    // "Available Tools"
  description?: string             // Optional description
  data: {
    headers: string[]              // ["Tool", "Category", "Description"]
    rows: any[][]                  // [["get_weather", "API", "Fetch weather"]]
    sortable?: boolean             // true = enable column sorting
    filterable?: boolean           // true = enable search filter
    row_actions?: Array<{          // Optional row-level actions
      label: string                // "View Details"
      action: string               // "view"
      icon?: string                // "info"
    }>
  }
  metadata?: Record<string, any>   // Optional metadata
  priority?: number                // Display order (1 = first)
}
```

### 5.3 Code Artifact Specification

```typescript
interface CodeArtifact {
  artifact_id: string              // "code-sample-1"
  display_type: "code"
  title: string                    // "Database Migration"
  description?: string
  data: {
    code: string                   // The actual code
    language: string               // "python", "javascript", "sql"
    filename?: string              // "migration.sql"
    line_numbers?: boolean         // true = show line numbers
    highlight_lines?: number[]     // [5, 6, 7] = highlight these lines
  }
}
```

---

## 6. PROMPT ENGINEERING

### 6.1 LaborForge Cascading Configuration System

**CRITICAL**: LaborForge uses a **cascading configuration hierarchy** that flows from system-wide defaults down to agent-specific overrides. This is the foundation of the prompt building system.

```
┌─────────────────────────────────────────────────────────────────┐
│                    CASCADING HIERARCHY                           │
├─────────────────────────────────────────────────────────────────┤
│  SYSTEM LEVEL (Platform-wide defaults)                          │
│      ↓ overrides                                                │
│  ECOSYSTEM LEVEL (Tenant-specific settings)                     │
│      ↓ overrides                                                │
│  AGENT LEVEL (Individual agent customization)                   │
│      ↓ overrides                                                │
│  TOOL LEVEL (Per-tool instructions)                             │
└─────────────────────────────────────────────────────────────────┘
```

### 6.2 Chat Initialization: Prompt Assembly Process

**This is how every chat starts - the prompt is assembled from cascading sources:**

```python
# From: modules/settings_manager.py - assemble_system_prompt()
def assemble_complete_prompt(ecosystem_id: int, agent: Agent) -> str:
    """
    Assemble the complete system prompt following hierarchical order.
    
    Order (CRITICAL):
        1. System Context    (platform-wide, same for all)
        2. Ecosystem Context (tenant-specific)
        3. Agent Context     (individual agent instructions)
        4. Memory Context    (what agent remembers about user)
        5. Tool Context      (available tools + instructions)
        6. Structured Output (if enabled)
    """
    prompt_parts = []
    
    # ========================================================================
    # LEVEL 1: SYSTEM CONTEXT (Platform-Wide)
    # ========================================================================
    # Source: ecosystem.settings['system_prompt'] or global default
    # Purpose: Establish platform capabilities, core behavior
    # Example:
    system_context = """
    # SYSTEM CONTEXT
    You exist within LaborForge, a multi-tenant AI agent platform that 
    enables autonomous AI agents to interact with users, each other, and 
    external systems through a sophisticated tool ecosystem.
    
    PLATFORM CAPABILITIES:
    - Multi-tenant architecture supporting isolated ecosystems
    - Cascading configuration system (system → ecosystem → agent → tool)
    - Dynamic tool integration with real-time web access
    - Conversation memory and context preservation
    - Streaming response capabilities
    - Role-based access control and permissions
    
    You have access to a variety of tools that enable you to:
    - Search the web and knowledge bases
    - Read and write files
    - Manage databases and data
    - Communicate via email and messaging
    - Generate images, audio, and video
    - Execute system commands (within sandbox)
    """
    prompt_parts.append(system_context)
    
    # ========================================================================
    # LEVEL 2: ECOSYSTEM CONTEXT (Tenant-Specific)
    # ========================================================================
    # Source: ecosystem.settings['ecosystem_prompt']
    # Purpose: Define tenant brand, policies, domain knowledge
    # Example for "Sonder Uncertainly" ecosystem:
    ecosystem_context = """
    # ECOSYSTEM CONTEXT
    You are operating within the Sonder Uncertainly ecosystem, a creative 
    agency specializing in experimental art, design, and technology.
    
    BRAND VOICE:
    - Curious and exploratory
    - Intellectually playful
    - Embraces ambiguity and uncertainty
    - Values process over outcome
    
    DOMAIN KNOWLEDGE:
    - Contemporary art movements
    - Experimental design methodologies
    - Human-computer interaction research
    - Speculative fiction and futures
    
    POLICIES:
    - Always attribute sources and inspirations
    - Encourage divergent thinking
    - Question assumptions before solving problems
    """
    ecosystem_prompt = get_ecosystem_prompt(ecosystem_id)
    if ecosystem_prompt:
        prompt_parts.append(f"\n{ecosystem_prompt}")
    
    # ========================================================================
    # LEVEL 3: AGENT CONTEXT (Individual Agent)
    # ========================================================================
    # Source: agent.instructions (from database)
    # Purpose: Define agent personality, specialty, behavior
    # Example for "Creative Director" agent:
    agent_context = """
    # AGENT CONTEXT
    You are the Creative Director agent. Your role is to:
    
    RESPONSIBILITIES:
    - Guide creative projects from concept to completion
    - Provide art direction and design feedback
    - Coordinate with other agents (Research, Production, Marketing)
    - Maintain creative vision aligned with client goals
    
    PERSONALITY:
    - Visionary but pragmatic
    - Decisive yet collaborative
    - Passionate about craft and quality
    
    WORKING STYLE:
    - Start with why (purpose before execution)
    - Use visual references heavily
    - Iterate quickly, refine deliberately
    - Always consider user experience
    """
    if agent.instructions:
        prompt_parts.append(f"\n{agent.instructions}")
    
    # ========================================================================
    # LEVEL 4: MEMORY CONTEXT (What Agent Remembers)
    # ========================================================================
    # Source: agent_memories table + conversation history
    # Purpose: Personalize interaction based on past conversations
    memories = fetch_relevant_memories(agent.id, conversation_id)
    if memories:
        memory_context = """
        # MEMORY CONTEXT
        
        ## What I Remember About You
        
        Recent interactions:
        - You're working on a mixed-media installation project
        - Deadline is next month
        - Budget constraint: $15k
        - Prefer minimalist aesthetic
        
        Long-term preferences:
        - Likes Bauhaus and Swiss design
        - Appreciates data visualization
        - Values accessibility in design
        - Prefers async communication
        """
        prompt_parts.append(f"\n{memory_context}")
    
    # ========================================================================
    # LEVEL 5: TOOL CONTEXT (Available Tools)
    # ========================================================================
    # Source: tool_registry + agent_tools + ecosystem_tool_configs
    # Purpose: List available tools with usage instructions
    tools = get_agent_tools(agent.id)
    tool_categories = organize_tools_by_category(tools)
    
    tool_context = """
    # TOOL CONTEXT
    
    ## Your Available Tools
    
    You have access to 42 tools across 6 categories:
    
    ### System Tools (5)
    - get_system_stats: Fetch system metrics and health
    - check_health: Verify service availability
    - list_processes: Show running processes
    
    ### Search Tools (3)
    - search_documents: Search knowledge base (semantic)
      When to use: User asks about past projects, docs, or files
      How to use: Provide query as natural language question
    
    - web_search: Search the internet via Tavily
      When to use: Need current information or external sources
      How to use: Craft specific search query, specify recency
    
    [... 37 more tools with instructions ...]
    
    ## Tool Usage Guidelines
    
    - Choose the right tool for the task (prefer search over generation)
    - Use multiple tools in sequence when needed
    - Always explain tool choices in your reasoning
    - Handle tool failures gracefully (have fallback plans)
    """
    if tools:
        prompt_parts.append(f"\n{format_tool_context(tools)}")
    
    # ========================================================================
    # LEVEL 6: STRUCTURED OUTPUT INSTRUCTIONS (If Enabled)
    # ========================================================================
    # Source: Phase 1 structured output system
    # Purpose: Teach agent to return JSON with artifacts
    if agent.settings.get('use_structured_output', False):
        structured_instructions = """
        # STRUCTURED OUTPUT INSTRUCTIONS
        
        ## Response Format Requirements
        
        You MUST respond using this JSON schema:
        
        {
          "message": "Natural language explanation (markdown supported)",
          "artifacts": [
            {
              "artifact_id": "unique-id",
              "display_type": "table|chart|code|...",
              "title": "Display title",
              "data": { /* display_type specific structure */ }
            }
          ],
          "tools_used": ["tool1", "tool2"],
          "confidence": 0.95
        }
        
        ### Available Display Types:
        
        1. table - For lists, comparisons, inventories
           [Complete example with headers, rows, sortable, filterable]
        
        2. code - For code blocks, scripts, configs
           [Complete example with syntax, language, filename]
        
        [13 more types with complete examples...]
        
        ### Best Practices:
        - Always include a message (never artifacts alone)
        - Use artifacts for structured data, not narrative
        - Keep artifacts focused (one concept per artifact)
        - Match display_type to data structure
        """
        prompt_parts.append(f"\n{STRUCTURED_OUTPUT_INSTRUCTIONS}")
    
    # ========================================================================
    # FINAL ASSEMBLY
    # ========================================================================
    complete_prompt = "\n".join(prompt_parts)
    
    logger.info(
        f"Assembled prompt for agent {agent.name}: "
        f"{len(complete_prompt)} chars, "
        f"{len(prompt_parts)} sections"
    )
    
    return complete_prompt
```

### 6.3 Visual Prompt Assembly Diagram

```
USER STARTS CHAT
      ↓
┌─────────────────────────────────────────────────────────────────┐
│ 1. LOAD AGENT FROM DATABASE                                     │
│    - agent.id, agent.name, agent.instructions                   │
│    - agent.ecosystem_id, agent.provider, agent.model            │
│    - agent.settings (including use_structured_output)           │
└─────────────────────────────────────────────────────────────────┘
      ↓
┌─────────────────────────────────────────────────────────────────┐
│ 2. FETCH CASCADING CONFIGURATION                                │
│    ┌────────────────────────────────────────────────────────┐   │
│    │ settings_manager.get_system_prompt(ecosystem_id)       │   │
│    │ → "You exist within LaborForge..."                     │   │
│    └────────────────────────────────────────────────────────┘   │
│           ↓ (adds to prompt)                                    │
│    ┌────────────────────────────────────────────────────────┐   │
│    │ settings_manager.get_ecosystem_prompt(ecosystem_id)    │   │
│    │ → "You are operating within Sonder Uncertainly..."     │   │
│    └────────────────────────────────────────────────────────┘   │
│           ↓ (adds to prompt)                                    │
│    ┌────────────────────────────────────────────────────────┐   │
│    │ agent.instructions                                      │   │
│    │ → "You are the Creative Director agent..."             │   │
│    └────────────────────────────────────────────────────────┘   │
│           ↓ (adds to prompt)                                    │
│    ┌────────────────────────────────────────────────────────┐   │
│    │ fetch_relevant_memories(agent.id, conversation_id)     │   │
│    │ → "What I remember about you..."                       │   │
│    └────────────────────────────────────────────────────────┘   │
│           ↓ (adds to prompt)                                    │
│    ┌────────────────────────────────────────────────────────┐   │
│    │ get_agent_tools(agent.id) + tool_instructions          │   │
│    │ → "Your available tools: 42 tools across 6 categories" │   │
│    └────────────────────────────────────────────────────────┘   │
│           ↓ (adds to prompt)                                    │
│    ┌────────────────────────────────────────────────────────┐   │
│    │ IF agent.settings['use_structured_output']:            │   │
│    │   add STRUCTURED_OUTPUT_INSTRUCTIONS                   │   │
│    │   → "You MUST respond using this JSON schema..."       │   │
│    └────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────┘
      ↓
┌─────────────────────────────────────────────────────────────────┐
│ 3. CREATE SYSTEM MESSAGE                                        │
│    system_message = {                                           │
│      "role": "system",                                          │
│      "content": complete_prompt  # All layers combined          │
│    }                                                            │
└─────────────────────────────────────────────────────────────────┘
      ↓
┌─────────────────────────────────────────────────────────────────┐
│ 4. BUILD CONVERSATION STATE                                     │
│    state = {                                                    │
│      "messages": [                                              │
│        system_message,              # The assembled prompt      │
│        ...conversation_history,     # Past messages             │
│        user_message                 # Current user input        │
│      ],                                                         │
│      "conversation_id": conversation_id                         │
│    }                                                            │
└─────────────────────────────────────────────────────────────────┘
      ↓
┌─────────────────────────────────────────────────────────────────┐
│ 5. EXECUTE LANGGRAPH AGENT                                      │
│    result = graph.invoke(state)                                │
│                                                                 │
│    LLM sees complete prompt with:                               │
│    - Platform context (LaborForge capabilities)                │
│    - Tenant context (Ecosystem brand/policies)                 │
│    - Agent context (Role and personality)                      │
│    - Memory context (Past interactions)                        │
│    - Tool context (Available tools + instructions)             │
│    - Format context (Structured output schema)                 │
└─────────────────────────────────────────────────────────────────┘
      ↓
  LLM GENERATES RESPONSE
```

### 6.4 Example: Complete Assembled Prompt

**For agent**: Creative Director  
**In ecosystem**: Sonder Uncertainly  
**With structured output**: Enabled

**Final prompt sent to LLM**:

```
# SYSTEM CONTEXT
You exist within LaborForge, a multi-tenant AI agent platform that enables
autonomous AI agents to interact with users, each other, and external systems
through a sophisticated tool ecosystem.

[... 500 words about platform capabilities ...]

# ECOSYSTEM CONTEXT
You are operating within the Sonder Uncertainly ecosystem, a creative agency
specializing in experimental art, design, and technology.

BRAND VOICE: Curious and exploratory, intellectually playful, embraces
ambiguity and uncertainty, values process over outcome.

[... 300 words about brand and policies ...]

# AGENT CONTEXT
You are the Creative Director agent. Your role is to guide creative projects
from concept to completion, provide art direction and design feedback, and
coordinate with other agents.

[... 400 words about role and personality ...]

# MEMORY CONTEXT
## What I Remember About You

Recent interactions:
- You're working on a mixed-media installation project
- Deadline is next month
- Budget constraint: $15k
- Prefer minimalist aesthetic

[... 200 words of conversation history ...]

# TOOL CONTEXT
## Your Available Tools

You have access to 42 tools across 6 categories:

### Search Tools (3)
- search_documents: Search knowledge base semantically
  When to use: User asks about past projects, docs, or files
  How to use: Provide query as natural language question
  Example: search_documents("previous minimalist installations")

[... 1500 words of tool descriptions ...]

# STRUCTURED OUTPUT INSTRUCTIONS
## Response Format Requirements

You MUST respond using this JSON schema:

{
  "message": "Natural language explanation",
  "artifacts": [
    {
      "artifact_id": "unique-id",
      "display_type": "table|chart|code|...",
      "title": "Display title",
      "data": { ... }
    }
  ],
  "tools_used": ["tool1", "tool2"],
  "confidence": 0.95
}

### Available Display Types:

1. table - For lists, comparisons, inventories
   Example: {
     "artifact_id": "tools-table-1",
     "display_type": "table",
     "title": "Available Tools",
     "data": {
       "headers": ["Tool", "Category", "Description"],
       "rows": [
         ["search_documents", "Search", "Search knowledge base"],
         ["web_search", "Search", "Search the internet"]
       ],
       "sortable": true,
       "filterable": true
     }
   }

[... 2000 words of complete examples for 14 display types ...]

### Best Practices:
- Always include a message (never artifacts alone)
- Use artifacts for structured data, not narrative
- Keep artifacts focused (one concept per artifact)
- Match display_type to data structure
- List tools actually called in tools_used

---

TOTAL PROMPT SIZE: ~8,000 tokens
COMPOSITION:
  - System: 15%
  - Ecosystem: 10%
  - Agent: 12%
  - Memory: 8%
  - Tools: 35%
  - Structured Output: 20%
```

### 6.2 Example Prompt Output

**User**: "Show me all available tools"

**Agent Thinks**:
```
1. User wants a list → that's a table
2. I have tool_categories in my context
3. They want ALL tools → filterable table makes sense
4. I should organize by category → add Category column

Output structure:
- message: "I found X tools across Y categories"
- artifact: table with [Tool, Category, Description]
- tools_used: [] (no tools needed, this is my internal config)
- confidence: 1.0 (I know my own tools perfectly)
```

**Agent Response**:
```json
{
  "message": "I found **42 tools** across **6 categories**. The table below is sortable and filterable for easy navigation.",
  "artifacts": [
    {
      "artifact_id": "all-tools-table",
      "display_type": "table",
      "title": "All Available Tools",
      "data": {
        "headers": ["Tool", "Category", "Description"],
        "rows": [
          ["get_system_stats", "System", "Fetch system metrics and health"],
          ["search_documents", "Search", "Search knowledge base semantically"],
          ["store_memory", "Memory", "Store a long-term memory"],
          ["send_email", "Communication", "Send email message"],
          ["read_file", "File Management", "Read file contents"],
          ["generate_video", "Video Generation", "Create AI avatar video"],
          // ... 36 more rows
        ],
        "sortable": true,
        "filterable": true
      }
    }
  ],
  "tools_used": [],
  "confidence": 1.0
}
```

---

## 7. ERROR HANDLING

### 7.1 Graceful Degradation

```python
# Phase 1: If structured output fails, fall back to plain text
try:
    structured_llm = get_structured_llm(provider, model, AgentResponse)
except Exception as e:
    logger.warning(f"Structured output failed, using plain LLM: {e}")
    structured_llm = get_llm_client(provider, model)  # Fallback

# Phase 2: If conversion fails, save as plain text
try:
    db_message = convert_ai_message_to_db(ai_message, agent)
except Exception as e:
    logger.error(f"Structured conversion failed: {e}")
    # Fallback: Save as plain text
    db_message = Message(
        content=str(ai_message.content),
        response_type='plain_text'
    )

# Phase 3: If artifact rendering fails, show error artifact
try:
    return <TableArtifact artifact={artifact} />
except Exception as e:
    logger.error(f"Artifact rendering failed: {e}")
    return <ErrorArtifact error={e} artifact={artifact} />
```

### 7.2 Frontend Error Boundaries

```tsx
<ErrorBoundary fallback={<ErrorArtifact />}>
    <ArtifactRenderer artifacts={message.artifacts} />
</ErrorBoundary>
```

---

## 8. PERFORMANCE CONSIDERATIONS

### 8.1 Frontend Optimization

```typescript
// Limit artifacts per message (prevent UI overload)
const MAX_ARTIFACTS = 5

// Limit table rows (paginate large datasets)
const MAX_TABLE_ROWS = 100

// Lazy load large artifacts
const LazyChartArtifact = React.lazy(() => import('./ChartArtifact'))
```

### 8.2 Database Indexing

```sql
-- Index for filtering by response type
CREATE INDEX ix_messages_response_type ON messages(response_type);

-- GIN index for JSONB artifact queries (future)
CREATE INDEX ix_messages_artifacts_gin ON messages USING GIN(artifacts);
```

---

## 9. TESTING CHECKLIST

### 9.1 Backend Tests

```python
# Test structured output prompt building
def test_build_structured_prompt():
    agent = create_test_agent(use_structured_output=True)
    prompt = build_structured_system_prompt(agent)
    
    assert "Response Format Requirements" in prompt
    assert "AgentResponse" in prompt
    assert len(prompt) > 5000  # Should include full instructions

# Test structured LLM wrapping
def test_get_structured_llm():
    llm = get_structured_llm("openrouter", "gpt-4", AgentResponse)
    
    response = llm.invoke("List 3 colors")
    assert isinstance(response, dict)
    assert "message" in response
    assert "artifacts" in response

# Test message conversion
def test_convert_structured_message():
    ai_msg = AIMessage(content={
        "message": "Test",
        "artifacts": [{"artifact_id": "1", "display_type": "table"}]
    })
    
    db_msg = convert_ai_message_to_db(ai_msg, agent)
    assert db_msg.response_type == "AgentResponse"
    assert len(db_msg.artifacts) == 1
```

### 9.2 Frontend Tests

```typescript
// Test artifact routing
test('ArtifactRenderer routes table artifacts', () => {
    const artifact = {
        artifact_id: 'test-1',
        display_type: 'table',
        data: { headers: ['A'], rows: [['1']] }
    }
    
    const { getByText } = render(<ArtifactRenderer artifacts={[artifact]} />)
    expect(getByText('A')).toBeInTheDocument()
})

// Test table sorting
test('TableArtifact sorts columns', () => {
    const artifact = {
        data: {
            headers: ['Name', 'Age'],
            rows: [['Bob', 30], ['Alice', 25]],
            sortable: true
        }
    }
    
    const { getByText, getAllByRole } = render(<TableArtifact artifact={artifact} />)
    
    // Click header to sort
    fireEvent.click(getByText('Name'))
    
    const rows = getAllByRole('row')
    expect(rows[1]).toHaveTextContent('Alice')  // Alice should be first
})
```

---

## 10. MIGRATION GUIDE

### 10.1 Enabling for Existing Agents

```python
# Option 1: Enable for one agent
agent = db.query(Agent).filter_by(name='Admin Agent').first()
agent.settings['use_structured_output'] = True
db.commit()

# Option 2: Enable for all agents in ecosystem
agents = db.query(Agent).filter_by(ecosystem_id=1).all()
for agent in agents:
    if not agent.settings:
        agent.settings = {}
    agent.settings['use_structured_output'] = True
db.commit()

# Option 3: Enable globally (dangerous!)
db.execute("""
    UPDATE agents 
    SET settings = jsonb_set(
        COALESCE(settings, '{}'::jsonb),
        '{use_structured_output}',
        'true'::jsonb
    )
""")
```

### 10.2 Rollback Procedure

```python
# Disable structured output
agent.settings['use_structured_output'] = False
db.commit()

# Agent will immediately revert to plain text responses
# Existing structured messages in database remain intact
# Frontend will still render them correctly
```

---

## 11. SECURITY CONSIDERATIONS

### 11.1 Input Validation

```python
# Validate artifact structure before storing
def validate_artifact(artifact: dict) -> bool:
    required_fields = ['artifact_id', 'display_type', 'data']
    
    if not all(field in artifact for field in required_fields):
        return False
    
    # Validate display_type
    valid_types = ['table', 'chart', 'code', ...]
    if artifact['display_type'] not in valid_types:
        return False
    
    # Validate data structure matches display_type
    if artifact['display_type'] == 'table':
        if 'headers' not in artifact['data'] or 'rows' not in artifact['data']:
            return False
    
    return True
```

### 11.2 XSS Prevention

```tsx
// Frontend sanitization
import DOMPurify from 'dompurify'

function renderCell(cell: any) {
    if (typeof cell === 'string') {
        // Sanitize HTML to prevent XSS
        return <span dangerouslySetInnerHTML={{
            __html: DOMPurify.sanitize(cell)
        }} />
    }
    return cell
}
```

---

## 12. FUTURE ENHANCEMENTS

### 12.1 Planned Features (Phase 4+)

- **Chart Rendering**: Full Chart.js integration with react-chartjs-2
- **Agent Settings UI**: Toggle structured output from frontend
- **Custom Display Types**: Allow custom artifact types per ecosystem
- **Artifact Actions**: Interactive buttons within artifacts
- **Artifact Export**: Download tables as CSV, code as files
- **Artifact History**: View past artifacts in conversation
- **Performance Metrics**: Track artifact rendering performance
- **A/B Testing**: Compare plain vs. structured response quality

### 12.2 Extensibility Points

```python
# Custom artifact type registration
@register_artifact_type('custom_dashboard')
class CustomDashboardArtifact(BaseArtifact):
    def validate(self) -> bool:
        # Custom validation logic
        pass
    
    def render(self) -> React.Component:
        # Custom rendering logic
        pass
```

---

## 13. SUMMARY

### 13.1 Key Achievements

✅ **Non-Breaking**: Backward compatible with all existing agents  
✅ **Opt-In**: Per-agent flag (`use_structured_output`)  
✅ **Provider-Agnostic**: Works with all LLM providers (OpenAI, Ollama, Anthropic, etc.)  
✅ **Type-Safe**: Full Pydantic validation on backend  
✅ **Interactive**: Sortable tables, filterable lists, copyable code  
✅ **Extensible**: Easy to add new artifact types  
✅ **Performant**: Efficient rendering with React memoization  

### 13.2 Architecture Strengths

1. **Layered Prompt System**: Combines persona + memory + config + schema
2. **Hybrid Response**: Natural language + structured data together
3. **Progressive Enhancement**: Plain text → Tables → Charts → Custom
4. **Error Resilience**: Graceful degradation at every layer
5. **Database Persistence**: Full artifact history in JSONB

### 13.3 Metrics

- **Lines of Code**: ~3,150 total (Backend: 1,900, Frontend: 1,250)
- **Migration Time**: ~5 seconds (adds 5 columns)
- **Components**: 7 artifact types (6 functional, 1 placeholder)
- **Prompt Size**: ~8,000 tokens (includes 15+ examples)
- **Performance**: <100ms frontend render, <2s LLM generation

---

**END OF SPECIFICATION**

