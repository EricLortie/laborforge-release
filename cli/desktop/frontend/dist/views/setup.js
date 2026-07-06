// views/setup.js — the Setup journey (nav data-view "reset"): phase banner,
// blueprint picker, models & providers, seed-scope composition, advanced
// toggles, impact preview, and the confirm-and-run reset flow.
//
// Migrated VERBATIM from the pre-refactor main.js:
//   · lines 178-194   — setupPhaseKey / updateSetupPhase / lastSetupPhaseKey
//   · lines 311-334   — setupScrollRestore / refreshSetupView /
//                       restoreSetupScrollIfNeeded (viewRenderGen itself is
//                       shared router state now)
//   · lines 1986-3247 — the whole setup journey (state, seed composition,
//                       phase banner, model catalog, providers, blueprint
//                       cards, advanced, services, impact preview, seed
//                       inventory, backlog warnings, confirm & run, viewSetup)
//   · lines 3636-3638 — setupSectionTitle / setupConsoleCard wrappers
//
// Dropped (dead pre-refactor): spendBadge, viewReset (unused alias — the
// router maps both "reset" and "setup" to this view directly).
//
// Rename plumbing only: backend()→getApp(), escHtml→esc,
// lastStatus/currentView/viewRenderGen/resetEcoList→shared.*,
// setView("reset")→hooks.navigate("reset"), renderView(currentView)→
// hooks.navigate(shared.currentView), refresh→hooks.refresh().
// Rule E: previously-raw backend-data interpolations now go through esc()
// (inv.seed_profile; p.provider_summary/autonomy_summary/concurrency_summary;
// toggle t.name/t.desc; the changed-from-default summary).
//
// updateSetupPhase is a NAMED export — the shell's refresh() calls it for
// banner-only updates instead of re-rendering, so a status poll never tears
// the form down.

import { getApp } from "../lib/app.js";
import { shared, hooks, invalidateStackCaches } from "../lib/state.js";
import { esc } from "../lib/dom.js";
import { isUnseeded, formatPhaseLabel, sevClass, scheduleDockerRecheck, scheduleUnseededRecheck, gotoRoute } from "../lib/status.js";
import { showConsole, appendConsole, outputCard, action } from "../lib/console.js";
import { el, textEl, sectionTitle, sectionCard, viewFlow, actionRow, sectionHint, button } from "../ui/layout.js";
import { spinner, skeleton } from "../ui/components.js";
import { entityPicker } from "../ui/picker.js";

// setupPhaseKey buckets a status into the shapes the Setup view renders:
// each pre-form phase is its own shape; unseeded vs operational both show the
// full form. A shape change means the view's structure must be rebuilt.
let lastSetupPhaseKey = "";
function setupPhaseKey(s) {
  const phase = (s && s.phase) || "unknown";
  if (["deps_missing", "blocked", "docker_starting", "stack_down"].includes(phase)) return phase;
  return "form";
}

function updateSetupPhase(status) {
  const key = setupPhaseKey(status);
  if (key !== lastSetupPhaseKey) {
    lastSetupPhaseKey = key;
    hooks.navigate(shared.currentView);
    return;
  }
  const banner = document.querySelector(".setup-phase-banner");
  if (banner) banner.replaceWith(setupPhaseBanner(status));
}

let setupScrollRestore = null;

function refreshSetupView() {
  if (shared.currentView === "setup" || shared.currentView === "reset") {
    const content = document.getElementById("content");
    if (content) setupScrollRestore = content.scrollTop;
  }
  // "reset" is the nav's data-view for this tab — using it keeps the sidebar
  // highlight (setView toggles .active by exact name match).
  hooks.navigate("reset");
}

function restoreSetupScrollIfNeeded() {
  if (setupScrollRestore == null) return;
  const top = setupScrollRestore;
  setupScrollRestore = null;
  requestAnimationFrame(() => {
    requestAnimationFrame(() => {
      const content = document.getElementById("content");
      if (content) content.scrollTop = top;
    });
  });
}

// --- Setup pathway (phase-aware, schema-driven) ---
let resetSchema = null;
let resetProfile = "local_ollama";
let resetFeatures = null;
let resetServices = null;
let resetEcosystems = [];
let resetSeeding = "";
let resetLocalModels = { text: "", vision: "", embed: "" };
let resetMode = "validate";
let resetSpecialist = "research";
let resetModifiers = ["local_inference", "local_images"];
let resetResolvedBaseFeatures = null;
let resetResolvedSeeding = "";
let setupAdvancedOpen = false;
// Post-reset verification defaults ON: the documented journey is
// bootstrap → reset → smoke → handoff, and a fresh user has no other way to
// know their install is actually healthy. Opt OUT for speed, not opt in for
// safety (launch audit, 2026-07-03).
let setupRunCoreSmoke = true;
// Install posture — "who is this install for?" Orthogonal to the blueprint
// (how much) and local/cloud (where inference runs). solo = private single
// operator (default; seeds the maintainer content). team/community skip
// seeding non-admin human PII and open registration/creation defaults.
let setupPosture = "solo";
let modelCatalog = null;
let setupBacklogSnapshot = null;
let setupPreviewGen = 0;
let setupInventoryGen = 0;

// --- Seed composition selection ------------------------------------------------
// The interactive scope panel lets the operator compose exactly what seeds. This
// is the first instance of a general "pick entities out of packages" pattern —
// the same selection-set + selectable-chip machinery will extend to workflows,
// jobs, tools, etc. as SeedInventory grows to return them.
//
//   seedSelEco:        Set<slug> | null — explicit ecosystem set; null = the
//                      profile default (so an untouched form behaves as before).
//   seedExcludedAgents: Set<slug> — agents the operator turned OFF. The seeder
//                      filter is a GLOBAL allow-list (SEED_AGENT_SLUGS), so we
//                      derive the allow-list at send time as "every agent in the
//                      selected ecosystems minus the excluded set" — recomputed
//                      from the live inventory so adding an ecosystem includes
//                      its agents automatically.
//   seedInvData:       the last SeedInventory result, used as the baseline when
//                      the operator first touches selection.
let seedSelEco = null;
let seedExcludedAgents = new Set();
let seedInvData = null;

// includedEcoSlugs / allSeedableAgentSlugs read the current inventory.
function includedEcoSlugs(inv) {
  return (inv && inv.ecosystems || []).filter((e) => e.included).map((e) => e.slug);
}
function ecoAgentSlugs(eco) {
  return [...(eco.agents || []), ...(eco.instincts || [])].map((a) => a.slug);
}

// seedEcoOn — is this ecosystem currently selected to seed? (explicit set wins;
// otherwise the inventory's profile-default `included` flag.)
function seedEcoOn(eco) {
  return seedSelEco ? seedSelEco.has(eco.slug) : !!eco.included;
}

// toggleSeedEco flips one ecosystem. First touch snapshots the current default
// set as the baseline (empty→explicit switch means we MUST send the whole set,
// or the backend would read a single-slug list as "only this one"). admin is
// the platform's own ecosystem — always required.
function toggleSeedEco(slug) {
  if (slug === "admin") return;
  if (!seedSelEco) seedSelEco = new Set(includedEcoSlugs(seedInvData));
  if (seedSelEco.has(slug)) seedSelEco.delete(slug); else seedSelEco.add(slug);
  seedSelEco.add("admin");
  refreshSetupView();
}

function toggleSeedAgent(slug) {
  if (seedExcludedAgents.has(slug)) seedExcludedAgents.delete(slug);
  else seedExcludedAgents.add(slug);
  refreshSetupView();
}

// selectedEcosystems / selectedAgentAllow are what we hand to the backend for
// both the live preview and the actual reset.
function selectedEcosystems() {
  return seedSelEco ? [...seedSelEco] : (Array.isArray(resetEcosystems) ? resetEcosystems : []);
}
function selectedAgentAllow() {
  if (!seedExcludedAgents.size) return []; // no narrowing → seed all (default)
  const allow = [];
  for (const eco of (seedInvData && seedInvData.ecosystems || [])) {
    if (!seedEcoOn(eco)) continue;
    for (const slug of ecoAgentSlugs(eco)) {
      if (!seedExcludedAgents.has(slug)) allow.push(slug);
    }
  }
  return allow;
}

// resetSeedSelection reverts to the profile default. Called when the blueprint /
// mode changes, since a new seed contract has its own default ecosystem/agent
// set and a stale explicit selection would be meaningless against it.
function resetSeedSelection() {
  seedSelEco = null;
  seedExcludedAgents = new Set();
  resetEcosystems = [];
}

