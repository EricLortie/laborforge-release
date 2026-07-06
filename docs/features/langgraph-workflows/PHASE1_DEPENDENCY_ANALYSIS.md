# Phase 1 Implementation - Dependency Analysis
## Configuration Consistency Fixes - Upstream & Downstream Impact

## Overview

Before implementing each Phase 1 priority, this document maps all upstream and downstream dependencies to ensure we don't break existing functionality and identify all required changes.

---

## Priority 1: VectorUpsertNode Enhancement

### Current Implementation
**File**: `modules/workflows/nodes/data_sources.py` (lines 393-476)

### Upstream Dependencies (What feeds into this node)

#### 1. **DocumentProcessNode** ⚠️ DIRECT DEPENDENCY
- **Location**: Same file, lines 477-644
- **Relationship**: DocumentProcessNode calls VectorUpsertNode internally
- **Current behavior**: Passes explicit `collection_name` from config
- **Impact**: Must update DocumentProcessNode to support auto-generation

#### 2. **Workflow State** ✅ NO CHANGE NEEDED
- Receives `documents_key` from state
- State interpolation already working
- No changes required

#### 3. **Example Workflows** ⚠️ MUST UPDATE
- **Files**:
  - `imports/system/workflows.yaml` - `document-processing-pipeline`
  - `imports/system/workflows.yaml` - `multi-provider-workflow`
- **Current**: Both specify explicit collection names
- **Impact**: Update to demonstrate auto-generation feature

### Downstream Dependencies (What this node affects)

#### 1. **VectorProviderService** ✅ ALREADY SUPPORTS
- **Location**: `modules/services/vector_provider_service.py`
- **Method**: `get_or_create_collection()` (lines 103-143)
- **Current capability**: Already supports:
  - `collection_name=None` (auto-generates)
  - `agent_id` parameter
  - `conversation_id` parameter
  - `embedding_model` parameter
- **Impact**: ✅ NO CHANGES NEEDED - service already has all required functionality

#### 2. **VectorProviderFactory** ✅ NO CHANGE NEEDED
- **Location**: `modules/providers/vector_factory.py`
- **Relationship**: Called by VectorProviderService
- **Impact**: No changes needed

#### 3. **Database Schema** ✅ NO CHANGE NEEDED
- **Model**: `EcosystemVectorCollection`
- **Fields**: Already has `agent_id`, `conversation_id`, `is_conversation_specific`
- **Impact**: No schema changes required

### Implementation Plan

#### Backend Changes

**1. Update VectorUpsertNode** (`modules/workflows/nodes/data_sources.py`)
```python
class VectorUpsertNode(ProviderAwareNode):
    """
    Config (NEW):
        documents_key: required
        collection_name: optional (was required)  # ← CHANGE
        auto_generate_collection: boolean (default: true)  # ← NEW
        agent_id: optional  # ← NEW
        conversation_id: optional  # ← NEW
        embedding_model: optional  # ← NEW
        provider_override: optional
        batch_size: optional
        output_key: optional
    """
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Get configuration
        collection_name = self._get_config_value("collection_name")  # Now optional
        auto_generate = self._get_config_value("auto_generate_collection", default=True)
        agent_id = self._get_config_value("agent_id")
        conversation_id = self._get_config_value("conversation_id")
        embedding_model = self._get_config_value("embedding_model")
        
        # Interpolate values from state
        if agent_id:
            agent_id = self._interpolate(str(agent_id), state)
            agent_id = int(agent_id) if agent_id else None
        
        if conversation_id:
            conversation_id = self._interpolate(str(conversation_id), state)
            conversation_id = int(conversation_id) if conversation_id else None
        
        # If auto-generate and no explicit name, pass None to service
        if auto_generate and not collection_name:
            collection_name = None
        elif collection_name:
            collection_name = self._interpolate(collection_name, state)
        
        # Get or create collection using VectorProviderService
        from modules.services.vector_provider_service import VectorProviderService
        vector_service = VectorProviderService(self.db, ecosystem_id)
        
        collection = vector_service.get_or_create_collection(
            collection_name=collection_name,
            embedding_model=embedding_model,
            agent_id=agent_id,
            conversation_id=conversation_id
        )
        
        # ... rest of upsert logic
```

