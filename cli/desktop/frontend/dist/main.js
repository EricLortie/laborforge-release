// LaborForge desktop console — entry module.
//
// This file is the SHELL: boot, status refresh, sidebar nav + router, and the
// version/update footer. Everything else lives in modules:
//
//   lib/    app (bindings) · state (shared + hooks) · status (phase semantics)
//           async (Poller/caches/timeouts) · dom (escaping) · fmt (typed display)
//           console (session transcript) · ops (streamed-op machinery)
//   ui/     layout (element helpers) · components (g-* data-display primitives)
//   views/  one module per sidebar tab (default export {id, title, render, teardown?})
//
// Shell behavior is migrated verbatim from the pre-refactor main.js; the
// late-bound `hooks` (installed below) are how infra modules reach the
// router/refresh without import cycles.

import { getApp } from "./lib/app.js";
import { esc } from "./lib/dom.js";
import { shared, hooks, installShellHooks } from "./lib/state.js";
import { isSeededStack, formatPhaseLabel, siteBase, withConsoleMarker, gotoRoute } from "./lib/status.js";
import { deriveStage, stageManifest, stageStep, ONBOARDING_STEPS } from "./lib/stage.js";
import { el, sectionCard, textEl, button } from "./ui/layout.js";
import { statusPill } from "./ui/components.js";
import { appendConsole, showConsole } from "./lib/console.js";
import { startOp, recoverOp } from "./lib/ops.js";

import welcomeView from "./views/welcome.js";
import overviewView from "./views/overview.js";
import integrationsView from "./views/integrations.js";
import lifecycleView from "./views/lifecycle.js";
import setupView, { updateSetupPhase } from "./views/setup.js";
import healthView from "./views/health.js";
import logsView from "./views/logs.js";
import diskView from "./views/disk.js";
import backupView from "./views/backup.js";
import updateView from "./views/update.js";
import performanceView from "./views/performance.js";
import settingsView from "./views/settings.js";
import laborforgeView from "./views/laborforge.js";

// --- view registry --------------------------------------------------------
// "reset" is the nav's data-view for the Setup tab (legacy name, kept so the
// sidebar highlight logic and every navigate("reset") call keep working).
const VIEWS = {
  welcome: welcomeView,
  overview: overviewView,
  integrations: integrationsView,
  laborforge: laborforgeView,
  lifecycle: lifecycleView,
  reset: setupView,
  setup: setupView,
  health: healthView,
  logs: logsView,
  disk: diskView,
  backup: backupView,
  update: updateView,
  performance: performanceView,
  settings: settingsView,
};

// --- init / status --------------------------------------------------------

async function init() {
  installShellHooks({ navigate: setView, refresh, refreshVersion, offerRelaunch, updateStatus });
  wireNav();
  wireStagePreviewChord();
  const app = getApp();
  if (!app) {
    // Terminal state outside Wails (e.g. opened in a plain browser): the
    // splash stays up and carries the explanation.
    showSplashMessage("Run me inside the LaborForge app (Wails runtime not detected).");
    return;
  }
  // App-wide op streams — wired once, never unsubscribed: they feed the
  // session transcript regardless of which view is showing.
  if (window.runtime && window.runtime.EventsOn) {
    window.runtime.EventsOn("bootstrap", (line) => appendConsole(line));
    window.runtime.EventsOn("reset", (line) => appendConsole(line));
    window.runtime.EventsOn("smoke", (line) => appendConsole(line));
    window.runtime.EventsOn("stack", (line) => appendConsole(line));
    window.runtime.EventsOn("tuning", (line) => {
      const o = document.getElementById("tuning-out");
      if (o) { o.style.display = "block"; o.textContent += line + "\n"; }
    });
    // rebuild/update progress is polled via OpStatus (reload-safe), not events.
  }
  await refresh();
  refreshVersion();
  recoverOp(); // re-attach to a rebuild/update still running after a reload
}

let booted = false;
let bootRetryTimer = null;

