// views/overview.js — the Overview tab: an at-a-glance audit of the platform
// across three lenses (Activity / Generation Calls / Host), with the 5s
// auto-refresh liveness machinery. Migrated VERBATIM from the pre-refactor
// main.js lines 373-1761 (plus overviewTimer from line 43, panel from
// 820-829, and the backlog/census non-blocking caches from 1086-1105 /
// 1437-1455). Local copies of escHtml / withTimeout / parallelCall / fmtDur /
// fmtDurLong / fmtEta / fmtRate were deleted in favor of the shared modules;
// every call site is unchanged (parallelCall keeps its 12s default).
//
// Dropped (dead pre-refactor): loadPlatform, SNAPSHOT_STATS, workQueueStrip,
// upcomingStrip, healthStrip, loadActivity, spendBadge.
//
// CRITICAL preserved behaviors (inventory §9): the in-flight guards
// (genCallsBusy / overviewStatusBusy), the OVERVIEW_REFRESH_MS=5000 tick
// cadence (1/3/6), the hand-rolled non-blocking backlog (15s TTL) and
// platform-status (60s) caches, re-getElementById-after-await, dataset.ready
// keep-last-good, and atomic replaceChildren swaps.

import { getApp } from "../lib/app.js";
import { shared, hooks } from "../lib/state.js";
import { esc } from "../lib/dom.js";
import { fmtDur, fmtDurLong, fmtEta, fmtRate } from "../lib/fmt.js";
import { parallelCall } from "../lib/async.js";
import { isUnseeded, isSeededStack, sevClass, scheduleDockerRecheck, scheduleUnseededRecheck, gotoRoute } from "../lib/status.js";
import { el, sectionCard, sectionHint, button, planEl, safe, actionMenu } from "../ui/layout.js";
import { action } from "../lib/console.js";
import { skeleton, emptyState } from "../ui/components.js";

// Legacy card(title, body, subtitle) wrapper (pre-refactor arg order).
const card = (t, b, s) => sectionCard(t, s || null, b);

let overviewTimer = null; // 5s auto-refresh interval handle

let checksOpen = null; // null → default by phase (open when the machine isn't ready yet)

// The Overview is an at-a-glance audit of the platform across three lenses:
// Host (the machine + how hard the platform works it), Activity (what it's
// doing right now), and Platform (what exists and whether it's healthy).
function viewOverview(v) {
  const s = shared.lastStatus;
  if (!s) return;

  v.appendChild(overviewBar(s));

  // First-run: stack is healthy but the platform has no seed data yet.
  if (isUnseeded(s)) {
    v.appendChild(setupPlatformCard(s));
    scheduleUnseededRecheck();
    return;
  }

  // Close the loop: just after a successful seed the shell routes here and sets
  // seedWelcome, so the first thing a new user sees is how to actually get INTO
  // their platform — not just the ops dashboard. Shown until they act/dismiss.
  if (shared.seedWelcome && isSeededStack(s)) v.appendChild(seedCompleteCard());

  if ((s.plan || []).length) v.appendChild(card("What will happen", planEl(s.plan)));

  // Re-poll while Docker is cold-starting so the overview self-updates when ready.
  if (s.phase === "docker_starting") scheduleDockerRecheck();

  // Overview subtabs: Activity (default — behaviour + platform), Generation
  // Calls (live provider-call feed), Host (the machine). One lens at a time; the
  // auto-refresh repaints only the active tab's panels (they self-gate by id).
  v.appendChild(overviewSubtabs());
  const tabBody = el("div"); tabBody.id = "overview-tabbody";
  v.appendChild(tabBody);
  renderOverviewTab(s);

  startOverviewAutoRefresh(); // gentle live refresh of the active tab while this view is open
}

// setupPlatformCard — first-run CTA: Console Setup tab (primary) or platform wizard (secondary).
function setupPlatformCard(s) {
  const c = el("div", "card setup-card");
  const h = el("h2"); h.textContent = "Set up platform"; c.appendChild(h);
  const p = el("p", "setup-lead");
  p.textContent = "Docker and the LaborForge stack are running, but the database has not been seeded yet. Open Setup to pick a profile (Local dev recommended) and run a reset, or use the platform wizard for browser-only onboarding.";
  c.appendChild(p);
  if (s.setup_state) {
    const st = el("p", "hint");
    st.textContent = "Setup state: " + s.setup_state;
    c.appendChild(st);
  }
  const actions = el("div", "setup-actions");
  const primary = button("Open Setup →", true, () => hooks.navigate("setup"));
  primary.title = "Intent-driven install/reset in the Console";
  actions.appendChild(primary);
  const secondary = button("Platform wizard", false, () => gotoRoute("/"));
  secondary.title = "Browser setup wizard (admin account, provider, first ecosystem)";
  actions.appendChild(secondary);
  c.appendChild(actions);
  const note = el("p", "hint");
  note.textContent = "This view refreshes automatically while setup is in progress.";
  c.appendChild(note);
  return c;
}

// seedCompleteCard — first-LOGIN hand-off. Shown once, right after a successful
// seed routes the user here, so the last step of onboarding (actually getting
// INTO the platform) is signposted instead of buried under the ops dashboard.
function seedCompleteCard() {
  const c = el("div", "card setup-card seed-complete");
  const h = el("h2"); h.textContent = "Setup complete — you're ready to go"; c.appendChild(h);
  const p = el("p", "setup-lead");
  p.textContent = "Your LaborForge platform is seeded and running. Open it to sign in and start using your agents and ecosystems.";
  c.appendChild(p);
  const actions = el("div", "setup-actions");
  const primary = button("Open your platform →", true, () => {
    shared.seedWelcome = false;
    gotoRoute("/console/launch?as=superadmin");
  });
  primary.title = "Sign in with Superadmin access";
  actions.appendChild(primary);
  const browser = button("Open in browser", false, () => {
    shared.seedWelcome = false;
    gotoRoute("/");
  });
  browser.title = "Open the platform in your default browser";
  actions.appendChild(browser);
  const dismiss = button("Dismiss", false, () => {
    shared.seedWelcome = false;
    hooks.navigate("overview");
  });
  actions.appendChild(dismiss);
  c.appendChild(actions);
  return c;
}

// Overview subtabs ------------------------------------------------------------
const OVERVIEW_TABS = [
  { key: "activity", label: "Activity" },
  { key: "calls", label: "Generation Calls" },
  { key: "host", label: "Host" },
];
let overviewTab = "activity";

// overviewSubtabs renders the lens switcher. Switching repaints only the tab
// body (#overview-tabbody); the bar, controls, and live timer stay put, and the
// new tab's loaders are kicked immediately.
function overviewSubtabs() {
  const bar = el("div", "subtabs");
  for (const t of OVERVIEW_TABS) {
    const b = el("button", "subtab" + (overviewTab === t.key ? " active" : ""));
    b.textContent = t.label;
    b.addEventListener("click", () => {
      if (overviewTab === t.key) return;
      overviewTab = t.key;
      for (const child of bar.children) child.classList.remove("active");
      b.classList.add("active");
      renderOverviewTab(shared.lastStatus);
    });
    bar.appendChild(b);
  }
  return bar;
}

// renderOverviewTab paints the active lens into #overview-tabbody. Panel loaders
// repaint in place by element id, so the auto-refresh tick naturally only
// touches whichever tab is currently mounted.
function renderOverviewTab(s) {
  const body = document.getElementById("overview-tabbody");
  if (!body) return;
  body.innerHTML = "";
  const live = isSeededStack(s);
  if (overviewTab === "calls") {
    body.appendChild(panel("calls-body", "Generation Calls", "live provider calls — newest at top",
      live ? skeleton({ lines: 4 }) : emptyState("Start the stack to see generation calls.")));
    if (live) loadGenerationCalls();
  } else if (overviewTab === "host") {
    body.appendChild(hostCard(s)); // self-loads its hardware/load panels (host-scoped)
  } else {
    body.appendChild(panel("activity-body", "Status", "health, queues, activity, and platform inventory",
      live ? skeleton({ lines: 4 }) : emptyState("Start the stack to see live status.")));
    if (live) loadOverviewStatus();
  }
}

// loadGenerationCalls renders the live provider-call feed: one card per recent
// call (newest first) across every modality. Active (in-flight) calls show a
// spinner and sit at the top; finished calls show ✓/✗ with tokens, duration,
// and — when cost visibility is on — cost. Atomic swap, no flash between polls.
const CALL_MODALITY_ICON = {
  llm: "💬", embedding: "🔗", tts: "🔊", stt: "🎙", image_gen: "🖼",
  image_analysis: "👁", video_gen: "🎬",
};
// Expand state persists across the 5s auto-refresh repaint (the whole list is
// rebuilt every tick): which call ids are expanded, and their fetched trace
// data (so re-expanding after a repaint doesn't refetch, and a fetch in flight
// isn't duplicated by two ticks landing close together).
const expandedCalls = new Set();
const traceCache = new Map(); // call id -> TraceView | "loading" | "error"

