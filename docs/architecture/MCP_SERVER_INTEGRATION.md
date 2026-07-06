# MCP Server Integration Architecture

**Version**: 1.0.0  
**Date**: 2025-10-10  
**Status**: Proposed  
**Related**: Dynamic Tool Loading, Cascading Configuration

---

## Executive Summary

Implement **Model Context Protocol (MCP) server integration** as a first-class, configurable feature in LaborForge. Enable ecosystems and agents to connect to external MCP servers for accessing specialized tools, resources, and prompts. Support granular control at system, ecosystem, and agent levels with cascading configuration.

**MCP** is an open protocol that standardizes how applications provide context to LLMs, enabling seamless integration with external data sources and tools.

---

## What is MCP?

### Overview
**Model Context Protocol** (MCP) is to AI what USB-C is to hardware - a universal standard for connecting AI applications to:
- **Resources**: Files, databases, APIs
- **Tools**: Functions that LLMs can call
- **Prompts**: Reusable prompt templates

### Architecture
```
┌─────────────┐         ┌─────────────┐         ┌──────────────┐
│   Client    │◄───────►│ MCP Server  │◄───────►│  Data Source │
│ (LaborForge)│         │ (SQLite)    │         │  (Database)  │
└─────────────┘         └─────────────┘         └──────────────┘
      │
      │ MCP Protocol
      │ (JSON-RPC 2.0)
      ▼
┌─────────────┐         ┌─────────────┐
│ MCP Server  │         │ MCP Server  │
│ (GitHub)    │         │ (Puppeteer) │
└─────────────┘         └─────────────┘
```

### Example MCP Servers
1. **sqlite**: Query SQLite databases
2. **github**: Interact with GitHub repos
3. **puppeteer**: Browser automation
4. **filesystem**: Read/write files
5. **postgres**: Query PostgreSQL
6. **google-drive**: Access Google Drive
7. **slack**: Send messages to Slack
8. **custom**: Any custom MCP server

---

## Problem Statement

### Current Limitations
1. **Hardcoded Tools**: All tools must be implemented in LaborForge codebase
2. **No External Integration**: Cannot easily connect to external services
3. **Maintenance Burden**: Every new tool requires code changes
4. **Limited Extensibility**: Users cannot add their own tools
5. **Ecosystem-Specific Tools**: No way to provide specialized tools per ecosystem

### Example: E-commerce Ecosystem
An e-commerce company wants:
- **Shopify MCP server** for their primary agent
- **Stripe MCP server** for payment operations
- **Analytics MCP server** for custom analytics
- **Standard tools** (web search, memory) for all agents

**Current**: Impossible without coding custom integrations  
**Proposed**: Configure in UI, works immediately

---

## Solution: MCP Server as Configurable Feature

### Core Concept
Treat MCP servers as **dynamic, configurable integrations** that can be:
1. Registered at ecosystem level
2. Assigned to specific agents
3. Controlled with granular permissions
4. Managed entirely through configuration

### Configuration Hierarchy
```
System Level (Defaults)
    ↓
Ecosystem Level (MCP Server Registry)
    ↓
Agent Level (MCP Server Assignments)
```

---

## Database Schema

