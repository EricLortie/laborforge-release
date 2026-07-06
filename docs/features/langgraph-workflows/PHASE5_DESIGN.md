# Phase 5: Frontend Extensions - Design Document

## Overview

This phase transforms the existing `/prompt-builder` page into a comprehensive **Workflow Builder** that integrates all LaborForge components into a unified, node-based visual workflow system.

**Key Decision**: Rename `/prompt-builder` → `/workflows` to reflect expanded functionality.

---

## Architecture Strategy

### 1. **Extend, Don't Replace**
- Keep existing ReactFlow infrastructure
- Preserve current custom nodes and edges
- Add new workflow-specific node types
- Integrate with backend workflow API

### 2. **Unified Component Integration**
Surface all LaborForge "lego pieces" in the workflow builder:
- **Agents** (with instructions, system prompts)
- **Tools** (with tool prompts, configurations)
- **System Prompts** (ecosystem-level, agent-level)
- **Ecosystem Prompts** (shared templates)
- **Vector Stores** (RAG integration)
- **File Storage** (document access)
- **MCP Servers** (tool discovery)
- **Data Sources** (HTTP, database, files)
- **Control Flow** (conditionals, loops, parallel)

### 3. **Modern 2025 Best Practices**
- **TypeScript** for type safety
- **React 18** with hooks and concurrent features
- **Material-UI v5** for consistent design
- **ReactFlow 11+** for node-based UI
- **React Query** for server state management
- **Zustand** for client state management
- **Server-Sent Events** for real-time execution
- **Responsive Design** for all screen sizes

---

## Component Structure

```
frontend/src/
├── pages/
│   └── WorkflowBuilderPage.tsx          # Main page (renamed from PromptBuilderPage)
├── components/
│   └── workflows/                        # New workflow components
│       ├── WorkflowCanvas.tsx            # Main ReactFlow canvas
│       ├── NodePalette.tsx               # Drag-and-drop node library
│       ├── NodeConfigPanel.tsx           # Right-side configuration panel
│       ├── ExecutionPanel.tsx            # Bottom execution viewer
│       ├── WorkflowToolbar.tsx           # Top toolbar (save, execute, etc.)
│       ├── nodes/                        # Custom node components
│       │   ├── TriggerNodes.tsx          # Schedule, Manual, Webhook, Event
│       │   ├── AgentNodes.tsx            # AgentCall, AgentStream, MultiAgentDebate
│       │   ├── DataSourceNodes.tsx       # HTTP, Database, File, Vector, MCP
│       │   ├── TransformationNodes.tsx   # JSON, Text, Merge, Template
│       │   ├── IONodes.tsx               # FileWrite, HTTP, Email, Notification
│       │   ├── ControlFlowNodes.tsx      # Conditional, Loop, Parallel, Wait
│       │   └── SystemNodes.tsx           # TaskCreate, Log, Metrics
│       ├── config/                       # Node configuration forms
│       │   ├── AgentConfigForm.tsx       # Agent selection + instructions
│       │   ├── ToolConfigForm.tsx        # Tool selection + parameters
│       │   ├── PromptConfigForm.tsx      # Prompt template editor
│       │   ├── VectorConfigForm.tsx      # Vector store selection
│       │   └── ...                       # Config form per node type
│       └── execution/                    # Execution visualization
│           ├── ExecutionProgress.tsx     # Real-time progress bar
│           ├── NodeExecutionStatus.tsx   # Per-node status indicators
│           ├── StateInspector.tsx        # Workflow state viewer
│           └── ErrorDisplay.tsx          # Error highlighting
└── hooks/
    ├── useWorkflows.ts                   # Workflow CRUD operations
    ├── useWorkflowExecution.ts           # Execution streaming
    ├── useNodeTypes.ts                   # Node type metadata
    └── useEcosystemResources.ts          # Agents, tools, prompts, etc.
```

---

## Key Features

### 1. **Node Palette** (Left Sidebar)

