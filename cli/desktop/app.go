package main

import (
	"context"
	"fmt"
	"os"
	"strings"

	"github.com/laborforge/cli/internal/appservice"
	wruntime "github.com/wailsapp/wails/v2/pkg/runtime"
)

// App is the Wails-bound backend. Every exported method is callable from the
// frontend over the Wails bridge (window.go.main.App.*). It is a thin adapter
// over internal/appservice, which holds all the testable logic.
type App struct {
	ctx     context.Context
	svc     *appservice.Service
	console *consoleServer
}

// NewApp constructs the bound app.
func NewApp() *App {
	return &App{svc: appservice.New()}
}

// startup captures the Wails runtime context and starts the Console↔site control
// channel (see docs/plans/CONSOLE_SITE_CONTROL_CHANNEL.md). The channel lets the
// navigated-to site call back into the Console — first use: "Back to Console".
func (a *App) startup(ctx context.Context) {
	a.ctx = ctx
	a.console = newConsoleServer(a.svc.Version(ctx).AppVersion, func() {
		wruntime.WindowReloadApp(a.ctx) // return to the Console's embedded UI
	})
	a.console.start()
}

// ConsoleMarker returns the per-launch token the embedded frontend appends to
// the site URL (?lfconsole=<token>) so the site knows it was opened by — and can
// talk back to — this Console. Empty if the control channel didn't start.
func (a *App) ConsoleMarker() string {
	if a.console == nil {
		return ""
	}
	return a.console.token
}

// Status returns the current lifecycle view for the setup screen.
func (a *App) Status() (*appservice.StatusView, error) {
	return a.svc.Status(a.ctx)
}

// Disk returns the disk-usage view (mirrors `lf cleanup`).
func (a *App) Disk() (*appservice.DiskView, error) {
	return a.svc.Disk(a.ctx)
}

// GetDefaultMode returns the landing surface ("shell" | "site"). Default: shell.
func (a *App) GetDefaultMode() string { return a.svc.GetDefaultMode() }

// SetDefaultMode persists the landing surface.
func (a *App) SetDefaultMode(mode string) error { return a.svc.SetDefaultMode(mode) }

// PlatformTuning reads the operator concurrency/worker/ollama knobs for the
// Settings tab (env-var scope, outside platform/ecosystem cascading config).
func (a *App) PlatformTuning() (*appservice.TuningView, error) {
	return a.svc.PlatformTuning(a.ctx)
}

// ApplyTuning persists the tuning edits to docker/.env (+ host env for ollama)
// and recreates api + workers so they take effect. Streams progress as "tuning".
func (a *App) ApplyTuning(in appservice.TuningInput) (string, error) {
	return a.svc.ApplyTuning(a.ctx, in, func(line string) {
		wruntime.EventsEmit(a.ctx, "tuning", line)
	})
}

// StartStack / StopStack / RestartStack drive the local stack's lifecycle and
// return the command output for the shell's console. StartStack additionally
// streams docker compose's live per-service progress over the "stack" event
// channel — a first-time bring-up can spend minutes pulling images, and
// without this the console showed nothing between "Starting stack…" and
// either success or a final error, indistinguishable from a hang.
func (a *App) StartStack() (string, error) {
	return a.svc.StartStack(a.ctx, func(line string) {
		wruntime.EventsEmit(a.ctx, "stack", line)
	})
}
func (a *App) StopStack() (string, error)    { return a.svc.StopStack(a.ctx) }
func (a *App) RestartStack() (string, error) { return a.svc.RestartStack(a.ctx) }

// Logs returns the last 200 lines of the stack's combined logs (read-only).
func (a *App) Logs() (string, error) { return a.svc.Logs(a.ctx, 200) }

// DiskPrune reclaims build cache + dangling images. DiskCompact launches the
// elevated WSL2-disk compactor (Windows).
func (a *App) DiskPrune() (string, error)   { return a.svc.DiskPrune(a.ctx) }
func (a *App) DiskCompact() (string, error) { return a.svc.DiskCompact(a.ctx) }

// Ecosystems lists the stack's ecosystems (Overview). Stats returns the
// platform's flat counts (LaborForge panel badges).
func (a *App) Ecosystems() ([]appservice.EcoView, error) { return a.svc.Ecosystems(a.ctx) }
func (a *App) Stats() (map[string]float64, error)        { return a.svc.Stats(a.ctx) }

// Snapshot is the Overview's live read of the stack: container health (always
// available when Docker is up) plus best-effort platform stats + ecosystems.
func (a *App) Snapshot() (*appservice.SnapshotView, error) { return a.svc.Snapshot(a.ctx) }

