# RLHF Feedback System

## Overview

The RLHF (Reinforcement Learning from Human Feedback) Feedback System extends LaborForge's existing polymorphic reaction system to collect structured feedback on AI message responses. This enables fine-tuning and quality improvement of agent responses through user and agent feedback.

## Architecture

### Hybrid Approach

The system uses a hybrid architecture that:
1. Extends the existing reaction system (reuses `Reaction` model)
2. Adds RLHF-specific metadata (`feedback_metadata` JSON column)
3. Registers "message" as a reactable subject type
4. Provides dedicated `/api/rlhf` endpoints for RLHF-specific workflows

### Key Components

| Component | Location | Purpose |
|-----------|----------|---------|
| Database Schema | `modules/models.py` | `feedback_metadata` on Reaction, `reaction_counts` on Message |
| Migration | `alembic/versions/a1de091a786e_*` | Schema changes |
| Reaction Types | `imports/.../reaction_types.yaml` | RLHF types and categories |
| Service Layer | `modules/services/rlhf_feedback_service.py` | Business logic |
| API Endpoints | `modules/api/rlhf_feedback.py` | REST API |
| Frontend Types | `frontend/src/types/rlhf.ts` | TypeScript definitions |
| Frontend API | `frontend/src/api/rlhf.ts` | API client |
| UI Component | `frontend/src/components/chat/MessageFeedback.tsx` | Thumbs up/down UI |
| Export | `modules/export/ecosystem_export.py` | Training data export |

## Reaction Types

### RLHF Quality Signals

| Slug | Icon | Label | Category | Weight |
|------|------|-------|----------|--------|
| `helpful` | :thumbsup: | Helpful | rlhf_quality | 2.0 |
| `not_helpful` | :thumbsdown: | Not Helpful | rlhf_quality | 2.0 |
| `accurate` | :white_check_mark: | Accurate | rlhf_accuracy | 1.8 |
| `inaccurate` | :x: | Inaccurate | rlhf_accuracy | 2.5 |

### Issue Categories

For negative feedback, users can specify issue categories:

| Slug | Label | Severity |
|------|-------|----------|
| `hallucination` | Made up facts | high |
| `off_topic` | Off topic | medium |
| `harmful` | Harmful content | critical |
| `verbose` | Too verbose | low |
| `incomplete` | Incomplete | medium |
| `wrong_format` | Wrong format | low |
| `outdated` | Outdated info | medium |
| `confused_context` | Context confusion | medium |

## API Reference

### Get RLHF Types

```http
GET /api/rlhf/types
```

Returns available reaction types and issue categories.

**Response:**
```json
{
  "reaction_types": [
    {"slug": "helpful", "icon": "👍", "label": "Helpful", ...},
    {"slug": "not_helpful", "icon": "👎", "label": "Not Helpful", ...}
  ],
  "issue_categories": [
    {"slug": "hallucination", "label": "Made up facts", "severity": "high"},
    ...
  ]
}
```

### Add Feedback

```http
POST /api/rlhf
Content-Type: application/json

{
  "message_id": 123,
  "reaction_type": "helpful",
  "issue_categories": [],
  "feedback_text": "Optional text feedback"
}
```

**Response:**
```json
{
  "success": true,
  "reaction_id": 456,
  "message": "Feedback added"
}
```

### Remove Feedback

```http
DELETE /api/rlhf/message/{message_id}
```

Removes user's RLHF feedback on a specific message.

### Get Message Feedback

```http
GET /api/rlhf/message/{message_id}
```

Returns all RLHF feedback for a specific message.

**Response:**
```json
{
  "message_id": 123,
  "feedback": [
    {
      "reaction_id": 456,
      "reaction_type": "helpful",
      "is_positive": true,
      "user_id": 1,
      "agent_id": null,
      "feedback_metadata": {...},
      "created_at": "2024-01-15T10:30:00Z"
    }
  ],
  "summary": {
    "total_reactions": 5,
    "positive_count": 4,
    "negative_count": 1,
    "positive_ratio": 0.8
  }
}
```

### Get User's Feedback on Message

```http
GET /api/rlhf/message/{message_id}/mine
```

Returns the current user's feedback on a specific message (if any).

### Get Analytics

```http
GET /api/rlhf/analytics?agent_id=123&days=30
```

