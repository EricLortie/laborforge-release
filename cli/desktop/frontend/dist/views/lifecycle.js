// views/lifecycle.js — the Lifecycle tab: stack start/stop/restart plus the
// runtime autonomy controls (Bump / Pause / Resume / Converge). Migrated
// verbatim from the pre-refactor main.js lines 1857-1916 (lifecycleCard,
// viewLifecycle, autonomyCard, bumpAction — including their doc comments).
// Dropped (dead pre-refactor): none in this range.
//
// Rename plumbing only: backend() → getApp(), lastStatus → shared.lastStatus,
// refresh → hooks.refresh; showConsole/appendConsole/outputCard/action now
// come from lib/console.js. No innerHTML data interpolations exist in this
// view (intro is literal copy; the bump summary goes through the textContent
// console), so no new esc() call sites were needed.

import { getApp } from "../lib/app.js";
import { shared, hooks } from "../lib/state.js";
import { showConsole, appendConsole, outputCard, action } from "../lib/console.js";
import { el, sectionCard, viewFlow, actionRow, intro, button } from "../ui/layout.js";

function lifecycleCard(s) {
  const body = el("div", "card-body");
  const row = actionRow();
  if (s.docker_running) {
    row.appendChild(button("Restart", false, () => action("Restarting", () => getApp().RestartStack())));
    row.appendChild(button("Stop", false, () => action("Stopping", () => getApp().StopStack())));
  } else {
    row.appendChild(button("Start LaborForge", true, () => action("Starting", () => getApp().StartStack())));
  }
  body.appendChild(row);
  return sectionCard("Stack lifecycle", "Start, stop, or restart the container stack — data is preserved", body);
}

function viewLifecycle(v) {
  const s = shared.lastStatus || {};
  v.appendChild(viewFlow([
    intro(
      "Start, stop, and restart the LaborForge stack — the set of background containers " +
      "that run the platform on your machine. Stopping frees up memory; your data is kept " +
      "and comes back when you start again."),
    lifecycleCard(s),
    s.docker_running ? autonomyCard() : null,
    outputCard("Lifecycle command output"),
  ]));
}

// autonomyCard groups the runtime autonomy controls (Operate). Bump fires a
// moment-of-autonomy for every active agent now; Pause/Resume gate ambient +
// scheduled work (low-power mode); Converge advances post-reset launch
// convergence so deferred work flows. Each shells the matching `lf autonomy`
// subcommand. Bump returns a structured result (not text), so it uses its own
// handler; the rest return CLI text and ride the shared action() console.
function autonomyCard() {
  const body = el("div", "card-body");
  const row = actionRow();
  row.appendChild(button("⚡ Bump", false, bumpAction));
  row.appendChild(button("Pause", false, () => action("Pausing autonomy", () => getApp().AutonomyPause(false))));
  row.appendChild(button("Resume", false, () => action("Resuming autonomy", () => getApp().AutonomyResume())));
  row.appendChild(button("Converge", false, () => action("Advancing convergence", () => getApp().Converge(false))));
  body.appendChild(row);
  return sectionCard(
    "Autonomy",
    "Bump runs every active agent now; Pause/Resume gate ambient work; Converge advances post-reset launch",
    body);
}

// bumpAction is action() for the structured TriggerAutonomy result (counts, not
// text) — it writes a one-line summary to the shared console.
function bumpAction() {
  showConsole("Triggering autonomy…\n");
  const app = getApp();
  (app && app.TriggerAutonomy ? app.TriggerAutonomy() : Promise.reject("unavailable"))
    .then((r) => appendConsole(
      r && r.success
        ? `Triggered ${r.triggered} moment(s) across ${r.ecosystems} ecosystem(s)` +
          (r.skipped_paused ? `, ${r.skipped_paused} paused skipped.` : ".")
        : "Done."))
    .catch((e) => appendConsole("Error: " + e))
    .finally(() => setTimeout(() => hooks.refresh(), 1000));
}

export default {
  id: "lifecycle",
  title: "Lifecycle",
  render: viewLifecycle,
};
