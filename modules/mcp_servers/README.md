# MCP Servers

This directory contains Model Context Protocol (MCP) server implementations that provide structured tools and resources to AI agents within the LaborForge platform.

## Overview

MCP servers extend agent capabilities by providing:
- **Tools**: Callable functions with typed parameters and structured results
- **Resources**: Readable data endpoints with URIs
- **UI Components**: Interactive HTML interfaces via MCP Apps (SEP-1865)

## Architecture

All MCP servers are built on a standardized framework that ensures consistency, reduces boilerplate, and enables MCP Apps UI support.

### Framework Components (`_framework/`)

| File | Purpose |
|------|---------|
| `base_server.py` | `BaseMCPServer` abstract class all servers inherit from |
| `decorators.py` | `@mcp_tool` decorator for defining tools with metadata |
| `ui_resources.py` | `UIResourceManager` for serving MCP Apps UI components |
| `ui_components.py` | Component registry and HTML scaffolding utilities |
| `models.py` | Pydantic models for tool requests/responses |
| `context.py` | Context extraction utilities |

### Server Structure

Each server follows this standardized structure:

```
modules/mcp_servers/{server_name}/
├── __init__.py
├── server.py           # Server class inheriting BaseMCPServer
└── ui/                 # Optional MCP Apps UI components
    ├── component-a.html
    └── component-b.html
```

### Creating a New Server

```python
# server.py
"""
My MCP Server - Core Implementation

Description of what this server does.

Implements MCP 2025-11-25 specification with:
- Tool titles for human-readable display
- Annotations for behavior hints
"""

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

class MyServer(BaseMCPServer):
    """My custom MCP server."""

    SERVER_NAME = "my-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "My custom MCP server for XYZ"

    @mcp_tool(
        name="search_items",
        title="Search Items",
        description="Search for items matching criteria",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _search_items(
        self,
        query: str,
        limit: int = 10,
        ecosystem_id: int = None,  # Injected by framework
        **kwargs
    ) -> dict:
        """Search implementation."""
        return {
            "status": "success",
            "query": query,
            "results": [],
            "total": 0,
        }

    @mcp_tool(
        name="create_item",
        title="Create Item",
        description="Create a new item",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _create_item(
        self,
        name: str,
        ecosystem_id: int = None,
        **kwargs
    ) -> dict:
        """Create implementation."""
        return {"status": "success", "item_id": 123}

    @mcp_tool(
        name="delete_item",
        title="Delete Item",
        description="Permanently delete an item",
        destructive=True,
        confirmation_required=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _delete_item(
        self,
        item_id: int,
        ecosystem_id: int = None,
        **kwargs
    ) -> dict:
        """Delete implementation."""
        return {"status": "success", "deleted": True}
```

```python
```

### The `@mcp_tool` Decorator

The decorator captures metadata for tool definitions following the MCP 2025-11-25 specification:

```python
from modules.mcp_servers._framework import mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

@mcp_tool(
    name="tool_name",              # Tool identifier (defaults to function name)
    title="Human Readable Name",   # Display name for UI (MCP 2025-11-25)
    description="What it does",    # Human-readable description

    # MCP 2025-11-25 Annotations (behavior hints for clients)
    read_only=True,                # Tool only reads data, no side effects
    cacheable=True,                # Results can be cached
    idempotent=True,               # Multiple calls produce same result
    destructive=True,              # Tool modifies/deletes data
    confirmation_required=True,    # Client should confirm before calling
    progress=True,                 # Tool reports progress during execution
    estimated_duration=DurationEstimate.FAST,  # INSTANT, FAST, MODERATE, SLOW, LONG

    # Output validation
    output_schema={...},           # JSON Schema for validating output

    # Other options
    ui_resource="ui://...",        # MCP Apps UI component URI
    action_cost=1,                 # Cost units for rate limiting
)
async def _tool_name(self, **kwargs) -> dict:
    ...
```

### Annotation Guidelines

**When to use each annotation:**

| Annotation | Use When |
|------------|----------|
| `read_only=True` | Tool only queries/reads data (GET operations) |
| `cacheable=True` | Results don't change frequently, safe to cache |
| `idempotent=True` | Calling multiple times has same effect as once |
| `destructive=True` | Tool deletes or significantly modifies data |
| `confirmation_required=True` | User should confirm before execution |
| `progress=True` | Long-running tools that report incremental progress |

**Duration estimates:**

| Estimate | Description | Example Tools |
|----------|-------------|---------------|
| `INSTANT` | < 1 second | health_check |
| `FAST` | 1-5 seconds | list, get, simple queries |
| `MODERATE` | 5-30 seconds | search, create, API calls |
| `SLOW` | 30s - 5 min | report generation, imports |
| `LONG` | 5+ minutes | simulations, batch processing |

**Output schemas:**

```python
@mcp_tool(
    name="search",
    title="Search Documents",
    description="Search for documents",
    output_schema={
        "type": "object",
        "properties": {
            "status": {"type": "string", "enum": ["success", "error"]},
            "results": {"type": "array"},
            "total": {"type": "integer"},
        },
        "required": ["status"]
    },
    read_only=True,
    cacheable=True,
)
async def _search(self, query: str, **kwargs) -> dict:
    ...
```

### Annotation Presets

For common patterns, use the annotation presets:

```python
from modules.mcp_servers._framework.annotations import (
    ANNOTATIONS_READ_ONLY,     # read_only, idempotent, cacheable
    ANNOTATIONS_DESTRUCTIVE,   # destructive, confirmationRequired
    ANNOTATIONS_LONG_RUNNING,  # progress=True, estimatedDuration=SLOW
)

@mcp_tool(
    name="search",
    title="Search",
    description="...",
    annotations=ANNOTATIONS_READ_ONLY,
)
async def _search(self, **kwargs) -> dict:
    ...
```