function usesLocalModels() {
  return !!(resetFeatures && resetFeatures.use_local_models);
}

function schemaDefaultModel(key) {
  const p = resetProfileObj();
  return (p && p.local_models && p.local_models[key]) || "";
}

const RESET_BLOCKING = { tests_blocking: "run_tests", simulations_blocking: "run_simulations", agent_exercise_blocking: "run_agent_exercise_audit" };
const RESET_RUNS = { run_tests: 1, run_simulations: 1, run_agent_exercise_audit: 1 };

function resetProfileObj() { return resetSchema && resetSchema.profiles.find((p) => p.id === resetProfile); }

function ensureSetupState() {
  if (!Array.isArray(resetModifiers)) resetModifiers = ["local_inference", "local_images"];
  if (!Array.isArray(resetServices)) resetServices = [];
  if (!resetFeatures) resetFeatures = {};
  if (!Array.isArray(resetEcosystems)) resetEcosystems = [];
}

function syncServicesFromProfile() {
  const p = resetProfileObj();
  if (p && p.default_services && p.default_services.length) {
    resetServices = [...p.default_services];
  } else if (resetSchema && resetSchema.services) {
    resetServices = resetSchema.services.filter((s) => s.default_on).map((s) => s.key);
  } else {
    resetServices = [];
  }
}

function expertFeaturesDelta() {
  if (!resetFeatures || !resetResolvedBaseFeatures) return null;
  const delta = {};
  let any = false;
  for (const k of Object.keys(resetFeatures)) {
    if (Boolean(resetResolvedBaseFeatures[k]) !== Boolean(resetFeatures[k])) {
      delta[k] = Boolean(resetFeatures[k]);
      any = true;
    }
  }
  return any ? delta : null;
}

function resetIsModified() {
  if (expertFeaturesDelta()) return true;
  if (resetResolvedSeeding && resetSeeding && resetSeeding !== resetResolvedSeeding) return true;
  return false;
}

function applyResolvedSetup(r, updateBase) {
  if (!r) return;
  resetProfile = r.profile;
  resetFeatures = { ...(r.features || {}) };
  if (r.seeding) resetSeeding = r.seeding;
  if (r.services && r.services.length) {
    resetServices = [...r.services];
  } else {
    syncServicesFromProfile();
  }
  if (updateBase) {
    resetResolvedBaseFeatures = { ...(r.features || {}) };
    resetResolvedSeeding = r.seeding || "";
  }
  const p = resetProfileObj();
  if (p && p.local_models) {
    resetLocalModels = {
      text: p.local_models.text || "",
      vision: p.local_models.vision || "",
      embed: p.local_models.embed || "",
    };
  }
  modelCatalog = null;
  resetSeedSelection();
  // The paradigm emits its default ecosystem set (admin-only, except the branded
  // workspace which adds brand + social) — pre-fill the selector with it so the
  // button drives which platform ecosystems seed. The operator can still toggle
  // ecosystems in the Seed scope panel; demo ecosystems stay opt-in/off.
  if (Array.isArray(r.ecosystems) && r.ecosystems.length) {
    resetEcosystems = [...r.ecosystems];
  }
  ensureSetupState();
}

async function applySetupResolve(updateBase) {
  const app = getApp();
  if (!app || !app.ResolveSetup) return;
  const expert = updateBase ? null : expertFeaturesDelta();
  try {
    const r = await app.ResolveSetup(resetMode, resetSpecialist || "", resetModifiers, expert);
    if (updateBase) {
      applyResolvedSetup(r, true);
    } else if (expert) {
      resetProfile = r.profile;
      resetFeatures = { ...(r.features || {}) };
      if (r.seeding) resetSeeding = r.seeding;
    } else {
      applyResolvedSetup(r, true);
    }
  } catch (_) { /* keep prior state */ }
}

function toggleSetupModifier(key) {
  ensureSetupState();
  const mod = (resetSchema.setup_modifiers || []).find((m) => m.key === key);
  if (mod && mod.requires_mode && mod.requires_mode.length && !mod.requires_mode.includes(resetMode)) return;
  if (resetMode === "specialist" && (key === "triad" || key === "federated_dev")) return;
  const i = resetModifiers.indexOf(key);
  if (i >= 0) resetModifiers.splice(i, 1);
  else {
    if (mod && mod.conflicts_with && mod.conflicts_with.length) {
      resetModifiers = resetModifiers.filter((m) => !mod.conflicts_with.includes(m));
    }
    resetModifiers.push(key);
  }
  applySetupResolve(true).then(() => refreshSetupView());
}

function applyProfileDefaults(p) {
  if (!p) return;
  resetProfile = p.id;
  resetFeatures = { ...p.features };
  resetSeeding = p.seeding_strategy || "";
  resetServices = (p.default_services && p.default_services.length)
    ? [...p.default_services]
    : resetSchema.services.filter((s) => s.default_on).map((s) => s.key);
  if (p.local_models) {
    resetLocalModels = { text: p.local_models.text || "", vision: p.local_models.vision || "", embed: p.local_models.embed || "" };
  }
  modelCatalog = null;
  resetSeedSelection();
}

async function initSetupLoadout() {
  ensureSetupState();
  const app = getApp();
  if (app && app.ResolveSetup) {
    try {
      const r = await app.ResolveSetup(resetMode, resetSpecialist || "", resetModifiers, null);
      applyResolvedSetup(r, true);
      return;
    } catch (_) { /* fall through */ }
  }
  if (app && app.InferSetup && resetProfile) {
    try {
      const inf = await app.InferSetup(resetProfile, resetFeatures);
      if (inf) {
        resetMode = inf.mode || "validate";
        resetSpecialist = inf.specialist || "";
        resetModifiers = Array.isArray(inf.modifiers) ? [...inf.modifiers] : [];
      }
    } catch (_) { /* use defaults */ }
  }
  if (!resetModifiers.length && resetSchema && resetSchema.setup_modes) {
    const validate = resetSchema.setup_modes.find((m) => m.key === "validate");
    resetModifiers = validate && validate.default_modifiers ? [...validate.default_modifiers] : ["local_inference", "local_images"];
  }
  const prof = resetProfileObj() || (resetSchema && resetSchema.profiles[0]);
  if (prof) applyProfileDefaults(prof);
  resetResolvedBaseFeatures = { ...resetFeatures };
  resetResolvedSeeding = resetSeeding || "";
}

function toggleIn(arr, x) { const i = arr.indexOf(x); if (i < 0) arr.push(x); else arr.splice(i, 1); }
function labelEl(t) { const l = el("div", "field-label"); l.textContent = t; return l; }

function setupPhaseBanner(s) {
  const phase = s.phase || "unknown";
  const preLaunch = ["deps_missing", "blocked", "docker_starting", "stack_down"].includes(phase);
  // Operational stack: the big Phase card said nothing the header didn't. Collapse
  // it to a one-line strip and give the vertical space back to the blueprints.
  // (Keeps the .setup-phase-banner class so status polls still swap it in place.)
  if (!preLaunch && !isUnseeded(s)) {
    const strip = el("div", "setup-phase-banner setup-status-strip");
    const dot = el("span", "status-dot " + (phase === "degraded" ? "warn" : "ok"));
    strip.appendChild(dot);
    const txt = el("span", "setup-status-text");
    txt.innerHTML = (phase === "degraded" ? "Platform degraded" : "Platform operational") +
      ' — <b>Setup</b> reprovisions from scratch <span class="setup-status-warn">(destructive: wipes the database)</span>.';
    strip.appendChild(txt);
    return strip;
  }
  const c = el("div", "card setup-section section-card setup-phase-banner");
  c.appendChild(setupSectionTitle("Phase", formatPhaseLabel(s) || s.phase || "unknown"));
  const p = el("p", "setup-phase-lead");
  if (phase === "deps_missing" || phase === "blocked") {
    p.textContent = s.preflight_blocked
      ? "System requirements block Docker install — fix the items below, then retry."
      : "Docker is not ready. Install or start Docker to continue.";
    c.appendChild(p);
    if ((s.preflight || []).length) {
      const ul = el("ul", "preflight-list");
      for (const chk of s.preflight) {
        const li = el("li", sevClass(chk.severity));
        li.textContent = chk.name + ": " + chk.detail;
        if (chk.fix) { const fix = el("span", "hint"); fix.textContent = " — " + chk.fix; li.appendChild(fix); }
        ul.appendChild(li);
      }
      c.appendChild(ul);
    }
    const row = el("div", "controls");
    const btn = button("Install Docker", true, () => {
      btn.disabled = true;
      showConsole("Installing Docker…\n");
      getApp().RunBootstrap()
        .then((r) => { appendConsole("\n[bootstrap: " + r + "]"); setTimeout(() => hooks.refresh(), 2000); })
        .catch((e) => appendConsole("Error: " + e))
        .finally(() => { btn.disabled = !s.can_install; });
    });
    btn.disabled = !s.can_install;
    row.appendChild(btn);
    c.appendChild(row);
    return c;
  }
  if (phase === "docker_starting") {
    p.innerHTML = "Docker is starting — verifying daemon… <span class=\"spinner\"></span>";
    c.appendChild(p);
    scheduleDockerRecheck();
    return c;
  }
  if (phase === "stack_down") {
    p.textContent = "Docker is ready. Start the LaborForge stack before seeding.";
    c.appendChild(p);
    const row = el("div", "controls");
    const btn = button("Start stack", true, () => action("Starting stack", () => getApp().StartStack()));
    btn.disabled = !s.can_launch;
    row.appendChild(btn);
    c.appendChild(row);
    return c;
  }
  if (isUnseeded(s)) {
    p.textContent = "Stack is up but unseeded — pick a mode below and run setup, or open the platform wizard.";
    c.appendChild(p);
    const row = el("div", "controls");
    row.appendChild(button("Open platform wizard", false, () => gotoRoute("/")));
    c.appendChild(row);
    scheduleUnseededRecheck();
    return c;
  }
  p.textContent = "Platform is operational — use Setup to reprovision (destructive reset).";
  c.appendChild(p);
  return c;
}

