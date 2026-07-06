// lib/app.js — access to the Wails-bound Go backend and runtime events.
//
// Every binding call MUST keep the pre-refactor feature-detection style:
// `const app = getApp(); if (app && app.SomeMethod) ...` — the Console runs
// against mixed backend builds (an older Go binary may lack newer methods)
// and a missing binding must degrade to "panel absent", never a throw.

export function getApp() {
  return (window.go && window.go.main && window.go.main.App) || null;
}

// onEvent subscribes to a Wails runtime event stream (the Go side's
// runtime.EventsEmit). Returns an unsubscribe fn (no-op if runtime absent).
// The four app-lifetime op streams (bootstrap/reset/smoke/tuning) are wired
// once at boot in main.js and deliberately NEVER unsubscribed — they feed the
// shared console buffer regardless of which view is showing.
export function onEvent(name, handler) {
  if (window.runtime && window.runtime.EventsOn) {
    window.runtime.EventsOn(name, handler);
    return () => {
      try { window.runtime.EventsOff && window.runtime.EventsOff(name); } catch { /* best-effort */ }
    };
  }
  return () => {};
}

// openExternal opens a URL in the system browser via the Go side when
// available (BrowserOpenURL), falling back to window.open.
export function openExternal(url) {
  if (window.runtime && window.runtime.BrowserOpenURL) {
    window.runtime.BrowserOpenURL(url);
  } else {
    window.open(url, "_blank");
  }
}
