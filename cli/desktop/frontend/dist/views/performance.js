// views/performance.js — Performance tab: platform tuning knobs (concurrency
// profile, worker pools, Ollama engine settings). Migrated verbatim from the
// pre-refactor main.js:
//   · viewPerformance            (lines 1973-1984)
//   · tuningCard / tnField / tnSelect / tnInput / loadTuning / applyTuning
//                                (lines 3505-3614)
// Dropped (dead pre-refactor): none in these ranges.
// Note: the benchmark UI (runBenchmark, lines 697/709-723) belongs to the
// overview view per the inventory — viewPerformance never references it, so
// it is NOT duplicated here.
// The "tuning" EventsOn handler stays in main.js; it targets #tuning-out,
// which this module creates per render (same element id as before).
// Rule E: t.env_path (Go host path) now goes through esc() in the
// sectionHint <code> interpolation (inventory §8, line 3579).

import { getApp } from "../lib/app.js";
import { esc } from "../lib/dom.js";
import { skeleton, spinner, note } from "../ui/components.js";
import { el, textEl, sectionCard, viewFlow, actionRow, intro, sectionHint, button, safe } from "../ui/layout.js";

function viewPerformance(v) {
  const app = getApp();
  v.appendChild(viewFlow([
    intro(
      "Performance knobs for the platform — concurrent LLM calls, background worker pools, and the " +
      "local Ollama engine. Applying these writes <code>docker/.env</code> and recreates the api + " +
      "worker containers. The benchmark grades models directly against their engine."),
    benchmarkCard(),
    (app && app.PlatformTuning)
      ? tuningCard()
      : sectionCard("Unavailable", null, textEl("Start the stack to edit performance settings.")),
  ]));
  // Hydrate AFTER the cards are in the DOM: both loaders find their elements
  // by id, which only works on attached nodes. Calling loadTuning inside
  // tuningCard() (as the pre-refactor code did once the tuning card moved from
  // Settings to Performance) bailed silently on the null element and left the
  // form stuck on the loading skeleton — bug found live 2026-07-02.
  if (app && app.PlatformTuning) loadTuning();
  benchHydrateModels();
}

// --- Benchmark ---------------------------------------------------------------
// Configurable model benchmark. Providers:
//   · Host Ollama — free; tok/s is ENGINE-REPORTED (eval_count/eval_duration),
//     so laptop sleep/idle can never corrupt it. Models come from /api/tags.
//   · OpenRouter — runs the same corpus through their OpenAI-compatible API
//     with the key stored in config/api_keys.yaml (never shown to this UI).
//     REAL API SPEND — the card warns loudly.
//   · Custom — any OpenAI-compatible base URL (LM Studio, vLLM, LocalAI…).
// tok/s over OpenAI-compatible APIs is wall-clock (the only thing available).

let benchProvider = "ollama";
let benchModels = new Set();      // ollama: selected chips
let benchInstalledList = null;    // last BenchModels() result (null = not loaded)
let benchBusy = false;

function benchmarkCard() {
  const body = el("div", "card-body");
  const form = el("div", "bench-form"); form.id = "bench-form";
  body.appendChild(form);
  const out = el("div"); out.id = "bench-out";
  body.appendChild(out);
  renderBenchForm(form);
  return sectionCard(
    "Model benchmark",
    "Grade models on a fixed corpus — throughput + quality signals; raw runs saved to a gitignored file",
    body);
}

