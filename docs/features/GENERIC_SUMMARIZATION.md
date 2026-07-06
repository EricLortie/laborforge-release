# Generic Summarization System

**Created**: 2025-12-07  
**Status**: Implemented

---

## Overview

The Generic Summarization System allows any content type to be summarized by the Summarizer agent using a unified pattern. Instead of having specific summarization logic for each content type, models implement a simple `to_summary_text()` method that serializes their content to a text blob.

---

## Architecture

### Core Components

1. **Model Methods** (`modules/models.py`)
   - Each summarizable model implements `to_summary_text()` → returns text blob
   - Each summarizable model implements `get_subject_type()` → returns type string

2. **Generic API Endpoint** (`modules/api/summaries_trigger.py`)
   - `POST /api/summaries/trigger/generic/{subject_type}/{subject_id}`
   - `GET /api/summaries/trigger/supported-types`

3. **Tool Schema** (`modules/tools/schemas.py`)
   - `subject_type` enum includes all supported types

4. **Frontend Components** (`frontend/src/components/summaries/`)
   - `SummarizationButton` - Generic trigger button for any content type
   - `SummaryCard` - Display existing summary
   - `SummaryBadge` - Small indicator

---

## Supported Content Types

| Type | Model | Description |
|------|-------|-------------|
| `conversation` | `Conversation` | Chat conversations with messages |
| `content` / `document` | `Content` | Uploaded documents/files |
| `task` | `Task` | Scheduled/completed tasks |
| `agent` | `Agent` | Agent profiles and capabilities |
| `ecosystem` | `Ecosystem` | Ecosystem details and settings |
| `social_post` | `SocialPost` | Social feed posts |
| `social_activity` | `SocialActivity` | Collaborative activities |
| `workflow_execution` | `WorkflowExecution` | Workflow run results |

---

## Adding New Summarizable Content

### Step 1: Add `to_summary_text()` to Model

```python
# In modules/models.py

class YourModel(Base):
    # ... existing columns ...
    
    def to_summary_text(self) -> str:
        """Serialize for summarization."""
        return f"""
Type: {self.type}
Title: {self.title}
Status: {self.status}
Created: {self.created_at}

Content:
{self.content}
"""

    @classmethod
    def get_subject_type(cls) -> str:
        return "your_model"
```

### Step 2: Register in API

```python
# In modules/api/summaries_trigger.py

SUMMARIZABLE_MODELS = {
    # ... existing entries ...
    "your_model": ("YourModel", "your_models"),
}
```

### Step 3: Update Tool Schema

```python
# In modules/tools/schemas.py, add to subject_type enum

"enum": [
    # ... existing types ...
    "your_model"
]
```

### Step 4: Add UI Button (Optional)

```tsx
import { SummarizationButton } from '../components/summaries';

<SummarizationButton 
  subjectType="your_model" 
  subjectId={item.id} 
/>
```

---

## API Reference

### Trigger Generic Summarization

```http
POST /api/summaries/trigger/generic/{subject_type}/{subject_id}
X-Ecosystem-ID: {ecosystem_id}
Content-Type: application/json

{
  "force_refresh": false
}
```

**Response:**
```json
{
  "success": true,
  "message": "Summarization task queued for social_post #123",
  "task_id": "summarize_social_post_123_abc12345",
  "summary_id": null
}
```

### List Supported Types

```http
GET /api/summaries/trigger/supported-types
```

**Response:**
```json
{
  "supported_types": [
    "conversation", "content", "document", "task", 
    "agent", "ecosystem", "social_post", 
    "social_activity", "workflow_execution"
  ],
  "details": {
    "conversation": {"model": "Conversation", "table": "conversations"},
    "social_post": {"model": "SocialPost", "table": "social_posts"}
  }
}
```

---

## Frontend Usage

### Basic Button

```tsx
import { SummarizationButton } from '../components/summaries';

// In any detail view
<SummarizationButton 
  subjectType="social_post" 
  subjectId={post.id} 
/>
```

### With Existing Summary Check

```tsx
<SummarizationButton 
  subjectType="task" 
  subjectId={task.id}
  summaryExists={!!task.summary}
  showWhenSummaryExists={true}  // Show regenerate option
  forceRefresh={true}
  label="Regenerate Analysis"
/>
```

### Display Summary

```tsx
import { SummaryCard, SummaryBadge } from '../components/summaries';

// Full card
{summary && <SummaryCard summary={summary} />}

// Small badge indicator
{hasSummary && <SummaryBadge onClick={handleViewSummary} />}
```

---

## How It Works

1. **User clicks "Generate Summary"** button
2. **API receives request** with subject_type and subject_id
3. **Model is loaded** from database
4. **`to_summary_text()`** serializes content to text blob
5. **Task created** for Summarizer agent
6. **Celery queues task** for async processing
7. **Summarizer agent** receives generic prompt with content blob
8. **Agent uses `create_summary` tool** to persist analysis
9. **Summary appears** on /summaries page and in detail views

---

## Generic Prompt Template

The Summarizer agent receives this prompt for any content type:

```
**TASK: Summarize {subject_type} #{subject_id}**

You have been asked to analyze and summarize the following content.

**Instructions**:
1. Review the content below carefully
2. Create a comprehensive summary using the `create_summary` tool with these fields:
   - subject_type: "{subject_type}"
   - subject_id: {subject_id}
   - title: A concise, scannable title (10-100 chars)
   - summary: A comprehensive summary (50+ words)
   - key_points: List of 3-7 important takeaways
   - tags: A list of 3-10 relevant keywords
   - sentiment: Overall tone
   - status: Current state
   - category: Classification if applicable
   - confidence: Your confidence (0.0-1.0)

---

**CONTENT ({subject_type} #{subject_id})**

{content}

---

**Create the summary using the create_summary() tool now.**
```

---

## Testing

Run the test script to verify generic summarization:

```bash
docker exec laborforge-dev-api-1 python scripts/test_generic_summarization.py
```

---

## Files

### Backend
- `modules/models.py` - Model `to_summary_text()` methods
- `modules/api/summaries_trigger.py` - Generic trigger endpoint
- `modules/tools/schemas.py` - Subject type enum
- `modules/mixins/summarizable.py` - Mixin base class (optional use)

### Frontend
- `frontend/src/components/summaries/SummarizationButton.tsx` - Generic button
- `frontend/src/components/summaries/SummaryCard.tsx` - Summary display
- `frontend/src/components/summaries/SummaryBadge.tsx` - Small indicator
- `frontend/src/components/summaries/index.ts` - Exports