// In-flight guard + parallel fetch — same pattern as the Activity loader, so a
// slow tick can't stack passes and saturate the API.
let genCallsBusy = false;
async function loadGenerationCalls() {
  const app = getApp();
  if (!app || !app.GenerationCalls || !document.getElementById("calls-body")) return;
  if (genCallsBusy) return;
  genCallsBusy = true;
  try {
    await loadGenerationCallsInner(app);
  } catch (e) {
    const body = document.getElementById("calls-body");
    if (body && !body.dataset.ready) body.textContent = "Feed error: " + e;
  } finally {
    genCallsBusy = false;
  }
}

async function loadGenerationCallsInner(app) {
  const call = parallelCall; // timeout-guarded so a hung call can't stick "Loading…"
  // Fetch the feed alongside the queue/throughput context so the tab answers
  // "how backed up is the work driving these calls" without a tab switch.
  const [feed, t, wq] = await Promise.all([
    call(() => app.GenerationCalls()),
    call(app.Throughput && (() => app.Throughput())),
    call(app.WorkQueue && (() => app.WorkQueue())),
  ]);
  const bl = getBacklogCached(app); // non-blocking — the audit shell is heavy
  const body = document.getElementById("calls-body");
  if (!body) return;
  if (!feed || !Array.isArray(feed.calls)) {
    if (!body.dataset.ready) body.textContent = "Feed loads once the API is up.";
    return;
  }

  const frag = document.createDocumentFragment();
  const strip = genCallsMetrics(t, wq, bl, feed);
  if (strip) frag.appendChild(strip);

  if (!feed.calls.length) {
    const p = el("p", "hint"); p.textContent = "No recent generation calls.";
    frag.appendChild(p);
    body.replaceChildren(frag); body.dataset.ready = "1"; return;
  }
  const list = el("div", "call-list");
  for (const c of feed.calls) {
    const cls = c.active ? "active" : (c.status === "failed" ? "failed" : "done");
    const cardEl = el("div", "call-card " + cls);
    const ico = CALL_MODALITY_ICON[c.modality] || "•";
    const status = c.active
      ? `<span class="spinner"></span>`
      : (c.status === "failed" ? `<span class="call-x">✗</span>` : `<span class="call-ok">✓</span>`);
    // Token display: prefer input/output split (LLM calls); fall back to total (embeddings etc.)
    const bits = [];
    if (c.inputTokens != null && c.outputTokens != null) {
      bits.push(`${c.inputTokens}↑ ${c.outputTokens}↓`);
    } else if (c.totalTokens != null) {
      bits.push(`${c.totalTokens} tok`);
    }
    if (c.durationMs != null) bits.push(fmtDur(c.durationMs));
    if (feed.costVisible && c.costUsd != null) bits.push(`$${Number(c.costUsd).toFixed(4)}`);
    // Model/provider ids are DB-defined — escape like every other field here.
    const title = esc(c.model || c.provider || c.modality || "call");
    // Subtitle: modality + provider when present
    const sub = [esc(c.modality || "")];
    if (c.provider) sub.push(esc(c.provider));
    // Context row: ecosystem › agent name + context-type hint
    const ctxParts = [];
    if (c.ecosystem) ctxParts.push(esc(c.ecosystem.name));
    if (c.agent) ctxParts.push(`› ${esc(c.agent.name)}`);
    let ctxType = "";
    if (c.conversationSlug) ctxType = "conversation";
    else if (c.workflowSlug) ctxType = c.workflowName ? esc(c.workflowName) : "workflow";
    else if (c.operation) ctxType = esc(c.operation);
    if (ctxType) ctxParts.push(`<span class="call-ctx-type">${ctxType}</span>`);
    const ctxRow = ctxParts.length ? `<span class="call-ctx">${ctxParts.join(" ")}</span>` : "";
    // Deep-link: most specific routable entity in priority order
    let deepLink = "";
    if (c.ecosystem) {
      const es = c.ecosystem.slug;
      if (c.agent) deepLink = `/ecosystem/${es}/agent/${c.agent.slug}`;
      else if (c.conversationSlug) deepLink = `/ecosystem/${es}/conversation/${c.conversationSlug}`;
      else if (c.workflowSlug) deepLink = `/ecosystem/${es}/workflows/${c.workflowSlug}`;
      else deepLink = `/ecosystem/${es}`;
    }
    const navBtn = deepLink ? `<button class="call-nav" data-link="${esc(deepLink)}">Open ↗</button>` : "";
    // Error row: only on failed calls with a message; capped to avoid blowing up card height
    const rawErr = (c.status === "failed" && c.errorMessage) ? c.errorMessage : "";
    const errMsg = rawErr.length > 120 ? rawErr.slice(0, 120) + "…" : rawErr;
    const errRow = errMsg ? `<span class="call-error">${esc(errMsg)}</span>` : "";
    // Expand toggle: only calls with a trace_id have anything to expand — a
    // background/non-conversational call (no saved message) has no turn to show.
    const expandBtn = c.traceId
      ? `<button class="call-expand" data-call="${c.id}">${expandedCalls.has(c.id) ? "▾" : "▸"}</button>`
      : "";
    cardEl.innerHTML =
      `<span class="call-ico">${ico}</span>` +
      `<span class="call-main"><b>${title}</b><em>${sub.join(" · ")}</em>${ctxRow}${errRow}</span>` +
      `<span class="call-meta">${bits.join(" · ")}</span>` +
      `<span class="call-status">${status}</span>` +
      expandBtn +
      navBtn;
    list.appendChild(cardEl);
    if (c.traceId && expandedCalls.has(c.id)) {
      list.appendChild(traceDetailEl(c));
    }
  }
  // Navigate button: open entity in a superadmin session via the launch pipeline
  // (delegated so it also catches links inside expanded trace detail rows).
  list.addEventListener("click", (e) => {
    const navBtn2 = e.target.closest(".call-nav");
    if (navBtn2 && navBtn2.dataset.link) {
      gotoRoute("/console/launch?as=superadmin&then=" + encodeURIComponent(navBtn2.dataset.link));
      return;
    }
    const toggle = e.target.closest(".call-expand");
    if (toggle) {
      const id = Number(toggle.dataset.call);
      if (expandedCalls.has(id)) expandedCalls.delete(id);
      else {
        expandedCalls.add(id);
        if (!traceCache.has(id)) fetchTrace(id);
      }
      loadGenerationCalls(); // repaint from the current (cached) feed data
    }
  });
  frag.appendChild(list);
  body.replaceChildren(frag);
  body.dataset.ready = "1";
}

// fetchTrace loads one call's trace expansion and repaints once it lands.
// Errors are cached too (as a message) so a dead API doesn't retry every tick.
async function fetchTrace(callId) {
  traceCache.set(callId, "loading");
  const app = getApp();
  try {
    const trace = await app.GenerationCallTrace(callId);
    traceCache.set(callId, trace || { toolCalls: [], relatedCalls: [] });
  } catch (e) {
    traceCache.set(callId, { error: String(e) });
  }
  if (expandedCalls.has(callId)) loadGenerationCalls();
}

// traceDetailEl renders one call's expanded turn: its tool calls and sibling
// provider calls, each a clickable link via the same superadmin-launch
// deep-link the card's own "Open ↗" button uses.
function traceDetailEl(c) {
  const wrap = el("div", "call-trace");
  const state = traceCache.get(c.id);
  if (!state || state === "loading") {
    wrap.innerHTML = `<span class="hint">Loading turn…</span>`;
    return wrap;
  }
  if (state.error) {
    wrap.innerHTML = `<span class="hint">Could not load: ${esc(state.error)}</span>`;
    return wrap;
  }
  const rows = [];
  for (const t of state.toolCalls || []) {
    const link = t.ecosystem
      ? (t.conversationSlug
          ? `/ecosystem/${t.ecosystem.slug}/conversation/${t.conversationSlug}`
          : t.agent ? `/ecosystem/${t.ecosystem.slug}/agent/${t.agent.slug}` : `/ecosystem/${t.ecosystem.slug}`)
      : "";
    const mark = t.success ? `<span class="call-ok">✓</span>` : `<span class="call-x">✗</span>`;
    const dur = t.durationMs != null ? ` · ${fmtDur(t.durationMs)}` : "";
    const who = t.agent ? ` · ${esc(t.agent.name)}` : "";
    rows.push(
      `<div class="call-trace-row">${mark}<span class="call-trace-label">🔧 ${esc(t.toolName)}${dur}${who}</span>` +
      (link ? `<button class="call-nav" data-link="${esc(link)}">Open ↗</button>` : "") + `</div>`
    );
  }
  for (const r of state.relatedCalls || []) {
    const ico = CALL_MODALITY_ICON[r.modality] || "•";
    const link = r.agent && r.ecosystem ? `/ecosystem/${r.ecosystem.slug}/agent/${r.agent.slug}`
      : r.ecosystem ? `/ecosystem/${r.ecosystem.slug}` : "";
    const mark = r.status === "failed" ? `<span class="call-x">✗</span>` : `<span class="call-ok">✓</span>`;
    const who = r.agent ? ` · ${esc(r.agent.name)}` : "";
    rows.push(
      `<div class="call-trace-row">${mark}<span class="call-trace-label">${ico} ${esc(r.model || r.provider || r.modality)}${who}</span>` +
      (link ? `<button class="call-nav" data-link="${esc(link)}">Open ↗</button>` : "") + `</div>`
    );
  }
  wrap.innerHTML = rows.length ? rows.join("") : `<span class="hint">Nothing else in this turn.</span>`;
  return wrap;
}

