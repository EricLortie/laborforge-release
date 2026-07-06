# Agent Discovery Protocol - @Mention Tagging Analysis

## Executive Summary

**Current Status**: @Mention autocomplete is **implemented** but @mention processing in conversations is **NOT implemented**. Tagged agents cannot currently participate in conversations.

**What Works**:
- ✅ @mention autocomplete in chat input
- ✅ Agent search/discovery via ADP API
- ✅ Frontend UI for suggesting agents

**What's Missing**:
- ❌ Backend parsing of @mentions from message content
- ❌ Adding tagged agents to conversation participants
- ❌ Notifying tagged agents of mention
- ❌ Converting user-agent → multi-agent conversation

---

## Current @Mention Flow (Frontend Only)

### 1. **User Types `@` in Chat**

Location: `frontend/src/components/chat/StreamlinedChatInput.tsx`

```typescript
// User types "@ju"
onChange={(e) => {
  onChange(e.target.value);
  // Update mention autocomplete with cursor position
  const cursorPosition = e.target.selectionStart || 0;
  mentionAutocomplete.handleInputChange(e.target.value, cursorPosition);
}}
```

### 2. **Autocomplete Searches Agents**

Location: `frontend/src/hooks/useMentionAutocomplete.ts`

```typescript
// Debounced search (200ms)
const searchForAgents = useCallback(async (query: string) => {
  const results = await searchAgents(query, ecosystemSlug); // Calls ADP API
  setSuggestions(results);
  setIsOpen(results.length > 0);
}, [ecosystemSlug]);
```

**API Call**: `GET /api/adp/v1/ecosystems/admin/agents?search=ju`

### 3. **User Selects Agent**

Location: `frontend/src/hooks/useMentionAutocomplete.ts`

```typescript
// User selects "Judge" agent
const handleSelect = useCallback((agent: AgentListItem) => {
  const mention = `@${agent.slug}`; // "@judge"
  const endPos = mentionStart + 1 + mentionQuery.length;
  
  onMentionInsert(mention, mentionStart, endPos); // Inserts "@judge" into input
  close();
}, [mentionStart, mentionQuery, onMentionInsert, close]);
```

### 4. **Message Sent**

Message content: `"hey @judge can you help with this?"`

**⚠️ PROBLEM**: Message is sent to backend as plain text. No parsing, no agent addition, no notification.

---

## What Happens Now (Broken Flow)

1. **User sends**: `"hey @judge can you help with this?"`
2. **Backend receives**: Plain text message in `POST /api/chat/agent/{agent_id}/chat`
3. **Conversation stays**: `user-agent` (single agent)
4. **Tagged agent (@judge)**: Never notified, never added, cannot respond
5. **Result**: @mention is just text, no functionality

---

## What SHOULD Happen (Target Flow)

### 1. **Frontend Sends Message with Mentions**

**Current** (broken):
```json
POST /api/conversations/{conversation_id}/messages
{
  "content": "hey @judge can you help with this?"
}
```

**Target** (functional):
```json
POST /api/conversations/{conversation_id}/messages
{
  "content": "hey @judge can you help with this?",
  "mentions": [
    {
      "agent_slug": "judge",
      "agent_id": 5,
      "position_start": 4,
      "position_end": 10
    }
  ]
}
```

### 2. **Backend Parses Mentions**

Location: `modules/api/conversations.py` (NEW LOGIC NEEDED)

