### Typing Indicator: UI Selector Locations

This page identifies where the typing indicator is rendered so configuration can be wired in without hunting.

#### Components
- `frontend/src/components/chat/TypingPlaceholder.tsx`
  - Animated bouncing dots bubble; accepts `agentName` prop for avatar initial.

- `frontend/src/components/ChatWindow.tsx`
  - Imports `TypingPlaceholder`.
  - Renders a single assistant placeholder bubble during text streaming.
  - Voice mode shares the same conversation view; no separate footer previews are used.

- `frontend/src/components/MessageRenderer.tsx`
  - Imports `TypingPlaceholder` where streaming placeholders may be displayed inline in message rendering.

#### System Default
- If no style is resolved from agent/ecosystem settings, use `dots_bubble` (the `TypingPlaceholder`).

#### Planned Selector (Ecosystem → Agent override)
- Add a selector in Ecosystem settings UI with optional Agent override:
  - Values: `dots_bubble` (default), future variants may be added.
  - Read-only until the backend wiring is complete; default remains `dots_bubble`.







