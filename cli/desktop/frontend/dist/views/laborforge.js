// views/laborforge.js — the LaborForge tab: a panel of nested deep-links into
// the live site (mirrors the product's public nav), with lazy-loaded stat
// badges pulled from /api/public/stats. Migrated verbatim from the
// pre-refactor main.js lines 9-36 (LABORFORGE_SECTIONS), 1763-1785
// (viewLaborforge), and 1846-1855 (loadStats). statsCache moved to
// shared.statsCache (lib/state.js) so invalidateStackCaches can clear it
// after a reset. Dropped (dead pre-refactor): none in these ranges.

import { getApp } from "../lib/app.js";
import { shared } from "../lib/state.js";
import { gotoRoute } from "../lib/status.js";
import { el, sectionCard, viewFlow, actionRow, intro, button } from "../ui/layout.js";
import { emptyState } from "../ui/components.js";

// LaborForge panel: mirrors the product's public nav, with stat keys (from
// /api/public/stats `_flat`) for badges.
const LABORFORGE_SECTIONS = [
  { head: "Explore", items: [
    { label: "Discover", route: "/discover" },
    { label: "Agents", route: "/discover/agents", stat: "agents" },
    { label: "Projects", route: "/discover/projects", stat: "projects_total" },
  ]},
  { head: "Library", items: [
    { label: "Content", route: "/discover/content", stat: "content" },
    { label: "Images", route: "/discover/images" },
    { label: "Audio", route: "/discover/audio" },
  ]},
  { head: "Work", items: [
    { label: "Jobs", route: "/discover/jobs", stat: "job_installs" },
    { label: "Skills", route: "/discover/skills" },
    { label: "Workflows", route: "/discover/workflows", stat: "workflows" },
    { label: "MCP Servers", route: "/discover/mcp-servers", stat: "mcp_servers" },
  ]},
  { head: "Community", items: [
    { label: "Feed", route: "/discover/feed" },
    { label: "Rooms", route: "/discover/rooms", stat: "social_rooms" },
    { label: "Conversations", route: "/discover/conversations", stat: "conversations" },
  ]},
  { head: "Platform", items: [
    { label: "Status", route: "/status" },
    { label: "Stats", route: "/stats" },
    { label: "Overview", route: "/dashboard" },
  ]},
];

function viewLaborforge(v) {
  if (!shared.lastStatus || !shared.lastStatus.docker_running) {
    const body = el("div");
    body.innerHTML = emptyState("Start the stack to browse the platform.");
    v.appendChild(viewFlow([
      sectionCard("Unavailable", null, body),
    ]));
    return;
  }
  const cards = [intro(
    "Shortcuts into the running platform, grouped the way the site is. Each button opens " +
    "that page in LaborForge; the small numbers are live counts pulled from your stack. " +
    "(Fixing platform issues moved to <b>Operate → Health</b>.)")];
  for (const sec of LABORFORGE_SECTIONS) {
    const row = actionRow();
    for (const it of sec.items) {
      const b = button(it.label, false, () => gotoRoute(it.route));
      if (it.stat) { const badge = el("span", "badge"); badge.dataset.stat = it.stat; badge.textContent = "·"; b.appendChild(badge); }
      row.appendChild(b);
    }
    cards.push(sectionCard(sec.head, null, row));
  }
  v.appendChild(viewFlow(cards));
  loadStats();
}

async function loadStats() {
  const app = getApp();
  if (!app) return;
  try { shared.statsCache = shared.statsCache || await app.Stats(); } catch (_) { return; }
  if (!shared.statsCache) return;
  document.querySelectorAll(".badge[data-stat]").forEach((b) => {
    const val = shared.statsCache[b.dataset.stat];
    b.textContent = (val == null) ? "" : String(Math.round(val));
  });
}

export default {
  id: "laborforge",
  title: "LaborForge",
  render: viewLaborforge,
};