**2. Update DocumentProcessNode** (`modules/workflows/nodes/data_sources.py`)
```python
class DocumentProcessNode(ProviderAwareNode):
    """
    Config (UPDATE):
        collection_name: optional (was required)  # ← CHANGE
        auto_generate_collection: boolean (default: true)  # ← NEW
        agent_id: optional  # ← NEW
        conversation_id: optional  # ← NEW
    """
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Pass through auto-generation params to vector upsert
        collection_name = self._get_config_value("collection_name")
        auto_generate = self._get_config_value("auto_generate_collection", default=True)
        agent_id = self._get_config_value("agent_id")
        conversation_id = self._get_config_value("conversation_id")
        
        # ... chunking and embedding logic ...
        
        # When calling vector service, pass all context
        collection = vector_service.get_or_create_collection(
            collection_name=collection_name if not auto_generate else None,
            embedding_model=embedding_model,
            agent_id=agent_id,
            conversation_id=conversation_id
        )
```

#### Frontend Changes

**1. Update nodeTypes.ts** (`frontend/src/constants/nodeTypes.ts`)
```typescript
vector_upsert: {
  config_schema: {
    documents_key: {
      type: 'string',
      required: true,
      // ... existing config
    },
    auto_generate_collection: {
      type: 'boolean',
      label: 'Auto-generate Collection Name',
      description: 'Automatically generate collection name based on embedding model and context',
      default: true,
    },
    collection_name: {
      type: 'string',
      label: 'Collection Name',
      description: 'Explicit collection name (leave empty for auto-generation)',
      required: false,  // ← CHANGED from true
      placeholder: 'Leave empty to auto-generate',
    },
    agent_id: {
      type: 'number',
      label: 'Agent ID',
      description: 'Agent context for collection naming (optional)',
      required: false,
      placeholder: '{{state.agent_id}}',
    },
    conversation_id: {
      type: 'number',
      label: 'Conversation ID',
      description: 'Conversation context for collection naming (optional)',
      required: false,
      placeholder: '{{state.conversation_id}}',
    },
    embedding_model: {
      type: 'string',
      label: 'Embedding Model',
      description: 'Override default embedding model (optional)',
      required: false,
      placeholder: '{{state.embedding_model}}',
    },
    // ... existing fields (provider_override, batch_size, output_key)
  },
},

document_process: {
  config_schema: {
    // ... existing fields ...
    auto_generate_collection: {
      type: 'boolean',
      label: 'Auto-generate Collection Name',
      description: 'Automatically generate collection name',
      default: true,
    },
    collection_name: {
      type: 'string',
      required: false,  // ← CHANGED from true
      placeholder: 'Leave empty to auto-generate',
    },
    agent_id: {
      type: 'number',
      label: 'Agent ID',
      required: false,
      placeholder: '{{state.agent_id}}',
    },
    conversation_id: {
      type: 'number',
      label: 'Conversation ID',
      required: false,
      placeholder: '{{state.conversation_id}}',
    },
  },
},
```

**2. Update ConfigFieldComponents** (`frontend/src/components/workflows/config/ConfigFieldComponents.tsx`)
- Add conditional rendering: if `auto_generate_collection` is true, show collection_name as optional/disabled
- Add tooltip explaining auto-generation logic

#### Example Workflow Updates

**1. Update `document-processing-pipeline`** (`imports/system/workflows.yaml`)
```yaml
# BEFORE:
- id: "upsert_1"
  type: "vector_upsert"
  config:
    documents_key: "processed_chunks"
    collection_name: "documents"  # Explicit

# AFTER (Option A - Auto-generate):
- id: "upsert_1"
  type: "vector_upsert"
  config:
    documents_key: "processed_chunks"
    auto_generate_collection: true
    # collection_name omitted - will auto-generate

# AFTER (Option B - Agent-specific):
- id: "upsert_1"
  type: "vector_upsert"
  config:
    documents_key: "processed_chunks"
    auto_generate_collection: true
    agent_id: "{{state.agent_id}}"
    # Will generate: "collection_1536d_agent_5"
```

