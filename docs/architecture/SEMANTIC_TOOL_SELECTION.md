# Semantic Tool Selection - Custom Implementation

## Overview

This document describes LaborForge's **custom implementation** of semantic tool selection, inspired by [LangGraph BigTool](https://github.com/langchain-ai/langgraph-bigtool) patterns and best practices. This enables AI-powered tool selection for agents working with large tool sets (50+ tools).

**Implementation Note**: We researched LangGraph BigTool's architecture and learned from its patterns, but built this feature from scratch to meet LaborForge's specific requirements:
- Multi-tenancy with strict ecosystem isolation
- Dynamic embedding provider configuration (not hardcoded)
- Integration with existing MCP and dynamic tool systems
- Ecosystem-level and agent-level configuration
- No external dependencies beyond existing LangChain/pgvector stack

This enhancement augments the existing dynamic tool loading system with AI-powered tool discovery.

## Problem Statement

### Current State
- LaborForge's `DynamicToolLoader` uses pattern matching, role mapping, and task type categorization
- Works well for small-to-medium tool sets (< 50 tools)
- All enabled tools are loaded into agent context
- Limited by LLM context window size
- Selection is deterministic but not semantically aware

### Challenges with Large Tool Sets
1. **Context Window Limits**: Loading 100+ tool definitions exceeds most LLM context windows
2. **Cognitive Load**: Even if tools fit, too many options confuse the model
3. **Relevance**: Hard to determine which tools are actually relevant to a task
4. **MCP Scale**: External MCP servers can expose hundreds of tools
5. **Cost**: Unnecessary tokens in every request

## Solution: Semantic Tool Retrieval

### Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    Agent Invocation                          │
└─────────────────────┬───────────────────────────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────────────────────────┐
│              Dynamic Tool Loader (Existing)                  │
│  • Apply 4-level configuration hierarchy                     │
│  • Check permissions (agent, ecosystem)                      │
│  • Apply required/excluded lists                             │
│  • Get allowed tool set                                      │
└─────────────────────┬───────────────────────────────────────┘
                      │
                      ▼
                 Decision Point:
            Tool count > threshold?
                      │
        ┌─────────────┴─────────────┐
        │                           │
        ▼ NO                        ▼ YES
┌──────────────┐          ┌─────────────────────┐
│ Use all tools│          │ Semantic Retrieval   │
│   (current)  │          │   (NEW - BigTool)   │
└──────────────┘          └──────┬──────────────┘
                                 │
                                 ▼
                    ┌────────────────────────┐
                    │ Vector Search on:      │
                    │ • Task description     │
                    │ • Conversation context │
                    │ • Tool embeddings      │
                    └────────┬───────────────┘
                             │
                             ▼
                    ┌────────────────────────┐
                    │ Top N relevant tools   │
                    │ (e.g., 10-15 tools)    │
                    └────────────────────────┘
```

### Key Components

#### 1. Tool Embedding Storage
**Location**: Database schema enhancement

```sql
-- Add vector embeddings for native tools
ALTER TABLE tools 
ADD COLUMN description_embedding vector(1536),
ADD COLUMN last_embedding_update TIMESTAMP;

-- Add vector embeddings for MCP tools  
ALTER TABLE mcp_discovered_tools
ADD COLUMN description_embedding vector(1536),
ADD COLUMN last_embedding_update TIMESTAMP;

-- Create indexes for efficient vector search
CREATE INDEX idx_tools_embedding ON tools 
USING ivfflat (description_embedding vector_cosine_ops);