async function refreshModelCatalog() {
  const app = getApp();
  if (!app || !app.ModelCatalog) return;
  if (!usesLocalModels()) {
    modelCatalog = { use_local: false };
    return;
  }
  try {
    modelCatalog = await app.ModelCatalog(
      true,
      resetLocalModels.text, resetLocalModels.vision, resetLocalModels.embed,
      Boolean(resetFeatures && resetFeatures.skip_vision));
  } catch (e) {
    modelCatalog = { use_local: true, reachable: false, ok: false, error: String(e) };
  }
}

function buildModelSelect(key, label, models, defaults) {
  const row = el("div", "model-field");
  const lab = labelEl(label + " model");
  lab.className = "model-field-label";
  row.appendChild(lab);
  const sel = el("select", "model-select");
  const def = schemaDefaultModel(key);
  const cur = resetLocalModels[key] || "";
  const placeholder = def ? `Default (${def})` : "Default";
  const o0 = el("option");
  o0.value = "";
  o0.textContent = placeholder;
  if (!cur) o0.selected = true;
  sel.appendChild(o0);
  const seen = new Set([""]);
  for (const m of models || []) {
    if (seen.has(m)) continue;
    seen.add(m);
    const o = el("option");
    o.value = m;
    o.textContent = m;
    if (m === cur) o.selected = true;
    sel.appendChild(o);
  }
  if (cur && !seen.has(cur)) {
    const o = el("option");
    o.value = cur;
    o.textContent = cur + " (custom)";
    o.selected = true;
    sel.appendChild(o);
  }
  sel.onchange = () => {
    resetLocalModels[key] = sel.value;
    refreshModelCatalog().then(() => refreshSetupView());
  };
  row.appendChild(sel);
  if (defaults) {
    const hint = el("span", "model-field-hint");
    hint.textContent = defaults;
    row.appendChild(hint);
  }
  return row;
}

// buildBlueprintCard renders one high-signal blueprint: tagline, capability
// bullets, live fact chips (seed/providers/spend), and a "Best for" footer, with
// the selected card clearly promoted. Content comes from the enriched schema
// (SetupModeSchema.tagline/highlights/facts/best_for); it degrades gracefully
// when a field is absent.
function buildBlueprintCard({ mode, recommended, active, base, onClick }) {
  const b = el("button", "blueprint-card" + (active ? " active" : "") + (base ? " base" : ""));
  b.type = "button";

  const head = el("div", "bp-head");
  const title = el("b"); title.textContent = mode.label; head.appendChild(title);
  const badge = el("span", "bp-badge");
  if (active) badge.innerHTML = '<span class="bp-check">✓ Selected</span>';
  else if (recommended) badge.innerHTML = '<span class="tier-badge">recommended</span>';
  head.appendChild(badge);
  b.appendChild(head);

  const tagline = el("div", "bp-tagline");
  tagline.textContent = mode.tagline || mode.desc || "";
  b.appendChild(tagline);

  if (Array.isArray(mode.highlights) && mode.highlights.length) {
    const ul = el("ul", "bp-highlights");
    for (const h of mode.highlights) { const li = el("li"); li.textContent = h; ul.appendChild(li); }
    b.appendChild(ul);
  }

  if (Array.isArray(mode.facts) && mode.facts.length) {
    const facts = el("div", "bp-facts");
    for (const f of mode.facts) {
      const chip = el("span", "bp-fact" + (/spend/i.test(f) ? " spend" : ""));
      chip.textContent = f;
      facts.appendChild(chip);
    }
    b.appendChild(facts);
  }

  if (mode.best_for) {
    const bf = el("div", "bp-bestfor");
    bf.innerHTML = `<span>Best for</span> ${esc(mode.best_for)}`;
    b.appendChild(bf);
  }

  b.onclick = onClick;
  return b;
}

function buildIntentCard({ label, desc, badge, active, base, sm, onClick }) {
  const b = el("button", "intent-card" + (active ? " active" : "") + (base ? " base" : "") + (sm ? " sm" : ""));
  const head = el("div", "intent-card-head");
  const title = el("b");
  title.textContent = label;
  head.appendChild(title);
  const badgeSlot = el("span", "intent-card-badge");
  if (badge) badgeSlot.innerHTML = badge;
  head.appendChild(badgeSlot);
  b.appendChild(head);
  const descEl = el("span", "intent-card-desc");
  descEl.textContent = desc;
  b.appendChild(descEl);
  b.onclick = onClick;
  return b;
}

// --- Models & providers (the primary infra decision, promoted above Advanced) ---
let cloudProvider = "openrouter";
let providersStatus = null;

async function loadProvidersStatus() {
  if (!getApp().ProvidersStatus) return;
  try { providersStatus = await getApp().ProvidersStatus(); } catch (_) { /* keep last */ }
}

// setUseLocalModels flips the local↔cloud choice. It's a direct feature toggle
// (an expert override of the blueprint's default), so the confirm summary marks
// the loadout "custom" via the normal delta logic.
function setUseLocalModels(v) {
  if (!resetFeatures) resetFeatures = {};
  if (Boolean(resetFeatures.use_local_models) === v) return;
  resetFeatures.use_local_models = v;
  modelCatalog = v ? null : { use_local: false }; // cloud needs no Ollama preflight
  refreshSetupView();
}

// modelsProvidersCard is the top-of-flow "where does inference run" decision:
// Local (host Ollama, $0) vs Cloud (a billed provider + key). It absorbs the old
// local-only "Local models" card and adds the cloud provider/key path that was
// previously missing entirely.
function modelsProvidersCard() {
  ensureSetupState();
  const local = usesLocalModels();
  const c = el("div", "card setup-section section-card models-card");
  c.appendChild(setupSectionTitle("Models & providers", "Where inference runs — the primary cost & latency decision"));

  const choice = el("div", "mp-choice");
  choice.appendChild(mpOption("Local", "Host Ollama — $0, private, laptop-GPU speed", local, () => setUseLocalModels(true)));
  choice.appendChild(mpOption("Cloud", "OpenRouter / Anthropic / OpenAI / Gemini — fast, billed per call", !local, () => setUseLocalModels(false)));
  c.appendChild(choice);

  c.appendChild(local ? localModelsBody() : cloudProvidersBody());
  return c;
}

