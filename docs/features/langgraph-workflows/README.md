# LangGraph Visual Workflows

## Overview

This feature extends LaborForge's existing ReactFlow-based `/prompt-builder` UI to support visual design and execution of LangGraph workflows. Users can drag-and-drop nodes to create complex, stateful agent pipelines that are stored at the ecosystem level and executed by the platform's workflow engine.

## Architecture

- **Visual Editor**: Extends existing `LaborForgeGraphBuilder` (ReactFlow) component
- **Backend**: LangGraph `StateGraph` execution engine with custom node types
- **Storage**: Ecosystem-level workflow definitions in PostgreSQL
- **Execution**: Async workflow runner with checkpointing and state persistence

## Status

**Version**: 0.6.0 (In Development)  
**Started**: 2025-10-04  
**Current Phase**: Design & Documentation

## Key Components

### 1. Node Library (20+ Node Types)

Visual workflow nodes that map to LangGraph node functions:

| Category | Node Types |
|----------|------------|
| **Triggers** | Schedule, Manual, Event, Webhook |
| **Data Sources** | File Storage, Vector Search, HTTP Request, Database Query |
| **Agent Actions** | Agent Call, Tool Call, Multi-Agent Debate |
| **Transformations** | Transform (Python/JS), Merge, Filter, Map |
| **I/O** | File Read, File Write, API Call, Email Send |
| **Control Flow** | Conditional, Loop, Parallel, Wait |
| **System** | System Action, Config Reload, Cache Clear |

### 2. Workflow Execution Engine

- Translates ReactFlow JSON → LangGraph `StateGraph`
- Manages workflow state and checkpoints
- Handles async execution and streaming
- Provides execution history and debugging

### 3. Database Schema

```sql
CREATE TABLE langgraph_workflows (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id),
    name VARCHAR(255) NOT NULL,
    slug VARCHAR(255) NOT NULL,
    description TEXT,
    reactflow_definition JSONB NOT NULL,  -- ReactFlow JSON
    langgraph_definition JSONB NOT NULL,  -- Compiled LangGraph JSON
    is_active BOOLEAN DEFAULT true,
    schedule_cron VARCHAR(100),  -- For scheduled workflows
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

CREATE TABLE workflow_executions (
    id SERIAL PRIMARY KEY,
    workflow_id INTEGER NOT NULL REFERENCES langgraph_workflows(id),
    status VARCHAR(50) NOT NULL,  -- pending, running, completed, failed
    input_state JSONB NOT NULL,
    output_state JSONB,
    execution_trace JSONB,  -- Node-by-node execution log
    error_message TEXT,
    started_at TIMESTAMP DEFAULT NOW(),
    completed_at TIMESTAMP
);
```

## Use Cases

### 1. Model Metadata Analysis (Weekly)
Automated workflow that fetches model lists from providers, analyzes capabilities with an agent, and updates system configuration files.

### 2. Document Processing Pipeline
Multi-stage document import with smart chunking, embedding generation, and vector storage.

### 3. Research & Report Generation
Agent-driven research workflow with web search, source validation, and structured report output.

### 4. Codebase Analysis System
Scheduled analysis of repository structure with AST parsing, architecture detection, and vectorized documentation.

### 5. Multi-Agent Debate
Configurable debate workflows with multiple agents, moderator evaluation, and quality gates.

## Documentation Structure

```
docs/features/langgraph-workflows/
├── README.md (this file)
├── ARCHITECTURE.md           # Technical architecture & design
├── NODE_LIBRARY.md          # All node types with schemas
├── WORKFLOW_ENGINE.md       # Execution engine internals
├── API_REFERENCE.md         # Backend API endpoints
├── FRONTEND_INTEGRATION.md  # ReactFlow component extensions
├── SEEDING.md               # Database seeding & example workflows
└── examples/
    ├── model-metadata-analysis.md
    ├── document-processing.md
    ├── research-pipeline.md
    ├── codebase-analysis.md
    └── multi-agent-debate.md
```

## Implementation Phases

### Phase 1: Core Infrastructure ✅
- [x] Design node library (20+ types)
- [x] Define database schema
- [x] Document architecture
- [ ] Create Alembic migration
- [ ] Implement base workflow models

### Phase 2: LangGraph Engine 🔄
- [ ] Build LangGraph node factory
- [ ] Implement ReactFlow → LangGraph translator
- [ ] Create workflow executor
- [ ] Add state management & checkpointing
- [ ] Implement streaming & execution history

### Phase 3: Frontend Extensions 📋
- [ ] Extend `LaborForgeGraphBuilder` with new node types
- [ ] Add workflow storage API integration
- [ ] Build workflow execution UI
- [ ] Create workflow history viewer
- [ ] Add debugging & visualization tools

### Phase 4: Example Workflows 📋
- [ ] Implement Model Metadata Analysis workflow
- [ ] Create Document Processing pipeline
- [ ] Build Research workflow template
- [ ] Add Codebase Analysis workflow
- [ ] Create Multi-Agent Debate template

### Phase 5: System Integration 📋
- [ ] Wire scheduled workflows to system scheduler
- [ ] Integrate with file storage service
- [ ] Connect to vector database
- [ ] Add system action handlers
- [ ] Implement webhook triggers

## Benefits

### For Users
- ✅ **No-code workflow design** - Visual editor for complex pipelines
- ✅ **Reusable templates** - Clone and customize workflows
- ✅ **Visual debugging** - See execution flow and state changes
- ✅ **Execution history** - Track all workflow runs
- ✅ **Flexible scheduling** - Cron-based automation

### For Developers
- ✅ **LangGraph native** - Full power of LangGraph's stateful execution
- ✅ **Type safety** - Zod schemas for all node types
- ✅ **Extensible** - Easy to add new node types
- ✅ **Testable** - Individual nodes and full workflows
- ✅ **Observable** - Comprehensive logging and tracing

### For the Platform
- ✅ **Dynamic automation** - Users create their own workflows
- ✅ **Reduced code complexity** - Move logic from code to visual workflows
- ✅ **Better resource management** - Track and optimize workflow execution
- ✅ **Ecosystem isolation** - Workflows are ecosystem-specific
- ✅ **Version control** - Track workflow changes over time

## Related Features

- **Prompt Builder** (`/prompt-builder`) - Base ReactFlow UI
- **Agent System** - Agents can be called from workflow nodes
- **File Storage** - File I/O nodes integrate with storage providers
- **Vector Database** - Vector search nodes query ChromaDB
- **Scheduled Tasks** - Workflows can be scheduled like tasks
- **MCP Integration** - MCP tools can be workflow nodes

## Future Enhancements

- **Workflow Marketplace** - Share and discover workflows
- **A/B Testing** - Run multiple workflow versions
- **Workflow Analytics** - Performance metrics and optimization
- **Conditional Branching UI** - Visual if/else logic
- **Human-in-the-Loop** - Approval gates and manual inputs
- **Workflow Versioning** - Git-like version control
- **Real-time Collaboration** - Multi-user workflow editing

## References

- [LangGraph Documentation](https://langchain-ai.github.io/langgraph/)
- [ReactFlow Documentation](https://reactflow.dev/)
- [LaborForge Architecture](../../architecture/)
- [Prompt Builder UI](../prompt-builder/)

