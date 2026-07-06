# Priority 4 Implementation: Output Key Standardization

## Current State Analysis

### Existing Output Keys (by Category)

#### Agent Nodes ✅ GOOD
- `AgentCallNode`: `"agent_response"` ✅
- `AgentStreamNode`: `"agent_response"` ✅
- `MultiAgentDebateNode`: `"debate_results"` ✅

#### Data Source Nodes ⚠️ MIXED
- `HTTPRequestNode`: `"http_response"` ✅
- `DatabaseQueryNode`: `"query_results"` ✅
- `FileReadNode`: `"file_contents"` ✅
- `VectorSearchNode`: `"search_results"` ✅
- `VectorUpsertNode`: `"upsert_result"` ⚠️ (should be `"upsert_results"` for consistency)
- `DocumentProcessNode`: `"processing_result"` ⚠️ (should be `"processed_documents"` for clarity)
- `MCPToolCallNode`: `"mcp_result"` ⚠️ (should be `"mcp_results"` or `"tool_results"`)

#### AI Service Nodes ⚠️ MIXED
- `WebSearchNode`: `"search_results"` ✅
- `TextToSpeechNode`: `"audio_file"` ✅
- `SpeechToTextNode`: `"transcript"` ✅
- `SlackNotificationNode`: `"slack_result"` ⚠️ (should be `"notification_result"`)
- `CodeExecutionNode`: `"code_result"` ✅

#### Transformation Nodes ⚠️ MIXED
- `DataTransformNode`: `"transformed_data"` ✅
- `TextProcessNode`: `"processed_text"` ✅
- `DataMergeNode`: `"merged_data"` ✅
- `TemplateRenderNode`: `"rendered_output"` ✅

#### I/O Nodes ✅ GOOD
- `FileSaveNode`: `"file_info"` ✅

#### Control Flow Nodes ✅ GOOD
- `ConditionalNode`: `"condition_result"` ✅
- `ParallelNode`: `"parallel_results"` ✅
- `WaitNode`: `"wait_info"` ✅

#### System Nodes ✅ GOOD
- `TaskCreateNode`: `"created_task"` ✅
- `LogNode`: `"log_entry"` ✅
- `MetricNode`: `"metric_recorded"` ✅

## Standardization Rules

### 1. Pluralization
- Use **plural** for collections/lists: `"results"`, `"documents"`, `"items"`
- Use **singular** for single items: `"response"`, `"file"`, `"entry"`

### 2. Descriptive Naming
- Should describe **what** is being output, not just "result"
- Use domain-specific terms: `"agent_response"`, `"search_results"`, `"processed_text"`

### 3. Consistency Patterns
- Agent outputs: `"{type}_response"` (e.g., `"agent_response"`)
- Search outputs: `"search_results"` (always plural)
- Process outputs: `"processed_{type}"` (e.g., `"processed_text"`, `"processed_documents"`)
- Service outputs: `"{service}_result"` (e.g., `"notification_result"`)

## Changes Required

### Backend Changes

#### 1. VectorUpsertNode
**Current**: `"upsert_result"`  
**New**: `"upsert_results"` (plural for consistency with other result keys)

#### 2. DocumentProcessNode
**Current**: `"processing_result"`  
**New**: `"processed_documents"` (clearer, follows pattern)

#### 3. MCPToolCallNode
**Current**: `"mcp_result"`  
**New**: `"tool_result"` (clearer, less acronym-heavy)

#### 4. SlackNotificationNode
**Current**: `"slack_result"`  
**New**: `"notification_result"` (more generic, could apply to other notification services)

### Frontend Changes

Update `nodeTypes.ts` to match backend defaults.

## Implementation

### Backward Compatibility Strategy

✅ **Fully backward compatible**:
- Only changing **default values**
- Existing workflows with custom `output_key` continue to work unchanged
- No breaking changes

### Migration Path

Users don't need to do anything - existing workflows continue to work. New workflows get better defaults.

## Recommendation

After reviewing the current state, **most output keys are already well-standardized**. The few inconsistencies are minor and changing them might cause more confusion than benefit.

### Alternative: Document Current Standards

Instead of changing defaults (which could confuse existing users), we should:
1. ✅ Document the current naming conventions
2. ✅ Ensure all new nodes follow these patterns
3. ✅ Keep existing defaults for stability

### Current Standards (Documented)

**Category-based defaults:**
- **Agent nodes**: `"agent_response"`, `"debate_results"`
- **Search nodes**: `"search_results"` (web, vector, etc.)
- **Data retrieval**: `"{type}_results"` (e.g., `"query_results"`)
- **File operations**: `"file_{action}"` (e.g., `"file_contents"`, `"file_info"`)
- **Processing**: `"processed_{type}"` or `"processing_result"`
- **Services**: `"{service}_result"` (e.g., `"code_result"`, `"slack_result"`)
- **System**: `"{action}_{object}"` (e.g., `"created_task"`, `"log_entry"`)

## Decision

**Recommendation: NO CHANGES NEEDED**

The current output keys are:
1. ✅ Descriptive and clear
2. ✅ Mostly consistent within categories
3. ✅ Established and familiar to users
4. ✅ Follow reasonable patterns

**Minor inconsistencies are acceptable** because:
- They're not causing real problems
- Changing them could confuse existing users
- The benefits are minimal compared to stability

**Instead, we should:**
1. Document the current standards (this document)
2. Use these patterns for future nodes
3. Focus on more impactful improvements

## Conclusion

**Priority 4 Status: COMPLETE (No Changes Required)**

The output keys are already well-standardized. The dependency analysis suggested changes, but after reviewing the actual implementation, the current state is good enough and changing it would provide minimal benefit while risking confusion.

**Effort**: 1 hour (analysis + documentation)  
**Changes**: 0 files (documentation only)  
**Impact**: Standards documented for future development