// genMetricTile / genCallsMetrics — the compact context strip above the call
// feed: live throughput + how backed-up the queue and scheduler are, so this tab
// shows the WORK behind the calls, not just the calls.
function genMetricTile(value, label, sev) {
  const t = el("div", "gen-metric " + (sev || ""));
  t.innerHTML = `<b>${value}</b><span>${label}</span>`;
  return t;
}
function genCallsMetrics(t, wq, bl, feed) {
  const tiles = [];
  const push = (val, label, sev) => tiles.push(genMetricTile(val, label, sev));

  const activeCalls = (feed.calls || []).filter((c) => c.active).length;
  if (t) {
    const tok = Number(t.tokens_per_sec) || 0;
    push(fmtRate(tok), "tok/s", tok > 0.05 ? "ok" : "");
    const win = Number(t.window_seconds) || 300;
    const cps = win > 0 ? (Number(t.samples) || 0) / win : 0;
    push(fmtRate(cps), "calls/s");
    const cpm = Number(t.cost_per_min) || 0;
    if (cpm > 0) push("$" + (cpm < 0.01 ? cpm.toFixed(4) : cpm.toFixed(2)), "/min");
  }
  push(activeCalls, "generating", activeCalls > 0 ? "info" : "");

  if (wq && wq.available) {
    push(wq.pending || 0, "in flight", (wq.pending || 0) > 0 ? "info" : "");
    const drain = wq.pending <= 0 ? "clear" : (wq.eta_minutes == null ? "stalled" : fmtEta(wq.eta_minutes));
    push(drain, "drain ETA", wq.pending > 0 && wq.eta_minutes == null ? "warn" : "");
    push(wq.completed_last_hour || 0, "done/1h");
  }
  if (bl) {
    push(bl.due_now || 0, "due now", (bl.due_now || 0) > 0 ? "info" : "");
    push(bl.scheduled || 0, "scheduled");
    if (bl.paused_count) push(bl.paused_count, "paused", "warn");
  }
  if (!tiles.length) return null;

  const wrap = el("div", "gen-metrics");
  // Explain a non-draining scheduled backlog: pause, convergence, OR the block
  // map gating autonomous_tasks (the case a mode-only check misses).
  const gr = autonomyGateReason(bl);
  if (gr && (bl.due_now || 0) > 0) {
    const note = el("div", "gen-metrics-note");
    note.textContent = gr.text + " Interactive calls still run.";
    wrap.appendChild(note);
  }
  const row = el("div", "gen-metrics-row");
  for (const tl of tiles) row.appendChild(tl);
  wrap.appendChild(row);
  return wrap;
}

// --- Overview liveness ---------------------------------------------------
// A manual Refresh plus a gentle auto-refresh of the live panels. Each panel
// loader (loadHostStats / loadHostLoad / loadOverviewStatus) fetches fresh and
// repaints in place by element id, so re-invoking them is a no-flicker "run
// another snapshot". The interval is torn down on every view switch (the
// router calls this view's teardown), so it never runs for a hidden view.
// Snapshot()/HostStats() are live reads (no backend cache) — refreshing is
// just calling them again.
const OVERVIEW_REFRESH_MS = 5000;

// overviewBar — the Overview's command bar. Left: liveness/freshness. Right:
// (1) a conditional fix slot (#ob-fix) that the Activity status pass repaints
// with the top remedies for whatever is currently wrong, (2) a persistent
// Actions menu whose sections are built fresh on every open (all fixes +
// routine utilities + shortcuts), (3) Refresh. Benchmark moved to
// Configure → Performance, where it grew configuration.
function overviewBar(s) {
  const bar = el("div", "overview-bar");
  const left = el("div", "ob-left");
  left.innerHTML = `<span class="live-dot${s.docker_running ? " on" : ""}"></span>`;
  const fresh = el("span", "ob-fresh"); fresh.id = "overview-fresh";
  fresh.textContent = s.docker_running ? "Live" : "Stack down";
  left.appendChild(fresh);
  bar.appendChild(left);

  const fix = el("span", "ob-fix"); fix.id = "ob-fix";
  bar.appendChild(fix);

  bar.appendChild(actionMenu("Actions", buildActionSections));

  const btn = button("Refresh", false, () => hooks.refresh());
  btn.classList.add("ob-refresh");
  bar.appendChild(btn);
  return bar;
}

// deriveFixActions — map the live verdict inputs to concrete remedies. Each
// action names WHY it's offered (hint) and what it runs; destructive ones set
// `confirm`. Severity orders them (bad first) — the inline slot shows the top
// two, the Actions menu lists them all.
function deriveFixActions(t, svc, bl, wq, ollamaAlive) {
  const app = getApp();
  if (!app) return [];
  const fixes = [];

  // Host model engine dead on a running stack: the lifecycle phase can't see
  // this (it derives from Docker + the platform API only), so a stopped
  // Ollama used to be invisible — agents stall, memory misses, empty replies
  // (recorded fresh-install wall). `false` means the probe definitively
  // failed; a timed-out probe arrives as null and offers nothing.
  if (ollamaAlive === false && isSeededStack(shared.lastStatus || {})) {
    fixes.push({
      id: "ollama", label: "Restart Ollama", sev: "bad",
      hint: "Local model engine unreachable (127.0.0.1:11434) — local-first stacks stall without it. Restarts the host Ollama process.",
      run: async () => {
        if (app.RestartOllama) { await app.RestartOllama(); return "Ollama restart requested — give it a few seconds"; }
        return "Start Ollama on the host (ollama serve), then Refresh";
      },
    });
  }

  const down = ((svc && svc.down) || []).length;
  const unhealthy = ((svc && svc.unhealthy) || []).length;
  if (down + unhealthy > 0 && app.RestartStack) {
    fixes.push({
      id: "restart", label: "Restart stack", sev: "bad",
      hint: `${down + unhealthy} service(s) down or failing health checks — restart the containers`,
      confirm: "Restart the whole stack now? In-flight work will be interrupted.",
      run: () => app.RestartStack(),
    });
  }

  const deg = t && t.health ? (t.health.degraded_total || 0) : 0;
  const stalled = !!(wq && wq.available && wq.pending > 0 && wq.eta_minutes == null);
  if ((deg > 0 || stalled) && app.RecoverDegradations) {
    fixes.push({
      id: "recover", label: "Recover", sev: "warn",
      hint: deg > 0
        ? `${deg} degraded entit${deg === 1 ? "y" : "ies"} — probe providers and re-enable what recovered`
        : "Queue is stalled — probe providers/workers and reconcile activity pauses",
      run: async () => {
        const r = await app.RecoverDegradations();
        return (r && (r.summary || r.message)) || "Recovery pass complete";
      },
    });
  }

  const gate = (bl && bl.gate) || {};
  const autoBlocked = (gate.mode || "").toLowerCase() === "paused"
    || (Array.isArray(gate.blocked) && gate.blocked.includes("autonomous_tasks"));
  if (autoBlocked && app.AutonomyResume) {
    fixes.push({
      id: "resume", label: "Resume autonomy", sev: "warn",
      hint: "Autonomous work is gated — scheduled agent work won't fire until resumed",
      run: () => app.AutonomyResume(),
    });
  }

  const conv = (bl && bl.convergence) || {};
  if (conv.gating && app.Converge) {
    fixes.push({
      id: "converge", label: "Converge", sev: "warn",
      hint: `Launch convergence is gating (${conv.phase || "in progress"}) — advance it`,
      run: () => app.Converge(false),
    });
  }

  fixes.sort((a, b) => (a.sev === "bad" ? 0 : 1) - (b.sev === "bad" ? 0 : 1));
  return fixes;
}

// currentFixes carries the latest derivation so the Actions menu (built on
// open) lists the same remedies the inline slot shows.
let currentFixes = [];

function renderFixActions(t, svc, bl, wq) {
  currentFixes = deriveFixActions(t, svc, bl, wq);
  const slot = document.getElementById("ob-fix");
  if (!slot) return;
  slot.replaceChildren();
  for (const f of currentFixes.slice(0, 2)) {
    const b = button(f.label, false, function () { runFix(this, f); });
    b.classList.add("ob-fixbtn", f.sev || "warn");
    b.title = f.hint;
    slot.appendChild(b);
  }
}

// runFix executes one remedy with inline busy state and reports the outcome on
// the freshness label, then refreshes so the fix slot re-derives from reality.
async function runFix(btn, f) {
  if (f.confirm && !window.confirm(f.confirm)) return;
  const fresh = document.getElementById("overview-fresh");
  const label = btn ? btn.textContent : "";
  if (btn) { btn.disabled = true; btn.textContent = "Working…"; }
  if (fresh) fresh.textContent = f.label + "…";
  try {
    const out = await f.run();
    const msg = typeof out === "string" && out.trim() ? out.trim() : f.label + " — done";
    if (fresh) fresh.textContent = msg.length > 140 ? msg.slice(0, 137) + "…" : msg;
  } catch (e) {
    if (fresh) fresh.textContent = f.label + " failed: " + e;
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = label; }
    setTimeout(() => hooks.refresh(), 1200);
  }
}

