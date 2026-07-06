# LangGraph Migration: Database Changes

## Overview

This document details all the database schema changes, migration scripts, and data transformation requirements for the LangGraph migration. The changes are designed to support the new LangGraph architecture while preserving existing data and functionality.

## 🗄️ Current Database Schema

### Core Tables

```sql
-- Current conversation and message structure
conversations
├── id (PK)
├── agent_id (FK)
├── ecosystem_id (FK)
├── title
├── status
├── created_at
├── updated_at
└── conversation_metadata (JSONB)

messages
├── id (PK)
├── conversation_id (FK)
├── sender
├── content
├── content_type
├── role
├── tokens_used
├── model_used
├── provider_used
├── created_at
└── message_metadata (JSONB)

agents
├── id (PK)
├── name
├── persona
├── instructions
├── provider
├── model
├── tools (JSONB)
├── ecosystem_id (FK)
├── is_platform_agent
├── confidence
├── response_format
└── created_at

ecosystem_tool_configs
├── id (PK)
├── ecosystem_id (FK)
├── tool_name
├── is_enabled
├── api_key
├── api_keys (JSONB)
├── config_data (JSONB)
├── usage_limits (JSONB)
├── when_to_use_prompt
├── how_to_use_prompt
└── system_prompt_addition
```

## 🔄 New Database Schema

### 1. LangGraph Agent Configuration

```sql
-- New table for LangGraph agent configuration
langgraph_agents
├── id (PK)
├── agent_id (FK -> agents.id)
├── agent_type (conversational, tool_using, specialized)
├── graph_config (JSONB)
├── execution_config (JSONB)
├── memory_config (JSONB)
├── tool_config (JSONB)
├── created_at
└── updated_at

-- Graph configuration details
graph_config JSONB structure:
{
  "nodes": ["agent", "tools", "memory"],
  "edges": [
    {"from": "agent", "to": "tools"},
    {"from": "tools", "to": "agent"}
  ],
  "entry_point": "agent",
  "end_conditions": ["max_iterations", "final_response"]
}

-- Execution configuration details
execution_config JSONB structure:
{
  "max_iterations": 10,
  "tool_timeout": 30,
  "temperature": 0.7,
  "streaming": true,
  "checkpointing": true,
  "error_handling": "graceful"
}

-- Memory configuration details
memory_config JSONB structure:
{
  "type": "conversation",
  "max_messages": 20,
  "persistence": "checkpoint",
  "summarization": false,
  "context_window": 1000
}

-- Tool configuration details
tool_config JSONB structure:
{
  "enabled_tools": ["tavily_search_tool", "wikipedia_tool"],
  "tool_ordering": ["search", "research", "synthesis"],
  "fallback_strategy": "skip",
  "error_handling": "continue"
}
```

### 2. Conversation State Management

```sql
-- New table for conversation state persistence
conversation_states
├── id (PK)
├── conversation_id (FK -> conversations.id)
├── state_hash (for deduplication)
├── state_data (JSONB)
├── iteration_count
├── current_node
├── tool_executions (JSONB)
├── memory_snapshot (JSONB)
├── created_at
└── updated_at

-- State data structure
state_data JSONB structure:
{
  "messages": [
    {
      "type": "human",
      "content": "Hello",
      "timestamp": "2025-08-20T20:00:00Z"
    },
    {
      "type": "ai",
      "content": "Hi there!",
      "timestamp": "2025-08-20T20:00:01Z"
    }
  ],
  "tools": ["tavily_search_tool"],
  "agent_config": {...},
  "tool_results": [],
  "iteration_count": 1,
  "max_iterations": 10
}

-- Tool executions structure
tool_executions JSONB structure:
[
  {
    "tool_name": "tavily_search_tool",
    "input": {"query": "AI news"},
    "output": "Found 5 articles...",
    "execution_time_ms": 500,
    "success": true,
    "timestamp": "2025-08-20T20:00:02Z"
  }
]

-- Memory snapshot structure
memory_snapshot JSONB structure:
{
  "conversation_summary": "User asked about AI news",
  "key_points": ["AI developments", "Industry trends"],
  "context_length": 150,
  "relevance_score": 0.85
}
```

