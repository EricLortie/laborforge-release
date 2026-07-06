# Agent Article Creation Flow

**Last Updated**: November 27, 2025  
**Status**: Complete - Ready for Production

---

## Executive Summary

**Yes, it is reasonable to expect an agent to write an article in this stack.** The system has a complete document authoring workflow that enables agents to create structured articles, blog posts, reports, and other documents through a multi-step AI-powered process.

This document traces the complete flow from user request to final article storage and vectorization.

---

## Complete Flow: User Request → Article Created

### 1. **User Initiates Request**

**Endpoint**: `POST /api/conversations/{conversation_id}/messages`

**Request Body**:
```json
{
  "content": "Write an article about the future of AI agents",
  "agent_id": 123
}
```

**Location**: `modules/api/conversations.py:create_message()`

**What Happens**:
- User message is saved to `Message` table
- Conversation is retrieved/created
- Request is routed to `ConversationGraphExecutor`

---

### 2. **Agent Execution Begins**

**Location**: `modules/conversations/graph_executor.py:execute_turn()`

**Flow**:
```
ConversationGraphExecutor.execute_turn()
  ↓
GraphFactory.create_graph() (creates LangGraph instance)
  ↓
Agent receives message with available tools
  ↓
Agent analyzes request and decides to use `author_document` tool
```

**Key Components**:
- **LangGraph Agent**: Created via `GraphFactory` using agent configuration
- **Tool Loading**: Agent's tools are loaded from `EcosystemToolConfig` and MCP servers
- **Tool Available**: `author_document` is registered in `imports/system/tools.yaml`

**Tool Registration**:
- **File**: `imports/system/tools.yaml` (lines 443-489)
- **Tool Name**: `author_document`
- **Implementation**: `modules.tools.document_authoring_tools.author_document`
- **Description**: "Create complete, structured documents (blog posts, newsletters, documentation, reports) using a multi-step AI workflow"

---

### 3. **Agent Calls Document Authoring Tool**

**Location**: `modules/tools/document_authoring_tools.py:author_document()`

**Tool Call**:
```python
author_document(
    document_type="article",
    topic="The Future of AI Agents",
    target_audience="technology enthusiasts",
    length_target=1500,
    agent_id=123,
    ecosystem_id=1
)
```

**What Happens**:
1. Tool validates parameters (`agent_id`, `ecosystem_id` required)
2. Calls `run_document_authoring_workflow()` from `modules/workflows/document_authoring_workflow.py`
3. Logs workflow initiation

**Note**: The tool is marked as DEPRECATED in favor of MCP tools, but it's fully functional and available.

---

### 4. **Document Authoring Workflow Executes**

**Location**: `modules/workflows/document_authoring_workflow.py`

**Workflow Structure**: LangGraph StateGraph with 5 nodes

#### **Workflow Nodes**:

1. **`generate_outline_node()`** - Creates document outline
   - Uses LLM to generate structured outline (JSON or text fallback)
   - Outline includes sections with key points
   - Routes: `expand` → `retry` → `end`

2. **`expand_section_node()`** - Expands each section iteratively
   - Loops through outline sections
   - Generates content for each section with context awareness
   - Routes: `continue` (next section) → `polish` (all done) → `end`

3. **`polish_draft_node()`** - Assembles and refines complete draft
   - Combines all sections into final document
   - Performs coherence checks and refinement
   - Routes: Always to `quality_check`

4. **`quality_check_node()`** - Validates document quality
   - Multi-dimensional quality assessment (clarity, coherence, completeness, etc.)
   - Scores document (0-100)
   - Routes: `save` (pass) → `revise` (needs work) → `end`

5. **`save_and_vectorize_node()`** - Saves document and triggers vectorization
   - **CRITICAL INTEGRATION POINT** (see section 5 below)

**State Structure** (`DocumentAuthoringState`):
```python
{
    # Input
    "document_type": "article",
    "topic": "The Future of AI Agents",
    "target_audience": "technology enthusiasts",
    "length_target": 1500,
    "agent_id": 123,
    "ecosystem_id": 1,
    
    # Workflow state
    "outline": [...],
    "sections": {...},
    "draft": "...",
    "quality_score": 92,
    
    # Output
    "final_document": "...",
    "file_id": 456,
    "vector_collection_id": 78,
    "storage_location": "eco/1/agent/123/...",
    "word_count": 1487
}
```

