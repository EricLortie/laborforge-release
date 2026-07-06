// ui/components.js — the Console's reusable component layer.
//
// Vanilla-JS port of the GameTheme data-display primitives (spec:
// scratchpad/gametheme-details.md). Components are functions returning HTML
// strings that ESCAPE EVERY DATA INPUT internally — a view can interpolate
// component output without re-escaping. Anything a caller passes as
// pre-built trusted markup goes through the named `html` option fields,
// which are documented per component.
//
// Automation contract (kept byte-identical to the web GameTheme so agent
// tooling grips both surfaces): every component root carries
// `data-game-component="<name>"`, plus the shared state attributes
// (data-severity / data-tone / data-variant / data-size / data-interactive /
// data-selected / data-disabled / data-loading) that global CSS hooks in
// theme/game-tokens.css style automatically.
//
// Color plumbing: components set `--tone` / `--tone-glow` / `--tone-dim`
// custom properties inline from the canonical severity maps; the CSS rules
// in style.css consume those, so one rule serves every severity.

import { esc } from "../lib/dom.js";

// --- Canonical maps (single source of truth, mirrors GameBadge/StatusPill) --

// Badge/dot severity vocabulary → token triple.
export const SEVERITY = {
  primary: { base: "var(--game-primary)", dim: "var(--game-primary-dim)", glow: "var(--game-primary-glow)" },
  success: { base: "var(--game-success)", dim: "var(--game-success-dim)", glow: "var(--game-success-glow)" },
  warning: { base: "var(--game-warning)", dim: "var(--game-warning-dim)", glow: "var(--game-warning-glow)" },
  error:   { base: "var(--game-danger)",  dim: "var(--game-danger-dim)",  glow: "var(--game-danger-glow)" },
  info:    { base: "var(--game-info)",    dim: "var(--game-info-dim)",    glow: "var(--game-info-glow)" },
  neutral: { base: "var(--game-text-muted)", dim: "var(--game-text-muted)", glow: "rgba(161,176,210,0.18)" },
};

// Lifecycle state vocabulary (mirrors backend LifecycleState / web StatusPill).
// `disabled` is deliberately NOT red — intentionally-off is not a fault.
export const LIFECYCLE = {
  healthy:  { label: "Healthy",  tip: "Operational, no known issues",                                        base: "var(--game-success)",  dim: "var(--game-success-dim)",  glow: "var(--game-success-glow)",  darkText: true },
  degraded: { label: "Degraded", tip: "Operating with reduced capacity — auto-recovery expected",            base: "var(--game-degraded)", dim: "var(--game-degraded-dim)", glow: "var(--game-degraded-glow)", darkText: true },
  blocked:  { label: "Blocked",  tip: "Cannot operate due to a structural issue — operator action required", base: "var(--game-danger)",   dim: "var(--game-danger-dim)",   glow: "var(--game-danger-glow)",   darkText: false },
  disabled: { label: "Disabled", tip: "Intentionally turned off",                                            base: "var(--game-disabled)", dim: "var(--game-disabled-dim)", glow: "var(--game-disabled-glow)", darkText: false },
  unknown:  { label: "Unknown",  tip: "State could not be determined yet",                                   base: "var(--game-unknown)",  dim: "var(--game-unknown-dim)",  glow: "var(--game-unknown-glow)",  darkText: false },
};

function sev(name) { return SEVERITY[name] || SEVERITY.neutral; }
function life(name) { return LIFECYCLE[name] || LIFECYCLE.unknown; }
function toneStyle(t) { return `--tone:${t.base};--tone-dim:${t.dim};--tone-glow:${t.glow}`; }
function dataAttrs(extra) {
  let out = "";
  for (const [k, v] of Object.entries(extra || {})) {
    if (v == null) continue;
    out += ` data-${esc(k)}="${esc(String(v))}"`;
  }
  return out;
}

// --- Primitives -----------------------------------------------------------

// statusDot — compact colored dot; tone ∈ SEVERITY keys.
export function statusDot(tone = "neutral", { size = "md", pulse = false, title = "" } = {}) {
  return `<span class="g-dot g-dot-${esc(size)}${pulse ? " g-pulse" : ""}" role="status"
    data-game-component="status-dot" data-tone="${esc(tone)}" data-size="${esc(size)}"
    style="${toneStyle(sev(tone))}"${title ? ` title="${esc(title)}"` : ""}></span>`;
}