**Categorized Node Library:**
```
📋 Triggers
  ├── Schedule Trigger
  ├── Manual Trigger
  ├── Webhook Trigger
  └── Event Trigger

🤖 Agents
  ├── Agent Call
  ├── Agent Stream
  └── Multi-Agent Debate

📊 Data Sources
  ├── HTTP Request
  ├── Database Query
  ├── File Read
  ├── Vector Search
  └── MCP Tool Call

🔄 Transformations
  ├── JSON Transform
  ├── Text Process
  ├── Data Merge
  └── Template Render

💾 I/O Operations
  ├── File Write
  ├── HTTP Response
  ├── Email Send
  └── Notification

🔀 Control Flow
  ├── Conditional
  ├── Loop
  ├── Parallel
  └── Wait

⚙️ System
  ├── Task Create
  ├── Log
  └── Metrics
```

**Features:**
- Drag-and-drop to canvas
- Search/filter nodes
- Node type descriptions
- Visual icons per category
- Collapsible categories

### 2. **Workflow Canvas** (Center)

**ReactFlow Integration:**
- Visual node-based editor
- Drag-and-drop node placement
- Connect nodes with edges
- Pan and zoom
- Mini-map for navigation
- Background grid
- Auto-layout options

**Node Appearance:**
- Category-specific colors
- Status indicators (pending, running, completed, failed)
- Input/output handles
- Node labels and descriptions
- Configuration preview
- Validation indicators

**Edge Features:**
- Smooth bezier curves
- Animated flow during execution
- Conditional edge labels
- Edge deletion
- Multiple edge types (data flow, control flow)

### 3. **Node Configuration Panel** (Right Sidebar)

**Dynamic Forms Based on Node Type:**

#### Agent Call Node Config:
```typescript
{
  agent_id: number;              // Dropdown: Select from ecosystem agents
  system_prompt: string;         // Text area: Override agent's system prompt
  user_message: string;          // Template: "{{state.data.input}}"
  tools: string[];               // Multi-select: Available tools
  temperature: number;           // Slider: 0.0 - 2.0
  max_tokens: number;            // Input: Max response tokens
  output_key: string;            // Input: Where to store result
}
```

#### HTTP Request Node Config:
```typescript
{
  url: string;                   // Input: "https://api.example.com/data"
  method: 'GET' | 'POST' | ...;  // Dropdown
  headers: Record<string, string>; // Key-value pairs
  body: string;                  // JSON editor
  output_key: string;            // Input: Where to store response
}
```

#### Vector Search Node Config:
```typescript
{
  vector_provider_id: number;    // Dropdown: Select vector store
  collection_name: string;       // Input: Collection to search
  query: string;                 // Template: "{{state.data.search_query}}"
  top_k: number;                 // Input: Number of results
  output_key: string;            // Input: Where to store results
}
```

**Features:**
- Real-time validation
- Template interpolation hints (`{{state.data.key}}`)
- Resource selection (agents, tools, prompts)
- JSON schema validation
- Preview of configuration
- Save/cancel buttons

### 4. **Workflow Toolbar** (Top)

**Actions:**
- **Save** - Save workflow to database
- **Execute** - Run workflow with test input
- **Validate** - Check workflow validity
- **Export** - Download as JSON
- **Import** - Load from JSON
- **Settings** - Workflow metadata (name, description, schedule)
- **History** - View past executions
- **Help** - Documentation and examples

**Workflow Metadata:**
- Name (required)
- Slug (auto-generated, editable)
- Description
- Schedule (cron expression)
- Timeout (seconds)
- Max retries
- Active/inactive toggle

### 5. **Execution Panel** (Bottom Drawer)

**Real-Time Execution Visualization:**

**Progress View:**
```
Execution #123 - Running (3/10 nodes)
[████████░░░░░░░░░░░░░░░░░░░░] 30%

✓ manual_trigger_1    (completed in 5ms)
✓ agent_call_1        (completed in 1,234ms)
⏳ http_request_1     (running...)
⏸ vector_search_1    (pending)
⏸ agent_call_2       (pending)
...
```

