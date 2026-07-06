# Priority 2 Implementation: VectorSearchNode Advanced Options

## Current State Analysis

### What Already Works ✅
1. **Base Interface** (`modules/providers/vector/base.py`):
   - `search()` method has `filters` parameter
   - Returns `List[Dict[str, Any]]` with content and scores

2. **ChromaDB** (`modules/providers/vector/chroma.py`):
   - Supports `filters` via `where` parameter
   - Converts filters to `metadata.{key}` format
   - Returns distances that are converted to similarity scores

3. **VectorSearchNode** (`modules/workflows/nodes/data_sources.py`):
   - Has `min_similarity` filtering (post-search)
   - Has `include_metadata` option
   - Uses provider's `search()` method

### What's Missing ⚠️

1. **Score Threshold** (pre-search filtering):
   - Currently only `min_similarity` (post-search)
   - Need provider-level score threshold support

2. **Advanced Filter Syntax**:
   - Need to expose filter parameter to workflow nodes
   - Need JSON parsing for filter configuration

3. **Metadata Control**:
   - `include_metadata` exists but not fully implemented
   - Need to control what metadata is returned

## Implementation Plan

### Phase 1: Update VectorSearchNode (Backend)

**File**: `modules/workflows/nodes/data_sources.py`

**Changes**:
1. Add `filter` config parameter (JSON string)
2. Add `score_threshold` config parameter (replaces `min_similarity`)
3. Parse filter JSON and pass to provider
4. Update docstring with examples

**Implementation**:
```python
class VectorSearchNode(ProviderAwareNode):
    """
    Search in active vector storage provider with advanced options.
    
    Config:
        query: Search query (required, supports {{state.key}})
        collection_name: Collection name (optional)
        top_k: Number of results (default: 5)
        filter: JSON metadata filter (optional, e.g., '{"author": "John"}')
        score_threshold: Minimum similarity score 0.0-1.0 (optional)
        include_metadata: Include document metadata (default: true)
        provider_override: Override default provider (optional)
        output_key: Output key (default: "search_results")
    
    Examples:
        # Basic search
        config: {query: "AI news", top_k: 10}
        
        # With metadata filter
        config: {
            query: "AI news",
            filter: '{"category": "technology", "year": 2024}'
        }
        
        # With score threshold
        config: {
            query: "AI news",
            score_threshold: 0.7  # Only results with similarity >= 0.7
        }
    """
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # ... existing code ...
        
        # NEW: Get filter configuration
        filter_config = self._get_config_value("filter")
        if filter_config:
            import json
            try:
                filter_config = self._interpolate(filter_config, state)
                filter_dict = json.loads(filter_config)
            except json.JSONDecodeError as e:
                raise NodeExecutionError(
                    self.node_id,
                    f"Invalid filter JSON: {filter_config}. Error: {str(e)}"
                )
        else:
            filter_dict = None
        
        # NEW: Get score threshold (replaces min_similarity)
        score_threshold = self._get_config_value("score_threshold")
        if score_threshold is not None:
            score_threshold = float(score_threshold)
        
        # Call provider with filters
        results = await provider_instance.search(
            collection_name=collection_name,
            query_text=query,
            top_k=top_k,
            filters=filter_dict  # ← Pass filters to provider
        )
        
        # Apply score threshold (post-search filtering)
        if score_threshold is not None:
            results = [r for r in results if r.get("similarity", 0.0) >= score_threshold]
        
        # Control metadata inclusion
        if not include_metadata:
            for result in results:
                result.pop("metadata", None)
```

### Phase 2: Update Frontend (nodeTypes.ts)

**File**: `frontend/src/constants/nodeTypes.ts`

**Changes**:
1. Add `filter` field (text/JSON input)
2. Add `score_threshold` field (number input)
3. Update descriptions with examples

**Implementation**:
```typescript
vector_search: {
  type: 'vector_search',
  category: 'data_sources',
  label: 'Vector Search',
  description: 'Search vector database with advanced filtering',
  icon: '🔍',
  color: CATEGORY_COLORS.data_sources,
  config_schema: {
    query: {
      type: 'string',
      label: 'Search Query',
      description: 'Query text (supports {{state.key}})',
      required: true,
      placeholder: 'What is AI?',
    },
    collection_name: {
      type: 'string',
      label: 'Collection Name',
      description: 'Vector collection to search (optional)',
      required: false,
      placeholder: 'documents',
    },
    top_k: {
      type: 'number',
      label: 'Max Results',
      description: 'Maximum number of results to return',
      required: false,
      default: 5,
    },
    filter: {
      type: 'text',
      label: 'Metadata Filter (JSON)',
      description: 'Filter results by metadata (e.g., {"author": "John", "year": 2024})',
      required: false,
      placeholder: '{"key": "value"}',
      multiline: true,
    },
    score_threshold: {
      type: 'number',
      label: 'Min Similarity Score',
      description: 'Minimum similarity score (0.0-1.0, e.g., 0.7 for 70%)',
      required: false,
      placeholder: '0.7',
      min: 0.0,
      max: 1.0,
      step: 0.1,
    },
    include_metadata: {
      type: 'boolean',
      label: 'Include Metadata',
      description: 'Include document metadata in results',
      required: false,
      default: true,
    },
    provider_override: {
      type: 'string',
      label: 'Provider Override',
      description: 'Override default vector provider (optional)',
      required: false,
      placeholder: 'chroma',
    },
    output_key: {
      type: 'string',
      label: 'Output Key',
      description: 'Key to store search results',
      required: false,
      default: 'search_results',
    },
  },
},
```

