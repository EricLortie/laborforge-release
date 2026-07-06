// lib/status.js — platform-status semantics + the two status re-poll
// schedulers. All lifted verbatim from the pre-refactor main.js.

import { shared, hooks } from "./state.js";
import { showConsole } from "./console.js";

// isUnseeded — stack is up but the platform DB has not been bootstrapped yet.
export function isUnseeded(s) {
  return !!(s && (s.phase === "unseeded" || s.needs_setup));
}

// isSeededStack — containers running and setup complete (safe to browse the product).
export function isSeededStack(s) {
  return !!(s && s.docker_running && s.phase !== "stack_down" && !isUnseeded(s));
}

// formatPhaseLabel — sidebar setup/platform state for operators (FIRST_RUN P2 #8).
export function formatPhaseLabel(s) {
  if (!s) return "";
  if (isUnseeded(s)) {
    const detail = s.setup_state ? " · " + s.setup_state : "";
    return "setup needed · Local dev" + detail;
  }
  if (s.phase === "ready") return "operational";
  if (s.phase === "degraded") return "degraded";
  return s.phase || "";
}

export function sevClass(sev) { return sev === "block" ? "bad" : sev === "warn" ? "warn" : "ok"; }

// scheduleDockerRecheck re-polls Status once after a short delay while Docker is
// in the "starting/busy" phase, without stacking timers across re-renders.
let dockerRecheckTimer = null;
export function scheduleDockerRecheck() {
  if (dockerRecheckTimer) return;
  dockerRecheckTimer = setTimeout(() => { dockerRecheckTimer = null; hooks.refresh(); }, 4000);
}

// scheduleUnseededRecheck polls while setup is in progress (wizard in browser or reset running).
let unseededRecheckTimer = null;
export function scheduleUnseededRecheck() {
  if (unseededRecheckTimer) return;
  unseededRecheckTimer = setTimeout(() => { unseededRecheckTimer = null; hooks.refresh(); }, 5000);
}

// Site reachability is resolved by the Go backend (reliable host-side probe);
// the webview's own fetch() is unreliable for this.
export async function siteBase() {
  const app = (window.go && window.go.main && window.go.main.App) || null;
  if (app && app.SiteBase) { try { return await app.SiteBase(); } catch (_) {} }
  return (shared.lastStatus && shared.lastStatus.frontend_url) || "";
}

// gotoRoute navigates the app window to a site route. If WebView2 blocks
// in-window navigation to an external origin, falls back to the system browser.
export async function gotoRoute(route) {
  const base = await siteBase();
  if (!base) { showConsole("The site isn't reachable yet — start the stack from Lifecycle, then try again.\n"); return; }
  try {
    window.location.assign(base + (await withConsoleMarker(route)));
  } catch (_) {
    const app = (window.go && window.go.main && window.go.main.App) || null;
    if (app && app.OpenSiteExternal) app.OpenSiteExternal(route);
  }
}

// withConsoleMarker appends ?lfconsole=<token> so the navigated-to site knows it
// was opened by this Console and can talk back to it (the control channel).
// See docs/plans/CONSOLE_SITE_CONTROL_CHANNEL.md.
export async function withConsoleMarker(route) {
  const app = (window.go && window.go.main && window.go.main.App) || null;
  if (!app || !app.ConsoleMarker) return route;
  let token = "";
  try { token = await app.ConsoleMarker(); } catch (_) {}
  if (!token) return route;
  return route + (route.includes("?") ? "&" : "?") + "lfconsole=" + encodeURIComponent(token);
}