Aggregate analytics for feedback patterns.

**Parameters:**
- `agent_id` (optional): Filter by agent
- `ecosystem_id` (optional): Filter by ecosystem
- `days` (optional): Time window (default 30)

**Response:**
```json
{
  "total_feedback": 1523,
  "positive_count": 1234,
  "negative_count": 289,
  "positive_ratio": 0.81,
  "by_reaction_type": {
    "helpful": 800,
    "accurate": 434,
    "not_helpful": 189,
    "inaccurate": 100
  },
  "issue_categories": {
    "hallucination": 45,
    "verbose": 32,
    "incomplete": 28
  },
  "by_agent": {...},
  "by_model": {...}
}
```

### Export for Training

```http
POST /api/rlhf/export
Content-Type: application/json

{
  "agent_id": 123,
  "start_date": "2024-01-01",
  "end_date": "2024-01-31",
  "min_feedback_count": 3,
  "include_metadata": true
}
```

**Note:** Requires superuser access.

**Response:**
```json
{
  "export_id": "export_20240115_abc123",
  "total_examples": 523,
  "format": "jsonl",
  "download_url": "/api/rlhf/export/export_20240115_abc123/download"
}
```

## Database Schema

### Reaction Model Additions

```python
# modules/models.py
class Reaction(Base):
    # ... existing fields ...
    feedback_metadata = Column(JSON, nullable=True)
    # Structure: {
    #   "feedback_version": "1.0",
    #   "issue_categories": ["hallucination", "off_topic"],
    #   "feedback_text": "...",
    #   "conversation_turn": 3,
    #   "model_used": "gpt-4o",
    #   "provider_used": "openai"
    # }
```

### Message Model Additions

```python
# modules/models.py
class Message(Base):
    # ... existing fields ...
    reaction_counts = Column(JSON, default={}, server_default='{}')

    def get_ecosystem_id(self) -> Optional[int]:
        return self.conversation.ecosystem_id if self.conversation else None

    @classmethod
    def get_subject_type(cls) -> str:
        return "message"
```

## Frontend Integration

### MessageFeedback Component

Two variants available for different UI themes:

**Standard Chat UI:**
```tsx
import { MessageFeedback } from '@/components/chat/MessageFeedback';

<MessageFeedback
  messageId={message.id}
  isAssistant={message.role === 'assistant'}
  initialFeedback={message.userFeedback}
  onFeedbackChange={(feedback) => console.log('Feedback:', feedback)}
/>
```

**Game-Themed UI:**
```tsx
import { GameMessageFeedback } from '@/components/game-chat/GameMessageFeedback';

<GameMessageFeedback
  messageId={message.id}
  isAssistant={message.role === 'assistant'}
  initialFeedback={message.userFeedback}
  onFeedbackChange={(feedback) => console.log('Feedback:', feedback)}
/>
```

**Features:**
- Thumbs up/down buttons on assistant messages
- Popover for issue categorization on negative feedback
- Optional freeform text input
- Real-time state sync with React Query
- Game-themed variant uses CSS variables from game theme

### Using the API Client

```typescript
import { rlhfApi } from '@/api/rlhf';

// Get types and categories
const { data: types } = await rlhfApi.getTypes();

// Add feedback
await rlhfApi.addFeedback({
  messageId: 123,
  reactionType: 'helpful',
});

// Add negative feedback with issues
await rlhfApi.addFeedback({
  messageId: 123,
  reactionType: 'not_helpful',
  issueCategories: ['hallucination', 'verbose'],
  feedbackText: 'The response contained made-up information.',
});

// Get analytics
const analytics = await rlhfApi.getAnalytics({ agentId: 123, days: 30 });
```

## Service Layer Usage

```python
from modules.services.rlhf_feedback_service import RLHFFeedbackService

# Initialize service
service = RLHFFeedbackService(db, ecosystem_id)

# Add feedback
result = service.add_feedback(
    message_id=123,
    reaction_type="helpful",
    user_id=user.id,  # OR agent_id=agent.id
    issue_categories=None,
    feedback_text=None,
)

if result.success:
    print(f"Feedback recorded: {result.reaction_id}")

# Get feedback for a message
feedback_list = service.get_message_feedback(message_id=123)

# Get analytics
analytics = service.get_feedback_analytics(
    agent_id=123,
    days=30,
)

# Export for training
examples = service.export_for_training(
    agent_id=123,
    min_feedback_count=3,
)
```

