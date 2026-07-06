# Provider Node Architecture - Elegant & Simple Design

**Date**: October 4, 2025  
**Status**: Design Proposal  
**Version**: 1.0

---

## Executive Summary

This document proposes an elegant, user-friendly node architecture for the LangGraph Visual Workflow System that leverages LaborForge's existing provider infrastructure without creating provider-specific nodes for every combination.

**Key Principle**: **"Active Provider" pattern** - nodes automatically use the ecosystem's configured default provider, with optional override capabilities.

---

## Current LaborForge Provider Architecture

### Provider Categories

LaborForge has **4 main provider categories**:

1. **LLM Providers** (Text Generation, Embeddings, Reasoning)
   - OpenAI, Anthropic, Gemini, Mistral, DeepSeek, OpenRouter, etc.
   - Configured per ecosystem with API keys
   - Dynamic model resolution via `UnifiedModelResolver`
   - Capability detection via `provider_models` table

2. **File Storage Providers**
   - Local, AWS S3, MinIO, Azure Blob, Google Cloud, Cloudflare R2
   - Configured per ecosystem with connection settings
   - Factory pattern: `StorageProviderFactory.get_provider()`
   - Default provider selection via `is_default` flag

3. **Vector Storage Providers**
   - ChromaDB, Qdrant, PGVector, Pinecone, Weaviate
   - Configured per ecosystem with connection settings
   - Factory pattern: `VectorProviderFactory.get_provider()`
   - Default provider selection via `is_default` flag

4. **Voice Providers** (TTS/STT)
   - ElevenLabs, Deepgram, OpenAI Whisper
   - Configured per ecosystem with API keys
   - Similar pattern to LLM providers

### Key Services

**FileStorageService** (`modules/services/file_storage_service.py`):
```python
def _get_default_provider(self) -> FileStorageProvider:
    """Get the default storage provider for this ecosystem"""
    provider = self.db.query(FileStorageProvider).filter(
        FileStorageProvider.ecosystem_id == self.ecosystem_id,
        FileStorageProvider.is_default == True,
        FileStorageProvider.is_active == True
    ).first()
    return provider
```

**VectorProviderService** (`modules/services/vector_provider_service.py`):
```python
def get_default_provider(self) -> Optional[EcosystemVectorProvider]:
    """Get the default vector provider for the ecosystem."""
    provider = self.db.query(EcosystemVectorProvider).filter(
        EcosystemVectorProvider.ecosystem_id == self.ecosystem_id,
        EcosystemVectorProvider.is_default == True
    ).first()
    return provider
```

**UnifiedAgent** (`modules/agents/unified_agent.py`):
- Uses ecosystem configuration for provider/model selection
- Leverages `UnifiedModelResolver` for dynamic model resolution
- Integrates with `CascadingConfigManager` for settings

---

## Problem Statement

### The Wrong Approach ❌

Creating provider-specific nodes would lead to:
- **Node Explosion**: 10 file providers × 2 operations = 20 nodes
- **User Confusion**: "Which S3 node do I use?"
- **Maintenance Nightmare**: Update all provider nodes when adding features
- **Configuration Duplication**: Each node needs provider settings
- **Ecosystem Mismatch**: Nodes don't respect ecosystem defaults

### The Right Approach ✅

**"Active Provider" Pattern**:
- One node per operation type (e.g., "File Read", "Vector Search")
- Nodes automatically use ecosystem's default provider
- Optional provider override for advanced use cases
- Leverages existing service layer
- Respects ecosystem configuration

---

## Proposed Node Architecture

### Design Principles

1. **Simplicity First**: Default behavior "just works" without configuration
2. **Ecosystem Aware**: Automatically use ecosystem's configured providers
3. **Override When Needed**: Advanced users can specify providers
4. **Leverage Existing Services**: Use `FileStorageService`, `VectorProviderService`, etc.
5. **Consistent Patterns**: Same approach across all provider categories

---

## Node Catalog

### Category 1: File Operations

#### 1. **File Read Node** 📁
**Type**: `file_read`  
**Purpose**: Read file from active file storage provider

**Config**:
```yaml
file_path: "documents/report.pdf"  # Supports {{state.path}}
provider_override: null  # Optional: "s3", "minio", "local"
encoding: "utf-8"  # For text files
output_key: "file_contents"
```