### Testing Requirements

#### Unit Tests
```python
# tests/workflows/nodes/test_vector_upsert_node.py

def test_vector_upsert_auto_generation():
    """Test auto-generation of collection names"""
    node = VectorUpsertNode(
        node_id="test",
        config={
            "documents_key": "docs",
            "auto_generate_collection": True,
        }
    )
    # Assert collection_name is None, service generates it

def test_vector_upsert_explicit_name():
    """Test explicit collection name"""
    node = VectorUpsertNode(
        node_id="test",
        config={
            "documents_key": "docs",
            "collection_name": "my_collection",
            "auto_generate_collection": False,
        }
    )
    # Assert collection_name is "my_collection"

def test_vector_upsert_agent_context():
    """Test agent-specific collection generation"""
    state = {"agent_id": 5}
    node = VectorUpsertNode(
        node_id="test",
        config={
            "documents_key": "docs",
            "auto_generate_collection": True,
            "agent_id": "{{state.agent_id}}",
        }
    )
    # Assert collection name includes agent_5
```

#### Integration Tests
- Test with real VectorProviderService
- Test with different embedding models (different dimensions)
- Test agent-specific vs conversation-specific vs ecosystem-level

#### E2E Tests
- Run document-processing-pipeline workflow
- Verify collection created with correct name
- Verify documents upserted successfully

### Rollout Strategy

1. **Phase 1a**: Backend changes (VectorUpsertNode + DocumentProcessNode)
2. **Phase 1b**: Frontend changes (nodeTypes.ts + ConfigFieldComponents)
3. **Phase 1c**: Update example workflows
4. **Phase 1d**: Documentation and testing

### Backward Compatibility

✅ **Fully backward compatible**:
- Existing workflows with explicit `collection_name` will continue to work
- `auto_generate_collection` defaults to `true` for new workflows
- Existing workflows can opt-in by removing `collection_name` field

---

## Priority 2: VectorSearchNode Advanced Options

### Current Implementation
**File**: `modules/workflows/nodes/data_sources.py` (lines 263-392)

### Upstream Dependencies

#### 1. **Workflow State** ✅ NO CHANGE NEEDED
- Receives query from state
- State interpolation working
- No changes required

#### 2. **Example Workflows** ⚠️ SHOULD ADD EXAMPLES
- **File**: `imports/system/workflows.yaml` - `rag-search-pipeline`
- **Current**: Basic search only
- **Impact**: Add advanced search example

### Downstream Dependencies

#### 1. **VectorProviderFactory** ⚠️ PARTIAL SUPPORT
- **Location**: `modules/providers/vector_factory.py`
- **Current methods**:
  - `search()` - Basic search with query + top_k
  - **Missing**: `filter`, `score_threshold`, `include_metadata` parameters
- **Impact**: ⚠️ MUST UPDATE VectorProviderFactory to support advanced options

#### 2. **Provider Implementations** ⚠️ VARIES BY PROVIDER
- **ChromaDB**: Supports `where` filter, `n_results`
- **Qdrant**: Supports `filter`, `score_threshold`, `with_payload`
- **Pinecone**: Supports `filter`, `top_k`, `include_metadata`
- **Impact**: ⚠️ MUST UPDATE each provider wrapper to expose advanced options

#### 3. **Database Schema** ✅ NO CHANGE NEEDED
- No schema changes required

### Implementation Plan

#### Backend Changes

**1. Update VectorProviderFactory** (`modules/providers/vector_factory.py`)
```python
class VectorProviderFactory:
    @staticmethod
    def search(
        provider_instance,
        collection_name: str,
        query_vector: List[float],
        top_k: int = 5,
        filter: Optional[Dict[str, Any]] = None,  # ← NEW
        score_threshold: Optional[float] = None,  # ← NEW
        include_metadata: bool = True,  # ← NEW
    ) -> List[Dict[str, Any]]:
        """
        Search with advanced options.
        
        Args:
            filter: Metadata filter (provider-specific format)
            score_threshold: Minimum similarity score (0.0-1.0)
            include_metadata: Whether to include document metadata
        """
        # Implement provider-specific logic
```

