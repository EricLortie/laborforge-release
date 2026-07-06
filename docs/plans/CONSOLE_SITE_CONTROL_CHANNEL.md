# Console ↔ Site control channel

**Status:** design + first pass. This captures the *full intent* of the channel
so it can be expanded later without re-deriving it — the first pass implements
only the minimal slice (a "Back to Console" button), but the contract is built to
grow.

Relates to: [DESKTOP_APP_ROADMAP.md](DESKTOP_APP_ROADMAP.md) (LaborForge Console).

---

## The problem

LaborForge Console (the desktop app) can "open" the platform: it navigates its
own webview from its embedded control UI to the running site (`localhost:17003`).
The moment it does, the webview is on a **different origin**, and **none of the
Console's Wails bindings exist there** (`window.go` / `window.runtime` are injected
only into the Console's own embedded assets, never into a navigated external
page). So the site cannot call the Console directly.

To let the site talk back to the Console — starting with "step back out of the
site into the Console" — we need an **out-of-band channel** that is:
- **Robust** — survives in-site navigation; can't be spoofed into firing on prod
  or in a plain browser.
- **Expandable** — future Console↔site needs are new messages, not a redesign.

## The architecture — a localhost control server

The Console runs a tiny HTTP **control server** bound to `127.0.0.1` on a fixed
high port (`38017`). It is the single, versioned channel between the site and the
Console.

```
LaborForge Console (Wails, Go)                 Platform site (React, localhost:17003)
┌───────────────────────────┐                 ┌────────────────────────────────┐
│ embedded control UI        │  navigate +     │ runs in the Console's webview  │
│  └ gotoRoute(site)─────────┼─ ?lfconsole=TOK→│ useConsoleBridge():            │
│ control server :38017      │                 │   • read marker → sessionStorage│
│  GET  /console/info  ──────┼──verify────────►│   • GET /console/info (CORS)    │
│  POST /console/return ◄────┼──button POST────│   • show "← Back to Console"    │
│   → WindowReloadApp()      │   (token)       │                                │
└───────────────────────────┘                 └────────────────────────────────┘
```

### The contract (v1)

- `GET /console/info` → `{ "console": true, "version": "<app version>", "capabilities": ["return"] }`
  Detection + capability discovery. `capabilities` is how the site learns what the
  Console can do, so older sites/Consoles degrade gracefully.
- `POST /console/return` (header `X-Console-Token: <token>`) → the Console returns
  to its own UI (`wruntime.WindowReloadApp`). `204` on success, `401` on bad token.

CORS: `Access-Control-Allow-Origin` reflects the requesting origin only when it
is local (`localhost`, `127.0.0.1`, or `*.localhost` — see `isLocalOrigin`). The
server binds `127.0.0.1` (never `0.0.0.0`).

### Detection (and why it can't fire on prod or in a browser)

Two independent signals must both hold before the site shows any Console UI:

1. **The marker.** When the Console navigates to the site it appends
   `?lfconsole=<token>`. The site persists `{inConsole:true, token}` in
   `sessionStorage` on first load (so it survives in-site navigation within the
   tab). This is the proof that *this webview* was opened by the Console.
   - **Prod:** the Console never navigates there → no marker.
   - **Plain browser at `localhost:17003`:** the user typed the URL → no marker.
2. **Live verification.** The site calls `GET 127.0.0.1:38017/console/info`. The
   button shows only if it answers `console:true`. (Guards against a stale/forged
   marker when no Console is actually running.)

The **token** (random per Console launch) is required on `/console/return`, so a
random page that happens to know the port can't drive the Console.

## Sequence

1. In the Console, user clicks **Open LaborForge** → `gotoRoute("/")` navigates the
   webview to `localhost:17003/?lfconsole=<token>`.
2. The site mounts, `useConsoleBridge()` stores the marker and verifies via
   `/console/info`.
3. The auth sidebar shows **← Back to Console**.
4. User clicks it → `POST /console/return` with the token → the Console calls
   `WindowReloadApp()`, reloading its embedded control UI (back in the Console).

