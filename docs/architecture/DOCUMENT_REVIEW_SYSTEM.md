# Document Review System Architecture

## Problem Statement

The current summarization system has fundamental limitations:

1. **Sampling-only access**: Agents see max 20 representative chunks (typically 1000 tokens each = ~20K tokens max)
2. **No sequential reading**: Vector search finds semantically relevant chunks but can't read documents systematically
3. **No hierarchical summarization**: Long documents (100+ pages) overflow context without map-reduce patterns
4. **No structure awareness**: Agents don't know document TOC, sections, length, or where they are in the document

This means the Summarizer agent is essentially guessing about document content based on a small sample. For a 500-page technical manual, seeing 20 chunks is ~4% coverage with no guarantee the sampled chunks are the most important.

## Solution: Multi-Level Document Access

### Level 1: Document Metadata & Structure

Before reading content, agents should understand what they're working with:

```
get_document_info(content_id)
Returns:
- title, filename, mime_type
- total_chunks, total_tokens, estimated_pages
- sections (if extractable from headings)
- processing_status, has_summary
```

### Level 2: Sequential Chunk Reading

Direct access to document chunks by index range:

```
read_document_chunks(content_id, start_chunk, end_chunk, max_tokens=8000)
Returns:
- chunks: [{index, content, tokens}]
- total_tokens_returned
- has_more (bool)
- next_chunk_index
```

Key features:
- Respects token budget (won't return more than max_tokens)
- Returns continuation info for pagination
- Chunks are in document order (not semantic relevance)

### Level 3: Semantic Search (Existing)

Keep `rag_search_content` for targeted queries within documents.

### Level 4: Hierarchical Summarization Workflow

For documents exceeding context limits, use map-reduce:

```
Phase 1 - Map: Summarize each chunk segment (e.g., every 10 chunks)
Phase 2 - Reduce: Summarize the segment summaries
Phase 3 - Synthesize: Create final coherent summary from reduced summaries
```

## Implementation Plan

### 1. New Internal API Endpoints

**Location**: `modules/api/internal_content.py` (new file)

```python
# Document structure and metadata
POST /internal/content/get-document-info
- content_id: int
- Returns: DocumentInfoResponse

# Sequential chunk reading
POST /internal/content/read-document-chunks
- content_id: int
- start_chunk: int = 0
- end_chunk: int = None (read to end or token limit)
- max_tokens: int = 8000
- Returns: DocumentChunksResponse

# Bulk chunk summaries for hierarchical processing
POST /internal/content/get-chunk-summaries
- content_id: int
- Returns: List of existing chunk-level summaries (if any)
```

### 2. New MCP Tools

**Location**: `mcp_server/content_server.py`

```python
@mcp.tool()
async def get_document_info(content_id: int) -> dict:
    """Get document structure, size, and metadata before reading."""

@mcp.tool()
async def read_document_chunks(
    content_id: int,
    start_chunk: int = 0,
    chunk_count: int = 10,
    max_tokens: int = 8000,
) -> dict:
    """Read document chunks sequentially with token budget awareness."""

@mcp.tool()
async def read_document_section(
    content_id: int,
    section_query: str,
) -> dict:
    """Read chunks matching a section heading or topic."""
```

### 3. Hierarchical Summarization Workflow

**Location**: `imports/system/workflows/hierarchical-document-summarization.yaml`

```yaml
name: Hierarchical Document Summarization
slug: hierarchical-document-summarization
description: |
  Multi-phase summarization for long documents using map-reduce pattern.
  Phase 1: Segment summaries (map)
  Phase 2: Group summaries (reduce)
  Phase 3: Final synthesis

workflow_category: automation
timeout_seconds: 1800  # 30 minutes for very long documents

input_schema:
  required: [content_id]
  properties:
    content_id: {type: integer}
    segment_size: {type: integer, default: 10}  # chunks per segment
    target_summary_length: {type: string, default: "medium"}  # short/medium/long
```

**Workflow Phases**:

1. **fetch_document_info** - Get total chunks, structure
2. **plan_segmentation** - Divide into segments based on size
3. **map_segment_summaries** (loop) - Summarize each segment
4. **reduce_summaries** - Combine segment summaries
5. **synthesize_final** - Create coherent final summary
6. **store_results** - Save summary and segment summaries

### 4. Summarizer Agent Updates

**Location**: `imports/ecosystems/admin/agents.yaml`

Add new tools:
```yaml
mcp_permissions:
  - server: platform-content
    tools:
      - get_document_info        # NEW
      - read_document_chunks     # NEW
      - rag_search_content       # existing
      - create_summary           # existing
      - get_summary              # existing
```

Update system prompt to include workflow awareness:
```
For long documents (>50 chunks):
1. Use get_document_info first to understand scope
2. Use list_available_workflows to find hierarchical-document-summarization
3. Trigger the workflow for comprehensive coverage
4. For specific questions, use rag_search_content or read_document_chunks
```

## Token Budget Guidelines

| Document Size | Approach | Tool Usage |
|--------------|----------|------------|
| < 20 chunks (~20K tokens) | Direct | read_document_chunks (full) |
| 20-100 chunks (~100K tokens) | Sequential + Summary | read_document_chunks in batches |
| > 100 chunks | Hierarchical Workflow | trigger_workflow |

## Data Flow

```
User uploads document
    ↓
RAG processing (chunking + vectorization)
    ↓
EcosystemDocumentChunk rows created (ordered by chunk_index)
    ↓
Agent needs to summarize
    ↓
get_document_info → sees 150 chunks (too many for direct reading)
    ↓
trigger_workflow(hierarchical-document-summarization, {content_id: X})
    ↓
Workflow Phase 1: Read chunks 0-9, summarize → Read chunks 10-19, summarize → ...
    ↓
Workflow Phase 2: Summarize the 15 segment summaries → 3 group summaries
    ↓
Workflow Phase 3: Synthesize final summary from 3 group summaries
    ↓
create_summary(subject_type='document', subject_id=content_id, ...)
```

## Backward Compatibility

- Existing `sample_document_chunks` continues to work for simple cases
- Existing `rag_search_content` unchanged
- New tools are additive, not replacing existing functionality
- Existing document-summarization workflow can call hierarchical version for long docs

## Files to Create/Modify

| File | Action | Purpose |
|------|--------|---------|
| `modules/api/internal_content.py` | CREATE | Internal endpoints for document access |
| `mcp_server/content_server.py` | MODIFY | Add new MCP tools |
| `imports/system/workflows/hierarchical-document-summarization.yaml` | CREATE | Map-reduce workflow |
| `imports/ecosystems/admin/agents.yaml` | MODIFY | Update Summarizer tools |
| `imports/ecosystems/admin/ecosystem.yaml` | MODIFY | Add workflow guidance to system prompt |
| `runtime/api.py` | MODIFY | Register new router |

## Success Criteria

1. Agent can read any document in full (via pagination)
2. Agent knows document size before committing to a strategy
3. Documents >100 chunks use hierarchical summarization automatically
4. Summaries include coverage metrics (what % of document was processed)
5. No context overflow errors regardless of document size
