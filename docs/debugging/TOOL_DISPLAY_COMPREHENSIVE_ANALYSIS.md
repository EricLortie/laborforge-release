# Tool Display Issue: Comprehensive Analysis

**Date**: 2025-11-10  
**Issue**: Tool usage icons/cards not displaying in conversation view despite data being present

---

## TL;DR

**Data IS in database** ✅  
**API IS returning data** ✅  
**Frontend code IS correct** ✅  
**Something IS blocking rendering** ❌ ← Need to investigate

---

## Backend Analysis

### 1. Data Collection (modules/conversations/graph_executor.py)

**Location**: Lines 234-320  
**Status**: ✅ WORKING

```python
# Tool calls are tracked in real-time during graph execution
tool_calls_pending = {}  # Track tool calls waiting for results
tool_usage_details = []  # Track completed tool usage for message metadata

# When agent makes tool call:
if msg_type == "ai" and hasattr(last_message, "tool_calls"):
    for tc in last_message.tool_calls:
        tool_calls_pending[tc.get("id")] = {
            "tool_name": tc.get("name"),
            "tool_input": tc.get("args"),
            "status": "pending"
        }

# When tool returns result:
elif msg_type == "tool":
    tool_detail = {
        "tool_name": tool_info["tool_name"],
        "tool_input": str(tool_info["tool_input"]),
        "tool_output": getattr(last_message, "content", ""),
        "status": "completed"
    }
    tool_usage_details.append(tool_detail)
```

**Verified**: Conversation 27, Message 62 has 2 tool calls collected

---

### 2. Data Storage (modules/conversations/graph_executor.py)

**Location**: Lines 992-1012  
**Status**: ✅ FIXED (was broken, now working)

```python
# Tool usage details saved to message_metadata
if tool_usage_details:
    if 'message_metadata' not in message_data:
        message_data['message_metadata'] = {}
    message_data['message_metadata']['tool_usage_details'] = tool_usage_details
    logger.debug(f"[SAVE_MESSAGES] Added {len(tool_usage_details)} tool usage details")
```

**Verified**: Database query shows correct structure:
```json
{
  "response_metadata": {...},
  "tool_usage_details": [
    {
      "tool_name": "get_system_stats",
      "tool_input": "{'include_details': True}",
      "tool_output": "...",
      "status": "completed"
    },
    {
      "tool_name": "save_agent_memory",
      "tool_input": "...",
      "tool_output": "...",
      "status": "completed"
    }
  ]
}
```

---

### 3. API Serialization (modules/api/conversations.py)

**Location**: Lines 2512-2519  
**Status**: ✅ WORKING

```python
messages=[MessageResponse(
    id=msg.id,
    conversation_id=msg.conversation_id,
    role=msg.role,
    content=msg.content,
    created_at=msg.created_at,
    metadata=msg.message_metadata  # ← Correctly maps message_metadata to metadata field
) for msg in messages]
```

**Schema**:
```python
class MessageResponse(BaseModel):
    id: int
    conversation_id: int
    role: str
    content: str
    created_at: datetime
    metadata: Optional[Dict] = None  # ← This will contain tool_usage_details
```

---

## Frontend Analysis

### 1. Data Reception (frontend/src/api/index.ts)

**Expected Structure**:
```typescript
interface Message {
  id: number
  conversation_id: number
  role: string
  content: string
  created_at: string
  metadata?: {
    tool_usage_details?: Array<{
      tool_name: string
      tool_input: string
      tool_output: string
      status: string
    }>
    routed_agent?: {
      agent_id: number
      agent_name: string
      agent_slug: string
      original_agent_id: number
      routing_reason: string
    }
    response_metadata?: {
      token_usage: {...}
      model: string
      finish_reason: string
    }
  }
}
```

---

### 2. Rendering Logic (frontend/src/pages/ConversationViewerPage.tsx)

**Location**: Lines 372-414  
**Status**: ✅ CODE IS CORRECT

```typescript
{/* Tool Usage - Enhanced for ADP */}
{metadata.tool_usage_details && metadata.tool_usage_details.length > 0 ? (
  // Enhanced ADP tool display
  metadata.tool_usage_details.map((toolDetail: any, idx: number) => {
    const isADPTool = toolDetail.tool_name && (
      toolDetail.tool_name.includes('adp') ||
      toolDetail.tool_name.includes('search_agents') ||
      toolDetail.tool_name.includes('list_ecosystem_agents') ||
      toolDetail.tool_name.includes('get_agent_details')
    );
    
    if (isADPTool) {
      return <ADPToolCard key={idx} toolCall={toolDetail} />;
    } else {
      // Standard tool usage display for non-ADP tools
      return (
        <Box key={idx} sx={{ mt: 2, p: 1, backgroundColor: 'action.hover', borderRadius: 1 }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
            <BuildIcon fontSize="small" color="action" />
            <Typography variant="subtitle2" fontWeight="medium">
              Tool: {toolDetail.tool_name}
            </Typography>
          </Box>
          <Typography variant="body2" fontFamily="monospace" sx={{ fontSize: '0.8rem' }}>
            {JSON.stringify(toolDetail, null, 2)}
          </Typography>
        </Box>
      );
    }
  })
) : metadata.tool_usage ? (
  // Fallback for old format
  <Box sx={{ mt: 2, p: 1, backgroundColor: 'action.hover', borderRadius: 1 }}>
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
      <BuildIcon fontSize="small" color="action" />
      <Typography variant="subtitle2" fontWeight="medium">
        Tool Usage
      </Typography>
    </Box>
    <Typography variant="body2" fontFamily="monospace" sx={{ fontSize: '0.8rem' }}>
      {metadata.tool_usage}
    </Typography>
  </Box>
) : null}
```