**Implementation**:
```python
class FileReadNode(WorkflowNode):
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        # Use FileStorageService to get default provider
        storage_service = FileStorageService(self.db, state["ecosystem_id"])
        
        # Get provider (default or override)
        provider_name = self._get_config_value("provider_override")
        provider_instance, provider_config = await storage_service._get_storage_provider_instance(provider_name)
        
        # Read file
        file_path = self._interpolate(self._get_config_value("file_path", required=True), state)
        file_data = await provider_instance.download_file(file_path)
        
        # Decode if needed
        encoding = self._get_config_value("encoding", default="utf-8")
        if encoding:
            content = file_data.decode(encoding)
        else:
            content = file_data
        
        output_key = self._get_config_value("output_key", default="file_contents")
        
        return {
            "state": {
                output_key: content,
                f"{output_key}_metadata": {
                    "provider": provider_config.provider_name,
                    "file_path": file_path,
                    "size_bytes": len(file_data)
                }
            },
            "logs": [f"Read file from {provider_config.provider_name}: {file_path}"]
        }
```

**UI Behavior**:
- Default: Shows "Active File Provider" (grayed out)
- Override: Dropdown with available providers for ecosystem

---

#### 2. **File Write Node** 💾
**Type**: `file_write`  
**Purpose**: Write file to active file storage provider

**Config**:
```yaml
file_path: "output/{{state.filename}}.txt"
content_key: "report_text"  # Key to read from state
provider_override: null
encoding: "utf-8"
overwrite: true
```

**Implementation**: Similar to File Read, uses `FileStorageService`

---

### Category 2: Vector Operations

#### 3. **Vector Search Node** 🔍
**Type**: `vector_search`  
**Purpose**: Search vectors in active vector provider

**Config**:
```yaml
query: "{{state.search_query}}"
collection_name: "documents"  # Optional, uses default
top_k: 5
provider_override: null  # Optional: "chroma", "qdrant", "pinecone"
include_metadata: true
output_key: "search_results"
```

**Implementation**:
```python
class VectorSearchNode(WorkflowNode):
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        # Use VectorProviderService to get default provider
        vector_service = VectorProviderService(self.db, state["ecosystem_id"])
        
        # Get provider (default or override)
        provider_name = self._get_config_value("provider_override")
        if provider_name:
            provider_config = vector_service.get_provider_by_name(provider_name)
        else:
            provider_config = vector_service.get_default_provider()
        
        # Create provider instance
        provider_instance = VectorProviderFactory.get_provider(
            provider_config.provider_name,
            state["ecosystem_id"],
            provider_config.connection_config
        )
        
        # Perform search
        query = self._interpolate(self._get_config_value("query", required=True), state)
        collection_name = self._get_config_value("collection_name")
        top_k = self._get_config_value("top_k", default=5)
        
        results = await provider_instance.search(
            collection_name=collection_name,
            query_text=query,
            top_k=top_k
        )
        
        output_key = self._get_config_value("output_key", default="search_results")
        
        return {
            "state": {
                output_key: results,
                f"{output_key}_metadata": {
                    "provider": provider_config.provider_name,
                    "collection": collection_name,
                    "result_count": len(results)
                }
            },
            "logs": [f"Vector search in {provider_config.provider_name}: {len(results)} results"]
        }
```

---

#### 4. **Vector Upsert Node** 📤
**Type**: `vector_upsert`  
**Purpose**: Store vectors in active vector provider

**Config**:
```yaml
documents_key: "chunks"  # Key containing list of documents
collection_name: "documents"
provider_override: null
batch_size: 100
output_key: "upsert_result"
```

**Implementation**: Similar to Vector Search, uses `VectorProviderService`

---

### Category 3: Document Processing

#### 5. **Document Process Node** 📄
**Type**: `document_process`  
**Purpose**: Full document processing pipeline (file → chunks → vectors)

**Config**:
```yaml
file_path: "{{state.document_path}}"
chunking_strategy: "smart"  # or "fixed_size", "semantic", etc.
chunk_size: 1000
chunk_overlap: 200
collection_name: "documents"
file_provider_override: null
vector_provider_override: null
output_key: "processing_result"
```

**Implementation**:
```python
class DocumentProcessNode(WorkflowNode):
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        # This node orchestrates the full pipeline:
        # 1. Read file (FileStorageService)
        # 2. Extract text (DocumentProcessor)
        # 3. Chunk content (ContentVectorService)
        # 4. Generate embeddings (via ecosystem embedding model)
        # 5. Store in vector DB (VectorProviderService)
        
        # Use existing services
        storage_service = FileStorageService(self.db, state["ecosystem_id"])
        vector_service = ContentVectorService(self.db, state["ecosystem_id"])
        
        # Get file
        file_path = self._interpolate(self._get_config_value("file_path", required=True), state)
        provider_name = self._get_config_value("file_provider_override")
        provider_instance, _ = await storage_service._get_storage_provider_instance(provider_name)
        file_data = await provider_instance.download_file(file_path)
        
        # Process document (uses existing pipeline)
        processing_options = {
            "chunking_strategy": self._get_config_value("chunking_strategy", default="smart"),
            "chunk_size": self._get_config_value("chunk_size", default=1000),
            "chunk_overlap": self._get_config_value("chunk_overlap", default=200),
        }
        
        # Create temporary content record for processing
        # (or use existing content_id if provided)
        result = await vector_service.process_content_for_vector(
            content_id=...,  # From state or create temp
            collection_name=self._get_config_value("collection_name"),
            processing_options=processing_options
        )
        
        output_key = self._get_config_value("output_key", default="processing_result")
        
        return {
            "state": {
                output_key: result,
                "chunks_created": result.get("chunks_created", 0),
                "vectors_stored": result.get("vectors_stored", 0)
            },
            "logs": [f"Processed document: {result.get('chunks_created', 0)} chunks created"]
        }
```

