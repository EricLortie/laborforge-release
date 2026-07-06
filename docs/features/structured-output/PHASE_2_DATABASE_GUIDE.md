# Phase 2: Database Layer - Implementation Guide

## Overview

Phase 2 adds **database persistence** for structured output. Agent responses with artifacts are now stored in PostgreSQL and can be retrieved for display in the UI.

**Status**: ✅ **COMPLETE** (v0.10.1)

---

## What Was Built

### 1. Message Model Updates (`modules/models.py`)

Added 5 new fields to the `Message` model:

```python
# Structured output fields (Phase 2 - v0.10.0)
response_type = Column(String, nullable=True)  # "AgentResponse", "plain_text", etc.
artifacts = Column(JSON, nullable=True)  # List of structured data artifacts
display_hints = Column(JSON, nullable=True)  # Frontend rendering preferences
suggested_actions = Column(JSON, nullable=True)  # User action suggestions
needs_followup = Column(Boolean, default=False, nullable=True)  # Followup flag
```

### 2. Database Migration (`alembic/versions/6a9c2df889c7_add_structured_output_fields.py`)

Alembic migration that:
- Adds 5 new columns to `messages` table
- Creates index on `response_type` for filtering
- Adds PostgreSQL comments for documentation
- Provides `upgrade()` and `downgrade()` functions
- Preserves existing data

### 3. Message Converter (`modules/conversations/message_converter.py`)

Service that converts LangGraph AIMessage to database format:

```python
from modules.conversations.message_converter import convert_ai_message_to_db

# Convert structured response to DB format
message_data = convert_ai_message_to_db(
    ai_message=final_ai_message,  # From LangGraph
    conversation_id=1,
    agent=agent
)

# Create and save Message
message = Message(**message_data)
db.add(message)
db.commit()
```

**Features:**
- Handles structured output (AgentResponse)
- Handles plain text (backward compatible)
- Extracts tool calls, metadata, tokens
- Singleton pattern for convenience

### 4. Graph Executor Integration (`modules/conversations/graph_executor.py`)

Updated to capture and convert AIMessage:

```python
# Capture final AIMessage during streaming
final_ai_message = None
async for chunk in graph.astream(...):
    messages = chunk.get("messages", [])
    if messages:
        last_message = messages[-1]
        if last_message.type == "ai":
            final_ai_message = last_message

# Use converter when saving
await self._save_conversation_messages(
    conversation, 
    user_message, 
    response_chunks, 
    user,
    final_ai_message  # ← New parameter
)
```

---

## How To Use

### Step 1: Run Migration

```bash
# Apply database migration
docker exec laborforge-dev-api-1 alembic upgrade head
```

Expected output:
```
INFO  [alembic.runtime.migration] Running upgrade 5d8b1eb778b6 -> 6a9c2df889c7, add structured output fields to messages
```

### Step 2: Verify Schema

```sql
-- Check new columns exist
\d messages

-- Verify index created
\di ix_messages_response_type

-- Check column comments
SELECT 
    column_name, 
    col_description('messages'::regclass, ordinal_position)
FROM information_schema.columns
WHERE table_name = 'messages' 
AND column_name IN ('response_type', 'artifacts', 'display_hints');
```

### Step 3: Enable Structured Output for Agent

```sql
-- Enable for Admin Agent (from Phase 1)
UPDATE agents 
SET settings = jsonb_set(
    COALESCE(settings, '{}'::jsonb),
    '{use_structured_output}',
    'true'::jsonb
)
WHERE name = 'Admin Agent';
```

### Step 4: Test

1. Start Docker: `docker-compose -f docker-compose.dev.yml up`
2. Go to `/chat`
3. Send: "Show me all available tools"
4. Check database:

```sql
SELECT 
    id,
    content,
    response_type,
    artifacts::text,
    tools_used
FROM messages
ORDER BY created_at DESC
LIMIT 1;
```

Expected result:
```
id   | 456
content | "I found **5 tools** across 2 categories:"
response_type | "AgentResponse"
artifacts | [{"artifact_id": "tools-table-1", "display_type": "table", ...}]
tools_used | []
```

---

## Architecture

### Data Flow

```
Agent (with use_structured_output=True)
    ↓
LangGraph generates AgentResponse (Pydantic)
    ↓
Stream to frontend (chunks)
    ↓
Capture final AIMessage
    ↓
MessageConverter.convert_ai_message_to_db()
    ↓
Extract: message, artifacts, tools_used, confidence, etc.
    ↓
Message(**converted_data)
    ↓
Database: messages table with structured fields
    ↓
API returns Message (Phase 3)
    ↓
Frontend renders artifacts (Phase 3)
```

### Database Schema

```sql
-- messages table (new fields only)
CREATE TABLE messages (
    -- ... existing fields ...
    
    -- Structured output fields (v0.10.1)
    response_type VARCHAR,  -- Type of response
    artifacts JSON,  -- Array of artifact objects
    display_hints JSON,  -- Rendering metadata
    suggested_actions JSON,  -- User action suggestions
    needs_followup BOOLEAN DEFAULT FALSE  -- Followup flag
);

CREATE INDEX ix_messages_response_type ON messages (response_type);
```

