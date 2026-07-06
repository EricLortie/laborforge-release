# MCP Admin Server - Implementation Guide

## Prerequisites

- MCP Python SDK installed (`mcp>=1.0.0` in requirements.txt)
- Phase 1 complete (CapabilityDataManager working)
- Understanding of MCP protocol concepts

## MCP Concepts

### Tools
Functions that agents can call to perform actions:
```python
@server.tool()
async def update_model_capabilities(
    provider: str,
    model: str,
    capabilities: dict,
    verification_url: str
) -> dict:
    """Update model capability data after research."""
    # Implementation here
```

### Resources
Data endpoints that agents can read:
```python
@server.resource("canonical_capabilities://{provider}/{model}")
async def get_model_capability(provider: str, model: str) -> str:
    """Get capability data for a model."""
    # Implementation here
```

### Prompts (Optional)
Pre-defined prompts for common tasks:
```python
@server.prompt("research_capabilities")
async def research_capabilities_prompt(provider: str) -> str:
    """Generate prompt for capability research."""
    return f"Research latest model capabilities for {provider}..."
```

---

## Implementation Steps

### Step 1: Create MCP Server Base

**File**: `modules/mcp_servers/admin/server.py`

```python
from mcp.server import Server
from mcp.server.stdio import stdio_server
import mcp.types as types

# Create server instance
server = Server("admin-server")

# Tool definitions go here...

# Run server
async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options()
        )

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
```

### Step 2: Implement Core Tools

#### Tool 1: `update_model_capabilities`

```python
@server.tool()
async def update_model_capabilities(
    provider: Annotated[str, "Provider name (e.g., 'gemini')"],
    model: Annotated[str, "Model name (e.g., 'gemini-1.5-flash')"],
    capabilities: Annotated[dict, "Capability data (function_calling, streaming, etc.)"],
    verification_url: Annotated[str, "URL to official documentation"],
) -> str:
    """
    Update model capability data after researching official documentation.
    
    This tool is called by the admin agent after researching a model's
    capabilities. It updates the canonical_capabilities.yaml file and
    creates an audit log entry.
    """
    try:
        from modules.providers.capability_data import get_capability_manager
        
        cap_manager = get_capability_manager()
        success = cap_manager.update_model_capability(
            provider=provider,
            model=model,
            capabilities=capabilities,
            source="agent_research",
            verification_url=verification_url
        )
        
        if success:
            return f"Successfully updated capabilities for {provider}/{model}"
        else:
            return f"Failed to update capabilities for {provider}/{model}"
            
    except Exception as e:
        return f"Error updating capabilities: {str(e)}"
```

#### Tool 2: `validate_provider_config`

```python
@server.tool()
async def validate_provider_config(
    provider: Annotated[str, "Provider name to validate"],
    ecosystem_id: Annotated[int, "Ecosystem ID (optional)"] = 1,
) -> dict:
    """
    Validate provider configuration and check for issues.
    
    Returns a report with:
    - valid: bool
    - issues: list of problems
    - warnings: list of warnings
    - recommendations: list of suggested fixes
    """
    try:
        from modules.cascading_config import CascadingConfigManager
        
        config_manager = CascadingConfigManager()
        provider_config = config_manager.get_provider_config(ecosystem_id, provider)
        
        issues = []
        warnings = []
        recommendations = []
        
        # Check if provider is configured
        if not provider_config:
            issues.append(f"Provider '{provider}' not configured")
            recommendations.append(f"Add {provider} configuration in settings")
            return {
                "valid": False,
                "issues": issues,
                "warnings": warnings,
                "recommendations": recommendations
            }
        
        # Check if API key is present
        if not provider_config.get("api_key"):
            warnings.append("No API key configured")
            recommendations.append(f"Add API key for {provider}")
        
        # Check if provider is enabled
        if not provider_config.get("is_enabled"):
            warnings.append(f"Provider {provider} is disabled")
        
        # Try to list models (health check)
        try:
            from modules.providers.factory import get_provider_client
            client = get_provider_client(provider, cfg=provider_config, ecosystem_id=ecosystem_id)
            if hasattr(client, 'list_models'):
                models = client.list_models()
                if not models:
                    warnings.append(f"Provider returned 0 models")
                else:
                    recommendations.append(f"Provider healthy: {len(models)} models available")
        except Exception as e:
            issues.append(f"Health check failed: {str(e)}")
        
        return {
            "valid": len(issues) == 0,
            "issues": issues,
            "warnings": warnings,
            "recommendations": recommendations
        }
        
    except Exception as e:
        return {
            "valid": False,
            "issues": [f"Validation error: {str(e)}"],
            "warnings": [],
            "recommendations": []
        }
```

#### Tool 3: `sync_models_from_api`