CREATE INDEX idx_mcp_tools_embedding ON mcp_discovered_tools
USING ivfflat (description_embedding vector_cosine_ops);
```

#### 2. Semantic Tool Loader
**Location**: `modules/agents/semantic_tool_loader.py`

- Integrates LangGraph BigTool
- Performs vector similarity search
- Respects LaborForge permissions and configuration
- Falls back to standard loading if needed

#### 3. Embedding Service
**Location**: `modules/services/tool_embedding_service.py`

- Generates embeddings for tool descriptions
- Updates embeddings when tools change
- Batch processing for efficiency
- Supports multiple embedding models

#### 4. Enhanced Dynamic Tool Loader
**Location**: `modules/agents/dynamic_tool_loader.py` (enhanced)

- Adds semantic retrieval mode
- Configurable threshold for switching modes
- Maintains backward compatibility

## Implementation Details

### Phase 1: Infrastructure Setup

#### 1.1 Dependencies
```txt
# Add to docker/requirements.txt
langgraph-bigtool>=0.1.0
pgvector>=0.2.0  # Already installed
```

#### 1.2 Database Schema
- Create migration for vector columns
- Add indexes for performance
- Migrate existing tool descriptions to embeddings

#### 1.3 Embedding Configuration
**IMPORTANT**: Embedding models are **per-ecosystem** and dynamically configured, not hardcoded.

```python
# Configuration is stored in Ecosystem.settings JSON, following existing patterns
# NO hardcoded models - fetched from ecosystem settings at runtime

# Example ecosystem.settings structure:
{
    "semantic_tool_selection": {
        "enabled": True,
        "threshold": 50,  # Switch to semantic when > 50 tools
        "max_retrieved": 15,  # Maximum tools to retrieve
        # NO embedding_model here - uses ecosystem's default_embedding_model
        "similarity_threshold": 0.7,  # Minimum cosine similarity
        "fallback_on_error": True,
    }
}