async function refresh() {
  const app = getApp();
  if (!app) return;
  let status;
  try { status = await app.Status(); }
  catch (e) {
    document.getElementById("headline").textContent = "Could not read status: " + e;
    // Launcher-grade boot: if the very first read fails (backend still
    // coming up), keep the splash, say so, and retry — don't strand the
    // user on a dead shell.
    if (!booted) {
      showSplashMessage("Waiting for the backend… retrying");
      if (!bootRetryTimer) bootRetryTimer = setTimeout(() => { bootRetryTimer = null; refresh(); }, 5000);
    }
    return;
  }
  shared.lastStatus = status;

  const mode = await safeCall(() => app.GetDefaultMode(), "shell");
  // Auto-handoff to the site only when the platform is seeded — never dump a
  // first-run user into an empty dashboard (FIRST_RUN_ONBOARDING P0 #2).
  if (mode === "site" && isSeededStack(status)) {
    const base = await siteBase();
    if (base) { window.location.assign(base + (await withConsoleMarker("/"))); return; }
  }

  document.getElementById("headline").textContent = status.headline;
  const siteReachable = status.docker_running && status.phase !== "stack_down";
  document.getElementById("open-site").disabled = !siteReachable;
  document.getElementById("open-browser").disabled = !siteReachable;
  document.getElementById("open-superadmin").disabled = !siteReachable;

  // The launcher-stage model drives the shell chrome: nav visibility, the
  // next-step CTA accent, and the footer status pill.
  const stage = applyStage(status);

  // First successful read: drop the splash and land on the stage's home —
  // welcome for an uninstalled/stopped box, Setup for an unseeded one,
  // Overview for a running platform.
  if (!booted) {
    booted = true;
    hideSplash();
    setView(stage.landing);
    return;
  }

  // Close the loop after a just-run setup: once the seed makes the stack ready,
  // hand the user off to Overview (which shows the first-login card) instead of
  // leaving them stranded on the Setup form — which IS in the ready-stage nav,
  // so the normal "current view left the nav set" rule below would never fire.
  if (shared.justSeeded && (stage.id === "ready" || stage.id === "degraded")) {
    shared.justSeeded = false;
    shared.seedWelcome = true;
    setView("overview");
    return;
  }

  // Stage transitions only force navigation when the user's current view just
  // became unavailable — otherwise respect where they are.
  if (!stage.nav.includes(navNameOf(shared.currentView))) {
    setView(stage.landing);
    return;
  }

  // Setup holds async form state — don't tear the form down on status polls.
  // But the phase banner must keep tracking reality, so swap just the banner
  // in place; the view is fully re-rendered only when the phase changes shape.
  if (shared.currentView === "setup" || shared.currentView === "reset") {
    updateSetupPhase(status);
    return;
  }
  renderView(shared.currentView);
}

// navNameOf — the nav's data-view name for a view id ("setup" is routed under
// the legacy nav name "reset").
function navNameOf(viewId) {
  return viewId === "setup" ? "reset" : viewId;
}

// applyStage — project a stage manifest onto the shell chrome.
let lastStageId = null;
function applyStage(status) {
  const id = shared.stagePreview || deriveStage(status);
  const m = stageManifest(id);
  document.body.dataset.stage = m.id;

  const visible = new Set(m.nav);
  document.querySelectorAll(".nav-item[data-view]").forEach((b) => {
    b.classList.toggle("nav-hidden", !visible.has(b.dataset.view));
    b.classList.toggle("nav-cta", m.cta === b.dataset.view);
  });
  // Collapse nav groups whose every item is hidden.
  document.querySelectorAll(".nav-group").forEach((g) => {
    const anyVisible = Array.from(g.querySelectorAll(".nav-item[data-view]"))
      .some((b) => !b.classList.contains("nav-hidden"));
    g.classList.toggle("nav-hidden", !anyVisible);
  });

  const phaseEl = document.getElementById("phase");
  if (phaseEl) {
    phaseEl.innerHTML = statusPill(m.pill.state, {
      size: "sm",
      label: m.pill.label,
      title: formatPhaseLabel(status) || m.pill.label,
    });
  }
  renderOnboardingRail(m.id);
  lastStageId = m.id;
  return m;
}

