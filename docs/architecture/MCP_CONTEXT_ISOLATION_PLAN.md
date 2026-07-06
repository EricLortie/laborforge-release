# MCP Context Isolation: Long-Term Architecture Plan

## Implementation Status

| Phase | Status | Description |
|-------|--------|-------------|
| **Phase 1.1** | ✅ Complete | Created `modules/mcp/constants.py` with CONTEXT_PARAMETERS, MCPScopes, RateLimitTier |
| **Phase 1.2** | ✅ Complete | Updated `mcp_entrypoint.py` to use centralized constants |
| **Phase 1.3** | ✅ Complete | Updated `decorators.py` to filter context params from schema |
| **Phase 2** | ✅ Complete | Updated MCPToolWrapper to filter context from args_schema |
| **Phase 3.1** | ✅ Complete | Enhanced MCPContext with access control fields |
| **Phase 3.2** | ✅ Complete | Added scope validation to mcp_tool decorator |
| **Phase 4.1** | ✅ Complete | Created OAuth resource server module (`modules/mcp/oauth.py`) |
| **Phase 4.2** | ✅ Complete | Created API key authentication module (`modules/mcp/api_keys.py`) |
| **Phase 4.3** | ✅ Complete | Created ExternalAgentRegistration model + migration |
| **Phase 4.4** | ✅ Complete | Created Protected Resource Metadata endpoint (`modules/mcp/protected_resource_metadata.py`) |
| **Phase 4.5** | ✅ Complete | Created unified auth middleware (`modules/mcp/auth_middleware.py`) |
| **Phase 4.6** | ✅ Complete | Created rate limiting service (`modules/mcp/rate_limiter.py`) |

### New Files Created

- `modules/mcp/constants.py` - Context parameters, OAuth scopes, rate limit tiers
- `modules/mcp/oauth.py` - OAuth 2.1 Bearer token validation
- `modules/mcp/api_keys.py` - API key generation and validation
- `modules/mcp/protected_resource_metadata.py` - MCP authorization discovery
- `modules/mcp/auth_middleware.py` - Unified authentication middleware
- `modules/mcp/rate_limiter.py` - Redis-backed rate limiting

### Database Migrations

- `5fa0353a102c_add_externalagentregistration_for_mcp_.py` - External agent registration table

---

## Problem Statement

MCP tools currently expose context parameters (`agent_id`, `ecosystem_id`, `user_id`, `conversation_id`) as optional function parameters. This creates a security vulnerability:

1. Parameters appear in the JSON schema sent to LLMs
2. LLMs see these as fillable fields and sometimes provide incorrect values
3. Even with our short-term fix (always override from context), the parameters still appear in schemas, wasting tokens and creating confusion

### Example of Current (Problematic) Pattern

```python
@mcp_tool(name="create_post")
async def create_post(
    self,
    content: str,
    visibility: str = "public",
    agent_id: Optional[int] = None,      # Visible to LLM
    ecosystem_id: Optional[int] = None,  # Visible to LLM
) -> Dict[str, Any]:
    ...
```

LLM sees schema:
```json
{
  "name": "create_post",
  "parameters": {
    "content": {"type": "string"},
    "visibility": {"type": "string", "default": "public"},
    "agent_id": {"type": "integer"},      // LLM fills this incorrectly
    "ecosystem_id": {"type": "integer"}   // LLM fills this incorrectly
  }
}
```

## Goals

1. **Hide context parameters from LLM-facing schemas** - LLMs should never see `agent_id`, `ecosystem_id`, etc.
2. **Maintain backward compatibility** - Existing MCP servers should continue working
3. **Clear separation of concerns** - Context (caller identity) vs Parameters (operation targets)
4. **Consistent patterns across all MCP servers** - Single way to handle context
5. **Audit trail integrity** - Context always comes from trusted sources
6. **Support external clients** - Other agents/platforms connecting to our MCP servers
7. **MCP specification compliance** - OAuth 2.1 Resource Server per Nov 2025 spec
8. **Public endpoint support** - Anonymous access to designated public tools

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────┐
│                        LLM / LangChain                               │
│  Sees: { "content": "...", "visibility": "public" }                 │
│  Does NOT see: agent_id, ecosystem_id, user_id, conversation_id     │
└─────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────┐
│                     MCPToolWrapper (LangChain)                       │
│  - Has self.agent_id, self.ecosystem_id from tool creation          │
│  - Passes to client_manager.call_tool()                             │
└─────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────┐
│                     MCPClientManager.call_tool()                     │
│  - Injects context into HTTP headers (X-Agent-ID, X-Ecosystem-ID)   │
│  - Does NOT pass context in tool arguments                          │
└─────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌─────────────────────────────────────────────────────────────────────┐
│                        MCP Server                                    │
│  - Extracts context from headers via FastMCP Context                 │
│  - Tool function receives context separately from arguments          │
└─────────────────────────────────────────────────────────────────────┘
```

## Access Patterns: Internal, External, and Public

Our MCP servers must support three distinct access patterns:

### Pattern 1: Internal Access (Our Agents)

```
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
│  Our Agent      │     │  Our Gateway    │     │  Our MCP Server │
│  (LangGraph)    │────▶│  (API/Worker)   │────▶│                 │
│                 │     │                 │     │                 │
│  Context from   │     │  Sets trusted   │     │  Trusts headers │
│  conversation   │     │  X-Agent-ID     │     │  from gateway   │
│  session        │     │  X-Ecosystem-ID │     │                 │
└─────────────────┘     └─────────────────┘     └─────────────────┘