# Embedding model comes from:
# 1. Ecosystem.default_embedding_model (existing field)
# 2. Ecosystem.settings['model_config']['embedding'] (enhanced config)
# 3. Falls back to system ecosystem (id=1) settings
```

### Phase 2: Embedding Generation

#### 2.1 Tool Embedding Service
```python
class ToolEmbeddingService:
    """Generate and manage embeddings for tool descriptions.
    
    MULTI-TENANT: Each ecosystem has its own embedding model configuration.
    Tools are scoped to ecosystems to prevent cross-tenant data leakage.
    """
    
    def __init__(self, ecosystem_id: int):
        """Initialize with ecosystem context for proper tenant isolation."""
        self.ecosystem_id = ecosystem_id
        self.config_manager = CascadingConfigManager()
        self.embedding_model = self._get_embedding_model_from_config()
    
    def _get_embedding_model_from_config(self) -> str:
        """Get embedding model dynamically from ecosystem settings.
        
        Follows the same pattern as ContentVectorService and RAGTaskService.
        NO hardcoded models - respects per-ecosystem configuration.
        """
        try:
            # Try new model_config structure first
            model_config = self.config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
            if model_config and 'model_config' in model_config:
                embedding_config = model_config['model_config'].get('embedding', {})
                if embedding_config.get('provider') and embedding_config.get('model'):
                    return f"{embedding_config['provider']}:{embedding_config['model']}"
            
            # Fallback to legacy default_embedding_model field
            from modules.models import Ecosystem
            from modules.db import SessionLocal
            db = SessionLocal()
            try:
                ecosystem = db.query(Ecosystem).filter(Ecosystem.id == self.ecosystem_id).first()
                if ecosystem and ecosystem.default_embedding_model:
                    return ecosystem.default_embedding_model
            finally:
                db.close()
            
            # Final fallback to system ecosystem
            return self.config_manager.get_vector_setting(
                1, 'default_embedding_model', 'openai:text-embedding-3-small'
            )
        except Exception as e:
            logger.warning(f"Error getting embedding model for ecosystem {self.ecosystem_id}: {e}")
            return 'openai:text-embedding-3-small'  # Safe default
    
    async def embed_tool(self, tool_id: int, tool_description: str, ecosystem_id: int) -> List[float]:
        """Generate embedding for a single tool.
        
        Args:
            tool_id: The tool's database ID
            tool_description: Rich description to embed
            ecosystem_id: Tenant isolation - must match service ecosystem_id
        """
        # Enforce tenant isolation
        if ecosystem_id != self.ecosystem_id:
            raise ValueError(f"Tenant isolation violation: tool ecosystem {ecosystem_id} != service ecosystem {self.ecosystem_id}")
        
        # Use existing get_embedding utility which respects provider config
        from modules.utils import get_embedding
        return await get_embedding(tool_description, ecosystem_id=ecosystem_id)
        
    async def embed_tools_batch(self, tools: List[Dict]) -> Dict[int, List[float]]:
        """Batch process multiple tools for efficiency.
        
        Args:
            tools: List of dicts with 'id', 'description', 'ecosystem_id'
        
        Returns:
            Dict mapping tool_id to embedding vector
        """
        # Enforce tenant isolation - all tools must be from same ecosystem
        for tool in tools:
            if tool['ecosystem_id'] != self.ecosystem_id:
                raise ValueError(f"Tenant isolation violation in batch")
        
        # Process in batches (async/parallel where possible)
        results = {}
        for tool in tools:
            embedding = await self.embed_tool(
                tool['id'], 
                tool['description'],
                tool['ecosystem_id']
            )
            results[tool['id']] = embedding
        
        return results
        
    async def update_stale_embeddings(self, age_hours: int = 24):
        """Update embeddings older than specified age.
        
        TENANT-SCOPED: Only processes tools within this service's ecosystem.
        """
        from modules.models import Tool, MCPDiscoveredTool
        from modules.db import SessionLocal
        from datetime import datetime, timedelta
        
        db = SessionLocal()
        try:
            cutoff = datetime.utcnow() - timedelta(hours=age_hours)
            
            # Update native tools (scoped to ecosystem via tool registry)
            stale_tools = db.query(Tool).filter(
                Tool.ecosystem_id == self.ecosystem_id,  # TENANT ISOLATION
                (Tool.last_embedding_update == None) | (Tool.last_embedding_update < cutoff)
            ).all()
            
            for tool in stale_tools:
                description = self.generate_tool_description(tool)
                embedding = await self.embed_tool(tool.id, description, self.ecosystem_id)
                tool.description_embedding = embedding
                tool.last_embedding_update = datetime.utcnow()
            
            # Update MCP tools (also scoped to ecosystem via server instances)
            stale_mcp_tools = db.query(MCPDiscoveredTool).join(
                MCPServerInstance
            ).filter(
                MCPServerInstance.ecosystem_id == self.ecosystem_id,  # TENANT ISOLATION
                (MCPDiscoveredTool.last_embedding_update == None) | 
                (MCPDiscoveredTool.last_embedding_update < cutoff)
            ).all()
            
            for mcp_tool in stale_mcp_tools:
                description = self.generate_tool_description(mcp_tool)
                embedding = await self.embed_tool(mcp_tool.id, description, self.ecosystem_id)
                mcp_tool.description_embedding = embedding
                mcp_tool.last_embedding_update = datetime.utcnow()
            
            db.commit()
            logger.info(f"Updated {len(stale_tools)} native and {len(stale_mcp_tools)} MCP tool embeddings for ecosystem {self.ecosystem_id}")
            
        finally:
            db.close()
        
    def generate_tool_description(self, tool) -> str:
        """Create rich description for embedding."""
        # Combine: name, description, input schema, examples
        parts = [f"Tool: {tool.name}"]
        
        if hasattr(tool, 'description') and tool.description:
            parts.append(f"Description: {tool.description}")
        
        if hasattr(tool, 'input_schema') and tool.input_schema:
            # Convert schema to readable text
            schema_text = self._schema_to_text(tool.input_schema)
            parts.append(f"Parameters: {schema_text}")
        
        return " | ".join(parts)
    
    def _schema_to_text(self, schema: dict) -> str:
        """Convert JSON schema to readable text for better embeddings."""
        if not schema or not isinstance(schema, dict):
            return ""
        
        parts = []
        properties = schema.get('properties', {})
        required = schema.get('required', [])
        
        for param_name, param_info in properties.items():
            param_type = param_info.get('type', 'any')
            param_desc = param_info.get('description', '')
            required_marker = ' (required)' if param_name in required else ''
            parts.append(f"{param_name} ({param_type}){required_marker}: {param_desc}")
        
        return "; ".join(parts)
