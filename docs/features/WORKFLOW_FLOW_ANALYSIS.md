# Document Summarization Workflow Flow Analysis

## Flow Map: Deterministic vs Agent-Driven

### **DETERMINISTIC (Old-Style Coding) - Blueprint Execution**

1. **Workflow Trigger** (Deterministic)
   - Scheduled task or manual trigger
   - Creates `Task` record in database
   - Routes to `document-summarization` workflow

2. **Workflow Node Execution** (Deterministic)
   - `fetch_document` → Loads document from database
   - `sample_document_content` → Samples chunks (deterministic sampling logic)
   - `call_summarizer` → **AGENT CALL NODE** (see below)
   - `extract_summary_data` → **DETERMINISTIC** - Parses agent response
   - `update_document_status` → **DETERMINISTIC** - Updates database

3. **Tool Call Extraction** (Deterministic - but BROKEN)
   - `extract_summary_data()` expects tool_calls as list of dicts/objects
   - **ERROR**: Receives strings instead: `AttributeError: 'str' object has no attribute 'get'`
   - Location: `modules/workflows/helpers.py:129`

---

### **AGENT-DRIVEN (LLM Tool Usage) - The Problem**

4. **Agent Call Node** (`call_summarizer`)
   - **Workflow specifies**: `tools: [mcp_1_create_summary, mcp_1_get_summary, vector_search_documents_tool]`
   - **Agent actually loads**: `['create_summary', 'get_summary', 'list_summaries', ...]` (LEGACY TOOLS)
   - **Agent calls**: `create_summary` (legacy, not MCP)
   - **Tool execution fails**: `"Invalid JSON input for..."` → `"Tool call was not available"`
   - **Agent gives up**: Responds with text instead of retrying with correct tool

---

## Critical Issues Found

### **Issue 1: Tool Loading Mismatch**
- **Expected**: MCP tools (`mcp_1_create_summary`)
- **Actual**: Legacy tools (`create_summary`)
- **Root Cause**: Agent's tool list includes legacy tools even though workflow specifies MCP tools
- **Evidence**: Log shows `'create_summary', 'get_summary', 'list_summaries'` in available tools

### **Issue 2: Tool Call Format Error**
- **Location**: `modules/workflows/helpers.py:129`
- **Error**: `'str' object has no attribute 'get'`
- **Root Cause**: `tool_calls` list contains strings instead of dicts/objects
- **Impact**: Summary extraction fails completely

### **Issue 3: Agent Tool Execution Failure**
- **Agent called**: `create_summary` (legacy tool)
- **Tool response**: `{"success": false, "error": "Invalid JSON input for..."}`
- **Agent behavior**: Gave up, wrote text response instead
- **Expected**: Should retry with `mcp_1_create_summary` or report error

---

## Flow Breakdown

```
[DETERMINISTIC] Workflow Trigger
    ↓
[DETERMINISTIC] fetch_document → Load from DB
    ↓
[DETERMINISTIC] sample_document_content → Sample chunks
    ↓
[AGENT] call_summarizer Node
    ├─ [DETERMINISTIC] Load agent config
    ├─ [DETERMINISTIC] Assemble prompt (System → Ecosystem → Agent)
    ├─ [DETERMINISTIC] Load tools (PROBLEM: Loads legacy instead of MCP)
    ├─ [AGENT] LLM decides to call `create_summary` (wrong tool)
    ├─ [DETERMINISTIC] Tool execution fails (legacy tool broken)
    ├─ [AGENT] LLM gives up, writes text response
    └─ [DETERMINISTIC] Return response + tool_calls
    ↓
[DETERMINISTIC] extract_summary_data
    ├─ [BROKEN] Tries to parse tool_calls (contains strings, not dicts)
    ├─ [ERROR] AttributeError: 'str' object has no attribute 'get'
    └─ [DETERMINISTIC] Returns error result
    ↓
[DETERMINISTIC] update_document_status
    └─ [DETERMINISTIC] Marks as summarized (summary=None, type=unknown)
```

---

## What Needs Fixing

### **Fixed:**
1. ✅ **Tool Call Format**: Updated `extract_summary_data` to handle string, dict, and object formats

### **Still Needs Fixing:**
1. **Tool Loading**: Agent loads legacy `create_summary` even when workflow specifies `mcp_1_create_summary`
   - Root cause: Agent's default tools include legacy summary tools
   - Workflow specifies: `tools: [mcp_1_create_summary, mcp_1_get_summary, vector_search_documents_tool]`
   - Agent actually loads: `['create_summary', 'get_summary', 'list_summaries', ...]` (legacy) + MCP tools
   - Fix needed: When workflow specifies tools, agent should ONLY use those tools (no legacy fallback)

2. **Agent Tool Selection**: Agent calls wrong tool (`create_summary` instead of `mcp_1_create_summary`)
   - Agent sees both legacy and MCP tools available
   - Agent chooses legacy tool (maybe because it's listed first or simpler name)
   - Legacy tool fails → Agent gives up instead of retrying with MCP tool

3. **Error Handling**: Agent should retry or report error when tool fails
   - Current: Agent gives up and writes text response
   - Expected: Agent should retry with correct tool or report specific error

---

## Evidence from Logs

```
[AGENT] Tool call attempted:
  'name': 'create_summary'  ← WRONG TOOL (should be mcp_1_create_summary)
  'args': {...}  ← Valid arguments

[DETERMINISTIC] Tool execution:
  "Invalid JSON input for..."  ← Legacy tool broken
  "Tool call was not available"  ← Tool unavailable

[AGENT] Final response:
  "LLM response has 0 tool calls"  ← Agent gave up
  Text response: "## Document Analysis Complete..."  ← Just wrote text

[DETERMINISTIC] Extraction:
  AttributeError: 'str' object has no attribute 'get'  ← Format error
  tool_calls contains strings, not dicts
```