### New Table: `mcp_servers`
```sql
CREATE TABLE mcp_servers (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id) ON DELETE CASCADE,
    
    -- Server Identity
    server_name VARCHAR(255) NOT NULL,  -- e.g., "sqlite", "github"
    display_name VARCHAR(255) NOT NULL,  -- e.g., "SQLite Database", "GitHub Integration"
    description TEXT,
    
    -- Connection Configuration
    transport_type VARCHAR(50) NOT NULL DEFAULT 'stdio',  -- 'stdio', 'streamable-http', 'sse'
    
    -- For stdio transport
    command VARCHAR(255),  -- e.g., "uvx", "npx"
    args JSON,  -- e.g., ["mcp-server-sqlite", "--db-path", "./test.db"]
    env JSON,  -- Environment variables
    
    -- For HTTP/SSE transports
    server_url VARCHAR(500),  -- e.g., "http://localhost:8000/mcp"
    
    -- Authentication (if required)
    auth_type VARCHAR(50),  -- 'none', 'bearer', 'oauth2', 'api_key'
    auth_config JSON,  -- Credentials, tokens, etc. (encrypted)
    
    -- Availability Configuration
    availability_scope VARCHAR(50) NOT NULL DEFAULT 'all_agents',  
    -- Options: 'all_agents', 'primary_agent_only', 'specific_agents'
    
    default_enabled BOOLEAN DEFAULT TRUE,  -- Enable for all agents by default?
    
    -- Tool Filtering (Optional)
    allowed_tools JSON,  -- If set, only these tools are exposed: ["tool1", "tool2"]
    blocked_tools JSON,  -- Tools to exclude
    
    -- Metadata
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    created_by_user_id INTEGER REFERENCES users(id),
    
    -- Unique constraint per ecosystem
    UNIQUE(ecosystem_id, server_name)
);

CREATE INDEX idx_mcp_servers_ecosystem ON mcp_servers(ecosystem_id);
CREATE INDEX idx_mcp_servers_active ON mcp_servers(is_active);
```

### New Table: `agent_mcp_servers`
```sql
CREATE TABLE agent_mcp_servers (
    id SERIAL PRIMARY KEY,
    agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    mcp_server_id INTEGER NOT NULL REFERENCES mcp_servers(id) ON DELETE CASCADE,
    
    -- Override Configuration
    is_enabled BOOLEAN DEFAULT TRUE,  -- Override ecosystem default
    
    -- Tool Filtering Override
    allowed_tools_override JSON,  -- Agent-specific tool whitelist
    blocked_tools_override JSON,  -- Agent-specific tool blacklist
    
    -- Priority (for tool name conflicts)
    priority INTEGER DEFAULT 100,  -- Lower = higher priority
    
    -- Metadata
    assigned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    assigned_by_user_id INTEGER REFERENCES users(id),
    
    UNIQUE(agent_id, mcp_server_id)
);

CREATE INDEX idx_agent_mcp_servers_agent ON agent_mcp_servers(agent_id);
CREATE INDEX idx_agent_mcp_servers_server ON agent_mcp_servers(mcp_server_id);
```

### Schema Migration
```python
# alembic/versions/YYYYMMDD_add_mcp_server_tables.py

def upgrade():
    # Create mcp_servers table
    op.create_table(
        'mcp_servers',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('ecosystem_id', sa.Integer(), nullable=False),
        sa.Column('server_name', sa.String(255), nullable=False),
        sa.Column('display_name', sa.String(255), nullable=False),
        sa.Column('description', sa.Text()),
        sa.Column('transport_type', sa.String(50), nullable=False, server_default='stdio'),
        sa.Column('command', sa.String(255)),
        sa.Column('args', sa.JSON()),
        sa.Column('env', sa.JSON()),
        sa.Column('server_url', sa.String(500)),
        sa.Column('auth_type', sa.String(50)),
        sa.Column('auth_config', sa.JSON()),
        sa.Column('availability_scope', sa.String(50), nullable=False, server_default='all_agents'),
        sa.Column('default_enabled', sa.Boolean(), server_default='true'),
        sa.Column('allowed_tools', sa.JSON()),
        sa.Column('blocked_tools', sa.JSON()),
        sa.Column('is_active', sa.Boolean(), server_default='true'),
        sa.Column('created_at', sa.TIMESTAMP(), server_default=sa.func.current_timestamp()),
        sa.Column('updated_at', sa.TIMESTAMP(), server_default=sa.func.current_timestamp()),
        sa.Column('created_by_user_id', sa.Integer()),
        sa.ForeignKeyConstraint(['ecosystem_id'], ['ecosystems.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('ecosystem_id', 'server_name')
    )
    
    # Create agent_mcp_servers table
    op.create_table(
        'agent_mcp_servers',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('agent_id', sa.Integer(), nullable=False),
        sa.Column('mcp_server_id', sa.Integer(), nullable=False),
        sa.Column('is_enabled', sa.Boolean(), server_default='true'),
        sa.Column('allowed_tools_override', sa.JSON()),
        sa.Column('blocked_tools_override', sa.JSON()),
        sa.Column('priority', sa.Integer(), server_default='100'),
        sa.Column('assigned_at', sa.TIMESTAMP(), server_default=sa.func.current_timestamp()),
        sa.Column('assigned_by_user_id', sa.Integer()),
        sa.ForeignKeyConstraint(['agent_id'], ['agents.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['mcp_server_id'], ['mcp_servers.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['assigned_by_user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('agent_id', 'mcp_server_id')
    )
    
    # Create indexes
    op.create_index('idx_mcp_servers_ecosystem', 'mcp_servers', ['ecosystem_id'])
    op.create_index('idx_mcp_servers_active', 'mcp_servers', ['is_active'])
    op.create_index('idx_agent_mcp_servers_agent', 'agent_mcp_servers', ['agent_id'])
    op.create_index('idx_agent_mcp_servers_server', 'agent_mcp_servers', ['mcp_server_id'])
```

