# Conversations API

## Scope

This document describes the current conversation API behavior as implemented in:

- `modules/api/conversations.py` (tenant/authenticated surfaces)
- `modules/api/public/routes.py` (public guest/authenticated surfaces)

It covers creation, streamed turns, modality metadata, and room-message semantics.

## Router Mounting

Conversation router is defined with `prefix="/conversations"` and mounted in `runtime/api.py` at:

- `/conversations` (legacy mount)
- `/api/conversations` (canonical public surface)

Frontend clients should use `/api/conversations`.

## Primary Contracts

### Tenant conversation creation

- Endpoint: `POST /api/conversations`
- Auth: required (`current_active_user`)
- Ecosystem: required via `X-Ecosystem-ID`
- Payload: `ConversationCreateDTO`
  - `agent_id`, optional `title`
  - optional `context`:
    - `source`, `source_url`, `source_component`, `source_description`, `origin`
    - `modality`, `surface`, `audience`, `transport`
    - optional `task_id`, `workflow_id`, `extra`
  - optional `idempotency_key` for dedupe

Context is persisted under `conversation_metadata.conversation_context`.

### Tenant streamed turn

- Endpoint: `POST /api/conversations/{slug}/messages/stream`
- Auth: required
- Transport: SSE (`text/event-stream`)
- Payload: `MessageCreateDTO` (`content`, optional `metadata`)
- Runtime metadata defaults include:
  - `telemetry.modality = "text"`
  - `telemetry.surface = "conversation_message_stream"`
  - `telemetry.audience = "authenticated"`
  - `telemetry.transport = "sse"`

Execution path uses `ConversationGraphExecutor.execute_turn(...)`.

### Tenant non-streamed turn

- Endpoint: `POST /api/conversations/{slug}/messages`
- Auth: required
- Runtime metadata defaults include:
  - `telemetry.modality = "text"`
  - `telemetry.surface = "conversation_message"`
  - `telemetry.audience = "authenticated"`
  - `telemetry.transport = "http"`

Execution path uses `ConversationGraphExecutor.execute_turn(...)` and returns final message DTO.

### Public conversation creation

- Endpoint: `POST /api/public/agents/{agent_id}/chat`
- Auth: optional (guest supported)
- Rate limit: public endpoint limiter
- Payload: `PublicChatContextDTO`
  - `source`, `source_url`, `source_component`, `source_description`, `origin`, `extra`
  - `modality`, `surface`, `audience`, `transport`
  - optional `guest_visibility` (`public` or `private`)

Context is persisted in conversation metadata (`conversation_context`).

### Public streamed turn

- Endpoint: `POST /api/public/conversations/{conversation_id}/messages/stream`
- Auth: optional (guest supported)
- Transport: SSE
- Runtime metadata defaults include:
  - `public_endpoint = true`
  - `telemetry.modality = "text"`
  - `telemetry.surface = "public_conversation_message_stream"`
  - `telemetry.audience = "public"`
  - `telemetry.transport = "sse"`

Execution path uses the same `ConversationGraphExecutor.execute_turn(...)` core.

## Modality and Transport Reality

Current implementation supports:

- Text turns over HTTP + SSE (tenant and public)
- Voice pathways (WebSocket and LiveKit) via voice-specific APIs and services
- Attachments/media rendered client-side in chat message UI (`GameMessageBubble`, `GameMediaRenderer`)

## Security and Policy Notes

- Tenant routes enforce ecosystem membership and conversation continuation permissions.
- Public routes enforce visibility and guest-session checks for private guest conversations.
- Tier-0 chat gate may block unsafe messages before execution.

## Room Agent Message Semantics (Important)

`POST /api/conversations/rooms/{slug}/agent-message` is **write-only room posting**, not a full LLM turn:

- Persists a `Message` with `message_metadata.social_room_message = true`
- Updates conversation counters/timestamps
- Does **not** invoke `ConversationGraphExecutor`

Use this endpoint for social-room postings, not agent response generation.

## Frontend Usage Guidance

Use typed wrappers in `frontend/src/api/index.ts`:

- `createTenantConversation(...)`
- `createPublicConversation(...)`
- `sendConversationMessageStream(...)`
- `sendPublicConversationMessageStream(...)`

Avoid inline endpoint strings for conversation creation to prevent drift.
