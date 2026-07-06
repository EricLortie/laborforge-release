# Tool Icon Not Displaying - Debug Checklist

**Problem**: Historical messages with tool usage don't show tool icons in ChatWindow, but NEW streaming messages do.

## What We Know ✅

1. **Database has the data**:
   ```bash
   docker exec laborforge-dev-api-1 python scripts/debug_conversation_27.py
   ```
   - Message 62 has `tool_usage_details` ✅
   - 2 tools: `get_system_stats`, `save_agent_memory` ✅

2. **API serialization looks correct**:
   - `MessageResponse` model has `metadata: Optional[Dict]`
   - Endpoint maps `metadata=msg.message_metadata`

3. **NEW messages work**:
   - Conversation 31 streaming message shows tool icon ✅
   - MessageRenderer logs show `hasToolUsage: true` ✅

4. **OLD messages don't work**:
   - Conversation 27 historical message missing tool icon ❌
   - MessageRenderer logs show `hasToolUsage: false` ❌

## Root Cause Hypothesis

**Two competing message loaders** may be stripping metadata:
1. `ChatWindow.tsx` (lines 253-318) - Preserves ALL metadata ✅
2. `ConversationHandler.tsx` (lines 59-81) - WAS stripping metadata, NOW FIXED ✅

**BUT**: The fix might not be applied yet due to caching or build issues!

## Manual Debug Steps

### Step 1: Verify Frontend Build

```bash
# Check the built file includes the fix
docker exec laborforge-dev-frontend-1 grep -A 5 "tool_usage_details" /app/dist/assets/index-*.js
```

**Expected**: Should find references to `tool_usage_details` in the minified build.

### Step 2: Hard Refresh Browser

1. Open https://laborforge.local:8081/ecosystem/admin/conversations/27
2. Press `Ctrl+Shift+R` (Windows) or `Cmd+Shift+R` (Mac) to hard refresh
3. Clear browser cache if needed

### Step 3: Check Browser Console Logs

Open DevTools Console and look for these logs:

```
[ChatWindow] Loading existing messages for conversation 27
[ChatWindow] Loaded 2 existing messages
[ChatWindow] Raw message 0: ...
[ChatWindow] Raw message 1: ...
[ChatWindow] Transformed messages: has_tool_details: true/false
```

**Key question**: Does `has_tool_details: true` appear for message 1?

### Step 4: Check Network Tab

1. Open DevTools Network tab
2. Filter for "details"
3. Look for request to `/api/conversations/27/details`
4. Click on it and check the **Response** tab

**Look for**:
```json
{
  "messages": [
    {
      "id": 61,
      "role": "user",
      ...
    },
    {
      "id": 62,
      "role": "assistant",
      "content": "...",
      "metadata": {
        "tool_usage_details": [...]  <--- IS THIS HERE?
      }
    }
  ]
}
```

### Step 5: Check MessageRenderer Logs

Look for:
```
[MessageRenderer] Agent message: {
  hasToolUsage: false/true,
  has_tool_usage_details_field: false/true,
  tool_usage_details_value: undefined/[...],
  message_keys: [...]
}
```

**Key question**: What does `full_message` show? Does it have `tool_usage_details`?

### Step 6: Check for ConversationHandler Override

Add this temporary debug log to see if ConversationHandler is overwriting:

```typescript
// In ConversationHandler.tsx line 84 (after setMessages)
console.log('[ConversationHandler] Set messages:', formattedMessages.map(m => ({
  has_tool: !!m.tool_usage_details,
  has_metadata: !!m.metadata,
  keys: Object.keys(m)
})))
```

## Possible Issues

### Issue A: Frontend Build Not Applied
**Symptom**: Hard refresh doesn't show new console logs  
**Solution**: 
```bash
docker exec laborforge-dev-frontend-1 npm run build
docker restart laborforge-dev-frontend-1
```

### Issue B: API Not Returning Metadata
**Symptom**: Network tab shows `"metadata": null`  
**Solution**: Check backend Pydantic model configuration
```python
# In MessageResponse model
metadata: Optional[Dict] = None
# Might need: model_config = {"extra": "allow"}
```

### Issue C: Message Transformation Stripping Field
**Symptom**: ChatWindow logs show `has_tool_details: true` but MessageRenderer shows `false`  
**Solution**: Check if there's another `setMessages` call between them (race condition)

### Issue D: React Re-render Issue
**Symptom**: Data appears briefly then disappears  
**Solution**: Check useEffect dependency arrays, might be causing re-fetch

## Next Steps Based on Findings

1. **If network response HAS metadata**: Issue is in frontend transformation
2. **If network response MISSING metadata**: Issue is in backend serialization
3. **If ChatWindow logs show `has_tool_details: true`**: Race condition with ConversationHandler
4. **If MessageRenderer gets wrong message object**: Props passing issue

## Emergency Workaround

If you need to see tool icons NOW, try viewing conversation 27 in `ConversationViewerPage` instead of `ChatWindow`:

Navigate to: `/ecosystem/admin/conversations/view/27`

This uses a different rendering path that might work.