```

#### 2.2 Background Job
- Add scheduled task to update embeddings
- Process new MCP tools after discovery
- Re-embed tools when descriptions change

### Phase 3: Semantic Retrieval

#### 3.1 Vector Search Implementation
```python
class SemanticToolRetriever:
    """Retrieve relevant tools using vector similarity.
    
    MULTI-TENANT: Enforces ecosystem boundaries in all queries.
    Uses ecosystem-specific embedding models dynamically.
    """
    
    def __init__(self, db: Session, ecosystem_id: int):
        """Initialize with ecosystem context for tenant isolation."""
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.config_manager = CascadingConfigManager()
        self.embedding_service = ToolEmbeddingService(ecosystem_id)
    
    def _get_embedding_model(self) -> str:
        """Get ecosystem-specific embedding model dynamically."""
        return self.embedding_service._get_embedding_model_from_config()
        
    async def retrieve_tools(
        self,
        query: str,
        available_tool_ids: List[int],
        limit: int = 15,
        min_similarity: float = 0.7,
        include_mcp_tools: bool = True
    ) -> List[int]:
        """Retrieve most relevant tools for query.
        
        TENANT-SCOPED: Only searches within this retriever's ecosystem.
        
        Args:
            query: The task description or query to match tools against
            available_tool_ids: Pre-filtered list of tool IDs (already permission-checked)
            limit: Maximum number of tools to return
            min_similarity: Minimum cosine similarity threshold (0.0 to 1.0)
            include_mcp_tools: Whether to include MCP-discovered tools
        
        Returns:
            List of tool IDs, ordered by relevance
        """
        # 1. Embed the query using ecosystem-specific embedding model
        from modules.utils import get_embedding
        query_embedding = await get_embedding(query, ecosystem_id=self.ecosystem_id)
        
        # 2. Vector search among available tools (TENANT-SCOPED)
        # Search native tools
        native_results = self.db.execute(
            """
            SELECT t.id, 
                   1 - (t.description_embedding <=> :query_embedding) as similarity
            FROM tools t
            WHERE t.id = ANY(:available_ids)
                  AND t.ecosystem_id = :ecosystem_id  -- TENANT ISOLATION
                  AND t.description_embedding IS NOT NULL
            ORDER BY t.description_embedding <=> :query_embedding
            LIMIT :limit
            """,
            {
                "query_embedding": query_embedding,
                "available_ids": available_tool_ids,
                "ecosystem_id": self.ecosystem_id,  # ENFORCED
                "limit": limit
            }
        )
        
        native_tools = [
            (row.id, row.similarity) 
            for row in native_results 
            if row.similarity >= min_similarity
        ]
        
        # 3. Optionally search MCP tools (also TENANT-SCOPED)
        mcp_tools = []
        if include_mcp_tools:
            mcp_results = self.db.execute(
                """
                SELECT mdt.id,
                       1 - (mdt.description_embedding <=> :query_embedding) as similarity
                FROM mcp_discovered_tools mdt
                JOIN mcp_server_instances msi ON mdt.server_instance_id = msi.id
                WHERE mdt.id = ANY(:available_ids)
                      AND msi.ecosystem_id = :ecosystem_id  -- TENANT ISOLATION
                      AND mdt.description_embedding IS NOT NULL
                      AND mdt.enabled = true
                ORDER BY mdt.description_embedding <=> :query_embedding
                LIMIT :limit
                """,
                {
                    "query_embedding": query_embedding,
                    "available_ids": available_tool_ids,
                    "ecosystem_id": self.ecosystem_id,  # ENFORCED
                    "limit": limit
                }
            )
            
            mcp_tools = [
                (row.id, row.similarity)
                for row in mcp_results
                if row.similarity >= min_similarity
            ]
        
        # 4. Combine and re-rank by similarity
        all_tools = native_tools + mcp_tools
        all_tools.sort(key=lambda x: x[1], reverse=True)  # Sort by similarity desc
        
        # 5. Return top N tool IDs
        relevant_tool_ids = [tool_id for tool_id, _ in all_tools[:limit]]
        
        logger.info(f"Semantic retrieval for ecosystem {self.ecosystem_id}: {len(relevant_tool_ids)} tools retrieved from {len(available_tool_ids)} available")
        
        return relevant_tool_ids
    
    async def retrieve_with_scores(
        self,
        query: str,
        available_tool_ids: List[int],
        limit: int = 15,
        min_similarity: float = 0.7
    ) -> List[Tuple[int, float]]:
        """Same as retrieve_tools but returns (tool_id, similarity_score) tuples."""
        # Similar implementation but returns scores for debugging/analytics
        pass