**2. Update Provider Wrappers**
- `modules/providers/chroma_provider.py` - Add `where` parameter
- `modules/providers/qdrant_provider.py` - Add `filter`, `score_threshold`
- `modules/providers/pinecone_provider.py` - Add `filter`, `include_metadata`

**3. Update VectorSearchNode** (`modules/workflows/nodes/data_sources.py`)
```python
class VectorSearchNode(ProviderAwareNode):
    """
    Config (NEW):
        query: required
        collection_name: optional
        top_k: optional (default: 5)
        min_similarity: optional (default: 0.0)
        filter: optional  # ← NEW
        score_threshold: optional  # ← NEW
        include_metadata: optional (default: true)  # ← NEW
        show_advanced: boolean (default: false)  # ← NEW (UI only)
    """
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Get advanced options
        filter_config = self._get_config_value("filter")
        score_threshold = self._get_config_value("score_threshold")
        include_metadata = self._get_config_value("include_metadata", default=True)
        
        # Parse filter (JSON string to dict)
        if filter_config:
            import json
            filter_dict = json.loads(self._interpolate(filter_config, state))
        else:
            filter_dict = None
        
        # Call provider with advanced options
        results = provider_instance.search(
            collection_name=collection_name,
            query_vector=query_embedding,
            top_k=top_k,
            filter=filter_dict,
            score_threshold=score_threshold,
            include_metadata=include_metadata,
        )
```

#### Frontend Changes

**1. Update nodeTypes.ts**
```typescript
vector_search: {
  config_schema: {
    // ... existing fields ...
    show_advanced: {
      type: 'boolean',
      label: 'Show Advanced Options',
      description: 'Show advanced search options',
      default: false,
    },
    filter: {
      type: 'json',
      label: 'Metadata Filter',
      description: 'JSON filter for metadata (e.g., {"author": "John"})',
      required: false,
      placeholder: '{"key": "value"}',
      showIf: 'show_advanced',  // Only show if advanced enabled
    },
    score_threshold: {
      type: 'number',
      label: 'Minimum Score',
      description: 'Minimum similarity score (0.0-1.0)',
      required: false,
      placeholder: '0.7',
      showIf: 'show_advanced',
    },
    include_metadata: {
      type: 'boolean',
      label: 'Include Metadata',
      description: 'Include document metadata in results',
      default: true,
      showIf: 'show_advanced',
    },
  },
},
```

**2. Update ConfigFieldComponents**
- Add conditional rendering based on `showIf` property
- Add JSON editor for `filter` field

### Testing Requirements

#### Unit Tests
- Test filter parsing (JSON to dict)
- Test score threshold filtering
- Test metadata inclusion/exclusion

#### Integration Tests
- Test with each provider (ChromaDB, Qdrant, Pinecone)
- Test filter syntax variations
- Test edge cases (empty filter, invalid JSON)

### Rollout Strategy

1. **Phase 2a**: Update VectorProviderFactory interface
2. **Phase 2b**: Update provider wrappers (ChromaDB, Qdrant, Pinecone)
3. **Phase 2c**: Update VectorSearchNode
4. **Phase 2d**: Frontend changes
5. **Phase 2e**: Add advanced search example workflow

### Backward Compatibility

✅ **Fully backward compatible**:
- All new parameters are optional
- Default behavior unchanged
- Existing workflows continue to work

---

## Priority 3: CodeExecutionNode Security

### Current Implementation
**File**: `modules/workflows/nodes/ai_services.py` (lines 383-484)

### Upstream Dependencies

#### 1. **Workflow Execution** ✅ NO CHANGE NEEDED
- Node is called like any other node
- No special execution context required