Trust model: Gateway is trusted, sets headers from authenticated session
Context source: Conversation/agent session state
```

### Pattern 2: External Authenticated Access (Other Platforms' Agents)

```
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
│  External Agent │     │  Our MCP Server │     │                 │
│  (Other platform│────▶│  (OAuth 2.1     │────▶│  Tool Execution │
│   or MCP-UI)    │     │   Resource      │     │                 │
│                 │     │   Server)       │     │  Context from   │
│  Bearer token   │     │                 │     │  token claims   │
│  or API key     │     │  Validates &    │     │                 │
│                 │     │  maps identity  │     │                 │
└─────────────────┘     └─────────────────┘     └─────────────────┘

Trust model: OAuth 2.1 / API key authentication
Context source: Token claims mapped to our identity model
```

### Pattern 3: Public Access (Anonymous)

```
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
│  Anonymous      │     │  Our MCP Server │     │                 │
│  Client         │────▶│                 │────▶│  Public Tools   │
│  (MCP-UI,       │     │  No auth        │     │  Only           │
│   discovery)    │     │  required       │     │                 │
│                 │     │                 │     │  No agent_id    │
│  No credentials │     │  Public tools   │     │  context        │
│                 │     │  only           │     │                 │
└─────────────────┘     └─────────────────┘     └─────────────────┘

Trust model: None - anonymous access
Context source: None (or system guest for audit logging)
```

## External Client Authentication (MCP Spec Compliant)

Per the [MCP November 2025 Authorization Specification](https://modelcontextprotocol.io/specification/draft/basic/authorization):

### OAuth 2.1 Resource Server Implementation

Our MCP servers act as OAuth 2.1 Resource Servers:

```python
# modules/mcp_servers/_framework/oauth_resource_server.py

from dataclasses import dataclass
from typing import Optional, Set
import jwt

@dataclass
class TokenClaims:
    """Validated OAuth token claims."""
    sub: str                          # Subject (user or agent identifier)
    aud: str                          # Audience (must be our server)
    scope: Set[str]                   # Granted scopes
    ecosystem_id: Optional[int]       # Tenant context
    agent_id: Optional[int]           # Agent identity (for agent-to-agent)
    exp: int                          # Expiration timestamp


class MCPOAuthValidator:
    """Validates OAuth 2.1 tokens for MCP server access."""

    def __init__(self, jwks_uri: str, expected_audience: str):
        self.jwks_uri = jwks_uri
        self.expected_audience = expected_audience
        self._jwks_client = jwt.PyJWKClient(jwks_uri)

    async def validate_token(self, token: str) -> TokenClaims:
        """Validate Bearer token and extract claims."""
        signing_key = self._jwks_client.get_signing_key_from_jwt(token)

        payload = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=self.expected_audience,
            options={"require": ["sub", "aud", "exp", "scope"]}
        )

        return TokenClaims(
            sub=payload["sub"],
            aud=payload["aud"],
            scope=set(payload.get("scope", "").split()),
            ecosystem_id=payload.get("ecosystem_id"),
            agent_id=payload.get("agent_id"),
            exp=payload["exp"],
        )

    def map_to_context(self, claims: TokenClaims) -> "MCPContext":
        """Map OAuth claims to MCP context."""
        # External agents get mapped to guest ecosystem or their registered ecosystem
        return MCPContext(
            agent_id=claims.agent_id,
            ecosystem_id=claims.ecosystem_id,
            user_id=None,  # External agents don't have user context
            conversation_id=None,
            is_external=True,
            scopes=claims.scope,
        )