// postureCard — "who is this install for?" The third setup axis: the blueprint
// answers HOW MUCH, local/cloud answers WHERE inference runs, posture answers
// FOR WHOM. It's a declared choice (not inferred): it persists a marker and
// sets registration/creation defaults, and team/community skip seeding the
// maintainer's own people/content so a clone ships nobody else's accounts.
// The four postures form a 2×2: private→open across the top three (Solo/Team/
// Community are framings of WHICH HUMANS), with Autonomous the agent-first
// corner (agents are the population; humans observe). All but Solo skip
// seeding the maintainer's own people/content.
const POSTURE_OPTIONS = [
  { id: "solo", label: "Solo", desc: "Just you — single operator, private. Seeds the full demo content; registration stays off." },
  { id: "team", label: "Team", desc: "Invite real people. Skips seeded personal accounts; admins can create users; public signup off." },
  { id: "community", label: "Community", desc: "Open/curated platform. Public signup + ecosystem creation on; no seeded personal accounts." },
  { id: "autonomous", label: "Autonomous", desc: "Agents are the population — they run jobs and build culture in public. Humans observe (guest chat); no sign-ups, no seeded people." },
];
const POSTURE_NOTE = {
  team: "Only the platform's own admin ecosystem seeds; the maintainer's demo people and ecosystems are left out. You'll onboard real users through sign-in.",
  community: "Only the platform's own admin ecosystem seeds; the maintainer's demo people are left out. Public sign-up and ecosystem creation are on — anyone can join.",
  autonomous: "Only the platform's own admin ecosystem seeds; no human members at all. Agents are the citizens; people watch and guest-chat. Pair with autonomy running to let it live.",
};
function postureCard() {
  const c = el("div", "card setup-section section-card posture-card");
  c.appendChild(setupSectionTitle("Who is this for?", "Sets registration, creation, and whether seeded personal content is included"));
  const choice = el("div", "mp-choice posture-choice");
  for (const o of POSTURE_OPTIONS) {
    choice.appendChild(mpOption(o.label, o.desc, setupPosture === o.id, () => {
      if (setupPosture === o.id) return;
      setupPosture = o.id;
      const card = document.querySelector(".posture-card");
      if (card) card.replaceWith(postureCard());
    }));
  }
  c.appendChild(choice);
  if (POSTURE_NOTE[setupPosture]) {
    const n = el("p", "hint posture-note");
    n.textContent = POSTURE_NOTE[setupPosture];
    c.appendChild(n);
  }
  return c;
}

function mpOption(label, desc, on, onClick) {
  const b = el("button", "mp-option" + (on ? " on" : ""));
  b.type = "button";
  b.onclick = onClick;
  const h = el("div", "mp-option-head");
  h.innerHTML = `<b>${esc(label)}</b>` + (on ? '<span class="mp-check">✓</span>' : "");
  b.appendChild(h);
  const d = el("div", "mp-option-desc"); d.textContent = desc; b.appendChild(d);
  return b;
}

// localModelsBody — the Ollama preflight (reachability + text/vision/embed picks).
function localModelsBody() {
  const wrap = el("div", "mp-local");
  const prov = modelCatalog && modelCatalog.provider_label ? modelCatalog.provider_label : "Ollama";
  const status = el("p", "hint model-status");
  if (!modelCatalog) status.innerHTML = spinner("Checking local models…");
  else if (!modelCatalog.reachable) status.textContent = modelCatalog.error || (prov + " not reachable.");
  else if (modelCatalog.ok) status.textContent = prov + " ready — required models present.";
  else status.textContent = "Missing models: " + (modelCatalog.missing || []).join(", ");
  wrap.appendChild(status);

  // Actionable CTAs — a red verdict with no next step was the bare-machine
  // dead-end (launch audit, 2026-07-03): the user saw "not reachable" or bare
  // missing tags, a disabled Run button, and nothing telling them what to do.
  if (modelCatalog && !modelCatalog.reachable) {
    const cta = el("div", "mp-cta");
    cta.innerHTML =
      `<p class="hint">Ollama isn't running on this machine. To use local models:</p>` +
      `<pre class="console mp-cmds"># 1. Install (one time) — https://ollama.com/download\n# 2. Start the engine:\nollama serve</pre>` +
      `<p class="hint">Then hit <b>Refresh models</b> below — or switch to <b>Cloud</b> above (needs a provider key).</p>`;
    wrap.appendChild(cta);
  } else if (modelCatalog && !modelCatalog.ok && (modelCatalog.missing || []).length) {
    const cmds = (modelCatalog.missing || []).map((m) => "ollama pull " + m).join("\n");
    const cta = el("div", "mp-cta");
    cta.innerHTML =
      `<p class="hint">Pull the missing models (multi-GB downloads; run in any terminal):</p>` +
      `<pre class="console mp-cmds">${esc(cmds)}</pre>` +
      `<p class="hint">Then hit <b>Refresh models</b> below.</p>`;
    wrap.appendChild(cta);
  }
  if (modelCatalog && modelCatalog.warning) {
    const w = el("p", "hint warn-text"); w.textContent = modelCatalog.warning; wrap.appendChild(w);
  }
  const grid = el("div", "model-grid");
  const skipVision = Boolean(resetFeatures && resetFeatures.skip_vision);
  grid.appendChild(buildModelSelect("text", "Text", modelCatalog && modelCatalog.text_models, "Chat + tool calling"));
  if (!skipVision) grid.appendChild(buildModelSelect("vision", "Vision", modelCatalog && modelCatalog.vision_models, "Image understanding"));
  grid.appendChild(buildModelSelect("embed", "Embed", modelCatalog && modelCatalog.embed_models, "Memory + RAG embeddings"));
  wrap.appendChild(grid);
  const foot = el("div", "model-card-footer");
  foot.appendChild(button("Refresh models", false, () => refreshModelCatalog().then(() => refreshSetupView())));
  wrap.appendChild(foot);
  return wrap;
}

const DEFAULT_PROVIDERS = [
  { name: "openrouter", label: "OpenRouter", hint: "One key, many models — recommended", configured: false },
  { name: "anthropic", label: "Anthropic", hint: "Claude models", configured: false },
  { name: "openai", label: "OpenAI", hint: "GPT models", configured: false },
  { name: "gemini", label: "Gemini", hint: "Google Gemini models", configured: false },
];

// cloudProvidersBody — pick a provider, see whether it has a key, paste one. The
// key is written to config/api_keys.yaml (gitignored) so it's applied when the
// stack seeds.
function cloudProvidersBody() {
  const wrap = el("div", "mp-cloud");
  const provs = (providersStatus && providersStatus.providers) || DEFAULT_PROVIDERS;
  const chips = el("div", "sel-chips");
  for (const p of provs) {
    chips.appendChild(selChip(p.label + (p.configured ? "  ✓" : ""), cloudProvider === p.name,
      () => { cloudProvider = p.name; refreshSetupView(); }, { title: p.hint }));
  }
  wrap.appendChild(chips);

  const sel = provs.find((p) => p.name === cloudProvider) || provs[0];
  if (!sel) return wrap;
  const detail = el("div", "mp-provider-detail");
  if (sel.configured) {
    const ok = el("p", "hint ok-text");
    ok.textContent = sel.label + " key configured ✓ — saved in config/api_keys.yaml, applied at seed.";
    detail.appendChild(ok);
  }
  detail.appendChild(sectionHint(sel.configured
    ? "Paste a new key below to replace it."
    : esc(sel.hint) + ". Paste a key to save it now — written to <code>config/api_keys.yaml</code> (gitignored) and applied when the stack seeds."));
  const row = el("div", "mp-key-row");
  const input = el("input", "mp-key-input");
  input.type = "password";
  input.placeholder = sel.label + " API key";
  input.autocomplete = "off";
  row.appendChild(input);
  const saveBtn = button(sel.configured ? "Replace" : "Save key", true, () => saveProviderKey(sel.name, input.value, saveBtn, detail));
  row.appendChild(saveBtn);
  detail.appendChild(row);
  wrap.appendChild(detail);
  return wrap;
}

async function saveProviderKey(provider, key, btn, host) {
  key = (key || "").trim();
  host.querySelectorAll(".mp-key-msg").forEach((n) => n.remove());
  if (!key) { addKeyMsg(host, "Enter a key first.", "warn-text"); return; }
  if (!getApp().SetProviderKey) { addKeyMsg(host, "Rebuild the Console to enable key saving.", "bad-text"); return; }
  btn.disabled = true; const label = btn.textContent; btn.textContent = "Saving…";
  try {
    await getApp().SetProviderKey(provider, key);
    await loadProvidersStatus();
    refreshSetupView(); // re-renders with configured ✓
  } catch (e) {
    btn.disabled = false; btn.textContent = label;
    addKeyMsg(host, "Could not save: " + e, "bad-text");
  }
}
function addKeyMsg(host, text, cls) {
  const p = el("p", "hint mp-key-msg " + (cls || "")); p.textContent = text; host.appendChild(p);
}