#### 2. **Example Workflows** ⚠️ MUST UPDATE
- **File**: `imports/system/workflows.yaml` - `code-analysis-workflow`
- **Current**: No restrictions
- **Impact**: Add admin-only note in description

### Downstream Dependencies

#### 1. **Node Registry** ⚠️ MUST UPDATE
- **Location**: `modules/workflows/compiler.py`
- **Current**: All nodes treated equally
- **Impact**: Add `restricted: true` metadata for CodeExecutionNode

#### 2. **Workflow Compiler** ⚠️ MUST UPDATE
- **Location**: `modules/workflows/compiler.py`
- **Method**: `compile()`
- **Impact**: Check user permissions before compiling workflows with restricted nodes

#### 3. **API Endpoints** ⚠️ MUST UPDATE
- **Location**: `modules/api/workflows.py`
- **Endpoints**: `POST /workflows`, `PUT /workflows/{id}`, `POST /workflows/{id}/execute`
- **Impact**: Add permission checks

#### 4. **Frontend** ⚠️ MUST UPDATE
- **Location**: `frontend/src/components/workflows/`
- **Impact**: Show warning badge on CodeExecutionNode, disable for non-admins

### Implementation Plan

#### Backend Changes

**1. Update Node Metadata** (`modules/workflows/nodes/ai_services.py`)
```python
class CodeExecutionNode(WorkflowNode):
    """
    SECURITY: Admin-only node
    
    This node executes arbitrary Python code and should only be used by
    trusted administrators. Regular users cannot create or execute workflows
    containing this node.
    """
    
    # Class-level metadata
    RESTRICTED = True
    REQUIRED_ROLE = "superuser"
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Existing implementation
        pass
```

**2. Update Node Registry** (`modules/workflows/compiler.py`)
```python
def _get_node_registry() -> Dict[str, Type]:
    # ... existing code ...
    
    _NODE_REGISTRY_CACHE = {
        # ... existing nodes ...
        "code_execution": CodeExecutionNode,
    }
    
    # Add metadata for restricted nodes
    _NODE_METADATA = {
        "code_execution": {
            "restricted": True,
            "required_role": "superuser",
            "security_level": "high",
        },
    }
    
    return _NODE_REGISTRY_CACHE

def get_node_metadata(node_type: str) -> Dict[str, Any]:
    """Get metadata for a node type"""
    return _NODE_METADATA.get(node_type, {})
```

**3. Update Workflow Compiler** (`modules/workflows/compiler.py`)
```python
class WorkflowCompiler:
    def compile(self, db=None, user=None) -> StateGraph:
        """
        Compile workflow with security checks.
        
        Args:
            user: User attempting to compile (for permission checks)
        """
        # Check for restricted nodes
        for node in self.reactflow_definition["nodes"]:
            node_type = node["type"]
            metadata = get_node_metadata(node_type)
            
            if metadata.get("restricted"):
                if not user or not user.is_superuser:
                    raise CompilationError(
                        f"Node '{node_type}' requires superuser permissions. "
                        f"Contact an administrator to use this node."
                    )
        
        # ... rest of compilation
```

**4. Update API Endpoints** (`modules/api/workflows.py`)
```python
@router.post("/")
async def create_workflow(
    workflow: WorkflowCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """Create workflow with security checks"""
    
    # Check for restricted nodes
    for node in workflow.reactflow_definition["nodes"]:
        node_type = node["type"]
        metadata = get_node_metadata(node_type)
        
        if metadata.get("restricted") and not current_user.is_superuser:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Node '{node_type}' requires administrator permissions"
            )
    
    # ... rest of creation

@router.post("/{workflow_id}/execute")
async def execute_workflow(
    workflow_id: int,
    execution_input: WorkflowExecutionInput,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """Execute workflow with security checks"""
    
    workflow = get_workflow_by_id(db, ecosystem_id, workflow_id)
    
    # Check for restricted nodes in workflow
    for node in workflow.reactflow_definition["nodes"]:
        node_type = node["type"]
        metadata = get_node_metadata(node_type)
        
        if metadata.get("restricted") and not current_user.is_superuser:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"This workflow contains restricted nodes and requires administrator permissions"
            )
    
    # ... rest of execution
```

