# Prompt Builder API

## Overview

The Prompt Builder API provides comprehensive functionality for creating, managing, and executing visual prompt graphs. This module enables users to build complex prompt workflows using a visual graph interface, with support for dynamic prompt assembly, variable management, and graph execution.

## Key Features

- **Visual Graph Management**: Create and manage ReactFlow-based prompt graphs
- **Graph Execution**: Execute prompt graphs with real-time streaming
- **Variable Management**: Dynamic variable definitions and substitution
- **Template System**: Reusable prompt templates and components
- **Multi-Tenant Support**: Ecosystem-isolated prompt graphs
- **Version Control**: Graph versioning and history tracking
- **Tool Integration**: Integration with agent tools and capabilities

## API Endpoints

### Graph Management

#### `POST /prompt-builder/graphs`
Create a new prompt graph.

**Request Body:**
```json
{
  "name": "Customer Support Flow",
  "description": "Automated customer support prompt flow",
  "graph_data": {
    "nodes": [
      {
        "id": "start",
        "type": "start",
        "data": {"label": "Start"}
      },
      {
        "id": "greeting",
        "type": "prompt",
        "data": {
          "label": "Greeting",
          "content": "Hello! How can I help you today?"
        }
      }
    ],
    "edges": [
      {
        "id": "e1",
        "source": "start",
        "target": "greeting"
      }
    ]
  },
  "graph_schema": {
    "version": "1.0",
    "node_types": ["start", "prompt", "condition", "end"]
  },
  "execution_config": {
    "timeout": 30,
    "retries": 3
  },
  "variable_definitions": {
    "customer_name": {
      "type": "string",
      "default": "Valued Customer"
    }
  },
  "ecosystem_id": 1,
  "is_template": false,
  "is_public": false,
  "tags": ["support", "automation"]
}
```

**Response:**
```json
{
  "id": "graph_12345",
  "name": "Customer Support Flow",
  "description": "Automated customer support prompt flow",
  "version": "1.0",
  "status": "draft",
  "created_at": "2024-01-01T10:00:00Z",
  "updated_at": "2024-01-01T10:00:00Z",
  "ecosystem_id": 1,
  "is_template": false,
  "is_public": false,
  "tags": ["support", "automation"]
}
```

#### `GET /prompt-builder/graphs`
List prompt graphs with filtering and pagination.

**Query Parameters:**
- `ecosystem_id` (int, optional): Filter by ecosystem
- `is_template` (bool, optional): Filter by template status
- `is_public` (bool, optional): Filter by public status
- `tags` (str, optional): Filter by tags (comma-separated)
- `page` (int, default=1): Page number
- `page_size` (int, default=20): Items per page

**Response:**
```json
{
  "graphs": [
    {
      "id": "graph_12345",
      "name": "Customer Support Flow",
      "description": "Automated customer support prompt flow",
      "version": "1.0",
      "status": "active",
      "created_at": "2024-01-01T10:00:00Z",
      "updated_at": "2024-01-01T10:00:00Z",
      "ecosystem_id": 1,
      "is_template": false,
      "is_public": false,
      "tags": ["support", "automation"]
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20,
  "total_pages": 1
}
```

#### `GET /prompt-builder/graphs/{graph_id}`
Get detailed information about a specific prompt graph.

**Parameters:**
- `graph_id` (path): Unique identifier for the graph

**Response:**
```json
{
  "id": "graph_12345",
  "name": "Customer Support Flow",
  "description": "Automated customer support prompt flow",
  "graph_data": {
    "nodes": [...],
    "edges": [...]
  },
  "graph_schema": {
    "version": "1.0",
    "node_types": ["start", "prompt", "condition", "end"]
  },
  "execution_config": {
    "timeout": 30,
    "retries": 3
  },
  "variable_definitions": {
    "customer_name": {
      "type": "string",
      "default": "Valued Customer"
    }
  },
  "tool_mappings": {
    "web_search": "search_tool",
    "calculator": "math_tool"
  },
  "version": "1.0",
  "status": "active",
  "created_at": "2024-01-01T10:00:00Z",
  "updated_at": "2024-01-01T10:00:00Z",
  "ecosystem_id": 1,
  "is_template": false,
  "is_public": false,
  "tags": ["support", "automation"]
}
```

#### `PUT /prompt-builder/graphs/{graph_id}`
Update an existing prompt graph.

**Parameters:**
- `graph_id` (path): Unique identifier for the graph

