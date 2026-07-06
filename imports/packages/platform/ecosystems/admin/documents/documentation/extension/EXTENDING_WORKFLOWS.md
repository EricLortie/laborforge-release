# 3. Adding Workflow Nodes

**Audience:** Operator + contributor  
**Status:** Shipped reference (verify paths against IMPORT_PACKAGE_SYSTEM.md)  
**Part of:** [Platform Extension Guide](../PLATFORM_EXTENSION_GUIDE.md) hub  

## 3. Adding Workflow Nodes

Workflow nodes are building blocks for automated pipelines.

### Base Class

**Location**: `modules/workflows/nodes/base.py`

```python
from abc import ABC, abstractmethod
from typing import Dict, Any, Union
from langgraph.types import Command

class WorkflowNode(ABC):
    """Base class for all workflow nodes."""

    def __init__(
        self,
        node_id: str,
        node_type: str,
        config: Dict[str, Any],
        label: str = None
    ):
        self.node_id = node_id
        self.node_type = node_type
        self.config = config
        self.label = label or node_id

    @abstractmethod
    async def execute(self, state: WorkflowState) -> Union[Dict[str, Any], Command]:
        """
        Execute node logic.

        Returns:
            Dict[str, Any]: State updates to merge
            Command: Explicit routing instruction (LangGraph v0.6+)
        """
        pass

    def _get_config_value(self, key: str, required: bool = False, default: Any = None):
        """Get config value with optional requirement check."""
        value = self.config.get(key, default)
        if required and value is None:
            raise NodeExecutionError(self.node_id, f"Missing required config: {key}")
        return value

    def _interpolate(self, template: str, state: WorkflowState) -> str:
        """Interpolate {{state.key}} placeholders in template."""
        # Uses Jinja2 sandboxed environment
        pass
```

### Step-by-Step: Adding a New Node

1. **Create node class** at `modules/workflows/nodes/{category}.py`:

```python
# modules/workflows/nodes/custom.py
from typing import Dict, Any
from modules.workflows.nodes.base import WorkflowNode, NodeExecutionError
from modules.workflows.state import WorkflowState

class MyCustomNode(WorkflowNode):
    """
    Custom node that does something specific.

    Config:
        input_key: State key containing input data
        option_a: Configuration option A
        output_key: Key to store results (default: "custom_result")

    Output State:
        <output_key>: The processed result
        custom_metadata: Execution metadata
    """

    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "my_custom", config, label)

    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        # Get configuration
        input_key = self._get_config_value("input_key", required=True)
        option_a = self._get_config_value("option_a", default="default_value")
        output_key = self._get_config_value("output_key", default="custom_result")

        # Get input from state
        input_data = state.state.get(input_key)
        if not input_data:
            raise NodeExecutionError(
                self.node_id,
                f"Input key '{input_key}' not found in state"
            )

        # Process
        try:
            result = await self._process(input_data, option_a)

            return {
                "state": {
                    output_key: result,
                    "custom_metadata": {
                        "input_key": input_key,
                        "option_a": option_a,
                        "success": True
                    }
                },
                "logs": [f"Custom node processed {len(input_data)} items"]
            }
        except Exception as e:
            raise NodeExecutionError(
                self.node_id,
                f"Processing failed: {str(e)}",
                original_error=e
            )

    async def _process(self, data: Any, option: str) -> Any:
        """Internal processing logic."""
        # Implementation here
        pass
```

2. **Register in node registry** at `modules/workflows/nodes/__init__.py`:

```python
from modules.workflows.nodes.custom import MyCustomNode

NODE_REGISTRY = {
    # ... existing nodes
    "my_custom": {
        "class": MyCustomNode,
        "category": "custom",
        "description": "Custom processing node",
        "config_schema": {
            "input_key": {"type": "string", "required": True},
            "option_a": {"type": "string", "default": "default_value"},
            "output_key": {"type": "string", "default": "custom_result"}
        }
    }
}
```

3. **Use in workflow YAML** at `imports/packages/platform/system/workflows.yaml`:

```yaml
workflows:
  my-custom-workflow:
    name: My Custom Workflow
    slug: my-custom-workflow
    description: Workflow using custom node
    is_active: true

    reactflow_definition:
      nodes:
        - id: trigger_1
          type: manual_trigger
          position: {x: 100, y: 200}
          data:
            label: Start
            config:
              input_schema:
                data: string

        - id: custom_1
          type: my_custom
          position: {x: 400, y: 200}
          data:
            label: Custom Processing
            config:
              input_key: "{{state.data}}"
              option_a: "configured_value"
              output_key: "processed_result"

        - id: log_1
          type: log
          position: {x: 700, y: 200}
          data:
            label: Log Result
            config:
              message: "Processing complete"
              level: info

      edges:
        - id: e1
          source: trigger_1
          target: custom_1
        - id: e2
          source: custom_1
          target: log_1
```

### 3.6 Triggering Workflows via MCP

Agents can discover and execute workflows using MCP tools from the Workflow server.

**Available MCP Tools**:

1. **list_available_workflows** - Discover available workflows
   ```python
   # Arguments
   category: str = None      # Filter: "standard", "multi_agent", "automation"
   include_system: bool = True  # Include system workflows from Admin ecosystem

   # Returns
   {
     "success": true,
     "workflows": [
       {
         "id": 1,
         "name": "Generate Ecosystem Branding",
         "slug": "generate-ecosystem-branding",
         "description": "...",
         "category": "standard",
         "is_system": true,
         "input_schema": {...},
         "has_required_inputs": true,
         "required_input_fields": ["ecosystem_id"]
       }
     ],
     "total_count": 5
   }
   ```

2. **trigger_workflow** - Execute a workflow
   ```python
   # Arguments
   workflow_slug: str = None        # The workflow slug (e.g., "generate-ecosystem-branding")
   workflow_id: int = None          # Alternative: workflow ID
   input_data: dict = None          # Input data matching workflow's input_schema
   wait_for_completion: bool = False  # If True, blocks until complete

   # Returns (async mode)
   {
     "success": true,
     "execution_id": 42,
     "workflow_name": "Generate Ecosystem Branding",
     "status": "pending",
     "message": "Workflow triggered. Use get_workflow_execution_status to check progress."
   }

   # Returns (sync mode - wait_for_completion=True)
   {
     "success": true,
     "execution_id": 42,
     "status": "completed",
     "output": {...}  # Workflow output
   }
   ```

3. **get_workflow_execution_status** - Check execution progress
   ```python
   # Arguments
   execution_id: int  # From trigger_workflow response

   # Returns
   {
     "success": true,
     "execution_id": 42,
     "workflow_name": "Generate Ecosystem Branding",
     "status": "completed",  # pending, running, completed, failed
     "started_at": "2024-01-15T10:30:00Z",
     "completed_at": "2024-01-15T10:31:00Z",
     "duration_ms": 60000,
     "output_state": {...}
   }
   ```

**Workflow Accessibility Rules**:
- Agents can trigger workflows in their own ecosystem
- System workflows (`is_system=True`, `is_public=True`) from Admin ecosystem are available to all agents
- Workflow input is validated against `input_schema` before execution

**Example: Agent triggering document processing**:
```
Agent: I need to process this document through the pipeline.

1. Agent calls list_available_workflows(category="standard")
2. Finds "document-processing-pipeline" workflow
3. Agent calls trigger_workflow(
     workflow_slug="document-processing-pipeline",
     input_data={"content_id": 123, "processing_type": "full"}
   )
4. Agent receives execution_id=42
5. Agent calls get_workflow_execution_status(execution_id=42)
6. Checks until status="completed" or "failed"
```

---