---

## SQLAlchemy Models

### `modules/models.py`
```python
from sqlalchemy import Column, Integer, String, Text, Boolean, JSON, ForeignKey, TIMESTAMP, UniqueConstraint
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

class MCPServer(Base):
    """MCP Server configuration for ecosystems."""
    __tablename__ = 'mcp_servers'
    
    id = Column(Integer, primary_key=True)
    ecosystem_id = Column(Integer, ForeignKey('ecosystems.id', ondelete='CASCADE'), nullable=False)
    
    # Server Identity
    server_name = Column(String(255), nullable=False)
    display_name = Column(String(255), nullable=False)
    description = Column(Text)
    
    # Connection Configuration
    transport_type = Column(String(50), nullable=False, default='stdio')
    command = Column(String(255))
    args = Column(JSON)
    env = Column(JSON)
    server_url = Column(String(500))
    
    # Authentication
    auth_type = Column(String(50))
    auth_config = Column(JSON)  # Encrypted in application layer
    
    # Availability
    availability_scope = Column(String(50), nullable=False, default='all_agents')
    default_enabled = Column(Boolean, default=True)
    allowed_tools = Column(JSON)
    blocked_tools = Column(JSON)
    
    # Metadata
    is_active = Column(Boolean, default=True)
    created_at = Column(TIMESTAMP, server_default=func.current_timestamp())
    updated_at = Column(TIMESTAMP, server_default=func.current_timestamp(), onupdate=func.current_timestamp())
    created_by_user_id = Column(Integer, ForeignKey('users.id'))
    
    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="mcp_servers")
    agent_assignments = relationship("AgentMCPServer", back_populates="mcp_server", cascade="all, delete-orphan")
    created_by = relationship("User")
    
    __table_args__ = (
        UniqueConstraint('ecosystem_id', 'server_name', name='uq_ecosystem_server_name'),
    )
    
    def to_dict(self):
        return {
            'id': self.id,
            'ecosystem_id': self.ecosystem_id,
            'server_name': self.server_name,
            'display_name': self.display_name,
            'description': self.description,
            'transport_type': self.transport_type,
            'command': self.command,
            'args': self.args,
            'env': self.env,
            'server_url': self.server_url,
            'auth_type': self.auth_type,
            'availability_scope': self.availability_scope,
            'default_enabled': self.default_enabled,
            'allowed_tools': self.allowed_tools,
            'blocked_tools': self.blocked_tools,
            'is_active': self.is_active,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }


class AgentMCPServer(Base):
    """Many-to-many relationship between agents and MCP servers."""
    __tablename__ = 'agent_mcp_servers'
    
    id = Column(Integer, primary_key=True)
    agent_id = Column(Integer, ForeignKey('agents.id', ondelete='CASCADE'), nullable=False)
    mcp_server_id = Column(Integer, ForeignKey('mcp_servers.id', ondelete='CASCADE'), nullable=False)
    
    # Overrides
    is_enabled = Column(Boolean, default=True)
    allowed_tools_override = Column(JSON)
    blocked_tools_override = Column(JSON)
    priority = Column(Integer, default=100)
    
    # Metadata
    assigned_at = Column(TIMESTAMP, server_default=func.current_timestamp())
    assigned_by_user_id = Column(Integer, ForeignKey('users.id'))
    
    # Relationships
    agent = relationship("Agent", back_populates="mcp_server_assignments")
    mcp_server = relationship("MCPServer", back_populates="agent_assignments")
    assigned_by = relationship("User")
    
    __table_args__ = (
        UniqueConstraint('agent_id', 'mcp_server_id', name='uq_agent_mcp_server'),
    )


# Update existing models
class Ecosystem(Base):
    # ... existing columns ...
    mcp_servers = relationship("MCPServer", back_populates="ecosystem", cascade="all, delete-orphan")


class Agent(Base):
    # ... existing columns ...
    mcp_server_assignments = relationship("AgentMCPServer", back_populates="agent", cascade="all, delete-orphan")
```