### 3. Tool Execution Tracking

```sql
-- New table for detailed tool execution tracking
tool_executions
├── id (PK)
├── conversation_id (FK -> conversations.id)
├── agent_id (FK -> agents.id)
├── tool_name
├── tool_input (JSONB)
├── tool_output (JSONB)
├── execution_time_ms
├── success
├── error_message
├── ecosystem_id (FK)
├── iteration_number
├── created_at
└── metadata (JSONB)

-- Tool input/output structure
tool_input JSONB structure:
{
  "query": "latest AI news",
  "max_results": 5,
  "ecosystem_id": 1,
  "user_context": "research assistant"
}

tool_output JSONB structure:
{
  "results": [
    {
      "title": "AI Breakthrough in Healthcare",
      "url": "https://example.com/article1",
      "snippet": "Researchers discover..."
    }
  ],
  "total_results": 5,
  "search_time_ms": 250
}

metadata JSONB structure:
{
  "tool_version": "1.2.0",
  "api_calls": 1,
  "cache_hit": false,
  "rate_limit_info": {...}
}
```

### 4. Agent Performance Metrics

```sql
-- New table for agent performance tracking
agent_metrics
├── id (PK)
├── agent_id (FK -> agents.id)
├── ecosystem_id (FK)
├── metric_date (date)
├── total_requests
├── successful_requests
├── failed_requests
├── average_response_time_ms
├── p95_response_time_ms
├── tool_execution_count
├── tool_success_count
├── memory_usage_mb
├── created_at
└── updated_at

-- Hourly metrics for detailed analysis
agent_metrics_hourly
├── id (PK)
├── agent_id (FK -> agents.id)
├── ecosystem_id (FK)
├── metric_hour (timestamp)
├── request_count
├── success_count
├── failure_count
├── avg_response_time_ms
├── tool_executions
├── memory_usage_mb
└── created_at
```

## 🔄 Migration Scripts

### 1. Schema Migration

```sql
-- Migration script for adding LangGraph tables
-- File: migrations/001_add_langgraph_tables.sql

-- Create LangGraph agent configuration table
CREATE TABLE IF NOT EXISTS langgraph_agents (
    id SERIAL PRIMARY KEY,
    agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    agent_type VARCHAR(50) NOT NULL DEFAULT 'conversational',
    graph_config JSONB NOT NULL DEFAULT '{}',
    execution_config JSONB NOT NULL DEFAULT '{}',
    memory_config JSONB NOT NULL DEFAULT '{}',
    tool_config JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Create conversation states table
CREATE TABLE IF NOT EXISTS conversation_states (
    id SERIAL PRIMARY KEY,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    state_hash VARCHAR(64) NOT NULL,
    state_data JSONB NOT NULL DEFAULT '{}',
    iteration_count INTEGER NOT NULL DEFAULT 0,
    current_node VARCHAR(100),
    tool_executions JSONB NOT NULL DEFAULT '[]',
    memory_snapshot JSONB NOT NULL DEFAULT '{}',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Create tool executions table
CREATE TABLE IF NOT EXISTS tool_executions (
    id SERIAL PRIMARY KEY,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    tool_name VARCHAR(100) NOT NULL,
    tool_input JSONB NOT NULL DEFAULT '{}',
    tool_output JSONB NOT NULL DEFAULT '{}',
    execution_time_ms INTEGER NOT NULL DEFAULT 0,
    success BOOLEAN NOT NULL DEFAULT true,
    error_message TEXT,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id) ON DELETE CASCADE,
    iteration_number INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    metadata JSONB NOT NULL DEFAULT '{}'
);

-- Create agent metrics tables
CREATE TABLE IF NOT EXISTS agent_metrics (
    id SERIAL PRIMARY KEY,
    agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id) ON DELETE CASCADE,
    metric_date DATE NOT NULL,
    total_requests INTEGER NOT NULL DEFAULT 0,
    successful_requests INTEGER NOT NULL DEFAULT 0,
    failed_requests INTEGER NOT NULL DEFAULT 0,
    average_response_time_ms INTEGER NOT NULL DEFAULT 0,
    p95_response_time_ms INTEGER NOT NULL DEFAULT 0,
    tool_execution_count INTEGER NOT NULL DEFAULT 0,
    tool_success_count INTEGER NOT NULL DEFAULT 0,
    memory_usage_mb DECIMAL(10,2) NOT NULL DEFAULT 0,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS agent_metrics_hourly (
    id SERIAL PRIMARY KEY,
    agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id) ON DELETE CASCADE,
    metric_hour TIMESTAMP WITH TIME ZONE NOT NULL,
    request_count INTEGER NOT NULL DEFAULT 0,
    success_count INTEGER NOT NULL DEFAULT 0,
    failure_count INTEGER NOT NULL DEFAULT 0,
    avg_response_time_ms INTEGER NOT NULL DEFAULT 0,
    tool_executions INTEGER NOT NULL DEFAULT 0,
    memory_usage_mb DECIMAL(10,2) NOT NULL DEFAULT 0,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Add indexes for performance
CREATE INDEX idx_langgraph_agents_agent_id ON langgraph_agents(agent_id);
CREATE INDEX idx_conversation_states_conversation_id ON conversation_states(conversation_id);
CREATE INDEX idx_conversation_states_state_hash ON conversation_states(state_hash);
CREATE INDEX idx_tool_executions_conversation_id ON tool_executions(conversation_id);
CREATE INDEX idx_tool_executions_agent_id ON tool_executions(agent_id);
CREATE INDEX idx_tool_executions_tool_name ON tool_executions(tool_name);
CREATE INDEX idx_agent_metrics_agent_date ON agent_metrics(agent_id, metric_date);
CREATE INDEX idx_agent_metrics_hourly_agent_hour ON agent_metrics_hourly(agent_id, metric_hour);

-- Add unique constraints
ALTER TABLE langgraph_agents ADD CONSTRAINT unique_agent_langgraph UNIQUE (agent_id);
ALTER TABLE conversation_states ADD CONSTRAINT unique_conversation_state_hash UNIQUE (conversation_id, state_hash);
```