function renderBenchForm(form) {
  form = form || document.getElementById("bench-form");
  if (!form) return;
  form.replaceChildren();

  // Provider row
  const provRow = el("div", "bench-row");
  const provLabel = el("label"); provLabel.textContent = "Provider";
  const prov = el("select"); prov.id = "bench-provider";
  [["ollama", "Host Ollama — free, engine-reported tok/s"],
   ["openrouter", "OpenRouter — uses your stored key (REAL COST)"],
   ["custom", "Custom OpenAI-compatible URL"]].forEach(([v, l]) => {
    const o = el("option"); o.value = v; o.textContent = l; if (v === benchProvider) o.selected = true;
    prov.appendChild(o);
  });
  prov.onchange = () => { benchProvider = prov.value; renderBenchForm(); benchHydrateModels(); };
  provRow.appendChild(provLabel); provRow.appendChild(prov);
  form.appendChild(provRow);

  if (benchProvider === "openrouter") {
    const warn = el("div", "bench-warn");
    warn.innerHTML = note(
      "Every run bills your OpenRouter key (read from config/api_keys.yaml — configure it in Setup → Models & providers). tok/s here is wall-clock, not engine-reported.",
      { sev: "warning", title: "Real API cost" });
    form.appendChild(warn);
  }
  if (benchProvider === "custom") {
    const epRow = el("div", "bench-row");
    const epLabel = el("label"); epLabel.textContent = "Base URL";
    const ep = el("input"); ep.id = "bench-endpoint"; ep.type = "text";
    ep.placeholder = "http://127.0.0.1:1234/v1"; ep.autocomplete = "off"; ep.spellcheck = false;
    epRow.appendChild(epLabel); epRow.appendChild(ep);
    form.appendChild(epRow);
  }

  // Models row — chips for ollama (from the engine), free text otherwise.
  const modRow = el("div", "bench-row bench-models-row");
  const modLabel = el("label"); modLabel.textContent = "Models";
  modRow.appendChild(modLabel);
  if (benchProvider === "ollama") {
    const chips = el("div", "chips bench-model-chips"); chips.id = "bench-model-chips";
    chips.innerHTML = spinner("Reading installed models…");
    modRow.appendChild(chips);
  } else {
    const inp = el("input"); inp.id = "bench-models-text"; inp.type = "text";
    inp.placeholder = benchProvider === "openrouter" ? "e.g. deepseek/deepseek-v4-flash, qwen/qwen3-8b" : "model ids, comma-separated";
    inp.autocomplete = "off"; inp.spellcheck = false;
    modRow.appendChild(inp);
  }
  form.appendChild(modRow);

  // Prompt sets + iterations
  const setRow = el("div", "bench-row");
  const setLabel = el("label"); setLabel.textContent = "Prompts";
  setRow.appendChild(setLabel);
  const sets = el("div", "bench-sets");
  [["reasoning", "Reasoning"], ["persona", "Persona"], ["structured", "Strict JSON"]].forEach(([v, l]) => {
    const lab = el("label", "toggle bench-set");
    const cb = el("input"); cb.type = "checkbox"; cb.checked = true; cb.dataset.set = v;
    lab.appendChild(cb); lab.appendChild(document.createTextNode(" " + l));
    sets.appendChild(lab);
  });
  setRow.appendChild(sets);
  const iterLabel = el("label"); iterLabel.textContent = "Iterations";
  setRow.appendChild(iterLabel);
  const iter = el("select"); iter.id = "bench-iters";
  [1, 2, 3, 5].forEach((n) => { const o = el("option"); o.value = String(n); o.textContent = String(n) + "×"; iter.appendChild(o); });
  setRow.appendChild(iter);
  form.appendChild(setRow);

  const run = button("Run benchmark", true, () => runBench(run));
  run.id = "bench-run";
  form.appendChild(actionRow(run));
  form.appendChild(sectionHint(
    "Fixed corpus: one reasoning task, one persona task, one strict-JSON task — the signals we've seen " +
    "regress on small models (empty replies, <b>&lt;think&gt;</b> leakage, JSON adherence)."));
}

// benchHydrateModels fills the ollama chip picker from the engine's installed
// tags; every chip starts selected (the classic "grade what I have" run).
async function benchHydrateModels() {
  if (benchProvider !== "ollama") return;
  const app = getApp();
  const chips = document.getElementById("bench-model-chips");
  if (!app || !app.BenchModels || !chips) { if (chips) chips.textContent = "Model list unavailable — rebuild the console app."; return; }
  const models = await safe(() => app.BenchModels(""), null);
  const host = document.getElementById("bench-model-chips");
  if (!host) return;
  if (!models || !models.length) {
    host.textContent = "Ollama unreachable (or no models pulled) — is it running on 127.0.0.1:11434?";
    return;
  }
  if (benchInstalledList == null || benchInstalledList.join() !== models.join()) {
    benchModels = new Set(models); // fresh engine state → select all
  }
  benchInstalledList = models;
  host.replaceChildren();
  for (const m of models) {
    const chip = el("button", "chip bench-chip" + (benchModels.has(m) ? " on" : ""));
    chip.type = "button"; chip.textContent = m;
    chip.onclick = () => {
      if (benchModels.has(m)) benchModels.delete(m); else benchModels.add(m);
      chip.classList.toggle("on", benchModels.has(m));
    };
    host.appendChild(chip);
  }
}