---

## MCP Client Manager

### `modules/mcp/client_manager.py`
```python
"""
MCP Client Manager
Manages connections to MCP servers and tool discovery.
"""

import asyncio
import logging
from typing import Dict, List, Optional, Any
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamablehttp_client
from sqlalchemy.orm import Session

from modules.models import MCPServer, AgentMCPServer, Agent
from modules.database import SessionLocal

logger = logging.getLogger(__name__)


class MCPClientManager:
    """
    Manages MCP client connections and tool discovery.
    
    Responsibilities:
    - Connect to configured MCP servers
    - Discover available tools/resources/prompts
    - Cache connections for performance
    - Handle authentication
    """
    
    def __init__(self):
        self.active_sessions: Dict[int, ClientSession] = {}  # mcp_server_id -> session
        self.discovered_tools: Dict[int, List[Dict]] = {}  # mcp_server_id -> tools
        
    async def get_agent_mcp_tools(
        self, 
        agent_id: int, 
        db: Session
    ) -> List[Dict[str, Any]]:
        """
        Get all MCP tools available to an agent.
        
        Args:
            agent_id: Agent ID
            db: Database session
            
        Returns:
            List of tool definitions from all assigned MCP servers
        """
        # Get agent
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            return []
        
        # Get ecosystem MCP servers
        ecosystem_servers = db.query(MCPServer).filter(
            MCPServer.ecosystem_id == agent.ecosystem_id,
            MCPServer.is_active == True
        ).all()
        
        # Filter by availability scope
        available_servers = []
        for server in ecosystem_servers:
            if server.availability_scope == 'all_agents':
                available_servers.append(server)
            elif server.availability_scope == 'primary_agent_only':
                # Check if this is the primary agent
                if agent.ecosystem.primary_agent_id == agent_id:
                    available_servers.append(server)
            elif server.availability_scope == 'specific_agents':
                # Check agent_mcp_servers table
                assignment = db.query(AgentMCPServer).filter(
                    AgentMCPServer.agent_id == agent_id,
                    AgentMCPServer.mcp_server_id == server.id,
                    AgentMCPServer.is_enabled == True
                ).first()
                if assignment:
                    available_servers.append(server)
        
        # Discover tools from each server
        all_tools = []
        for server in available_servers:
            try:
                tools = await self._discover_tools(server, agent_id, db)
                all_tools.extend(tools)
            except Exception as e:
                logger.error(f"Failed to discover tools from MCP server {server.server_name}: {e}")
        
        return all_tools
    
    async def _discover_tools(
        self, 
        server: MCPServer, 
        agent_id: int,
        db: Session
    ) -> List[Dict[str, Any]]:
        """Discover tools from an MCP server."""
        # Check cache first
        if server.id in self.discovered_tools:
            tools = self.discovered_tools[server.id]
        else:
            # Connect and discover
            tools = await self._connect_and_discover(server)
            self.discovered_tools[server.id] = tools
        
        # Apply filtering
        filtered_tools = self._apply_tool_filtering(tools, server, agent_id, db)
        
        return filtered_tools
    
    async def _connect_and_discover(self, server: MCPServer) -> List[Dict[str, Any]]:
        """Connect to MCP server and discover tools."""
        if server.transport_type == 'stdio':
            return await self._connect_stdio(server)
        elif server.transport_type == 'streamable-http':
            return await self._connect_http(server)
        else:
            raise ValueError(f"Unsupported transport type: {server.transport_type}")
    
    async def _connect_stdio(self, server: MCPServer) -> List[Dict[str, Any]]:
        """Connect via stdio transport."""
        server_params = StdioServerParameters(
            command=server.command,
            args=server.args or [],
            env=server.env or {}
        )
        
        async with stdio_client(server_params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                
                # List tools
                tools_response = await session.list_tools()
                
                # Convert to our format
                tools = []
                for tool in tools_response.tools:
                    tools.append({
                        'tool_id': f"mcp_{server.server_name}_{tool.name}",
                        'name': tool.name,
                        'display_name': getattr(tool, 'title', tool.name),
                        'description': tool.description,
                        'input_schema': tool.inputSchema,
                        'mcp_server_id': server.id,
                        'mcp_server_name': server.server_name
                    })
                
                logger.info(f"Discovered {len(tools)} tools from MCP server: {server.server_name}")
                return tools
    
    async def _connect_http(self, server: MCPServer) -> List[Dict[str, Any]]:
        """Connect via streamable HTTP transport."""
        async with streamablehttp_client(server.server_url) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                
                tools_response = await session.list_tools()
                
                tools = []
                for tool in tools_response.tools:
                    tools.append({
                        'tool_id': f"mcp_{server.server_name}_{tool.name}",
                        'name': tool.name,
                        'display_name': getattr(tool, 'title', tool.name),
                        'description': tool.description,
                        'input_schema': tool.inputSchema,
                        'mcp_server_id': server.id,
                        'mcp_server_name': server.server_name
                    })
                
                return tools
    
    def _apply_tool_filtering(
        self, 
        tools: List[Dict], 
        server: MCPServer,
        agent_id: int,
        db: Session
    ) -> List[Dict]:
        """Apply tool filtering based on server and agent configuration."""
        # Get agent-specific overrides
        assignment = db.query(AgentMCPServer).filter(
            AgentMCPServer.agent_id == agent_id,
            AgentMCPServer.mcp_server_id == server.id
        ).first()
        
        # Determine allowed and blocked lists
        allowed = None
        blocked = None
        
        if assignment and assignment.allowed_tools_override:
            allowed = set(assignment.allowed_tools_override)
        elif server.allowed_tools:
            allowed = set(server.allowed_tools)
        
        if assignment and assignment.blocked_tools_override:
            blocked = set(assignment.blocked_tools_override)
        elif server.blocked_tools:
            blocked = set(server.blocked_tools)
        
        # Apply filtering
        filtered = []
        for tool in tools:
            tool_name = tool['name']
            
            # Check whitelist
            if allowed and tool_name not in allowed:
                continue
            
            # Check blacklist
            if blocked and tool_name in blocked:
                continue
            
            filtered.append(tool)
        
        logger.debug(
            f"Filtered MCP tools for agent {agent_id}, server {server.server_name}: "
            f"{len(tools)} -> {len(filtered)}"
        )
        
        return filtered
    
    async def call_mcp_tool(
        self,
        mcp_server_id: int,
        tool_name: str,
        arguments: Dict[str, Any],
        db: Session
    ) -> Any:
        """
        Call a tool on an MCP server.
        
        Args:
            mcp_server_id: MCP server ID
            tool_name: Tool name
            arguments: Tool arguments
            db: Database session
            
        Returns:
            Tool result
        """
        server = db.query(MCPServer).filter(MCPServer.id == mcp_server_id).first()
        if not server:
            raise ValueError(f"MCP server not found: {mcp_server_id}")
        
        # Connect and call
        if server.transport_type == 'stdio':
            result = await self._call_stdio_tool(server, tool_name, arguments)
        elif server.transport_type == 'streamable-http':
            result = await self._call_http_tool(server, tool_name, arguments)
        else:
            raise ValueError(f"Unsupported transport: {server.transport_type}")
        
        return result
    
    async def _call_stdio_tool(
        self, 
        server: MCPServer, 
        tool_name: str, 
        arguments: Dict
    ) -> Any:
        """Call tool via stdio transport."""
        server_params = StdioServerParameters(
            command=server.command,
            args=server.args or [],
            env=server.env or {}
        )
        
        async with stdio_client(server_params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(tool_name, arguments)
                return result
    
    async def _call_http_tool(
        self, 
        server: MCPServer, 
        tool_name: str, 
        arguments: Dict
    ) -> Any:
        """Call tool via HTTP transport."""
        async with streamablehttp_client(server.server_url) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(tool_name, arguments)
                return result


# Singleton instance
_mcp_client_manager = None

def get_mcp_client_manager() -> MCPClientManager:
    """Get singleton MCP client manager instance."""
    global _mcp_client_manager
    if _mcp_client_manager is None:
        _mcp_client_manager = MCPClientManager()
    return _mcp_client_manager
```