```python
@router.post("/{conversation_id}/messages")
async def add_message_with_mentions(
    conversation_id: int,
    request: AddMessageRequest,  # NEW: includes mentions
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    # 1. Save message
    message = Message(
        conversation_id=conversation_id,
        content=request.content,
        sender="user",
        mentioned_agents=request.mentions  # NEW: Store mentions
    )
    db.add(message)
    
    # 2. Convert conversation to multi-agent if needed
    conversation = db.query(Conversation).filter_by(id=conversation_id).first()
    if conversation.conversation_type == "user-agent" and request.mentions:
        # Upgrade to multi-agent conversation
        conversation.conversation_type = "mixed-group"
        conversation.participants = [
            {"id": conversation.agent_id, "type": "agent", "role": "primary"},
            *[{"id": m.agent_id, "type": "agent", "role": "tagged"} for m in request.mentions]
        ]
    
    # 3. Add mentioned agents as participants
    for mention in request.mentions:
        add_conversation_participant(
            conversation_id=conversation_id,
            participant_id=mention.agent_id,
            participant_type="agent",
            role="tagged"
        )
    
    # 4. Notify mentioned agents (via ADP invoke or internal notification)
    for mention in request.mentions:
        notify_agent_of_mention(
            agent_id=mention.agent_id,
            conversation_id=conversation_id,
            message_id=message.id,
            mentioning_user=user.id
        )
    
    db.commit()
    return message
```

### 3. **Agent Can Respond**

Once added as participant, agent can respond using existing multi-agent conversation flow:

```python
# Agent "Judge" is now in conversation.participants
# Agent can execute turn using ConversationGraphExecutor
executor = ConversationGraphExecutor(db)
response = await executor.execute_turn(
    conversation_id=conversation_id,
    agent_id=mentioned_agent.id,
    user_message=None  # Agent responding to mention, not new user message
)
```

---

## Implementation Gaps

### **Gap 1: Backend Mention Parsing** ❌

**Missing**: Logic to extract @mentions from message content

**Needed**:
```python
# modules/services/mention_parser.py (NEW FILE)

import re
from typing import List, Optional
from modules.models import Agent
from sqlalchemy.orm import Session

class MentionParser:
    """Parse @mentions from message content."""
    
    @staticmethod
    def parse_mentions(content: str, ecosystem_id: int, db: Session) -> List[dict]:
        """
        Extract @mentions from message and resolve to agents.
        
        Returns:
            [{"agent_slug": "judge", "agent_id": 5, "position": (4, 10)}, ...]
        """
        # Regex: @[a-z0-9-]+ (matches @judge, @admin-agent, etc.)
        mention_pattern = r'@([a-z0-9-]+)'
        matches = re.finditer(mention_pattern, content, re.IGNORECASE)
        
        mentions = []
        for match in matches:
            slug = match.group(1)
            agent = db.query(Agent).filter(
                Agent.slug == slug,
                Agent.ecosystem_id == ecosystem_id,
                Agent.enabled == True
            ).first()
            
            if agent:
                mentions.append({
                    "agent_slug": slug,
                    "agent_id": agent.id,
                    "agent_name": agent.name,
                    "position_start": match.start(),
                    "position_end": match.end()
                })
        
        return mentions
```

### **Gap 2: Conversation Type Conversion** ❌

**Missing**: Logic to convert `user-agent` → `mixed-group` when agents are tagged

**Needed**:
```python
# modules/services/conversation_upgrade.py (NEW FILE)

from modules.models import Conversation, ConversationParticipant
from sqlalchemy.orm import Session

def upgrade_to_multi_agent(
    conversation: Conversation,
    mentioned_agent_ids: List[int],
    db: Session
) -> None:
    """
    Upgrade a user-agent conversation to multi-agent when agents are tagged.
    
    Args:
        conversation: Existing conversation
        mentioned_agent_ids: IDs of newly mentioned agents
        db: Database session
    """
    if conversation.conversation_type != "user-agent":
        return  # Already multi-agent
    
    # 1. Change conversation type
    conversation.conversation_type = "mixed-group"
    conversation.orchestration_mode = "network"  # Free-form multi-agent
    
    # 2. Build participants list
    participants = [
        {"id": conversation.agent_id, "type": "agent", "role": "primary"}
    ]
    
    for agent_id in mentioned_agent_ids:
        if agent_id != conversation.agent_id:  # Don't duplicate primary agent
            participants.append({
                "id": agent_id,
                "type": "agent",
                "role": "tagged"
            })
    
    conversation.participants = participants
    
    # 3. Create ConversationParticipant records
    for idx, participant in enumerate(participants):
        conv_participant = ConversationParticipant(
            conversation_id=conversation.id,
            participant_id=participant["id"],
            participant_type=participant["type"],
            role=participant["role"],
            join_order=idx + 1,
            status="active"
        )
        db.add(conv_participant)
    
    db.flush()
```

