// views/integrations.js — Monitor → Integrations: the audit surface for every
// external integration the platform can use. Review-oriented, not
// configuration: what EXISTS (catalog), what's CONFIGURED (and via which
// credential layer — file / db / env), what's actually USED (7-day calls,
// cost, tokens, last-used), and what's UNHEALTHY (circuit breakers,
// degradations). Key material never reaches this view — the platform half is
// the scrubbed /api/public/integrations-audit endpoint; the host half
// (file-layer keys, local model engine) is read directly by the Console.
//
// Degrades gracefully: with the platform API down the host block still
// renders, so a stopped/unseeded stack still gets a useful audit.

import { getApp } from "../lib/app.js";
import { el, viewFlow, sectionCard, intro, button, safe } from "../ui/layout.js";
import { statusPill, metricTile, dataTable, chip, note, skeleton, emptyState } from "../ui/components.js";
import { filterBar } from "../ui/picker.js";
import { usd, count, relTime } from "../lib/fmt.js";

const DOMAIN_LABELS = {
  llm: "Language models",
  search: "Search & knowledge",
  voice: "Voice",
  video: "Video",
  email: "Email",
  messaging: "Messaging channels",
  comms: "Team chat",
  phone: "Phone (SMS/voice)",
  calendar: "Calendar",
  project: "Project & issues",
  storage: "Storage",
  social: "Social publishing",
  sso: "SSO / login",
  payments: "Payments",
  registry: "Skill registries",
  federation: "Federation",
  agents: "External agents",
  other: "Other",
};
const DOMAIN_ORDER = ["llm", "search", "voice", "video", "email", "messaging", "comms", "phone", "calendar", "project", "storage", "social", "sso", "payments", "registry", "federation", "agents", "other"];

let integBusy = false;

function viewIntegrations(v) {
  const bar = el("div", "overview-bar");
  const left = el("div", "ob-left");
  const fresh = el("span", "ob-fresh"); fresh.id = "integ-fresh";
  fresh.textContent = "Auditing…";
  left.appendChild(fresh);
  bar.appendChild(left);
  const refresh = button("Refresh", false, () => loadIntegrations());
  refresh.classList.add("ob-refresh");
  bar.appendChild(refresh);

  const body = el("div"); body.id = "integ-body";
  body.innerHTML = skeleton({ lines: 6 });

  v.appendChild(viewFlow([
    intro(
      "Everything the platform can talk to — which integrations are configured (and through which " +
      "credential layer), what's actually being used, and what's unhealthy. Review and audit only: " +
      "configure LLM keys in <b>Setup → Models &amp; providers</b>; tenant-level providers live in the platform's settings."),
    bar,
    body,
  ]));
  loadIntegrations();
}

// rowState maps an integration to the canonical lifecycle vocabulary:
// breaker/degradation are faults; configured is healthy (with an Active/
// Configured label split by recent use); unconfigured is intentionally-off.
function rowState(i) {
  if (i.breaker && i.breaker !== "closed") return { state: "blocked", label: "Breaker " + i.breaker };
  if (i.degraded) return { state: "degraded", label: "Degraded" };
  if (i.configured) return { state: "healthy", label: (i.calls_7d || 0) > 0 ? "Active" : "Configured" };
  return { state: "disabled", label: "Not set up" };
}