## Export Integration

RLHF feedback is automatically included in ecosystem exports:

```python
from modules.export import export_ecosystem, ExportProfile

result = export_ecosystem(
    db,
    ecosystem_id=1,
    profile=ExportProfile.DATA,  # or FULL
)
# Includes rlhf_feedback.json with training examples and analytics
```

## Configuration

### Reaction Types (Seeded from YAML)

Reaction types are defined in `imports/packages/platform/system/reaction_types.yaml` and **seeded to the database** during reset/seed operations. This ensures consistency with other platform configuration.

**Source file:** `imports/packages/platform/system/reaction_types.yaml`

```yaml
reaction_types:
  # RLHF Quality Signals
  - slug: helpful
    icon: "\U0001F44D"
    label: Helpful
    category: rlhf_quality
    analytics_weight: 2.0

  - slug: not_helpful
    icon: "\U0001F44E"
    label: Not Helpful
    category: rlhf_quality
    analytics_weight: 2.0

reaction_categories:
  rlhf_quality:
    label: Quality Feedback
    color: "#2196F3"
  rlhf_accuracy:
    label: Accuracy Feedback
    color: "#FF5722"

rlhf_issue_categories:
  - slug: hallucination
    label: Made up facts
    severity: high
  # ... more categories
```

### Seeding Process

During database seeding (`python -m modules.seed_complete_database` or via launcher):

1. `seed_reaction_types()` loads `reaction_types.yaml`
2. Stores configuration in admin ecosystem `settings.reaction_types_config`
3. `ReactionTypeService` reads from database, cascades to all ecosystems
4. Falls back to YAML only if not seeded (development environments)

**Storage location:** `ecosystem.settings.reaction_types_config` (admin ecosystem)

```python
# Verify seeded data
from modules.database import SessionLocal
from modules.models import Ecosystem
from modules.constants import ADMIN_ECOSYSTEM_ID

db = SessionLocal()
admin = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
config = admin.settings.get("reaction_types_config", {})
print(f"Reaction types: {len(config.get('reaction_types', []))}")
print(f"Issue categories: {len(config.get('rlhf_issue_categories', []))}")
db.close()
```

## Testing

### Unit Tests

```bash
docker exec laborforge-dev-api-1 pytest tests/unit/services/test_rlhf_feedback_service.py -v
```

### Integration Tests

```bash
docker exec laborforge-dev-api-1 pytest tests/integration/test_rlhf_api.py -v
```

### Manual Testing

```bash
# Get RLHF types (no auth required)
curl http://localhost:8000/api/rlhf/types

# Add feedback (requires auth)
curl -X POST http://localhost:8000/api/rlhf \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -H "X-Ecosystem-ID: 1" \
  -d '{"message_id": 123, "reaction_type": "helpful"}'

# Get analytics
curl http://localhost:8000/api/rlhf/analytics \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Ecosystem-ID: 1"
```

## Validation Rules

1. **Only assistant messages can receive RLHF feedback** - User messages are rejected
2. **Both users AND agents can provide feedback** - Enables agent self-evaluation
3. **One feedback type per reactor per message** - Adding new feedback replaces existing
4. **Issue categories validated against predefined list** - Invalid categories filtered
5. **Feedback text truncated to 2000 characters** - Prevents abuse

## Analytics & Reporting

### Key Metrics

- **Positive Ratio**: Percentage of helpful/accurate feedback
- **Issue Distribution**: Which problems occur most frequently
- **By-Agent Performance**: Compare response quality across agents
- **By-Model Performance**: Compare quality across different LLM models
- **Temporal Trends**: Track quality improvements over time

### Training Data Export

Exports include:
- Full message context (conversation history)
- User prompt and assistant response
- Feedback metadata (type, categories, text)
- Model/provider information
- Anonymized user indicators

## Future Enhancements

1. **Active Learning Integration**: Prioritize uncertain examples for labeling
2. **Automated Flagging**: Alert on high-severity issues (harmful content)
3. **A/B Testing Support**: Compare model versions with feedback
4. **Reward Model Training**: Direct integration with RLHF training pipelines
5. **Feedback Campaigns**: Incentivized feedback collection