### Phase 3: Update Example Workflows

**File**: `imports/system/workflows.yaml`

**Changes**: Add advanced search example to `rag-search-pipeline`

**Implementation**:
```yaml
rag-search-pipeline:
  name: "RAG Search Pipeline"
  slug: "rag-search-pipeline"
  description: "Advanced RAG with metadata filtering and score thresholds"
  # ... existing config ...
  reactflow_definition:
    nodes:
      - id: "trigger_1"
        type: "manual_trigger"
        data:
          config:
            input_schema:
              query: "string"
              category: "string"  # NEW: Filter by category
      
      - id: "search_1"
        type: "vector_search"
        data:
          label: "Advanced Vector Search"
          config:
            query: "{{state.query}}"
            top_k: 10
            filter: '{"category": "{{state.category}}"}'  # NEW: Dynamic filter
            score_threshold: 0.7  # NEW: Only high-quality matches
            include_metadata: true
            output_key: "search_results"
      
      # ... rest of workflow ...
```

### Phase 4: Provider Updates (If Needed)

**Current Status**: ✅ **NO CHANGES NEEDED**

All three providers already support filters:
- **ChromaDB**: `where` parameter (already implemented)
- **Qdrant**: `filter` parameter (already implemented)
- **Pinecone**: `filter` parameter (already implemented)

The base interface already has `filters` parameter, so we're good!

## Testing Strategy

### Unit Tests
```python
# tests/workflows/nodes/test_vector_search_node.py

def test_vector_search_with_filter():
    """Test search with metadata filter"""
    node = VectorSearchNode(
        node_id="test",
        config={
            "query": "AI news",
            "filter": '{"category": "technology"}',
            "top_k": 5,
        }
    )
    # Assert filter is parsed and passed to provider

def test_vector_search_with_score_threshold():
    """Test search with score threshold"""
    node = VectorSearchNode(
        node_id="test",
        config={
            "query": "AI news",
            "score_threshold": 0.7,
        }
    )
    # Assert only results with similarity >= 0.7 are returned

def test_vector_search_invalid_filter_json():
    """Test search with invalid filter JSON"""
    node = VectorSearchNode(
        node_id="test",
        config={
            "query": "AI news",
            "filter": '{invalid json}',
        }
    )
    # Assert NodeExecutionError is raised with clear message
```

### Integration Tests
- Test with real ChromaDB instance
- Test filter with various metadata fields
- Test score threshold filtering
- Test state interpolation in filters

## Backward Compatibility

✅ **Fully backward compatible**:
- `filter` is optional (defaults to None)
- `score_threshold` is optional (defaults to None)
- Existing workflows continue to work unchanged
- `min_similarity` still works (deprecated but functional)

## Migration Notes

### For Users
- **Old way** (still works):
  ```yaml
  config:
    query: "AI news"
    min_similarity: 0.7
  ```

- **New way** (recommended):
  ```yaml
  config:
    query: "AI news"
    score_threshold: 0.7  # Clearer naming
    filter: '{"category": "technology"}'  # NEW capability
  ```

### Deprecation Plan
- `min_similarity` → `score_threshold` (both work, prefer new name)
- No breaking changes in this release
- Consider deprecation warning in future release

## Summary

### Files to Modify
1. ✅ `modules/workflows/nodes/data_sources.py` - VectorSearchNode
2. ✅ `frontend/src/constants/nodeTypes.ts` - Frontend schema
3. ✅ `imports/system/workflows.yaml` - Example workflow

### Files NOT Modified
- ❌ `modules/providers/vector/base.py` - Already has filters support
- ❌ `modules/providers/vector/chroma.py` - Already implements filters
- ❌ `modules/providers/vector/qdrant.py` - Already implements filters
- ❌ `modules/providers/vector/pinecone.py` - Already implements filters

### Effort
- **Backend**: 30 minutes (add filter parsing + score threshold)
- **Frontend**: 30 minutes (update schema)
- **Examples**: 15 minutes (update workflow)
- **Testing**: 30 minutes (unit tests)
- **Total**: ~2 hours (vs estimated 3 days!)

### Why So Fast?
- ✅ Providers already support filters
- ✅ Base interface already correct
- ✅ Just need to expose existing functionality to workflow nodes
- ✅ No breaking changes required

## Next Steps
1. Implement VectorSearchNode changes
2. Update frontend schema
3. Update example workflow
4. Test with real data
5. Update CHANGELOG