### 2. Data Migration

```python
# Migration script for existing data
# File: scripts/migrate_to_langgraph.py

import psycopg2
import json
from datetime import datetime
from typing import Dict, Any, List

class LangGraphDataMigrator:
    """Migrates existing data to new LangGraph schema."""
    
    def __init__(self, db_connection):
        self.db = db_connection
        self.cursor = db_connection.cursor()
    
    def migrate_agents(self):
        """Migrate existing agents to LangGraph configuration."""
        print("Migrating agents to LangGraph configuration...")
        
        # Get all existing agents
        self.cursor.execute("""
            SELECT id, provider, model, tools, instructions, confidence, response_format
            FROM agents
            WHERE id NOT IN (SELECT agent_id FROM langgraph_agents)
        """)
        
        agents = self.cursor.fetchall()
        
        for agent_id, provider, model, tools, instructions, confidence, response_format in agents:
            # Create default LangGraph configuration
            langgraph_config = self._create_default_langgraph_config(
                provider, model, tools, instructions, confidence, response_format
            )
            
            # Insert LangGraph configuration
            self.cursor.execute("""
                INSERT INTO langgraph_agents (
                    agent_id, agent_type, graph_config, execution_config, 
                    memory_config, tool_config
                ) VALUES (%s, %s, %s, %s, %s, %s)
            """, (
                agent_id,
                'tool_using' if tools else 'conversational',
                json.dumps(langgraph_config['graph']),
                json.dumps(langgraph_config['execution']),
                json.dumps(langgraph_config['memory']),
                json.dumps(langgraph_config['tools'])
            ))
        
        self.db.commit()
        print(f"Migrated {len(agents)} agents to LangGraph configuration")
    
    def _create_default_langgraph_config(self, provider, model, tools, instructions, confidence, response_format):
        """Create default LangGraph configuration for existing agent."""
        
        # Determine agent type based on tools
        agent_type = 'tool_using' if tools and len(tools) > 0 else 'conversational'
        
        # Parse tools if they exist
        tool_list = []
        if tools:
            try:
                if isinstance(tools, str):
                    tool_list = json.loads(tools)
                elif isinstance(tools, list):
                    tool_list = tools
            except:
                tool_list = []
        
        # Create graph configuration
        if agent_type == 'tool_using':
            graph_config = {
                "nodes": ["agent", "tools"],
                "edges": [
                    {"from": "agent", "to": "tools"},
                    {"from": "tools", "to": "agent"}
                ],
                "entry_point": "agent",
                "end_conditions": ["max_iterations", "final_response"]
            }
        else:
            graph_config = {
                "nodes": ["agent"],
                "edges": [],
                "entry_point": "agent",
                "end_conditions": ["max_iterations", "final_response"]
            }
        
        # Create execution configuration
        execution_config = {
            "max_iterations": 10,
            "tool_timeout": 30,
            "temperature": confidence or 0.7,
            "streaming": True,
            "checkpointing": True,
            "error_handling": "graceful"
        }
        
        # Create memory configuration
        memory_config = {
            "type": "conversation",
            "max_messages": 20,
            "persistence": "checkpoint",
            "summarization": False,
            "context_window": 1000
        }
        
        # Create tool configuration
        tool_config = {
            "enabled_tools": tool_list,
            "tool_ordering": tool_list,
            "fallback_strategy": "skip",
            "error_handling": "continue"
        }
        
        return {
            'graph': graph_config,
            'execution': execution_config,
            'memory': memory_config,
            'tools': tool_config
        }
    
    def migrate_conversations(self):
        """Migrate existing conversations to new state format."""
        print("Migrating conversations to new state format...")
        
        # Get all existing conversations
        self.cursor.execute("""
            SELECT c.id, c.agent_id, c.ecosystem_id, 
                   COUNT(m.id) as message_count
            FROM conversations c
            LEFT JOIN messages m ON c.id = m.conversation_id
            GROUP BY c.id, c.agent_id, c.ecosystem_id
        """)
        
        conversations = self.cursor.fetchall()
        
        for conv_id, agent_id, ecosystem_id, message_count in conversations:
            # Create initial state for conversation
            initial_state = self._create_initial_state(conv_id, agent_id, ecosystem_id)
            
            # Insert conversation state
            self.cursor.execute("""
                INSERT INTO conversation_states (
                    conversation_id, state_hash, state_data, iteration_count, current_node
                ) VALUES (%s, %s, %s, %s, %s)
            """, (
                conv_id,
                f"initial_{conv_id}",
                json.dumps(initial_state),
                0,
                'agent'
            ))
        
        self.db.commit()
        print(f"Migrated {len(conversations)} conversations to new state format")
    
    def _create_initial_state(self, conv_id, agent_id, ecosystem_id):
        """Create initial state for existing conversation."""
        
        # Get conversation messages
        self.cursor.execute("""
            SELECT sender, content, role, created_at
            FROM messages
            WHERE conversation_id = %s
            ORDER BY created_at
        """, (conv_id,))
        
        messages = self.cursor.fetchall()
        
        # Convert to state format
        state_messages = []
        for sender, content, role, created_at in messages:
            message_type = 'human' if sender == 'user' else 'ai'
            state_messages.append({
                'type': message_type,
                'content': content,
                'timestamp': created_at.isoformat()
            })
        
        # Create state data
        state_data = {
            'messages': state_messages,
            'tools': [],
            'agent_config': {'agent_id': agent_id, 'ecosystem_id': ecosystem_id},
            'tool_results': [],
            'iteration_count': 0,
            'max_iterations': 10
        }
        
        return state_data
    
    def run_migration(self):
        """Run complete migration."""
        print("Starting LangGraph data migration...")
        
        try:
            # Migrate agents first
            self.migrate_agents()
            
            # Migrate conversations
            self.migrate_conversations()
            
            print("Migration completed successfully!")
            
        except Exception as e:
            print(f"Migration failed: {e}")
            self.db.rollback()
            raise

if __name__ == "__main__":
    # Connect to database
    db_conn = psycopg2.connect(
        host="localhost",
        database="laborforge",
        user="postgres",
        password="postgres"
    )
    
    # Run migration
    migrator = LangGraphDataMigrator(db_conn)
    migrator.run_migration()
    
    # Close connection
    db_conn.close()
```