**Why This Node**:
- Combines file + vector operations
- Matches existing LaborForge document processing flow
- Simplifies common use case: "ingest document for RAG"

---

### Category 4: Agent Operations (Already Implemented ✅)

#### 6. **Agent Call Node** 🤖
**Type**: `agent_call`  
**Purpose**: Call an agent (uses ecosystem's LLM provider automatically)

**Config**:
```yaml
agent_id: 1  # Agent already has provider/model configured
message: "{{state.user_input}}"
temperature: 0.7  # Optional override
output_key: "agent_response"
```

**Why This Works**:
- Agent already has provider/model configured in database
- `UnifiedAgent` uses ecosystem configuration automatically
- No need for provider override - it's in the agent config

---

## Configuration UI Design

### Simple Mode (Default)

**File Read Node**:
```
┌─────────────────────────────────────┐
│ File Read                           │
├─────────────────────────────────────┤
│ File Path *                         │
│ [documents/report.pdf          ]    │
│                                     │
│ Encoding                            │
│ [utf-8 ▼]                          │
│                                     │
│ Output Key                          │
│ [file_contents                 ]    │
│                                     │
│ Provider: Active File Provider      │
│ (Currently: AWS S3)                 │
└─────────────────────────────────────┘
```

### Advanced Mode (With Override)

**File Read Node** (Advanced):
```
┌─────────────────────────────────────┐
│ File Read                           │
├─────────────────────────────────────┤
│ File Path *                         │
│ [documents/report.pdf          ]    │
│                                     │
│ Encoding                            │
│ [utf-8 ▼]                          │
│                                     │
│ Output Key                          │
│ [file_contents                 ]    │
│                                     │
│ [✓] Override Provider               │
│ Provider                            │
│ [MinIO ▼]                          │
│   • AWS S3 (Default)                │
│   • MinIO                           │
│   • Local Storage                   │
│   • Azure Blob                      │
└─────────────────────────────────────┘
```

---

## Integration with Existing Services

### Service Layer Mapping

| Node Type | Service Used | Method |
|-----------|-------------|--------|
| File Read | `FileStorageService` | `_get_storage_provider_instance()` |
| File Write | `FileStorageService` | `_get_storage_provider_instance()` |
| Vector Search | `VectorProviderService` | `get_default_provider()` |
| Vector Upsert | `VectorProviderService` | `get_default_provider()` |
| Document Process | `ContentVectorService` | `process_content_for_vector()` |
| Agent Call | `UnifiedAgent` | (already uses ecosystem config) |

### Ecosystem Configuration Flow

```
User Configures Ecosystem
    ↓
Sets Default Providers
    • File Storage: AWS S3
    • Vector Storage: Qdrant
    • LLM Provider: OpenAI
    ↓
Creates Workflow
    ↓
Adds "File Read" Node
    ↓
Node Automatically Uses AWS S3
    (No configuration needed!)
    ↓
Optional: Override to MinIO
    (Advanced use case)
```

---

## Node Implementation Pattern

### Base Pattern for All Provider Nodes

```python
class ProviderAwareNode(WorkflowNode):
    """Base class for nodes that use ecosystem providers"""
    
    def _get_provider_service(self, state: WorkflowState, service_type: str):
        """Get the appropriate service for this ecosystem"""
        ecosystem_id = state["ecosystem_id"]
        
        if service_type == "file_storage":
            return FileStorageService(self.db, ecosystem_id)
        elif service_type == "vector_storage":
            return VectorProviderService(self.db, ecosystem_id)
        else:
            raise ValueError(f"Unknown service type: {service_type}")
    
    def _get_provider_instance(self, service, provider_override: Optional[str] = None):
        """Get provider instance (default or override)"""
        if provider_override:
            return service.get_provider_by_name(provider_override)
        else:
            return service.get_default_provider()
```

---

## Benefits of This Approach

### For Users ✅

1. **Simple by Default**: Just drag "File Read" node, it works
2. **Ecosystem Aware**: Respects their provider configuration
3. **No Provider Knowledge Needed**: Don't need to know which provider is active
4. **Override When Needed**: Advanced users can specify providers
5. **Consistent Experience**: Same pattern across all provider types

### For Developers ✅

1. **Leverage Existing Services**: No reinventing the wheel
2. **Maintainable**: One node per operation, not per provider
3. **Extensible**: Add new providers without changing nodes
4. **Testable**: Mock services, not providers
5. **DRY**: Provider logic lives in services, not nodes

### For System ✅

1. **Respects Ecosystem Configuration**: Uses existing settings
2. **Follows Existing Patterns**: Consistent with rest of LaborForge
3. **Scales Well**: Adding providers doesn't add nodes
4. **Integrates Cleanly**: Uses existing service layer
5. **Maintains Separation**: Nodes orchestrate, services execute

---

## Comparison: Provider-Specific vs Active Provider

### Provider-Specific Approach ❌

**Nodes Needed**:
- File Read (S3)
- File Read (MinIO)
- File Read (Azure)
- File Read (GCS)
- File Read (Local)
- File Write (S3)
- File Write (MinIO)
- ... **50+ nodes just for file operations!**

**User Experience**:
```
User: "I want to read a file"
System: "Which provider? S3? MinIO? Azure? GCS? Local?"
User: "I don't know, what's configured?"
System: "Check your ecosystem settings..."
User: "This is too complicated!"
```

### Active Provider Approach ✅

**Nodes Needed**:
- File Read
- File Write
- **2 nodes for all file operations!**

**User Experience**:
```
User: "I want to read a file"
System: "Sure! Using your active file provider (AWS S3)"
User: "Perfect!"
```

---

## Implementation Priority

### Phase 6B: Core Nodes (High Priority)

1. **File Read Node** - Read from active file storage
2. **File Write Node** - Write to active file storage
3. **Vector Search Node** - Search in active vector storage
4. **Vector Upsert Node** - Store in active vector storage
5. **Document Process Node** - Full pipeline (file → vectors)

### Phase 6C: Extended Nodes (Medium Priority)

6. **HTTP Request Node** - External API calls
7. **Database Query Node** - SQL queries
8. **JSON Transform Node** - Data transformation
9. **Template Render Node** - Jinja2 templating
10. **Log Node** - Structured logging

### Phase 7: System Integration (Low Priority)

11. **Email Send Node** - Email notifications
12. **Notification Node** - In-app notifications
13. **Task Create Node** - Background tasks
14. **Metrics Node** - Performance tracking

---

## Example Workflows

### Workflow 1: Document Processing (Simple)

```
Manual Trigger
    ↓
Document Process Node
    • file_path: "uploads/{{state.filename}}"
    • chunking_strategy: "smart"
    • Uses active file provider (S3)
    • Uses active vector provider (Qdrant)
    ↓
Agent Call Node
    • message: "Summarize: {{state.processing_result}}"
    ↓
File Write Node
    • file_path: "summaries/{{state.filename}}.txt"
    • content_key: "agent_response"
    • Uses active file provider (S3)
```

**User Configuration**: ZERO! All uses ecosystem defaults.

### Workflow 2: Multi-Provider (Advanced)

```
Manual Trigger
    ↓
File Read Node
    • file_path: "input/data.csv"
    • provider_override: "local"  # Read from local
    ↓
Agent Call Node
    • message: "Analyze: {{state.file_contents}}"
    ↓
File Write Node
    • file_path: "output/analysis.txt"
    • content_key: "agent_response"
    • provider_override: "s3"  # Write to S3
```

**User Configuration**: Minimal, only where override needed.

---

## Migration Path

### Existing Nodes (Already Implemented)

- ✅ Agent Call Node - Already uses ecosystem config
- ✅ Agent Stream Node - Already uses ecosystem config
- ✅ Multi-Agent Debate Node - Already uses ecosystem config

### New Nodes (To Implement)

- 🔨 File Read Node - Use `FileStorageService`
- 🔨 File Write Node - Use `FileStorageService`
- 🔨 Vector Search Node - Use `VectorProviderService`
- 🔨 Vector Upsert Node - Use `VectorProviderService`
- 🔨 Document Process Node - Use `ContentVectorService`

### No Breaking Changes

- Existing workflows continue to work
- New nodes follow same pattern
- Services remain unchanged
- Provider configuration unchanged

---

## Conclusion

The **"Active Provider" pattern** is the elegant solution for LaborForge workflows:

✅ **Simple**: Default behavior "just works"  
✅ **Powerful**: Override when needed  
✅ **Maintainable**: One node per operation  
✅ **Scalable**: Add providers without adding nodes  
✅ **Consistent**: Same pattern everywhere  
✅ **Integrated**: Leverages existing services  

**Recommendation**: Implement this pattern for all provider-dependent nodes.

---

**Status**: Ready for Implementation  
**Next Step**: Implement File Read/Write nodes using this pattern