---

### 5. **Document Saved to Storage**

**Location**: `modules/workflows/document_authoring_workflow.py:save_and_vectorize_node()` (lines 433-568)

**What Gets Created**:

#### **A. Agent-Specific Vector Collection** (if doesn't exist)

**Database Record**: `EcosystemVectorCollection`

**Fields Created**:
- `collection_name`: `{agent_name}_authored_documents` (e.g., `admin_agent_authored_documents`)
- `ecosystem_id`: 1
- `agent_id`: 123
- `is_agent_specific`: `True`
- `description`: `"Documents authored by {Agent.name}"`
- `settings`: `{"auto_vectorize": True, "chunk_strategy": "semantic", "purpose": "agent_knowledge_base"}`

**Purpose**: Creates a knowledge base for the agent to reference its own authored documents

#### **B. File Saved to Storage**

**Service**: `FileStorageService` (`modules/services/file_storage_service.py`)

**Storage Provider**: Uses ecosystem's configured storage (local/S3/Azure/GCS/MinIO)
- **Default**: Local filesystem at `data/uploads/`
- **Path Pattern**: `eco/{ecosystem_id}/agent/{agent_id}/authored/{filename}`

**Filename Generated**:
```
{document_type}_{clean_topic}_{timestamp}.md
Example: article_the_future_of_ai_agents_20251127_143022.md
```

**File Content**: Markdown format of the final document

**Upload Method**: `storage_service.upload_file()`
- Converts document content to bytes
- Saves via configured storage provider
- Returns upload result with file record

#### **C. Database Record Created**

**Database Record**: `EcosystemDocument`

**Fields Created**:
- `ecosystem_id`: 1
- `filename`: `article_the_future_of_ai_agents_20251127_143022.md`
- `file_path`: `eco/1/agent/123/authored/article_the_future_of_ai_agents_20251127_143022.md`
- `file_size`: Document size in bytes
- `mime_type`: `"text/markdown"`
- `status`: `"completed"`
- `upload_date`: Current UTC timestamp
- `processing_metadata`: JSONB with:
  ```json
  {
    "document_type": "article",
    "topic": "The Future of AI Agents",
    "target_audience": "technology enthusiasts",
    "word_count": 1487,
    "quality_score": 92,
    "quality_issues": [],
    "created_by": "agent",
    "workflow": "document_authoring",
    "collection_id": 78,
    "sections_count": 5,
    "agent_id": 123
  }
  ```

**Where to Find**: 
- **Database**: `ecosystem_documents` table
- **File System**: `data/uploads/eco/{ecosystem_id}/agent/{agent_id}/authored/` (or configured storage provider path)

#### **D. RAG Task Created for Vectorization**

**Service**: `RAGTaskService` (`modules/services/rag_task_service.py`)

**Database Record**: `RAGTask`

**Fields Created**:
- `content_id`: File record ID (from `EcosystemDocument`)
- `ecosystem_id`: 1
- `chunking_strategy`: `"semantic"` (best for documents)
- `created_by_agent_id`: 123
- `priority`: `"normal"`
- `status`: `"pending"` (processed by scheduler)

**Purpose**: 
- Scheduled task processes document in background
- Chunks document using semantic strategy
- Generates embeddings via configured embedding provider
- Stores vectors in agent's specific collection (`EcosystemVectorCollection`)

**When It Runs**: 
- Background scheduler (`modules/scheduler/rag_task_processor.py`)
- Processes `RAGTask` records with `status="pending"`
- Updates document chunks in vector database (ChromaDB by default)

---

### 6. **Workflow Returns Success**

**Location**: `modules/tools/document_authoring_tools.py:author_document()` (lines 88-107)

**Return Value** (string message to agent):
```
Document created successfully!

Document type: article
Topic: The Future of AI Agents
Word count: 1487
Quality score: 92/100
Sections: 5
File ID: 456
Storage location: eco/1/agent/123/authored/article_the_future_of_ai_agents_20251127_143022.md
Vector collection: 78
```

**Agent Receives**: Tool call result as string

---

### 7. **Agent Responds to User**

**Location**: `modules/conversations/graph_executor.py:execute_turn()`

**What Happens**:
- Agent receives tool result
- Agent formats response for user
- Response message saved to `Message` table
- Response streamed back to frontend