// PlatformStatus is the Overview's rich census (agent active/disabled split, MCP
// instance health, engagement/capability/cost texture) from /api/public/status —
// the detail the flat inventory counts drop. Best-effort; degrades when the API
// is down.
func (a *App) PlatformStatus() (*appservice.PlatformStatusView, error) {
	return a.svc.PlatformStatus(a.ctx)
}

// TriggerAutonomy fires a moment-of-autonomy for every active agent now (the
// Overview's "Bump" button). Mutating, operator-initiated.
func (a *App) TriggerAutonomy() (*appservice.AutonomyTriggerView, error) {
	return a.svc.TriggerAutonomy(a.ctx)
}

// Backlog is the scheduled-work pipeline + activity gate behind the live queue —
// what's coming, not just what's in-flight (Overview "Upcoming" readout). Read-only.
func (a *App) Backlog() (*appservice.BacklogView, error) {
	return a.svc.Backlog(a.ctx)
}

// --- operator actions (Operate / Maintain tabs) — each shells the matching `lf`
// command via the appservice runLF helper. Mutating, operator-initiated. ---

// Doctor runs the prerequisite/diagnostic check (Operate → Health).
func (a *App) Doctor() (string, error) { return a.svc.Doctor(a.ctx) }

// RecoverSeeding retries LLM seeding steps skipped on a prior reset (Operate → Health).
func (a *App) RecoverSeeding() (string, error) { return a.svc.RecoverSeeding(a.ctx) }

// Backup archives db + config + uploads + vectors (Maintain → Backup).
func (a *App) Backup() (string, error) { return a.svc.Backup(a.ctx) }

// AutonomyPause / AutonomyResume / Converge drive the autonomy gates
// (Operate → Lifecycle, Autonomy card).
func (a *App) AutonomyPause(full bool) (string, error) { return a.svc.AutonomyPause(a.ctx, full) }
func (a *App) AutonomyResume() (string, error)         { return a.svc.AutonomyResume(a.ctx) }
func (a *App) Converge(force bool) (string, error)     { return a.svc.Converge(a.ctx, force) }

// RunBenchmark grades the selected models on the prompt corpus (Performance →
// Benchmark). Provider presets: ollama (engine-reported, sleep-proof tok/s),
// openrouter (key read Go-side from config, REAL SPEND), custom
// OpenAI-compatible URL. Blocking (up to a few minutes) — caller shows progress.
func (a *App) RunBenchmark(opts appservice.BenchOptions) (*appservice.BenchResult, error) {
	return a.svc.RunBenchmark(a.ctx, opts)
}

// BenchModels lists model tags installed at an Ollama endpoint ("" → default
// host Ollama) — feeds the benchmark UI's model picker.
func (a *App) BenchModels(endpoint string) ([]string, error) {
	return a.svc.BenchModels(a.ctx, endpoint)
}

// OllamaAlive is the fast host-engine liveness probe (Overview polls it; a
// dead Ollama on a running stack surfaces as a fix action instead of being
// invisible behind a green phase).
func (a *App) OllamaAlive() bool { return a.svc.OllamaAlive(a.ctx) }

// IntegrationsAudit powers Monitor → Integrations: every integration the
// platform can use × configured-state (which credential layer) × 7-day usage
// × health, merged with host truths (file-layer keys, local engine). Review
// surface — key material never crosses this boundary.
func (a *App) IntegrationsAudit() (*appservice.IntegrationsAuditView, error) {
	return a.svc.IntegrationsAudit(a.ctx)
}

// RestartOllama restarts the host Ollama process (Windows; no-op elsewhere).
func (a *App) RestartOllama() error { return a.svc.RestartOllamaEngine(a.ctx) }

// RecoverDegradations triggers the recovery workflow appropriate to the active
// degradation states (provider-health probe + entity sweep + activity-pause
// reconcile) and returns a before/after summary. Mutating, operator-initiated.
func (a *App) RecoverDegradations() (*appservice.RecoverResult, error) {
	return a.svc.RecoverDegradations(a.ctx)
}

// ServiceHealth is the Activity readout's "is anything wrong" signal — container
// health straight from Docker (unhealthy / down counts), available even when the
// platform API is down.
func (a *App) ServiceHealth() (*appservice.ServiceHealthView, error) {
	return a.svc.ServiceHealth(a.ctx)
}

// Resources is the live host load (CPU/RAM the stack is consuming) for the
// Overview's Host audit.
func (a *App) Resources() (*appservice.ResourcesView, error) { return a.svc.Resources(a.ctx) }

// HostStats is live HOST hardware telemetry (CPU/RAM/disk/GPU) for the Overview's
// Host audit — the whole machine, independent of Docker.
func (a *App) HostStats() (*appservice.HostStatsView, error) { return a.svc.HostStats(a.ctx) }

// OpStatus returns the current/last streamed operation (rebuild/pull/update) so
// the UI can recover progress after a webview reload.
func (a *App) OpStatus() *appservice.OpView { return a.svc.OpStatus(a.ctx) }