// statusPill — canonical lifecycle pill; state ∈ LIFECYCLE keys.
export function statusPill(state = "unknown", { size = "sm", variant = "soft", label = null, title = null } = {}) {
  const cfg = life(state);
  return `<span class="g-pill g-pill-${esc(size)} g-pill-${esc(variant)}${cfg.darkText ? " g-darktext" : ""}"
    data-game-component="status-pill" data-severity="${esc(state)}" data-variant="${esc(variant)}" data-size="${esc(size)}"
    style="${toneStyle(cfg)}" title="${esc(title ?? cfg.tip)}">${esc(label ?? cfg.label)}</span>`;
}

// badge — labelled status chip; sevName ∈ SEVERITY keys.
export function badge(text, { sev: sevName = "neutral", variant = "soft", size = "sm", pulse = false, title = "" } = {}) {
  return `<span class="g-badge g-badge-${esc(size)} g-badge-${esc(variant)}${pulse ? " g-pulse" : ""}"
    data-game-component="badge" data-severity="${esc(sevName)}" data-variant="${esc(variant)}" data-size="${esc(size)}"
    style="${toneStyle(sev(sevName))}"${title ? ` title="${esc(title)}"` : ""}>${esc(text)}</span>`;
}

// chip — small tag; interactive when `action` given (delegated data-action).
export function chip(text, { color = "default", variant = "soft", action = null, data = {}, selected = false, title = "" } = {}) {
  const tone = color === "default" ? SEVERITY.neutral : sev(color === "danger" ? "error" : color);
  const tag = action ? "button" : "span";
  return `<${tag} class="g-chip g-chip-${esc(variant)}"
    data-game-component="chip" data-color="${esc(color)}" data-variant="${esc(variant)}"
    ${action ? `data-action="${esc(action)}" data-interactive="true"` : ""}${dataAttrs(data)}
    ${selected ? `data-selected="true"` : ""}
    style="${toneStyle(tone)}"${title ? ` title="${esc(title)}"` : ""}>${esc(text)}</${tag}>`;
}

// metricTile — single-stat card (GameMetricCard). `tone` accents the value;
// `trend` ∈ up/down/flat renders the trend badge.
export function metricTile({ label, value, sub = "", tone = null, trend = null, title = "" } = {}) {
  const t = tone ? sev(tone) : null;
  return `<div class="g-metric" data-game-component="metric-card"${trend ? ` data-trend="${esc(trend)}"` : ""}
    ${t ? `style="${toneStyle(t)}"` : ""}${title ? ` title="${esc(title)}"` : ""}>
    <div class="g-metric-value${t ? " g-metric-toned" : ""}">${esc(value)}</div>
    <div class="g-metric-label">${esc(label)}</div>
    ${sub ? `<div class="g-metric-sub">${esc(sub)}</div>` : ""}
  </div>`;
}

// note — inline alert (GameAlert): left accent bar, glow-tinted background.
// `htmlMessage` (trusted, pre-escaped by caller) wins over `message`.
export function note(message, { sev: sevName = "info", title = "", htmlMessage = null } = {}) {
  return `<div class="g-note" role="alert" data-game-component="alert" data-severity="${esc(sevName)}"
    style="${toneStyle(sev(sevName))}">
    ${title ? `<div class="g-note-title">${esc(title)}</div>` : ""}
    <div class="g-note-msg">${htmlMessage != null ? htmlMessage : esc(message)}</div>
  </div>`;
}

// progressBar — value clamped 0–100; label optional; tone colors the fill.
export function progressBar({ value = 0, label = "", tone = "primary", size = "md", striped = false } = {}) {
  const v = Math.max(0, Math.min(100, Number(value) || 0));
  return `<div class="g-progress-wrap" data-game-component="progress-bar" data-value="${Math.round(v)}" data-size="${esc(size)}">
    ${label ? `<div class="g-progress-head"><span class="g-progress-label">${esc(label)}</span><span class="g-progress-val">${Math.round(v)}%</span></div>` : ""}
    <div class="g-progress g-progress-${esc(size)}" style="${toneStyle(sev(tone))}">
      <div class="g-progress-fill${striped ? " g-progress-striped" : ""}" style="width:${v}%"></div>
    </div>
  </div>`;
}