**Example Agent Response**:
> "I've created an article about 'The Future of AI Agents' for you! The article is 1,487 words long and has a quality score of 92/100. It's been saved to storage (File ID: 456) and will be vectorized shortly so I can reference it in future conversations."

**Message Record**:
- **Table**: `messages`
- **Fields**:
  - `conversation_id`: Conversation ID
  - `sender`: `"agent"`
  - `role`: `"assistant"`
  - `content`: Agent's formatted response
  - `content_type`: `"text"`
  - `tool_usage_details`: JSON with tool call information

---

### 8. **Background Vectorization** (Async)

**Location**: `modules/scheduler/rag_task_processor.py`

**What Happens**:
1. Scheduler picks up `RAGTask` with `status="pending"`
2. Loads document content from storage
3. Chunks document using semantic strategy
4. Generates embeddings for each chunk
5. Stores embeddings in ChromaDB collection (`{agent_name}_authored_documents`)
6. Updates `RAGTask.status` to `"completed"`
7. Updates `EcosystemDocument.vectorized` to `True`

**Timing**: Happens asynchronously, typically within seconds to minutes

**Where Vectors Are Stored**:
- **Vector DB**: ChromaDB (default) or configured vector provider
- **Collection**: Agent-specific collection created in step 5A
- **Metadata**: Includes document ID, section, chunk index, etc.

---

## Data Flow Summary

### **Created Records**:

1. **`EcosystemVectorCollection`** (if first document for agent)
   - Stores vector embeddings for agent's knowledge base
   - Auto-created on first document

2. **`EcosystemDocument`**
   - Main document record
   - Links to file in storage
   - Contains metadata about document

3. **`RAGTask`**
   - Background processing task
   - Triggers vectorization

4. **`Message`** (2 records)
   - User's request message
   - Agent's response message

5. **Vector Embeddings** (in ChromaDB/vector DB)
   - Created asynchronously
   - Enables semantic search over agent's authored documents

### **Files Created**:

1. **Markdown File** (in storage)
   - **Location**: `{storage_provider}/eco/{ecosystem_id}/agent/{agent_id}/authored/{filename}.md`
   - **Content**: Full article in markdown format
   - **Format**: UTF-8 text

### **Data Locations**:

| Data Type | Location | Table/Path |
|-----------|----------|------------|
| Document Record | PostgreSQL | `ecosystem_documents` |
| Vector Collection | PostgreSQL | `ecosystem_vector_collections` |
| RAG Task | PostgreSQL | `rag_tasks` |
| File Content | Storage Provider | `eco/{ecosystem_id}/agent/{agent_id}/authored/` |
| Vector Embeddings | ChromaDB | Collection: `{agent_name}_authored_documents` |
| Conversation Messages | PostgreSQL | `messages` |

---

## Accessing the Article

### **Via API**:

**Get Document**:
```bash
GET /api/content/documents/{document_id}
```

**List Agent's Documents**:
```bash
GET /api/content/documents?agent_id={agent_id}&kind=agent_authored_document
```

### **Via Vector Search**:

Agent can search its own authored documents using `vector_search` tool:
```python
vector_search(
    query="What did I write about AI agents?",
    collection_id={agent_collection_id},
    limit=5
)
```

### **Via File Storage**:

Direct file access through storage provider API or filesystem path.

---

## Prerequisites for Article Creation

### **Required**:

1. **Agent Configuration**:
   - Agent must have `author_document` tool enabled
   - Tool is registered in `imports/system/tools.yaml`
   - Tool must be in agent's `tools` list or available via `EcosystemToolConfig`

2. **Storage Provider**:
   - Ecosystem must have a default storage provider configured
   - Storage provider must be active (`FileStorageProvider.is_active = True`)
   - Storage provider must be set as default (`FileStorageProvider.is_default = True`)

3. **LLM Provider**:
   - Ecosystem must have LLM provider configured for text generation
   - Agent must have valid `provider` and `model` set
   - API keys must be configured for the provider

4. **Vector Provider** (for vectorization):
   - Ecosystem must have vector provider configured (e.g., ChromaDB)
   - Vector provider must be active
   - Embedding model must be configured

### **Optional**:

1. **Agent-Specific Collection**:
   - Created automatically on first document
   - No manual setup required

2. **RAG Task Processing**:
   - Scheduler must be running for background vectorization
   - Vectorization will happen eventually even if scheduler is paused

---

## Quality Assurance

