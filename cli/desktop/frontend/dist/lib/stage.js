// lib/stage.js — the Console's launcher-stage model.
//
// ONE derived stage drives the whole shell: which nav items exist, where the
// app lands on boot, which nav item carries the "do this next" accent, and
// how the footer status pill reads. Views never guess at platform readiness
// themselves — they consume the stage the shell derived.
//
// Pure module (no DOM, no Wails) so the derivation is node-testable.

// Stage manifest. navVisible uses the nav's data-view names (index.html).
// pill: { state, label } feeds ui/components.statusPill — `state` is the
// canonical lifecycle vocabulary (healthy/degraded/blocked/disabled/unknown).
export const STAGES = {
  welcome: {
    id: "welcome",
    nav: ["welcome", "settings"],
    landing: "welcome",
    cta: "welcome",
    pill: { state: "unknown", label: "Not installed" },
  },
  docker_wait: {
    id: "docker_wait",
    nav: ["welcome", "settings"],
    landing: "welcome",
    cta: "welcome",
    pill: { state: "unknown", label: "Docker starting…" },
  },
  stack_down: {
    id: "stack_down",
    // Integrations stays visible stack-down: its host block (file-layer keys,
    // local engine liveness) never needs the platform.
    nav: ["welcome", "reset", "lifecycle", "health", "integrations", "logs", "disk", "update", "settings"],
    landing: "welcome",
    cta: "welcome",
    pill: { state: "disabled", label: "Stopped" },
  },
  unseeded: {
    id: "unseeded",
    nav: ["overview", "integrations", "reset", "lifecycle", "health", "performance", "logs", "disk", "update", "settings"],
    landing: "reset",
    cta: "reset",
    pill: { state: "degraded", label: "Setup needed" },
  },
  ready: {
    id: "ready",
    nav: ["overview", "integrations", "lifecycle", "reset", "health", "logs", "disk", "backup", "update", "performance", "settings", "laborforge"],
    landing: "overview",
    cta: null,
    pill: { state: "healthy", label: "Operational" },
  },
  degraded: {
    id: "degraded",
    nav: ["overview", "integrations", "lifecycle", "reset", "health", "logs", "disk", "backup", "update", "performance", "settings", "laborforge"],
    landing: "overview",
    cta: null,
    pill: { state: "degraded", label: "Degraded" },
  },
};

// deriveStage — map a Status() payload to a stage id. Mirrors the phase
// semantics in lib/status.js (isUnseeded) and the Go lifecycle Phase:
// deps_missing/blocked → welcome; docker_starting → docker_wait;
// stack_down → stack_down; unseeded/needs_setup → unseeded; ready → ready;
// anything else while running → degraded (running-but-unhealthy is still a
// fully operable console). No status at all reads as welcome — the shell
// shows the guided path rather than an empty error shrine.
export function deriveStage(status) {
  if (!status) return "welcome";
  const phase = String(status.phase || "");
  if (phase === "deps_missing" || phase === "blocked") return "welcome";
  if (phase === "docker_starting") return "docker_wait";
  if (phase === "stack_down") return "stack_down";
  if (status.phase === "unseeded" || status.needs_setup) return "unseeded";
  if (phase === "ready") return "ready";
  return "degraded";
}

export function stageManifest(stageId) {
  return STAGES[stageId] || STAGES.welcome;
}

// Onboarding progress rail — the four legs of first-run, shown as a stepper in
// the shell so a new user can see the shape of the whole journey (not just the
// one glowing tab). Driven by the SAME derived stage as everything else.
export const ONBOARDING_STEPS = ["Install", "Start", "Configure", "Ready"];

// stageStep — 0-based index into ONBOARDING_STEPS for a stage, or null when the
// stage isn't part of the onboarding funnel (the rail is hidden then). Multiple
// stages can share a step: docker_wait and stack_down are both the "Start" leg,
// ready and degraded are both the terminal "Ready" leg (the shell hides the rail
// once ready, so the completion hand-off carries the "you made it" moment).
const STAGE_STEP = {
  welcome: 0,
  docker_wait: 1,
  stack_down: 1,
  unseeded: 2,
  ready: 3,
  degraded: 3,
};
export function stageStep(stageId) {
  const i = STAGE_STEP[stageId];
  return i === undefined ? null : i;
}
