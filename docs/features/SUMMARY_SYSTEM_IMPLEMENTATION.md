# Summary System Implementation Plan

**Status**: Phase 1 - Foundation (In Progress)
**Created**: 2025-11-12
**Priority**: Critical - Transforms information usability across LaborForge

---

## 🎯 Vision

**Transform raw data structures into meaningful, scannable information** by automatically generating and displaying summaries for any entity in the system.

**Problem Solved**: Users see meaningless data (agent names, message counts) instead of context (what happened, why it matters, what actions are needed).

---

## 📐 Architecture

### **Core Concept: Polymorphic Summaries**

**One model rules them all**: `Summary` table with `subject_type` + `subject_id` can summarize:
- Conversations ("Debugging session: resolved timeout issue")
- Workflows ("Agent onboarding: 3 agents trained successfully")
- Tasks ("Weekly analysis: 95% quality score, no issues")
- Agents ("Performance review: strong tool usage, needs escalation improvement")
- Documents, ecosystems, users, debates, group chats, etc.

### **Data Flow**

```
Event Occurs → Workflow Triggered → Summarizer Agent Analyzes → 
create_summary Tool Called → Summary Record Created → UI Displays Summary
```

---

## 🗄️ Database Schema

### **Summary Model** (`modules/models.py` - Lines 3789-3964)

**Key Fields**:
- `subject_type` + `subject_id` → Polymorphic association
- `title` → Short, scannable (shows in tables)
- `summary` → Full text (200-800 words)
- `key_points` → JSON array of bullet points
- `sentiment` → positive, negative, neutral, mixed, escalation_needed
- `status` → ongoing, completed, failed, escalated, requires_action
- `category` → support, feature_request, bug_report, etc.
- `tags` → JSON array for filtering
- `extended_data` → Flexible JSON for entity-specific metadata
- `confidence` → 0.0-1.0 quality score
- `requires_review` → Flag for human review
- `version` → Track updates over time

**Indexes**:
- `(subject_type, subject_id)` → Fast lookup by entity
- `ecosystem_id` → Tenant isolation
- `updated_at` → Find stale summaries
- `status` → Filter by status

**Unique Constraint**: One summary per entity (subject_type, subject_id)

---

## 🛠️ Implementation Phases

### **Phase 1: Foundation** ✅ (Current)

**Tasks**:
1. ✅ Create Summary model
2. ⏳ Create database migration
3. ⏳ Create `create_summary` tool
4. ⏳ Create `update_summary` tool
5. ⏳ Create `get_summary` tool

**Files**:
- `modules/models.py` (Summary model)
- `alembic/versions/XXXX_add_summaries_table.py` (Migration)
- `modules/tools/summary_tools.py` (Tool implementations)

---

### **Phase 2: Agent Integration** (Next)

**Tasks**:
1. Register summary tools with Summarizer agent
2. Update Summarizer agent instructions with summary creation guidance
3. Create summary generation prompt templates
4. Test manual summary creation via chat

**Files**:
- `imports/ecosystems/admin/agents.yaml` (Update Summarizer)
- `modules/tools/summary_tools.py` (Complete tool suite)
- `modules/seed_complete_database.py` (Register tools)

---

### **Phase 3: Workflow Integration** (Critical)

**Automatic Summary Triggers**:

1. **Conversation Summaries**
   - **Trigger**: Conversation inactive for X minutes OR marked complete
   - **Workflow**: `conversation-summary-generator`
   - **Data Passed**: conversation_id, messages (last 50), participants, duration
   - **Agent Action**: Summarizer analyzes conversation, creates summary with title, summary, key_points, sentiment, status
   - **Output**: Summary attached to conversation

2. **Workflow Execution Summaries**
   - **Trigger**: Workflow completes (success or failure)
   - **Workflow Node**: `generate_summary` (final node)
   - **Data Passed**: workflow_id, execution_id, nodes_executed, duration, outcome
   - **Agent Action**: Summarizer creates execution summary
   - **Output**: Summary attached to workflow execution

3. **Task Completion Summaries**
   - **Trigger**: Task status → completed or failed
   - **Workflow**: `task-summary-generator`
   - **Data Passed**: task_id, task_type, outcome, logs
   - **Agent Action**: Summarizer creates task summary
   - **Output**: Summary attached to task

4. **Agent Performance Summaries**
   - **Trigger**: Scheduled (daily/weekly) OR Robopsychologist request
   - **Workflow**: `agent-performance-summary`
   - **Data Passed**: agent_id, recent_conversations, quality_scores, tool_usage
   - **Agent Action**: Summarizer/Robopsychologist analyzes performance
   - **Output**: Summary attached to agent

**Files**:
- `imports/system/workflows.yaml` (New summary workflows)
- `modules/workflows/nodes/summary.py` (Summary generation node)
- `modules/scheduler/__init__.py` (Trigger routing)