async function loadIntegrations() {
  if (integBusy) return;
  integBusy = true;
  try {
    const app = getApp();
    let host = document.getElementById("integ-body");
    if (!app || !app.IntegrationsAudit) {
      if (host) host.innerHTML = emptyState("Rebuild the console app to enable the integrations audit.");
      return;
    }
    const r = await safe(() => app.IntegrationsAudit(), null);
    // Re-fetch after the await — the view may have re-rendered.
    host = document.getElementById("integ-body");
    if (!host) return;
    if (!r) { host.innerHTML = emptyState("Audit unavailable — try Refresh."); return; }
    host.replaceChildren();

    const fresh = document.getElementById("integ-fresh");
    if (fresh) {
      fresh.textContent = "Audited " + new Date().toLocaleTimeString() +
        (r.posture ? " · posture: " + r.posture : "");
    }

    const items = r.integrations || [];
    if (r.reachable && items.length) {
      const configured = items.filter((i) => i.configured);
      const active = items.filter((i) => (i.calls_7d || 0) > 0);
      const breakers = items.filter((i) => i.breaker && i.breaker !== "closed");
      const spend = items.reduce((a, i) => a + (i.cost_7d_usd || 0), 0);

      const tiles = el("div", "snap-grid hero-grid");
      tiles.innerHTML =
        metricTile({ label: "Configured", value: `${configured.length}/${items.length}` }) +
        metricTile({ label: "Active (7d)", value: String(active.length) }) +
        (spend > 0 ? metricTile({ label: "Spend (7d)", value: usd(spend) }) : "") +
        (breakers.length ? metricTile({ label: "Breakers open", value: String(breakers.length), tone: "error" }) : "");
      host.appendChild(sectionCard("At a glance", null, tiles));

      if (breakers.length) {
        const warn = el("div");
        warn.innerHTML = note(
          breakers.map((b) => `${b.label || b.key}: breaker ${b.breaker}`).join(" · "),
          { sev: "warning", title: "Circuit breakers open" });
        host.appendChild(warn);
      }

      // One unified, filterable table across all domains — scales past a screen
      // of per-domain tables and lets you scan/audit the whole surface at once.
      // The Domain column + facet preserves per-domain focus without N sections.
      const cols = [
        { key: "label", label: "Integration" },
        { key: "domain", label: "Domain", render: (v2) => DOMAIN_LABELS[v2 || "other"] || v2 || "—" },
        { key: "state", label: "Status", render: (_v, row) => { const s = rowState(row); return statusPill(s.state, { label: s.label }); } },
        { key: "sources", label: "Source", render: (v2) => (v2 || []).map((s) => chip(s)).join(" ") },
        { key: "calls_7d", label: "Calls 7d", align: "right", render: (v2) => (v2 ? count(v2) : "—") },
        { key: "errors_7d", label: "Errors", align: "right", render: (v2) => (v2 ? String(v2) : "—") },
        { key: "cost_7d_usd", label: "Cost 7d", align: "right", render: (v2) => (v2 ? usd(v2) : "—") },
        { key: "last_used", label: "Last used", render: (v2) => (v2 ? relTime(v2) : "—") },
      ];

      const tableHost = el("div", "integ-table-host");
      const paint = (matchFn) => {
        const rows = matchFn ? items.filter(matchFn) : items;
        tableHost.innerHTML = rows.length ? dataTable({ cols, rows }) : emptyState("No integrations match the filter.");
      };

      const presentDomains = DOMAIN_ORDER.filter((d) => items.some((i) => (i.domain || "other") === d));
      const facets = [
        { label: "Domain", options: presentDomains.map((d) => ({ id: d, label: DOMAIN_LABELS[d] || d, test: (i) => (i.domain || "other") === d })) },
        { label: "Status", options: [
          { id: "healthy", label: "Configured", test: (i) => rowState(i).state === "healthy" },
          { id: "degraded", label: "Degraded", test: (i) => rowState(i).state === "degraded" },
          { id: "blocked", label: "Breaker open", test: (i) => rowState(i).state === "blocked" },
          { id: "disabled", label: "Not set up", test: (i) => rowState(i).state === "disabled" },
        ] },
      ];
      const bar = filterBar({
        placeholder: "Filter integrations…",
        facets,
        searchText: (i) => (i.label || "") + " " + (i.key || "") + " " + (i.domain || ""),
        onChange: (matchFn) => paint(matchFn),
      });

      const inner = el("div");
      inner.appendChild(bar);
      inner.appendChild(tableHost);
      paint(null);
      host.appendChild(sectionCard("Integrations (" + items.length + ")", null, inner));
    } else {
      const info = el("div");
      info.innerHTML = note(
        "The platform API isn't reachable — showing host-level state only. Start the stack (and seed it) for the full catalog, usage, and health audit.",
        { sev: "info", title: "Host view" });
      host.appendChild(info);
    }

    // Host truths — always rendered.
    const hostBody = el("div");
    const h = r.host || {};
    const engineRow = el("div", "integ-host-row");
    engineRow.innerHTML =
      `<span class="integ-host-label">Local model engine (Ollama)</span>` +
      statusPill(h.ollama_alive ? "healthy" : "blocked", { label: h.ollama_alive ? "Running" : "Unreachable" });
    hostBody.appendChild(engineRow);
    const keysRow = el("div", "integ-host-row");
    const provChips = (h.file_providers || [])
      .map((p) => chip(p.label || p.name, { color: p.configured ? "success" : "default", title: p.configured ? "Key present in config/api_keys.yaml" : "No key in config/api_keys.yaml" }))
      .join(" ");
    keysRow.innerHTML = `<span class="integ-host-label">File-layer LLM keys</span><span class="chips">${provChips || emptyState("none")}</span>`;
    hostBody.appendChild(keysRow);
    host.appendChild(sectionCard("Host", "What this machine provides directly", hostBody));
  } finally {
    integBusy = false;
  }
}

export default {
  id: "integrations",
  title: "Integrations",
  render: viewIntegrations,
};