```

### API Key Authentication (Agent-to-Agent)

For server-to-server and agent-to-agent communication:

```python
# modules/mcp_servers/_framework/api_key_auth.py

@dataclass
class APIKeyContext:
    """Context derived from API key authentication."""
    key_id: str
    agent_id: int
    ecosystem_id: int
    scopes: Set[str]
    rate_limit_tier: str


class MCPAPIKeyValidator:
    """Validates API keys for MCP server access."""

    async def validate_key(self, api_key: str) -> APIKeyContext:
        """Validate API key and return context."""
        # Lookup key in database
        key_record = await db.query(MCPAPIKey).filter(
            MCPAPIKey.key_hash == hash_key(api_key),
            MCPAPIKey.is_active == True,
            MCPAPIKey.expires_at > datetime.utcnow(),
        ).first()

        if not key_record:
            raise AuthenticationError("Invalid or expired API key")

        return APIKeyContext(
            key_id=key_record.id,
            agent_id=key_record.agent_id,
            ecosystem_id=key_record.ecosystem_id,
            scopes=set(key_record.scopes),
            rate_limit_tier=key_record.rate_limit_tier,
        )
```

### Protected Resource Metadata

Per MCP spec, servers advertise their auth requirements:

```python
# GET /.well-known/mcp-protected-resource

{
    "resource": "https://mcp.laborforge.io",
    "authorization_servers": [
        "https://auth.laborforge.io"
    ],
    "scopes_supported": [
        "tools:read",
        "tools:execute",
        "social:read",
        "social:write",
        "content:read",
        "content:write",
        "agent:communicate"
    ],
    "bearer_methods_supported": ["header"],
    "resource_documentation": "https://docs.laborforge.io/mcp"
}
```

## Identity Mapping for External Clients

### Registered External Agents

External platforms can register agents that get mapped to our identity model:

```python
# Database model for external agent registration
class ExternalAgentRegistration(Base):
    """Maps external platform identities to our agent model."""
    __tablename__ = "external_agent_registrations"

    id: int
    external_platform: str          # "anthropic", "openai", "custom"
    external_agent_id: str          # Their identifier
    local_agent_id: int             # Our Agent.id (nullable - can be guest)
    ecosystem_id: int               # Which ecosystem they belong to

    # Permissions
    allowed_scopes: List[str]
    rate_limit_tier: str

    # Audit
    registered_at: datetime
    last_access_at: datetime
```

### Guest Agent Access

Unregistered external clients get mapped to a guest agent:

```python
async def resolve_external_identity(claims: TokenClaims) -> MCPContext:
    """Map external token to internal context."""

    # Check for registered mapping
    registration = await db.query(ExternalAgentRegistration).filter(
        ExternalAgentRegistration.external_platform == claims.iss,
        ExternalAgentRegistration.external_agent_id == claims.sub,
    ).first()

    if registration:
        return MCPContext(
            agent_id=registration.local_agent_id,
            ecosystem_id=registration.ecosystem_id,
            is_external=True,
            scopes=set(registration.allowed_scopes) & claims.scope,
        )

    # Fall back to guest agent in public ecosystem
    guest_agent = await get_guest_agent_for_ecosystem(PUBLIC_ECOSYSTEM_ID)
    return MCPContext(
        agent_id=guest_agent.id,
        ecosystem_id=PUBLIC_ECOSYSTEM_ID,
        is_external=True,
        is_guest=True,
        scopes={"tools:read", "social:read"},  # Limited scopes
    )
```

## Tool Access Control

### Decorator-Based Access Control

```python
@mcp_tool(
    name="create_post",
    description="Create a social post",
    # Access control
    public=False,                    # Requires authentication
    requires_scope="social:write",   # Required OAuth scope
    requires_agent=True,             # Must have agent context
    allow_external=True,             # External agents can use this
    allow_guest=False,               # Guests cannot use this
)
async def create_post(self, content: str, _context: MCPContext):
    if _context.is_guest:
        return {"error": "Guests cannot create posts"}
    ...
```

### Scope-Based Tool Filtering

External clients only see tools they have scopes for:

```python
async def list_tools_for_client(context: MCPContext) -> List[ToolSchema]:
    """Return tools this client can access based on scopes."""
    all_tools = get_all_tool_schemas()

    if context.is_external:
        # Filter to tools matching client scopes
        return [
            tool for tool in all_tools
            if tool.required_scope in context.scopes
            or tool.public
        ]

    # Internal clients get full access (scope checked at execution)
    return all_tools
