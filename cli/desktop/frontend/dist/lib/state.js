// lib/state.js — the ONLY cross-view mutable state, plus late-bound shell hooks.
//
// ES-module live bindings can't be reassigned from another module, so the
// pre-refactor pattern of top-level `let`s poked from elsewhere (e.g.
// invalidateStackCaches nulling laborforge's statsCache and setup's
// resetEcoList) becomes a shared object whose PROPERTIES are mutated.
// Views own their local state; only genuinely cross-view items live here.
//
// The `hooks` slots break what would otherwise be import cycles: infra
// modules (console/ops) need the router's navigate and the shell's refresh,
// which live in main.js — main.js installs them at boot, before any call
// can happen.

export const shared = {
  // Last Status() payload — read by the router/headline and several views.
  lastStatus: null,

  // Router state: which view is showing, and a monotonically-increasing
  // generation counter. Every async render path captures the gen before
  // awaiting and bails if it changed — the guard against painting a stale
  // response into a view the user has already left.
  currentView: "overview",
  viewRenderGen: 0,

  // Streamed-operation snapshot (mirrors Go OpStatus): { kind, label,
  // running, ok, lines, log_path }. Owned by lib/ops.js; readable anywhere.
  op: null,

  // Set when an update finished and the Console should offer Relaunch.
  relaunchPending: false,

  // Onboarding "close the loop": justSeeded is set by setup.js after a
  // successful reset; the shell consumes it once the stack reports ready to
  // hand the user off to Overview (instead of stranding them on Setup).
  // seedWelcome then tells Overview to show the "you're set up — open your
  // platform" first-login card until the user acts on / dismisses it.
  justSeeded: false,
  seedWelcome: false,

  // Cross-view caches, invalidated together after any stack mutation.
  statsCache: null,     // laborforge nav badge stats
  resetEcoList: null,   // setup's ecosystem roster

  // Dev-only launcher-stage preview (Ctrl+Alt+1..6 in main.js; 0 clears).
  // When set, the shell renders THIS stage's chrome instead of the derived
  // one, and views/welcome.js fakes the matching sub-stage — lets every
  // launcher state be previewed without touching the running stack.
  stagePreview: null,
};

// Shell hooks — installed by main.js at boot (installShellHooks). Calling
// them before boot is a bug; the throwing defaults make that loud.
export const hooks = {
  navigate: (name) => { throw new Error("shell hooks not installed (navigate " + name + ")"); },
  refresh: () => { throw new Error("shell hooks not installed (refresh)"); },
  refreshVersion: () => {},
  offerRelaunch: () => {},
  updateStatus: (_text, _sev) => {}, // footer status line (main.js installs)
};

export function installShellHooks(h) {
  Object.assign(hooks, h);
}

// invalidateStackCaches — after a reset/rebuild/update the platform's shape
// may have changed; drop cross-view caches so the next render re-reads.
export function invalidateStackCaches() {
  shared.statsCache = null;
  shared.resetEcoList = null;
}
