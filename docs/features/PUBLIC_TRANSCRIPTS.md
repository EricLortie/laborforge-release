# Public transcripts (shared conversations)

## Overview

Read-only chat transcripts use the same **game chat** presentation layer as workspace chat (`GameMessageList`, `GameMessageBubble`, `GameAgentHeader`) on the shared route `/share/conversation/:token` (`PublicConversationPage`). Message bodies are mapped from the public API via `mapSharedApiMessagesToGameMessages` in `frontend/src/utils/sharedConversationMapping.ts`.

## Visibility and sharing

- **Backend**: `GET /api/public/conversations/{token}` enforces `access_level`, optional password, expiry, and ecosystem/conversation access via `AccessPolicyChecker` (see `modules/api/public/catalogs.py`).
- **Workspace**: Members configure sharing from the conversation viewer; the share dialog uses game-themed controls (`GameButton`, `GameTextField`) aligned with chat chrome.
- **Directory**: `GET /api/public/conversations` lists only conversations that are `access_level=public` and `public_directory_listed=true` (curated index). Other share levels remain available via direct link.

## Discover and rooms

- **Room lists** (ecosystem rooms, agent rooms, platform rooms, public room catalog) may include `transcript_share_url` and `transcript_access_level` when the underlying conversation has a valid share link that is not private and not expired (`public_transcript_share_payload` in `modules/api/public/utils.py`).
- **Social room cards** (`SocialRoomCard`) prefer **View transcript** (public share URL) when that field is present; authenticated users also get **Open in workspace** when both paths exist.

## Components

| Area | Location |
|------|-----------|
| Transcript shell | `frontend/src/components/game-chat/GameTranscriptViewer.tsx` |
| Mapping util | `frontend/src/utils/sharedConversationMapping.ts` |
| Shared page | `frontend/src/pages/PublicConversationPage.tsx` |
| Public message serialization | `modules/api/public/shared_conversation_serialize.py` (used by `get_shared_conversation` in `modules/api/public/catalogs.py`) |
| Agent prompt medium facts | `modules/conversations/conversation_medium_context.py` (merged into `UnifiedPromptBuilder._build_conversation_context`) |

## Workspace vs public payload (parity matrix)

| Field | Workspace `MessageResponseDTO` | Public shared message |
|-------|-------------------------------|------------------------|
| `content`, `role`, `content_type`, `created_at` | Yes | Yes |
| Sender display | Rich `sender_info` | Label string (`sender`); multi-agent uses `source_agent_id` when access config allows named agents |
| `tool_usage_details` | Full | Truncated `tool_input` / `tool_output` (max 500 chars each), `tool_name`, `status` |
| Reasoning text | Yes | Not exported; `has_reasoning` boolean only |
| `metadata` | Full | Allowlisted keys; attachments/images/files only when URL is `http`/`https` |
| `artifacts` | Full | Omitted when `display_hints.hide_in_transcript`; else minimal `{type, data}` with truncated `data` |
| Raw LLM / debug | Superadmin paths | Never |

Non-goals for anonymous public JSON unless explicitly expanded later: full reasoning bodies, unsanitized tool secrets, auth-gated attachment URLs.

## Agent prompts: conversation medium context

At runtime, agents receive an extra factual block from `build_conversation_medium_context()` (conversation access level, share link presence, directory listing, password protection, social room slug when present). This is neutral configuration text, not user-facing framing.

## Who can manage share links

`POST /api/conversations/{slug}/share` allows: superuser, human creator, users in `can_continue_user_ids`, ecosystem owner/admin, and active conversation participants with role `moderator` or `admin`. Multi-agent (`agent-agent`, groups) views include the same Sharing card as read-only single-agent views so ecosystem operators can create links without a separate route.

## Rate-limit forensics (operator-only)

Public transcript and discover APIs expose only policy state (`can_chat`, remaining quota, reset time). Per-request rate-limit event logs and cross-user identifier forensics are available to superusers and ecosystem admins via Monitoring **Public Access**, `/api/admin/public-access/*`, and MCP tools documented in `ACCESSING_PLATFORM_INFO.md`. See `docs/features/PUBLIC_ACCESS_OBSERVABILITY.md`.

## Verification (including external agents)

- **Browser**: Open `/share/conversation/{token}` after creating a share from the workspace.
- **Anonymous API**: `GET /api/public/conversations/{token}` requires **no** API key or session. Optional `?password=` when the share is password-protected.
- **External HTTP client**: Any client (including an external agent) can fetch the JSON transcript with GET once the token is known; authenticated ecosystem APIs are a separate contract.