async function runBench(btn) {
  if (benchBusy) return;
  const app = getApp();
  if (!app || !app.RunBenchmark) return;
  const out = document.getElementById("bench-out");

  const opts = { provider: benchProvider, endpoint: "", models: [], prompt_sets: [], iterations: 1 };
  if (benchProvider === "ollama") {
    opts.models = Array.from(benchModels);
    if (!opts.models.length) { if (out) out.innerHTML = note("Pick at least one model chip.", { sev: "warning" }); return; }
  } else {
    const txt = document.getElementById("bench-models-text");
    opts.models = (txt && txt.value ? txt.value.split(",") : []).map((s) => s.trim()).filter(Boolean);
    if (!opts.models.length) { if (out) out.innerHTML = note("Enter at least one model id.", { sev: "warning" }); return; }
  }
  if (benchProvider === "custom") {
    const ep = document.getElementById("bench-endpoint");
    opts.endpoint = (ep && ep.value || "").trim();
  }
  document.querySelectorAll("#bench-form .bench-set input").forEach((cb) => {
    if (cb.checked) opts.prompt_sets.push(cb.dataset.set);
  });
  if (!opts.prompt_sets.length) { if (out) out.innerHTML = note("Pick at least one prompt set.", { sev: "warning" }); return; }
  const iter = document.getElementById("bench-iters");
  opts.iterations = iter ? parseInt(iter.value, 10) || 1 : 1;

  benchBusy = true;
  const label = btn.textContent;
  btn.disabled = true; btn.textContent = "Benchmarking…";
  if (out) out.innerHTML = spinner(`Benchmarking ${opts.models.length} model(s) — up to a few minutes, keep the window open…`);
  let r = null, err = null;
  try { r = await app.RunBenchmark(opts); } catch (e) { err = e; }
  benchBusy = false;
  btn.disabled = false; btn.textContent = label;
  const host = document.getElementById("bench-out");
  if (!host) return;
  if (err || !r || !r.models || !r.models.length) {
    host.innerHTML = note("Benchmark failed: " + esc(String(err || "no results")), { sev: "error", htmlMessage: esc(String(err || "no results — is the engine reachable?")) });
    return;
  }
  renderBenchResults(host, r);
}

function renderBenchResults(host, r) {
  host.replaceChildren();
  const meta = el("p", "hint bench-meta");
  const metric = r.metric_source === "engine"
    ? "tok/s is engine-reported (sleep-proof)"
    : "tok/s is wall-clock (network + host load included)";
  meta.textContent = `${r.provider} @ ${r.endpoint} · ${metric} · ${r.iterations}× per prompt`;
  host.appendChild(meta);
  const tbl = el("table", "bench-table");
  const head = el("tr");
  ["Model", "tok/s", "avg out", "avg ms", "empty", "think", "JSON ok", "err"].forEach((h) => { const th = el("th"); th.textContent = h; head.appendChild(th); });
  tbl.appendChild(head);
  for (const m of r.models) {
    const tr = el("tr");
    [m.model, m.tok_per_sec, m.avg_out_tokens, m.avg_latency_ms, benchPct(m.empty_rate), benchPct(m.think_leak_rate), benchPct(m.json_valid_rate), m.errors]
      .forEach((c) => { const td = el("td"); td.textContent = String(c); tr.appendChild(td); });
    tbl.appendChild(tr);
  }
  host.appendChild(tbl);
  if (r.saved_path) {
    const p = el("p", "hint"); p.textContent = "Raw runs saved → " + r.saved_path;
    host.appendChild(p);
  }
}
function benchPct(x) { return Math.round((Number(x) || 0) * 100) + "%"; }

function tuningCard() {
  const body = el("div", "card-body");
  const form = el("div", "tuning-form"); form.id = "tuning-form";
  form.innerHTML = skeleton({ lines: 5 });
  body.appendChild(form);
  const out = el("pre", "tuning-out"); out.id = "tuning-out"; out.style.display = "none";
  body.appendChild(out);
  return sectionCard(
    "Platform tuning",
    "Concurrency, worker pools, and Ollama engine — writes docker/.env and recreates api + workers",
    body);
}