```python
@server.tool()
async def sync_models_from_api(
    provider: Annotated[str, "Provider to sync models from"],
    ecosystem_id: Annotated[int, "Ecosystem ID"] = 1,
) -> dict:
    """
    Fetch latest models from provider API and update database.
    
    Returns:
    - synced_count: number of models synced
    - new_models: list of newly discovered models
    - deprecated_models: list of models no longer available
    """
    try:
        from modules.providers.factory import get_provider_client
        from modules.cascading_config import CascadingConfigManager
        from modules.database import SessionLocal
        from modules.models import Model as ModelDB
        
        # Get provider configuration
        config_manager = CascadingConfigManager()
        provider_config = config_manager.get_provider_config(ecosystem_id, provider)
        
        if not provider_config:
            return {
                "synced_count": 0,
                "new_models": [],
                "deprecated_models": [],
                "error": f"Provider {provider} not configured"
            }
        
        # Fetch models from API
        client = get_provider_client(provider, cfg=provider_config, ecosystem_id=ecosystem_id)
        if not hasattr(client, 'list_models'):
            return {
                "synced_count": 0,
                "new_models": [],
                "deprecated_models": [],
                "error": f"Provider {provider} doesn't support model listing"
            }
        
        api_models = client.list_models()
        
        # Compare with database
        db = SessionLocal()
        try:
            db_models = db.query(ModelDB).filter(ModelDB.provider == provider).all()
            db_model_names = {m.name for m in db_models}
            api_model_names = {m['name'] for m in api_models}
            
            new_models = list(api_model_names - db_model_names)
            deprecated_models = list(db_model_names - api_model_names)
            
            # TODO: Actually sync to database (not just report)
            # For now, just return the diff
            
            return {
                "synced_count": len(api_models),
                "new_models": new_models,
                "deprecated_models": deprecated_models
            }
        finally:
            db.close()
            
    except Exception as e:
        return {
            "synced_count": 0,
            "new_models": [],
            "deprecated_models": [],
            "error": str(e)
        }
```

#### Tool 4: `audit_capability_changes`

```python
@server.tool()
async def audit_capability_changes(
    days: Annotated[int, "Number of days to look back"] = 7,
    provider: Annotated[str, "Filter by provider (optional)"] = None,
) -> dict:
    """
    Review recent capability updates and their sources.
    
    Returns audit log of all capability changes in the specified timeframe.
    """
    # TODO: Implement audit logging first
    # For now, return placeholder
    return {
        "changes": [],
        "total_count": 0,
        "date_range": {
            "start": None,
            "end": None
        },
        "note": "Audit logging not yet implemented"
    }
```

### Step 3: Implement Resource Endpoints

```python
@server.resource("canonical_capabilities://{provider}/{model}")
async def get_canonical_capability(uri: str) -> str:
    """
    Read capability data for a specific model.
    
    URI format: canonical_capabilities://gemini/gemini-1.5-flash
    """
    try:
        # Parse URI
        parts = uri.replace("canonical_capabilities://", "").split("/")
        provider = parts[0]
        model = "/".join(parts[1:])  # Handle models with slashes
        
        from modules.providers.capability_data import get_capability_manager
        
        cap_manager = get_capability_manager()
        capability_info = cap_manager.get_model_capabilities(provider, model)
        
        # Return as formatted text
        return f"""
Model: {provider}/{model}
Function Calling: {capability_info.supports_function_calling}
Streaming: {capability_info.supports_streaming}
Vision: {capability_info.supports_vision}
Audio: {capability_info.supports_audio}
Source: {capability_info.source}
Last Updated: {capability_info.last_updated or 'Unknown'}
Verification: {capability_info.verification_url or 'None'}
"""
    except Exception as e:
        return f"Error reading capability data: {str(e)}"
```

### Step 4: Server Configuration

**File**: `modules/mcp_servers/admin/config.py`

```python
from pydantic import BaseModel

class AdminServerConfig(BaseModel):
    """Configuration for MCP Admin Server"""
    
    # Server identity
    name: str = "admin-server"
    version: str = "0.1.0"
    
    # Authorization
    allowed_agents: list[str] = ["admin", "system"]  # Only these agents can access
    require_authorization: bool = True
    
    # Rate limiting
    max_requests_per_minute: int = 60
    max_updates_per_hour: int = 10
    
    # Audit logging
    enable_audit_log: bool = True
    audit_log_path: str = "data/logs/mcp_admin_audit.log"
    
    # Manual approval (future)
    require_manual_approval: bool = False
    approval_webhook_url: str = None
```

### Step 5: Integration with Agent System

**How agents will call MCP tools:**

```python
# In agent configuration (future Phase 3)
agent_config = {
    "name": "Admin Agent",
    "provider": "openai",
    "model": "gpt-4o",
    "tools": [
        "tavily_search_tool",  # For research
        "mcp://admin-server",  # MCP server connection
    ],
    "instructions": """
    You are a system administrator agent. You maintain the LaborForge
    platform by researching model capabilities and updating configuration.
    
    Available MCP Tools:
    - update_model_capabilities: Update capability data
    - validate_provider_config: Check provider health
    - sync_models_from_api: Fetch latest models
    - audit_capability_changes: Review recent updates
    """
}
```

---

## Testing

### Manual Test

```bash
# Run MCP server standalone
python -m modules.mcp_servers.admin.server

# In another terminal, use MCP client to test
# (This will be the agent in production)
```

### Integration Test

```python
# Test from Python
import asyncio
from modules.mcp_servers.admin.client import AdminServerClient

async def test_admin_server():
    async with AdminServerClient() as client:
        # Test capability update
        result = await client.call_tool(
            "update_model_capabilities",
            provider="gemini",
            model="gemini-2.0-flash",
            capabilities={
                "function_calling": True,
                "streaming": True,
                "vision": True,
                "audio": True
            },
            verification_url="https://cloud.google.com/vertex-ai/..."
        )
        print(result)

asyncio.run(test_admin_server())
```

---

## Security Considerations

1. **Authorization**: Only system agents can call admin tools
2. **Rate Limiting**: Prevent abuse (max 10 updates/hour)
3. **Audit Logging**: All operations logged with reasoning
4. **Manual Approval**: Critical updates can require human review
5. **Input Validation**: All parameters validated before execution

---

## Next Steps After Implementation

1. **Create Admin Agent** (Phase 3)
2. **Add Scheduled Tasks** (Phase 4)
3. **Expand MCP Servers** (Phase 5)
4. **Production Deployment**

---

**Status**: Ready to implement
**Owner**: Development Team
**Est. Time**: 2-3 days
