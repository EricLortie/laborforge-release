// views/settings.js — Console preferences (landing surface). Migrated
// verbatim from the pre-refactor main.js (viewSettings).

import { getApp } from "../lib/app.js";
import { el, sectionCard, sectionHint, viewFlow, intro, safe } from "../ui/layout.js";

function viewSettings(v) {
  const wrap = el("div", "card-body");
  const label = el("label", "toggle");
  const cb = el("input"); cb.type = "checkbox"; cb.id = "default-site";
  label.appendChild(cb);
  label.appendChild(document.createTextNode(" Open the site by default (instead of this console)"));
  wrap.appendChild(label);
  wrap.appendChild(sectionHint(
    "When the stack is running, skip this console and go straight to the LaborForge site. " +
    "You can always come back here from the app."));
  const flow = viewFlow([
    intro("Preferences for how this app behaves when you open it."),
    sectionCard("Startup", "Which view opens when you launch the console", wrap),
    sectionHint(
      "Performance tuning moved to <b>Configure → Performance</b>; provider keys and local image " +
      "models are coming there too."),
  ]);
  v.appendChild(flow);
  const app = getApp();
  if (app) {
    safe(() => app.GetDefaultMode(), "shell").then((m) => { cb.checked = m === "site"; });
    cb.onchange = () => safe(() => app.SetDefaultMode(cb.checked ? "site" : "shell"), null);
  }
}

export default {
  id: "settings",
  title: "Settings",
  render: viewSettings,
};
