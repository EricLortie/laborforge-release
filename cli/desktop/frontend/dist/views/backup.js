// views/backup.js — the Backup tab (Maintain): archive db + config + uploads +
// vectors via `lf backup`. Migrated verbatim from the pre-refactor main.js
// (viewBackup, lines 1956-1969). No timers → no teardown. All text in this
// view is literal UI copy — no backend-derived interpolations to escape.
// Dropped (dead pre-refactor): none.

import { getApp } from "../lib/app.js";
import { action, outputCard } from "../lib/console.js";
import { el, sectionCard, sectionHint, viewFlow, actionRow, intro, button } from "../ui/layout.js";

// viewBackup (Maintain) — archive db + config + uploads + vectors (lf backup).
function viewBackup(v) {
  const body = el("div", "card-body");
  body.appendChild(actionRow(
    button("Create backup", true, () => action("Backing up", () => getApp().Backup()))));
  body.appendChild(sectionHint("Backs up db + config + uploads + vectors. Can take a few minutes on a large stack."));
  v.appendChild(viewFlow([
    intro(
      "Create a backup of your LaborForge data — database, configuration, uploaded files, and the " +
      "vector store — saved as a compressed archive. Run this before a risky change, or to keep a " +
      "snapshot you can restore from."),
    sectionCard("Backup", "Database, configuration, uploads, and vector store", body),
    outputCard("Backup command output"),
  ]));
}

export default {
  id: "backup",
  title: "Backup",
  render: viewBackup,
};