## Console-initiated superadmin login (built)

A second Console→site action: **open the platform already signed in as
superadmin**, for fast local UI / RBAC testing. It deliberately reuses the
existing, heavily-gated local dev-bypass rather than adding any new auth path.

Flow:
1. In the Console (stack up), the user clicks **Open as superadmin** →
   `gotoRoute("/console/launch?as=superadmin")` → the webview navigates to
   `localhost:17003/console/launch?as=superadmin&lfconsole=<token>`.
2. `ConsoleLaunchPage` waits for `useConsoleBridge()` to **verify** the Console
   (marker + live `/console/info`), then — only if verified and `as=superadmin` —
   calls `POST /api/auth/local/start {mode:'superadmin'}` and redirects to
   `/my/ecosystems`. Otherwise it forwards to `/login`.

**Trust model — the Console adds convenience, not authority.** The power to mint
a superadmin session stays entirely in `modules/dev/local_auth.py`, behind its
unchanged fail-closed gates (`ENVIRONMENT=development` + `LABORFORGE_LOCAL_AUTH_BYPASS`
+ marker file + local host, and `modules/dev/` not being shipped in prod images).
The Console path is in fact **stricter** than the existing `/login` "Continue as
Superadmin" button — it *additionally* requires a verified local Console. On prod
it is inert two ways over: no Console server answers (`inConsole` stays false)
*and* the backend endpoint 404s. The same `startLocalSuperadminSession()` call
backs both the `/login` button and this route (one audited authority call).

Residual consideration (accepted, dev-only): `inConsole` requires *a* marker plus
a reachable Console, but does not cryptographically validate the marker token for
read-only detection (only `/console/return` checks the token). Worst case: a local
page causes the developer's own browser to acquire a superadmin cookie for their
own dev stack — no privilege beyond what the `/login` button already grants, the
cookie is HttpOnly (not readable cross-origin), and it only works on a stack that
has deliberately enabled every bypass gate. If stronger proof is ever wanted, add
a token-checked console endpoint the launch route must clear before logging in.

## Expandability (intent for later — NOT built in the first pass)

The control server is the seam. Future needs are new endpoints/messages on the
same channel, none of which change the button:
- `POST /console/open` `{tab:"disk"}` — deep-link the site's action into a Console tab.
- `GET /console/metrics` — let the site embed Console-side host metrics.
- `POST /console/notify` `{level,msg}` — site surfaces a Console toast.
- A `GET /console/events` SSE/WebSocket — Console → site push (stack state changes,
  update-available, etc.).
- A signed/rotating token and a `capabilities` handshake for versioned features.

## First-pass scope (this PR)

Build only:
- Console: control server with `GET /console/info` + `POST /console/return`
  (token + CORS), token generated at launch, server started in `main`, return →
  `WindowReloadApp`. `gotoRoute` appends `?lfconsole=<token>`.
- Site: `useConsoleBridge()` hook (marker → verify → `{inConsole, returnToConsole}`)
  and one conditional **← Back to Console** item in the authenticated nav
  (GameTheme), shown only when `inConsole`.

Explicitly deferred: every other endpoint above, push/SSE, token rotation, and
multi-window. The contract is documented here so adding them later is additive.

## File map

| Piece | Location |
|---|---|
| Control server + token | `cli/desktop/console_server.go` (+ wiring in `cli/desktop/main.go`) |
| Marker on navigation | `cli/desktop/frontend/dist/main.js` (`gotoRoute`) + `ConsoleMarker()` on `app.go` |
| Detection hook | `frontend/src/hooks/useConsoleBridge.ts` (platform site) |
| Sidebar "Back to Console" button | `frontend/src/components/layout/ConsoleReturnButton.tsx` |
| Superadmin launch route | `frontend/src/pages/ConsoleLaunchPage.tsx` (+ route in `App.tsx`) |
| Shared dev-bypass call | `frontend/src/utils/localAuth.ts` (`startLocalSuperadminSession`) |
| "Open as superadmin" shell button | `cli/desktop/frontend/dist/main.js` (Quick actions) |