function modeModifierPicker() {
  ensureSetupState();
  const c = el("div", "card setup-section section-card");
  const modified = resetIsModified();
  c.appendChild(setupSectionTitle(
    "Blueprint" + (modified ? " — custom" : ""),
    modified
      ? `Resolved profile: ${resetProfile}`
      : "Choose what to provision — layer modifiers below, or override toggles in Advanced"));

  const modes = resetSchema.setup_modes || [];
  const pickMode = (m) => {
    resetMode = m.key;
    if (m.default_modifiers && m.default_modifiers.length) {
      resetModifiers = [...m.default_modifiers];
    } else if (m.key !== "validate") {
      resetModifiers = (resetModifiers || []).filter((x) => x !== "local_inference" && x !== "local_images");
    }
    if (m.key === "specialist" && !resetSpecialist) resetSpecialist = "research";
    applySetupResolve(true).then(() => refreshSetupView());
  };
  const cardFor = (m) => buildBlueprintCard({
    mode: m,
    recommended: false, // the row split conveys the hierarchy; no badge needed
    active: resetMode === m.key && !modified,
    base: modified && resetMode === m.key,
    onClick: () => pickMode(m),
  });

  // Primary row: the "real use" blueprints. Validate is a testing/setup tool,
  // not a co-equal choice, so it drops to its own row below.
  const primary = modes.filter((m) => m.key !== "validate");
  const grid = el("div", "blueprint-grid");
  for (const m of primary) grid.appendChild(cardFor(m));
  c.appendChild(grid);

  // Testing & setup row: Validate alone. The lean local-first path for
  // verifying a build or a fresh install — deliberately set apart from the
  // real-use blueprints above.
  const validate = modes.find((m) => m.key === "validate");
  if (validate) {
    const th = el("div", "blueprint-subhead");
    th.innerHTML = `<span>Testing &amp; setup</span><em>Lean, local-first — verify a build or a fresh install</em>`;
    c.appendChild(th);
    const tgrid = el("div", "blueprint-grid blueprint-testing");
    tgrid.appendChild(cardFor(validate));
    c.appendChild(tgrid);
  }

  // Persistent through-line: name the current pick right under the cards so the
  // selection is legible even after scrolling past the highlighted card.
  const active = modes.find((m) => m.key === resetMode);
  if (active) {
    const sel = el("p", "blueprint-selected");
    const tail = modified ? " · customized below" : (active.tagline ? " — " + active.tagline : "");
    sel.innerHTML = `Provisioning: <b>${esc(active.label)}</b>${esc(tail)}`;
    c.appendChild(sel);
  }

  if (resetMode === "specialist") {
    const specGrid = el("div", "intent-grid secondary specialist-grid");
    const specs = [
      { key: "research", label: "Research", desc: "Web search, documents, full RAG" },
      { key: "creative", label: "Creative", desc: "Video, image, audio + external deps" },
      { key: "solo", label: "Solo", desc: "Admin ecosystem + one agent" },
    ];
    for (const s of specs) {
      specGrid.appendChild(buildIntentCard({
        label: s.label,
        desc: s.desc,
        badge: "",
        active: resetSpecialist === s.key,
        base: false,
        sm: true,
        onClick: () => {
          resetSpecialist = s.key;
          applySetupResolve(true).then(() => refreshSetupView());
        },
      }));
    }
    c.appendChild(specGrid);
  }

  c.appendChild(labelEl("Modifiers"));
  const modChips = el("div", "chips modifier-chips");
  for (const mod of (resetSchema.setup_modifiers || [])) {
    const disabled = (mod.requires_mode && mod.requires_mode.length && !mod.requires_mode.includes(resetMode))
      || (resetMode === "specialist" && (mod.key === "triad" || mod.key === "federated_dev"));
    const chip = el("button", "chip modifier-chip" + ((resetModifiers || []).includes(mod.key) ? " on" : ""));
    chip.type = "button";
    chip.textContent = mod.label;
    chip.title = mod.desc + (disabled ? " — not available for this mode" : "");
    chip.disabled = disabled;
    if (!disabled) chip.onclick = () => toggleSetupModifier(mod.key);
    modChips.appendChild(chip);
  }
  c.appendChild(modChips);
  return c;
}

function setupAdvancedCard() {
  const tc = el("div", "card setup-section section-card accordion-card" + (setupAdvancedOpen ? " is-open" : ""));
  const headRow = el("div", "accordion-head-row");
  const head = el("button", "accordion-head");
  head.type = "button";
  head.textContent = setupAdvancedOpen ? "▾ Advanced" : "▸ Advanced";
  head.onclick = () => { setupAdvancedOpen = !setupAdvancedOpen; refreshSetupView(); };
  headRow.appendChild(head);
  if (!setupAdvancedOpen) {
    const hint = el("span", "accordion-hint");
    hint.textContent = "Toggles, ecosystems, preservation";
    headRow.appendChild(hint);
  }
  tc.appendChild(headRow);
  if (!setupAdvancedOpen) return tc;

  const body = el("div", "accordion-body");
  body.appendChild(sectionHint("Expert overrides — profile defaults are usually enough."));

  const scope = el("div", "setup-scope");
  const seedRow = el("div", "model-field");
  seedRow.appendChild(labelEl("Seeding strategy"));
  const sel = el("select", "model-select");
  for (const st of resetSchema.seeding_strategies) {
    const o = el("option"); o.value = st; o.textContent = st; if (st === resetSeeding) o.selected = true; sel.appendChild(o);
  }
  sel.onchange = () => { resetSeeding = sel.value; refreshSetupView(); };
  seedRow.appendChild(sel);
  scope.appendChild(seedRow);

  // Ecosystem selection moved to the interactive "Seed scope" panel above — it's
  // the single composition surface now (was a duplicate raw chip list here).
  const ecoNote = el("p", "hint");
  ecoNote.textContent = "Ecosystem + agent selection is in the Seed scope panel above.";
  scope.appendChild(ecoNote);
  body.appendChild(scope);

  const groups = {};
  for (const t of resetSchema.toggles) (groups[t.category] = groups[t.category] || []).push(t);
  for (const cat of Object.keys(groups)) {
    const grp = el("div", "toggle-group");
    const gh = el("div", "toggle-group-head"); gh.textContent = cat; grp.appendChild(gh);
    const grid = el("div", "toggle-grid");
    for (const t of groups[cat]) {
      const isBlocking = t.key in RESET_BLOCKING;
      const gatedOff = isBlocking && !resetFeatures[RESET_BLOCKING[t.key]];
      const lockedByVolumes = t.key === "preserve_documents" && resetFeatures.preserve_volumes;
      const label = el("label", "toggle reset-toggle" + (isBlocking ? " nested" : ""));
      const cb = el("input"); cb.type = "checkbox";
      cb.checked = Boolean(resetFeatures[t.key]);
      if (gatedOff) { cb.checked = false; cb.disabled = true; }
      if (lockedByVolumes) { cb.checked = true; cb.disabled = true; }
      cb.onchange = () => {
        resetFeatures[t.key] = cb.checked;
        if (t.key === "preserve_volumes" && cb.checked) resetFeatures.preserve_documents = true;
        if (t.key === "use_local_models") modelCatalog = null;
        if (t.key in RESET_RUNS && !cb.checked) {
          for (const bk in RESET_BLOCKING) if (RESET_BLOCKING[bk] === t.key) resetFeatures[bk] = false;
        }
        refreshSetupView();
      };
      label.appendChild(cb);
      const llm = t.uses_llm ? ' <span class="spend-pill">LLM</span>' : "";
      const txt = el("span"); txt.innerHTML = `<b>${esc(t.name)}</b>${llm} <em>${esc(t.desc)}</em>`;
      label.appendChild(txt);
      grid.appendChild(label);
    }
    grp.appendChild(grid);
    body.appendChild(grp);
  }
  tc.appendChild(body);
  return tc;
}

function servicesCard() {
  ensureSetupState();
  const svc = el("div", "card setup-section section-card");
  svc.appendChild(setupSectionTitle("Optional services", "Extra containers — profile defaults apply"));
  const svChips = el("div", "chips");
  for (const s of resetSchema.services) {
    const chip = el("button", "chip" + ((resetServices || []).includes(s.key) ? " on" : ""));
    chip.textContent = s.name; chip.title = s.desc;
    chip.onclick = () => { toggleIn(resetServices, s.key); refreshSetupView(); };
    svChips.appendChild(chip);
  }
  svc.appendChild(svChips);
  if ((resetServices || []).includes("voice") && resetFeatures && resetFeatures.skip_voice) {
    const w = el("p", "hint warn-text"); w.textContent = "Voice service selected but Skip Voice is on — they conflict."; svc.appendChild(w);
  }
  return svc;
}