## 🔧 Database Integration Changes

### 1. New Database Models

```python
# File: modules/models.py (additions)

from sqlalchemy import Column, Integer, String, Text, Boolean, DateTime, JSON, ForeignKey, Date, Numeric
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

class LangGraphAgent(Base):
    """LangGraph agent configuration."""
    __tablename__ = 'langgraph_agents'
    
    id = Column(Integer, primary_key=True)
    agent_id = Column(Integer, ForeignKey('agents.id', ondelete='CASCADE'), nullable=False)
    agent_type = Column(String(50), nullable=False, default='conversational')
    graph_config = Column(JSON, nullable=False, default={})
    execution_config = Column(JSON, nullable=False, default={})
    memory_config = Column(JSON, nullable=False, default={})
    tool_config = Column(JSON, nullable=False, default={})
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    
    # Relationships
    agent = relationship("Agent", back_populates="langgraph_config")
    
    def __repr__(self):
        return f"<LangGraphAgent(id={self.id}, agent_id={self.agent_id}, type={self.agent_type})>"

class ConversationState(Base):
    """Conversation state persistence."""
    __tablename__ = 'conversation_states'
    
    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, ForeignKey('conversations.id', ondelete='CASCADE'), nullable=False)
    state_hash = Column(String(64), nullable=False)
    state_data = Column(JSON, nullable=False, default={})
    iteration_count = Column(Integer, nullable=False, default=0)
    current_node = Column(String(100))
    tool_executions = Column(JSON, nullable=False, default=[])
    memory_snapshot = Column(JSON, nullable=False, default={})
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    
    # Relationships
    conversation = relationship("Conversation", back_populates="states")
    
    def __repr__(self):
        return f"<ConversationState(id={self.id}, conversation_id={self.conversation_id})>"

class ToolExecution(Base):
    """Tool execution tracking."""
    __tablename__ = 'tool_executions'
    
    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, ForeignKey('conversations.id', ondelete='CASCADE'), nullable=False)
    agent_id = Column(Integer, ForeignKey('agents.id', ondelete='CASCADE'), nullable=False)
    tool_name = Column(String(100), nullable=False)
    tool_input = Column(JSON, nullable=False, default={})
    tool_output = Column(JSON, nullable=False, default={})
    execution_time_ms = Column(Integer, nullable=False, default=0)
    success = Column(Boolean, nullable=False, default=True)
    error_message = Column(Text)
    ecosystem_id = Column(Integer, ForeignKey('ecosystems.id', ondelete='CASCADE'), nullable=False)
    iteration_number = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    metadata = Column(JSON, nullable=False, default={})
    
    # Relationships
    conversation = relationship("Conversation", back_populates="tool_executions")
    agent = relationship("Agent", back_populates="tool_executions")
    ecosystem = relationship("Ecosystem", back_populates="tool_executions")
    
    def __repr__(self):
        return f"<ToolExecution(id={self.id}, tool={self.tool_name}, success={self.success})>"

class AgentMetrics(Base):
    """Agent performance metrics."""
    __tablename__ = 'agent_metrics'
    
    id = Column(Integer, primary_key=True)
    agent_id = Column(Integer, ForeignKey('agents.id', ondelete='CASCADE'), nullable=False)
    ecosystem_id = Column(Integer, ForeignKey('ecosystems.id', ondelete='CASCADE'), nullable=False)
    metric_date = Column(Date, nullable=False)
    total_requests = Column(Integer, nullable=False, default=0)
    successful_requests = Column(Integer, nullable=False, default=0)
    failed_requests = Column(Integer, nullable=False, default=0)
    average_response_time_ms = Column(Integer, nullable=False, default=0)
    p95_response_time_ms = Column(Integer, nullable=False, default=0)
    tool_execution_count = Column(Integer, nullable=False, default=0)
    tool_success_count = Column(Integer, nullable=False, default=0)
    memory_usage_mb = Column(Numeric(10, 2), nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    
    # Relationships
    agent = relationship("Agent", back_populates="metrics")
    ecosystem = relationship("Ecosystem", back_populates="agent_metrics")
    
    def __repr__(self):
        return f"<AgentMetrics(agent_id={self.agent_id}, date={self.metric_date})>"
```

