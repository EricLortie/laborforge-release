// views/health.js — the Health tab (Operate): degradation recovery, seeding
// retry, and full diagnostics. Migrated verbatim from the pre-refactor
// main.js, source line ranges 1792-1844 (degradationCard, with its leading
// comment block) and 1921-1953 (viewHealth: Doctor / RecoverSeeding /
// RecoverDegradations wiring and the recover status lines).
// Dropped (dead pre-refactor): none in these ranges.
// No backend data is interpolated into innerHTML here (status lines use
// textContent / title), so no esc() call sites were needed.

import { getApp } from "../lib/app.js";
import { shared } from "../lib/state.js";
import { outputCard, action } from "../lib/console.js";
import { el, textEl, sectionCard, viewFlow, actionRow, intro, button } from "../ui/layout.js";

// degradationCard is the LaborForge tab's operator control for clearing
// degradation states. "Attempt recovery" runs the recovery workflow appropriate
// to whatever is reported (provider-health probe for health-scored degradations,
// then the canonical entity sweep + activity-pause reconcile) and shows a
// before/after summary. Entities whose condition is genuinely still broken stay
// disabled — the threshold evaluator re-disables them within a cycle.
function degradationCard() {
  const body = el("div", "card-body");
  const status = el("span", "status-text recover-status");
  const btn = button("Attempt recovery", true, async () => {
    const app = getApp();
    if (!app || !app.RecoverDegradations) return;
    btn.disabled = true;
    btn.innerHTML = `<span class="spinner"></span><span>Recovering…</span>`;
    status.className = "status-text recover-status";
    status.textContent = "Re-probing health and sweeping degraded entities…";
    try {
      const r = await app.RecoverDegradations();
      status.textContent = (r && r.summary) || "Recovery ran.";
      status.className = "status-text recover-status " + (r && r.after === 0 ? "ok" : (r && r.cleared > 0 ? "warn" : "bad"));
      if (r && r.ran && r.ran.length) status.title = "Ran: " + r.ran.join(", ");
    } catch (e) {
      status.textContent = "Recovery failed: " + e;
      status.className = "status-text recover-status bad";
    } finally {
      btn.disabled = false;
      btn.textContent = "Attempt recovery";
    }
  });
  body.appendChild(actionRow(btn, status));

  // Best-effort current count (shown when the API exposes the health block).
  (async () => {
    const app = getApp();
    if (!app || !app.Throughput) return;
    try {
      const t = await app.Throughput();
      const h = t && t.health;
      if (!h || status.textContent) return; // don't clobber a recovery result
      if (h.degraded_total > 0) {
        const bits = [];
        if (h.degraded_ecosystems) bits.push(`${h.degraded_ecosystems} ecosystem${h.degraded_ecosystems > 1 ? "s" : ""}`);
        if (h.degraded_agents) bits.push(`${h.degraded_agents} agent${h.degraded_agents > 1 ? "s" : ""}`);
        if (h.degraded_platform) bits.push("platform");
        status.textContent = `${h.degraded_total} degraded` + (bits.length ? ` (${bits.join(", ")})` : "");
        status.className = "status-text recover-status warn";
      } else {
        status.textContent = "No active degradations.";
        status.className = "status-text recover-status ok";
      }
    } catch (_) { /* health block not available — leave the button only */ }
  })();

  return sectionCard(
    "Platform health",
    "Re-check provider and entity health; re-enable recovered entities — genuinely broken ones stay disabled",
    body);
}

// viewHealth (Operate) — diagnose + fix: degradation recovery (moved here from
// the old LaborForge tab), retry failed LLM seeding (lf recover), and full
// diagnostics (lf doctor).
function viewHealth(v) {
  const s = shared.lastStatus || {};
  if (!s.docker_running) {
    v.appendChild(viewFlow([
      intro("Health tools need the stack running — start it from Lifecycle or Overview first."),
      sectionCard("Unavailable", null, textEl("Start the stack first — health actions need it running.")),
    ]));
    return;
  }
  const seedBody = el("div", "card-body");
  seedBody.appendChild(actionRow(
    button("Retry skipped seeding", false, () => action("Retrying seeding", () => getApp().RecoverSeeding()))));
  const docBody = el("div", "card-body");
  docBody.appendChild(actionRow(
    button("Run diagnostics", true, () => action("Running diagnostics", () => getApp().Doctor()))));
  v.appendChild(viewFlow([
    intro(
      "Diagnose and fix platform issues. <b>Recover degradations</b> re-enables anything the " +
      "integrity system disabled that has since recovered. <b>Retry seeding</b> re-runs LLM steps " +
      "(branding/avatars) skipped on a past reset. <b>Run diagnostics</b> checks Docker, the API, " +
      "config files, and the database roles."),
    degradationCard(),
    sectionCard(
      "Seeding recovery",
      "Re-run LLM-dependent branding, avatars, and bootstrap skipped on a past reset",
      seedBody),
    sectionCard(
      "Diagnostics",
      "Full prerequisite check — Docker, compose, containers, API, config, Postgres RLS roles",
      docBody),
    outputCard("Recovery, seeding, and diagnostics output"),
  ]));
}

export default {
  id: "health",
  title: "Health",
  render: viewHealth,
};