When `ui_resource` is specified, tool definitions include `_meta.ui.resourceUri` for client UI rendering.

## Available Servers

| Server | Tools | Description | UI Components |
|--------|-------|-------------|---------------|
| `admin` | 52 | Platform administration and system management | - |
| `analytics` | 7 | Usage metrics and analytics | dashboard, activity-feed |
| `calendar` | 11 | Calendar and event management | - |
| `collaboration` | 5 | Team collaboration features | - |
| `communication` | 6 | Messaging and notifications | - |
| `content` | 12 | Document and content management | document-card, content-list |
| `discovery` | 8 | Platform discovery and search | ecosystem-card, search-results |
| `federation` | 10 | Cross-instance federation | - |
| `human_interaction` | 7 | Human-in-the-loop interactions | profile-card, interaction-panel |
| `media` | 8 | Media processing and generation | media-gallery, image-preview |
| `memory` | 5 | Agent memory operations | memory-browser |
| `ontology` | 28 | Knowledge graph and ontology | - |
| `projects` | 19 | Project and issue management | - |
| `search` | 4 | Search operations | search-results |
| `social` | 25 | Social features (posts, reactions) | - |
| `terminal` | 7 | Secure command execution | - |
| `vector` | 17 | Vector database and RAG | - |
| `workflow` | 9 | Workflow execution | workflow-status |

## MCP Apps UI Support

MCP Apps (SEP-1865) enables tools to return interactive HTML interfaces instead of just JSON data.

### How It Works

1. **Tool declares UI**: Use `ui_resource` parameter in `@mcp_tool` decorator
2. **Client requests UI**: Tool result includes `_meta.ui.resourceUri`
3. **Client fetches component**: GET `/resources/read?uri=ui://server/component`
4. **SDK injection**: HTML component receives `window.mcpApp` SDK for communication

### UI Component Structure

```html
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Component Title</title>
    <meta name="mcp:name" content="Component Name">
    <meta name="mcp:description" content="What this component displays">
    <style>
        /* Component styles - use CSS variables for theming */
        .my-component { ... }
    </style>
</head>
<body>
    <div class="my-component mcp-card" id="container">
        <div class="mcp-loading" id="loading">
            <div class="mcp-spinner"></div>
        </div>
    </div>

    <script>
        const container = document.getElementById('container');
        const loading = document.getElementById('loading');

        function render(data) {
            loading.style.display = 'none';
            // Render data to container
        }

        // SDK provides: connect(), getData(), ontoolresult, updateModelContext()
        window.mcpApp.ontoolresult = render;
        window.mcpApp.connect().then(() => {
            const data = window.mcpApp.getData();
            if (data) render(data);
        });
    </script>
</body>
</html>
```

### CSS Variables for Theming

Components should use these CSS variables for consistent theming:

```css
/* Colors */
--mcp-bg-primary, --mcp-bg-secondary, --mcp-bg-tertiary
--mcp-text-primary, --mcp-text-secondary
--mcp-accent, --mcp-success, --mcp-warning, --mcp-error

/* Layout */
--mcp-radius, --mcp-shadow

/* Typography */
--mcp-font-family
```

### SDK Methods

The injected `window.mcpApp` object provides:

| Method | Description |
|--------|-------------|
| `connect()` | Initialize connection, returns Promise |
| `getData()` | Get current tool result data |
| `ontoolresult` | Callback for new tool results |
| `updateModelContext(content)` | Send user actions back to model |

### Creating UI Components

Use the scaffolding utility to create new components:

```python
from modules.mcp_servers._framework.ui_components import scaffold_ui_component

scaffold_ui_component(
    server_name="my-server",
    component_name="my-viewer",
    title="My Viewer",
    description="Displays my data",
)
# Creates: modules/mcp_servers/my-server/ui/my-viewer.html
```

## Server Registration

Servers are registered in `imports/system/mcp_server_definitions.yaml`:

```yaml
mcp_servers:
  - name: my-server
    description: My custom MCP server
    module_path: modules.mcp_servers.my_server.mcp_server
    health_endpoint: /health
    tools_endpoint: /tools/list
    call_endpoint: /tools/call
    resources_endpoint: /resources/list
    resource_read_endpoint: /resources/read
```

## Testing

### Unit Tests

```bash
# Test framework components
docker exec laborforge-dev-api-1 pytest tests/unit/mcp_servers/test_framework.py -v

# Test MCP Apps integration
docker exec laborforge-dev-api-1 pytest tests/unit/mcp_servers/test_mcp_apps.py -v

# Test specific server
docker exec laborforge-dev-api-1 pytest tests/unit/mcp_servers/test_{server}_server.py -v
```

### Integration Tests

```bash
# Test all servers load and respond
docker exec laborforge-dev-api-1 pytest tests/integration/mcp/ -v
```

## Security Considerations

- Tool access is controlled via agent permissions in the database
- The `admin` server uses `secure_context=True` for header-only context extraction
- Write operations are logged and auditable
- API keys and credentials are never exposed through MCP tools
- UI components run in sandboxed iframes with controlled postMessage communication

## See Also

- [MCP Server Definitions](../../imports/system/mcp_server_definitions.yaml)
- [MCP Client Manager](../mcp/client_manager.py)
- [MCP Tool Execution](../mcp/tool_execution.py)
- [MCP Apps Specification (SEP-1865)](https://spec.modelcontextprotocol.io/apps/)