### 2. Updated Existing Models

```python
# File: modules/models.py (updates)

class Agent(Base):
    """Agent model with LangGraph support."""
    __tablename__ = 'agents'
    
    # ... existing fields ...
    
    # New relationships
    langgraph_config = relationship("LangGraphAgent", back_populates="agent", uselist=False)
    tool_executions = relationship("ToolExecution", back_populates="agent")
    metrics = relationship("AgentMetrics", back_populates="agent")
    
    def get_langgraph_config(self):
        """Get LangGraph configuration for this agent."""
        if hasattr(self, 'langgraph_config') and self.langgraph_config:
            return self.langgraph_config
        return None
    
    def is_langgraph_agent(self):
        """Check if this agent uses LangGraph."""
        return self.get_langgraph_config() is not None

class Conversation(Base):
    """Conversation model with state management."""
    __tablename__ = 'conversations'
    
    # ... existing fields ...
    
    # New relationships
    states = relationship("ConversationState", back_populates="conversation")
    tool_executions = relationship("ToolExecution", back_populates="conversation")
    
    def get_current_state(self):
        """Get the current state for this conversation."""
        if self.states:
            return max(self.states, key=lambda s: s.updated_at)
        return None
    
    def is_langgraph_conversation(self):
        """Check if this conversation uses LangGraph."""
        return self.get_current_state() is not None
```