// buildActionSections — the persistent Actions menu, built fresh on every
// open: current fixes (with reasons), routine utilities, and shortcuts.
function buildActionSections() {
  const app = getApp();
  const s = shared.lastStatus || {};
  const sections = [];

  if (currentFixes.length) {
    sections.push({
      title: "Fix",
      items: currentFixes.map((f) => ({
        label: f.label, hint: f.hint, sev: f.sev,
        onClick: () => runFix(document.querySelector(".ob-fixbtn"), f),
      })),
    });
  }

  const routine = [];
  if (isSeededStack(s) && app && app.TriggerAutonomy) {
    routine.push({
      label: "⚡ Bump autonomy",
      hint: "Trigger a moment for every active agent right now",
      onClick: () => bumpPlatform(null),
    });
  }
  if (app && app.RunSmoke) {
    routine.push({
      label: "Run core smoke",
      hint: "Non-destructive health suite — streams into the console",
      onClick: () => action("Running core smoke suite", () => app.RunSmoke("core")),
    });
  }
  routine.push({ label: "Refresh status", hint: "Full re-read of stack + platform state", onClick: () => hooks.refresh() });
  sections.push({ title: "Routine", items: routine });

  sections.push({
    title: "Go to",
    items: [
      { label: "Health & recovery", onClick: () => hooks.navigate("health") },
      { label: "Logs", onClick: () => hooks.navigate("logs") },
      { label: "Benchmark (Performance)", onClick: () => hooks.navigate("performance") },
    ],
  });
  return sections;
}

// bumpPlatform fires a moment-of-autonomy for every active agent (the Overview
// "Bump" button). It reports the trigger count inline on the freshness label and
// lets the gentle panel auto-refresh reflect the rising activity; it deliberately
// does NOT call the full refresh() (that repaints the bar and would wipe the
// message).
async function bumpPlatform(btn) {
  const fresh = document.getElementById("overview-fresh");
  const label = btn.textContent;
  btn.disabled = true; btn.textContent = "Bumping…";
  if (fresh) fresh.textContent = "Triggering autonomy…";
  const r = await safe(() => getApp().TriggerAutonomy(), null);
  btn.disabled = false; btn.textContent = label;
  if (!fresh) return;
  if (r && r.success) {
    const skipped = r.skipped_paused ? `, ${r.skipped_paused} paused skipped` : "";
    fresh.textContent = `Bumped ${r.triggered} moment(s) · ${r.ecosystems} ecosystem(s)${skipped}`;
  } else {
    fresh.textContent = "Bump failed — is the stack up?";
  }
}

function stampFresh() {
  const f = document.getElementById("overview-fresh");
  if (f) f.textContent = "Updated " + new Date().toLocaleTimeString();
}

function stopOverviewAutoRefresh() {
  if (overviewTimer) { clearInterval(overviewTimer); overviewTimer = null; }
}

function startOverviewAutoRefresh() {
  stopOverviewAutoRefresh();
  if (!(shared.lastStatus && shared.lastStatus.docker_running)) return;
  let tick = 0;
  stampFresh();
  overviewTimer = setInterval(async () => {
    if (shared.currentView !== "overview") { stopOverviewAutoRefresh(); return; }
    tick++;
    // Activity is a cheap HTTP read and the genuinely second-to-second metric, so
    // it refreshes every tick. The host telemetry shells out (nvidia-smi / docker)
    // and repaints whole panels, so it refreshes on a gentler cadence to avoid
    // layout churn: hardware + stack load every 3rd tick (~15s), platform counts +
    // a phase re-check every 6th (~30s). The panel loaders swap content atomically
    // and keep the last good values on a transient failure, so refreshes don't
    // flash or jump the page height.
    if (document.getElementById("activity-body")) loadOverviewStatus();
    if (document.getElementById("calls-body")) loadGenerationCalls();
    if (tick % 3 === 0) {
      if (document.getElementById("host-hardware")) loadHostStats();
      if (document.getElementById("host-load")) loadHostLoad();
    }
    if (tick % 6 === 0) {
      const app = getApp();
      if (app && app.Status) {
        try {
          const st = await app.Status();
          // Re-check AFTER the await: under load Status() can take seconds, and a
          // tick that started on Overview must never act once the user has left —
          // acting here yanked navigation back to Overview (bug found live 2026-07-02;
          // the pre-refactor code had the same race, made stickier by navigate()).
          if (shared.currentView !== "overview") { stopOverviewAutoRefresh(); return; }
          if (st && (!shared.lastStatus || st.phase !== shared.lastStatus.phase)) {
            shared.lastStatus = st; hooks.navigate("overview"); return; // re-render restarts the timer
          }
          if (st) shared.lastStatus = st;
        } catch (_) { /* transient — keep the last good view */ }
      }
    }
    stampFresh();
  }, OVERVIEW_REFRESH_MS);
}

// panel builds a titled card with a subtitle and a body div addressed by id.
// (title/sub are caller literals — trusted copy; placeholder is trusted
// component markup: skeleton()/emptyState() output.)
function panel(bodyId, title, sub, placeholder) {
  const c = el("div", "card");
  const h = el("div", "panel-head");
  h.innerHTML = `<h2>${title}</h2><span>${sub}</span>`;
  c.appendChild(h);
  const body = el("div"); body.id = bodyId;
  if (placeholder) body.innerHTML = placeholder;
  c.appendChild(body);
  return c;
}

// System checks — a collapsible technical readout (reading vs. threshold per
// requirement). Collapsed to a one-line summary once the stack is active, since
// the machine is clearly already capable; expanded when setup still matters.
// hostCard — the "Host" audit lens: live hardware telemetry for the whole
// machine (CPU/GPU/RAM/disk — always available, even with Docker down), the
// stack's own Docker load when it's up, and the collapsible readiness checks.
function hostCard(s) {
  const c = el("div", "card");
  const h = el("div", "panel-head");
  h.innerHTML = `<h2>Host</h2><span>this machine — live hardware, load, and readiness</span>`;
  c.appendChild(h);

  // Host hardware (gopsutil + nvidia-smi) — independent of Docker, so it renders
  // even when the stack is down.
  const hw = el("div", "host-hardware"); hw.id = "host-hardware";
  hw.innerHTML = skeleton({ lines: 4 });
  c.appendChild(hw);
  loadHostStats();

  // What the LaborForge stack itself is consuming (Docker) — only when up.
  if (s.docker_running) {
    const sh = el("div", "stat-group-head subtle");
    sh.innerHTML = `<b>LaborForge stack</b><span>what the containers are using</span>`;
    c.appendChild(sh);
    const load = el("div", "host-load"); load.id = "host-load";
    load.innerHTML = skeleton({ lines: 2 });
    c.appendChild(load);
    loadHostLoad();
  }

  const checks = s.preflight || [];
  if (checks.length) {
    const sum = checksSummary(checks);
    const stackActive = s.docker_running && (s.phase === "ready" || s.phase === "degraded");
    let open = checksOpen === null ? !stackActive : checksOpen;
    const head = el("button", "collapse-head sys-head");
    const renderHead = () => head.innerHTML =
      `<span class="dot ${sum.sev}"></span><span class="sys-title">System checks</span>` +
      `<span class="sys-sum">${sum.text}</span><span class="chev">${open ? "▾" : "▸"}</span>`;
    renderHead();
    const holder = el("div"); // self-contained toggle target — no full re-render
    if (open) holder.appendChild(checksReadout(checks));
    head.onclick = () => {
      open = !open; checksOpen = open;
      holder.innerHTML = "";
      if (open) holder.appendChild(checksReadout(checks));
      renderHead();
    };
    c.appendChild(head);
    c.appendChild(holder);
  }
  return c;
}

async function loadHostLoad() {
  const app = getApp();
  const host = document.getElementById("host-load");
  if (!app || !host || !app.Resources) return;
  let r;
  // On a refresh failure, keep the last good bars rather than blanking the panel.
  try { r = await app.Resources(); } catch (_) { if (!host.dataset.ready) host.textContent = "Live load unavailable."; return; }
  if (!r || !r.containers) { if (!host.dataset.ready) host.textContent = "No running containers."; return; }
  const cpuCap = (r.cpu_cores || 1) * 100;
  const cpuPct = Math.min(100, Math.round((r.cpu_percent / cpuCap) * 100));
  const memPct = r.mem_limit_gb ? Math.min(100, Math.round((r.mem_used_gb / r.mem_limit_gb) * 100)) : 0;
  const frag = document.createDocumentFragment();
  frag.appendChild(loadBar("CPU", cpuPct, `${cpuPct}% · ${r.cpu_percent.toFixed(0)} of ${cpuCap} (${r.cpu_cores} cores)`));
  frag.appendChild(loadBar("Memory", memPct, `${memPct}% · ${r.mem_used_gb.toFixed(1)} of ${r.mem_limit_gb.toFixed(0)} GB`));
  host.replaceChildren(frag); // atomic swap — no empty flash between refreshes
  host.dataset.ready = "1";
}

function loadBar(label, pct, detail) {
  const row = el("div", "load-row");
  const sev = pct >= 85 ? "hot" : pct >= 60 ? "warm" : "";
  row.innerHTML =
    `<span class="load-label">${label}</span>` +
    `<span class="load-track"><i class="${sev}" style="width:${Math.max(0, Math.min(100, pct))}%"></i></span>` +
    `<span class="load-detail">${detail}</span>`;
  return row;
}