---

### **Phase 4: Frontend Display** (User-Facing)

**UI Components**:

1. **Summary Badge** (Inline indicator)
   ```tsx
   {item.summary && (
     <Chip icon={<SummarizeIcon />} label="Summary" size="small" />
   )}
   ```

2. **Summary Card** (Expanded view)
   ```tsx
   <SummaryCard summary={item.summary} />
   ```

3. **Table Integration** (Conversations table)
   - Replace "Primary system administrator..." with summary.title
   - Show summary badge
   - Tooltip shows key_points
   - Click opens full summary modal

4. **Summary Modal** (Full details)
   - Title, full summary, key points
   - Sentiment badge, status badge, tags
   - Extended data
   - "Helpful" / "Not Helpful" feedback buttons
   - Refresh button (regenerate summary)

**Files**:
- `frontend/src/components/summaries/SummaryBadge.tsx`
- `frontend/src/components/summaries/SummaryCard.tsx`
- `frontend/src/components/summaries/SummaryModal.tsx`
- `frontend/src/pages/ConversationsPage.tsx` (Integration)

---

### **Phase 5: API Endpoints** (Backend Access)

**Endpoints**:

```
GET    /api/summaries/{summary_id}
GET    /api/summaries/by-subject/{subject_type}/{subject_id}
POST   /api/summaries
PUT    /api/summaries/{summary_id}
DELETE /api/summaries/{summary_id}

POST   /api/summaries/{summary_id}/feedback
GET    /api/summaries/stale  # Find summaries needing refresh
POST   /api/summaries/{summary_id}/refresh  # Regenerate
```

**Files**:
- `modules/api/summaries.py` (New API router)
- `runtime/api.py` (Register router)

---

### **Phase 6: Advanced Features** (Future)

1. **Summary History & Versions**
   - Track how summaries evolve over time
   - Show diff between versions
   - Revert to previous version

2. **Summary Templates**
   - Different formats for different entity types
   - User-customizable templates
   - Multi-language support

3. **Summary Embeddings**
   - Generate embeddings for summaries
   - Semantic search across summaries
   - Find similar items by summary

4. **Summary Chaining**
   - Summaries can reference other summaries
   - Hierarchical summaries (daily → weekly → monthly)
   - Cross-entity summaries

5. **Quality Scoring & Learning**
   - Track which summaries are most helpful
   - ML model to improve summary generation
   - A/B test different summary formats

6. **Interactive Summaries**
   - Click key point → jump to relevant section
   - Inline actions ("Resolve this issue", "Follow up")
   - Collaborative editing

---

## 📊 Example Summaries

### **Conversation Summary**

```json
{
  "subject_type": "conversation",
  "subject_id": 123,
  "title": "Feature request: Real-time collaboration with WebSocket support",
  "summary": "User requested implementation of real-time collaboration features. Admin Agent proposed two approaches: polling-based (simpler) and WebSocket-based (better UX). After discussing trade-offs, user chose WebSocket approach. Agent provided implementation plan with 4 phases: infrastructure setup, frontend integration, backend handlers, and testing. User approved plan and requested timeline estimate.",
  "key_points": [
    "User needs real-time collaboration for multi-user editing",
    "WebSocket approach chosen over polling",
    "4-phase implementation plan created",
    "Estimated 2-3 weeks for completion"
  ],
  "sentiment": "positive",
  "status": "completed",
  "category": "feature_request",
  "tags": ["websocket", "real-time", "collaboration", "approved"],
  "extended_data": {
    "participants": ["User 1", "Admin Agent"],
    "message_count": 12,
    "duration_minutes": 23,
    "decisions_made": 2,
    "action_items": ["Create WebSocket infrastructure", "Design frontend hooks"]
  }
}
```

### **Workflow Summary**

```json
{
  "subject_type": "workflow",
  "subject_id": 45,
  "title": "Agent onboarding: Judge + Ethicist successfully onboarded",
  "summary": "Automated onboarding workflow for Judge and Ethicist agents completed successfully. Both agents received self-check-in prompts, generated self-assessments, and confirmed readiness. Orchestrator validated responses and marked onboarding complete. Total execution time: 2.3 seconds.",
  "key_points": [
    "2 agents onboarded (Judge, Ethicist)",
    "All self-check-ins passed",
    "No errors or escalations",
    "Average confidence score: 0.92"
  ],
  "sentiment": "positive",
  "status": "completed",
  "category": "onboarding",
  "tags": ["system_agents", "automated", "success"],
  "extended_data": {
    "workflow_name": "System Agent Onboarding",
    "execution_time_ms": 2300,
    "nodes_executed": 6,
    "outcome": "success"
  }
}
```

### **Agent Performance Summary**