// OpenLog opens the current/last operation's complete on-disk log in the OS
// default handler — the full record, never truncated or dropped by the webview.
func (a *App) OpenLog() error {
	v := a.svc.OpStatus(a.ctx)
	if v == nil || v.LogPath == "" {
		return fmt.Errorf("no log file for the current operation")
	}
	return openPath(v.LogPath)
}

// RebuildInTerminal runs the rebuild in a real, visible console window where the
// OS owns streaming — the native CLI experience, from the GUI.
func (a *App) RebuildInTerminal() error {
	cmdline, err := a.svc.RebuildCommand(a.ctx)
	if err != nil {
		return err
	}
	return openTerminal("LaborForge Rebuild", cmdline)
}

// Throughput is the platform's live LLM activity rate (tokens/sec, cost/min).
func (a *App) Throughput() (*appservice.ThroughputView, error) { return a.svc.Throughput(a.ctx) }

// WorkQueue is the background-work backlog + rough drain ETA (the #1436 metric)
// for the Activity readout — "is there a large queue of work?".
func (a *App) WorkQueue() (*appservice.WorkQueueView, error) { return a.svc.WorkQueue(a.ctx) }

// GenerationCalls is the live feed of recent provider calls (text/embedding/
// audio/video/image) for the Overview's Generation Calls subtab.
func (a *App) GenerationCalls() (*appservice.GenerationFeedView, error) {
	return a.svc.GenerationCalls(a.ctx)
}

// GenerationCallTrace expands one Generation Calls card into its turn — the
// tool calls and sibling provider calls sharing its trace_id.
func (a *App) GenerationCallTrace(callID int64) (*appservice.TraceView, error) {
	return a.svc.GenerationCallTrace(a.ctx, callID)
}

// SiteBase resolves the best reachable frontend origin (host-side HTTP probe),
// for the in-window "Open site" navigation. OpenSiteExternal opens a site route
// in the system browser — a reliable fallback the frontend uses if in-window
// navigation is blocked.
func (a *App) SiteBase() string { return a.svc.SiteBase(a.ctx) }
func (a *App) OpenSiteExternal(route string) string {
	base := a.svc.SiteBase(a.ctx)
	if base == "" {
		return ""
	}
	url := base + route
	wruntime.BrowserOpenURL(a.ctx, url)
	return url
}

// Reset: the canonical config schema for the pathway, plus a streamed run over
// the full DeploymentProfile space (mutating + destructive).
func (a *App) ResetSchema() (*appservice.ResetSchemaView, error) { return a.svc.ResetSchema(a.ctx) }
func (a *App) OllamaPreflight(textModel, visionModel, embedModel string, skipVision bool) (*appservice.OllamaPreflightView, error) {
	return a.svc.OllamaPreflight(a.ctx, textModel, visionModel, embedModel, skipVision)
}
func (a *App) ModelCatalog(useLocalModels bool, textModel, visionModel, embedModel string, skipVision bool) (*appservice.ModelCatalogView, error) {
	return a.svc.ModelCatalog(a.ctx, useLocalModels, textModel, visionModel, embedModel, skipVision)
}
func (a *App) SecretsStatus() (*appservice.SecretsStatusView, error) {
	return a.svc.SecretsStatus(a.ctx)
}

// ProvidersStatus reports which cloud LLM providers have a key configured (Setup
// → cloud path). SetProviderKey writes a real key into config/api_keys.yaml so
// the seeder picks it up when the stack first comes up.
func (a *App) ProvidersStatus() (*appservice.ProvidersStatusView, error) {
	return a.svc.ProvidersStatus(a.ctx)
}
func (a *App) SetProviderKey(provider, key string) error {
	return a.svc.SetProviderKey(a.ctx, provider, key)
}
func (a *App) RunSmoke(suite string) (string, error) {
	return a.svc.RunSmoke(a.ctx, suite, func(line string) {
		wruntime.EventsEmit(a.ctx, "smoke", line)
	})
}
func (a *App) RunReset(profile string, features map[string]bool, services, ecosystems []string, seeding string, localModels *appservice.LocalModelsInput, agentSlugs []string, posture string, seedAllProviders bool, runCoreSmoke bool) (string, error) {
	return a.svc.RunReset(a.ctx, profile, features, services, ecosystems, seeding, localModels, agentSlugs, posture, seedAllProviders, runCoreSmoke, func(line string) {
		wruntime.EventsEmit(a.ctx, "reset", line)
	})
}
func (a *App) ResetPreview(profile string, features map[string]bool, services []string, seeding string, runCoreSmoke bool) (*appservice.ResetPreviewView, error) {
	return a.svc.ResetPreview(a.ctx, profile, features, services, seeding, runCoreSmoke)
}
func (a *App) SeedInventory(profile string, features map[string]bool, services []string, seeding string, ecosystems, agentSlugs []string) (*appservice.SeedInventoryView, error) {
	return a.svc.SeedInventory(a.ctx, profile, features, services, seeding, ecosystems, agentSlugs)
}
func (a *App) ResolveSetup(mode, specialist string, modifiers []string, expertFeatures map[string]bool) (*appservice.ResolvedSetupView, error) {
	return a.svc.ResolveSetup(a.ctx, mode, specialist, modifiers, expertFeatures)
}
func (a *App) InferSetup(profile string, features map[string]bool) (*appservice.SetupSelectionView, error) {
	return a.svc.InferSetup(a.ctx, profile, features)
}