// loadHostStats renders whole-machine hardware telemetry (CPU / GPU / Memory /
// Disk) from app.HostStats() — host-scoped, so it works even when Docker is down.
async function loadHostStats() {
  const app = getApp();
  const host = document.getElementById("host-hardware");
  if (!app || !host || !app.HostStats) { if (host && !host.dataset.ready) host.textContent = ""; return; }
  let h;
  // On a refresh failure, keep the last good readout instead of blanking it —
  // a single slow/failed poll shouldn't make the whole panel disappear.
  try { h = await app.HostStats(); } catch (_) { if (!host.dataset.ready) host.textContent = "Hardware telemetry unavailable."; return; }
  if (!h) { if (!host.dataset.ready) host.textContent = "No telemetry."; return; }

  // Build the whole readout off-DOM, then swap it in atomically so the panel
  // never flashes empty (and its height never jumps) mid-refresh.
  const frag = document.createDocumentFragment();

  // CPU
  const cpu = statGroup("CPU", h.cpu_model || "");
  cpu.appendChild(loadBar("Usage", Math.round(h.cpu_percent), `${(h.cpu_percent || 0).toFixed(0)}%`));
  const cpuMeta = [];
  if (h.cpu_cores) cpuMeta.push(`${h.cpu_cores} cores`);
  if (h.cpu_mhz) cpuMeta.push(`${(h.cpu_mhz / 1000).toFixed(2)} GHz`);
  if (cpuMeta.length) cpu.appendChild(metaRow(cpuMeta.join(" · ")));
  frag.appendChild(cpu);

  // GPU(s) — NVIDIA via nvidia-smi; absent on machines without it.
  for (const g of (h.gpus || [])) {
    const grp = statGroup("GPU", g.name || "");
    grp.appendChild(loadBar("Usage", Math.round(g.util_percent), `${(g.util_percent || 0).toFixed(0)}%`));
    if (g.mem_total_mb) {
      const vpct = Math.round((g.mem_used_mb / g.mem_total_mb) * 100);
      grp.appendChild(loadBar("VRAM", vpct, `${(g.mem_used_mb / 1024).toFixed(1)} / ${(g.mem_total_mb / 1024).toFixed(1)} GB`));
    }
    const gm = [];
    if (g.temp_c) gm.push(`${g.temp_c.toFixed(0)}°C`);
    if (g.power_w) gm.push(`${g.power_w.toFixed(0)} W`);
    if (gm.length) grp.appendChild(metaRow(gm.join(" · ")));
    frag.appendChild(grp);
  }

  // Memory (host RAM)
  if (h.mem_total_gb) {
    const grp = statGroup("Memory", "");
    grp.appendChild(loadBar("RAM", Math.round(h.mem_percent), `${h.mem_used_gb.toFixed(1)} / ${h.mem_total_gb.toFixed(1)} GB`));
    frag.appendChild(grp);
  }

  // Disk (the volume the platform lives on)
  if (h.disk_total_gb) {
    const grp = statGroup("Disk", "");
    grp.appendChild(loadBar("Storage", Math.round(h.disk_percent), `${h.disk_used_gb.toFixed(0)} / ${h.disk_total_gb.toFixed(0)} GB`));
    frag.appendChild(grp);
  }

  host.replaceChildren(frag); // atomic swap
  host.dataset.ready = "1";
}

function statGroup(title, sub) {
  const g = el("div", "stat-group");
  const head = el("div", "stat-group-head");
  // sub is host-derived data (cpu_model / GPU name) — escape it.
  head.innerHTML = `<b>${title}</b>` + (sub ? `<span>${esc(sub)}</span>` : "");
  g.appendChild(head);
  return g;
}
function metaRow(text) {
  const r = el("div", "stat-meta");
  r.textContent = text;
  return r;
}

function checksSummary(checks) {
  let warn = 0, block = 0;
  for (const c of checks) { if (c.severity === "block") block++; else if (c.severity === "warn") warn++; }
  const pass = checks.length - warn - block;
  const sev = block ? "bad" : warn ? "warn" : "ok";
  const extra = [block && `${block} blocking`, warn && `${warn} warning${warn > 1 ? "s" : ""}`].filter(Boolean).join(" · ");
  return { sev, text: extra ? `${pass}/${checks.length} pass · ${extra}` : `${checks.length}/${checks.length} pass` };
}

function checksReadout(checks) {
  const wrap = el("div", "checks-readout");
  for (const c of checks) {
    const sev = sevClass(c.severity);
    const row = el("div", "creq " + sev);
    // name/value/want come from the Go preflight payload — escape them.
    row.innerHTML =
      `<span class="dot"></span>` +
      `<span class="creq-name">${esc(c.name)}</span>` +
      `<span class="creq-val">${esc(c.value || "")}</span>` +
      (c.want ? `<span class="creq-want">${esc(c.want)}</span>` : `<span></span>`);
    wrap.appendChild(row);
    if (c.severity !== "pass" && (c.fix || c.detail)) {
      const note = el("div", "creq-note " + sev);
      note.textContent = c.fix || c.detail;
      wrap.appendChild(note);
    }
  }
  return wrap;
}

function svcSev(svc) {
  if (svc.health === "unhealthy") return "bad";
  if (svc.state === "running") return svc.health === "starting" ? "warn" : "ok";
  if (svc.state === "created" || svc.state === "restarting" || svc.state === "paused") return "warn";
  return "bad"; // exited / dead
}
function svcLabel(svc) {
  return (svc.health && svc.state === "running") ? svc.health : svc.state;
}

function snapHead(label, badge) {
  const h = el("div", "snap-head");
  h.innerHTML = badge ? `${label} <span class="snap-count">${badge}</span>` : label;
  return h;
}

// Optional compose services that may legitimately be stopped (one-shot init, GPU/voice add-ons).
const OPTIONAL_STOPPED_SERVICES = new Set(["cert-init", "localai", "voice-localai"]);

function filterServiceHealth(svc) {
  if (!svc) return svc;
  const down = (svc.down || []).filter((n) => !OPTIONAL_STOPPED_SERVICES.has(n));
  const running = (svc.running || 0) + ((svc.down || []).length - down.length);
  const total = svc.total || 0;
  return { ...svc, down, running: Math.min(running, total), total };
}

// Core compose services — always show on Overview (the "active stack").
const CORE_STACK_SERVICES = [
  "api", "frontend", "worker", "worker-low", "celery-beat",
  "postgres", "redis", "chroma", "nginx", "mcp-runtime", "mcp-platform-gateway",
];

// loadOverviewStatus — Activity tab: summary hero + queues + rates + stack inventory.
// In-flight guard: the 5s auto-refresh must NOT stack a new pass on top of one
// still running. Without it, a slow endpoint (e.g. /api/public/stats spiking to
// ~6s) makes a pass outlast the tick, overlapping passes pile up, the API
// saturates, and even fast calls blow their timeout → the card sticks on "Status
// loads once the API is up" and never recovers. Skipping while busy keeps the
// API unhammered so it stays responsive.
let overviewStatusBusy = false;
async function loadOverviewStatus() {
  const app = getApp();
  if (!app || !app.Throughput || !document.getElementById("activity-body")) return;
  if (overviewStatusBusy) return;
  overviewStatusBusy = true;
  try {
    await loadOverviewStatusInner(app);
  } catch (e) {
    const body = document.getElementById("activity-body");
    if (body && !body.dataset.ready) body.textContent = "Status error: " + e;
  } finally {
    overviewStatusBusy = false;
  }
}

// getBacklogCached — Backlog shells `lf autonomy audit` (docker-exec, seconds,
// slower under load), too heavy to block a per-tick refresh. So it's read
// non-blocking with a last-good cache (server already caches ~20s): the pass
// never waits on it, and the scheduled-pipeline tiles + gate reason appear once
// the background fetch lands, then stay fresh.
let backlogCache = { at: 0, val: null };
let backlogPending = false;
function getBacklogCached(app) {
  if (app && app.Backlog) {
    const now = Date.now();
    if ((!backlogCache.val || now - backlogCache.at > 15000) && !backlogPending) {
      backlogPending = true;
      app.Backlog()
        .then((v) => { if (v) backlogCache = { at: Date.now(), val: v }; })
        .catch(() => {})
        .finally(() => { backlogPending = false; });
    }
  }
  return backlogCache.val;
}