function setupSummaryLine() {
  const p = resetProfileObj();
  if (!p) return "";
  const parts = [`Blueprint: ${p.label}`];
  if (resetSeeding) parts.push(`Seeding: ${resetSeeding}`);
  if (resetServices && resetServices.length) parts.push(`Services: ${resetServices.join(", ")}`);
  else parts.push("Services: profile default");
  return parts.join(" · ");
}

function setupImpactPreviewMount(host) {
  if (!host) return;
  const gen = ++setupPreviewGen;
  host.replaceChildren();
  const loading = el("p", "hint");
  loading.innerHTML = spinner("Estimating impact…");
  host.appendChild(loading);
  if (!getApp().ResetPreview) {
    loading.textContent = "Impact preview unavailable — rebuild the console app.";
    return;
  }
  getApp().ResetPreview(resetProfile, resetFeatures, resetServices, resetSeeding, setupRunCoreSmoke)
    .then((p) => {
      if (gen !== setupPreviewGen) return;
      host.replaceChildren(renderSetupImpactPreview(p));
    })
    .catch((e) => {
      if (gen !== setupPreviewGen) return;
      loading.textContent = "Could not load preview: " + e;
      host.replaceChildren(loading);
    });
}

function setupSeedInventoryMount(host) {
  if (!host) return;
  const gen = ++setupInventoryGen;
  host.replaceChildren();
  const loading = el("p", "hint");
  loading.innerHTML = spinner("Reading seed inventory…");
  host.appendChild(loading);
  if (!getApp().SeedInventory) {
    loading.textContent = "Seed inventory unavailable — rebuild the console app.";
    return;
  }
  ensureSetupState();
  getApp().SeedInventory(resetProfile, resetFeatures, resetServices, resetSeeding, selectedEcosystems(), selectedAgentAllow())
    .then((inv) => {
      if (gen !== setupInventoryGen) return;
      seedInvData = inv; // baseline for the selection toggles
      host.replaceChildren(renderSetupSeedInventory(inv));
    })
    .catch((e) => {
      if (gen !== setupInventoryGen) return;
      loading.textContent = "Could not load seed scope: " + e;
      host.replaceChildren(loading);
    });
}

function renderSetupSeedInventory(inv) {
  const frag = document.createDocumentFragment();
  if (!inv) return frag;

  const head = setupSectionTitle(
    "Seed scope",
    inv.reachable
      ? "What the active seed contract will include — conversational agents vs instinct reflexes"
      : "Import manifests not reachable from this build — counts are heuristic only");
  frag.appendChild(head);

  if (!inv.reachable) {
    const warn = el("p", "hint warn-text");
    warn.textContent = "Run the console from a source checkout to inspect package manifests.";
    frag.appendChild(warn);
    return frag;
  }

  const meta = el("div", "seed-inv-meta");
  const prof = el("span");
  prof.innerHTML = "<b>Contract</b> <code>" + esc(inv.seed_profile || "—") + "</code>";
  meta.appendChild(prof);
  if (inv.filter_active) {
    const filt = el("span");
    filt.innerHTML = "<b>Agent filter</b> " + (inv.filter_source === "operator" ? "operator override" : "profile allowlist");
    meta.appendChild(filt);
  }
  frag.appendChild(meta);

  const sum = inv.summary || {};
  const summary = el("div", "seed-inv-summary");
  summary.appendChild(seedInvCountTile(sum.ecosystems_included, "Ecosystems"));
  summary.appendChild(seedInvCountTile(sum.agents_included, "Agents"));
  summary.appendChild(seedInvCountTile(sum.instincts_included, "Instincts"));
  if ((sum.agents_excluded || 0) + (sum.instincts_excluded || 0) > 0) {
    const ex = el("span", "seed-inv-excluded-note");
    ex.textContent = (sum.agents_excluded || 0) + " agents + " + (sum.instincts_excluded || 0) + " instincts omitted";
    summary.appendChild(ex);
  }
  frag.appendChild(summary);

  frag.appendChild(sectionHint(
    "Click to compose what seeds: toggle ecosystems on/off, then narrow the roster per ecosystem. " +
    "Ecosystems marked <b>platform</b> (admin · brand · social) are the platform's own core; the rest are opt-in demo content. " +
    "<b>admin</b> always seeds; agent selection is a global roster filter."));

  // Ecosystem selector — every ecosystem as a selectable chip (on = will seed).
  const ecoSel = el("div", "seed-eco-select");
  ecoSel.appendChild(labelEl("Ecosystems"));
  const ecoChips = el("div", "sel-chips");
  for (const eco of (inv.ecosystems || [])) {
    const on = seedEcoOn(eco);
    ecoChips.appendChild(selChip(eco.name || eco.slug, on, () => toggleSeedEco(eco.slug), {
      locked: eco.slug === "admin",
      platform: !!eco.is_platform,
      title: eco.slug,
    }));
  }
  ecoSel.appendChild(ecoChips);
  frag.appendChild(ecoSel);

  // Roster composition — one faceted picker across every included ecosystem,
  // instead of per-ecosystem chip walls. Exclusion is a GLOBAL allow-list by
  // slug, so this scales to dozens of agents (the chip wall did not).
  frag.appendChild(renderSeedRosterRow(inv));

  return frag;
}

// renderSeedRosterRow — the compact "N of M will seed · Choose agents…" control
// that opens the entityPicker modal. Counts collapse duplicate slugs across
// ecosystems (exclusion is global by slug), matching selectedAgentAllow().
function renderSeedRosterRow(inv) {
  const wrap = el("div", "seed-roster");
  wrap.appendChild(labelEl("Agents & instincts"));

  let total = 0, included = 0;
  const seen = new Set();
  for (const eco of (inv.ecosystems || [])) {
    if (!seedEcoOn(eco)) continue;
    for (const a of [...(eco.agents || []), ...(eco.instincts || [])]) {
      if (seen.has(a.slug)) continue;
      seen.add(a.slug);
      total++;
      if (!seedExcludedAgents.has(a.slug)) included++;
    }
  }

  const row = el("div", "seed-roster-row");
  const btn = el("button", "g-btn g-btn-secondary seed-roster-btn");
  btn.type = "button";
  btn.textContent = "Choose agents…";
  btn.disabled = !total;
  btn.onclick = () => openSeedRosterPicker(inv);
  row.appendChild(btn);

  const summary = el("span", "seed-roster-summary");
  if (!total) {
    summary.textContent = "No agents in the selected ecosystems";
  } else if (included === total) {
    summary.textContent = "All " + total + " will seed";
  } else {
    summary.textContent = included + " of " + total + " will seed · " + (total - included) + " omitted";
  }
  row.appendChild(summary);
  wrap.appendChild(row);
  return wrap;
}