```

#### 3.2 LangGraph BigTool Integration
```python
from langgraph_bigtool import create_agent
from langgraph.store.memory import InMemoryStore

def create_bigtool_agent(
    agent: Agent,
    llm: BaseChatModel,
    available_tools: Dict[str, BaseTool],
    semantic_retriever: SemanticToolRetriever
) -> CompiledGraph:
    """Create agent with BigTool semantic retrieval."""
    
    # Create tool registry (BigTool format)
    tool_registry = {
        str(tool.id): tool.langchain_tool
        for tool in available_tools.values()
    }
    
    # Define retrieval function
    async def retrieve_tools_function(query: str) -> List[str]:
        """Retrieve relevant tools for the query."""
        # Use LaborForge's semantic retriever
        available_ids = [int(tid) for tid in tool_registry.keys()]
        relevant_ids = await semantic_retriever.retrieve_tools(
            query=query,
            available_tool_ids=available_ids,
            limit=agent.settings.max_tools or 15
        )
        return [str(tid) for tid in relevant_ids]
    
    # Create BigTool agent
    builder = create_agent(
        llm=llm,
        tools=tool_registry,
        retrieve_tools_function=retrieve_tools_function
    )
    
    return builder.compile()
```

### Phase 4: Integration with UnifiedAgent

#### 4.1 Enhanced Agent Initialization
```python
# In modules/agents/unified_agent.py

class UnifiedAgent:
    def __init__(self, agent: Agent, ...):
        # ... existing initialization ...
        
        # Determine if semantic retrieval should be used
        self.use_semantic_retrieval = (
            self._should_use_semantic_retrieval()
        )
        
        if self.use_semantic_retrieval:
            self._initialize_semantic_retrieval()
        else:
            self._bind_tools_to_llm()
    
    def _should_use_semantic_retrieval(self) -> bool:
        """Determine if semantic retrieval is appropriate."""
        # Check ecosystem settings
        ecosystem_settings = self._get_ecosystem_settings()
        if not ecosystem_settings.get("semantic_tool_selection_enabled"):
            return False
        
        # Check agent settings
        if self.settings.tool_selection_mode == "semantic":
            return True
        
        # Check tool count threshold
        tool_count = len(self.enabled_tools)
        threshold = ecosystem_settings.get(
            "semantic_tool_threshold", 50
        )
        
        return tool_count > threshold
    
    def _initialize_semantic_retrieval(self):
        """Initialize semantic tool retrieval."""
        from modules.agents.semantic_tool_loader import SemanticToolLoader
        
        self.semantic_loader = SemanticToolLoader(
            agent_id=self.agent.id,
            ecosystem_id=self.agent.ecosystem_id,
            embedding_model=self._get_embedding_model()
        )
        
        # Create BigTool agent
        self.graph = create_bigtool_agent(
            agent=self.agent,
            llm=self.llm,
            available_tools=self.tool_registry,
            semantic_retriever=self.semantic_loader.retriever
        )
