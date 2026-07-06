# Chat Focus Effects — Dynamic Focus / Immersive Mode

**Status:** Implemented — authenticated chat (PR #1214) + public chat parity
**Surface:** Frontend, full-page chat: authenticated (`/ecosystem/:slug/chat`) **and** public (`/discover/agents/:slug`, `/agents/:slug`)
**Date:** 2026-06-25

## Goal

Make the chat page feel alive: when the user commits to a conversation, the
surrounding chrome gets out of the way and the conversation takes center stage.
Two expressions of one idea:

- **Mobile** — focusing the composer flows the layout into something
  chat-centric: the bottom nav slides away, the toolbar collapses, and the
  conversation reclaims the freed space. Transient — it reverses on blur.
- **Desktop** — an explicit "immersive" (podcast / zen) toggle collapses the
  sidebar, clears secondary panels, and centers the conversation in a readable
  column framed by a soft vignette. Sticky until dismissed (toggle or `Esc`).

## Design decisions

These were settled with the requester before implementation:

| Decision | Choice |
|----------|--------|
| Desktop trigger | **Explicit toggle + `Esc`** (sticky). Auto-dim-on-focus felt twitchy with a mouse. |
| Rollout | **On by default**, no feature flag or setting. UI-only, trivially revertible. |
| Mobile trigger | **Auto on composer focus** (transient). |
| Motion | Honors `prefers-reduced-motion` (opacity-only / instant). |
| Scope | Both full-page chat surfaces — authenticated **and** public. The effects are pure presentation chrome (no mutation), so the public/authenticated boundary — which is about *management actions*, not visuals — doesn't apply. Docked/embedded mini-chats (sidebar, embed) are excluded: they have no chrome to collapse. |

## Architecture

One piece of state, read by chrome that lives outside the chat component tree.

### `ChatFocusContext` (`frontend/src/contexts/ChatFocusContext.tsx`)

```
focusLevel: 'idle' | 'composing' | 'immersive'
```

- `composing` — mobile, transient. Driven by the composer gaining focus.
- `immersive` — desktop, sticky. Driven by the explicit toggle.
- **`immersive` outranks `composing`**: once the user opts into the zen layout,
  a stray composer focus/blur must not churn chrome underneath them.
- **Resets to `idle` on route change** so a mode never "sticks" onto an
  unrelated page or leaks mid-transition.
- Provider sits high in the authenticated tree, next to `SidebarOffsetProvider`.
  Outside it, `useChatFocus()` returns inert defaults so reused chat components
  (sidebar chat, public chat) are unaffected.

API: `isComposing`, `isImmersive`, `setComposing(bool)`, `enterImmersive()`,
`exitImmersive()`, `toggleImmersive()`.

### Data flow

```
GameChatInput (textarea focus/blur, debounced)
   └─ onFocusChange ─▶ GameChatContainer
                          └─ onComposerFocusChange ─▶ ChatPage
                                                        └─ setComposing()  [mobile only]

ChatPage immersive toggle ─▶ enterImmersive() / toggleImmersive()

ChatFocusContext  ──read──▶  MobileBottomNav   (slide out while composing)
                  ──read──▶  Sidebar           (force-collapse while immersive)
                  ──read──▶  ChatPage           (toolbar collapse, vignette, pb reflow)
                  ──read──▶  GameChatContainer  (drop curator, center column)
```

The composer's **blur is debounced (~150ms) and re-checked against the composer
container**, so tapping an in-composer control (radial "+", send, voice toggle)
— which momentarily pulls focus off the textarea — does not report a spurious
blur and collapse the layout.

## Behavior detail

### Mobile — composing reflow
- `MobileBottomNav` translates out (`translateY(120%)`, fades, `pointer-events:
  none`) while `isComposing`.
- `ChatPage` toolbar collapses via `AnimatePresence` height/opacity animation.
- Page bottom padding drops from the reserved nav space (`80px`) to `1` so the
  chat reclaims it.
- Reverses on blur.

### Desktop — immersive mode
- Entered from a toolbar toggle (`CenterFocusStrong` icon, text mode only,
  desktop only).
- `Sidebar` force-collapses (`forceCollapsed`, does not overwrite the persisted
  user preference).
- `GameChatContainer` drops the curator panel and centers the message column
  (`max-width: 920px`, auto margins).
- `ChatPage` hides the toolbar and frames the column with a radial-gradient
  vignette.
- Exits via a floating control (top-right) **or `Esc`**.

### Resilience
- Switching viewports settles chrome back to rest: a mobile→desktop switch while
  `composing` clears it; desktop→mobile while `immersive` exits it.
- All transitions gated on `prefers-reduced-motion`.

## Files

| File | Change |
|------|--------|
| `frontend/src/contexts/ChatFocusContext.tsx` | **New** — focus-level state + provider |
| `frontend/src/App.tsx` | Wire `ChatFocusProvider` into the authenticated tree |
| `frontend/src/components/game-chat/GameChatInput.tsx` | `onFocusChange` (debounced) |
| `frontend/src/components/game-chat/GameChatContainer.tsx` | Thread focus callback + `immersive` (drop curator, center column) |
| `frontend/src/pages/ChatPage.tsx` | Orchestrate mobile reflow + desktop immersive toggle/`Esc`/vignette |
| `frontend/src/components/layout/MobileBottomNav/MobileBottomNav.tsx` | Slide out while composing (shared by both surfaces) |
| `frontend/src/components/Sidebar.tsx` | Force-collapse while immersive (authenticated shell) |
| `frontend/src/pages/PublicChatPage.tsx` | **Public parity** — same orchestration as `ChatPage` (toggle / `Esc` / vignette / mobile reflow / `immersive` + `onComposerFocusChange` on the shared container) |
| `frontend/src/components/public/PublicLayout.tsx` | Force-collapse the public `CollapsibleSidebar` while immersive; drop the mobile dock padding while composing |

The two surfaces share one engine: `GameChatContainer` (the `immersive` prop) and
`MobileBottomNav` (reacts to `isComposing`) are common; only the host page and the
shell sidebar differ. `ChatFocusProvider` already wraps both route trees, so no
provider relocation was needed.

## Verification

- **Typecheck budget**: branch and base both at 582 errors — **zero new type
  errors** in the touched files. (The 582 > 575 overage pre-exists on `main`;
  `typecheck-budget.json` left untouched.)
- **Public chat, runtime (browser, no LLM tokens)**: exercised against a live
  local stack. Because the effects are backbone-independent, they were verified
  with the LLM backbone *down* — the chat surface was rendered via a temporary
  local gate-bypass (never committed), then:
  - Desktop immersive: toggle → toolbar collapses, sidebar force-collapses,
    column centers under the vignette, floating exit control appears; `Esc` exits.
  - Mobile (430px): composer focus → bottom dock slides out, toolbar collapses,
    page reclaims the dock space; reverses on blur.
- Authenticated chat behavior is unchanged (PR #1214); shared-engine parity means
  the same `GameChatContainer` / `MobileBottomNav` paths back both surfaces.

## Possible follow-ups (out of scope)

- Light auto-dim-on-focus for desktop (requester chose explicit-toggle only).
- A user setting to disable the dynamic effects, if they prove divisive.
- Tie immersive mode into the existing `presentationMode: 'podcast'` voice shell.