#### Frontend Changes

**1. Update nodeTypes.ts**
```typescript
code_execution: {
  type: 'code_execution',
  category: 'ai_services',
  label: 'Code Execution',
  description: 'Execute Python code (Admin only)',
  icon: '🔒',  // Changed to lock icon
  color: '#FF6B6B',  // Red color for restricted
  restricted: true,  // ← NEW
  requiredRole: 'superuser',  // ← NEW
  config_schema: {
    // ... existing config
  },
},
```

**2. Update Node Palette** (`frontend/src/components/workflows/NodePalette.tsx`)
```typescript
function NodePalette({ user }) {
  const renderNode = (nodeType) => {
    const isRestricted = nodeType.restricted;
    const hasPermission = user.is_superuser;
    
    return (
      <div
        className={`node-item ${isRestricted && !hasPermission ? 'disabled' : ''}`}
        title={isRestricted && !hasPermission ? 'Requires administrator permissions' : ''}
      >
        {isRestricted && <span className="badge badge-warning">Admin</span>}
        {nodeType.icon} {nodeType.label}
      </div>
    );
  };
}
```

**3. Update Node Renderer** (`frontend/src/components/workflows/CustomNode.tsx`)
```typescript
function CustomNode({ data }) {
  const isRestricted = data.restricted;
  
  return (
    <div className={`custom-node ${isRestricted ? 'restricted' : ''}`}>
      {isRestricted && (
        <div className="restricted-badge">
          🔒 Admin Only
        </div>
      )}
      {/* ... rest of node rendering */}
    </div>
  );
}
```

### Testing Requirements

#### Unit Tests
- Test permission checks in compiler
- Test API endpoint rejection for non-admins
- Test workflow creation with restricted nodes

#### Integration Tests
- Test admin can create/execute workflows with CodeExecutionNode
- Test non-admin cannot create/execute workflows with CodeExecutionNode
- Test error messages are clear

#### E2E Tests
- Test UI disables CodeExecutionNode for non-admins
- Test admin badge displays correctly
- Test workflow execution blocked for non-admins

### Rollout Strategy

1. **Phase 3a**: Backend security checks (compiler + API)
2. **Phase 3b**: Frontend restrictions (UI + badges)
3. **Phase 3c**: Update example workflow descriptions
4. **Phase 3d**: Documentation and security audit

### Backward Compatibility

⚠️ **Breaking change for non-admin users**:
- Existing workflows with CodeExecutionNode will fail for non-admins
- Admins can continue using without issues
- Migration: Admin must re-save workflows to validate permissions

---

## Priority 4: Standardize Output Keys

### Current Implementation
**Files**: All node files in `modules/workflows/nodes/`

### Upstream Dependencies

✅ **NO UPSTREAM DEPENDENCIES**
- This is purely a standardization effort
- No breaking changes to existing functionality

### Downstream Dependencies

#### 1. **All Workflow Nodes** ⚠️ MUST UPDATE
- **Impact**: Update default `output_key` values across all 32 nodes

#### 2. **Example Workflows** ⚠️ MUST UPDATE
- **Files**: `imports/system/workflows.yaml` (all 7 workflows)
- **Impact**: Update to use standardized output keys

#### 3. **Frontend** ⚠️ MUST UPDATE
- **File**: `frontend/src/constants/nodeTypes.ts`
- **Impact**: Update default output_key values in config schemas

### Implementation Plan

#### Standardization Rules

```
Node Category          | Default Output Key    | Example
-----------------------|-----------------------|------------------
Agent Nodes            | agent_response        | AgentCallNode
Data Source Nodes      | data                  | FileReadNode
Transform Nodes        | transformed_data      | JSONTransformNode
I/O Nodes              | result                | FileWriteNode
AI Service Nodes       | service_result        | WebSearchNode
Control Flow Nodes     | flow_result           | ConditionalNode
System Nodes           | system_result         | LogNode
```