### Artifact JSON Structure

```json
{
  "artifacts": [
    {
      "artifact_id": "tools-table-1",
      "display_type": "table",
      "title": "Available Tools",
      "description": "All tools currently accessible",
      "data": {
        "headers": ["Tool", "Category", "Description"],
        "rows": [
          ["get_weather", "External API", "Fetch weather data"],
          ["search_docs", "Search", "Search knowledge base"]
        ],
        "sortable": true,
        "filterable": true
      },
      "metadata": null,
      "priority": 0
    }
  ]
}
```

---

## Querying Structured Messages

### Find All Structured Responses

```sql
SELECT 
    id,
    conversation_id,
    content,
    response_type,
    jsonb_array_length(artifacts::jsonb) AS artifact_count,
    created_at
FROM messages
WHERE response_type = 'AgentResponse'
ORDER BY created_at DESC
LIMIT 10;
```

### Find Messages with Specific Artifact Types

```sql
SELECT 
    m.id,
    m.content,
    artifact->>'display_type' AS artifact_type,
    artifact->>'title' AS artifact_title
FROM messages m,
     jsonb_array_elements(m.artifacts::jsonb) AS artifact
WHERE artifact->>'display_type' = 'table'
ORDER BY m.created_at DESC;
```

### Agent Response Statistics

```sql
SELECT 
    response_type,
    COUNT(*) AS count,
    AVG(jsonb_array_length(COALESCE(artifacts::jsonb, '[]'::jsonb))) AS avg_artifacts
FROM messages
WHERE sender = 'agent'
GROUP BY response_type;
```

---

## Backward Compatibility

**✅ Zero Breaking Changes**

- All new fields are `nullable=True`
- Existing messages work unchanged
- Plain text agents unaffected
- Migration is reversible

**Plain Text Agents:**
```python
# Plain text agent response
Message(
    content="Hello, how can I help?",
    response_type="plain_text",  # or None
    artifacts=None,
    ...
)
```

**Structured Output Agents:**
```python
# Structured output agent response
Message(
    content="I found 5 tools:",
    response_type="AgentResponse",
    artifacts=[{...}, {...}],
    tools_used=[],
    confidence=1.0,
    ...
)
```

---

## Troubleshooting

### Issue: Migration fails with "column already exists"

**Symptoms:**
```
sqlalchemy.exc.ProgrammingError: (psycopg2.errors.DuplicateColumn) 
column "response_type" of relation "messages" already exists
```

**Fix:**
```bash
# Check current revision
docker exec laborforge-dev-api-1 alembic current

# If shows 6a9c2df889c7, migration already applied
# Stamp as current without running
docker exec laborforge-dev-api-1 alembic stamp head
```

### Issue: Artifacts not being saved

**Check:**
1. Is agent's `use_structured_output=True`?
2. Is migration applied?
3. Check logs for "Using MessageConverter"

**Debug:**
```sql
SELECT 
    id,
    content,
    response_type,
    artifacts
FROM messages
WHERE sender = 'agent'
ORDER BY created_at DESC
LIMIT 1;
```

### Issue: JSON field is string instead of object

**Symptoms:**
Frontend receives `artifacts` as string, not array.

**Fix:**
Ensure API serialization handles JSON fields correctly:
```python
# In API endpoint
message_dict = {
    "id": message.id,
    "content": message.content,
    "artifacts": message.artifacts,  # Already JSON, don't stringify
    ...
}
```

---

## Next Steps

### Phase 3: Frontend Components

**Goals:**
- Create React components for each artifact type
- Update `MessageRenderer` to display artifacts
- Add agent settings UI toggle

**Components to Build:**
- `TableArtifact.tsx` - Interactive data tables
- `ChartArtifact.tsx` - Data visualizations
- `CodeArtifact.tsx` - Syntax-highlighted code
- `CardListArtifact.tsx` - Card grids
- `ToolOutputArtifact.tsx` - Tool execution results
- `SystemStatusArtifact.tsx` - Health dashboards

**Preview:**
```tsx
// MessageRenderer.tsx
{message.artifacts && (
  <ArtifactRenderer artifacts={message.artifacts} />
)}
```

---

## Related Documentation

- **Phase 1 Guide**: `docs/features/structured-output/PHASE_1_IMPLEMENTATION_GUIDE.md`
- **Roadmap**: `docs/implementation/STRUCTURED_OUTPUT_ROADMAP.md`
- **Changelog**: `docs/project-management/version-control/CHANGELOG.md` (v0.10.1)
- **Message Converter**: `modules/conversations/message_converter.py`
- **Migration**: `alembic/versions/6a9c2df889c7_add_structured_output_fields.py`

---

**Phase 2 Status**: ✅ **COMPLETE**  
**Version**: 0.10.1  
**Migration Command**: `docker exec laborforge-dev-api-1 alembic upgrade head`