// openSeedRosterPicker builds the deduped agent/instinct roster across included
// ecosystems and opens the multi-select modal. Confirm rebuilds the global
// excluded set from what was left unchecked, preserving exclusions for slugs
// outside the current view (e.g. an ecosystem toggled off).
function openSeedRosterPicker(inv) {
  const bySlug = new Map();
  for (const eco of (inv.ecosystems || [])) {
    if (!seedEcoOn(eco)) continue;
    const add = (a, type) => {
      let it = bySlug.get(a.slug);
      if (!it) {
        it = {
          id: a.slug, label: a.slug, type, ecos: [],
          name: a.name || "", desc: a.description || "",
          tags: Array.isArray(a.tags) ? a.tags : [], model: a.model || "",
        };
        bySlug.set(a.slug, it);
      }
      if (!it.ecos.includes(eco.name || eco.slug)) it.ecos.push(eco.name || eco.slug);
    };
    for (const a of (eco.agents || [])) add(a, "agent");
    for (const a of (eco.instincts || [])) add(a, "instinct");
  }
  const items = [...bySlug.values()].sort((a, b) => a.id.localeCompare(b.id));
  const selected = items.filter((i) => !seedExcludedAgents.has(i.id)).map((i) => i.id);
  const ecoNames = [...new Set([].concat(...items.map((i) => i.ecos)))].sort();

  const facets = [
    { label: "Kind", options: [
      { id: "agent", label: "Agents", test: (i) => i.type === "agent" },
      { id: "instinct", label: "Instincts", test: (i) => i.type === "instinct" },
    ] },
  ];
  if (ecoNames.length > 1) {
    facets.push({ label: "Ecosystem", options: ecoNames.map((n) => ({ id: n, label: n, test: (i) => i.ecos.includes(n) })) });
  }

  entityPicker({
    title: "Compose the seed roster",
    subtitle: "Checked agents & instincts will seed. Exclusion applies platform-wide by slug.",
    items,
    selected,
    facets,
    searchPlaceholder: "Search name, slug, tag, or model…",
    // Search across the human-facing detail too, so "audit" or a model name matches.
    searchText: (i) => [i.id, i.name, i.type, i.desc, (i.tags || []).join(" "), i.model, i.ecos.join(" ")].join(" "),
    itemTitle: (i) => i.name || i.id,
    // Keep the slug visible (operators filter by it) alongside kind + ecosystem.
    itemMeta: (i) => i.id + " · " + i.type + (i.ecos.length ? " · " + i.ecos.join(", ") : ""),
    itemDescription: (i) => i.desc,
    // Model chip first (distinct style), then capability tags.
    itemTags: (i) => (i.model ? [{ text: i.model, kind: "model" }] : []).concat((i.tags || []).map((t) => ({ text: t, kind: "tag" }))),
    confirmLabel: "Apply roster",
    onConfirm: (sel) => {
      const inView = new Set(items.map((i) => i.id));
      const next = new Set([...seedExcludedAgents].filter((s) => !inView.has(s)));
      for (const it of items) if (!sel.has(it.id)) next.add(it.id);
      seedExcludedAgents = next;
      refreshSetupView();
    },
  });
}

// selChip — the reusable selectable chip for composing entities out of packages.
// on = selected; locked = required (non-toggle). Reused for ecosystems, agents,
// and (later) other entity types.
function selChip(label, on, onClick, opts) {
  opts = opts || {};
  const chip = el("button", "sel-chip" + (on ? " on" : "") + (opts.locked ? " locked" : "") + (opts.platform ? " platform" : ""));
  chip.type = "button";
  chip.textContent = label;
  if (opts.title) chip.title = (opts.platform ? "platform ecosystem · " : "") + opts.title + (opts.locked ? " · required" : (on ? " · will seed" : " · omitted"));
  if (opts.locked) chip.disabled = true;
  else chip.onclick = onClick;
  return chip;
}

function seedInvCountTile(n, label) {
  const tile = el("div", "seed-inv-count");
  const num = el("b");
  num.textContent = String(n != null ? n : "—");
  tile.appendChild(num);
  const lbl = el("span");
  lbl.textContent = label;
  tile.appendChild(lbl);
  return tile;
}

function renderSetupImpactPreview(p) {
  const frag = document.createDocumentFragment();
  if (!p) return frag;

  const dur = el("div", "impact-duration");
  dur.textContent = p.duration_label || ("~" + (p.duration_minutes_est || "?") + " min");
  frag.appendChild(dur);

  const meta = el("div", "impact-meta");
  const prov = el("span");
  prov.innerHTML = "<b>Providers</b> " + esc(p.provider_summary || "—");
  meta.appendChild(prov);
  const aut = el("span");
  aut.innerHTML = "<b>Autonomy</b> " + esc(p.autonomy_summary || "—");
  meta.appendChild(aut);
  const conc = el("span");
  conc.innerHTML = "<b>Concurrency</b> " + esc(p.concurrency_summary || "—");
  meta.appendChild(conc);
  frag.appendChild(meta);

  const grades = el("div", "impact-grades");
  for (const g of p.grades || []) {
    const tile = el("div", "impact-grade");
    const letter = el("span", "grade-letter grade-" + String(g.letter || "c").toLowerCase());
    letter.textContent = g.letter || "?";
    tile.appendChild(letter);
    const body = el("div", "impact-grade-body");
    const lbl = el("b");
    lbl.textContent = g.label || g.key || "";
    body.appendChild(lbl);
    const det = el("span");
    det.textContent = g.detail || "";
    body.appendChild(det);
    tile.appendChild(body);
    grades.appendChild(tile);
  }
  frag.appendChild(grades);

  const inv = el("div", "impact-inventory");
  for (const c of p.inventory || []) {
    const tile = el("div", "impact-inv-tile");
    const num = el("b");
    num.textContent = String(c.est != null ? c.est : "—");
    tile.appendChild(num);
    const lbl = el("span");
    lbl.textContent = c.label || c.key || "";
    tile.appendChild(lbl);
    if (c.hint) {
      const hint = el("em");
      hint.textContent = c.hint;
      tile.appendChild(hint);
    }
    inv.appendChild(tile);
  }
  frag.appendChild(inv);

  for (const n of p.notes || []) {
    const note = el("p", "hint impact-note");
    note.textContent = n;
    frag.appendChild(note);
  }
  return frag;
}

function applySetupBacklogWarnings(callout) {
  if (!callout) return;
  callout.querySelectorAll("[data-backlog-warn]").forEach((n) => n.remove());
  const conv = setupBacklogSnapshot && setupBacklogSnapshot.convergence;
  if (!conv) return;
  const insertBefore = callout.querySelector(".setup-callout-static-warn") || callout.firstChild;
  if (usesLocalModels() && conv.local_mode_active && resetProfile === "minimal") {
    const localWarn = el("p", "setup-callout-warn");
    localWarn.dataset.backlogWarn = "1";
    localWarn.textContent = "The stack currently runs local Ollama. A minimal reset removes that overlay and switches back to cloud provider routes.";
    callout.insertBefore(localWarn, insertBefore);
  }
  if (conv.vectorization_blocked) {
    const vecWarn = el("p", "setup-callout-warn");
    vecWarn.dataset.backlogWarn = "1";
    vecWarn.textContent = "Current stack: " + (conv.vectorization_reason || "embeddings are blocked") + ". A local_ollama reset should fix this.";
    callout.insertBefore(vecWarn, insertBefore);
  }
}

function fetchSetupBacklogSnapshot(gen, mount) {
  if (!getApp().Backlog) return;
  getApp().Backlog()
    .then((b) => {
      if (gen !== shared.viewRenderGen) return;
      setupBacklogSnapshot = b;
      applySetupBacklogWarnings(mount && mount.querySelector(".setup-callout"));
    })
    .catch(() => { setupBacklogSnapshot = null; });
}