// Git panel: read-only info, plus pull + rebuild (mutating).
func (a *App) GitInfo() (*appservice.GitView, error) { return a.svc.GitInfo(a.ctx) }
func (a *App) GitPull() (string, error)              { return a.svc.GitPull(a.ctx) }
func (a *App) Rebuild() (string, error) {
	return a.svc.RebuildStream(a.ctx, func(line string) {
		wruntime.EventsEmit(a.ctx, "rebuild", line)
	})
}

// Version + updates (sidebar footer). Version is the app + codebase identity;
// CheckUpdates fetches then re-reads it; UpdateStack pulls + rebuilds with
// streamed "update" events; Relaunch restarts the shell to pick up a new build.
func (a *App) Version() *appservice.VersionView {
	v := a.svc.Version(a.ctx)
	// Stamp the Console binary's own identity (axis 3) alongside the platform's
	// code/stack identity, so the UI never conflates them: the "Update" action
	// (UpdateStack) only rebuilds the docker services — never this exe.
	v.DesktopBuild = desktopBuild
	v.DesktopUpdateAvailable = desktopBuild != "dev" && v.ShortSHA != "" &&
		!strings.HasPrefix(desktopBuild, v.ShortSHA) && !strings.HasPrefix(v.ShortSHA, desktopBuild)
	return v
}
func (a *App) CheckUpdates() (*appservice.VersionView, error) {
	err := a.svc.Fetch(a.ctx)
	return a.svc.Version(a.ctx), err
}
func (a *App) UpdateStack() (string, error) {
	return a.svc.UpdateStack(a.ctx, func(line string) {
		wruntime.EventsEmit(a.ctx, "update", line)
	})
}

// UpdateDesktopApp is the single seam for updating the Console BINARY itself —
// deliberately separate from UpdateStack (which only rebuilds the docker
// services). It is intentionally a reporting stub for now: a running .exe can't
// overwrite itself in place (it needs a staged swap + Relaunch — spawnRelaunch
// already does the restart half), and a shipped Console carries no build
// toolchain. Delivering a new binary (download a published build → stage → swap
// → Relaunch) is the no-repo distribution / auto-updater work, which plugs in
// here. Until then this reports HOW the desktop app updates rather than
// pretending the stack "Update" covers it.
func (a *App) UpdateDesktopApp() (string, error) {
	if desktopBuild == "dev" {
		return "This Console was built from source — rebuild it (`wails build` in cli/desktop) and Relaunch to pick up Console changes. The stack \"Update\" only rebuilds api / worker / celery.", nil
	}
	return "Desktop app updates are delivered by the installer / auto-updater, not the in-app stack update. Reinstall to update the Console itself.", nil
}

// ConfirmUpdate shows a native confirmation before the mutating update, so a
// stray footer click can't pull + rebuild (restarting live services) silently.
func (a *App) ConfirmUpdate(behind int) bool {
	msg := "Pull the latest code and rebuild the core services?"
	if behind > 0 {
		msg = fmt.Sprintf("Pull %d new commit(s) and rebuild the core services?", behind)
	}
	msg += "\n\nThis restarts api / worker / celery and can take a few minutes."
	sel, err := wruntime.MessageDialog(a.ctx, wruntime.MessageDialogOptions{
		Type:    wruntime.QuestionDialog,
		Title:   "Update LaborForge",
		Message: msg,
	})
	return err == nil && (sel == "Yes" || sel == "Update")
}
func (a *App) Relaunch() error {
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	if err := spawnRelaunch(exe); err != nil {
		return err
	}
	wruntime.Quit(a.ctx)
	return nil
}

// RunBootstrap installs/starts Docker, streaming progress as "bootstrap" events
// the frontend listens for. Returns the final result code.
func (a *App) RunBootstrap() (string, error) {
	res, err := a.svc.RunBootstrap(a.ctx, func(line string) {
		wruntime.EventsEmit(a.ctx, "bootstrap", line)
	})
	return string(res), err
}

// TODO(next slice): logs viewer polish.