**Request Body:**
```json
{
  "name": "Updated Customer Support Flow",
  "description": "Enhanced customer support prompt flow",
  "graph_data": {
    "nodes": [...],
    "edges": [...]
  },
  "status": "active"
}
```

#### `DELETE /prompt-builder/graphs/{graph_id}`
Delete a prompt graph.

**Parameters:**
- `graph_id` (path): Unique identifier for the graph

**Response:**
```json
{
  "success": true,
  "message": "Graph deleted successfully"
}
```

### Graph Execution

#### `POST /prompt-builder/graphs/{graph_id}/execute`
Execute a prompt graph with streaming response.

**Parameters:**
- `graph_id` (path): Unique identifier for the graph

**Request Body:**
```json
{
  "variables": {
    "customer_name": "John Doe",
    "issue_type": "billing"
  },
  "context": {
    "conversation_id": "conv_123",
    "user_id": "user_456"
  },
  "execution_options": {
    "stream": true,
    "timeout": 30
  }
}
```

**Response:** Streaming response with execution results
```
data: {"type": "start", "node_id": "start", "timestamp": "2024-01-01T10:00:00Z"}

data: {"type": "node_execution", "node_id": "greeting", "result": "Hello John Doe! How can I help you today?", "timestamp": "2024-01-01T10:00:01Z"}

data: {"type": "complete", "final_result": "Hello John Doe! How can I help you today?", "execution_time": 1.5, "timestamp": "2024-01-01T10:00:02Z"}
```

#### `GET /prompt-builder/graphs/{graph_id}/executions`
Get execution history for a prompt graph.

**Parameters:**
- `graph_id` (path): Unique identifier for the graph

**Query Parameters:**
- `limit` (int, default=20): Number of executions to return
- `offset` (int, default=0): Pagination offset

**Response:**
```json
{
  "executions": [
    {
      "id": "exec_12345",
      "graph_id": "graph_12345",
      "status": "completed",
      "started_at": "2024-01-01T10:00:00Z",
      "completed_at": "2024-01-01T10:00:02Z",
      "execution_time": 1.5,
      "variables": {
        "customer_name": "John Doe",
        "issue_type": "billing"
      },
      "result": "Hello John Doe! How can I help you today?"
    }
  ],
  "total": 1,
  "limit": 20,
  "offset": 0
}
```

### Template Management

#### `GET /prompt-builder/templates`
Get available prompt graph templates.

**Response:**
```json
{
  "templates": [
    {
      "id": "template_123",
      "name": "Customer Support Template",
      "description": "Basic customer support flow template",
      "category": "support",
      "tags": ["support", "template"],
      "graph_data": {...},
      "variable_definitions": {...}
    }
  ]
}
```

#### `POST /prompt-builder/graphs/{graph_id}/create-from-template`
Create a new graph from a template.

**Parameters:**
- `graph_id` (path): Template graph ID

**Request Body:**
```json
{
  "name": "My Customer Support Flow",
  "description": "Customized customer support flow",
  "variables": {
    "company_name": "My Company",
    "support_hours": "24/7"
  }
}
```

## Data Models

### PromptGraphCreate
Request model for creating a new prompt graph.

**Fields:**
- `name` (str): Graph name
- `description` (Optional[str]): Graph description
- `graph_data` (Dict[str, Any]): ReactFlow nodes and edges
- `graph_schema` (Optional[Dict[str, Any]]): Graph schema definition
- `version` (str): Graph version
- `execution_config` (Optional[Dict[str, Any]]): Execution configuration
- `tool_mappings` (Optional[Dict[str, Any]]): Tool mappings
- `variable_definitions` (Optional[Dict[str, Any]]): Variable definitions
- `ecosystem_id` (Optional[int]): Associated ecosystem
- `agent_id` (Optional[int]): Associated agent
- `is_template` (bool): Whether this is a template
- `is_public` (bool): Whether this is public
- `tags` (Optional[List[str]]): Graph tags

### PromptGraphUpdate
Request model for updating a prompt graph.

**Fields:**
- `name` (Optional[str]): Updated name
- `description` (Optional[str]): Updated description
- `graph_data` (Optional[Dict[str, Any]]): Updated graph data
- `graph_schema` (Optional[Dict[str, Any]]): Updated schema
- `execution_config` (Optional[Dict[str, Any]]): Updated execution config
- `tool_mappings` (Optional[Dict[str, Any]]): Updated tool mappings
- `variable_definitions` (Optional[Dict[str, Any]]): Updated variables
- `status` (Optional[str]): Updated status
- `is_template` (Optional[bool]): Updated template status
- `is_public` (Optional[bool]): Updated public status
- `tags` (Optional[List[str]]): Updated tags