---

## Integration with Existing Tool System

### Update `modules/tools/workflow_nodes.py`
```python
class ToolWorkflowNodes:
    def get_available_tools(self) -> List[str]:
        """Get available tools from existing registry, including MCP admin tools and MCP servers."""
        try:
            # Get ecosystem tools from the database
            ecosystem_tools = self.tool_manager.get_ecosystem_tools(self.ecosystem_id)
            tool_ids = [t['tool_id'] for t in ecosystem_tools if t.get('is_enabled')]
            
            # Add MCP admin tools
            from modules.tools.mcp_admin_tools import get_mcp_admin_tools
            mcp_tools = get_mcp_admin_tools()
            mcp_tool_names = [tool.name for tool in mcp_tools]
            
            # NEW: Add MCP server tools (if agent context available)
            mcp_server_tools = []
            if hasattr(self, 'agent_id') and self.agent_id:
                from modules.mcp.client_manager import get_mcp_client_manager
                mcp_client = get_mcp_client_manager()
                
                # Get tools from MCP servers
                db = SessionLocal()
                try:
                    mcp_server_tool_defs = await mcp_client.get_agent_mcp_tools(
                        self.agent_id, db
                    )
                    mcp_server_tools = [t['tool_id'] for t in mcp_server_tool_defs]
                finally:
                    db.close()
            
            # Combine all lists
            all_tools = list(set(tool_ids + mcp_tool_names + mcp_server_tools))
            
            logger.debug(
                f"Available tools for ecosystem {self.ecosystem_id}: {len(all_tools)} total "
                f"({len(tool_ids)} ecosystem + {len(mcp_tool_names)} MCP + "
                f"{len(mcp_server_tools)} MCP servers)"
            )
            
            return all_tools
        except Exception as e:
            logger.error(f"Failed to get available tools: {e}")
            return []
```