#### Backend Changes

Update each node's default `output_key`:

```python
# Agent nodes
output_key = self._get_config_value("output_key", default="agent_response")

# Data source nodes
output_key = self._get_config_value("output_key", default="data")

# Transform nodes
output_key = self._get_config_value("output_key", default="transformed_data")

# I/O nodes
output_key = self._get_config_value("output_key", default="result")

# AI service nodes
output_key = self._get_config_value("output_key", default="service_result")
```

#### Frontend Changes

Update `nodeTypes.ts` config schemas:

```typescript
// Agent nodes
output_key: {
  type: 'string',
  label: 'Output Key',
  description: 'Key to store agent response',
  default: 'agent_response',
  placeholder: 'agent_response',
}

// Data source nodes
output_key: {
  type: 'string',
  label: 'Output Key',
  description: 'Key to store data',
  default: 'data',
  placeholder: 'data',
}

// ... etc for each category
```

### Testing Requirements

#### Unit Tests
- Test each node uses correct default output key
- Test custom output keys still work

#### Integration Tests
- Test workflows with standardized keys
- Test backward compatibility with old keys

### Rollout Strategy

1. **Phase 4a**: Update backend node defaults
2. **Phase 4b**: Update frontend nodeTypes.ts
3. **Phase 4c**: Update example workflows
4. **Phase 4d**: Documentation

### Backward Compatibility

✅ **Fully backward compatible**:
- Only changes default values
- Existing workflows with custom output_key continue to work
- No breaking changes

---

## Summary

### Total Files to Modify

**Backend** (Python):
- `modules/workflows/nodes/data_sources.py` (Priorities 1, 2)
- `modules/workflows/nodes/ai_services.py` (Priority 3)
- `modules/workflows/nodes/agents.py` (Priority 4)
- `modules/workflows/nodes/io.py` (Priority 4)
- `modules/workflows/nodes/transformations.py` (Priority 4)
- `modules/workflows/nodes/control_flow.py` (Priority 4)
- `modules/workflows/nodes/system.py` (Priority 4)
- `modules/workflows/compiler.py` (Priority 3)
- `modules/api/workflows.py` (Priority 3)
- `modules/services/vector_provider_service.py` (Priority 2 - minor)
- `modules/providers/vector_factory.py` (Priority 2)
- `modules/providers/chroma_provider.py` (Priority 2)
- `modules/providers/qdrant_provider.py` (Priority 2)
- `modules/providers/pinecone_provider.py` (Priority 2)

**Frontend** (TypeScript):
- `frontend/src/constants/nodeTypes.ts` (All priorities)
- `frontend/src/components/workflows/config/ConfigFieldComponents.tsx` (Priorities 1, 2)
- `frontend/src/components/workflows/NodePalette.tsx` (Priority 3)
- `frontend/src/components/workflows/CustomNode.tsx` (Priority 3)

**Configuration**:
- `imports/system/workflows.yaml` (All priorities)

**Total**: ~20 files

### Estimated Effort

| Priority | Effort | Risk | Impact |
|----------|--------|------|--------|
| Priority 1 (VectorUpsert) | 2 days | Low | High |
| Priority 2 (VectorSearch) | 3 days | Medium | Medium |
| Priority 3 (CodeExecution) | 1 day | Low | High |
| Priority 4 (Standardization) | 1 day | Low | Low |
| **Total** | **7 days** | | |

### Implementation Order

1. **Day 1-2**: Priority 1 (VectorUpsertNode + DocumentProcessNode)
2. **Day 3**: Priority 3 (CodeExecutionNode security)
3. **Day 4-6**: Priority 2 (VectorSearchNode advanced options)
4. **Day 7**: Priority 4 (Output key standardization)

### Risk Mitigation

- **Priority 1**: Low risk - VectorProviderService already supports all features
- **Priority 2**: Medium risk - Requires updating multiple provider wrappers
- **Priority 3**: Low risk - Purely additive security checks
- **Priority 4**: Low risk - Only changes defaults, fully backward compatible
