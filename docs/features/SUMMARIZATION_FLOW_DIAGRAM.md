# Summarization Process Flow Diagram

## Complete Flow: Trigger → Execution → Storage → Reference

```mermaid
graph TB
    %% ============================================
    %% TRIGGERS
    %% ============================================
    subgraph Triggers["🔵 TRIGGERS"]
        ManualConv["👤 User clicks<br/>'Generate Summary'<br/>(ConversationViewerPage)"]
        ManualDoc["📄 User clicks<br/>'Generate Summary'<br/>(ContentPage)"]
        AutoRAG["🤖 RAG Processing<br/>Completes<br/>(Automatic)"]
        AutoConv["💬 Agent's First Reply<br/>(Automatic)"]
        AutoComplete["✅ Conversation<br/>Completes<br/>(Automatic)"]
    end

    %% ============================================
    %% API ENDPOINTS
    %% ============================================
    subgraph API["🟢 API ENDPOINTS"]
        ConvTrigger["POST /api/summaries/trigger/<br/>conversation/{id}"]
        DocTrigger["POST /api/summaries/trigger/<br/>document/{id}"]
    end

    %% ============================================
    %% TASK QUEUE
    %% ============================================
    subgraph Queue["🟡 CELERY TASK QUEUE"]
        ConvTask["Task: conversation_analysis<br/>(UnifiedTaskScheduler)"]
        DocTask["Task: summarize_document<br/>(Celery Async)"]
    end

    %% ============================================
    %% WORKFLOW EXECUTION
    %% ============================================
    subgraph Workflows["🟣 WORKFLOW EXECUTION"]
        ConvWorkflow["conversation-analysis.yaml<br/>LangGraph Workflow"]
        DocWorkflow["document-summarization.yaml<br/>LangGraph Workflow"]
        
        ConvNodes["Workflow Nodes:<br/>• fetch_conversation<br/>• call_summarizer<br/>• extract_summary_data"]
        DocNodes["Workflow Nodes:<br/>• fetch_document<br/>• sample_document_content<br/>• call_summarizer<br/>• extract_summary_data<br/>• update_document_status"]
    end

    %% ============================================
    %% AGENT EXECUTION
    %% ============================================
    subgraph Agent["🟠 SUMMARIZER AGENT"]
        AgentPrompt["Agent receives:<br/>• Conversation/Document data<br/>• Explicit tool list:<br/>  - mcp_1_create_summary<br/>  - mcp_1_get_summary<br/>  - vector_search_documents_tool<br/>• Available Tools section<br/>  (dynamically injected)"]
        AgentAnalysis["Agent analyzes:<br/>• Content/Conversation<br/>• Quality, sentiment<br/>• Key points<br/>• Classification"]
        ToolCall["Agent calls:<br/>mcp_1_create_summary(<br/>  subject_type,<br/>  subject_id,<br/>  title, summary,<br/>  key_points, sentiment,<br/>  status, category,<br/>  tags, extended_data<br/>)"]
    end

    %% ============================================
    %% MCP TOOL EXECUTION
    %% ============================================
    subgraph MCP["🔴 MCP TOOL EXECUTION"]
        MCPTool["mcp_1_create_summary<br/>(Admin MCP Server)"]
        InternalAPI["POST /api/internal/summaries<br/>(JWT Authenticated)"]
        SummaryModel["Summary Model<br/>(Database Record)"]
    end

    %% ============================================
    %% STORAGE
    %% ============================================
    subgraph Storage["💾 STORAGE"]
        SummaryDB["Summary Table<br/>(PostgreSQL)<br/><br/>Fields:<br/>• subject_type<br/>• subject_id<br/>• title, summary<br/>• key_points<br/>• sentiment, status<br/>• category, tags<br/>• extended_data<br/>• version, confidence"]
    end

    %% ============================================
    %% REFERENCE / RETRIEVAL
    %% ============================================
    subgraph Reference["🔍 REFERENCE & DISPLAY"]
        GetByID["GET /api/summaries/{id}"]
        GetBySubject["GET /api/summaries/<br/>by-subject/{type}/{id}"]
        ListSummaries["GET /api/summaries<br/>?subject_type=conversation<br/>&ecosystem_id=1"]
        
        FrontendPages["Frontend Pages:<br/>• /summaries (SummaryCard)<br/>• /conversations (with summary)<br/>• /content (with summary)"]
    end

    %% ============================================
    %% FLOW CONNECTIONS
    %% ============================================
    
    %% Manual Triggers
    ManualConv --> ConvTrigger
    ManualDoc --> DocTrigger
    
    %% Automatic Triggers
    AutoRAG --> DocTask
    AutoConv --> ConvTask
    AutoComplete --> ConvTask
    
    %% API to Queue
    ConvTrigger --> ConvTask
    DocTrigger --> DocTask
    
    %% Queue to Workflows
    ConvTask --> ConvWorkflow
    DocTask --> DocWorkflow
    
    %% Workflows to Nodes
    ConvWorkflow --> ConvNodes
    DocWorkflow --> DocNodes
    
    %% Nodes to Agent
    ConvNodes --> AgentPrompt
    DocNodes --> AgentPrompt
    
    %% Agent Flow
    AgentPrompt --> AgentAnalysis
    AgentAnalysis --> ToolCall
    
    %% Tool to MCP
    ToolCall --> MCPTool
    MCPTool --> InternalAPI
    InternalAPI --> SummaryModel
    
    %% Storage
    SummaryModel --> SummaryDB
    
    %% Reference
    SummaryDB --> GetByID
    SummaryDB --> GetBySubject
    SummaryDB --> ListSummaries
    
    GetByID --> FrontendPages
    GetBySubject --> FrontendPages
    ListSummaries --> FrontendPages

    %% ============================================
    %% STYLING
    %% ============================================
    classDef triggerStyle fill:#e1f5ff,stroke:#01579b,stroke-width:2px
    classDef apiStyle fill:#e8f5e9,stroke:#2e7d32,stroke-width:2px
    classDef queueStyle fill:#fff9c4,stroke:#f57f17,stroke-width:2px
    classDef workflowStyle fill:#f3e5f5,stroke:#6a1b9a,stroke-width:2px
    classDef agentStyle fill:#ffe0b2,stroke:#e65100,stroke-width:2px
    classDef mcpStyle fill:#ffebee,stroke:#c62828,stroke-width:2px
    classDef storageStyle fill:#e0f2f1,stroke:#00695c,stroke-width:2px
    classDef refStyle fill:#e3f2fd,stroke:#1565c0,stroke-width:2px

    class ManualConv,ManualDoc,AutoRAG,AutoConv,AutoComplete triggerStyle
    class ConvTrigger,DocTrigger apiStyle
    class ConvTask,DocTask queueStyle
    class ConvWorkflow,DocWorkflow,ConvNodes,DocNodes workflowStyle
    class AgentPrompt,AgentAnalysis,ToolCall agentStyle
    class MCPTool,InternalAPI,SummaryModel mcpStyle
    class SummaryDB storageStyle
    class GetByID,GetBySubject,ListSummaries,FrontendPages refStyle
```