---

## Frontend UI

### Ecosystem Settings - MCP Servers Tab
```typescript
// frontend/src/pages/EcosystemSettings.tsx

interface MCPServerConfig {
  id?: number;
  server_name: string;
  display_name: string;
  description: string;
  transport_type: 'stdio' | 'streamable-http' | 'sse';
  
  // Stdio config
  command?: string;
  args?: string[];
  env?: Record<string, string>;
  
  // HTTP config
  server_url?: string;
  
  // Authentication
  auth_type?: 'none' | 'bearer' | 'oauth2' | 'api_key';
  auth_config?: any;
  
  // Availability
  availability_scope: 'all_agents' | 'primary_agent_only' | 'specific_agents';
  default_enabled: boolean;
  
  // Filtering
  allowed_tools?: string[];
  blocked_tools?: string[];
}

const MCPServersTab: React.FC = () => {
  const [servers, setServers] = useState<MCPServerConfig[]>([]);
  const [showAddDialog, setShowAddDialog] = useState(false);
  
  // Predefined server templates
  const serverTemplates = [
    {
      name: 'sqlite',
      display_name: 'SQLite Database',
      command: 'uvx',
      args: ['mcp-server-sqlite', '--db-path', './database.db']
    },
    {
      name: 'github',
      display_name: 'GitHub Integration',
      command: 'npx',
      args: ['-y', '@modelcontextprotocol/server-github']
    },
    {
      name: 'puppeteer',
      display_name: 'Browser Automation',
      command: 'npx',
      args: ['-y', '@modelcontextprotocol/server-puppeteer']
    }
  ];
  
  return (
    <Box>
      <Typography variant="h6">MCP Servers</Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
        Connect to external Model Context Protocol servers for additional tools and resources
      </Typography>
      
      {/* Server List */}
      <List>
        {servers.map((server) => (
          <ListItem key={server.id}>
            <ListItemText
              primary={server.display_name}
              secondary={
                <>
                  {server.description}<br/>
                  Transport: {server.transport_type} | 
                  Availability: {server.availability_scope}
                </>
              }
            />
            <ListItemSecondaryAction>
              <IconButton onClick={() => handleEdit(server)}>
                <EditIcon />
              </IconButton>
              <IconButton onClick={() => handleDelete(server.id)}>
                <DeleteIcon />
              </IconButton>
            </ListItemSecondaryAction>
          </ListItem>
        ))}
      </List>
      
      {/* Add Server Button */}
      <Button
        startIcon={<AddIcon />}
        onClick={() => setShowAddDialog(true)}
      >
        Add MCP Server
      </Button>
      
      {/* Add/Edit Dialog */}
      <Dialog open={showAddDialog} onClose={() => setShowAddDialog(false)}>
        {/* Form for adding/editing MCP server */}
      </Dialog>
    </Box>
  );
};
```