## 📊 Data Migration Strategy

### 1. Migration Phases

#### Phase 1: Schema Creation
- **Create new tables** with proper constraints and indexes
- **Validate schema** with test data
- **Set up foreign key relationships**

#### Phase 2: Data Migration
- **Migrate existing agents** to LangGraph configuration
- **Create initial states** for existing conversations
- **Preserve all existing data** in new format

#### Phase 3: Validation
- **Verify data integrity** after migration
- **Test new functionality** with migrated data
- **Performance testing** with new schema

### 2. Rollback Strategy

#### Schema Rollback
```sql
-- Rollback script for schema changes
-- File: migrations/rollback_langgraph_schema.sql

-- Drop new tables
DROP TABLE IF EXISTS agent_metrics_hourly;
DROP TABLE IF EXISTS agent_metrics;
DROP TABLE IF EXISTS tool_executions;
DROP TABLE IF EXISTS conversation_states;
DROP TABLE IF EXISTS langgraph_agents;

-- Remove new columns from existing tables (if any were added)
-- ALTER TABLE agents DROP COLUMN IF EXISTS langgraph_enabled;
```

#### Data Rollback
```python
# Rollback script for data migration
# File: scripts/rollback_langgraph_data.py

def rollback_agent_migration():
    """Rollback agent migration to LangGraph."""
    # Remove LangGraph configurations
    cursor.execute("DELETE FROM langgraph_agents")
    
    # Reset agent configurations to defaults
    # (implementation depends on what was changed)

def rollback_conversation_migration():
    """Rollback conversation migration to LangGraph."""
    # Remove conversation states
    cursor.execute("DELETE FROM conversation_states")
    
    # Remove tool executions
    cursor.execute("DELETE FROM tool_executions")
    
    # Reset conversation configurations
    # (implementation depends on what was changed)
```

## 🔍 Monitoring & Validation

### 1. Migration Validation

