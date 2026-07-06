# Mention Routing Debug Guide

**Created**: 2025-11-10  
**Status**: Production-Ready

## Overview

This guide explains how to debug @mention routing issues in LaborForge. The system now includes comprehensive debugging metadata to identify which agent actually responded to a message.

## What Was Implemented

###  1. **Backend Routing Metadata** (`modules/conversations/graph_executor.py`)

When an agent responds via @mention routing, the system now saves detailed metadata:

```json
{
  "routed_agent": {
    "agent_id": 6,
    "agent_name": "Judge",
    "agent_slug": "judge",
    "original_agent_id": 1,
    "routing_reason": "mention"
  }
}
```

**Logged at Save Time**:
```
[SAVE_MESSAGES] Added routing metadata: Judge (@judge) responded instead of primary agent 1
```

### 2. **Frontend Debug Badge** (`frontend/src/pages/ConversationViewerPage.tsx`)

**Visual Indicator**: Blue outlined chip appears on routed messages:
```
Judge  🔀 @judge
```

**Hover Tooltip**:
```
Routed via @mention: Judge (ID: 6) responded instead of Admin Agent (ID: 1)
```

### 3. **Correct Sender Name Resolution**

The frontend now:
1. **Checks routing metadata first** - If present, uses the mentioned agent's name
2. **Falls back to conversation agent** - If no routing, uses primary agent

**Code**:
```typescript
if (metadata.routed_agent) {
  senderName = metadata.routed_agent.agent_name || 'Agent'
} else {
  senderName = conversation?.agent?.name || 'Agent'
}
```

### 4. **Agent Handoff Context** (`modules/conversations/graph_executor.py`)

When a mentioned agent takes over, the system adds clarifying context to prevent identity confusion:

```
[AGENT HANDOFF: You are Judge (@judge). 
You were @mentioned to respond to this message. 
The conversation history may show other agents, but YOU are now responding.]

What do you think about that @judge ?
```

This prevents the LLM from saying "I'm the Admin Agent" when it's actually the Judge responding.

## Debugging Workflow

### Step 1: Check Backend Logs

```bash
docker logs laborforge-dev-api-1 --tail 200 2>&1 | Select-String "MENTION|ROUTING|SAVE_MESSAGES"
```

**Look for**:
- `🏷️ MENTION DETECTED: Routing message to @judge (ID: 6)`
- `✅ ROUTING: Using mentioned agent 'Judge' for this turn`
- `🔄 REBUILDING GRAPH: Using mentioned agent's configuration`
- `💬 Adding agent handoff context for @judge`
- `[SAVE_MESSAGES] Using mentioned agent 6 (Judge) instead of primary agent 1`
- `[SAVE_MESSAGES] Added routing metadata: Judge (@judge) responded`

### Step 2: Check Database

```python
from modules.database import SessionLocal
from modules.models import Message

db = SessionLocal()
message = db.query(Message).filter_by(id=YOUR_MESSAGE_ID).first()

print(f"Sender ID: {message.sender_id}")
print(f"Sender Type: {message.sender_type}")
print(f"Metadata: {message.message_metadata}")
```

**Expected for routed message**:
```python
{
  'routed_agent': {
    'agent_id': 6,
    'agent_name': 'Judge',
    'agent_slug': 'judge',
    'original_agent_id': 1
  }
}
```

### Step 3: Check Frontend Display

1. **Sender Label**: Should show mentioned agent's name (e.g., "Judge")
2. **Debug Badge**: Should show `🔀 @judge` chip
3. **Hover Tooltip**: Should show routing details

## Common Issues & Solutions

### Issue: "Admin Agent" label on Judge response

**Cause**: Frontend not reading routing metadata  
**Solution**: Check browser console for errors, verify `message.metadata.routed_agent` exists

### Issue: No debug badge visible

**Cause**: Routing metadata not saved  
**Solution**: Check backend logs for `[SAVE_MESSAGES] Added routing metadata`

### Issue: Judge says "I'm the Admin Agent"

**Cause**: Missing agent handoff context  
**Solution**: Check logs for `💬 Adding agent handoff context`, verify handoff prefix is in input

### Issue: No ADP tool visualization

**Cause 1**: Agent didn't call ADP tools  
**Cause 2**: ADP tools not injected  
**Solution**: Check logs for `Added platform-wide ADP tools to system agent`

## ADP Tool Availability

### Automatic Injection (`modules/conversations/graph_factory.py`)

**All Agents Get**:
- `list_ecosystem_agents_adp` - List agents in their ecosystem
- `get_agent_details_adp` - Get details for agents

**System Agents Additionally Get**:
- `search_agents_adp` - Search agents platform-wide

**Logged**:
```
Added ecosystem ADP tools to agent YourAgent
Added platform-wide ADP tools to system agent Judge
```

## Testing Checklist

- [ ] Start fresh conversation with Admin Agent
- [ ] Send message with `@judge` mention
- [ ] Verify backend logs show routing
- [ ] Verify Judge responds (not Admin Agent)
- [ ] Verify sender label shows "Judge"
- [ ] Verify debug badge shows `🔀 @judge`
- [ ] Verify hover tooltip shows routing details
- [ ] Ask Judge to `list_ecosystem_agents_adp`
- [ ] Verify blue ADP tool card appears
- [ ] Verify card shows agent list with details

## Logs to Always Check

```bash
# Full mention routing flow
docker logs laborforge-dev-api-1 --tail 500 2>&1 | Select-String "mention|MENTION|routing|ROUTING|Judge|judge" | Select-Object -Last 50

# Specific conversation
docker logs laborforge-dev-api-1 --tail 1000 2>&1 | Select-String "conversation_id: YOUR_CONV_ID"

# Tool injection
docker logs laborforge-dev-api-1 --tail 500 2>&1 | Select-String "ADP tools"
```

## Architecture Summary

```
User sends: "What do you think @judge?"
  ↓
MentionParser.parse_mentions() → {"agent_slug": "judge", "agent_id": 6}
  ↓
GraphExecutor detects mention → Loads Judge agent
  ↓
GraphFactory.build_graph_for_agent() → Rebuilds with Judge's config
  ↓
Handoff context added → "[AGENT HANDOFF: You are Judge...]"
  ↓
Judge's LLM generates response
  ↓
_save_conversation_messages() → Saves with routing metadata
  ↓
Frontend renders → "Judge" label + "🔀 @judge" badge
```

## Related Documentation

- **Mention Routing Flow**: `docs/features/MENTION_BASED_ROUTING.md`
- **ADP Tool Visualization**: `docs/features/ADP_TOOL_VISUALIZATION.md` (create if needed)
- **Error Message Formatting**: `docs/features/ERROR_MESSAGE_FORMATTING.md`