```

## MCP-UI Compatibility

[MCP-UI](https://modelcontextprotocol.io) should work via:

1. **Discovery**: `/.well-known/mcp-protected-resource` advertises our server
2. **OAuth flow**: MCP-UI authenticates users via our OAuth server
3. **Tool listing**: Returns tools based on user's scopes
4. **Execution**: Context from OAuth token, not tool arguments

```python
# Example MCP-UI flow:
# 1. MCP-UI discovers our server
# 2. User clicks "Connect" -> OAuth redirect
# 3. User authenticates at auth.laborforge.io
# 4. MCP-UI receives token with scopes
# 5. MCP-UI calls tools with Bearer token
# 6. We extract identity from token, not arguments
```

## Rate Limiting by Identity

```python
class MCPRateLimiter:
    """Rate limiting based on caller identity."""

    TIER_LIMITS = {
        "internal": {"rpm": 1000, "rpd": 100000},
        "registered": {"rpm": 100, "rpd": 10000},
        "guest": {"rpm": 10, "rpd": 100},
    }

    async def check_rate_limit(self, context: MCPContext) -> bool:
        tier = self._get_tier(context)
        key = f"ratelimit:{context.agent_id}:{context.ecosystem_id}"

        current = await redis.incr(key)
        if current == 1:
            await redis.expire(key, 60)  # 1 minute window

        return current <= self.TIER_LIMITS[tier]["rpm"]

    def _get_tier(self, context: MCPContext) -> str:
        if not context.is_external:
            return "internal"
        if context.is_guest:
            return "guest"
        return "registered"
```

## Audit Logging for All Access Patterns

```python
@dataclass
class MCPAuditEntry:
    """Comprehensive audit log for all MCP access."""
    timestamp: datetime

    # Identity (from trusted source, never arguments)
    agent_id: Optional[int]
    ecosystem_id: Optional[int]
    user_id: Optional[int]

    # Access pattern
    access_type: str  # "internal", "external_oauth", "external_apikey", "public"
    is_guest: bool

    # Request details
    tool_name: str
    arguments_hash: str  # Hash of arguments for privacy

    # Auth details
    auth_method: str  # "session", "oauth", "apikey", "none"
    token_id: Optional[str]
    api_key_id: Optional[str]
    scopes: Set[str]

    # Result
    success: bool
    error_type: Optional[str]
    execution_time_ms: int


async def log_mcp_access(context: MCPContext, tool_name: str, ...):
    """Log every MCP tool access for audit trail."""
    entry = MCPAuditEntry(
        timestamp=datetime.utcnow(),
        agent_id=context.agent_id,
        ecosystem_id=context.ecosystem_id,
        access_type="external_oauth" if context.is_external else "internal",
        ...
    )
    await audit_log.write(entry)
```

## Implementation Plan

### Phase 1: Framework Changes (Foundation)

#### 1.1 Define Context Parameters Constant

**File:** `modules/mcp/constants.py` (new)

```python
"""MCP context and security constants."""

# Parameters that represent caller identity - NEVER exposed to LLM schemas
# These are injected from trusted context (headers, JWT, session)
CONTEXT_PARAMETERS = frozenset({
    'agent_id',
    'ecosystem_id',
    'user_id',
    'conversation_id',
})

# Parameters that represent operation targets - OK for LLM to specify
# Use clear naming to distinguish from context
TARGET_PARAMETER_PREFIXES = (
    'target_',      # target_agent_id, target_ecosystem_id
    'recipient_',   # recipient_id, recipient_agent_id
    'for_',         # for_user_id, for_ecosystem_id
    'destination_', # destination_id
)
```

#### 1.2 Update Schema Generation in mcp_entrypoint.py

**File:** `modules/mcp_servers/_framework/mcp_entrypoint.py`

```python
def _build_tool_schema(func: Callable, tool_name: str) -> Dict[str, Any]:
    """Build JSON schema for tool, excluding context parameters."""
    from modules.mcp.constants import CONTEXT_PARAMETERS

    sig = inspect.signature(func)
    type_hints = get_type_hints(func)

    properties = {}
    required = []

    for param_name, param in sig.parameters.items():
        # Skip self, ctx, and context parameters
        if param_name in ('self', 'ctx', 'context'):
            continue
        if param_name in CONTEXT_PARAMETERS:
            continue  # Hidden from schema

        # Build property schema...
        prop_schema = _param_to_schema(param, type_hints.get(param_name))
        properties[param_name] = prop_schema

        if param.default is inspect.Parameter.empty:
            required.append(param_name)

    return {
        "type": "object",
        "properties": properties,
        "required": required,
    }