**State Inspector:**
```json
{
  "workflow_id": 5,
  "execution_id": 123,
  "ecosystem_id": 1,
  "data": {
    "input": "What's the weather in Halifax?",
    "agent_response": "Let me search for that...",
    "search_results": [...]
  },
  "logs": [
    "Node 'agent_call_1' started at 2025-10-04T12:34:56Z",
    "Node 'agent_call_1' completed in 1234ms"
  ],
  "errors": []
}
```

**Features:**
- Real-time SSE streaming
- Node-by-node progress
- State inspection
- Error highlighting
- Execution history
- Pause/cancel execution
- Retry failed executions

---

## Integration Points

### 1. **Ecosystem Resources API**

Fetch all available resources for the workflow builder:

```typescript
// GET /api/agents?ecosystem_id=1
interface Agent {
  id: number;
  name: string;
  slug: string;
  provider: string;
  model: string;
  system_prompt: string;
  instructions: string;
  tools: string[];
}

// GET /api/tools?ecosystem_id=1
interface Tool {
  id: string;
  name: string;
  description: string;
  category: string;
  config_schema: object;
}

// GET /api/prompts?ecosystem_id=1
interface Prompt {
  id: number;
  name: string;
  slug: string;
  content: string;
  variables: string[];
}

// GET /api/vector-db/providers?ecosystem_id=1
interface VectorProvider {
  id: number;
  name: string;
  provider_type: string;
  collections: string[];
}

// GET /api/file-storage/providers?ecosystem_id=1
interface FileProvider {
  id: number;
  name: string;
  provider_type: string;
}
```

### 2. **Workflow API Integration**

```typescript
// Create workflow
POST /api/workflows/
{
  name: "Weather Research Agent",
  slug: "weather-research-agent",
  description: "Multi-step agent workflow for weather research",
  reactflow_definition: {
    nodes: [...],
    edges: [...]
  },
  is_active: true,
  schedule_cron: null,
  timeout_seconds: 3600,
  max_retries: 3
}

// Execute workflow (SSE stream)
POST /api/workflows/5/execute
{
  input_state: {
    "location": "Halifax, NS"
  }
}

// Response: Server-Sent Events
data: {"execution_id": 123, "status": "running", "node_id": "agent_call_1", ...}
data: {"execution_id": 123, "status": "running", "node_id": "http_request_1", ...}
data: {"execution_id": 123, "status": "completed", "completed": true}
```

### 3. **State Management**

**Zustand Store:**
```typescript
interface WorkflowStore {
  // Workflow data
  currentWorkflow: LangGraphWorkflow | null;
  nodes: Node[];
  edges: Edge[];
  
  // UI state
  selectedNode: Node | null;
  isExecuting: boolean;
  executionProgress: ExecutionProgress | null;
  
  // Actions
  setWorkflow: (workflow: LangGraphWorkflow) => void;
  addNode: (node: Node) => void;
  updateNode: (id: string, data: any) => void;
  deleteNode: (id: string) => void;
  addEdge: (edge: Edge) => void;
  deleteEdge: (id: string) => void;
  selectNode: (node: Node | null) => void;
  saveWorkflow: () => Promise<void>;
  executeWorkflow: (input: any) => Promise<void>;
}
```

**React Query:**
```typescript
// Fetch workflows
const { data: workflows } = useQuery({
  queryKey: ['workflows', ecosystemId],
  queryFn: () => api.get(`/api/workflows?ecosystem_id=${ecosystemId}`)
});

// Fetch node types
const { data: nodeTypes } = useQuery({
  queryKey: ['node-types'],
  queryFn: () => api.get('/api/workflows/node-types')
});

// Fetch agents
const { data: agents } = useQuery({
  queryKey: ['agents', ecosystemId],
  queryFn: () => api.get(`/api/agents?ecosystem_id=${ecosystemId}`)
});
```

---

## User Experience Flow

### Creating a Workflow

1. **Navigate to /workflows**
   - See list of existing workflows
   - Click "Create New Workflow"

2. **Workflow Canvas Opens**
   - Empty canvas with grid background
   - Node palette on left
   - Configuration panel on right (collapsed)
   - Toolbar on top