```python
# Validation script for migration
# File: scripts/validate_langgraph_migration.py

def validate_agent_migration():
    """Validate that all agents were migrated correctly."""
    
    # Check that all agents have LangGraph config
    cursor.execute("""
        SELECT COUNT(*) as total_agents,
               COUNT(lg.id) as langgraph_agents
        FROM agents a
        LEFT JOIN langgraph_agents lg ON a.id = lg.agent_id
    """)
    
    result = cursor.fetchone()
    total_agents, langgraph_agents = result
    
    if total_agents != langgraph_agents:
        print(f"WARNING: {total_agents - langgraph_agents} agents not migrated")
        return False
    
    print(f"✅ All {total_agents} agents migrated successfully")
    return True

def validate_conversation_migration():
    """Validate that all conversations were migrated correctly."""
    
    # Check that all conversations have states
    cursor.execute("""
        SELECT COUNT(*) as total_conversations,
               COUNT(cs.id) as conversation_states
        FROM conversations c
        LEFT JOIN conversation_states cs ON c.id = cs.conversation_id
    """)
    
    result = cursor.fetchone()
    total_conversations, conversation_states = result
    
    if total_conversations != conversation_states:
        print(f"WARNING: {total_conversations - conversation_states} conversations not migrated")
        return False
    
    print(f"✅ All {total_conversations} conversations migrated successfully")
    return True

def validate_data_integrity():
    """Validate data integrity after migration."""
    
    # Check for orphaned records
    cursor.execute("""
        SELECT 'langgraph_agents' as table_name,
               COUNT(*) as orphaned_records
        FROM langgraph_agents lg
        LEFT JOIN agents a ON lg.agent_id = a.id
        WHERE a.id IS NULL
        
        UNION ALL
        
        SELECT 'conversation_states' as table_name,
               COUNT(*) as orphaned_records
        FROM conversation_states cs
        LEFT JOIN conversations c ON cs.conversation_id = c.id
        WHERE c.id IS NULL
    """)
    
    orphaned_records = cursor.fetchall()
    
    for table_name, count in orphaned_records:
        if count > 0:
            print(f"WARNING: {count} orphaned records in {table_name}")
            return False
    
    print("✅ No orphaned records found")
    return True
```

### 2. Performance Monitoring

```python
# Performance monitoring for new schema
# File: scripts/monitor_langgraph_performance.py

def monitor_query_performance():
    """Monitor query performance with new schema."""
    
    # Test agent configuration queries
    start_time = time.time()
    cursor.execute("""
        SELECT a.name, lg.agent_type, lg.execution_config
        FROM agents a
        JOIN langgraph_agents lg ON a.id = lg.agent_id
        WHERE a.ecosystem_id = 1
    """)
    agents = cursor.fetchall()
    agent_query_time = time.time() - start_time
    
    # Test conversation state queries
    start_time = time.time()
    cursor.execute("""
        SELECT c.id, cs.current_node, cs.iteration_count
        FROM conversations c
        JOIN conversation_states cs ON c.id = cs.conversation_id
        WHERE c.ecosystem_id = 1
        ORDER BY cs.updated_at DESC
        LIMIT 100
    """)
    conversations = cursor.fetchall()
    conversation_query_time = time.time() - start_time
    
    print(f"Agent query time: {agent_query_time:.3f}s")
    print(f"Conversation query time: {conversation_query_time:.3f}s")
    
    return {
        'agent_query_time': agent_query_time,
        'conversation_query_time': conversation_query_time
    }
```

## 📈 Success Metrics

### 1. Migration Success
- [ ] **100% of agents** migrated to LangGraph configuration
- [ ] **100% of conversations** have initial states
- [ ] **No data loss** during migration process
- [ ] **All relationships** properly maintained

### 2. Performance Metrics
- [ ] **Query performance** ≥ existing system
- [ ] **Storage efficiency** improved or maintained
- [ ] **Index performance** optimized for new queries
- [ ] **Connection pooling** working efficiently

### 3. Data Quality
- [ ] **Referential integrity** maintained
- [ ] **Data consistency** validated
- [ ] **No orphaned records** in new tables
- [ ] **Migration rollback** tested and working

## 🚨 Risk Mitigation

### 1. Data Backup
- **Complete database backup** before migration
- **Point-in-time recovery** capability
- **Migration testing** on copy of production data

### 2. Rollback Procedures
- **Schema rollback scripts** ready and tested
- **Data rollback procedures** documented
- **Quick rollback** capability if issues arise

### 3. Validation
- **Comprehensive testing** of migrated data
- **Performance validation** with new schema
- **User acceptance testing** with migrated data

## 🔍 Next Steps

1. **Review database changes** and provide feedback
2. **Approve schema modifications** and migration approach
3. **Set up migration environment** for testing
4. **Create migration timeline** and rollback procedures
5. **Begin schema migration** and data transformation 