```

### Phase 5: UI Enhancements

#### 5.1 Agent Configuration
**Location**: `frontend/src/components/AgentForm.tsx`

Add semantic tool selection options:
```typescript
- Tool Selection Mode: dropdown
  - "Standard" (existing behavior)
  - "Semantic" (AI-powered selection)
  - "Hybrid" (semantic when > threshold)
  
- Semantic Settings (when enabled):
  - Max Retrieved Tools: number input
  - Similarity Threshold: slider (0.5 - 1.0)
  - Embedding Model: dropdown
```

#### 5.2 Ecosystem Settings
**Location**: `frontend/src/components/settings/EcosystemSettingsTab.tsx`

Add global semantic configuration:
```typescript
- Enable Semantic Tool Selection: toggle
- Tool Count Threshold: number (default: 50)
- Default Embedding Model: dropdown
- Background Embedding Updates: toggle
```

#### 5.3 Tool Analytics
**Location**: New component `frontend/src/components/ToolAnalytics.tsx`

Show semantic selection insights:
- Which tools are most commonly selected
- Similarity scores for recent selections
- Tools that are never selected (optimization opportunity)

## Configuration Schema

### Agent Settings Enhancement
```python
# In modules/models.py - Agent.settings JSON

{
    "tool_selection_mode": "hybrid",  # "standard" | "semantic" | "hybrid"
    "semantic_config": {
        "max_retrieved_tools": 15,
        "similarity_threshold": 0.7,
        "embedding_model": "openai:text-embedding-3-small",
        "fallback_to_standard": true
    }
}
```

### Ecosystem Settings Enhancement
```python
# In EcosystemSettings.global_settings JSON

