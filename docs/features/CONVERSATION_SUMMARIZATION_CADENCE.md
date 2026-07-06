# Conversation Summarization Cadence (Background)

## Purpose
LaborForge supports configurable, ecosystem-scoped **background conversation summarization**. The goal is to keep conversation summaries fresh and scannable without repeatedly scanning inactive threads.

This feature:
- Uses a **gold-standard “active conversation” signal** (denormalized activity timestamps).
- Uses **cascading configuration**: ecosystem overrides fall back to admin ecosystem defaults.
- Enqueues Summarizer work as standard `Task` rows (`function_name="conversation_analysis"`), so it integrates with the existing scheduler + workflow system.

## Key Concepts

### Active vs. lifecycle status
- **Lifecycle**: `conversations.status` (`active|archived|deleted`)
- **Activity**: denormalized timestamps updated on each `messages` insert:
  - `last_activity_at`
  - `last_message_at`
  - `last_user_message_at`
  - `last_assistant_message_at`
  - `last_message_id`

These enable fast default listing and safe background gating.

### Configuration location (cascading)
Stored at:
- `ecosystems.settings.summarization` (per-ecosystem override)
- cascades from admin ecosystem (id=1) via `CascadingConfigManager.get_conversation_summarization_config()`

Seeded defaults live in:
- `imports/ecosystems/admin/ecosystem.yaml`

### Cadence modes
The config supports:
- `hybrid`: run when **time ramp** OR **message milestones** indicates a refresh is due
- `time_only`
- `message_only`

The runner is deterministic and only enqueues tasks; it does not invoke LLMs.

## Status + Update Artifact
Summarization status is stored in:
- `conversations.conversation_metadata["summarization"]`

When a summary changes (version/title/revision guidance), the system writes:
- a single hidden message `response_type="SummaryUpdate:1.0"` with a `summary_update` artifact
- a copy of the latest artifact payload under `conversation_metadata["summarization"]["update_artifact"]` for easy UI display

Internal endpoints:
- `GET /api/internal/summaries/conversation-status/{conversation_id}`
- `PUT /api/internal/summaries/conversation-status/{conversation_id}`
- `POST /api/internal/summaries/conversation-summary-update-artifact/{conversation_id}`

MCP tools (Content MCP server):
- `get_conversation_summarization_status`
- `upsert_conversation_summarization_status`
- `upsert_conversation_summary_update_artifact`

## Backfill
For existing databases, run the one-off backfill:
- `scripts/maintenance/backfill_conversation_activity_fields.py`


