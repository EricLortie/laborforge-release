// views/update.js — the Update tab: git state, pull/rebuild actions, and the
// reload-safe streamed-op panel. Migrated verbatim from the pre-refactor
// main.js (viewGit / gitPull / gitRebuild / loadGit); this file is the
// EXEMPLAR for the view-module pattern:
//
//   · default export { id, title, render(container, gen), teardown() }
//   · imports: backend access from lib/app.js, shared state/hooks from
//     lib/state.js, layout helpers from ui/layout.js, infra from lib/*.js
//   · logic moves UNCHANGED — same functions, same order, same guards;
//     only module plumbing (imports/exports) differs from the original
//   · data interpolations keep their exact escaping (escHtml → esc)

import { getApp } from "../lib/app.js";
import { shared, hooks } from "../lib/state.js";
import { esc } from "../lib/dom.js";
import { el, sectionCard, sectionHint, viewFlow, actionRow, intro, button } from "../ui/layout.js";
import { skeleton } from "../ui/components.js";
import { startOp, opPanel } from "../lib/ops.js";

function viewGit(v) {
  const info = el("div"); info.id = "git-info"; info.innerHTML = skeleton({ lines: 2, height: 11 });
  const actionsBody = el("div", "card-body");
  actionsBody.appendChild(sectionHint(
    "Pull fast-forwards the local checkout; Rebuild rebuilds api/worker/celery and restarts them " +
    "(a few minutes). Both need the source checkout."));
  const busy = !!(shared.op && shared.op.running);
  const pullBtn = button("Pull latest", false, gitPull);
  const rebuildBtn = button("Rebuild core services", false, gitRebuild);
  const termBtn = button("Rebuild in terminal ↗", false, () =>
    getApp().RebuildInTerminal().catch((e) => hooks.updateStatus("Could not open a terminal: " + e, "bad")));
  termBtn.title = "Runs the rebuild in a real console window — native streaming, like the CLI.";
  pullBtn.disabled = busy; rebuildBtn.disabled = busy;
  actionsBody.appendChild(actionRow(pullBtn, rebuildBtn, termBtn));

  v.appendChild(viewFlow([
    intro(
      "Update LaborForge to the latest code. <b>Pull latest</b> downloads new changes; " +
      "<b>Rebuild</b> applies them by rebuilding the core services and restarting them. This " +
      "tab only appears for installs run from source — an app install updates itself."),
    sectionCard("Repository", "Current branch and sync status", info),
    sectionCard("Actions", "Pull latest code and rebuild core services", actionsBody),
    opPanel(),
  ]));
  loadGit();
}

function gitPull()    { startOp("pull", "Pulling latest", () => getApp().GitPull()); }
function gitRebuild() { startOp("rebuild", "Rebuilding core services", () => getApp().Rebuild()); }

async function loadGit() {
  const app = getApp();
  const info = document.getElementById("git-info");
  if (!app || !info) return;
  let g;
  try { g = await app.GitInfo(); } catch (_) { info.textContent = "Could not read git state."; return; }
  if (!g || !g.available) {
    info.textContent = g && g.repo_root ? `Not a git repo: ${g.repo_root}` : "No source checkout found (installed build).";
    return;
  }
  const dirty = g.dirty ? " · uncommitted changes" : "";
  const ab = (g.behind ? ` · ${g.behind} behind` : "") + (g.ahead ? ` · ${g.ahead} ahead` : "");
  // Branch names and commit subjects are remote-author-controlled — escape them.
  info.innerHTML = `<b>${esc(g.branch)}</b>${ab}${dirty}<br><em>${esc(g.last_commit)}</em><br><span class="hint">${esc(g.repo_root)}</span>`;
}

export default {
  id: "update",
  title: "Update",
  render: viewGit,
};