### **Quality Checks Performed**:

1. **Outline Validation**:
   - Outline must have minimum sections
   - Outline must be structured properly

2. **Content Quality** (0-100 score):
   - Clarity
   - Coherence
   - Completeness
   - Relevance to topic
   - Audience appropriateness

3. **Length Validation**:
   - Word count checked against `length_target`
   - Sections validated for appropriate length

4. **Retry Logic**:
   - Outline generation: Up to 3 retries
   - Quality checks: Can trigger revision loop
   - All failures logged for debugging

---

## Error Handling

### **Common Failure Points**:

1. **Storage Provider Missing**:
   - Error: `"No default storage provider found for ecosystem {id}"`
   - Solution: Configure storage provider in ecosystem settings

2. **LLM Provider Error**:
   - Error: API key missing, rate limit, etc.
   - Solution: Check LLM provider configuration

3. **Workflow Timeout**:
   - Error: Workflow exceeds execution time
   - Solution: Increase timeout or simplify document requirements

4. **Vectorization Failure**:
   - Error: Vector provider unavailable
   - Impact: Document is saved but not vectorized
   - Solution: Fix vector provider configuration, RAG task will retry

---

## Performance Considerations

### **Typical Execution Time**:

- **Short Article** (500 words): ~30-60 seconds
- **Medium Article** (1000 words): ~60-120 seconds
- **Long Article** (2000+ words): ~120-300 seconds

**Factors**:
- LLM response time
- Number of sections to expand
- Quality check iterations
- Storage upload speed

### **Async Operations**:

- **File Upload**: Synchronous (must complete before workflow ends)
- **Vectorization**: Asynchronous (happens in background via scheduler)

---

## Example: Complete User Interaction

### **User Request**:
> "Write a 1500-word article about AI agent collaboration for developers"

### **Agent Tool Call**:
```python
author_document(
    document_type="article",
    topic="AI Agent Collaboration for Developers",
    target_audience="developers",
    length_target=1500,
    agent_id=123,
    ecosystem_id=1
)
```

### **What Gets Created**:

1. **File**: `article_ai_agent_collaboration_for_developers_20251127_143022.md`
   - Location: `data/uploads/eco/1/agent/123/authored/`
   - Size: ~8KB (markdown)
   - Content: Full 1,500-word article

2. **Database Records**:
   - `EcosystemDocument` (ID: 456)
   - `EcosystemVectorCollection` (ID: 78, if first document)
   - `RAGTask` (ID: 789, status: "pending")
   - `Message` records (2: user request + agent response)

3. **Vector Embeddings** (created asynchronously):
   - ~10-20 chunks (semantic strategy)
   - Stored in ChromaDB collection: `admin_agent_authored_documents`

### **Agent Response**:
> "I've created a 1,487-word article about AI agent collaboration for developers! The article has a quality score of 92/100 and covers topics like agent communication protocols, task delegation, and collaborative workflows. It's been saved (File ID: 456) and will be vectorized shortly so I can reference it in future conversations."

---

## Conclusion

**Yes, agents can write articles in this stack.** The system provides:

✅ **Complete workflow**: Outline → Expand → Polish → Quality Check → Save  
✅ **Automatic storage**: Documents saved to configured storage provider  
✅ **Vectorization**: Automatic chunking and embedding for future reference  
✅ **Agent knowledge base**: Agent-specific collections for authored documents  
✅ **Quality assurance**: Multi-dimensional quality scoring  
✅ **Error handling**: Robust retry logic and error recovery  
✅ **Metadata tracking**: Full provenance and metadata storage  

The article will be:
- **Saved** to storage (accessible via API/filesystem)
- **Recorded** in database (`EcosystemDocument`)
- **Vectorized** for semantic search
- **Attributed** to the creating agent
- **Available** for future reference by the agent

---

## Related Documentation

- **Document Authoring Workflow**: `docs/features/document-authoring-workflows/PHASE1_COMPLETION_SUMMARY.md`
- **LangGraph Implementation**: `docs/features/LANGGRAPH_IMPLEMENTATION.md`
- **File Storage**: `docs/architecture/modules/api/file_storage.md`
- **RAG Pipeline**: `docs/features/RAG_CHUNKING_REPAIR_SUMMARY.md`
- **Agent Tools**: `docs/development/TOOL_INJECTION_IMPLEMENTATION.md`