async function loadOverviewStatusInner(app) {
  // Fetch the independent reads in PARALLEL (not sequentially) so a pass takes
  // as long as the SLOWEST call, not the sum — halving the window in which a
  // slow /api/public/stats can matter. Each degrades to null on failure/timeout.
  const call = parallelCall;
  const [t, svcRaw, wq, snap, ollamaAlive] = await Promise.all([
    call(app.Throughput && (() => app.Throughput())),
    call(app.ServiceHealth && (() => app.ServiceHealth())),
    call(app.WorkQueue && (() => app.WorkQueue())),
    call(app.Snapshot && (() => app.Snapshot())),
    call(app.OllamaAlive && (() => app.OllamaAlive())),
  ]);
  const bl = getBacklogCached(app); // non-blocking — the audit shell is heavy
  // Repaint the command bar's fix slot BEFORE the tab-body early-outs: the bar
  // outlives tab switches, so its remedies stay current even when the Activity
  // body isn't mounted or the API hasn't answered yet.
  renderFixActions(t, svcRaw ? filterServiceHealth(svcRaw) : null, bl, wq, ollamaAlive);
  // Re-fetch the body AFTER the awaits: the view may have re-rendered during the
  // fetch (phase settle), which would detach the body we started with. Render
  // into whatever is current so the pass isn't wasted on a detached node.
  const body = document.getElementById("activity-body");
  if (!body) return;
  if (!t) { if (!body.dataset.ready) body.textContent = "Status loads once the API is up."; return; }
  const svc = svcRaw ? filterServiceHealth(svcRaw) : null;
  // The rich census (/api/public/status) is expensive + 30s-cached, so we read a
  // non-blocking cache and refresh it in the background — never on the hot path.
  const ps = getPlatformStatusCached(app);

  const frag = document.createDocumentFragment();
  const add = (fn) => { try { const n = fn(); if (n) frag.appendChild(n); } catch (_) { /* section omitted on error */ } };

  // Priority order: the operator's questions, top to bottom —
  //   1. Is it healthy?         → verdict + attention
  //   2. Is it working now?     → live activity + rates
  //   3. What's the load?       → work pipeline (in-flight / queued levels)
  //   4. What IS this platform? → vitals (the static inventory counts)
  //   5. What has it done?      → engagement & cost
  //   6. Which containers?      → services
  // Live "what's happening right now" leads; the slow inventory census (agents,
  // workflows, tools, models…) is demoted beneath it — those static counts matter
  // less on first glance than current activity and load.
  add(() => overviewVerdict(t, svc, bl, wq));
  add(() => overviewAttention(ps, svc, t, bl));
  add(() => overviewActivity(t));
  add(() => overviewPipeline(bl, wq));
  add(() => overviewVitals(snap, ps));
  add(() => overviewEngagement(ps, snap));
  add(() => overviewCoreServices(snap));
  add(() => overviewOptionalStopped(snap));
  add(() => overviewServiceProblems(snap));

  body.replaceChildren(frag);
  body.dataset.ready = "1";
}

// autonomyGateReason — WHY scheduled/autonomous agent work isn't draining, from
// the audit gate. It checks the block map, not just `mode`: the platform can read
// mode="active" while the activity-control block map still gates `autonomous_tasks`
// (a leftover/partial full-pause), so a backlog of scheduled agent tasks sits
// overdue with the platform otherwise looking healthy. Returns null when nothing
// is gating autonomous work. (We key on autonomous_tasks specifically — the block
// map can list interactive_chat too, but chat still runs, so it's not reliable
// for chat; autonomous_tasks correctly tracks the stalled scheduled work.)
function autonomyGateReason(bl) {
  if (!bl) return null;
  const conv = bl.convergence || {};
  const gate = bl.gate || {};
  const blocked = Array.isArray(gate.blocked) ? gate.blocked : [];
  if (conv.gating) {
    const pct = conv.vector_pct != null ? ` · ${Math.round(conv.vector_pct)}% vectorized` : "";
    return { sev: "warn", short: "Convergence gating", text: `Launch convergence (${conv.phase || "converging"}) is deferring scheduled work${pct}.` };
  }
  if ((gate.mode || "").toLowerCase() === "paused") {
    return { sev: "warn", short: "Autonomy paused", text: "Autonomy paused" + (gate.source ? ` by ${gate.source}` : "") + " — scheduled agent work is gated." + (gate.reason ? ` (${gate.reason})` : "") };
  }
  if (blocked.includes("autonomous_tasks")) {
    return { sev: "warn", short: "Autonomous work blocked", text: "Autonomous agent tasks are blocked — scheduled agent work (check-ins etc.) won't fire until re-enabled. Resume in Lifecycle." };
  }
  return null;
}

function overviewStatusLabel(t, svc, bl, wq) {
  const conv = (bl && bl.convergence) || {};
  const gate = (bl && bl.gate) || {};
  const converging = !!conv.gating;
  const gatePaused = (gate.mode || "").toLowerCase() === "paused";
  const autoBlocked = Array.isArray(gate.blocked) && gate.blocked.includes("autonomous_tasks");
  const vecBlocked = !!conv.vectorization_blocked;
  const down = (svc && svc.down) ? svc.down.length : 0;
  const unhealthy = (svc && svc.unhealthy) ? svc.unhealthy.length : 0;
  const deg = t && t.health ? (t.health.degraded_total || 0) : 0;

  let sev = "ok", label = "Operational", note = "";
  if (down || unhealthy || deg) {
    sev = down ? "bad" : "warn";
    const bits = [];
    if (down) bits.push(`${down} service${down > 1 ? "s" : ""} down`);
    if (unhealthy) bits.push(`${unhealthy} unhealthy`);
    if (deg) bits.push(`${deg} degraded`);
    label = bits.join(" · ");
    note = "Check Operate → Health or the service list below.";
  } else if (vecBlocked) {
    sev = "bad";
    label = "Embeddings misconfigured";
    note = conv.vectorization_reason || "Vectorization cannot progress — fix embedding provider or re-run local_ollama reset.";
  } else if (converging) {
    sev = "warn";
    const pct = conv.vector_pct != null ? ` · ${Math.round(conv.vector_pct)}% vectorized` : "";
    label = `Converging — ${conv.phase || "in progress"}${pct}`;
    note = "Post-reset work is deferred until vectorization and launch steps finish.";
  } else if (gatePaused) {
    sev = "warn";
    label = gate.source === "operator" ? "Autonomy paused" : "Autonomy gated";
    note = gate.reason || gateSrcDetail(gate) || "Background agent work is paused; interactive chat still works.";
  } else if (autoBlocked) {
    // mode reads "active" but the block map gates autonomous_tasks — this is why
    // a growing "due now" backlog of scheduled agent work never drains.
    sev = "warn";
    label = "Autonomous work blocked";
    note = "Scheduled agent tasks are gated by the activity-control block map (autonomous_tasks) even though autonomy reads active — they won't fire until re-enabled in Lifecycle.";
  } else if (wq && wq.available && (wq.pending || 0) > 0) {
    sev = wq.eta_minutes == null ? "bad" : "info";
    label = `${wq.pending} job${wq.pending > 1 ? "s" : ""} in queue`;
    note = wq.eta_minutes == null ? "Backlog is not draining — check workers and Health." : `Estimated ~${fmtEta(wq.eta_minutes)} to clear.`;
  }
  return { sev, label, note, conv, gate, converging, gatePaused, vecBlocked };
}

// verdictStat is one small labeled figure in the verdict header's signal row.
// The value can carry backend strings (e.g. convergence phase) — escape it.
function verdictStat(value, label, sev) {
  const s = el("div", "verdict-stat " + (sev || ""));
  s.innerHTML = `<b>${esc(value)}</b><span>${esc(label)}</span>`;
  return s;
}

// overviewVerdict — the compact health header. Answers "what state is the
// platform in, are services up, and are the top-line signals clean" in a few
// lines, so the high-signal platform vitals sit near the top instead of below a
// screen of queue tiles. The queue/pipeline detail moves to overviewPipeline.
function overviewVerdict(t, svc, bl, wq) {
  const st = overviewStatusLabel(t, svc, bl, wq);
  const card = el("div", "verdict " + st.sev);

  const head = el("div", "verdict-head");
  head.appendChild(el("span", "verdict-dot " + st.sev));
  const label = el("span", "verdict-label"); label.textContent = st.label;
  head.appendChild(label);
  if (svc && svc.total) {
    const meta = el("span", "verdict-svc");
    meta.textContent = `${svc.running}/${svc.total} services`;
    head.appendChild(meta);
  }
  card.appendChild(head);

  if (st.note) { const n = el("p", "verdict-note"); n.textContent = st.note; card.appendChild(n); }

  const conv = st.conv || {};
  const deg = t && t.health ? (t.health.degraded_total || 0) : 0;
  const inflight = (bl && bl.in_flight) || (wq && wq.pending) || 0;
  // Signal tiles are exceptions, not wallpaper: one renders only when it
  // carries something to act on or watch — a convergence phase still gating,
  // a nonzero degraded count, work actually in flight, a queue with a drain
  // ETA. All-clear renders NO tiles (the verdict line already says things are
  // fine) and zeros never render (a "0" is noise, not information).
  const signals = el("div", "verdict-signals");
  if (conv.gating) signals.appendChild(verdictStat(conv.phase || "converging", "Convergence", "warn"));
  if (deg > 0) signals.appendChild(verdictStat(deg, "Degraded", "warn"));
  if (inflight > 0) signals.appendChild(verdictStat(inflight, "In flight", "info"));
  if (wq && wq.available && wq.pending > 0) {
    const drain = wq.eta_minutes == null ? "Stalled" : fmtEta(wq.eta_minutes);
    signals.appendChild(verdictStat(drain, "Drain ETA", wq.eta_minutes == null ? "warn" : "info"));
  }
  if (signals.children.length) card.appendChild(signals);
  return card;
}

