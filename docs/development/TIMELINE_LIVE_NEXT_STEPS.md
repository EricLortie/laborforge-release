# Timeline Live mode — verified findings & next steps

## Implementation status (done in repo)

| Item | Status |
|------|--------|
| WebSocket auth + ecosystem membership | Done: `modules/api/websocket_auth.py`, `timeline_stream` uses JWT cookies / `?token=` + `require_ecosystem_membership_or_superuser` |
| Server-side WS category filter | Done: `categories` query param on `/stream/{ecosystem_id}`, `TimelineWebSocketManager.connect(..., categories=)` |
| HTTP replace vs WS race | Done: buffer WS payloads in `wsDuringRefreshRef` while `refreshInFlightRef`, merge after fetch |
| Live buffer cap when paused | Done: trim effect runs whenever `realtime` (not gated on auto-scroll); flush path also caps |
| WS reconnect + backoff | Done: exponential backoff, max attempts, manual Reconnect alert |
| rAF pause when tab hidden | Done: `visibilitychange` + `tabVisibleRef` in auto-scroll loop |
| Batched WS updates | Done: `requestAnimationFrame` coalesced batch per frame |
| Query params `realtime=1` / `live=` | Done: `isLiveQueryParam` on `TimelinePage` |
| Dev-only console noise | Done: hot-path `console.log` gated with `import.meta.env.DEV` |
| Empty ecosystem | Done: message when `ecosystemId` missing |
| `NEWEST_EVENT_POSITION` comment | Done: comment documents 0.8 = 80% from left |
| Laptop realtime UX (zoom, header, duplicate Live) | Done: see [TIMELINE_VIEW_UX_AUDIT.md](./TIMELINE_VIEW_UX_AUDIT.md) — default live zoom, user zoom preserved in auto-scroll, compact gametheme header |
| Live **readable** stream | Done: `TimelineLiveFeedPanel` (newest-first, gametheme card) beside graph in realtime mode; shares filtered nodes |

**Deferred / follow-ups:** dynamic WS `filter` message to change categories without reconnect; incremental graph layout for very high event rates; optional `/timeline/live` redirect route; migrate `TimelineFilters` / status bar to full gametheme (P1 in UX audit).

---

**Scope:** The app does not expose a top-level `/realtime` route. **Live** timeline UX is:

- **Route:** `/ecosystem/:slug/timeline?realtime=true`
- **Components:** `TimelinePage.tsx` → `TimelineCanvas.tsx` (`realtime` prop)
- **Data:** HTTP `GET /api/timeline/ecosystem/{id}/window` + WebSocket `WS /api/timeline/stream/{ecosystem_id}`

This doc **re-checks** earlier audit notes against the current code and lists **prioritized next steps**.

---

## Verified findings (double-checked)

### 1. HTTP replace vs WebSocket — race (confirmed, with nuance)

**Code:** `useEffect` calls `refreshTimeline()` when `ecosystemId`, `categories`, `startTime`, `endTime`, `showChildren`, or `selectedAgentIds` change. **`realtime` is not in that dependency list.**

`refreshTimeline` → `fetchTimelineWindow({ replace: true })` → `setEvents(incomingEvents)` **replaces** the entire in-memory event list.

**When this bites:**

- **Initial load in live mode:** `refreshTimeline` and `connectWebSocket` both run; the HTTP request is async. If the socket delivers events before the request completes, **`setEvents` from the HTTP response can wipe those events** (last completed writer wins).
- **Any filter/time/agent/children change while live:** Same refresh runs; concurrent WS delivery + `replace` causes the same class of bug.

**When it does *not* run:** Toggling **Historical ↔ Live** alone does **not** re-run this effect (deps unchanged), so a mode flip by itself does not trigger an extra HTTP replace — events from the prior historical fetch remain until filters change or remount.

**Conclusion:** Treat as **P0 reliability** for live mode under real networks and filter tweaks.

---

### 2. Live event cap tied to auto-scroll (confirmed)

**Code:** Trim to `MAX_LIVE_EVENTS` (200) only runs when `realtime && isAutoScrolling`.

If the user **pauses** live (pan / “Paused” chip), **`isAutoScrolling` is false** and the trim effect returns early. A busy stream can grow **`events` without bound** until they resume or leave.

**Conclusion:** **P1** — cap should apply whenever `realtime` is true (or cap inside the WS reducer path).

---

### 3. Layout recalculation on every new event (confirmed)

**Code:** Layout cache key is `sorted(event_ids).join(',')` + spacing + slug. Any new `event_id` → new key → **full `calculateLayout` over all events** (deferred with `setTimeout(0)`).

With `MAX_LIVE_EVENTS = 200`, worst case is still **O(n) layout work per message** on the main thread.

**Conclusion:** **P1/P2 performance** for high-frequency timelines; batching or incremental layout would help.

---

### 4. WebSocket resilience & UX (confirmed)

**Code:** `onclose` sets `wsConnected` false; **no reconnect**, backoff, or surfacing of abnormal close. Failed or slow opens can leave **“Connecting...”** indefinitely.

**Conclusion:** **P1** ops-style reliability.

---

### 5. Category filter client-side for WS (confirmed)

**Code:** Server pushes ecosystem-level stream; client drops messages whose `category` is not in `categories` (and agent filter similarly).