3. **Add Nodes**
   - Drag "Manual Trigger" from palette to canvas
   - Drag "Agent Call" node to canvas
   - Drag "HTTP Request" node to canvas
   - Connect nodes with edges

4. **Configure Nodes**
   - Click "Agent Call" node
   - Configuration panel opens on right
   - Select agent from dropdown
   - Set system prompt override
   - Set user message template: `{{state.data.input}}`
   - Set output key: `agent_response`

5. **Validate Workflow**
   - Click "Validate" in toolbar
   - See validation results
   - Fix any errors

6. **Save Workflow**
   - Click "Save" in toolbar
   - Enter workflow name and description
   - Workflow saved to database

7. **Execute Workflow**
   - Click "Execute" in toolbar
   - Enter test input: `{"input": "What's the weather?"}`
   - Execution panel opens at bottom
   - Watch real-time progress
   - See final results

---

## Technical Implementation

### Node Type Definitions

```typescript
// Node type metadata from backend
interface NodeTypeMetadata {
  type: string;
  category: string;
  label: string;
  description: string;
  icon: string;
  color: string;
  config_schema: {
    [key: string]: {
      type: 'string' | 'number' | 'boolean' | 'select' | 'multiselect' | 'json';
      label: string;
      description?: string;
      required?: boolean;
      default?: any;
      options?: { label: string; value: any }[];
      placeholder?: string;
    };
  };
}

// Example: Agent Call Node
const agentCallNodeType: NodeTypeMetadata = {
  type: 'agent_call',
  category: 'agents',
  label: 'Agent Call',
  description: 'Call an AI agent with a message',
  icon: '🤖',
  color: '#2196f3',
  config_schema: {
    agent_id: {
      type: 'select',
      label: 'Agent',
      description: 'Select the agent to call',
      required: true,
      options: [] // Populated from API
    },
    user_message: {
      type: 'string',
      label: 'User Message',
      description: 'Message to send to agent (supports {{state.data.key}} interpolation)',
      required: true,
      placeholder: '{{state.data.input}}'
    },
    system_prompt_override: {
      type: 'string',
      label: 'System Prompt Override',
      description: 'Optional system prompt override',
      required: false
    },
    temperature: {
      type: 'number',
      label: 'Temperature',
      description: 'Sampling temperature (0.0 - 2.0)',
      required: false,
      default: 0.7
    },
    output_key: {
      type: 'string',
      label: 'Output Key',
      description: 'Key to store response in state.data',
      required: true,
      default: 'agent_response'
    }
  }
};
```

### Custom Node Component

```typescript
import React from 'react';
import { Handle, Position, NodeProps } from 'reactflow';
import { Box, Typography, Chip } from '@mui/material';

interface AgentCallNodeData {
  label: string;
  config: {
    agent_id?: number;
    agent_name?: string;
    user_message?: string;
    output_key?: string;
  };
  status?: 'pending' | 'running' | 'completed' | 'failed';
  executionTime?: number;
}

const AgentCallNode: React.FC<NodeProps<AgentCallNodeData>> = ({ data, selected }) => {
  const statusColors = {
    pending: '#9e9e9e',
    running: '#2196f3',
    completed: '#4caf50',
    failed: '#f44336'
  };

  return (
    <Box
      sx={{
        p: 2,
        bgcolor: 'background.paper',
        border: 2,
        borderColor: selected ? 'primary.main' : 'divider',
        borderRadius: 2,
        minWidth: 200,
        boxShadow: selected ? 4 : 1,
        '&:hover': { boxShadow: 3 }
      }}
    >
      <Handle type="target" position={Position.Top} />
      
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
        <Typography variant="h6">🤖</Typography>
        <Typography variant="subtitle1" fontWeight="bold">
          {data.label}
        </Typography>
      </Box>
      
      {data.config.agent_name && (
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
          Agent: {data.config.agent_name}
        </Typography>
      )}
      
      {data.config.user_message && (
        <Typography variant="caption" color="text.secondary" sx={{ mb: 1, display: 'block' }}>
          Message: {data.config.user_message.substring(0, 50)}...
        </Typography>
      )}
      
      {data.status && (
        <Chip
          label={data.status}
          size="small"
          sx={{
            bgcolor: statusColors[data.status],
            color: 'white',
            mt: 1
          }}
        />
      )}
      
      {data.executionTime && (
        <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.5 }}>
          {data.executionTime}ms
        </Typography>
      )}
      
      <Handle type="source" position={Position.Bottom} />
    </Box>
  );
};

export default AgentCallNode;
```