// vitalTile — a hero count with an optional context sub-line.
function vitalTile(value, label, sub) {
  const tile = el("div", "snap-tile");
  const v = typeof value === "number" ? Math.round(value) : value;
  tile.innerHTML = `<b>${esc(v)}</b><span>${esc(label)}</span>` + (sub ? `<em class="snap-sub">${esc(sub)}</em>` : "");
  return tile;
}

// overviewVitals — the "what IS this platform" inventory: ecosystems, agents
// (active/inactive), the work surface (workflows, jobs), and the capability
// surface (MCP running, tools, models). These are slow-moving census counts, so
// they sit BELOW the live activity + pipeline (current work reads first). Agent
// split + MCP running come from the rich census.
function overviewVitals(snap, ps) {
  const stats = (snap && snap.stats) || {};
  const reachable = snap && snap.api_reachable;
  if (!reachable) return null;
  const wrap = el("div", "overview-section");
  wrap.appendChild(snapHead("Platform"));
  const grid = el("div", "snap-grid hero-grid");
  const tiles = [];
  // Zeros are noise in an inventory hero — an absent capability reads better
  // as an absent tile than a "0". (Compacted strings like "1,344" pass.)
  const push = (val, label, sub) => { if (val != null && val !== 0) tiles.push(vitalTile(val, label, sub)); };
  push(stats.ecosystems, "Ecosystems");
  push(stats.agents, "Agents", ps && ps.agents_total
    ? `${ps.agents_enabled} active${ps.agents_disabled > 0 ? ` · ${ps.agents_disabled} inactive` : ""}` : "");
  push(stats.workflows, "Workflows");
  push(stats.job_installs, "Jobs");
  push(stats.mcp_servers, "MCP servers", ps && ps.mcp_instances > 0 ? `${ps.mcp_instances_healthy}/${ps.mcp_instances} running` : "");
  if (ps && ps.tools_discovered > 0) push(ps.tools_discovered.toLocaleString(), "Tools", "across MCP");
  if (ps && ps.models > 0) push(ps.models.toLocaleString(), "Models", `${ps.providers} providers`);
  if (!tiles.length) return null;
  for (const tl of tiles) grid.appendChild(tl);
  wrap.appendChild(grid);

  const ecos = (snap && snap.ecosystems) || [];
  if (ecos.length) {
    const chips = el("div", "chips eco-chips");
    for (const e of ecos) {
      const chip = el("button", "chip"); chip.type = "button";
      chip.textContent = e.name || e.slug;
      chip.onclick = () => gotoRoute("/discover/ecosystem/" + e.slug);
      chips.appendChild(chip);
    }
    wrap.appendChild(chips);
  }
  return wrap;
}

// overviewEngagement — what the platform has actually done: conversations,
// messages, response latency, content, plus the cost meter (action points, tool
// calls, task completion). Cumulative/historical, so it sits with the static
// inventory below the live activity + pipeline.
function overviewEngagement(ps, snap) {
  if (!ps || !ps.reachable) return null;
  const stats = (snap && snap.stats) || {};
  const wrap = el("div", "overview-section");
  wrap.appendChild(snapHead("Engagement & cost"));
  const grid = el("div", "snap-grid");
  const byType = ps.conversations_by_type || {};
  const typeSub = Object.entries(byType).sort((a, b) => b[1] - a[1])
    .map(([k, v]) => `${v} ${k.replace(/[-_]/g, " ")}`).join(" · ");
  grid.appendChild(texTile(ps.conversations || 0, "Conversations", typeSub));
  const msgSub = [
    ps.messages_from_agents ? `${ps.messages_from_agents} agent` : "",
    ps.messages_from_system ? `${ps.messages_from_system} system` : "",
    ps.messages_from_users ? `${ps.messages_from_users} user` : "",
  ].filter(Boolean).join(" · ");
  grid.appendChild(texTile(ps.messages || 0, "Messages", msgSub));
  if (ps.avg_response_ms > 0) grid.appendChild(texTile(fmtDurLong(ps.avg_response_ms), "Avg response", "per agent reply"));
  if (ps.total_tokens > 0) grid.appendChild(texTile(ps.total_tokens.toLocaleString(), "Tokens", "lifetime"));
  if (ps.summaries_total > 0) grid.appendChild(texTile(ps.summaries_total, "Summaries", `${ps.summaries_completed} done · ${ps.summaries_draft} draft`));
  if (stats.content != null) grid.appendChild(texTile(Math.round(stats.content), "Content", "documents"));
  grid.appendChild(texTile(ps.action_points_charged || 0, "Action points", "cost meter"));
  if (ps.tool_calls > 0) grid.appendChild(texTile(ps.tool_calls, "Tool calls", `${Math.round(ps.tool_success_rate)}% ok`));
  if (ps.tasks_total > 0) grid.appendChild(texTile(ps.tasks_completed || 0, "Tasks done", ps.tasks_failed ? `${ps.tasks_failed} failed` : `of ${ps.tasks_total}`));
  if (stats.social_rooms) grid.appendChild(texTile(Math.round(stats.social_rooms), "Rooms"));
  if (stats.projects_total) grid.appendChild(texTile(Math.round(stats.projects_total), "Projects"));
  wrap.appendChild(grid);
  return wrap;
}

// overviewActivity — live LLM throughput + the slower platform rates, under one
// "Activity" header. This is the "is it doing anything right now" section.
function overviewActivity(t) {
  const wrap = el("div", "overview-section");
  wrap.appendChild(snapHead("Activity"));
  wrap.appendChild(overviewLiveMetrics(t));
  const rates = t.rates || {};
  const grid = el("div", "rate-grid");
  let any = false;
  for (const key of ["actions", "messages", "conversations", "workflows"]) {
    const r = rates[key]; if (!r) continue; any = true;
    const val = Number(r.rate) || 0;
    const tile = el("div", "rate-tile" + (val < 0.1 ? " idle" : ""));
    // label/unit are backend-defined strings — escape them.
    tile.innerHTML = `<b>${fmtRate(val)}</b><span>${esc(r.label)}<i>/${esc(r.unit)}</i></span>`;
    grid.appendChild(tile);
  }
  if (any) wrap.appendChild(grid);
  const issues = overviewIssues(t);
  if (issues) wrap.appendChild(issues);
  return wrap;
}

// overviewIssues — errors/warnings/failures over the same window as the live
// metrics above, from the platform's own log stream + call ledgers (see
// modules/services/metrics/issues.py). "bad" (errors, LLM/tool failures) and
// "warn" (warnings) only light up once count > 0 — a zero-count tile stays
// neutral so this doesn't look alarming on a quiet stack.
//
// Errors/warnings and tool failures link into the live site (same
// superadmin-launch deep-link pattern as the Generation Calls "Open ↗"
// button) since a real page exists there — the admin ecosystem's Logging
// dashboard, and the Monitoring page's MCP tab, respectively. LLM failures
// has no dedicated destination in the platform frontend today (Cost
// Analytics only shows aggregate spend, not per-call failures), so that
// tile stays inert rather than linking somewhere misleading.
function overviewIssues(t) {
  const issues = t.issues || {};
  const specs = [
    { key: "errors", sev: "bad", link: "/ecosystem/admin/logging" },
    { key: "warnings", sev: "warn", link: "/ecosystem/admin/logging" },
    { key: "llm_failures", sev: "bad", link: null },
    { key: "tool_failures", sev: "bad", link: "/ecosystem/admin/monitoring?tab=mcp" },
  ];
  const grid = el("div", "rate-grid issue-grid");
  let any = false;
  for (const { key, sev, link } of specs) {
    const r = issues[key]; if (!r) continue; any = true;
    const count = Number(r.count) || 0;
    const tile = el("div", "rate-tile" + (count > 0 ? " " + sev : " idle") + (link ? " linkable" : ""));
    // Same visible "<i>/window</i>" scoping as the rate tiles above — a bare
    // count with no window shown reads as a running total, not "in the last Xm".
    const mins = Math.round((Number(r.window_seconds) || 0) / 60);
    tile.innerHTML = `<b>${count}</b><span>${esc(r.label)}<i>/${mins}m</i></span>`;
    if (link) {
      tile.title = `Open ${r.label} in LaborForge`;
      tile.addEventListener("click", () => gotoRoute("/console/launch?as=superadmin&then=" + encodeURIComponent(link)));
    }
    grid.appendChild(tile);
  }
  if (!any) return null;
  return grid;
}

// overviewPipeline — the task queue + scheduler, compacted into one row. Sits
// with the live activity near the top: it's the current work "level" (in-flight,
// due-now, scheduled), which reads as more urgent on first glance than the static
// inventory census below it.
function overviewPipeline(bl, wq) {
  if (!bl && !(wq && wq.available)) return null;
  const paused = !!(bl && bl.gate && (bl.gate.mode || "").toLowerCase() === "paused");
  const wrap = el("div", "overview-section");
  wrap.appendChild(snapHead("Work pipeline", paused ? "scheduled work gated — autonomy paused" : "live queue + scheduled tasks"));
  const grid = el("div", "snap-grid");
  const inflight = (bl && bl.in_flight) || (wq && wq.pending) || 0;
  grid.appendChild(texTile(inflight, "In flight"));
  if (wq && wq.available) grid.appendChild(texTile(wq.completed_last_hour || 0, "Done / 1h"));
  if (bl) {
    grid.appendChild(texTile(bl.due_now || 0, "Due now"));
    grid.appendChild(texTile(bl.scheduled || 0, "Scheduled"));
    grid.appendChild(texTile(bl.next_to_fire || 0, "Upcoming"));
    grid.appendChild(texTile(bl.paused_count || 0, "Paused"));
  }
  wrap.appendChild(grid);
  return wrap;
}