function tnField(label, control, hint) {
  const row = el("div", "tn-field");
  const l = el("label"); l.textContent = label;
  row.appendChild(l);
  row.appendChild(control);
  if (hint) { const h = el("span", "tn-hint"); h.textContent = hint; row.appendChild(h); }
  return row;
}
function tnSelect(id, opts, val) {
  const s = el("select"); s.id = id;
  for (const o of opts) {
    const op = el("option"); op.value = o.value; op.textContent = o.label;
    if (o.value === val) op.selected = true;
    s.appendChild(op);
  }
  return s;
}
function tnInput(id, val, ph) {
  const i = el("input"); i.id = id; i.type = "text"; i.value = val || "";
  if (ph) i.placeholder = ph;
  i.autocomplete = "off"; i.spellcheck = false;
  return i;
}

async function loadTuning() {
  const app = getApp();
  const form = document.getElementById("tuning-form");
  if (!app || !form || !app.PlatformTuning) { if (form) form.textContent = ""; return; }
  let t;
  try { t = await app.PlatformTuning(); } catch (_) { form.textContent = "Tuning is unavailable right now."; return; }
  if (!t || !t.available) { form.textContent = "Set up / start the stack to edit platform tuning."; return; }
  form.innerHTML = "";

  const rec = t.recommended_profile || "";
  const envLabel = t.env_label || "";
  const profByName = {};
  (t.profiles || []).forEach((p) => { profByName[p.name] = p; });
  // "Auto" (the blank profile) resolves to the env-derived recommendation at
  // runtime, so its effective LLM concurrency is the recommended profile's.
  const llmForProfile = (name) => {
    const p = profByName[name === "" ? rec : name];
    return p ? (p.llm || 0) : 0;
  };

  const profOpts = (t.profiles || []).map((p) => {
    let label;
    if (p.name === "") {
      label = rec
        ? "Auto — matches your environment (" + (envLabel || "local") + " → " + rec + ")"
        : "Auto — matches your environment";
    } else {
      label = p.name + " — " + p.desc;
    }
    if (p.name !== "" && p.name === rec) label += "  · recommended";
    return { value: p.name, label };
  });
  form.appendChild(tnField("Concurrency profile", tnSelect("tn-profile", profOpts, t.profile || ""),
    "How many LLM turns run at once + parallel background jobs."));

  // Recommendation + the "why low concurrency on a single GPU" explanation. The
  // knobs already defaulted low at runtime (env-derived); this makes that choice
  // visible, recommended, and explained instead of a mislabeled blank.
  if (rec) {
    const recLLM = llmForProfile("");
    const reco = el("div", "tn-reco");
    const head = el("div", "tn-reco-head");
    head.textContent = "Recommended for this stack: " + rec.charAt(0).toUpperCase() + rec.slice(1) +
      (recLLM > 0 ? " (" + recLLM + " LLM call" + (recLLM === 1 ? "" : "s") + " at a time)" : "");
    reco.appendChild(head);
    const why = el("div", "tn-reco-why");
    why.textContent =
      "On a single GPU only one model runs at a time — a fully-loaded 8 GB card can't hold a second model " +
      "context, so extra concurrent calls queue instead of speeding up (and oversubscribing thrashes VRAM into " +
      "slow CPU-offload). Low concurrency is the correct default for a local single-GPU box, not a limitation. " +
      "The live tok/s tile is a 5-minute average, so it reads lower than a model's raw decode speed even when " +
      "nothing is wrong.";
    reco.appendChild(why);
    form.appendChild(reco);
  }
  form.appendChild(tnField("Worker pool", tnSelect("tn-pool", [
    { value: "", label: "default (threads)" }, { value: "threads", label: "threads" }, { value: "prefork", label: "prefork" },
  ], t.worker_pool || "")));
  form.appendChild(tnField("Workers — high priority", tnInput("tn-conc", t.worker_concurrency, "4")));
  form.appendChild(tnField("Workers — low priority", tnInput("tn-conc-low", t.worker_low_concurrency, "8")));

  if (t.ollama_managed) {
    const sub = el("div", "tn-subhead"); sub.textContent = "Ollama (host engine)"; form.appendChild(sub);
    form.appendChild(tnField("Max loaded models", tnInput("tn-ol-max", t.ollama_max_loaded, "auto"),
      "On 8 GB VRAM set 2 so the chat model + CPU embedder coexist — 1 makes them evict each other and stalls memory."));
    form.appendChild(tnField("Parallel requests", tnInput("tn-ol-par", t.ollama_num_parallel, "auto"),
      "Requests the engine decodes at once. Keep 1 on 8 GB; match it to the profile's LLM number — a higher profile without this just queues."));
    form.appendChild(tnField("Keep-alive", tnInput("tn-ol-keep", t.ollama_keep_alive, "5m / -1"),
      "How long a model stays resident after use. -1 pins it (no reload lag); 5m frees VRAM sooner."));
    const warn = el("div", "tn-couple-warn"); warn.id = "tn-couple-warn"; warn.style.display = "none";
    form.appendChild(warn);
    const ck = el("label", "toggle tn-restart");
    const rb = el("input"); rb.type = "checkbox"; rb.id = "tn-restart-ollama"; rb.checked = true;
    ck.appendChild(rb);
    ck.appendChild(document.createTextNode(" Restart Ollama after applying (needed for OLLAMA_* to take effect)"));
    form.appendChild(ck);
  }

  const status = el("span", "status-text recover-status"); status.id = "tn-status";
  const apply = button("Apply & restart workers", true, () => applyTuning(apply, status));
  apply.id = "tn-apply";
  const row = actionRow(apply, status);
  form.appendChild(row);

  // Coupling warning: the profile's LLM concurrency vs the engine's parallelism.
  // Raising the profile without raising OLLAMA_NUM_PARALLEL just builds an Ollama
  // queue (docs: "keep LLM_SEMAPHORE_LIMIT equal to OLLAMA_NUM_PARALLEL"). Only
  // meaningful when the host-engine section is present (num_parallel is editable).
  const updateCoupleWarn = () => {
    const warnEl = document.getElementById("tn-couple-warn");
    if (!warnEl) return;
    const sel = document.getElementById("tn-profile");
    const llm = llmForProfile(sel ? sel.value : "");
    const parEl = document.getElementById("tn-ol-par");
    const parRaw = parEl ? parEl.value.trim() : "";
    const par = parRaw === "" ? 1 : parseInt(parRaw, 10); // Ollama defaults to ~1 under 8 GB pressure
    if (llm > 1 && !isNaN(par) && par < llm) {
      warnEl.textContent =
        "This profile allows " + llm + " LLM calls at once, but Ollama decodes " + par + " in parallel — the " +
        "other " + (llm - par) + " just queue. Set “Parallel requests” to " + llm + " (needs VRAM for " +
        llm + " model contexts) or pick a lower profile.";
      warnEl.style.display = "";
    } else {
      warnEl.style.display = "none";
    }
  };
  const profSel = document.getElementById("tn-profile");
  if (profSel) profSel.addEventListener("change", updateCoupleWarn);
  const parInp = document.getElementById("tn-ol-par");
  if (parInp) parInp.addEventListener("input", updateCoupleWarn);
  updateCoupleWarn();

  if (t.env_path) form.appendChild(sectionHint("Writes to <code>" + esc(t.env_path) + "</code> (your secrets there are preserved)."));
}