```json
{
  "subject_type": "agent",
  "subject_id": 5,
  "title": "Weekly review: Strong performance, minor tool selection issues",
  "summary": "Judge Agent handled 23 conversations this week with 87% average quality score. Demonstrated strong analytical skills and fair evaluations. However, analysis revealed 3 instances of suboptimal tool selection (used web search when vector search was more appropriate). Recommended coaching on tool selection heuristics.",
  "key_points": [
    "23 conversations, 87% quality",
    "Excellent analytical reasoning",
    "3 tool selection errors identified",
    "Coaching scheduled with Robopsychologist"
  ],
  "sentiment": "positive",
  "status": "requires_action",
  "category": "performance_review",
  "tags": ["weekly_review", "coaching_needed", "tool_selection"],
  "extended_data": {
    "conversation_count": 23,
    "quality_score": 0.87,
    "tool_usage": {"vector_search": 15, "web_search": 8},
    "error_rate": 0.03,
    "coaching_session_scheduled": true
  }
}
```

---

## 🔧 Tool Design

### **`create_summary` Tool**

```python
@tool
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
) -> Dict[str, Any]:
    """
    Create or update a summary for any entity.
    
    Use this when you've analyzed content and want to persist a structured summary.
    Summaries make information scannable and actionable.
    
    Args:
        subject_type: What kind of entity ("conversation", "workflow", "task", "agent", etc.)
        subject_id: ID of the entity being summarized
        title: Short, scannable title (50-100 chars) - what happened in one line
        summary: Full summary (200-800 words) - detailed analysis
        key_points: 3-7 bullet points - most important takeaways
        sentiment: Overall tone (positive, negative, neutral, mixed, escalation_needed)
        status: Current state (ongoing, completed, failed, escalated, requires_action)
        category: Classification (support, feature_request, bug_report, etc.)
        tags: Keywords for filtering
        extended_data: Entity-specific metadata
        confidence: Quality confidence (0.0-1.0)
    
    Returns:
        Success/failure status and summary_id
    
    Example:
        create_summary(
            subject_type="conversation",
            subject_id=123,
            title="Debugging session: resolved database timeout",
            summary="User reported slow queries...",
            key_points=["Issue: connection pool exhaustion", "Fix: increased pool size", "Verified resolution"],
            sentiment="positive",
            status="completed",
            tags=["database", "performance", "resolved"]
        )
    """
```

---

## 🎨 UI Integration Example

**Before (Conversations Table - Current State)**:
```
Admin Agent
Primary system administrator and escalation handler for the...
agent_task | 2 messages | active | 1 minute ago
```

**After (With Summary)**:
```
Feature brainstorm: AI-powered code review system [Summary 📝]
Explored implementation approaches, chose GitHub Actions integration
agent_task | 8 messages | completed | 14 minutes ago
Positive • 3 key points • feature_request
```

---

## 📈 Success Metrics

**Phase 1-3 (Foundation)**:
- ✅ Summary model deployed
- ✅ Tools registered and functional
- ✅ 3 automatic workflows triggering summaries

**Phase 4 (UI)**:
- 80%+ of conversations have summaries
- Summary click-through rate > 60%
- User feedback: 70%+ "helpful" ratings

**Phase 5-6 (Advanced)**:
- Average summary generation time < 5 seconds
- Summary search adoption > 40%
- Zero summary-related errors in production

---

## 🚀 Next Steps

**Immediate (Today)**:
1. ✅ Summary model created
2. Create Alembic migration
3. Implement `create_summary` tool
4. Test tool manually via Summarizer agent chat

**This Week**:
1. Create conversation summary workflow
2. Test automatic summary generation
3. Build frontend SummaryCard component
4. Integrate into conversations table

**This Month**:
1. Expand to workflow and task summaries
2. Create summary API endpoints
3. Add summary search
4. Deploy to production

---

## 📝 Notes & Considerations

**Design Decisions**:
- **Polymorphic over foreign keys**: One table, unlimited scalability
- **Title is king**: Optimized for scanning, not reading
- **Agent-generated**: Leverages existing Summarizer agent capabilities
- **Workflow-integrated**: Automatic, not manual
- **Version tracked**: Can evolve summaries over time

**Challenges**:
- **Summary quality**: Depends on Summarizer agent performance
- **Stale summaries**: Need refresh strategy for ongoing items
- **Performance**: Generating summaries adds latency (mitigate with async workflows)
- **Cost**: LLM API calls for every summary (use efficient models)

**Opportunities**:
- **Analytics gold mine**: Summaries reveal patterns across conversations/workflows
- **Training data**: High-quality summaries can train smaller models
- **User experience**: Transforms unusable data dumps into actionable information
- **Export feature**: Generate reports from summaries

---

**This is a transformational feature that addresses a critical usability gap. The conversations table is just the beginning - summaries will eventually touch every entity in LaborForge.**