## Detailed Component Flow

### 1. **TRIGGER PHASE**

#### Manual Triggers (User-Initiated)
- **Conversation**: User clicks "Generate Summary" button on `/conversations/{id}/view`
  - Component: `SummarizationButton.tsx`
  - API Call: `POST /api/summaries/trigger/conversation/{id}`
  
- **Document**: User clicks "Generate Summary" button on `/content` page
  - Component: `DocumentSummarizationButton.tsx`
  - API Call: `POST /api/summaries/trigger/document/{id}`

#### Automatic Triggers (System-Initiated)
- **Document RAG Completion**: After vectorization completes
  - Triggered by: `modules/tasks/scheduled_tasks.py` → `process_documents_for_rag()`
  - Calls: `summarize_document.apply_async()`
  
- **Conversation Milestones**: After agent's first reply or conversation completion
  - Triggered by: `modules/conversations/graph_executor.py`
  - Calls: `conversation-analysis` workflow

### 2. **EXECUTION PHASE**

#### Task Queue (Celery)
- **Conversation**: `UnifiedTaskScheduler` routes to `_execute_agent_task()`
- **Document**: Direct Celery task `summarize_document`

#### Workflow Execution (LangGraph)
- **Conversation Workflow** (`conversation-analysis.yaml`):
  1. `fetch_conversation` - Loads conversation data
  2. `call_summarizer` - Calls Summarizer agent with conversation context
  3. `extract_summary_data` - Extracts summary from agent response
  