**Conclusion:** **P2** — correct but wasteful; server-side filter would match REST behavior and reduce load.

---

### 6. Query param strictness (confirmed)

**Code:** `searchParams.get('realtime') === 'true'` only.

**Conclusion:** **P3** — `?realtime=1` or shared links with alternate truthy values do not enable live mode.

---

### 7. Timers without unmount guard (confirmed)

**Code:** `jumpToLive`, `resumeLive`, and the live bootstrap effect use `setTimeout` without checking mount/cancellation; rapid navigation can theoretically call `setViewport` / `setState` after unmount.

**Conclusion:** **P2** hygiene — use cleanup or a mounted ref.

---

### 8. Background tab CPU (confirmed)

**Code:** Live auto-scroll uses a **continuous `requestAnimationFrame` loop** while `isAutoScrolling && realtime`.

**Conclusion:** **P2** — pause when `document.visibilityState !== 'visible'`.

---

### 9. WebSocket auth vs REST window (confirmed — gap)

**REST** `GET /ecosystem/{id}/window`: uses `Depends(current_active_user)` and `require_ecosystem_membership_or_superuser(...)`.

**WS** `timeline_stream`: accepts the socket after verifying the **ecosystem row exists** only — **no user/membership check** in the handler signature or body reviewed here.

**Conclusion:** **P0 security** — align WebSocket with the same authZ as the window endpoint (cookie/session + membership), unless a separate global WS auth layer applies (not evident on this route).

---

### 10. Minor: comment vs constant for anchor position

**Code:** `NEWEST_EVENT_POSITION = 0.8` (80% from left). Some comments say “90% / 10% from right.”

**Conclusion:** **P3** — fix comments or constant for clarity only.

---

## What live mode is optimizing for (at scale)

| Goal | Current mechanism |
|------|-------------------|
| Bounded graph size | `MAX_LIVE_EVENTS` (when trim runs) |
| Stable overview zoom | Fixed `LIVE_ZOOM_LEVEL` |
| Tail of recent activity | Newest-first buffer + auto-pan |
| Initial context | HTTP window + WS tail |

**Intent:** **NOC-style rolling tail**, not full history (historical mode + chunking covers that).

---

## Recommended next steps (prioritized)

### P0 — Security & data correctness

1. **WebSocket authorization**  
   After `websocket.accept()` (or before, per FastAPI patterns), authenticate the user and enforce **`require_ecosystem_membership_or_superuser`** for `ecosystem_id`, matching `/window`.

2. **Fix HTTP vs WS state race**  
   - Option A: In `realtime` mode, **do not** call `refreshTimeline` on filter changes; reconnect WS with query params / `filter` message and merge locally.  
   - Option B: On `replace`, **merge** with a short-lived buffer of WS events keyed by `event_id` (last-write-wins per id).  
   - Option C: **Serialize:** await initial window fetch, then open WS (still handle late filter changes).

### P1 — Reliability & memory

3. **Always cap `events` in live mode** — trim in WS handler or an effect that only gates on `realtime`, not `isAutoScrolling`.

4. **Reconnect strategy** — exponential backoff, max attempts, manual “Reconnect” control, and distinct UI for **failed** vs **connecting**.

5. **Initial live bootstrap** — explicit sequence: load window → then subscribe; document ordering in code comments.

### P2 — Performance & polish

6. **Batch / throttle WS-driven layout** — e.g. 50–100 ms merge of incoming events before `setEvents`, or incremental layout for the tail only.

7. **Page Visibility** — pause rAF auto-scroll when the tab is hidden.

8. **Timer cleanup** — clear `setTimeout` on unmount / use `AbortController` pattern for async layout.

9. **Server-side WS filters** — extend `filter` handling (or query params) for categories/agents to mirror REST.

### P3 — UX & ergonomics

10. **Accept common query params** for live: `realtime=1`, optional alias `live=1`, or redirect `/timeline/live` → `?realtime=true`.

11. **Remove or dev-gate `console.log`** in hot paths; replace `TimelinePage` `onEventClick` `console.log` with a detail panel or remove.

12. **Empty `ecosystemId`** — message or skeleton instead of blank canvas area.

13. **Align comments** with `NEWEST_EVENT_POSITION` value.

---

## Suggested verification (after changes)

- [ ] Live mode: throttle network, confirm no dropped WS events vs HTTP replace.  
- [ ] Pause live for extended period with synthetic high event rate — memory stable.  
- [ ] Disconnect WS mid-session — UI recovers with reconnect.  
- [ ] Non-member / unauthenticated WS to `/api/timeline/stream/{id}` — **rejected**.  
- [ ] Filter changes in live mode — no flash-empty, no duplicate nodes for same `event_id`.

---

## References (code)

| Area | Location |
|------|----------|
| Page + URL flag | `frontend/src/pages/TimelinePage.tsx` |
| Canvas, WS, layout, trim | `frontend/src/components/timeline/TimelineCanvas.tsx` |
| REST window + auth | `modules/api/timeline.py` — `get_ecosystem_timeline_window` |
| WebSocket | `modules/api/timeline.py` — `timeline_stream`; `modules/timeline/broadcaster.py` — `TimelineWebSocketManager` |

---

*Last reviewed against repo state (manual code read). Run product QA in Docker for behavior confirmation.*