async function applyTuning(btn, status) {
  const app = getApp();
  if (!app || !app.ApplyTuning) return;
  const val = (id) => { const e = document.getElementById(id); return e ? e.value.trim() : ""; };
  const checked = (id) => { const e = document.getElementById(id); return !!(e && e.checked); };
  const input = {
    profile: val("tn-profile"),
    worker_pool: val("tn-pool"),
    worker_concurrency: val("tn-conc"),
    worker_low_concurrency: val("tn-conc-low"),
    ollama_max_loaded: val("tn-ol-max"),
    ollama_num_parallel: val("tn-ol-par"),
    ollama_keep_alive: val("tn-ol-keep"),
    restart_ollama: checked("tn-restart-ollama"),
  };
  const out = document.getElementById("tuning-out");
  if (out) { out.style.display = "block"; out.textContent = ""; }
  btn.disabled = true;
  btn.innerHTML = `<span class="spinner"></span><span>Applying…</span>`;
  status.className = "status-text recover-status";
  status.textContent = "";
  try {
    await app.ApplyTuning(input);
    status.textContent = "Applied — api + workers recreated.";
    status.className = "status-text recover-status ok";
  } catch (e) {
    status.textContent = "Apply failed: " + e;
    status.className = "status-text recover-status bad";
  } finally {
    btn.disabled = false;
    btn.textContent = "Apply & restart workers";
  }
}

export default {
  id: "performance",
  title: "Performance",
  render: viewPerformance,
};