{
    "semantic_tool_selection": {
        "enabled": true,
        "threshold": 50,
        "default_max_tools": 15,
        "default_similarity": 0.7,
        "embedding_model": "openai:text-embedding-3-small",
        "background_updates": true,
        "update_frequency_hours": 24
    }
}
```

## Migration Strategy

### Step 1: Add Infrastructure (Non-Breaking)
- Add database columns (nullable)
- Install dependencies
- Create embedding service
- No changes to existing behavior

### Step 2: Generate Embeddings (Background)
- Run batch embedding job
- Process all existing tools
- Update on tool changes
- Still using standard selection

### Step 3: Enable for New Agents (Opt-In)
- Add UI controls
- New agents can choose semantic mode
- Existing agents unchanged

### Step 4: Gradual Rollout
- Enable hybrid mode by default for new agents
- Monitor performance and accuracy
- Adjust thresholds based on data

### Step 5: Full Integration
- Semantic becomes default for large tool sets
- Standard mode remains available
- Legacy agents can upgrade on-demand

## Performance Considerations

### Vector Search Performance
- Use pgvector with IVFFlat index
- Warm up index with initial probes
- Cache embeddings in Redis for hot tools
- Expected latency: 10-50ms for search

### Embedding Generation
- Batch process during off-peak hours
- Use async processing queue
- Cache embeddings (they rarely change)
- Cost: ~$0.0001 per tool (one-time)

### Memory Impact
- Each embedding: 6KB (1536 floats)
- 1000 tools: ~6MB of embeddings
- Minimal compared to model weights

## Testing Strategy

### Unit Tests
```python
# tests/unit/test_semantic_tool_loader.py
- Test embedding generation
- Test vector search
- Test threshold logic
- Test fallback behavior
```

### Integration Tests
```python
# tests/integration/test_semantic_agent.py
- Test end-to-end semantic selection
- Test with various tool counts
- Test permission enforcement
- Test configuration overrides
```

### Performance Tests
```python
# tests/performance/test_semantic_performance.py
- Benchmark vector search latency
- Compare vs standard loading
- Test with 100, 500, 1000 tools
- Measure accuracy vs relevance
```

### A/B Testing
- Run semantic and standard modes in parallel
- Compare tool selection accuracy
- Measure task completion rates
- Collect user feedback

## Monitoring & Observability

### Metrics to Track
```python
{
    "semantic_tool_selection": {
        "searches_per_hour": 1250,
        "avg_search_latency_ms": 23,
        "avg_tools_retrieved": 12,
        "cache_hit_rate": 0.85,
        "fallback_rate": 0.02,
        "avg_similarity_score": 0.82
    }
}
```

### Logging
```python
logger.info("Semantic tool selection", extra={
    "agent_id": agent.id,
    "query": query[:100],
    "tools_available": 247,
    "tools_retrieved": 14,
    "search_latency_ms": 28,
    "min_similarity": 0.78,
    "max_similarity": 0.94,
    "fallback": False
})
```

## Rollback Plan

If issues arise:

1. **Immediate**: Set `semantic_tool_selection.enabled = false` in ecosystem settings
2. **Agent-Level**: Agents revert to `tool_selection_mode = "standard"`
3. **Database**: Embeddings columns are nullable, can be ignored
4. **Code**: Standard loading path remains unchanged

## Future Enhancements

### Phase 6: Advanced Features
- **Tool Clustering**: Group similar tools for better organization
- **Usage-Based Ranking**: Boost tools that successfully complete tasks
- **Multi-Query Retrieval**: Embed conversation context, not just current query
- **Hybrid Ranking**: Combine semantic + usage + recency signals
- **Tool Recommendations**: Suggest tools to add based on failed queries

### Phase 7: Optimization
- **Quantized Embeddings**: Use binary embeddings for faster search
- **Distributed Search**: Shard tools across multiple vector stores
- **Streaming Retrieval**: Return top tools immediately, continue searching
- **Smart Caching**: Predict and pre-warm likely tool selections

## Dependencies

### Python Packages
```txt
langgraph-bigtool>=0.1.0
langchain>=0.3.0
pgvector>=0.2.0  # Already installed
numpy>=1.24.0  # Already installed
```

### System Requirements
- PostgreSQL 14+ with pgvector extension (already configured)
- ChromaDB or equivalent vector store (already configured)
- Embedding model API access (OpenAI, HuggingFace, etc.)

### Docker Considerations
- No new containers required
- Embeddings stored in existing PostgreSQL
- Can use existing ChromaDB if preferred
- May need increased memory for embedding generation

## Security Considerations

1. **Embedding Privacy**: Tool descriptions may contain sensitive info
   - Sanitize descriptions before embedding
   - Use self-hosted embedding models for sensitive ecosystems

2. **Query Injection**: Malicious queries could retrieve unintended tools
   - Validate and sanitize all queries
   - Enforce permission checks post-retrieval

3. **Resource Limits**: Embedding generation could be expensive
   - Rate limit embedding requests
   - Monitor API usage and costs

## Cost Analysis

### Initial Setup
- Embedding 1000 tools: ~$0.10 (one-time)
- Testing and validation: minimal

### Ongoing Costs
- Query embeddings: $0.0001 per query
- Re-embedding on updates: negligible
- Vector search: no additional cost (uses existing DB)

### Savings
- Reduced context tokens: 50-80% reduction for large tool sets
- Faster inference: Smaller prompts = faster responses
- Better accuracy: Right tools = fewer retries

## Success Metrics

### Technical Metrics
- ✅ Vector search latency < 50ms
- ✅ Embedding generation < 5 seconds per tool
- ✅ > 95% uptime for semantic mode
- ✅ < 2% fallback rate

### Business Metrics
- ✅ Improved task completion rate
- ✅ Reduced average tokens per conversation
- ✅ Higher user satisfaction scores
- ✅ Support for 500+ tools without degradation

## Conclusion

Integrating LangGraph BigTool with LaborForge's existing dynamic tool loading system provides a powerful, scalable solution for managing large tool sets. The hybrid approach maintains backward compatibility while enabling AI-powered tool discovery for agents dealing with hundreds of tools from multiple sources (native tools, MCP servers, custom integrations).

This enhancement positions LaborForge to handle enterprise-scale tool ecosystems while maintaining the fine-grained control and permission system that makes it unique.