// renderOnboardingRail — the first-run progress stepper (Install → Start →
// Configure → Ready). Shown only while the user is still in the onboarding
// funnel; hidden once the platform is operational (the seed-complete hand-off
// carries closure, and an operator console shouldn't wear a permanent stepper).
function renderOnboardingRail(stageId) {
  const rail = document.getElementById("onboarding-rail");
  if (!rail) return;
  const cur = stageStep(stageId);
  const show = cur !== null && stageId !== "ready" && stageId !== "degraded";
  rail.hidden = !show;
  if (!show) { rail.innerHTML = ""; return; }
  rail.innerHTML = "";
  ONBOARDING_STEPS.forEach((label, i) => {
    if (i > 0) {
      const conn = el("div", "rail-conn" + (i <= cur ? " rail-conn-done" : ""));
      rail.appendChild(conn);
    }
    const state = i < cur ? "done" : (i === cur ? "active" : "todo");
    const step = el("div", "rail-step rail-" + state);
    const dot = el("span", "rail-dot");
    dot.textContent = i < cur ? "✓" : String(i + 1);
    const txt = el("span", "rail-label");
    txt.textContent = label;
    step.appendChild(dot);
    step.appendChild(txt);
    rail.appendChild(step);
  });
}

// --- boot splash ------------------------------------------------------------

function hideSplash() {
  const b = document.getElementById("boot");
  if (!b) return;
  b.classList.add("boot-done");
  setTimeout(() => b.remove(), 450);
}
function showSplashMessage(text) {
  const m = document.querySelector("#boot .boot-msg");
  if (m) m.textContent = text;
}

// --- dev stage preview (Ctrl+Alt+1..6; Ctrl+Alt+0 clears) --------------------
// Renders any launcher stage's chrome + welcome sub-stage without touching
// the running stack — for UI work and screenshots. Views still show real data.
function wireStagePreviewChord() {
  const ORDER = ["welcome", "docker_wait", "stack_down", "unseeded", "ready", "degraded"];
  document.addEventListener("keydown", (e) => {
    if (!(e.ctrlKey && e.altKey)) return;
    if (e.key === "0") shared.stagePreview = null;
    else {
      const i = parseInt(e.key, 10);
      if (!(i >= 1 && i <= ORDER.length)) return;
      shared.stagePreview = ORDER[i - 1];
    }
    const m = applyStage(shared.lastStatus);
    setView(m.landing);
  });
}

// --- version + updates (sidebar footer) ------------------------------------

let versionInfo = null;

async function refreshVersion() {
  const app = getApp();
  if (!app || !app.Version) return;
  try { versionInfo = await app.Version(); } catch (_) { return; }
  renderVersion();
}

function renderVersion() {
  const v = versionInfo;
  // Product maturity (Go const → Version().release_stage): reveals the "Beta"
  // tag over the wordmark and a chip by the version. One flip to leave beta.
  const beta = !!(v && v.release_stage);
  document.body.classList.toggle("is-beta", beta);
  const ver = document.getElementById("version");
  if (v && ver) {
    // Git-derived strings (branch, commit subject) are remote-author-controlled
    // — escape them like any other untrusted input before innerHTML.
    const code = v.repo_found ? esc(`${v.branch}@${v.short_sha}`) : "no source checkout";
    const stageChip = beta ? `<span class="beta-chip">${esc(v.release_stage)}</span>` : "";
    ver.innerHTML = `<span class="ver-app">v${esc(v.app_version)}${stageChip}</span><span class="ver-code" title="${esc(v.last_commit || "")}">${code}</span>`;
  }
  const row = document.getElementById("update-row");
  if (!row) return;
  row.innerHTML = "";
  // A successful update ends by offering Relaunch; that offer must survive any
  // later re-render of this row (refreshVersion resolving, status polls) or the
  // journey's final step vanishes from under the user.
  if (shared.relaunchPending) {
    const b = button("↻ Relaunch", true, () =>
      getApp().Relaunch().catch((e) => updateStatus("Relaunch failed: " + e, "bad")));
    b.className = "update-sm primary";
    row.appendChild(b);
    return;
  }
  if (!v || !v.repo_found) return; // installed build: no in-app git update path yet

  if (v.behind > 0) {
    const b = button(`↑ Update · ${v.behind}`, true, runUpdate);
    b.className = "update-sm primary";
    row.appendChild(b);
  } else {
    const b = button("Check for updates", false, checkUpdates);
    b.className = "update-sm";
    row.appendChild(b);
  }
  // Local changes don't block the update — an ff-only pull keeps them when they
  // don't conflict — so surface them as a note, not a blocker.
  if (v.dirty) updateStatus("Local changes present — kept if they don't conflict", "warn");
}