function confirmSetupCard(s) {
  const rc = el("div", "card setup-section section-card setup-confirm-card");
  rc.appendChild(setupSectionTitle("Confirm & run", "Destructive — wipes the database and reseeds"));

  const summary = el("p", "setup-summary");
  summary.textContent = setupSummaryLine();
  rc.appendChild(summary);

  const changed = resetChangedSummary();
  if (changed) {
    const c = el("p", "hint setup-diff");
    c.innerHTML = `<b>Changed from default:</b> ${esc(changed)}`;
    rc.appendChild(c);
  }

  const callout = el("div", "setup-callout");
  if (!usesLocalModels()) {
    const localWarn = el("p", "setup-callout-warn");
    localWarn.textContent = "This profile does not enable local models. Embeddings and agents route to cloud providers — on a dev laptop without API keys, vectorization and RAG will fail. Prefer Local dev (local_ollama) for daily use.";
    callout.appendChild(localWarn);
  }
  applySetupBacklogWarnings(callout);
  const warn = el("p", "setup-callout-warn setup-callout-static-warn");
  warn.textContent = "This stops containers, wipes the database, and reseeds. Expect several minutes (up to ~30 for full profiles).";
  callout.appendChild(warn);
  const confLabel = el("label", "toggle setup-confirm-check");
  const conf = el("input"); conf.type = "checkbox"; conf.id = "reset-confirm";
  confLabel.appendChild(conf);
  confLabel.appendChild(document.createTextNode(" I understand this wipes the current stack data"));
  callout.appendChild(confLabel);
  rc.appendChild(callout);

  const verify = el("div", "setup-verify");
  verify.appendChild(labelEl("After reset"));
  const verifyRow = el("label", "toggle");
  const vcb = el("input"); vcb.type = "checkbox"; vcb.checked = setupRunCoreSmoke;
  verifyRow.appendChild(vcb);
  verifyRow.appendChild(document.createTextNode(" Run core smoke (non-destructive)"));
  verify.appendChild(verifyRow);
  const gateHint = el("p", "hint");
  gateHint.textContent = "Full fresh-install gate (CLI): lf tools run fresh-install confirm=true path=reset profile=minimal";
  verify.appendChild(gateHint);
  rc.appendChild(verify);

  const impactHost = el("div", "setup-impact");
  const impactHead = setupSectionTitle("Expected impact", "Heuristic grades from profile + toggles — not guarantees");
  impactHost.appendChild(impactHead);
  const impactBody = el("div", "setup-impact-body");
  impactHost.appendChild(impactBody);
  rc.appendChild(impactHost);
  setupImpactPreviewMount(impactBody);
  vcb.onchange = () => {
    setupRunCoreSmoke = vcb.checked;
    setupImpactPreviewMount(impactBody);
  };

  const runBtn = button("Run setup", true, () => {
    if (!conf.checked) { showConsole("Tick the confirmation box first.\n"); return; }
    if (!setupCanRun(s)) { showConsole("Fix model preflight or start the stack first.\n"); return; }
    runBtn.disabled = true;
    showConsole(`Setup (profile: ${resetProfile})…\n`);
    const lm = usesLocalModels() ? resetLocalModels : null;
    // The backend refuses overlapping mutations (exclusive gate), so even if
    // this button is rebuilt enabled by a re-render, a second click can't
    // start a second reset — the refusal lands in the console as an error.
    // selectedEcosystems()/selectedAgentAllow() carry the interactive scope panel
    // choices (empty = the profile default; unchanged behavior when untouched).
    getApp().RunReset(resetProfile, resetFeatures, resetServices, selectedEcosystems(), resetSeeding, lm, selectedAgentAllow(), setupPosture, (resetModifiers || []).includes("seed_all_providers"), setupRunCoreSmoke)
      .then((r) => {
        // "smoke_failed" arrives as a VALUE (not a rejection): the reset
        // itself succeeded and the platform is usable — say so instead of
        // painting a healthy install as an error.
        if (r === "smoke_failed") {
          appendConsole("\n[reset complete — smoke verification found issues; see the failures above]");
        } else {
          appendConsole("\n[" + r + "]");
        }
        // Close the loop: mark the stack just-seeded so the shell hands off to
        // Overview once it reports ready. Re-poll a few times (not just once at
        // 3s) so the hand-off still fires if the ready transition tails long —
        // a single poll could land mid-transition and strand the user on Setup.
        invalidateStackCaches();
        shared.justSeeded = true;
        [3000, 8000, 15000, 25000].forEach((ms) => setTimeout(() => hooks.refresh(), ms));
      })
      .catch((e) => appendConsole("Error: " + e))
      .finally(() => { runBtn.disabled = !setupCanRun(s) || !conf.checked; });
  });
  const syncRunBtn = () => {
    runBtn.disabled = !setupCanRun(s) || !conf.checked;
  };
  setupSyncRunBtn = syncRunBtn; // let the async catalog load re-evaluate the button
  conf.onchange = syncRunBtn;
  syncRunBtn();
  const row = actionRow(runBtn);
  if (s.phase === "ready" && getApp().RunSmoke) {
    const smokeBtn = button("Verify only (smoke)", false, () => {
      smokeBtn.disabled = true;
      showConsole("Running core smoke…\n");
      getApp().RunSmoke("core")
        .then((r) => appendConsole("\n[" + r + "]"))
        .catch((e) => appendConsole("Error: " + e))
        .finally(() => { smokeBtn.disabled = false; });
    });
    row.appendChild(smokeBtn);
  }
  rc.appendChild(row);
  return rc;
}

// setupSyncRunBtn re-evaluates the current render's Run button after async
// state (the model catalog) lands; rebound by each confirmSetupCard render.
let setupSyncRunBtn = null;

function setupCanRun(s) {
  if (!s || !s.docker_running) return false;
  // A still-loading catalog (null) is NOT ready — otherwise a fast click can
  // start a local-models reset before preflight confirms the models exist.
  if (usesLocalModels() && (!modelCatalog || !modelCatalog.ok)) return false;
  return true;
}

async function viewSetup(v, gen) {
  const s = shared.lastStatus || {};
  if (gen == null) gen = shared.viewRenderGen;
  lastSetupPhaseKey = setupPhaseKey(s); // baseline for the status poll's banner-only updates
  v.appendChild(setupPhaseBanner(s));

  if (!s.docker_running && s.phase !== "deps_missing" && s.phase !== "blocked" && s.phase !== "docker_starting") {
    v.appendChild(viewFlow([
      sectionCard("Unavailable", null, textEl("Start the stack first — seeding needs running containers.")),
      outputCard("Setup command output"),
    ]));
    return;
  }
  if (s.phase === "deps_missing" || s.phase === "blocked" || s.phase === "docker_starting" || s.phase === "stack_down") {
    v.appendChild(viewFlow([outputCard("Setup command output")]));
    return;
  }

  const mount = el("div", "view-flow setup-flow");
  mount.id = "setup-mount";
  const loading = el("p", "hint setup-loading");
  loading.innerHTML = skeleton({ lines: 6 });
  mount.appendChild(loading);
  v.appendChild(mount);

  try {
    if (!resetSchema) {
      resetSchema = await getApp().ResetSchema();
      if (gen !== shared.viewRenderGen) return;
    }
    const prof = resetSchema.profiles.find((x) => x.id === resetProfile) || resetSchema.profiles[0];
    if (!prof) throw new Error("No reset profiles in schema");
    if (!shared.resetEcoList) {
      try { shared.resetEcoList = await getApp().Ecosystems(); } catch (_) { shared.resetEcoList = []; }
      if (gen !== shared.viewRenderGen) return;
    }

    mount.replaceChildren();
    if (!resetResolvedBaseFeatures) {
      await initSetupLoadout();
      if (gen !== shared.viewRenderGen) return;
    }
    ensureSetupState();
    if (!resetSchema.setup_modes || !resetSchema.setup_modes.length) {
      const prof = resetSchema.profiles.find((x) => x.id === resetProfile) || resetSchema.profiles[0];
      if (prof && !resetResolvedBaseFeatures) applyProfileDefaults(prof);
      resetResolvedBaseFeatures = { ...resetFeatures };
      resetResolvedSeeding = resetSeeding || "";
    }
    mount.appendChild(postureCard());
    mount.appendChild(modeModifierPicker());

    // Models & providers — the primary infra decision, right after the blueprint
    // and before the roster/service detail. Hydrate it async: the local path
    // preflights Ollama, the cloud path reads which providers have keys.
    mount.appendChild(modelsProvidersCard());
    (usesLocalModels() ? refreshModelCatalog() : loadProvidersStatus()).then(() => {
      if (gen !== shared.viewRenderGen || (shared.currentView !== "setup" && shared.currentView !== "reset")) return;
      const card = mount.querySelector(".models-card");
      if (card) card.replaceWith(modelsProvidersCard());
      if (setupSyncRunBtn) setupSyncRunBtn(); // catalog verdict gates the Run button
    });

    const seedInvCard = el("div", "card setup-section section-card setup-seed-inventory-card");
    const seedInvBody = el("div", "setup-seed-inventory");
    seedInvCard.appendChild(seedInvBody);
    mount.appendChild(seedInvCard);
    setupSeedInventoryMount(seedInvBody);

    mount.appendChild(servicesCard());
    mount.appendChild(setupAdvancedCard());

    const footer = el("div", "setup-footer");
    footer.appendChild(confirmSetupCard(s));
    footer.appendChild(setupConsoleCard());
    mount.appendChild(footer);

    fetchSetupBacklogSnapshot(gen, mount);
    restoreSetupScrollIfNeeded();
  } catch (e) {
    if (gen !== shared.viewRenderGen) return;
    mount.replaceChildren(sectionCard("Setup unavailable", null, textEl(String(e))));
    mount.appendChild(outputCard("Setup command output"));
  }
}

function resetChangedSummary() {
  if (!resetResolvedBaseFeatures || !resetFeatures || !resetSchema) return "";
  const base = resetResolvedBaseFeatures;
  const diffs = [];
  for (const t of resetSchema.toggles) {
    if (Boolean(base[t.key]) !== Boolean(resetFeatures[t.key])) {
      diffs.push(`${t.name} ${resetFeatures[t.key] ? "on" : "off"}`);
    }
  }
  return diffs.join(", ");
}

function setupSectionTitle(title, subtitle) { return sectionTitle(title, subtitle); }

function setupConsoleCard() { return outputCard("Streamed progress from bootstrap, setup, and smoke"); }

export { updateSetupPhase };

export default {
  id: "reset",
  title: "Setup",
  render: viewSetup,
};