### **Gap 3: Agent Notification** ❌

**Missing**: Notify agents when they're mentioned

**Options**:

**Option A**: Use ADP Invoke (cleaner, protocol-compliant)
```python
# modules/services/agent_notification.py (NEW FILE)

from modules.protocols.adp.server import invoke_ecosystem_agent

async def notify_agent_of_mention(
    agent_id: int,
    conversation_id: int,
    message_id: int,
    mentioning_user_id: int,
    db: Session
) -> None:
    """Notify agent they were mentioned in a conversation."""
    
    agent = db.query(Agent).filter_by(id=agent_id).first()
    message = db.query(Message).filter_by(id=message_id).first()
    
    # Use ADP invoke to notify agent
    invoke_request = {
        "method": "mention",
        "params": {
            "conversation_id": conversation_id,
            "message_id": message_id,
            "message_content": message.content,
            "mentioned_by_user_id": mentioning_user_id,
            "context": "tagged_in_conversation"
        }
    }
    
    # Agent can choose to respond or ignore
    # Response will be added to conversation via normal message flow
    response = await invoke_ecosystem_agent(
        ecosystem_slug=agent.ecosystem.slug,
        agent_slug=agent.slug,
        request=invoke_request,
        db=db
    )
```

**Option B**: Internal Notification (faster, simpler for MVP)
```python
# Just add agent to conversation, let them respond naturally
# No explicit notification needed - agent sees they're in conversation
```

### **Gap 4: Frontend Message Metadata** ⚠️ (Partial)

**Current**: Frontend inserts `@judge` as plain text

**Needed**: Frontend tracks mentions and sends metadata

```typescript
// frontend/src/components/chat/StreamlinedChatInput.tsx

// Track mentions in state
const [mentions, setMentions] = useState<AgentMention[]>([]);

const handleMentionInsert = (mention: string, startPos: number, endPos: number) => {
  // Insert text
  const newValue = value.substring(0, startPos) + mention + value.substring(endPos);
  onChange(newValue);
  
  // Track mention metadata
  const agent = suggestions.find(a => `@${a.slug}` === mention);
  if (agent) {
    setMentions([...mentions, {
      agent_id: agent.id,
      agent_slug: agent.slug,
      position_start: startPos,
      position_end: startPos + mention.length
    }]);
  }
};

// Send mentions with message
const handleSend = () => {
  onSend(value, mentions); // NEW: Pass mentions
};
```

---

## Existing Infrastructure (Leverage)

### ✅ **Multi-Agent Conversations** (Already Built)

Location: `modules/api/conversations.py`

- `add_conversation_participant()` - Adds agents to conversations ✅
- `get_conversation_participants()` - Lists participants ✅
- Multi-agent conversation types: `mixed-group`, `agent-agent` ✅
- `ConversationParticipant` model ✅

**Status**: Fully functional, just needs to be triggered by @mentions

### ✅ **Agent Discovery** (Already Built)

Location: `modules/protocols/adp/server.py`

- `GET /api/adp/v1/agents` - Search agents ✅
- `GET /api/adp/v1/ecosystems/{slug}/agents/{agent_slug}` - Get agent details ✅
- `POST /api/adp/v1/ecosystems/{slug}/agents/{agent_slug}/invoke` - Invoke agent ✅
- ADP cache for fast lookup ✅