- **Document Workflow** (`document-summarization.yaml`):
  1. `fetch_document` - Loads document metadata
  2. `sample_document_content` - Samples chunks for analysis
  3. `call_summarizer` - Calls Summarizer agent with document context
  4. `extract_summary_data` - Extracts summary from agent response
  5. `update_document_status` - Marks document as summarized

#### Agent Execution
- **Summarizer Agent** receives:
  - Explicit tool list: `mcp_1_create_summary`, `mcp_1_get_summary`, `vector_search_documents_tool`
  - Dynamically injected "Available Tools" section in prompt
  - Conversation/Document data for analysis
  
- **Agent Analysis**:
  - Analyzes content/conversation
  - Determines quality, sentiment, key points
  - Classifies category and status
  
- **Tool Call**:
  - Agent calls `mcp_1_create_summary` with structured data
  - Tool name dynamically injected into prompt (no ambiguity)

### 3. **STORAGE PHASE**

#### MCP Tool Execution
- **Admin MCP Server** (`mcp_server/admin_server.py`):
  - Receives tool call from agent
  - Generates JWT for internal API authentication
  - Calls `POST /api/internal/summaries` (JWT-authenticated)

#### Internal API
- **Endpoint**: `modules/api/internal_summaries.py`
  - Validates JWT
  - Parses JSON fields (`key_points`, `tags`, `extended_data`)
  - Creates/updates `Summary` database record
  - Returns `summary_id`

#### Database Storage
- **Summary Model** (`modules/models.py`):
  - Stores all summary data
  - Links to subject via `subject_type` + `subject_id`
  - Tracks version, confidence, view counts
  - Supports soft deletes and expiration

### 4. **REFERENCE PHASE**

#### API Endpoints
- **Get by ID**: `GET /api/summaries/{id}`
- **Get by Subject**: `GET /api/summaries/by-subject/{type}/{id}`
- **List Summaries**: `GET /api/summaries?subject_type=conversation&ecosystem_id=1`

#### Frontend Display
- **Summaries Page** (`/summaries`):
  - Lists all summaries with filtering
  - Component: `SummaryCard.tsx`
  
- **Conversations Page** (`/conversations`):
  - Shows summary title/status for each conversation
  - Links to full summary view
  
- **Content Page** (`/content`):
  - Shows summary for documents
  - "Generate Summary" button for manual trigger

## Key Features

### Dynamic Tool Injection
- Tool names are dynamically injected into agent prompts
- No ambiguity about which tools are available
- Explicit tool lists in workflow YAML ensure context-aware tool selection

### Flexible Tool Name Matching
- `extract_summary_data()` handles both legacy (`create_summary`) and MCP (`mcp_*_create_summary`) tool names
- Backward compatible with existing workflows

### Multi-Tenant Support
- All operations scoped to ecosystem
- JWT authentication for internal API calls
- Ecosystem membership validation

### Versioning & Updates
- Summaries support versioning (auto-increment on update)
- `force_refresh` flag for manual regeneration
- Stale detection for automatic refresh

## Error Handling

- **Missing Agent**: Returns 503 if Summarizer not available
- **Missing Workflow**: Logs warning, returns error
- **Tool Call Failure**: Logs error, returns failure status
- **Database Errors**: Rollback transaction, return 500

## Performance Considerations

- **Async Execution**: All workflows run asynchronously via Celery
- **Task Timeouts**: 600s for conversations, 900s for documents
- **Retry Logic**: Max 2 retries with exponential backoff
- **Caching**: Summary queries can be cached by subject_type+subject_id