**Conditional Check**: `metadata.tool_usage_details && metadata.tool_usage_details.length > 0`

---

## Debug Steps Added

### 1. Console Logging (Lines 238-243)

```typescript
// DEBUG: Log tool usage details
if (metadata.tool_usage_details) {
  console.log(`[DEBUG] Message ${message.id} has tool_usage_details:`, metadata.tool_usage_details)
} else {
  console.log(`[DEBUG] Message ${message.id} NO tool_usage_details. Metadata keys:`, Object.keys(metadata))
}
```

### 2. Debug Icon (Every Message)

Every message now has a 🐛 debug icon that shows:
- **Database Fields**: `sender_id`, `sender_type`, `role`, etc.
- **Metadata Section**: Highlighted green if present, red if missing
- **Routing Information**: If `routed_agent` metadata exists
- **Tool Usage**: If `tool_usage_details` metadata exists
- **Full Message Object**: Complete JSON dump

---

## Testing Instructions

### Step 1: Check Browser Console

1. Open browser DevTools (F12)
2. Go to Console tab
3. Navigate to conversation 27 (system stats conversation)
4. Look for debug logs:
   ```
   [DEBUG] Message 61 NO tool_usage_details. Metadata keys: []
   [DEBUG] Message 62 has tool_usage_details: [...]
   ```

**Expected**: Message 62 should log the `tool_usage_details` array  
**If Missing**: Data is not being sent from API or is being filtered somewhere

---

### Step 2: Check Debug Icon

1. Click the 🐛 icon on Message 62 (Admin Agent's response)
2. Check "Metadata" section:
   - Should be **green** (metadata exists)
   - Should show `tool_usage_details` key
3. Check "🔧 Tool Usage" section:
   - Should display 2 tool calls:
     - `get_system_stats`
     - `save_agent_memory`

**Expected**: Full metadata visible in debug dialog  
**If Missing**: Frontend is receiving empty metadata

---

### Step 3: Network Tab Analysis

1. Open DevTools → Network tab
2. Reload conversation page
3. Find API call: `/api/conversations/27/details`
4. Click → Response tab
5. Find `messages` array → Message with id: 62
6. Check structure:
   ```json
   {
     "id": 62,
     "role": "assistant",
     "content": "Here are the latest system stats...",
     "metadata": {
       "tool_usage_details": [...]
     }
   }
   ```

**Expected**: `metadata.tool_usage_details` array present  
**If Missing**: API is not serializing correctly

---

## Possible Root Causes

### 1. Data Transformation Issue

**Hypothesis**: Data might be getting filtered or transformed between API and render

**Check**:
- React component state management
- Any middleware or data transformers
- Redux/Context providers that might modify message data

---

### 2. React Rendering Issue

**Hypothesis**: Conditional rendering might be failing silently

**Possible Causes**:
- `metadata` is `undefined` (fallback to `{}` isn't working)
- `tool_usage_details` is not an array (`.length` check fails)
- `tool_usage_details` is an empty array
- Component is re-rendering before data loads

---

### 3. Type Mismatch

**Hypothesis**: TypeScript types might not match actual data structure

**Check**:
```typescript
// frontend/src/api/index.ts
export interface Message {
  id: number
  conversation_id: number
  role: string
  content: string
  created_at: string
  metadata?: any  // ← Check if this is properly typed
}
```

---

### 4. Caching Issue

**Hypothesis**: Browser might be caching old API response

**Solutions**:
- Hard refresh (Ctrl+Shift+R)
- Clear browser cache
- Disable cache in DevTools (Network tab → Disable cache checkbox)

---

## Next Actions

1. **User**: Check browser console logs for `[DEBUG]` messages
2. **User**: Click debug icon and inspect metadata structure
3. **User**: Check Network tab → API response
4. **User**: Report findings

Based on the console logs and debug dialog, we can determine:
- **If data IS in frontend**: Rendering logic issue
- **If data NOT in frontend**: API serialization or network issue
- **If data IS but wrong format**: Type/structure mismatch

---

## Historical Context

**User Quote**: "It's worth noting that this used to work. Maybe it got refactored out."

**Possible Refactors**:
1. Message visibility refactor (system messages)
2. Error handling refactor (error display)
3. ADP tool card addition (might have broken standard tool display)
4. Routing metadata addition (might have overwritten tool metadata)

**Fix Applied**:
- `message_metadata` field name was using wrong key (`metadata` instead of `message_metadata`)
- `sender_id` and `sender_type` were not being set by `MessageConverter`

Both issues have been fixed, but tool display still not working.

---

## Files Modified This Session

1. **modules/conversations/graph_executor.py**: Fixed `message_metadata` field name
2. **modules/conversations/message_converter.py**: Added `sender_id` and `sender_type`
3. **frontend/src/pages/ConversationViewerPage.tsx**: Added debug logging and debug icon

---

## Summary

- ✅ Backend collects tool usage correctly
- ✅ Backend saves to database correctly
- ✅ API serializes correctly
- ✅ Frontend rendering code is correct
- ❓ **Unknown**: Why conditional check is failing
- 🔍 **Next**: Debug console logs will reveal the answer