**Status**: Fully functional, used by autocomplete

### ✅ **Agent Invocation** (Already Built)

Location: `modules/protocols/adp/server.py`

- Agents can be invoked with context ✅
- Supports conversation context ✅
- Returns response ✅

**Status**: Ready to use for agent notification

### ⚠️ **Conversation Graph Executor** (Needs Mention Support)

Location: `modules/conversations/graph_executor.py`

**Current**: Executes turns for single agent or orchestrated multi-agent

**Needed**: Support for "tagged" agents responding without orchestration

---

## Implementation Roadmap

### **Phase 1: Backend @Mention Parsing** (Week 1)

**Goal**: Backend can extract @mentions from messages

**Tasks**:
1. Create `modules/services/mention_parser.py`
2. Add `mentioned_agents` field to `Message` model
3. Parse mentions in `add_message` endpoint
4. Write tests for mention parsing

**Deliverable**: Backend logs extracted mentions

---

### **Phase 2: Conversation Upgrade** (Week 1)

**Goal**: user-agent → mixed-group when agents are tagged

**Tasks**:
1. Create `modules/services/conversation_upgrade.py`
2. Implement `upgrade_to_multi_agent()`
3. Add participants via `add_conversation_participant()`
4. Update conversation type and metadata
5. Write tests for conversation upgrade

**Deliverable**: Tagged agents appear in conversation participants list

---

### **Phase 3: Agent Response** (Week 2)

**Goal**: Tagged agents can respond to mentions

**Tasks**:
1. Notify agents via ADP invoke (or internal notification)
2. Allow agents to respond without orchestration
3. Update `ConversationGraphExecutor` for "tagged" agent role
4. Test agent responses in multi-agent conversations

**Deliverable**: Tagged agents can send messages

---

### **Phase 4: Frontend Metadata** (Week 2)

**Goal**: Frontend sends mention metadata with messages

**Tasks**:
1. Track mentions in `StreamlinedChatInput` state
2. Update `onSend` to pass mentions
3. Update API types to include mentions
4. Update `ChatWindow` to handle mentions

**Deliverable**: Frontend sends structured mention data

---

### **Phase 5: UI Enhancements** (Week 3)

**Goal**: Better UX for tagged conversations

**Tasks**:
1. Show participant list in chat header
2. Highlight @mentions in message display
3. Add "Tag Agent" button as alternative to typing @
4. Show which agents are active vs. observing

**Deliverable**: Polished @mention UX

---

## Database Schema Changes

### **Message Model** (Minor Addition)

```python
class Message(Base):
    # ... existing fields ...
    
    # NEW: Store mention metadata
    mentioned_agents = Column(JSON, default=[], nullable=True)
    # [{"agent_id": 5, "agent_slug": "judge", "position": (4, 10)}, ...]
```

**Migration**: 
```bash
docker exec api-1 alembic revision --autogenerate -m "add_mentioned_agents_to_messages"
```

### **No Other Schema Changes Needed** ✅

All other infrastructure exists:
- `Conversation.participants` ✅
- `ConversationParticipant` table ✅
- `Conversation.conversation_type` ✅

---

## Testing Strategy

### **Unit Tests**

1. **Mention Parsing**
   - Extract single mention
   - Extract multiple mentions
   - Handle invalid mentions (non-existent agents)
   - Handle duplicate mentions

2. **Conversation Upgrade**
   - Convert user-agent → mixed-group
   - Add participants correctly
   - Don't duplicate primary agent
   - Handle already multi-agent conversations

3. **Agent Notification**
   - Notify via ADP invoke
   - Handle offline agents
   - Handle notification failures

### **Integration Tests**

1. **End-to-End @Mention Flow**
   - User mentions agent in chat
   - Backend parses mention
   - Conversation upgrades
   - Agent receives notification
   - Agent responds

