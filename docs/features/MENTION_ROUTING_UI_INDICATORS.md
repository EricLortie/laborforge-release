# Mention Routing UI Indicators

**Date**: 2025-01-10  
**Status**: IMPLEMENTED ✅

## Overview

When a user @mentions an agent in ChatWindow, the backend correctly routes the message to that agent. However, the UI had NO visual indication that routing occurred, making it appear as if "nothing" happened.

This document describes the UI indicators added to make mention routing visible to users.

## Problem

**Backend**: Working ✅
- Mention detection: `MentionParser.parse_mentions()`
- Agent routing: `GraphExecutor.execute_turn()`
- Metadata saved: `routed_agent` in `message_metadata`

**Frontend**: Missing ❌
- No indication which agent actually responded
- Sender name always showed primary conversation agent
- No routing badge or visual cue

**User Experience**: "I tried a tag and still nothing" - routing was invisible!

## Solution

Added **two visual indicators** to `MessageRenderer` (used by `ChatWindow`):

### 1. Dynamic Sender Name

**Priority System** for determining displayed agent name:

```typescript
// PRIORITY 1: Check for @mention routing
if (message.metadata?.routed_agent) {
  return message.metadata.routed_agent.agent_name  // e.g., "Judge"
}

// PRIORITY 2: Check sender_info field
if (message.sender_info) {
  return message.sender_info.display_name
}

// PRIORITY 3: Agent-to-agent conversation participants
if (conversationType === 'agent_to_agent') {
  // Find matching participant
}

// PRIORITY 4: Fallback
return agentName || 'Assistant'
```

**Result**: Sender name shows "**Judge**" instead of "Admin Agent" when routing occurs.

### 2. Routing Badge

A blue `Chip` component displays the mentioned agent:

```tsx
{!isUser && message.metadata?.routed_agent && (
  <Chip 
    label={`@${message.metadata.routed_agent.agent_slug}`}
    size="small"
    color="info"
    icon={<CallSplitIcon />}
    sx={{ height: 20, fontSize: '0.7rem' }}
  />
)}
```

**Result**: Blue badge with `🔀 @judge` appears next to sender name.

## Files Changed

### Frontend
- **`frontend/src/components/MessageRenderer.tsx`**:
  - Added `CallSplitIcon` import
  - Modified `getSenderDisplay()` to check `routed_agent` first
  - Added routing badge chip in message header

### Backend (Already Working)
- **`modules/conversations/graph_executor.py`**: Detects mentions and routes to mentioned agent
- **`modules/services/mention_parser.py`**: Parses `@agent-slug` from message content
- **`modules/conversations/graph_factory.py`**: Builds graph for mentioned agent

## Visual Example

**Before Fix**:
```
[Admin Agent avatar] Admin Agent              12:34 PM
Here are the stats you requested...
```
❌ No indication routing occurred

**After Fix**:
```
[Judge avatar] Judge  [🔀 @judge]              12:34 PM
Here are the stats you requested...
```
✅ Clear visual indication

## Testing

1. **Start a conversation** with Admin Agent
2. **Send message with @mention**: "Hey @judge, what are the system stats?"
3. **Verify routing indicators**:
   - Sender name shows "Judge" (not "Admin Agent")
   - Blue badge shows `🔀 @judge`
   - Judge agent responds (backend routing works)
   - Tool icons appear if Judge used tools

## Related Features

- **Mention Parsing**: `docs/features/MENTION_BASED_ROUTING.md`
- **Mention Flow**: `docs/features/MENTION_CONVERSATION_FLOW.md`
- **Debugging**: `docs/features/MENTION_ROUTING_DEBUG_GUIDE.md`
- **Tool Display Fix**: `docs/bugs/TOOL_ICON_ERROR_RATE_BUG.md`

## Future Enhancements

1. **Tooltip on badge**: Show full routing context (why routing occurred)
2. **Routing icon in avatar**: Different icon for routed agents
3. **Multiple mentions**: UI for when multiple agents are mentioned
4. **Routing history**: Track all routing events in conversation
5. **ConversationViewerPage consistency**: Ensure same indicators in read-only view

## Metadata Structure

When routing occurs, the agent message includes:

```json
{
  "role": "assistant",
  "content": "Agent response...",
  "metadata": {
    "routed_agent": {
      "agent_id": 6,
      "agent_slug": "judge",
      "agent_name": "Judge"
    },
    "tool_usage_details": [...]
  }
}
```

The `routed_agent` field is the key that triggers UI indicators.

