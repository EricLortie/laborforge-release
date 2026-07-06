### Typing Indicator (Chat)

This feature documents the assistant typing indicator shown while an agent is generating a reply in chat. It aligns voice and text chat UIs so the conversation view is the single source of truth.

- **Current behavior**: The UI renders `TypingPlaceholder` (animated dots bubble) as the assistant typing indicator during text streaming. In voice mode, the same indicator is shown while the agent response is being prepared and streamed, but no extra footer previews are used.
- **System default**: If no selection is configured, the system uses `dots_bubble` (the existing `TypingPlaceholder`).
- **Configuration model (planned and partially documented elsewhere)**:
  - Ecosystem-level default: `ui.chat.typing_indicator.style`
  - Agent-level override: `agent.settings.ui.chat.typing_indicator.style`
  - Resolution order: agent override → ecosystem default → system default (`dots_bubble`).

The UI selection controls and backend resolution are documented to guide implementation and ensure consistent behavior. Until the selector is wired, the default behavior is preserved and matches the current UI.

#### UI Goals
- Keep the typing indicator visually consistent across text and voice chats
- Avoid duplicate temporary bubbles; update a single assistant placeholder during streaming
- Respect ecosystem default with optional agent-level override once the selector is added

See `UI_SELECTORS.md` for concrete selector locations and `TECHNICAL_DESIGN.md` for the configuration resolution details.







