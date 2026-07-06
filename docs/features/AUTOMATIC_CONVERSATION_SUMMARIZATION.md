# Automatic Conversation Summarization

**How LaborForge automatically creates summaries for every conversation**

**Status**: ✅ Fully Implemented (as of v1.0.0)
**Trigger**: Automatic after first agent reply
**Level**: Conversation-level (not message-level)

---

## 🎯 **Summary: How It Works**

```
User sends message
  ↓
Agent replies (first time)
  ↓
[AUTOMATIC TRIGGER]
  ↓
Summarizer agent analyzes conversation
  ↓
Summarizer calls create_summary() tool
  ↓
Summary saved to database
  ↓
UI automatically displays summary title
```

**Total time**: < 5 seconds from agent reply to summary creation

---

## 📊 **Conversation-Level vs Message-Level**

### **✅ CONVERSATION-LEVEL** (What We Do)

**Summary represents the ENTIRE conversation**:
- `subject_type`: `"conversation"`
- `subject_id`: `<conversation_id>`
- Created after first exchange (user + agent)
- Can be updated as conversation progresses
- One summary per conversation

**Benefits**:
- ✅ More meaningful context
- ✅ Reduces noise
- ✅ Better UI display
- ✅ Cleaner data model
- ✅ Allows version tracking

### **❌ Message-Level** (What We Don't Do)

Creating a summary for every individual message would:
- ❌ Generate too much noise
- ❌ Cluttered UI
- ❌ Expensive (LLM call per message)
- ❌ Less meaningful
- ❌ Harder to track conversation arc

---

## 🔄 **Automatic Workflow - Step by Step**

### **1. Trigger Point** (Line 1170-1173, `graph_executor.py`)

```python
# After saving messages
if conversation.message_count == 2:  # User message + first agent reply
    logger.info(f"First reply detected, triggering analysis")
    await self._trigger_conversation_analysis_workflow(conversation)
```

**When**:
- After conversation has exactly 2 messages
- User message (1) + Agent reply (1) = 2

**Why first reply?**
- Early signal of conversation direction
- Catches issues quickly
- Can update later if conversation continues

---

### **2. Task Creation** (Lines 1223-1287, `graph_executor.py`)

**System creates a task for Summarizer agent:**

```python
analysis_task = Task(
    task_id=f"analysis_{conversation.id}_{uuid.uuid4().hex[:8]}",
    target_agent_id=summarizer.id,
    function_name="conversation_analysis",
    description="""
    **Your Task**:
    1. Analyze quality and sentiment
    2. Identify flags (escalation, performance issues)
    3. CREATE PERSISTENT SUMMARY (REQUIRED):
       - Use create_summary() tool
       - subject_type="conversation"
       - subject_id={conversation.id}
       - Generate scannable title (50-100 chars)
       - Write 200-500 word summary
       - Extract 3-5 key points
       - Set sentiment, status, category
    4. Store analysis metadata
    5. Trigger follow-up tasks if needed
    """
)
```

**Included in task**:
- ✅ Conversation ID
- ✅ First 500 chars of user message
- ✅ First 500 chars of agent response
- ✅ Explicit `create_summary()` instruction
- ✅ All required parameters

---

### **3. Task Execution** (Scheduler routes to agent executor)

**Routing** (`modules/scheduler/__init__.py` line 729):

```python
elif task.function_name == "conversation_analysis":
    # Route to agent task executor (has monitoring events)
    result = await self._execute_agent_task(task, db)
```

**Execution**:
1. ✅ Scheduler picks up task immediately
2. ✅ Routes to `_execute_agent_task()`
3. ✅ Creates dedicated conversation for analysis
4. ✅ Passes task description to Summarizer agent
5. ✅ Summarizer's LangGraph workflow executes
6. ✅ Agent has access to all tools (including `create_summary`)

---

### **4. Summarizer Agent Analysis**

**Summarizer agent** (configured with `create_summary` tool):
1. ✅ Reads task description
2. ✅ Analyzes user message and agent response
3. ✅ Identifies sentiment, quality, flags
4. ✅ **Calls `create_summary()` tool** with:
   - `subject_type="conversation"`
   - `subject_id=<conversation_id>`
   - `title` - scannable description
   - `summary` - full analysis
   - `key_points` - 3-5 takeaways
   - `sentiment` - positive/negative/neutral/mixed
   - `status` - ongoing/completed/requires_action
   - `category` - support/feature_request/bug_report/etc.
   - `tags` - keywords
   - `extended_data` - quality score, flags

---

### **5. Summary Creation** (`modules/tools/summary_tools.py`)

**Tool execution**:

```python
def create_summary(
    subject_type: str,
    subject_id: int,
    title: str,
    summary: str,
    key_points: List[str],
    sentiment: str = "neutral",
    status: str = "ongoing",
    category: Optional[str] = None,
    tags: Optional[List[str]] = None,
    extended_data: Optional[Dict[str, Any]] = None,
    confidence: float = 0.8,
    **kwargs
) -> str:
    # 1. Validate inputs
    # 2. Check if summary exists (update vs create)
    # 3. Create or update Summary record
    # 4. Save to database
    # 5. Return success JSON
```

**Database record created**:
- ✅ Polymorphic link to conversation
- ✅ All metadata stored
- ✅ Version = 1 (can increment on updates)
- ✅ View count = 0
- ✅ Timestamps recorded

---

### **6. UI Display** (`frontend/src/pages/ConversationsPage.tsx`)

**Automatic display**:

```typescript
// On page load
loadConversations() → loadSummaries(conversations)

// For each conversation
{summaries[conversation.id] ? (
  // Show summary
  <Typography variant="h6">{summary.title}</Typography>
  <Typography variant="caption">{summary.key_points[0]}</Typography>
  <SummaryBadge onClick={() => openModal()} />
) : (
  // Fallback to agent name
  <Typography>{conversation.agent_name}</Typography>
)}
```

