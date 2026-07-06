// lib/fmt.js — typed data formatting.
//
// Two provenances, kept faithful to both:
//  · The Console's original formatters (fmtDur/fmtDurLong/fmtEta/fmtRate) are
//    lifted VERBATIM from the pre-refactor main.js — every existing readout
//    keeps its exact rendering.
//  · The GameTheme canonical rules (usd/count/pct/bytes/relTime/stamp) are
//    ported from the web app's formatter modules (see scratchpad
//    gametheme-details.md §3) so the Console displays typed data the same way
//    the site does: compact $K/$M rollups, 4-decimal sub-dollar costs,
//    em-dash for absent values, one-decimal percentages, 1024-base bytes.

// --- Console originals (verbatim) ---------------------------------------

// fmtDur renders a millisecond duration compactly (312ms / 4.2s / 42s).
export function fmtDur(ms) {
  if (ms < 1000) return Math.round(ms) + "ms";
  const s = ms / 1000;
  return (s < 10 ? s.toFixed(1) : Math.round(s)) + "s";
}

// fmtDurLong renders longer spans (8.2s / 42s / 12m / 1.5h).
export function fmtDurLong(ms) {
  const s = (Number(ms) || 0) / 1000;
  if (s < 90) return (s < 10 ? s.toFixed(1) : Math.round(s)) + "s";
  const m = s / 60;
  if (m < 90) return Math.round(m) + "m";
  return (m / 60).toFixed(1) + "h";
}

// fmtEta renders a minutes-based ETA (<1 min / 42 min / 2.5 h).
export function fmtEta(min) {
  if (min < 1) return "<1 min";
  if (min < 90) return Math.round(min) + " min";
  const h = min / 60;
  return (h < 10 ? h.toFixed(1) : Math.round(h)) + " h";
}

// fmtRate renders a tokens/sec figure compactly (1,240 / 42 / 3.5).
export function fmtRate(n) {
  n = Number(n) || 0;
  if (n >= 1000) return Math.round(n).toLocaleString();
  if (n >= 10) return n.toFixed(0);
  return n.toFixed(1);
}

// --- GameTheme canonical rules (ported) ----------------------------------

// usd: big rollups compact at 2 decimals; >= $1 shows 2 decimals; sub-dollar
// shows 4; absent shows an em-dash; `estimate` prefixes ~.
export function usd(v, { estimate = false } = {}) {
  if (v == null || !isFinite(Number(v))) return "—";
  const n = Number(v);
  const pre = estimate ? "~" : "";
  if (n >= 1_000_000) return pre + "$" + (n / 1_000_000).toFixed(2) + "M";
  if (n >= 1_000) return pre + "$" + (n / 1_000).toFixed(2) + "K";
  if (n >= 1) return pre + "$" + n.toFixed(2);
  return pre + "$" + n.toFixed(4);
}

// count: large-number compaction (1.2M / 3.4K / 812). null -> "0".
export function count(n) {
  if (n == null || !isFinite(Number(n))) return "0";
  const v = Number(n);
  if (v >= 1_000_000) return (v / 1_000_000).toFixed(1) + "M";
  if (v >= 1_000) return (v / 1_000).toFixed(1) + "K";
  return Math.round(v).toLocaleString();
}

// countDash: like count, but 0/absent renders as an em-dash — use where a
// zero would read as "broken" rather than as good news.
export function countDash(n) {
  if (!n) return "—";
  return count(n);
}

// pct: one decimal place everywhere (the sitewide rule).
export function pct(v) {
  if (v == null || !isFinite(Number(v))) return "—";
  return Number(v).toFixed(1) + "%";
}

// bytes: base 1024; values >= 10 (or unit B) show 0 decimals, else 1.
export function bytes(n) {
  const v = Number(n);
  if (!v || v <= 0 || !isFinite(v)) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0, x = v;
  while (x >= 1024 && i < units.length - 1) { x /= 1024; i++; }
  const digits = i === 0 || x >= 10 ? 0 : 1;
  return x.toFixed(digits) + " " + units[i];
}

// relTime: compact relative time for dense cards/feeds
// (just now / 4m ago / 3h ago / 2d ago / 1w ago / 3mo ago / 1y ago).
export function relTime(iso) {
  const d = new Date(iso);
  if (!iso || isNaN(d.getTime())) return "Unknown";
  const s = Math.max(0, (Date.now() - d.getTime()) / 1000);
  if (s < 60) return "just now";
  const m = s / 60;
  if (m < 60) return Math.floor(m) + "m ago";
  const h = m / 60;
  if (h < 24) return Math.floor(h) + "h ago";
  const days = h / 24;
  if (days < 7) return Math.floor(days) + "d ago";
  const w = days / 7;
  if (w < 4) return Math.floor(w) + "w ago";
  const mo = days / 30;
  if (mo < 12) return Math.floor(mo) + "mo ago";
  return Math.floor(days / 365) + "y ago";
}

// stamp: timeline-style timestamp (Jul 2, 10:09 PM), and range() renders
// "start → end" or "start → now" for open-ended spans.
export function stamp(iso) {
  const d = new Date(iso);
  if (!iso || isNaN(d.getTime())) return "Unknown";
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}
export function range(startIso, endIso) {
  return stamp(startIso) + " → " + (endIso ? stamp(endIso) : "now");
}