### Agent Settings - Assigned MCP Servers
```typescript
// frontend/src/pages/AgentSettings.tsx

const AgentMCPServersTab: React.FC<{agentId: number}> = ({ agentId }) => {
  const [availableServers, setAvailableServers] = useState<MCPServerConfig[]>([]);
  const [assignedServers, setAssignedServers] = useState<AgentMCPServerAssignment[]>([]);
  
  return (
    <Box>
      <Typography variant="h6">MCP Server Access</Typography>
      
      {/* List of assigned servers */}
      <List>
        {assignedServers.map((assignment) => (
          <ListItem key={assignment.mcp_server_id}>
            <ListItemIcon>
              <Checkbox
                checked={assignment.is_enabled}
                onChange={() => toggleServer(assignment.id)}
              />
            </ListItemIcon>
            <ListItemText
              primary={assignment.mcp_server.display_name}
              secondary={`Priority: ${assignment.priority}`}
            />
          </ListItem>
        ))}
      </List>
      
      {/* Add server button */}
      <Button onClick={() => setShowAssignDialog(true)}>
        Assign MCP Server
      </Button>
    </Box>
  );
};
```

---

## API Endpoints

### `modules/api/mcp_servers.py`
```python
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List

from modules.database import get_db
from modules.models import MCPServer, AgentMCPServer, User
from modules.auth import current_active_user
from pydantic import BaseModel

router = APIRouter(prefix="/mcp-servers", tags=["mcp"])


class MCPServerCreate(BaseModel):
    server_name: str
    display_name: str
    description: str = None
    transport_type: str = "stdio"
    command: str = None
    args: List[str] = None
    env: dict = None
    server_url: str = None
    availability_scope: str = "all_agents"
    default_enabled: bool = True


@router.get("/ecosystem/{ecosystem_id}")
def list_ecosystem_mcp_servers(
    ecosystem_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """List all MCP servers for an ecosystem."""
    servers = db.query(MCPServer).filter(
        MCPServer.ecosystem_id == ecosystem_id,
        MCPServer.is_active == True
    ).all()
    
    return [server.to_dict() for server in servers]


@router.post("/ecosystem/{ecosystem_id}")
def create_mcp_server(
    ecosystem_id: int,
    server_config: MCPServerCreate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """Create a new MCP server configuration."""
    server = MCPServer(
        ecosystem_id=ecosystem_id,
        created_by_user_id=user.id,
        **server_config.dict()
    )
    
    db.add(server)
    db.commit()
    db.refresh(server)
    
    return server.to_dict()


@router.get("/agent/{agent_id}")
async def list_agent_mcp_servers(
    agent_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """List MCP servers assigned to an agent with discovered tools."""
    from modules.mcp.client_manager import get_mcp_client_manager
    
    mcp_client = get_mcp_client_manager()
    tools = await mcp_client.get_agent_mcp_tools(agent_id, db)
    
    return tools
```