2. **Multi-Agent Scenarios**
   - Tag multiple agents at once
   - Tag agent in already multi-agent conversation
   - Tag same agent multiple times

### **Frontend Tests**

1. **Autocomplete**
   - Shows suggestions
   - Filters by typing
   - Inserts mention on select

2. **Mention Tracking**
   - Tracks mention positions
   - Sends mention metadata with message
   - Handles edited mentions

---

## Security Considerations

### **1. Agent Access Control** ⚠️

**Risk**: User tags restricted agent they shouldn't access

**Mitigation**:
```python
# Check agent visibility before allowing mention
def can_mention_agent(user: User, agent: Agent, ecosystem_id: int) -> bool:
    # 1. Agent must be in same ecosystem
    if agent.ecosystem_id != ecosystem_id:
        return False
    
    # 2. Agent must be enabled
    if not agent.enabled:
        return False
    
    # 3. Check privacy settings (future)
    if agent.visibility == "private" and agent.created_by != user.id:
        return False
    
    return True
```

### **2. Conversation Hijacking** ⚠️

**Risk**: User tags agents to spam or abuse

**Mitigation**:
- Rate limit mentions per conversation (e.g., max 5 agents)
- Rate limit mentions per user (e.g., 20/hour)
- Require conversation creator approval for 3+ agents (future)

### **3. Agent Response Abuse** ⚠️

**Risk**: Malicious user tricks agent into harmful response

**Mitigation**:
- Agents validate conversation context before responding
- Agents can "decline" mention (not respond)
- Log all mentions for audit

---

## Performance Considerations

### **1. ADP Cache** ✅ (Already Optimized)

- Pre-computed agent list for fast autocomplete
- Regenerated every 5 minutes via scheduled task
- Sub-10ms response time

### **2. Mention Parsing**

- Regex parsing is fast (< 1ms for typical message)
- Only parse on message creation (not reads)
- Cache agent lookups during parsing

### **3. Conversation Upgrade**

- Single database transaction
- Minimal overhead (< 50ms)
- Only happens once per conversation

---

## Open Questions

### **Q1: How should agents be notified?**

**Option A**: ADP Invoke (protocol-compliant, extensible)
- Pros: Clean API, portable, agents can customize response
- Cons: Extra API call, more complex

**Option B**: Internal notification (faster, simpler)
- Pros: No API call, simpler implementation
- Cons: Not portable, less flexible

**Recommendation**: Start with **Option B** for MVP, add **Option A** later for external agents

### **Q2: Can agents decline mentions?**

**Yes** (future enhancement):
```python
# Agent can return decline response
if agent_should_decline_mention(context):
    return {
        "declined": True,
        "reason": "I'm not equipped to help with this topic"
    }
```

### **Q3: How to handle mentions in edited messages?**

**MVP**: Don't support editing mentions (too complex)

**Future**: Re-parse mentions on edit, add/remove participants as needed

---

## Next Steps

1. **Implement Phase 1** (Backend parsing) - 2 days
2. **Implement Phase 2** (Conversation upgrade) - 2 days
3. **Implement Phase 3** (Agent response) - 3 days
4. **Test end-to-end** - 1 day
5. **Implement Phase 4** (Frontend metadata) - 2 days
6. **Polish UI** (Phase 5) - 2 days

**Total Estimate**: 2 weeks for functional @mention system

---

## Success Criteria

✅ User can type `@agent-name` and see autocomplete  
✅ User can select agent from suggestions  
✅ Backend extracts mentions from message  
✅ Conversation converts to multi-agent  
✅ Tagged agent appears in participants  
✅ Tagged agent can respond to conversation  
✅ Multiple agents can be tagged at once  
✅ Works across all ecosystems  

---

**Status**: Ready to implement. All infrastructure exists, just needs integration.

**Branch**: `feature/agent-discovery-protocol`  
**Last Updated**: 2025-11-09  
**Author**: AI Agent Analysis