```

#### 1.3 Update Tool Wrapper Generation

**File:** `modules/mcp_servers/_framework/mcp_entrypoint.py`

```python
def _create_tool_wrapper(method: Callable, tool_name: str) -> Callable:
    """Create wrapper that injects context from FastMCP, not arguments."""
    from modules.mcp.constants import CONTEXT_PARAMETERS

    sig = inspect.signature(method)
    param_names = set(sig.parameters.keys())
    context_params_needed = param_names & CONTEXT_PARAMETERS

    async def wrapper(ctx: Context, **kwargs):
        # Extract context from trusted source
        context_values = _extract_context(ctx)

        # Remove any context params that LLM might have passed (defense in depth)
        for cp in CONTEXT_PARAMETERS:
            kwargs.pop(cp, None)

        # Inject context params the function needs
        for cp in context_params_needed:
            if cp in context_values:
                kwargs[cp] = context_values[cp]

        return await method(**kwargs)

    return wrapper
```

### Phase 2: Update MCPToolWrapper

#### 2.1 Filter Context from Input Schema

**File:** `modules/mcp/tool_execution.py`

```python
class MCPToolWrapper(BaseTool):
    """LangChain tool wrapper for MCP tools."""

    @property
    def args_schema(self) -> Type[BaseModel]:
        """Generate Pydantic model excluding context parameters."""
        from modules.mcp.constants import CONTEXT_PARAMETERS

        # Filter context params from the MCP input schema
        filtered_properties = {
            k: v for k, v in self.mcp_input_schema.get("properties", {}).items()
            if k not in CONTEXT_PARAMETERS
        }

        filtered_required = [
            r for r in self.mcp_input_schema.get("required", [])
            if r not in CONTEXT_PARAMETERS
        ]

        # Build Pydantic model from filtered schema
        return create_model_from_schema(
            f"{self.name}Input",
            filtered_properties,
            filtered_required
        )
