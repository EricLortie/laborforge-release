// lib/ops.js — streamed operation machinery (backend-authoritative; survives
// webview reload). The op state lives in the Go process; the UI polls
// OpStatus() so a webview recycle (common under rebuild load) re-attaches
// instead of going blank. Moved verbatim from the pre-refactor main.js; the
// only change is that `op` lives on shared state and the shell callbacks
// (navigate/refresh/refreshVersion/offerRelaunch) come from hooks.

import { getApp } from "./app.js";
import { shared, hooks, invalidateStackCaches } from "./state.js";
import { el, sectionTitle, button } from "../ui/layout.js";
import { appendConsole, consoleWrite } from "./console.js";

let opPollTimer = null;

// startOp launches a streamed operation and lands the user on the Update
// tab's reload-safe progress panel.
export function startOp(kind, label, trigger) {
  if (shared.op && shared.op.running) return;
  // Carry the previous run's log forward with a separator (the backend does the
  // same) so a new workflow doesn't blank what you were reading.
  const prior = (shared.op && shared.op.lines) ? shared.op.lines.slice() : [];
  const lines = prior.length ? prior.concat(["", `──────── ${label} ────────`, "Starting…"])
                             : [`──────── ${label} ────────`, "Starting…"];
  shared.op = { kind, label, running: true, ok: false, lines }; // optimistic
  hooks.navigate("update"); // renders the panel + disables the action buttons
  try { const p = trigger(); if (p && p.catch) p.catch(() => {}); } catch (_) {}
  // The backend registers the op synchronously; give the IPC a beat, then poll.
  setTimeout(startOpPoll, 450);
}

export function startOpPoll() {
  stopOpPoll();
  let polls = 0;
  const tick = async () => {
    polls++;
    let cur = null;
    try { cur = await getApp().OpStatus(); } catch (_) {}
    if (cur) { shared.op = cur; renderOp(); }
    if (cur && !cur.running) { opPollTimer = null; onOpDone(cur); return; }
    if (!cur && polls > 8) { opPollTimer = null; return; } // backend never registered
    opPollTimer = setTimeout(tick, 1000);
  };
  tick();
}
export function stopOpPoll() { if (opPollTimer) { clearTimeout(opPollTimer); opPollTimer = null; } }

function onOpDone(cur) {
  // Re-render the Update tab (re-enables buttons, repaints git state).
  if (shared.currentView === "update") hooks.navigate("update");
  hooks.refresh();
  if (cur && cur.kind === "update") { hooks.refreshVersion(); if (cur.ok) hooks.offerRelaunch(); }
}

// recoverOp re-attaches to an operation still running in the backend after a
// webview reload — the fix for "the log cleared and I don't know what's happening".
// Rebuild/pull/update recover into the Update tab's op panel; the streamed-console
// journeys (reset/bootstrap/smoke) replay their durable tail into the session
// transcript and land on Setup, where their console lives.
export async function recoverOp() {
  let cur = null;
  try { cur = await getApp().OpStatus(); } catch (_) {}
  if (!cur) return;
  shared.op = cur;
  if (!cur.running) return;
  if (cur.kind === "reset" || cur.kind === "bootstrap" || cur.kind === "smoke") {
    consoleWrite((cur.lines || []).join("\n"), true);
    hooks.navigate("reset");
    watchConsoleOp();
    return;
  }
  hooks.navigate("update"); startOpPoll();
}

// watchConsoleOp polls OpStatus for the completion edge of a recovered
// console-streamed op. Live lines keep arriving via the Wails events (the
// subscriptions at boot are app-wide); only the final done/failed marker and
// the phase refresh need the poll — the original promise died with the reload.
let consoleOpTimer = null;
export function watchConsoleOp() {
  if (consoleOpTimer) return;
  const tick = async () => {
    let cur = null;
    try { cur = await getApp().OpStatus(); } catch (_) {}
    if (cur && cur.running) { consoleOpTimer = setTimeout(tick, 2000); return; }
    consoleOpTimer = null;
    if (cur) appendConsole("[" + cur.label + (cur.ok ? " — done]" : " — failed]"));
    invalidateStackCaches();
    hooks.refresh();
  };
  consoleOpTimer = setTimeout(tick, 2000);
}

// opPanel builds the reload-safe progress panel (Update tab). Built once;
// renderOp updates the pieces in place (no per-poll innerHTML churn — that
// re-layout pressure was a cause of the webview recycling).
export function opPanel() {
  const wrap = el("div", "card section-card output-card");
  wrap.appendChild(sectionTitle("Output", "Pull and rebuild progress"));
  const inner = el("div"); inner.id = "op-panel";
  const head = el("div", "op-head");
  const actions = el("div", "op-actions");
  const pre = el("pre", "console output-console");
  inner.appendChild(head); inner.appendChild(actions); inner.appendChild(pre);
  wrap.appendChild(inner);
  renderOp();
  return wrap;
}

export function renderOp() {
  const host = document.getElementById("op-panel");
  if (!host) return;
  const head = host.querySelector(".op-head");
  const actions = host.querySelector(".op-actions");
  const pre = host.querySelector("pre");
  if (!head || !pre) return;

  const op = shared.op;
  if (!op) head.innerHTML = `<span class="op-idle">Output</span>`;
  else if (op.running) head.innerHTML = `<span class="spinner"></span><b>${op.label}…</b><span class="op-hint">running — safe to leave; it finishes on its own</span>`;
  else if (op.ok) head.innerHTML = `<span class="dot ok"></span><b>${op.label} — complete</b>`;
  else head.innerHTML = `<span class="dot bad"></span><b>${op.label} — failed</b>`;

  // "Open full log" → the complete on-disk record (never truncated/dropped).
  const wantLog = !!(op && op.log_path);
  if (actions) {
    const hasLog = !!actions.querySelector(".op-openlog");
    if (wantLog && !hasLog) {
      const b = button("Open full log ↗", false, () =>
        getApp().OpenLog().catch((e) => hooks.updateStatus("Could not open the log: " + e, "bad")));
      b.className = "update-sm op-openlog";
      actions.appendChild(b);
    } else if (!wantLog && hasLog) {
      actions.innerHTML = "";
    }
  }

  // Update the log text only when it changed; keep the user's scroll unless
  // they're already pinned to the bottom.
  const text = op && op.lines ? op.lines.join("\n") : "";
  if (pre.textContent !== text) {
    const atBottom = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 30;
    pre.textContent = text;
    if (atBottom) pre.scrollTop = pre.scrollHeight;
  }
}