**User sees**:
1. ✅ Summary title (bold, prominent)
2. ✅ First key point (preview)
3. ✅ "Summary" badge (clickable)
4. ✅ Click → Full modal with all details

---

## ⏱️ **Timing & Performance**

### **When Does Summarization Happen?**

```
T+0s:  User sends message
T+2s:  Agent responds (first reply)
T+2.1s: Trigger fires (message_count == 2)
T+2.2s: Analysis task created
T+2.3s: Scheduler picks up task
T+3s:  Summarizer agent starts analysis
T+5s:  create_summary() called
T+6s:  Summary saved to database
T+7s:  (User refreshes page)
T+7.5s: Summary displays in UI
```

**Total latency**: ~5 seconds from agent reply to summary creation

**Impact on conversation**: ✅ Zero (happens asynchronously, doesn't block agent response)

---

## 🔄 **Summary Updates (Future Enhancement)**

Currently: Summary created after first reply only

**Future**: Update summary when:
1. Conversation reaches certain message thresholds (5, 10, 20 messages)
2. Conversation marked as "completed"
3. User requests refresh
4. Summary marked as "stale" (7+ days old for ongoing conversations)

**How updates work**:
- Same `create_summary()` call
- Detects existing summary
- Increments `version` number
- Updates all fields
- Preserves view count and feedback

---

## 📊 **Example: Automatic Summary Creation**

### **Conversation**:
```
User: "I need help implementing real-time collaboration with WebSockets"

Agent: "I can help you with that! There are two main approaches:
        1) Polling-based (simpler)
        2) WebSocket-based (better UX)
        
        For WebSockets, you'll want to..."
```

### **Automatic Analysis Triggered**:
```
[ANALYSIS_TRIGGER] First reply detected for conversation 123
[ANALYSIS_TRIGGER] Created analysis task for Summarizer agent
```

### **Summarizer Agent Executes**:
```
Analyzing conversation...
Quality: High (85%)
Sentiment: Positive (user is engaged)
Flags: positive_interaction = true

Calling create_summary():
- title: "Feature request: Real-time collaboration with WebSocket support"
- summary: "User requested implementation of real-time collaboration..."
- key_points: ["User needs multi-user editing", "Two approaches discussed", ...]
- sentiment: "positive"
- status: "ongoing"
- category: "feature_request"
- tags: ["websocket", "real-time", "collaboration"]
```

### **Summary Created**:
```sql
INSERT INTO summaries (
  subject_type='conversation',
  subject_id=123,
  title='Feature request: Real-time collaboration with WebSocket support',
  ...
)
```

### **UI Updates** (on next page load):
```
Feature request: Real-time collaboration with WebSocket support
User needs multi-user editing
[Summary] 📝
```

---

## 🎯 **Benefits of Automatic Summarization**

### **For Users**:
- ✅ **Instant context** - See what conversations are about at a glance
- ✅ **No manual work** - Summaries appear automatically
- ✅ **Scannable UI** - Don't need to open conversations to understand them
- ✅ **Better search** (future) - Search by summary content

### **For Agents**:
- ✅ **Quality monitoring** - Every conversation analyzed
- ✅ **Early escalation** - Issues caught quickly
- ✅ **Learning** - Positive interactions captured
- ✅ **Coaching triggers** - Performance issues identified

### **For System**:
- ✅ **Analytics gold mine** - Understand conversation patterns
- ✅ **Training data** - High-quality summaries for ML models
- ✅ **Audit trail** - Every conversation has context record
- ✅ **User experience** - Transform UI from "data dump" to "information"

---

## 🔧 **Configuration**

### **Enable/Disable Automatic Summarization**:

```python
# Disable: Set Summarizer agent to disabled
summarizer.enabled = False

# Enable: Set Summarizer agent to enabled (default)
summarizer.enabled = True
```

### **Adjust Trigger Point**:

Currently triggers after `message_count == 2`. To change:

```python
# File: modules/conversations/graph_executor.py, line 1171
# Change from:
if conversation.message_count == 2:

# To (example: after 3rd message):
if conversation.message_count == 3:
```

### **Customize Summary Content**:

Edit Summarizer agent instructions in:
- `imports/ecosystems/admin/agents.yaml` lines 415-505
- Or via UI: Settings → Agents → Summarizer

---

## 📈 **Monitoring**

### **Check Summary Creation Rate**:

```bash
# How many summaries created today?
curl -H "X-Ecosystem-ID: 1" http://localhost:8000/api/summaries/stats
```

### **Find Failed Summarizations**:

```sql
-- Conversations without summaries
SELECT c.id, c.title, c.created_at
FROM conversations c
LEFT JOIN summaries s ON s.subject_type = 'conversation' AND s.subject_id = c.id
WHERE s.id IS NULL
AND c.message_count >= 2;
```

### **View Analysis Task Logs**:

```bash
# Check scheduler logs for conversation_analysis tasks
docker logs laborforge-dev-api-1 | grep "conversation_analysis"
```

---

## 🎉 **Bottom Line**

**Automatic conversation summarization is FULLY IMPLEMENTED**:

✅ **Triggers**: After first agent reply (automatic)
✅ **Level**: Conversation-level (one summary per conversation)
✅ **Agent**: Summarizer agent with create_summary tool
✅ **Database**: Summary table with polymorphic associations
✅ **API**: Full REST endpoints for management
✅ **UI**: Automatic display in ConversationsPage
✅ **Performance**: < 5 seconds from trigger to creation

**No manual intervention needed** - summaries appear automatically for every conversation! 🚀