// overviewLiveMetrics — realtime LLM activity (tok/s, cost, call rate) above the slower rate grid.
function overviewLiveMetrics(t) {
  const tok = Number(t.tokens_per_sec) || 0;
  const costMin = t.cost_per_min != null ? Number(t.cost_per_min) : 0;
  const win = Number(t.window_seconds) || 300;
  const samples = Number(t.samples) || 0;
  const callsPerSec = win > 0 ? samples / win : 0;
  const mins = Math.round(win / 60);
  const idle = tok < 0.05 && costMin <= 0 && callsPerSec < 0.01;

  const row = el("div", "live-metrics" + (idle ? " idle" : ""));
  const pulse = el("span", "dot " + (idle ? "" : "ok"));
  row.appendChild(pulse);

  const metrics = el("div", "live-metrics-body");
  const parts = [`<b>${fmtRate(tok)}</b><span>tok/s</span>`];
  if (callsPerSec >= 0.01 || samples > 0) {
    parts.push(`<b>${fmtRate(callsPerSec)}</b><span>calls/s</span>`);
  }
  if (costMin > 0) {
    parts.push(`<b>$${costMin < 0.01 ? costMin.toFixed(4) : costMin.toFixed(2)}</b><span>/min</span>`);
    const costSec = costMin / 60;
    if (costSec >= 0.0001) parts.push(`<b>$${costSec < 0.01 ? costSec.toFixed(4) : costSec.toFixed(3)}</b><span>/s</span>`);
  }
  metrics.innerHTML = parts.join('<i class="act-sep">·</i>');
  row.appendChild(metrics);

  const winLbl = el("em", "live-metrics-win");
  winLbl.textContent = `${mins}m window · ${samples} LLM call${samples === 1 ? "" : "s"}`;
  row.appendChild(winLbl);

  return row;
}

function gateSrcDetail(gate) {
  if (gate.source) return `Paused by ${gate.source}.`;
  return "";
}

// getPlatformStatusCached returns the last-known rich census immediately and
// refreshes it in the background at most every ~60s. The /api/public/status
// endpoint is an expensive, 30s-server-cached census — polling it on every 5s
// Overview tick would saturate the API and stall the card. So this NEVER blocks:
// the first tick renders without it (null), a background fetch populates the
// cache, and the next tick renders enriched. Last good value is kept on failure.
let platformStatusCache = { at: 0, val: null };
let platformStatusPending = false;
function getPlatformStatusCached(app) {
  if (app && app.PlatformStatus) {
    const now = Date.now();
    // 60s cadence: the census (agent/MCP/engagement counts) doesn't change
    // second-to-second, the server already caches it ~30s, and the cold recompute
    // is ~10s — so refreshing gently keeps the API unburdened.
    const stale = !platformStatusCache.val || (now - platformStatusCache.at) > 60000;
    if (stale && !platformStatusPending) {
      platformStatusPending = true;
      app.PlatformStatus()
        .then((v) => { if (v && v.reachable) platformStatusCache = { at: Date.now(), val: v }; })
        .catch(() => {})
        .finally(() => { platformStatusPending = false; });
    }
  }
  return platformStatusCache.val;
}

// overviewAttention — a severity-ranked strip that appears ONLY for genuine
// faults. It deliberately does NOT alarm on states that are off *by design*:
// an inactive agent may just be awaiting onboarding/consent, and non-running MCP
// instances are usually skipped by the active profile (SkipSocial etc.) or
// optional host bridges (Unity). Those benign counts live in the inventory as
// neutral context. The real integrity signal is `degraded_total` — an entity the
// integrity system actually disabled shows up there, which IS surfaced here.
function overviewAttention(ps, svc, t, bl) {
  const items = [];
  const down = (svc && svc.down) || [];
  const unhealthy = (svc && svc.unhealthy) || [];
  const deg = t && t.health ? (t.health.degraded_total || 0) : 0;
  const paused = (((bl && bl.gate && bl.gate.mode) || "").toLowerCase() === "paused");

  if (down.length) items.push({ sev: "bad", text: `${down.length} service${down.length > 1 ? "s" : ""} down`, hint: down.join(", ") });
  if (unhealthy.length) items.push({ sev: "warn", text: `${unhealthy.length} service${unhealthy.length > 1 ? "s" : ""} unhealthy`, hint: unhealthy.join(", ") });
  if (deg > 0) items.push({ sev: "warn", text: `${deg} degraded ${deg > 1 ? "entities" : "entity"}`, hint: "The integrity system disabled them — see Operate → Health" });

  // A draft-summary backlog is only a fault when it's NOT explained by an
  // autonomy pause (which legitimately defers the completion step). Paused →
  // it's expected, shown neutrally in the texture tiles instead of alarmed.
  if (ps && !paused && ps.summaries_draft > 3 && ps.summaries_completed <= 1) {
    items.push({ sev: "warn", text: `${ps.summaries_draft} summaries stuck in draft`, hint: "The summary pipeline isn't completing — check workers / Health" });
  }
  if (!items.length) return null;

  const rank = { bad: 0, warn: 1, info: 2 };
  items.sort((a, b) => rank[a.sev] - rank[b.sev]);

  const wrap = el("div", "overview-section attention-section");
  wrap.appendChild(snapHead("Needs attention"));
  const list = el("div", "attention-list");
  for (const it of items) {
    const row = el("div", "attention-item " + it.sev);
    const dot = el("span", "dot"); row.appendChild(dot);
    const b = el("b"); b.textContent = it.text; row.appendChild(b);
    if (it.hint) { const h = el("span", "attention-hint"); h.textContent = it.hint; row.appendChild(h); }
    list.appendChild(row);
  }
  wrap.appendChild(list);
  return wrap;
}

// texTile — a labeled count with an optional sub-line for breakdowns (messages
// by source, conversations by type). Shared by Engagement and Work pipeline.
// The sub-line can carry DB-derived keys (conversations_by_type) — escape all.
function texTile(value, label, sub) {
  const tile = el("div", "snap-tile tex-tile");
  tile.innerHTML = `<b>${esc(value)}</b><span>${esc(label)}</span>` + (sub ? `<em class="snap-sub">${esc(sub)}</em>` : "");
  return tile;
}

function overviewCoreServices(snap) {
  if (!snap || !(snap.services || []).length) return null;
  const byName = {};
  for (const sv of snap.services) byName[sv.name] = sv;
  const core = CORE_STACK_SERVICES.map((n) => byName[n]).filter(Boolean);
  if (!core.length) return null;
  const wrap = el("div", "overview-section");
  const running = core.filter((sv) => sv.state === "running").length;
  wrap.appendChild(snapHead("Core stack", `${running}/${core.length} up`));
  const grid = el("div", "svc-grid core");
  for (const sv of core) {
    const tile = el("div", "svc " + svcSev(sv));
    tile.title = sv.status || "";
    // Compose-defined names/states — still data: escape them.
    tile.innerHTML = `<span class="dot"></span><b>${esc(sv.name)}</b><em>${esc(svcLabel(sv))}</em>`;
    grid.appendChild(tile);
  }
  wrap.appendChild(grid);
  return wrap;
}

function overviewOptionalStopped(snap) {
  if (!snap || !(snap.services || []).length) return null;
  const stopped = snap.services
    .filter((sv) => OPTIONAL_STOPPED_SERVICES.has(sv.name) && sv.state !== "running")
    .map((sv) => sv.name);
  if (!stopped.length) return null;
  const p = el("p", "hint optional-stopped");
  p.textContent = "Optional / one-shot stopped: " + stopped.join(", ") + " — not required for all profiles.";
  return p;
}

function overviewServiceProblems(snap) {
  if (!snap || !(snap.services || []).length) return null;
  const skip = new Set([...CORE_STACK_SERVICES, ...OPTIONAL_STOPPED_SERVICES]);
  const problems = snap.services.filter((sv) => !skip.has(sv.name) && svcSev(sv) !== "ok");
  if (!problems.length) return null;
  const wrap = el("div", "overview-section status-services");
  wrap.appendChild(snapHead("Other services", `${problems.length} need attention`));
  const grid = el("div", "svc-grid compact");
  for (const sv of problems.slice(0, 12)) {
    const tile = el("div", "svc " + svcSev(sv));
    tile.title = sv.status || "";
    tile.innerHTML = `<span class="dot"></span><b>${esc(sv.name)}</b><em>${esc(svcLabel(sv))}</em>`;
    grid.appendChild(tile);
  }
  wrap.appendChild(grid);
  if (problems.length > 12) {
    const more = el("p", "hint");
    more.textContent = `+ ${problems.length - 12} more`;
    wrap.appendChild(more);
  }
  return wrap;
}

export default {
  id: "overview",
  title: "Overview",
  render: viewOverview,
  teardown: stopOverviewAutoRefresh,
};