### Execution Streaming Hook

```typescript
import { useState, useEffect } from 'react';

interface ExecutionEvent {
  execution_id: number;
  status: string;
  node_id?: string;
  node_status?: string;
  event?: any;
  completed: boolean;
  error?: string;
}

export const useWorkflowExecution = (workflowId: number) => {
  const [isExecuting, setIsExecuting] = useState(false);
  const [events, setEvents] = useState<ExecutionEvent[]>([]);
  const [error, setError] = useState<string | null>(null);

  const execute = async (inputState: any) => {
    setIsExecuting(true);
    setEvents([]);
    setError(null);

    try {
      const response = await fetch(`/api/workflows/${workflowId}/execute`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${getToken()}`
        },
        body: JSON.stringify({ input_state: inputState })
      });

      const reader = response.body?.getReader();
      const decoder = new TextDecoder();

      if (!reader) throw new Error('No response body');

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        const chunk = decoder.decode(value);
        const lines = chunk.split('\n');

        for (const line of lines) {
          if (line.startsWith('data: ')) {
            const eventData = JSON.parse(line.substring(6));
            setEvents(prev => [...prev, eventData]);

            if (eventData.completed) {
              setIsExecuting(false);
              if (eventData.error) {
                setError(eventData.error);
              }
              return;
            }
          }
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Execution failed');
      setIsExecuting(false);
    }
  };

  return { execute, isExecuting, events, error };
};
```

---

## Routing Changes

### Update Routes

```typescript
// frontend/src/App.tsx

// Old route (keep for backward compatibility)
<Route path="/:slug/prompt-builder" element={<PromptBuilderPage />} />

// New route (primary)
<Route path="/:slug/workflows" element={<WorkflowBuilderPage />} />
<Route path="/:slug/workflows/:workflowId" element={<WorkflowBuilderPage />} />
```

### Navigation Updates

Update sidebar navigation to use `/workflows` instead of `/prompt-builder`.

---

## Migration Strategy

### Phase 5A: Core Infrastructure (Days 1-2)
1. Rename components and routes
2. Set up Zustand store
3. Implement React Query hooks
4. Create base workflow canvas

### Phase 5B: Node Library (Days 3-4)
1. Implement node palette
2. Create all 23 custom node components
3. Implement drag-and-drop
4. Add node type metadata

### Phase 5C: Configuration (Day 5)
1. Implement configuration panel
2. Create dynamic forms per node type
3. Add resource selection (agents, tools, etc.)
4. Implement validation

### Phase 5D: Execution (Day 6)
1. Implement execution panel
2. Add SSE streaming
3. Create state inspector
4. Add error display

### Phase 5E: Polish (Day 7)
1. Add toolbar actions
2. Implement save/load
3. Add validation
4. Polish UI/UX

---

## Success Criteria

- ✅ All 23 node types available in palette
- ✅ Drag-and-drop node placement works
- ✅ Node configuration panel functional
- ✅ Can save workflows to database
- ✅ Can execute workflows with SSE streaming
- ✅ Real-time execution visualization
- ✅ State inspection works
- ✅ Error handling and display
- ✅ Responsive design
- ✅ Integration with all ecosystem resources

---

## Next Steps

After Phase 5 completion:
- **Phase 6**: Create example workflows and templates
- **Phase 7**: System integration (scheduler, model metadata manager)

---

## Notes

- Preserve existing prompt builder functionality during migration
- Ensure backward compatibility with existing routes
- Test thoroughly with all node types
- Optimize for performance (large workflows)
- Add keyboard shortcuts for power users
- Consider accessibility (WCAG 2.1 AA)

---

**Estimated Effort**: 5-7 days  
**Priority**: High  
**Dependencies**: Phases 1-4 complete ✅