---

## Configuration Examples

### Example 1: SQLite Database Server
```json
{
  "server_name": "sqlite",
  "display_name": "SQLite Database",
  "description": "Query internal SQLite database",
  "transport_type": "stdio",
  "command": "uvx",
  "args": ["mcp-server-sqlite", "--db-path", "/app/data/analytics.db"],
  "availability_scope": "specific_agents",
  "default_enabled": false,
  "allowed_tools": ["read_query", "write_query", "list_tables"]
}
```

### Example 2: GitHub Integration
```json
{
  "server_name": "github",
  "display_name": "GitHub API",
  "description": "Interact with GitHub repositories",
  "transport_type": "stdio",
  "command": "npx",
  "args": ["-y", "@modelcontextprotocol/server-github"],
  "env": {
    "GITHUB_TOKEN": "${secrets.github_token}"
  },
  "availability_scope": "all_agents",
  "default_enabled": true,
  "blocked_tools": ["delete_repository"]
}
```

### Example 3: Custom HTTP Server
```json
{
  "server_name": "analytics",
  "display_name": "Analytics API",
  "description": "Custom analytics server",
  "transport_type": "streamable-http",
  "server_url": "https://analytics.company.com/mcp",
  "auth_type": "bearer",
  "auth_config": {
    "token": "${secrets.analytics_token}"
  },
  "availability_scope": "primary_agent_only",
  "default_enabled": true
}
```

---

## Implementation Roadmap

### Phase 1: Core Infrastructure (2 weeks)
- [ ] Database schema and migrations
- [ ] SQLAlchemy models
- [ ] `MCPClientManager` implementation
- [ ] Basic stdio transport support
- [ ] Unit tests

### Phase 2: API & Integration (2 weeks)
- [ ] API endpoints for MCP server CRUD
- [ ] Integration with `ToolWorkflowNodes`
- [ ] Tool discovery and caching
- [ ] Integration tests

### Phase 3: Frontend UI (2 weeks)
- [ ] Ecosystem settings - MCP servers tab
- [ ] Agent settings - MCP server assignments
- [ ] Server templates and wizards
- [ ] Tool filtering UI

### Phase 4: Advanced Features (2 weeks)
- [ ] HTTP/SSE transport support
- [ ] OAuth2 authentication
- [ ] Resource and prompt discovery
- [ ] Tool usage analytics

### Phase 5: Polish & Documentation (1 week)
- [ ] User documentation
- [ ] Admin guides
- [ ] Example MCP server configurations
- [ ] Migration guides

---

## Success Metrics

### Technical
- **<100ms** tool discovery latency (cached)
- **>99% uptime** for MCP connections
- **Zero data loss** on connection failures

### Business
- **Ecosystem extensibility**: Users can add tools without code changes
- **Reduced development time**: New integrations in minutes, not weeks
- **Increased adoption**: More use cases supported out-of-box

---

## Security Considerations

### 1. Credential Management
- **Encrypt** `auth_config` at rest
- **Use secrets manager** for sensitive values
- **Rotate** credentials regularly

### 2. Network Security
- **Validate** MCP server URLs
- **Enforce HTTPS** for HTTP transport
- **Rate limit** tool calls

### 3. Tool Filtering
- **Whitelist by default** for sensitive operations
- **Audit log** all tool calls
- **Role-based** tool access

### 4. Sandboxing
- **Isolate** stdio processes
- **Limit** resource consumption
- **Timeout** long-running tools

---

## Related Documents
- [Dynamic Tool Loading](./DYNAMIC_TOOL_LOADING.md) - Contextual tool selection
- [Cascading Configuration](./CASCADING_CONFIG.md) - Configuration hierarchy
- [Tool Registry Architecture](./TOOL_REGISTRY.md) - Internal tool system

---

## References
- [MCP Specification](https://modelcontextprotocol.io/specification)
- [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)
- [MCP Best Practices](https://github.com/microsoft/mcp-for-beginners)

---

## Changelog
- **2025-10-10**: Initial design document

