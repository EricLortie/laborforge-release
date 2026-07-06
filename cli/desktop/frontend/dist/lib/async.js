// lib/async.js — timing/fetch discipline shared by every view.
//
// These encode the Console's hard-won liveness rules (see
// scratchpad/console-architecture.md "Preserved behavioral patterns"):
// a hung backend call must never stick a panel on "Loading…", a slow
// expensive read must never block a render pass, and a poll tick must
// never stack on top of a still-running one.

// withTimeout resolves to null if the promise doesn't settle in `ms` — a hard
// backstop so no single call can hang a pass forever and, with the in-flight
// guard, stick a card on "Loading…" permanently. The underlying Go call keeps
// running; the next pass just uses fresh data.
export function withTimeout(p, ms) {
  return Promise.race([p, new Promise((res) => setTimeout(() => res(null), ms))]);
}

// parallelCall wraps an optional binding call for use inside Promise.all:
// missing binding → resolved null; rejection → null; hung → null after 12s.
export function parallelCall(fn, ms = 12000) {
  return fn ? withTimeout(Promise.resolve().then(fn).catch(() => null), ms) : Promise.resolve(null);
}

// backgroundCache generalizes the Backlog pattern: `reader()` NEVER blocks —
// it returns the last good value immediately (null before first fill) and, if
// the value is stale and no fetch is in flight, kicks a background refresh.
// Use for reads that are too heavy for a per-tick await (audit shells, census).
export function backgroundCache(fetcher, { ttl = 15000 } = {}) {
  let cache = { at: 0, val: null };
  let pending = false;
  return function read() {
    const now = Date.now();
    if ((!cache.val || now - cache.at > ttl) && !pending) {
      pending = true;
      Promise.resolve()
        .then(fetcher)
        .then((v) => { if (v) cache = { at: Date.now(), val: v }; })
        .catch(() => {})
        .finally(() => { pending = false; });
    }
    return cache.val;
  };
}

// ttlCache: awaitable memo for reads that are cheap enough to await but not
// per-tick (e.g. model catalog). First caller pays; others within ttl reuse.
export function ttlCache(fetcher, { ttl = 60000 } = {}) {
  let cache = { at: 0, val: null };
  let inflight = null;
  return async function read() {
    const now = Date.now();
    if (cache.val && now - cache.at <= ttl) return cache.val;
    if (!inflight) {
      inflight = Promise.resolve()
        .then(fetcher)
        .then((v) => { if (v) cache = { at: Date.now(), val: v }; return cache.val; })
        .catch(() => cache.val)
        .finally(() => { inflight = null; });
    }
    return inflight;
  };
}

// Poller: the one sanctioned way for a view to poll. Runs `fn` immediately,
// then every `intervalMs`; a tick is SKIPPED (not queued) while the previous
// one is still running — the in-flight guard that stopped the API-saturation
// bug. stop() is idempotent; views MUST call it from unmount().
export class Poller {
  constructor(fn, intervalMs) {
    this.fn = fn;
    this.intervalMs = intervalMs;
    this.timer = null;
    this.busy = false;
    this.stopped = false;
  }
  start() {
    if (this.timer || this.stopped) return this;
    const tick = async () => {
      if (this.busy) return;
      this.busy = true;
      try { await this.fn(); } catch { /* a failed tick must not kill the poll */ }
      finally { this.busy = false; }
    };
    tick();
    this.timer = setInterval(tick, this.intervalMs);
    return this;
  }
  stop() {
    this.stopped = true;
    if (this.timer) { clearInterval(this.timer); this.timer = null; }
  }
}
