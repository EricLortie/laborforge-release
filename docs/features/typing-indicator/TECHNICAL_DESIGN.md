### Typing Indicator: Technical Design

This document defines how the typing indicator style is resolved and where it is consumed. It follows the cascading configuration pattern and avoids hardcoded values.

#### Configuration Keys
- Ecosystem-level JSON (via `CascadingConfigManager`): `ui.chat.typing_indicator.style`
- Agent-level JSON override: `agent.settings.ui.chat.typing_indicator.style`

#### Resolution Order
1. Agent override (if present and valid)
2. Ecosystem default (if present and valid)
3. System default: `dots_bubble`

Optional metadata for observability (when implemented):
- `ui.chat.typing_indicator.style_resolved` (final value)
- `ui.chat.typing_indicator.style_source` (`agent` | `ecosystem` | `default`)

#### Frontend Consumption
- Chat renders a single assistant placeholder bubble during streaming.
- The placeholder component is selected by resolved style:
  - `dots_bubble` → `TypingPlaceholder` (existing component)
- Voice and text use the same conversation view; no separate inline previews.

#### Backend
- Expose the resolved UI chat settings alongside existing chat config (no hardcoding). The API should return resolved typing indicator style in the chat window initialization payload.

#### Accessibility & Reduced Motion
- Future extension keys (optional):
  - `ui.chat.typing_indicator.enable_avatar_pulse: boolean`
  - `ui.chat.typing_indicator.reduced_motion_variant: string`