### GraphExecutionRequest
Request model for executing a prompt graph.

**Fields:**
- `variables` (Optional[Dict[str, Any]]): Execution variables
- `context` (Optional[Dict[str, Any]]): Execution context
- `execution_options` (Optional[Dict[str, Any]]): Execution options

## Graph Node Types

### Start Node
- **Type**: `start`
- **Purpose**: Entry point for graph execution
- **Data**: No additional data required

### Prompt Node
- **Type**: `prompt`
- **Purpose**: Generate or process prompts
- **Data**: 
  - `content`: Prompt content
  - `variables`: Variable references
  - `format`: Output format

### Condition Node
- **Type**: `condition`
- **Purpose**: Conditional logic and branching
- **Data**:
  - `condition`: Condition expression
  - `true_path`: Path for true condition
  - `false_path`: Path for false condition

### Tool Node
- **Type**: `tool`
- **Purpose**: Execute tools and functions
- **Data**:
  - `tool_name`: Name of the tool
  - `parameters`: Tool parameters
  - `output_mapping`: Output variable mapping

### End Node
- **Type**: `end`
- **Purpose**: End point for graph execution
- **Data**:
  - `result`: Final result
  - `format`: Output format

## Usage Examples

### Create a Simple Prompt Graph
```python
import requests

# Create a basic greeting flow
graph_data = {
    "name": "Greeting Flow",
    "description": "Simple greeting prompt flow",
    "graph_data": {
        "nodes": [
            {
                "id": "start",
                "type": "start",
                "data": {"label": "Start"}
            },
            {
                "id": "greeting",
                "type": "prompt",
                "data": {
                    "label": "Greeting",
                    "content": "Hello {{name}}! Welcome to our service."
                }
            },
            {
                "id": "end",
                "type": "end",
                "data": {"label": "End"}
            }
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "greeting"},
            {"id": "e2", "source": "greeting", "target": "end"}
        ]
    },
    "variable_definitions": {
        "name": {
            "type": "string",
            "default": "User"
        }
    }
}

response = requests.post("/prompt-builder/graphs", json=graph_data)
graph = response.json()
print(f"Created graph: {graph['id']}")
```

### Execute a Prompt Graph
```python
import requests

# Execute the graph with variables
execution_data = {
    "variables": {
        "name": "John Doe"
    },
    "execution_options": {
        "stream": True
    }
}

response = requests.post(f"/prompt-builder/graphs/{graph_id}/execute", 
                        json=execution_data, stream=True)

for line in response.iter_lines():
    if line:
        data = json.loads(line.decode('utf-8').replace('data: ', ''))
        print(f"Execution: {data}")
```

### List and Filter Graphs
```python
import requests

# List graphs with filtering
response = requests.get("/prompt-builder/graphs", params={
    "is_template": False,
    "tags": "support,automation",
    "page": 1,
    "page_size": 10
})

graphs = response.json()
for graph in graphs['graphs']:
    print(f"Graph: {graph['name']} - {graph['description']}")
```

## Security and Access Control

### Authentication
- All endpoints require valid user authentication
- Users must be authenticated to create, modify, or execute graphs

### Authorization
- Users can only access graphs in their ecosystem
- Public graphs are accessible to all authenticated users
- Template graphs are accessible based on ecosystem permissions

### Ecosystem Isolation
- Graphs are isolated by ecosystem
- Users cannot access graphs from other ecosystems
- Execution context includes ecosystem-specific settings

## Error Handling

### Common Error Scenarios

**Graph Not Found:**
```json
{
  "detail": "Graph not found"
}
```

**Invalid Graph Data:**
```json
{
  "detail": "Invalid graph data",
  "errors": [
    "Missing required node type: start",
    "Invalid edge connection"
  ]
}
```

**Execution Failed:**
```json
{
  "detail": "Graph execution failed",
  "error": "Timeout exceeded",
  "node_id": "prompt_1"
}
```

## Dependencies

- `modules.api.auth.current_active_user`: Authentication dependency
- `modules.database.get_db`: Database session dependency
- `modules.models.PromptGraph`: Prompt graph model
- `modules.models.PromptGraphExecution`: Execution model
- `modules.models.User`: User model
- `modules.models.Ecosystem`: Ecosystem model
- `modules.models.Agent`: Agent model
- `modules.agents.factory.UnifiedAgentFactory`: Agent factory for execution