// dataTable — typed table. cols: [{key, label, align?, render?(cell,row)}].
// Cell values are escaped; a col.render returning markup is TRUSTED (it is
// expected to compose other components / esc() its data).
export function dataTable({ cols = [], rows = [], empty = "No data available" } = {}) {
  const head = cols.map((c) => `<th${c.align ? ` style="text-align:${esc(c.align)}"` : ""}>${esc(c.label)}</th>`).join("");
  const body = rows.length
    ? rows.map((r) => `<tr>${cols.map((c) => {
        const cell = c.render ? c.render(r[c.key], r) : esc(r[c.key] ?? "");
        return `<td${c.align ? ` style="text-align:${esc(c.align)}"` : ""}>${cell}</td>`;
      }).join("")}</tr>`).join("")
    : `<tr><td class="g-table-empty" colspan="${cols.length || 1}">${esc(empty)}</td></tr>`;
  return `<div class="g-table-wrap" data-game-component="data-table" data-row-count="${rows.length}">
    <table class="g-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>
  </div>`;
}

// kvRow / kvGrid — label:value pairs. `htmlValue` is trusted caller markup.
export function kvRow(label, value, { htmlValue = null, title = "" } = {}) {
  return `<div class="g-kv"${title ? ` title="${esc(title)}"` : ""}>
    <span class="g-kv-label">${esc(label)}</span>
    <span class="g-kv-value">${htmlValue != null ? htmlValue : esc(value)}</span>
  </div>`;
}
export function kvGrid(pairs) {
  return `<div class="g-kv-grid">${pairs.map((p) => kvRow(p[0], p[1], p[2] || {})).join("")}</div>`;
}

// card — panel container with the Console's existing head/body pattern,
// upgraded to the GameTheme surface treatment. `bodyHtml`/`footHtml` are
// trusted caller markup (views compose components into them).
export function card({ title = "", sub = "", bodyHtml = "", footHtml = "", id = "" } = {}) {
  return `<section class="g-card" data-game-component="card"${id ? ` id="${esc(id)}"` : ""}>
    ${title ? `<div class="g-card-head"><h2>${esc(title)}</h2>${sub ? `<span class="g-card-sub">${esc(sub)}</span>` : ""}</div>` : ""}
    <div class="g-card-body">${bodyHtml}</div>
    ${footHtml ? `<div class="g-card-foot">${footHtml}</div>` : ""}
  </section>`;
}

// emptyState / spinner / skeleton — consistent placeholders.
export function emptyState(text = "No data available") {
  return `<div class="g-empty" data-game-component="empty-state">${esc(text)}</div>`;
}
export function spinner(label = "Loading…") {
  return `<div class="g-spin" data-game-component="spinner" data-loading="true"><span class="g-spin-ring"></span>${esc(label)}</div>`;
}
// skeleton — shimmer placeholder bars where the incoming card's shape is
// known; prefer over spinner for content-shaped loads (GameDataTable's
// loading-skeleton convention).
export function skeleton({ lines = 3, height = 12 } = {}) {
  const widths = [92, 68, 80, 55];
  const bars = Array.from({ length: lines }, (_, i) =>
    `<div class="g-skel" style="height:${Number(height) || 12}px;width:${widths[i % widths.length]}%"></div>`
  ).join("");
  return `<div class="g-skel-group" data-game-component="skeleton" data-loading="true">${bars}</div>`;
}

// btn — action button emitting data-action for delegated handling.
// kind ∈ primary | secondary | ghost | danger.
export function btn(label, { kind = "secondary", action = "", data = {}, disabled = false, title = "", id = "" } = {}) {
  return `<button class="g-btn g-btn-${esc(kind)}" data-game-component="button"
    ${action ? `data-action="${esc(action)}"` : ""}${dataAttrs(data)}${id ? ` id="${esc(id)}"` : ""}
    ${disabled ? `disabled data-disabled="true"` : ""}${title ? ` title="${esc(title)}"` : ""}>${esc(label)}</button>`;
}
