# Chat Session HUD

Unified in-chat usage, quota, and capability surface for public and authenticated chat.

## Architecture

- **Backend builder**: `modules/services/chat_session_hud_service.py` — `build_chat_session_hud()`
- **Auth API**: `GET /api/conversations/{slug}/stats` embeds `hud` alongside legacy stats fields
- **Public API**: `GET /api/public/conversations/{conversation_id}/session-hud`
- **Frontend hook**: `frontend/src/hooks/useChatSessionHUD.ts`
- **UI**: `frontend/src/components/chat-session/ChatSessionHUD.tsx` (+ `ChatSessionControls.tsx`)

## Payload (schema v1)

See `frontend/src/types/chatSessionHud.ts` for the TypeScript contract. Key blocks:

| Block | Public guests | Authenticated members |
|-------|---------------|----------------------|
| `context` | Estimate (tokens, %, tools/files) | Same |
| `chat_quota` | `remaining`, limits, `rate_limited` | Same |
| `action_quota` | Omitted (`null`) | Inline when agent has action points |
| `agent.health_*` | Yes | Yes |
| `capabilities` | Modes/voice gated | Operating modes + cost flag |
| `cost` | Omitted | Reserved for future |

## Capability matrix

`capabilities` drives UI visibility — sections are **hidden** when false (not disabled ghosts):

- `show_context_meter` — token/context chips and footer
- `show_chat_quota` — remaining/limit chip (replaces static `X/hr`)
- `show_action_quota` — action points chip (authenticated only)
- `show_operating_modes` — `OperatingModeSelector` in controls strip
- `show_presentation_modes` — `ChatModeSelector`
- `show_voice_controls` — voice switcher + settings gear

Voice runtime details are merged client-side via `useVoiceCapability` where needed.

## Refresh contract

Refetch HUD on:

1. Conversation load / `conversationId` change
2. User send (`invalidateOnSend`)
3. Agent turn complete (streaming `onMessageComplete`)
4. Stream metadata `streaming_complete`
5. Rate limit errors (429 / rate-limit copy)
6. Voice session connect/disconnect

Polling is **off** by default; turn-complete refetch keeps the meter live without per-token SSE.

## Surfaces

| Surface | HUD placement |
|---------|----------------|
| Tenant `GameChatContainer` | `GameContextBar` (expanded), mobile/sidebar compact row, composer footer |
| Public `PublicChatPage` | Header compact chips (`remaining/limit`) |
| Legacy `ChatWindow` | Expanded bar via `ChatSessionHUD`; pre-chat falls back to `getAgentContextInfo` |

## Manual acceptance checklist

1. **Public Admin** (`/discover/agents/admin`): guest sees `N/M` quota after first message; footer shows token line or “context estimate unavailable” — never eternal Loading
2. **Tenant chat** (`/ecosystem/admin/chat?agent=…`): expanded bar updates tools/files after turn; operating mode selector works
3. **Model Testing** (`ChatWindow`): same meter via shared component when conversation exists
4. **Mobile**: compact HUD visible under header on narrow width
5. **Voice**: settings gear on text composer opens `GameVoiceSettings`

## Tests

- `tests/unit/services/test_chat_session_hud_service.py`
- `tests/unit/api/test_chat_session_hud.py`
- `frontend/src/components/chat-session/__tests__/ChatSessionHUD.test.tsx`
- `frontend/tests/e2e/browser/test_public_chat_hud.spec.ts`
