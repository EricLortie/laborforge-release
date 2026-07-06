# Adding MCP Servers

**Audience:** Operator + contributor  
**Status:** Shipped reference — **prefer MCP server packages** (`imports/packages/mcp_servers/`) over inline `modules/mcp_servers/` for new work  
**Part of:** [Platform Extension Guide](../PLATFORM_EXTENSION_GUIDE.md) hub  

## Package-first (recommended)

1. Create `imports/packages/mcp_servers/{name}/manifest.json` (signed package).
2. Register in `imports/packages/platform/system/mcp_server_registry.yaml` if platform-scoped.
3. Add compose profile in manifest when a sidecar container is required.
4. Assign to ecosystems/jobs via package install or ecosystem YAML.

See [IMPORT_PACKAGE_SYSTEM.md](../../architecture/IMPORT_PACKAGE_SYSTEM.md) and [MCP_SERVER_INTEGRATION.md](../../architecture/MCP_SERVER_INTEGRATION.md).

---

## Inline server implementation (legacy / platform core)

MCP servers provide tools that agents can discover and use. This is the **preferred way to add new tools**.

### Why MCP?

- **Standardized Discovery**: Agents automatically discover available tools
- **Third-Party Integration**: External MCP servers work seamlessly
- **Consistent Interface**: All tools follow the same protocol
- **Permission Management**: Fine-grained access control per agent

### Step-by-Step: Adding an MCP Server

1. **Create the server implementation** at `modules/mcp_servers/{name}/server.py`:

```python
# modules/mcp_servers/myserver/server.py
from typing import Dict, Any, Optional, List
import logging

logger = logging.getLogger(__name__)

class MyServer:
    """Custom MCP Server for specific functionality."""

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config or {}
        self.name = self.config.get("name", "my-server")
        self.version = "0.1.0"

        # Tool registry
        self.tools = {}
        self._register_tools()

    def _register_tools(self):
        """Register all available tools."""
        self.tools = {
            "my_tool_name": self.my_tool_name,
            "another_tool": self.another_tool,
        }

    async def my_tool_name(
        self,
        required_param: str,
        optional_param: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Tool description for agent discovery.

        Args:
            required_param: Description of this parameter
            optional_param: Description of optional parameter

        Returns:
            Dict with results
        """
        try:
            # Implementation
            result = do_something(required_param)

            return {
                "success": True,
                "data": result,
                "message": f"Processed {required_param}"
            }
        except Exception as e:
            logger.error(f"my_tool_name failed: {e}")
            return {
                "success": False,
                "error": str(e)
            }

    async def list_tools(self) -> List[Dict[str, Any]]:
        """List available tools for MCP discovery."""
        return [
            {
                "name": "my_tool_name",
                "description": "Does something useful",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "required_param": {
                            "type": "string",
                            "description": "The required parameter"
                        },
                        "optional_param": {
                            "type": "string",
                            "description": "Optional parameter"
                        }
                    },
                    "required": ["required_param"]
                }
            }
        ]

    async def call_tool(self, name: str, arguments: Dict[str, Any]) -> Any:
        """Execute a tool by name."""
        if name not in self.tools:
            raise ValueError(f"Unknown tool: {name}")

        return await self.tools[name](**arguments)
```

2. **Register in MCP server registry** at `imports/packages/platform/system/mcp_server_registry.yaml`:

```yaml
mcp_servers:
  myserver:
    display_name: "My Custom Server"
    description: "Provides specific functionality for agents"
    transport_type: "sse"
    scope: "platform"  # or "ecosystem" for ecosystem-specific
    is_official: false
    is_internal: true

    required_secrets:
      - "MY_API_KEY"  # Secrets this server needs

    config_schema:
      type: "object"
      properties:
        api_endpoint:
          type: "string"
          description: "API endpoint URL"
      required: []

    default_permissions:
      permission_level: "user"  # or "admin"
      rate_limit_per_minute: 60

    capability_metadata:
      type: "custom_capability"
      capabilities:
        feature_one: true
        feature_two: true

    mcp_connection:
      url: "http://mcp-myserver:8080/mcp/"
      transport: "sse"
      timeout: 30

    mcp_tools:
      - name: "my_tool_name"
        description: "Does something useful"
        required_params:
          - "required_param"
        returns: "result_object"

      - name: "another_tool"
        description: "Another capability"
        required_params: []
        returns: "data_object"
```

3. **Add Docker service** (if running as separate container) in `docker/docker-compose.dev.yml`:

```yaml
services:
  mcp-myserver:
    build:
      context: ..
      dockerfile: docker/Dockerfile.mcp-myserver
    environment:
      - MY_API_KEY=${MY_API_KEY}
    networks:
      - laborforge
```

4. **Grant agent access** via `AgentMCPPermission` or YAML:

```yaml
# In agent definition
mcp_permissions:
  - server: myserver
    tools:
      - my_tool_name
      - another_tool
```

---
