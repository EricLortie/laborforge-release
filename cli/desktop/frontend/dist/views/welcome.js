// views/welcome.js — the launcher hero: the Console's front door for every
// pre-platform stage. One screen, one obvious next step.
//
// Sub-stages (derived from Status().phase, or faked by the dev stage
// preview so all of them can be exercised without touching the stack):
//   deps_missing    → "Welcome" hero + [Install & set up]  (RunBootstrap journey)
//   blocked         → what's blocking + [Re-check]
//   docker_starting → waiting hero (auto-advances via scheduleDockerRecheck)
//   stack_down      → "Ready to launch" hero + [Start LaborForge]
//
// The streamed output card sits below the hero so install/start progress is
// visible in place (the app-wide "bootstrap" event stream feeds it, and the
// session transcript survives re-renders — see lib/console.js).

import { getApp } from "../lib/app.js";
import { shared, hooks } from "../lib/state.js";
import { el, viewFlow, actionRow, button, safe } from "../ui/layout.js";
import { outputCard, showConsole, appendConsole } from "../lib/console.js";
import { scheduleDockerRecheck } from "../lib/status.js";
import { note, spinner } from "../ui/components.js";

function subStage() {
  // Dev preview fakes the matching sub-stage (see main.js stage chord).
  if (shared.stagePreview === "welcome") return "deps_missing";
  if (shared.stagePreview === "docker_wait") return "docker_starting";
  if (shared.stagePreview === "stack_down") return "stack_down";
  const p = (shared.lastStatus && shared.lastStatus.phase) || "";
  if (["deps_missing", "blocked", "docker_starting", "stack_down"].includes(p)) return p;
  // Reachable only by clicking Get Started while the stack is actually up
  // (nav normally hides this view then) — offer the start/setup pair.
  return "stack_down";
}

function hero({ kicker, title, sub, bodyEl = null, actions = [] }) {
  const h = el("section", "welcome-hero");
  const k = el("div", "welcome-kicker"); k.textContent = kicker; h.appendChild(k);
  const t = el("h2", "welcome-title"); t.textContent = title; h.appendChild(t);
  const s = el("p", "welcome-sub"); s.textContent = sub; h.appendChild(s);
  if (bodyEl) h.appendChild(bodyEl);
  if (actions.length) h.appendChild(actionRow(...actions));
  return h;
}

function viewWelcome(v) {
  const stage = subStage();

  if (stage === "docker_starting") {
    const body = el("div", "welcome-wait");
    body.innerHTML = spinner("Docker is starting — this can take a minute on first boot…");
    v.appendChild(viewFlow([
      hero({
        kicker: "Almost there",
        title: "Starting Docker",
        sub: "The container engine is coming up. The Console continues automatically when it's ready.",
        bodyEl: body,
      }),
      outputCard("Startup progress"),
    ]));
    scheduleDockerRecheck(); // one-shot; each re-render arms the next check
    return;
  }

  if (stage === "blocked") {
    const detail = el("div", "welcome-blocked");
    detail.innerHTML = note(
      "Something is preventing startup — usually Docker misconfiguration or missing permissions.",
      { sev: "warning", title: "Startup blocked" }
    );
    const checks = el("pre", "console welcome-checks");
    checks.textContent = "Reading diagnostics…";
    detail.appendChild(checks);
    const recheck = button("Re-check", true, () => hooks.refresh());
    v.appendChild(viewFlow([
      hero({
        kicker: "Needs attention",
        title: "Startup is blocked",
        sub: "Fix the item below, then re-check. The Console picks up where you left off.",
        bodyEl: detail,
        actions: [recheck],
      }),
      outputCard("Diagnostic output"),
    ]));
    const app = getApp();
    if (app && app.Doctor) {
      safe(() => app.Doctor(), null).then((r) => {
        const c = document.querySelector(".welcome-checks");
        if (!c) return;
        c.textContent = r ? JSON.stringify(r, null, 2) : "Diagnostics unavailable — see Logs.";
      });
    }
    scheduleDockerRecheck();
    return;
  }

  if (stage === "deps_missing") {
    const installBtn = button("Install & set up", true, () => runInstall(installBtn));
    installBtn.classList.add("welcome-primary");
    const hint = el("p", "hint welcome-hint");
    hint.textContent = "Installs Docker and prepares the platform's containers. May request administrator access; a restart can be required on first Docker install.";
    v.appendChild(viewFlow([
      hero({
        kicker: "Welcome",
        title: "Your local AI platform",
        sub: "LaborForge runs entirely on this machine — agents, memory, and content on local models, no cloud spend. One install, everything included.",
        bodyEl: hint,
        actions: [installBtn],
      }),
      outputCard("Install progress"),
    ]));
    scheduleDockerRecheck();
    return;
  }

  // stack_down — installed, just not running.
  const startBtn = button("Start LaborForge", true, () => runStart(startBtn));
  startBtn.classList.add("welcome-primary");
  const setupBtn = button("Open Setup", false, () => hooks.navigate("reset"));
  v.appendChild(viewFlow([
    hero({
      kicker: "Ready to launch",
      title: "Start your platform",
      sub: "Everything is installed. Starting brings the containers up with your data exactly as you left it.",
      actions: [startBtn, setupBtn],
    }),
    outputCard("Startup output"),
  ]));
}

async function runInstall(btn) {
  const app = getApp();
  if (!app || !app.RunBootstrap) return;
  const label = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Installing…";
  showConsole("Installing Docker + platform prerequisites…\n");
  try { await app.RunBootstrap(); }
  catch (e) { appendConsole("Error: " + e); }
  finally {
    btn.disabled = false;
    btn.textContent = label;
    hooks.refresh();
  }
}

async function runStart(btn) {
  const app = getApp();
  if (!app || !app.StartStack) return;
  const label = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Starting…";
  showConsole("Starting the stack…\n");
  try { const out = await app.StartStack(); appendConsole((out && out.trim()) || "(started)"); }
  catch (e) { appendConsole("Error: " + e); }
  finally {
    btn.disabled = false;
    btn.textContent = label;
    hooks.refresh();
  }
}

export default {
  id: "welcome",
  title: "Get Started",
  render: viewWelcome,
};