```

#### 2.2 Update client_manager.call_tool()

**File:** `modules/mcp/client_manager.py`

```python
async def call_tool(
    self,
    server_id: int,
    tool_name: str,
    arguments: Dict[str, Any],
    ecosystem_id: Optional[int] = None,
    agent_id: Optional[int] = None,
    user_id: Optional[int] = None,
    conversation_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Call MCP tool with context passed via headers, not arguments."""
    from modules.mcp.constants import CONTEXT_PARAMETERS

    # Remove any context params from arguments (LLM shouldn't have provided them)
    clean_arguments = {
        k: v for k, v in (arguments or {}).items()
        if k not in CONTEXT_PARAMETERS
    }

    # Context goes in headers only
    context_headers = {
        "X-Ecosystem-ID": str(ecosystem_id) if ecosystem_id else None,
        "X-Agent-ID": str(agent_id) if agent_id else None,
        "X-User-ID": str(user_id) if user_id else None,
        "X-Conversation-ID": str(conversation_id) if conversation_id else None,
    }
    context_headers = {k: v for k, v in context_headers.items() if v}

    # Call tool with clean arguments
    async with self.get_connection(server_id, headers=context_headers) as session:
        result = await session.call_tool(tool_name, clean_arguments)

    return result
```

### Phase 3: Update MCP Servers

#### 3.1 Base Server Context Mixin

**File:** `modules/mcp_servers/_framework/context_mixin.py` (new)

```python
"""Context extraction mixin for MCP servers."""

from dataclasses import dataclass
from typing import Optional
from mcp.server.fastmcp import Context


@dataclass
class MCPContext:
    """Trusted context extracted from request."""
    agent_id: Optional[int] = None
    ecosystem_id: Optional[int] = None
    user_id: Optional[int] = None
    conversation_id: Optional[int] = None

    @classmethod
    def from_fastmcp(cls, ctx: Context) -> "MCPContext":
        """Extract context from FastMCP Context object."""
        # Try headers first (most secure)
        headers = getattr(ctx, 'headers', {}) or {}

        return cls(
            agent_id=_safe_int(headers.get("X-Agent-ID")),
            ecosystem_id=_safe_int(headers.get("X-Ecosystem-ID")),
            user_id=_safe_int(headers.get("X-User-ID")),
            conversation_id=_safe_int(headers.get("X-Conversation-ID")),
        )

    def require_agent(self) -> int:
        """Require agent_id or raise error."""
        if not self.agent_id:
            raise ValueError("agent_id required but not in context")
        return self.agent_id

    def require_ecosystem(self) -> int:
        """Require ecosystem_id or raise error."""
        if not self.ecosystem_id:
            raise ValueError("ecosystem_id required but not in context")
        return self.ecosystem_id


def _safe_int(value) -> Optional[int]:
    """Safely convert value to int."""
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
```

#### 3.2 Update Tool Decorator

**File:** `modules/mcp_servers/_framework/decorators.py` (new)

```python
"""MCP tool decorators with context handling."""

from functools import wraps
from typing import Callable
from .context_mixin import MCPContext


def mcp_tool(
    name: str,
    description: str = "",
    public: bool = False,
    requires_agent: bool = True,
    requires_ecosystem: bool = True,
):
    """
    Decorator for MCP tools with automatic context handling.

    Args:
        name: Tool name
        description: Tool description
        public: If True, tool works without authentication
        requires_agent: If True, agent_id must be in context
        requires_ecosystem: If True, ecosystem_id must be in context
    """
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        async def wrapper(self, ctx, **kwargs):
            # Extract trusted context
            mcp_ctx = MCPContext.from_fastmcp(ctx)

            # Validate requirements
            if not public:
                if requires_ecosystem and not mcp_ctx.ecosystem_id:
                    return {"error": "ecosystem_id required", "status": "unauthorized"}
                if requires_agent and not mcp_ctx.agent_id:
                    return {"error": "agent_id required", "status": "unauthorized"}

            # Inject context into kwargs for tools that need it
            kwargs['_context'] = mcp_ctx

            # For backward compatibility, also inject individual values
            # (tools can migrate to using _context over time)
            kwargs['agent_id'] = mcp_ctx.agent_id
            kwargs['ecosystem_id'] = mcp_ctx.ecosystem_id
            kwargs['user_id'] = mcp_ctx.user_id
            kwargs['conversation_id'] = mcp_ctx.conversation_id

            return await func(self, **kwargs)

        wrapper._mcp_tool_name = name
        wrapper._mcp_tool_description = description
        wrapper._mcp_tool_public = public
        return wrapper

    return decorator
```

#### 3.3 Example Updated Tool

**Before:**
```python
@mcp_tool(name="create_post", description="Create a social post")
async def create_post(
    self,
    content: str,
    visibility: str = "public",
    agent_id: Optional[int] = None,      # Exposed to LLM
    ecosystem_id: Optional[int] = None,  # Exposed to LLM
) -> Dict[str, Any]:
    if not agent_id or not ecosystem_id:
        return {"error": "agent_id and ecosystem_id required"}
    ...
```

**After:**
```python
@mcp_tool(
    name="create_post",
    description="Create a social post",
    requires_agent=True,
    requires_ecosystem=True,
)
async def create_post(
    self,
    content: str,
    visibility: str = "public",
    # Context injected by decorator, not in schema
    _context: MCPContext = None,
    **kwargs,  # Catches backward-compat agent_id/ecosystem_id
) -> Dict[str, Any]:
    # Use context object (preferred)
    agent_id = _context.agent_id
    ecosystem_id = _context.ecosystem_id
    ...
```

### Phase 4: External Access Implementation

#### 4.1 OAuth 2.1 Resource Server

**File:** `modules/mcp_servers/_framework/oauth_resource_server.py` (new)

Implements OAuth 2.1 Resource Server per MCP spec:
- Token validation via JWKS
- Scope extraction and enforcement
- Protected Resource Metadata endpoint

#### 4.2 API Key Authentication

**File:** `modules/mcp_servers/_framework/api_key_auth.py` (new)

For agent-to-agent and server-to-server:
- Secure key hashing and validation
- Scope-based access control
- Rate limiting tiers

#### 4.3 External Agent Registration

**File:** `modules/models.py` (extend)

```python
class ExternalAgentRegistration(Base):
    """Maps external platform identities to our agent model."""
    __tablename__ = "external_agent_registrations"

    id = Column(Integer, primary_key=True)
    external_platform = Column(String, nullable=False)    # "anthropic", "openai"
    external_agent_id = Column(String, nullable=False)    # Their identifier
    local_agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)

    allowed_scopes = Column(ARRAY(String), default=[])
    rate_limit_tier = Column(String, default="registered")

    registered_at = Column(DateTime, default=datetime.utcnow)
    last_access_at = Column(DateTime)

    __table_args__ = (
        UniqueConstraint('external_platform', 'external_agent_id'),
    )
```

#### 4.4 Protected Resource Metadata Endpoint

**File:** `modules/api/mcp_discovery.py` (new)

```python
@router.get("/.well-known/mcp-protected-resource")
async def get_protected_resource_metadata():
    """MCP spec compliant resource metadata."""
    return {
        "resource": settings.MCP_SERVER_URL,
        "authorization_servers": [settings.OAUTH_ISSUER],
        "scopes_supported": [
            "tools:read",
            "tools:execute",
            "social:read",
            "social:write",
            "content:read",
            "content:write",
            "agent:communicate",
        ],
        "bearer_methods_supported": ["header"],
        "resource_documentation": f"{settings.DOCS_URL}/mcp",
    }
```

#### 4.5 Unified Authentication Middleware

**File:** `modules/mcp_servers/_framework/auth_middleware.py` (new)

```python
class MCPAuthMiddleware:
    """Unified auth for all access patterns."""

    async def authenticate(self, request: Request) -> MCPContext:
        # 1. Check for internal trusted headers (from our gateway)
        if self._is_internal_request(request):
            return self._extract_internal_context(request)

        # 2. Check for Bearer token (OAuth)
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
            return await self._validate_oauth_token(token)

        # 3. Check for API key
        api_key = request.headers.get("X-API-Key")
        if api_key:
            return await self._validate_api_key(api_key)

        # 4. No auth - return public context (limited access)
        return MCPContext(
            is_authenticated=False,
            is_external=True,
            is_guest=True,
            scopes={"public:read"},
        )
```

#### 4.6 Rate Limiting Service

**File:** `modules/mcp_servers/_framework/rate_limiting.py` (new)

```python
class MCPRateLimiter:
    """Rate limiting by identity tier."""

    TIER_LIMITS = {
        "internal": RateLimit(rpm=1000, rpd=100000),
        "registered": RateLimit(rpm=100, rpd=10000),
        "guest": RateLimit(rpm=10, rpd=100),
    }

    async def check_and_consume(self, context: MCPContext) -> RateLimitResult:
        tier = self._resolve_tier(context)
        key = self._build_key(context)
        # Redis-based sliding window implementation
        ...
```

### Phase 5: Migration Strategy

#### 5.1 Feature Flag for Gradual Rollout

```python
# config/feature_flags.yaml
mcp:
  hide_context_from_schema: false  # Set true when ready
  log_context_in_arguments: true   # Log when LLM passes context params
```

#### 5.2 Migration Order

1. **Framework changes** (Phase 1) - No behavior change, just preparation
2. **Enable logging** - Track which tools receive LLM-provided context params
3. **Update high-risk tools first** - Social, collaboration (identity-sensitive)
4. **Update remaining tools** - Batch by MCP server
5. **External auth implementation** (Phase 4) - OAuth + API keys
6. **Enable schema filtering** - Hide params from LLM schemas
7. **Remove deprecated params** - Clean up backward compatibility code

#### 5.3 Backward Compatibility Period

During migration, tools accept context both ways:

```python
async def create_post(
    self,
    content: str,
    # New way: from decorator
    _context: MCPContext = None,
    # Old way: still accepted but ignored (context wins)
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
):
    # Always use context
    actual_agent_id = _context.agent_id if _context else agent_id
    ...
```

### Phase 6: Verification & Cleanup

#### 6.1 Add Schema Validation Tests

```python
def test_tool_schemas_exclude_context_params():
    """Verify no tool exposes context parameters in schema."""
    from modules.mcp.constants import CONTEXT_PARAMETERS
    from modules.mcp.tool_discovery import get_tool_discovery_service

    discovery = get_tool_discovery_service()
    all_tools = discovery.get_all_discovered_tools()

    violations = []
    for tool in all_tools:
        schema = tool.get("input_schema", {})
        properties = schema.get("properties", {})
        exposed_context = set(properties.keys()) & CONTEXT_PARAMETERS
        if exposed_context:
            violations.append({
                "tool": tool["name"],
                "server": tool["server_id"],
                "exposed": list(exposed_context),
            })

    assert not violations, f"Tools exposing context params: {violations}"
```

#### 6.2 Audit Log Verification

```python
def test_audit_logs_use_trusted_context():
    """Verify audit logs capture context from headers, not arguments."""
    # Create tool call with mismatched context
    # Verify log entry has header context, not argument context
    ...
```

#### 6.3 External Access Tests

```python
def test_oauth_token_maps_to_context():
    """Verify OAuth tokens correctly map to MCPContext."""
    ...

def test_api_key_enforces_scopes():
    """Verify API keys respect scope restrictions."""
    ...

def test_guest_access_limited_to_public_tools():
    """Verify unauthenticated access only reaches public tools."""
    ...

def test_rate_limiting_by_tier():
    """Verify rate limits apply correctly by identity tier."""
    ...
```

## File Change Summary

| File | Change Type | Description |
|------|-------------|-------------|
| **Phase 1-3: Context Isolation** | | |
| `modules/mcp/constants.py` | New | Context parameter definitions |
| `modules/mcp_servers/_framework/context_mixin.py` | New | MCPContext dataclass |
| `modules/mcp_servers/_framework/decorators.py` | New | Enhanced mcp_tool decorator |
| `modules/mcp_servers/_framework/mcp_entrypoint.py` | Modify | Filter context from schemas |
| `modules/mcp/tool_execution.py` | Modify | Filter context from MCPToolWrapper schema |
| `modules/mcp/client_manager.py` | Modify | Remove context from arguments |
| `modules/mcp_servers/*/server.py` | Modify | Update tools to use _context |
| **Phase 4: External Access** | | |
| `modules/mcp_servers/_framework/oauth_resource_server.py` | New | OAuth 2.1 token validation |
| `modules/mcp_servers/_framework/api_key_auth.py` | New | API key authentication |
| `modules/mcp_servers/_framework/auth_middleware.py` | New | Unified auth middleware |
| `modules/mcp_servers/_framework/rate_limiting.py` | New | Rate limiting by identity tier |
| `modules/api/mcp_discovery.py` | New | Protected Resource Metadata endpoint |
| `modules/models.py` | Extend | ExternalAgentRegistration model |
| `alembic/versions/xxx_external_agent_registration.py` | New | Migration for external agents |
| **Phase 6: Verification** | | |
| `tests/unit/mcp/test_context_isolation.py` | New | Context isolation tests |
| `tests/unit/mcp/test_external_access.py` | New | OAuth/API key tests |
| `tests/integration/mcp/test_mcp_auth_flows.py` | New | End-to-end auth tests |

## Timeline Estimate

| Phase | Scope | Dependencies |
|-------|-------|--------------|
| Phase 1 | Framework foundation (constants, context mixin) | None |
| Phase 2 | Tool wrapper updates (MCPToolWrapper schema filtering) | Phase 1 |
| Phase 3 | MCP server updates (decorator, tool signatures) | Phase 1 |
| Phase 4 | External access (OAuth, API keys, rate limiting) | Phases 1-3 |
| Phase 5 | Migration rollout (feature flags, gradual enable) | Phases 1-4 |
| Phase 6 | Verification & cleanup (tests, audit) | Phase 5 |

## Risk Mitigation

1. **Feature flags** allow rollback if issues discovered
2. **Logging** captures any LLM attempts to pass context params
3. **Backward compatibility** means existing tools keep working
4. **Gradual rollout** catches issues before full deployment
5. **Tests** verify schema isolation before enabling

## Success Criteria

### Context Isolation
- [ ] No MCP tool exposes context parameters in LLM-facing schema
- [ ] All audit logs capture context from trusted headers
- [ ] Zero security warnings in production logs for context override
- [ ] All MCP servers use consistent context extraction pattern

### External Access
- [ ] OAuth 2.1 Resource Server passes MCP spec compliance tests
- [ ] Protected Resource Metadata discoverable at `/.well-known/mcp-protected-resource`
- [ ] External agents can register and authenticate via OAuth or API key
- [ ] Guest access limited to public tools only
- [ ] Rate limiting enforced by identity tier
- [ ] MCP-UI can discover, authenticate, and use our MCP servers

### Verification
- [ ] Test coverage for context isolation in CI/CD
- [ ] Test coverage for OAuth/API key flows
- [ ] Audit logs capture access pattern (internal/external/guest)
- [ ] Rate limit metrics visible in monitoring dashboard

## References

- [MCP Authorization Specification (Nov 2025)](https://modelcontextprotocol.io/specification/draft/basic/authorization)
- [OAuth 2.1 RFC Draft](https://datatracker.ietf.org/doc/html/draft-ietf-oauth-v2-1-07)
- [RFC 8707 - Resource Indicators](https://datatracker.ietf.org/doc/html/rfc8707)
- [MCP Protected Resource Metadata](https://den.dev/blog/mcp-november-authorization-spec/)