async function checkUpdates() {
  const row = document.getElementById("update-row");
  if (row) {
    row.innerHTML = "";
    const b = el("button", "update-sm");
    b.disabled = true;
    b.innerHTML = `<span class="spinner"></span><span>Checking…</span>`;
    row.appendChild(b);
  }
  let failed = false;
  try { versionInfo = await getApp().CheckUpdates(); }
  catch (_) { failed = true; }
  renderVersion(); // restores the Check / Update button
  if (failed) updateStatus("Check failed — see the Update tab", "bad");
  else if (versionInfo && versionInfo.behind === 0) updateStatus("Up to date ✓", "ok");
}

// updateStatus appends a stacked status line below the update button (its own
// row, properly aligned — not beside the button).
function updateStatus(text, sev) {
  const row = document.getElementById("update-row");
  if (!row) return;
  const old = row.querySelector(".update-status");
  if (old) old.remove();
  const s = el("div", "update-status" + (sev ? " " + sev : ""));
  s.textContent = text;
  row.appendChild(s);
}

async function runUpdate() {
  if (shared.op && shared.op.running) return;
  // Confirm before a mutating pull + rebuild that restarts live services.
  const app = getApp();
  if (app && app.ConfirmUpdate) {
    let ok = false;
    try { ok = await app.ConfirmUpdate(versionInfo ? versionInfo.behind : 0); } catch (_) {}
    if (!ok) return;
  }
  // Shows in the Update tab's reload-safe progress panel; the relaunch offer
  // fires from ops.onOpDone when the update completes.
  startOp("update", "Updating — pull + rebuild", () => getApp().UpdateStack());
}

function offerRelaunch() {
  shared.relaunchPending = true;
  renderVersion();
}

// --- nav + router -----------------------------------------------------------

function wireNav() {
  document.querySelectorAll('.nav-item[data-view]').forEach((b) => {
    b.onclick = () => setView(b.dataset.view);
    if (b.dataset.view === shared.currentView) b.classList.add("active");
  });
  document.getElementById("open-site").onclick = () => gotoRoute("/");
  document.getElementById("open-browser").onclick = () => {
    const app = getApp();
    if (app && app.OpenSiteExternal) app.OpenSiteExternal("/").catch(() => showConsole("Could not open the site in a browser — is the stack running?\n"));
  };
  document.getElementById("open-superadmin").onclick = () => gotoRoute("/console/launch?as=superadmin");
}

function setView(name) {
  shared.currentView = name;
  document.querySelectorAll('.nav-item[data-view]').forEach((b) =>
    b.classList.toggle("active", b.dataset.view === name));
  document.getElementById("view-title").textContent = viewTitle(name);
  renderView(name);
}

function viewTitle(name) {
  const v = VIEWS[name];
  return (v && v.title) || name.charAt(0).toUpperCase() + name.slice(1);
}

function renderView(name) {
  // Stop every view-owned live timer before rendering — the pre-refactor
  // renderView called stopOverviewAutoRefresh() unconditionally; per-view
  // teardown generalizes that so no timer ever runs for a hidden view.
  for (const v of new Set(Object.values(VIEWS))) {
    if (v && typeof v.teardown === "function") { try { v.teardown(); } catch (_) {} }
  }
  shared.viewRenderGen++;
  const gen = shared.viewRenderGen;
  const host = document.getElementById("view");
  host.innerHTML = "";
  const view = VIEWS[name] || VIEWS.overview;
  const result = view.render(host, gen);
  if (result && typeof result.then === "function") {
    result.catch((e) => {
      if (gen !== shared.viewRenderGen) return;
      host.appendChild(sectionCard("Error", null, textEl(String(e))));
    });
  }
}

async function safeCall(fn, fallback) { try { return await fn(); } catch (_) { return fallback; } }

window.addEventListener("DOMContentLoaded", init);
