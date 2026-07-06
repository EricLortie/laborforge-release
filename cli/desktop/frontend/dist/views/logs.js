// views/logs.js — the Logs tab: one-shot container-log fetch into the shared
// output console. Migrated verbatim from the pre-refactor main.js
// (viewLogs, lines 3249-3260). The outputCard replay + action() plumbing now
// live in lib/console.js. No timers → no teardown; no backend-data
// interpolations → nothing to escape (all copy is literal UI text).
// Dropped (dead pre-refactor): none in this range.

import { getApp } from "../lib/app.js";
import { action, outputCard } from "../lib/console.js";
import { el, viewFlow, actionRow, intro, sectionCard, button } from "../ui/layout.js";

function viewLogs(v) {
  const body = el("div", "card-body");
  body.appendChild(actionRow(
    button("Fetch logs", true, () => action("Fetching logs", () => getApp().Logs()))));
  v.appendChild(viewFlow([
    intro(
      "The recent output from the platform's containers, all in one place. This is the first " +
      "thing to check if something isn't behaving — and what to copy if you ask for help."),
    sectionCard("Container logs", "Recent output from all platform containers", body),
    outputCard("Fetched log output"),
  ]));
}

export default {
  id: "logs",
  title: "Logs",
  render: viewLogs,
};
