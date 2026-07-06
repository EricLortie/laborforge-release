package lifecycle

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/dockerenv"
	"github.com/laborforge/cli/internal/output"
	"github.com/laborforge/cli/internal/tools"
	"github.com/laborforge/cli/internal/tools/mcp"
)

// ResetTool performs a full platform reset
type ResetTool struct{}

func (t *ResetTool) Name() string { return "reset" }

func (t *ResetTool) Description() string {
	return "Perform a full platform reset - stops containers, wipes database, and reseeds. Use with caution!"
}

func (t *ResetTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"confirm": map[string]any{
				"type":        "boolean",
				"description": "Must be true to confirm the reset",
			},
			"profile": map[string]any{
				"type":        "string",
				"description": "Reset profile: minimal (smoke), quiet (stable workspace), dev (federated to prod), triad, standard, full (with tests), local_ollama (fully local), solo_agent, creative_workstation, research_node",
				"enum":        []string{"minimal", "quiet", "dev", "triad", "standard", "full", "local_ollama", "solo_agent", "creative_workstation", "research_node"},
				"default":     "standard",
			},
			"use_local_models": map[string]any{
				"type":        "boolean",
				"description": "Seed all agents against host Ollama (text+vision) instead of cloud providers. Requires the models pulled; a host pre-flight runs before any destructive step.",
				"default":     false,
			},
			"use_local_image_engine": map[string]any{
				"type":        "boolean",
				"description": "Route image generation (ecosystem logos, agent avatars) to the dev-only LocalAI engine instead of a cloud provider. Pair with skip_branding=false / skip_avatars=false to actually generate. Never set on a prod reset.",
				"default":     false,
			},
			"text_model": map[string]any{
				"type":        "string",
				"description": "Override the local Ollama text/tool-calling model tag (only with use_local_models; empty = qwen3:8b).",
			},
			"vision_model": map[string]any{
				"type":        "string",
				"description": "Override the local Ollama vision model tag (only with use_local_models; empty = gemma3:4b).",
			},
			"image_model": map[string]any{
				"type":        "string",
				"description": "Override the local image-engine model tag (only with use_local_image_engine; empty = sdxl).",
			},
			"skip_avatars": map[string]any{
				"type":        "boolean",
				"description": "Skip AI-generated agent avatars (default: true). Set false to generate them (locally when use_local_image_engine is on).",
				"default":     true,
			},
			"preserve_documents": map[string]any{
				"type":        "boolean",
				"description": "Keep uploaded documents (default: false)",
				"default":     false,
			},
			"limit_documents": map[string]any{
				"type":        "boolean",
				"description": "Limit to 5 documents per ecosystem/agent (default: false, true for dev profile)",
				"default":     false,
			},
			"skip_branding": map[string]any{
				"type":        "boolean",
				"description": "Skip AI-generated branding images (default: false, true for dev profile)",
				"default":     false,
			},
			"run_tests": map[string]any{
				"type":        "boolean",
				"description": "Run post-seed test suites (default: false, true for full profile)",
				"default":     false,
			},
			"run_simulations": map[string]any{
				"type":        "boolean",
				"description": "Run post-seed platform simulations (default: false, true for full profile)",
				"default":     false,
			},
			"run_agent_exercise_audit": map[string]any{
				"type":        "boolean",
				"description": "Run reset-time seeded agent/tool audit exercises (default: true except minimal profile)",
				"default":     true,
			},
			"agent_exercise_blocking": map[string]any{
				"type":        "boolean",
				"description": "Fail reset if reset-time agent/tool audit has deterministic failures (default: false)",
				"default":     false,
			},
			"skip_onboarding": map[string]any{
				"type":        "boolean",
				"description": "DEV/TEST ONLY: mark seeded agents consent-exempt instead of running the LLM-driven onboarding workflow. Ignored when LABORFORGE_ENV=prod (real onboarding always runs). Lets a deterministic / no-credit seed finish without the onboarding gate timing out (run_seed.py exit 16), and agents start activities immediately.",
				"default":     false,
			},
			"seed_openclaw": map[string]any{
				"type":        "boolean",
				"description": "Start OpenClaw container and seed external agents like Molty",
				"default":     true,
			},
			"install_external_deps": map[string]any{
				"type":        "boolean",
				"description": externalDepsParamDescription(),
				"default":     true,
			},
			"verbose": map[string]any{
				"type":        "boolean",
				"description": "Show detailed output from all commands",
				"default":     false,
			},
			"review": map[string]any{
				"type":        "boolean",
				"description": "Open chat with AI assistant to review results before opening platform",
				"default":     false,
			},
			"snapshot_first": map[string]any{
				"type": "boolean",
				"description": "Snapshot every active tenant ecosystem BEFORE the destructive reset, " +
					"then restore after seed. Preserves eval baselines, memories, degradation " +
					"history, and timeline events across the reset cycle. Writes to " +
					"imports/snapshots/<timestamp>/ via scripts/snapshot/snapshot_all_tenants.py.",
				"default": false,
			},
			"ecosystems": map[string]any{
				"type":  "array",
				"items": map[string]any{"type": "string"},
				"description": "Restrict seeding to exactly these ecosystem slugs " +
					"(e.g. [\"admin\",\"hipster-energy\"]). Empty/omitted = the active seed " +
					"profile's full ecosystem set. Passed to the seeder as SEED_ECOSYSTEM_SLUGS; " +
					"the launch integrity gates scope to this subset. `admin` is the platform " +
					"control plane — omitting it is unsupported.",
			},
			"compose_profiles": map[string]any{
				"type":  "array",
				"items": map[string]any{"type": "string"},
				"description": "Optional Docker Compose profiles to bring up " +
					"(e.g. [\"voice\",\"ops_ui\",\"storage\",\"video-production\",\"openclaw\"]). " +
					"Empty/omitted = legacy bring-up (voice/livekit always on, no extra " +
					"services). When set, voice/livekit start only if \"voice\" is included.",
			},
			"options": map[string]any{
				"type": "object",
				"description": "Advanced raw ResetOptions overlay applied after profile + toggles. " +
					"Keys are ResetOptions field names, matched case-insensitively (e.g. SkipVision, " +
					"IncludePerfTests, AgentTags, SimulationCategories, LocalImageModel) — lets ANY " +
					"reset option be set from a custom invocation without a dedicated param. Profile " +
					"identity stays owned by the `profile` arg.",
			},
		},
		"required": []string{"confirm"},
	}
}

func (t *ResetTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryLifecycle,
		RequiresDocker: true,
		Dangerous:      true,
	}
}

func (t *ResetTool) Execute(args map[string]any) (*tools.Result, error) {
	confirm, _ := args["confirm"].(bool)
	if !confirm {
		return &tools.Result{
			Success: false,
			Error:   "Reset requires confirmation. Set confirm=true to proceed.",
		}, nil
	}

	// Ensure config/api_keys.yaml exists before reset. The local/keyless
	// paths (e.g. local_ollama) need no cloud keys, so rather than hard-
	// halting a fresh clone we auto-create the file from the template with
	// placeholders and continue; cloud capabilities simply seed disabled
	// until real keys are added. Only halt if the template is also missing.
	if !apiKeysExists() {
		if created, path := ensureAPIKeysFromTemplate(); created {
			output.PrintWarning("config/api_keys.yaml was missing — created it from the template (placeholders) at " + path + ". The local (Ollama) path works as-is; add real keys there and re-run for cloud providers.")
		} else {
			return &tools.Result{
				Success: false,
				Error:   "config/api_keys.yaml not found, and config/api_keys_template.yaml is missing too — cannot continue. Restore the template or create config/api_keys.yaml.",
			}, nil
		}
	}

	// Provision docker/.env secrets BEFORE any `docker compose` runs. The dev
	// compose requires INTERNAL_SERVICE_JWT_SECRET with no fallback, and a fresh
	// clone has no docker/.env — so without this the first compose interpolation
	// (the cleanup `down`, then `up`) fails before the stack ever starts. The
	// helper is idempotent: it generates only missing/empty trust-domain secrets,
	// never rotates an existing value, and writes dev-only keys (no cloud/prod
	// config that would trip the production-safety boot assertion).
	if root := findRepoRoot(); root != "" {
		if generated, envErr := dockerenv.EnsureSecrets(root); envErr != nil {
			return &tools.Result{
				Success: false,
				Error:   "could not provision docker/.env secrets: " + envErr.Error(),
			}, nil
		} else if len(generated) > 0 {
			output.PrintWarning("Generated local dev secrets in docker/.env (" + strings.Join(generated, ", ") + ") — gitignored, dev-only. For production, supply your own via docker/env.template.")
		}
		// Create the local auth-bypass marker so first login WORKS on a fresh
		// clone: the Console's "Superadmin access" (and /console/launch) needs
		// config/local_auth_bypass.flag to exist. This was the first-login
		// wall — the dev compose already sets ENVIRONMENT=development and the
		// LABORFORGE_LOCAL_AUTH_BYPASS magic value, but nothing ever created
		// the marker, so every fresh install dead-ended at the login screen.
		// Safe by construction: the API's gate chain (modules/dev/local_auth.py)
		// requires an EXPLICIT ENVIRONMENT=development plus the env value plus
		// a local request host, and prod boots assert this file's absence —
		// the marker alone grants nothing outside a local dev stack. The file
		// is gitignored; delete it to disable the bypass on your machine.
		if err := ensureLocalAuthBypassMarker(root); err != nil {
			output.PrintWarning("Could not create the local auth-bypass marker (Console superadmin sign-in will be unavailable): " + err.Error())
		}
	}

	// Build options from args
	opts := buildOptionsFromArgs(args)
	composeFile := findComposeFile()

	// Track if reset succeeded - used by cleanup
	resetSucceeded := false

	// Cleanup function - called on failure to leave system in known state
	cleanup := func() {
		if !resetSucceeded {
			output.PrintWarning("Reset failed - stopping all containers to leave system in clean state")
			// Stop all containers so the user can retry
			cmd := executil.Command("docker", "compose", "-f", composeFile, "down")
			cmd.Run() // Ignore errors - best effort cleanup
		}
	}
	defer cleanup()

	// Initialize progress tracker
	progress := output.NewResetProgress()

	// Generate run ID for artifact tracking
	runID := time.Now().Format("20060102_150405")

	// Track results for review
	resetResult := &ResetResult{
		RunID:     runID,
		StartTime: time.Now(),
		Options:   opts,
		Steps:     make([]StepResult, 0),
	}

	// Helper to track step results
	trackStep := func(name, status, message string, duration time.Duration) {
		resetResult.Steps = append(resetResult.Steps, StepResult{
			Name:     name,
			Status:   status,
			Message:  message,
			Duration: duration,
		})
	}

	// Determine total steps based on options
	// Base steps: 1-8 (cleanup, deps, build, volumes, services, workers, signing, seed, health) + 9 (ecosystem validation)
	totalSteps := 11 // Increased by 1 for package signing step
	if opts.InstallExternalDeps {
		totalSteps++
	}
	if opts.SeedOpenClaw {
		totalSteps++
	}
	if opts.RunPostSeedTests {
		totalSteps++
	}
	if opts.RunPostSeedSimulations {
		totalSteps++
	}
	if opts.SnapshotFirst {
		totalSteps += 2 // Step 0: snapshot, Step 7b: restore
	}
	progress.SetTotalSteps(totalSteps)

	// Print header
	output.PrintHeader("LABORFORGE PLATFORM RESET")

	// Show configuration summary
	opts.PrintSummary()

	// Prerequisite pre-flight: confirm the Docker daemon is up BEFORE the
	// destructive down/volume-wipe below. A stopped daemon otherwise only warns
	// at Step 1 and then fails deep in the bring-up — after the DB is gone.
	if err := CheckDockerDaemonReady(); err != nil {
		return &tools.Result{Success: false, Error: err.Error()}, nil
	}

	// Local models pre-flight: fail fast before any destructive action.
	// Verifies host-side Ollama is reachable AND that the configured models
	// (opts.LocalRequiredModels — the text model, plus the vision model when
	// vision is enabled) are pulled. The seeder would otherwise silently
	// disable agents when seed-time validation rejects uninstalled tags.
	if opts.UseLocalModels {
		fmt.Printf("\n%sLocal models pre-flight:%s checking Ollama on host...\n", output.Bold, output.Reset)
		if err := CheckLocalModelsPreflight(opts.LocalRequiredModels()); err != nil {
			fmt.Printf("%s%sLocal models pre-flight failed:%s\n%s\n",
				output.Bold, output.Red, output.Reset, err.Error())
			return nil, fmt.Errorf("local models pre-flight failed: %w", err)
		}
		fmt.Printf("%s%sLocal models pre-flight passed.%s All required models present.\n\n",
			output.Bold, output.Green, output.Reset)
		// Non-fatal: warn if the daemon can't hold the chat + embedding models
		// at once (otherwise embeddings stall and memory/RAG degrade silently).
		if w := OllamaConcurrencyWarning(); w != "" {
			fmt.Printf("%s%sOllama concurrency warning:%s %s\n\n",
				output.Bold, output.Yellow, output.Reset, w)
		}
	}

	// Step 0: Snapshot active tenants (optional, opt-in via --snapshot-first).
	// Runs WHILE the existing api container is still up so we can docker-exec
	// into it; must happen before Step 1 (compose down).
	// The snapshot path is captured here and passed to Step 7b (restore)
	// after seed completes. An empty path means nothing to restore.
	var snapshotPath string
	if opts.SnapshotFirst {
		progress.StartStep("Snapshotting active tenants (tenant-state preservation)")
		stepStart := time.Now()
		path, err := runTenantStateSnapshot(opts)
		if err != nil {
			// Non-fatal: snapshot failure is a warning, not a reset-blocker.
			// Operators can investigate the partial snapshot dir after reset.
			progress.CompleteStep("warning",
				fmt.Sprintf("Snapshot failed; reset continuing without preservation: %v", err),
				time.Since(stepStart))
			trackStep("Snapshot tenants", "warning", err.Error(), time.Since(stepStart))
		} else {
			snapshotPath = path
			progress.CompleteStep("success", fmt.Sprintf("Snapshot written to %s", path), time.Since(stepStart))
			trackStep("Snapshot tenants", "success", path, time.Since(stepStart))
		}
	}

	// Step 1: Stop all containers
	progress.StartStep("Stopping all containers")
	stepStart := time.Now()
	if err := runComposeCommandQuiet(composeFile, "down", !opts.PreserveDocuments); err != nil {
		progress.CompleteStep("warning", "Some containers may not have been running", time.Since(stepStart))
		trackStep("Stop containers", "warning", "Some containers may not have been running", time.Since(stepStart))
	} else {
		progress.CompleteStep("success", "All containers stopped", time.Since(stepStart))
		trackStep("Stop containers", "success", "All containers stopped", time.Since(stepStart))
	}

	// Step 2: Remove volumes (if not preserving)
	progress.StartStep("Cleaning up volumes")
	stepStart = time.Now()
	if !opts.PreserveDocuments && !opts.PreserveVolumes {
		volumesRemoved := removeVolumes()
		if volumesRemoved > 0 {
			progress.CompleteStep("success", fmt.Sprintf("%d volumes removed", volumesRemoved), time.Since(stepStart))
			trackStep("Clean volumes", "success", fmt.Sprintf("%d volumes removed", volumesRemoved), time.Since(stepStart))
		} else {
			progress.CompleteStep("success", "No volumes to remove", time.Since(stepStart))
			trackStep("Clean volumes", "success", "No volumes to remove", time.Since(stepStart))
		}
	} else {
		progress.CompleteStep("skipped", "Preserving data", time.Since(stepStart))
		trackStep("Clean volumes", "skipped", "Preserving data", time.Since(stepStart))
	}

	// Step 2b: Install external MCP dependencies (optional)
	if opts.InstallExternalDeps {
		progress.StartStep("Installing external MCP dependencies")
		stepStart = time.Now()
		progress.AddSubStep("Cloning external repos (davinci-resolve, obs-studio)...")

		extDepsTool := &mcp.ExternalDepsTool{}
		result, err := extDepsTool.Execute(map[string]any{})
		if err != nil {
			progress.CompleteStep("warning", "External deps installation had issues", time.Since(stepStart))
			trackStep("External deps", "warning", err.Error(), time.Since(stepStart))
		} else if !result.Success {
			progress.CompleteStep("warning", result.Message, time.Since(stepStart))
			trackStep("External deps", "warning", result.Message, time.Since(stepStart))
		} else {
			progress.CompleteStep("success", "External dependencies ready", time.Since(stepStart))
			trackStep("External deps", "success", result.Message, time.Since(stepStart))
		}
	}

	// Step 3: Start database services
	progress.StartStep("Starting database services")
	stepStart = time.Now()
	progress.AddSubStep("Starting PostgreSQL, Redis, ChromaDB...")
	if err := runComposeUpServicesQuiet(composeFile, []string{"postgres", "redis", "chroma"}); err != nil {
		progress.CompleteStep("error", "Failed to start database services", time.Since(stepStart))
		trackStep("Start databases", "error", "Failed to start database services", time.Since(stepStart))
		return &tools.Result{
			Success: false,
			Error:   "Failed to start database services: " + err.Error(),
		}, nil
	}

	// Wait for postgres
	progress.AddSubStep("Waiting for PostgreSQL to be ready...")
	if waitForPostgres(60) {
		progress.CompleteStep("success", "Database services ready", time.Since(stepStart))
		trackStep("Start databases", "success", "Database services ready", time.Since(stepStart))
	} else {
		progress.CompleteStep("warning", "PostgreSQL slow to start", time.Since(stepStart))
		trackStep("Start databases", "warning", "PostgreSQL slow to start", time.Since(stepStart))
	}

	// Step 4: Start API service
	progress.StartStep("Starting API service")
	stepStart = time.Now()
	if err := runComposeUpServicesNoWaitQuiet(composeFile, []string{"api"}); err != nil {
		progress.CompleteStep("error", "Failed to start API container", time.Since(stepStart))
		trackStep("Start API", "error", "Failed to start API container: "+err.Error(), time.Since(stepStart))
		return &tools.Result{
			Success: false,
			Error:   "Failed to start API container: " + err.Error(),
		}, nil
	}

	// Wait for API to be actually ready (not just running, but responding to health checks)
	progress.AddSubStep("Waiting for API to be healthy...")
	// 180s budget: with dev compose's UVICORN_WORKERS=1 the api boots in
	// ~25s on warm caches, ~60s on a true cold reset (freshly created
	// postgres + chroma + redis volumes). 180s is comfortable margin so a
	// slightly slow disk or busy host doesn't fail the reset. The prior
	// value (90s) was too tight when UVICORN_WORKERS was 4 — each worker
	// re-ran the heavy startup path and contention pushed total boot to
	// ~100s, just over the budget. See docker-compose.dev.yml comment.
	const apiReadyTimeoutSeconds = 180
	if !waitForAPIReady(apiReadyTimeoutSeconds) {
		progress.CompleteStep("error", "API failed to become healthy", time.Since(stepStart))
		trackStep("Start API", "error", "API failed to become healthy within 180 seconds", time.Since(stepStart))
		return &tools.Result{
			Success: false,
			Error:   "API container started but failed to respond to health checks within 180 seconds",
		}, nil
	}
	progress.CompleteStep("success", "API healthy and responding", time.Since(stepStart))
	trackStep("Start API", "success", "API healthy and responding", time.Since(stepStart))

	// Step 5: Run migrations
	// Note: We already verified API is healthy above, so no need for arbitrary sleep
	progress.StartStep("Running database migrations")
	stepStart = time.Now()
	progress.AddSubStep("Ensuring required PostgreSQL extensions (vector, pg_trgm)...")
	if err := ensurePostgresExtensions(); err != nil {
		progress.CompleteStep("error", "Extension bootstrap failed", time.Since(stepStart))
		trackStep("Migrations", "error", "Extension bootstrap failed: "+err.Error(), time.Since(stepStart))
		return &tools.Result{
			Success: false,
			Error:   "Database extension bootstrap failed: " + err.Error(),
		}, nil
	}
	progress.AddSubStep("Running Alembic upgrade head...")
	if err := runMigrationsQuiet(); err != nil {
		progress.CompleteStep("error", "Migration failed", time.Since(stepStart))
		trackStep("Migrations", "error", "Migration failed: "+err.Error(), time.Since(stepStart))
		return &tools.Result{
			Success: false,
			Error:   "Database migrations failed: " + err.Error(),
		}, nil
	}
	progress.CompleteStep("success", "Migrations complete", time.Since(stepStart))
	trackStep("Migrations", "success", "Migrations complete", time.Since(stepStart))

	// Step 6: Start all remaining services (with MCP profile filtering)
	progress.StartStep("Starting all services")
	stepStart = time.Now()

	// Build MCP server summary
	mcpServers := GetMCPServersForProfile(opts)
	skippedMCP := GetSkippedMCPServers(opts)
	progress.AddSubStep(fmt.Sprintf("Starting workers, frontend, Celery beat, %d MCP servers...", len(mcpServers)))
	if len(skippedMCP) > 0 {
		progress.AddSubStep(fmt.Sprintf("Skipping %d MCP servers based on profile", len(skippedMCP)))
	}

	if err := runComposeUpWithMCPProfile(composeFile, opts); err != nil {
		progress.CompleteStep("error", "Failed to start services", time.Since(stepStart))
		trackStep("Start services", "error", err.Error(), time.Since(stepStart))
		return &tools.Result{
			Success: false,
			Error:   "Failed to start services: " + err.Error(),
		}, nil
	}
	progress.CompleteStep("success", fmt.Sprintf("%d services started", len(mcpServers)+9), time.Since(stepStart))
	trackStep("Start services", "success", fmt.Sprintf("%d MCP servers started, %d skipped", len(mcpServers), len(skippedMCP)), time.Since(stepStart))

	// Step 6b: Wait for Celery workers to be ready
	// This ensures background task processing is available before seeding queues tasks
	progress.StartStep("Waiting for task workers")
	stepStart = time.Now()
	progress.AddSubStep("Checking Celery worker availability...")
	workerReady, workerCount := waitForCeleryWorkers(45) // 45 second timeout
	if workerReady {
		progress.CompleteStep("success", fmt.Sprintf("%d worker(s) ready", workerCount), time.Since(stepStart))
		trackStep("Worker readiness", "success", fmt.Sprintf("%d worker(s) ready", workerCount), time.Since(stepStart))
	} else {
		progress.CompleteStep("warning", "Workers slow to start - seeding will proceed", time.Since(stepStart))
		trackStep("Worker readiness", "warning", "Workers slow to start", time.Since(stepStart))
	}

	// Step 6c: Ensure package manifests are signed before seeding
	// This is critical for security - all packages must have valid signatures
	progress.StartStep("Signing package manifests")
	stepStart = time.Now()
	progress.AddSubStep("Checking signing key availability...")

	signingResult := ensurePackagesSigned()
	if signingResult.Success {
		msg := fmt.Sprintf("%d packages signed", signingResult.PackagesSigned)
		if signingResult.KeysGenerated {
			msg = fmt.Sprintf("Keys generated, %d packages signed", signingResult.PackagesSigned)
		} else if signingResult.PackagesSigned == 0 && signingResult.AlreadySigned > 0 {
			msg = fmt.Sprintf("%d packages already signed", signingResult.AlreadySigned)
		}
		// Keypair mismatch is a soft failure: the signing succeeded with the
		// available private, but every signed manifest will fail verification
		// against the committed public — the operator will be stuck in a
		// re-sign-every-reset loop until they regenerate. Downgrade the step
		// to a warning and surface the recovery command in the message.
		if signingResult.KeypairMismatch {
			warn := "keypair mismatch detected — locally-signed manifests won't verify against committed public key. " +
				"Recover with: docker exec laborforge-dev-api-1 python -m modules.scripts.generate_signing_keys --force && " +
				"docker exec laborforge-dev-api-1 python -m modules.scripts.sign_all_packages --force"
			progress.CompleteStep("warning", warn, time.Since(stepStart))
			trackStep("Package signing", "warning", warn, time.Since(stepStart))
		} else {
			progress.CompleteStep("success", msg, time.Since(stepStart))
			trackStep("Package signing", "success", msg, time.Since(stepStart))
		}
	} else {
		progress.CompleteStep("warning", "Package signing issue: "+signingResult.Error, time.Since(stepStart))
		trackStep("Package signing", "warning", signingResult.Error, time.Since(stepStart))
	}

	// Step 6d: Pre-seed analyzer gate
	//
	// Runs the unified import analyzer (structural + composition + security)
	// against imports/packages/** before any seed work. On verdict=reject we
	// halt the reset so the user can fix the bug (stale rebrand, missing
	// manifest, slug mismatch, etc.) rather than discovering it at seed time.
	progress.StartStep("Analyzing packages")
	stepStart = time.Now()
	progress.AddSubStep("Running structural + composition + security checks...")
	analyzeResult, analyzeErr := runPackageAnalyzer("seed", "reject")
	if analyzeErr != nil {
		// Analyzer crash is non-fatal (don't block reset on analyzer bugs) —
		// but it DOES indicate the stack isn't ready for the Python path yet,
		// so warn and continue.
		progress.CompleteStep("warning", "Package analyzer unavailable — continuing", time.Since(stepStart))
		trackStep("Analyze packages", "warning", "Analyzer unavailable: "+analyzeErr.Error(), time.Since(stepStart))
	} else if analyzeResult.Verdict == "reject" {
		progress.CompleteStep("error", "Package analyzer found hard errors", time.Since(stepStart))
		trackStep("Analyze packages", "error", "Analyzer verdict: reject", time.Since(stepStart))
		output.PrintError("Pre-seed package analysis FAILED (verdict=reject)")
		output.PrintWarning("Fix the issues above and re-run reset. To run ad-hoc:")
		fmt.Println("    lf analyze           # see what's wrong")
		fmt.Println("    lf analyze --json    # full report")
		return &tools.Result{
			Success: false,
			Error: fmt.Sprintf(
				"pre-seed package analyzer rejected %d package(s); seeding aborted. "+
					"Run `lf analyze` to see details.",
				analyzeResult.RejectCount,
			),
		}, nil
	} else if analyzeResult.Verdict == "escalate" {
		// Escalate is informational — let the reset continue but surface the
		// finding. Tenants with --strict mode would upgrade this to a halt.
		msg := fmt.Sprintf("Escalate verdict (%d warnings) — review recommended",
			analyzeResult.ErrorCount+analyzeResult.WarningCount)
		progress.CompleteStep("warning", msg, time.Since(stepStart))
		trackStep("Analyze packages", "warning", msg, time.Since(stepStart))
	} else {
		msg := fmt.Sprintf("%d packages clean", analyzeResult.PackagesTotal)
		progress.CompleteStep("success", msg, time.Since(stepStart))
		trackStep("Analyze packages", "success", msg, time.Since(stepStart))
	}

	// Step 7: Seed database
	progress.StartStep("Seeding database")
	stepStart = time.Now()

	// Build descriptive message based on options
	seedDesc := "Running database seeder"
	if opts.LimitDocuments {
		seedDesc += " (limited docs)"
	}
	if opts.SkipBranding {
		seedDesc += " (skip branding)"
	}
	progress.AddSubStep(seedDesc + "...")

	seedOutput, seedErr := runSeedWithOptions(opts)
	if seedErr != nil {
		progress.CompleteStep("warning", "Seed completed with issues", time.Since(stepStart))
		trackStep("Seed database", "warning", "Seed completed with issues", time.Since(stepStart))
		// Show last few lines of output on error
		if !opts.Verbose {
			lines := strings.Split(strings.TrimSpace(seedOutput), "\n")
			startIdx := len(lines) - 10
			if startIdx < 0 {
				startIdx = 0
			}
			output.PrintWarning("Seed output (last 10 lines):")
			for _, line := range lines[startIdx:] {
				if strings.TrimSpace(line) != "" {
					fmt.Printf("    %s\n", line)
				}
			}
		}
	} else {
		progress.CompleteStep("success", "Database seeded", time.Since(stepStart))
		trackStep("Seed database", "success", "Database seeded", time.Since(stepStart))
	}

	// Parse seed metrics from output
	progress.SeedMetrics = output.ParseSeedOutput(seedOutput)

	// Enhance metrics from JSON log files if available
	enhanceMetricsFromJSONLogs(progress.SeedMetrics)
	populateSeedMetricsFromLiveDB(progress.SeedMetrics)

	resetResult.Metrics = progress.SeedMetrics

	// Step 7b: Restore tenant-state snapshot (optional, matched pair to Step 0).
	// Runs AFTER seed so new ecosystem/agent rows exist; restore mode is
	// idempotent so rows the seeder just created are left alone and only
	// gap-entity state (eval baselines, memories, degradation history,
	// timeline events) gets re-pinned.
	if opts.SnapshotFirst && snapshotPath != "" {
		progress.StartStep("Restoring tenant-state from pre-reset snapshot")
		stepStart = time.Now()
		if err := runTenantStateRestore(opts, snapshotPath); err != nil {
			progress.CompleteStep("warning",
				fmt.Sprintf("Restore failed; tenant state not preserved: %v", err),
				time.Since(stepStart))
			trackStep("Restore tenants", "warning", err.Error(), time.Since(stepStart))
		} else {
			progress.CompleteStep("success", fmt.Sprintf("Restored from %s", snapshotPath), time.Since(stepStart))
			trackStep("Restore tenants", "success", snapshotPath, time.Since(stepStart))
		}
	}

	// Step 7c: Post-seed consent convergence.
	// Drives all PENDING + stalled IN_PROGRESS consent records to a
	// terminal state. Auto-trigger via on_agent_created.delay() during
	// seed is unreliable at scale (5-retry budget exhausts before the
	// seeding-gate clears for 60+ agent installs; observed 2026-05-25
	// reset where 28/40 records sat pending with stages_done=0). This
	// reconciliation pass runs synchronously against current DB state
	// rather than depending on Celery worker liveness or queue health.
	// Bounded by time_budget_seconds so it can't hang the reset.
	progress.StartStep("Converging pending consent records")
	stepStart = time.Now()
	convergeResult := runConsentConvergence()
	if convergeResult.Fatal {
		progress.CompleteStep("warning",
			fmt.Sprintf("Convergence service failed: %s", convergeResult.Error),
			time.Since(stepStart))
		trackStep("Consent convergence", "warning", convergeResult.Error, time.Since(stepStart))
	} else if convergeResult.TotalCandidates == 0 {
		progress.CompleteStep("success", "No pending consents", time.Since(stepStart))
		trackStep("Consent convergence", "success", "No pending consents", time.Since(stepStart))
	} else {
		msg := fmt.Sprintf("%d/%d records reached terminal state (%d consented, %d deferred)",
			convergeResult.Processed-convergeResult.Stalled-convergeResult.Failed,
			convergeResult.TotalCandidates,
			convergeResult.Consented,
			convergeResult.Deferred)
		if convergeResult.Stalled > 0 || convergeResult.Failed > 0 {
			msg += fmt.Sprintf(" — %d stalled, %d failed",
				convergeResult.Stalled, convergeResult.Failed)
			progress.CompleteStep("warning", msg, time.Since(stepStart))
			trackStep("Consent convergence", "warning", msg, time.Since(stepStart))
		} else {
			progress.CompleteStep("success", msg, time.Since(stepStart))
			trackStep("Consent convergence", "success", msg, time.Since(stepStart))
		}
	}
	resetResult.ConsentConvergence = &convergeResult

	// Step 8: Health check
	progress.StartStep("Verifying platform health")
	stepStart = time.Now()
	progress.AddSubStep("Checking API health endpoint...")
	if checkAPIHealth() {
		progress.HealthCheckOK = true
		progress.CompleteStep("success", "Platform healthy", time.Since(stepStart))
		trackStep("Health check", "success", "Platform healthy", time.Since(stepStart))
	} else {
		progress.CompleteStep("warning", "Health check failed - API may still be initializing", time.Since(stepStart))
		trackStep("Health check", "warning", "Health check failed - API may still be initializing", time.Since(stepStart))
	}

	// Step 9: Post-seed ecosystem validation
	// Ensures all ecosystems are active and grace period is set
	progress.StartStep("Validating ecosystem state")
	stepStart = time.Now()
	progress.AddSubStep("Ensuring all ecosystems are active...")

	ecoValidation := validateEcosystemState()
	if ecoValidation.Success {
		msg := "Ecosystem validation complete, grace period set"
		if ecoValidation.ActiveEcosystems > 0 {
			msg = fmt.Sprintf("%d ecosystems active, grace period set", ecoValidation.ActiveEcosystems)
			if ecoValidation.EcosystemsActivated > 0 {
				msg = fmt.Sprintf(
					"%d ecosystems active (%d reactivated), grace period set",
					ecoValidation.ActiveEcosystems,
					ecoValidation.EcosystemsActivated,
				)
			}
		}
		progress.CompleteStep("success", msg, time.Since(stepStart))
		trackStep("Ecosystem validation", "success", msg, time.Since(stepStart))
	} else {
		progress.CompleteStep("warning", "Ecosystem validation had issues: "+ecoValidation.Error, time.Since(stepStart))
		trackStep("Ecosystem validation", "warning", ecoValidation.Error, time.Since(stepStart))
	}

	// Bootstrap the Local Coding Agent synchronously as a final reset step.
	// Without this, callers running smoke tests / external-agent integrations
	// immediately after `lf reset` hit "Invalid authentication token" during
	// the ~15 s window before the api's async bootstrap task fires. This step
	// makes the integration ready by the time the reset prompt returns.
	//
	// Idempotent: if a valid token from a previous reset still works, the
	// underlying Python service short-circuits. Otherwise it force-regenerates
	// the access row, agent row, and writes the new token to
	// ``config/local_agent_access.json``.
	progress.StartStep("Bootstrapping Local Coding Agent")
	stepStart = time.Now()
	progress.AddSubStep("Registering platform-maintenance agent + token...")
	// Retry across the API-startup window. The health check above is
	// non-blocking (it only warns), so immediately after seed the api
	// container can still be importing the app / finishing migrations, and a
	// single bootstrap attempt then fails — leaving callers to the silent,
	// best-effort async startup hook and the manual re-bootstrap documented
	// in CLAUDE.md. bootstrap_local_coding_agent(force=True) is idempotent, so
	// retrying is safe and converges; this makes the external-agent
	// integration reliably ready by the time the reset prompt returns.
	var bootstrapMsg string
	var bootstrapErr error
	const bootstrapAttempts = 5
	for attempt := 1; attempt <= bootstrapAttempts; attempt++ {
		bootstrapMsg, bootstrapErr = bootstrapLocalCodingAgent()
		if bootstrapErr == nil {
			break
		}
		if attempt < bootstrapAttempts {
			progress.AddSubStep(fmt.Sprintf(
				"API not ready, retrying bootstrap (%d/%d)...",
				attempt, bootstrapAttempts,
			))
			time.Sleep(6 * time.Second)
		}
	}
	if bootstrapErr != nil {
		// Still non-fatal after retries: a reset that otherwise completed
		// shouldn't hard-fail on this, and the async startup hook remains the
		// last-resort fallback.
		progress.CompleteStep("warning", "Local Coding Agent bootstrap had issues after retries: "+bootstrapErr.Error(), time.Since(stepStart))
		trackStep("Local Coding Agent", "warning", bootstrapErr.Error(), time.Since(stepStart))
	} else {
		progress.CompleteStep("success", bootstrapMsg, time.Since(stepStart))
		trackStep("Local Coding Agent", "success", bootstrapMsg, time.Since(stepStart))
	}

	// Federated dev profile: register production as a discovery peer so dev can
	// see + invoke prod's public agents over federation without seeding them
	// locally. Only the dev-federated strategy declares federation.seed_peers;
	// fail-open so a brief prod outage never fails the reset (dev stays usable,
	// just un-linked until re-run).
	if opts.SeedingStrategy == "dev-federated" {
		progress.StartStep("Federating with production")
		stepStart = time.Now()
		progress.AddSubStep("Registering production as a discovery peer...")
		fedMsg, fedErr := bootstrapFederationPeers()
		if fedErr != nil {
			progress.CompleteStep("warning", "Federation peering had issues (dev still usable un-linked): "+fedErr.Error(), time.Since(stepStart))
			trackStep("Federation Peering", "warning", fedErr.Error(), time.Since(stepStart))
		} else {
			progress.CompleteStep("success", fedMsg, time.Since(stepStart))
			trackStep("Federation Peering", "success", fedMsg, time.Since(stepStart))
		}
	}

	// Step 10: OpenClaw seeding (optional)
	if opts.SeedOpenClaw {
		progress.StartStep("Seeding OpenClaw agents")
		stepStart = time.Now()
		progress.AddSubStep("Checking OpenClaw installation...")

		if openclawInstalled() {
			progress.AddSubStep("Starting OpenClaw container...")
			if openclawStart() {
				progress.AddSubStep("Seeding external agents...")
				if openclawSeedAgents() {
					progress.CompleteStep("success", "OpenClaw agents seeded", time.Since(stepStart))
					trackStep("OpenClaw", "success", "OpenClaw agents seeded", time.Since(stepStart))
				} else {
					progress.CompleteStep("warning", "OpenClaw started but agent seeding had issues", time.Since(stepStart))
					trackStep("OpenClaw", "warning", "Agent seeding had issues", time.Since(stepStart))
				}
			} else {
				progress.CompleteStep("warning", "OpenClaw container failed to start", time.Since(stepStart))
				trackStep("OpenClaw", "warning", "Container failed to start", time.Since(stepStart))
			}
		} else {
			progress.CompleteStep("skipped", "OpenClaw not installed", time.Since(stepStart))
			trackStep("OpenClaw", "skipped", "Not installed", time.Since(stepStart))
		}
	}

	// Step 11: Post-seed tests (optional)
	var testResults map[string]any
	if opts.RunPostSeedTests {
		progress.StartStep("Running post-seed tests")
		stepStart = time.Now()
		progress.AddSubStep("Executing test suites...")

		testResults, testErr := runPostSeedTests(opts)
		resetResult.TestsRun = testResults["suites_run"].(int)
		resetResult.TestsPassed = testResults["suites_passed"].(int)
		resetResult.TestsFailed = testResults["suites_failed"].(int)

		if testErr != nil {
			if opts.PostTestsBlocking {
				progress.CompleteStep("error", "Tests failed", time.Since(stepStart))
				trackStep("Post-seed tests", "error", "Tests failed", time.Since(stepStart))
				return &tools.Result{
					Success: false,
					Error:   "Post-seed tests failed: " + testErr.Error(),
					Data:    map[string]any{"test_results": testResults},
				}, nil
			}
			progress.CompleteStep("warning", "Some tests failed", time.Since(stepStart))
			trackStep("Post-seed tests", "warning", "Some tests failed", time.Since(stepStart))
		} else {
			progress.CompleteStep("success", "Tests passed", time.Since(stepStart))
			trackStep("Post-seed tests", "success", "Tests passed", time.Since(stepStart))
		}
	}

	// Step 12: Platform simulations (optional)
	var simResults map[string]any
	if opts.RunPostSeedSimulations {
		progress.StartStep("Running platform simulations")
		stepStart = time.Now()
		progress.AddSubStep("Executing resilience simulations across all categories...")

		simResults, simErr := runPostSeedSimulations(opts)
		resetResult.SimulationsRun = true
		resetResult.SimulationStatus = simResults["status"].(string)
		resetResult.SimulationPassRate = simResults["pass_rate"].(float64)

		// Parse category results if available
		if categories, ok := simResults["categories"].(map[string]any); ok {
			resetResult.SimulationCategories = make(map[string]SimulationCategoryResult)
			for cat, data := range categories {
				if catData, ok := data.(map[string]any); ok {
					resetResult.SimulationCategories[cat] = SimulationCategoryResult{
						Status:    catData["status"].(string),
						PassRate:  catData["pass_rate"].(float64),
						Scenarios: int(catData["scenarios"].(float64)),
						Passed:    int(catData["passed"].(float64)),
						Failed:    int(catData["failed"].(float64)),
					}
				}
			}
		}

		if simErr != nil {
			if opts.SimulationsBlocking && resetResult.SimulationStatus == "critical" {
				progress.CompleteStep("error", "Critical simulation failures", time.Since(stepStart))
				trackStep("Platform simulations", "error", "Critical failures detected", time.Since(stepStart))
				return &tools.Result{
					Success: false,
					Error:   "Platform simulations detected critical failures: " + simErr.Error(),
					Data:    map[string]any{"simulation_results": simResults},
				}, nil
			}
			progress.CompleteStep("warning", fmt.Sprintf("Simulations: %s (%.0f%% pass rate)",
				resetResult.SimulationStatus, resetResult.SimulationPassRate), time.Since(stepStart))
			trackStep("Platform simulations", "warning",
				fmt.Sprintf("%s - %.0f%% pass rate", resetResult.SimulationStatus, resetResult.SimulationPassRate),
				time.Since(stepStart))
		} else {
			progress.CompleteStep("success", fmt.Sprintf("All simulations passed (%.0f%%)",
				resetResult.SimulationPassRate), time.Since(stepStart))
			trackStep("Platform simulations", "success",
				fmt.Sprintf("Healthy - %.0f%% pass rate", resetResult.SimulationPassRate), time.Since(stepStart))
		}
	}

	// Print beautiful summary
	progress.PrintSummary()

	// Finalize reset result
	resetResult.EndTime = time.Now()
	resetResult.TotalDuration = resetResult.EndTime.Sub(resetResult.StartTime)
	resetResult.Success = progress.TotalErrors == 0
	resetResult.TotalWarnings = progress.TotalWarnings
	resetResult.TotalErrors = progress.TotalErrors
	resetResult.HealthCheckOK = progress.HealthCheckOK

	// Build result data
	mcpSummary := GetMCPProfileSummary(opts)
	resultData := map[string]any{
		"profile":                       string(opts.Profile),
		"preserved_documents":           opts.PreserveDocuments,
		"limited_documents":             opts.LimitDocuments,
		"skipped_branding":              opts.SkipBranding,
		"skipped_onboarding":            opts.SkipAgentOnboarding,
		"health_check":                  progress.HealthCheckOK,
		"total_warnings":                progress.TotalWarnings,
		"total_errors":                  progress.TotalErrors,
		"mcp_servers_started":           len(mcpSummary["included"]),
		"mcp_servers_skipped":           len(mcpSummary["skipped"]),
		"agent_exercise_audit_enabled":  opts.RunAgentExerciseAudit,
		"agent_exercise_audit_blocking": opts.AgentExerciseBlocking,
	}

	// Add seed metrics to result
	if progress.SeedMetrics != nil {
		m := progress.SeedMetrics
		resultData["metrics"] = map[string]any{
			"ecosystems":      m.Ecosystems,
			"users":           m.Users,
			"agents":          m.Agents,
			"content":         m.Content,
			"conversations":   m.Conversations,
			"messages":        m.Messages,
			"memories":        m.Memories,
			"tasks":           m.Tasks,
			"provider_models": m.ProviderModels,
			"mcp_servers":     m.MCPServers,
			"mcp_tools":       m.MCPTools,
			"workflows":       m.Workflows,
			"jobs":            m.Jobs,
			"job_installs":    m.JobInstalls,
			"social_rooms":    m.SocialRooms,
			"documents":       m.Documents,
			"rag_tasks":       m.RAGTasks,
		}

		// Add LLM recovery info if applicable
		if m.RecoveryNeeded || !m.LLMAvailable {
			resultData["llm_status"] = map[string]any{
				"available":       m.LLMAvailable,
				"reason":          m.LLMReason,
				"provider":        m.LLMProvider,
				"skipped_steps":   m.SkippedSteps,
				"recovery_needed": m.RecoveryNeeded,
			}
		}
	}

	if testResults != nil {
		resultData["test_results"] = testResults
	}

	if simResults != nil {
		resultData["simulation_results"] = simResults
	}

	// Add review context if review was requested
	// The agent will initiate the conversation based on this context
	// (no hardcoded prompt needed - agent generates first message dynamically)
	if opts.ReviewWithAgent {
		resultData["review_requested"] = true
		resultData["review_context"] = resetResult.FormatAsContext()
	}

	// Write reset artifacts for tracking and review.
	// Pass the captured seed output + the full ResetResult so the artifact
	// writer can persist every step, warning, and metric — not just the
	// 8-field summary the old call shape carried.
	if err := writeResetArtifacts(runID, resultData, progress.TotalErrors == 0, testResults, seedOutput, resetResult); err != nil {
		output.PrintWarning(fmt.Sprintf("Failed to write reset artifacts: %v", err))
	}

	// Mark reset as successful so cleanup doesn't run
	resetSucceeded = progress.TotalErrors == 0

	return &tools.Result{
		Success: progress.TotalErrors == 0,
		Message: "Reset complete",
		Data:    resultData,
	}, nil
}

// buildOptionsFromArgs creates ResetOptions from tool arguments
// toStringSlice coerces an args value into []string. Go callers pass []string;
// JSON / LLM tool callers pass []any; a bare comma-separated string is also
// accepted. Non-strings and empty entries are dropped.
func toStringSlice(v any) []string {
	switch vv := v.(type) {
	case []string:
		return normalizeSlugList(vv)
	case []any:
		out := make([]string, 0, len(vv))
		for _, item := range vv {
			if s, ok := item.(string); ok {
				if s = strings.TrimSpace(s); s != "" {
					out = append(out, s)
				}
			}
		}
		return out
	case string:
		return normalizeSlugList(strings.Split(vv, ","))
	default:
		return nil
	}
}

func buildOptionsFromArgs(args map[string]any) *ResetOptions {
	// Start with profile-based defaults
	profileStr, _ := args["profile"].(string)
	profile, _ := ParseProfile(profileStr)
	opts := GetProfileOptions(profile)

	// Apply every boolean toggle the caller passed, generically. ToToggleList is
	// the single source of truth for the toggle set, so a toggle added there is
	// honored end-to-end without editing this reader OR the menu/launcher writer
	// (executeResetWithOptions mirrors this loop). Previously each toggle needed
	// a hand-written line in BOTH places, and the menu dict silently dropped
	// ~half of them (skip_avatars, skip_scheduled_tasks, skip_documents, …) so
	// launcher selections never reached the seed. ApplyToggle marks the profile
	// custom, so restore the resolved profile for a faithful round-trip.
	resolvedProfile := opts.Profile
	for _, t := range opts.ToToggleList() {
		if v, ok := args[t.Key].(bool); ok {
			opts.ApplyToggle(t.Key, v)
		}
	}
	opts.Profile = resolvedProfile

	// Non-toggle args (strings/slices not represented in ToToggleList).
	if v, ok := args["review"].(bool); ok {
		opts.ReviewWithAgent = v
	}
	if v, ok := args["snapshot_first"].(bool); ok {
		opts.SnapshotFirst = v
	}
	if s, ok := args["seeding_strategy"].(string); ok && s != "" {
		opts.SeedingStrategy = s
	}
	if v, ok := args["ecosystems"]; ok {
		opts.EcosystemSlugs = toStringSlice(v)
	}
	if v, ok := args["compose_profiles"]; ok {
		opts.ComposeProfiles = toStringSlice(v)
	}

	// Local Ollama model selection (empty = overlay defaults). Lets
	// `lf reset --profile local_ollama text_model=llama3.1:8b` point agents at a
	// specific pulled tag without hardcoding a model anywhere.
	if s, ok := args["text_model"].(string); ok && s != "" {
		opts.LocalTextModel = s
	}
	if s, ok := args["vision_model"].(string); ok && s != "" {
		opts.LocalVisionModel = s
	}
	if s, ok := args["embed_model"].(string); ok && s != "" {
		opts.LocalEmbedModel = s
	}
	// Local image engine model tag (only meaningful with use_local_image_engine).
	// Empty = the overlay default (sdxl).
	if s, ok := args["image_model"].(string); ok && s != "" {
		opts.LocalImageModel = s
	}

	// Local-models mode: skip the post-seed agent-tool-exercise audit. The
	// audit dispatches one Celery task per seeded agent and waits for them
	// all to complete. With local Ollama:
	//   - each agent turn is 30-60s vs ~5s on cloud (multiplied across
	//     ~60 agents = ~30-60min audit step on its own)
	//   - the platform's circuit-recovery beat task probes OpenRouter every
	//     2 min, gets a 402 because credits are typically exhausted in
	//     local-mode setups, and marks the provider degraded
	//   - the degradation guard then defers ALL background tasks 300s,
	//     including the agent-exercise tasks themselves — they never run,
	//     and the audit polls forever waiting
	// Skipping the audit removes the dependency. The seed itself is still
	// validated, just not by exercising every agent.
	// Raw ResetOptions overlay. Anything under "options" is JSON-unmarshaled directly onto the
	// resolved struct, so ANY ResetOptions field is settable from a custom invocation WITHOUT
	// adding it to ToToggleList/ApplyToggle — the durable answer to "configurable to a granular
	// level through a custom invocation." Keys are ResetOptions field names, matched
	// case-insensitively (e.g. "SkipVision", "IncludePerfTests", "AgentTags", "SimulationCategories").
	// Applied after profile + toggles so explicit options win; profile identity stays owned by the
	// dedicated `profile` arg (restored below so a stray Profile/Archetype key can't desync it).
	if raw, ok := args["options"]; ok {
		if b, err := json.Marshal(raw); err == nil {
			_ = json.Unmarshal(b, opts)
		}
		opts.Profile = resolvedProfile
	}

	if opts.UseLocalModels {
		opts.RunAgentExerciseAudit = false
		opts.AgentExerciseBlocking = false
	}

	return opts
}

// runSeedWithOptions runs the seed script with environment variables based on options
func runSeedWithOptions(opts *ResetOptions) (string, error) {
	// Build docker exec command with environment variables
	dockerArgs := []string{"exec"}

	// Add environment variables from options
	dockerArgs = append(dockerArgs, "-e", "PYTHONUNBUFFERED=1")
	for key, value := range opts.GetEnvVars() {
		dockerArgs = append(dockerArgs, "-e", fmt.Sprintf("%s=%s", key, value))
	}

	dockerArgs = append(dockerArgs, "laborforge-dev-api-1",
		"python", "-u", "scripts/seed/run_seed.py")

	cmd := executil.Command("docker", dockerArgs...)

	// On Windows, `docker.exe` does not always propagate stdout/stderr EOF to
	// its parent when the inner process (the Python seeder) exits cleanly.
	// Without this, cmd.Wait() and our scanner goroutines block forever even
	// though the seeder finished. WaitDelay forces Go to close the inherited
	// I/O handles 10 seconds after the process exits, regardless of whether
	// docker.exe got around to it. Available since Go 1.20.
	cmd.WaitDelay = 10 * time.Second

	var stdout, stderr bytes.Buffer

	if opts.Verbose {
		// In verbose mode, tee output to both buffer and console
		cmd.Stdout = io.MultiWriter(&stdout, os.Stdout)
		cmd.Stderr = io.MultiWriter(&stderr, os.Stderr)
	} else {
		// In scrolling log window mode, show live output in a fixed-height container
		logConfig := output.LogWindowConfig{
			MaxLines:      10,
			Title:         "Seeding",
			ShowTimestamp: true,
		}
		logWindow := output.NewLogWindow(logConfig)
		logWindow.Start()

		// Create pipes for stdout and stderr
		stdoutPipe, err := cmd.StdoutPipe()
		if err != nil {
			logWindow.Stop()
			return "", fmt.Errorf("failed to create stdout pipe: %w", err)
		}
		stderrPipe, err := cmd.StderrPipe()
		if err != nil {
			logWindow.Stop()
			return "", fmt.Errorf("failed to create stderr pipe: %w", err)
		}

		// Start the command
		if err := cmd.Start(); err != nil {
			logWindow.Stop()
			return "", fmt.Errorf("failed to start seed command: %w", err)
		}

		// Stream both stdout and stderr to the log window. The pump helper
		// ensures we always drain the pipe to EOF — if the scanner aborts
		// early (e.g., bufio.ErrTooLong on a giant log line), the seeder
		// would otherwise block on a full pipe and we'd hang in cmd.Wait().
		var wg sync.WaitGroup
		wg.Add(2)
		go pumpSeedPipe(&wg, stdoutPipe, &stdout, logWindow, "stdout")
		go pumpSeedPipe(&wg, stderrPipe, &stderr, logWindow, "stderr")

		// Wait for command to complete first. Per Go docs, Wait closes the
		// pipes after the process exits, which causes the scanner goroutines
		// to see EOF and return. Doing wg.Wait() first is also valid, but
		// this ordering pairs naturally with WaitDelay above: if the process
		// exits cleanly, pipes close immediately; if it doesn't, WaitDelay
		// closes them after the timeout.
		runErr := cmd.Wait()
		wg.Wait()

		// Stop the log window
		logWindow.Stop()

		// Combine stdout and stderr for parsing
		combined := stdout.String() + "\n" + stderr.String()
		return combined, runErr
	}

	err := cmd.Run()

	// Combine stdout and stderr for parsing
	combined := stdout.String() + "\n" + stderr.String()
	return combined, err
}

// pumpSeedPipe streams a subprocess pipe into the seed log window and a
// capture buffer. On scanner error (typically bufio.ErrTooLong from an
// oversize log line), it drains the rest of the pipe so the writer never
// blocks — that condition was the source of the post-seed CLI hang where
// `docker exec` on Windows held the pipe open after the Python process
// exited and our goroutines were already done.
func pumpSeedPipe(wg *sync.WaitGroup, pipe io.ReadCloser, capture *bytes.Buffer, logWindow *output.LogWindow, label string) {
	defer wg.Done()
	scanner := bufio.NewScanner(pipe)
	// 1MB initial / 16MB max — enough headroom for any agent yaml content
	// the validator may emit in one logical chunk without tripping the
	// Scanner's default 64KB ceiling.
	scanner.Buffer(make([]byte, 1*1024*1024), 16*1024*1024)
	for scanner.Scan() {
		line := scanner.Text()
		capture.WriteString(line + "\n")
		logWindow.AddLine(line)
	}
	if err := scanner.Err(); err != nil {
		// Surface the scanner failure into the capture buffer so it shows up
		// in the post-seed summary, then drain the pipe to keep the writer
		// from blocking. Without this drain we deadlock cmd.Wait().
		msg := fmt.Sprintf("[seed %s scanner aborted: %v — draining pipe]", label, err)
		capture.WriteString(msg + "\n")
		logWindow.AddLine(msg)
		_, _ = io.Copy(io.Discard, pipe)
	}
}

// runPostSeedTests executes test suites after seeding
func runPostSeedTests(opts *ResetOptions) (map[string]any, error) {
	results := map[string]any{
		"suites_run":    0,
		"suites_passed": 0,
		"suites_failed": 0,
	}

	// Timeout per test suite (10 minutes)
	suiteTimeout := 10 * time.Minute

	// Run unit tests
	output.PrintInfo("Running unit tests...")
	unitPassed, unitErr := runTestSuiteWithProgress("tests/unit/", suiteTimeout)
	results["suites_run"] = results["suites_run"].(int) + 1
	if unitErr == nil && unitPassed {
		results["suites_passed"] = results["suites_passed"].(int) + 1
		output.PrintSuccess("Unit tests passed")
	} else {
		results["suites_failed"] = results["suites_failed"].(int) + 1
		if unitErr != nil {
			output.PrintError(fmt.Sprintf("Unit tests failed: %v", unitErr))
		} else {
			output.PrintWarning("Unit tests had failures")
		}
	}

	// Run integration tests
	output.PrintInfo("Running integration tests...")
	integrationPassed, integrationErr := runTestSuiteWithProgress("tests/integration/", suiteTimeout)
	results["suites_run"] = results["suites_run"].(int) + 1
	if integrationErr == nil && integrationPassed {
		results["suites_passed"] = results["suites_passed"].(int) + 1
		output.PrintSuccess("Integration tests passed")
	} else {
		results["suites_failed"] = results["suites_failed"].(int) + 1
		if integrationErr != nil {
			output.PrintError(fmt.Sprintf("Integration tests failed: %v", integrationErr))
		} else {
			output.PrintWarning("Integration tests had failures")
		}
	}

	// Return error if any tests failed
	if results["suites_failed"].(int) > 0 {
		return results, fmt.Errorf("%d test suite(s) failed", results["suites_failed"].(int))
	}

	return results, nil
}

// runTestSuiteWithProgress runs a test suite with real-time progress output and timeout
func runTestSuiteWithProgress(testPath string, timeout time.Duration) (bool, error) {
	ctx, cancel := context.WithTimeout(context.Background(), timeout)
	defer cancel()

	cmd := executil.CommandContext(ctx, "docker", "exec", "laborforge-dev-api-1",
		"pytest", testPath, "-v", "--tb=short", "--timeout=120")

	// Create pipes for stdout and stderr
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return false, fmt.Errorf("failed to create stdout pipe: %w", err)
	}
	stderr, err := cmd.StderrPipe()
	if err != nil {
		return false, fmt.Errorf("failed to create stderr pipe: %w", err)
	}

	// Start the command
	if err := cmd.Start(); err != nil {
		return false, fmt.Errorf("failed to start pytest: %w", err)
	}

	// Track test progress
	var testsPassed, testsFailed, testsSkipped int
	var lastOutput time.Time = time.Now()
	var mu sync.Mutex

	// Progress indicator goroutine
	progressDone := make(chan struct{})
	go func() {
		ticker := time.NewTicker(15 * time.Second)
		defer ticker.Stop()
		for {
			select {
			case <-progressDone:
				return
			case <-ticker.C:
				mu.Lock()
				elapsed := time.Since(lastOutput)
				mu.Unlock()
				if elapsed > 10*time.Second {
					fmt.Printf("    ⏳ Tests still running... (passed: %d, failed: %d, skipped: %d)\n",
						testsPassed, testsFailed, testsSkipped)
				}
			}
		}
	}()

	// Process output line by line
	processOutput := func(reader io.Reader, prefix string) {
		scanner := bufio.NewScanner(reader)
		for scanner.Scan() {
			line := scanner.Text()
			mu.Lock()
			lastOutput = time.Now()
			mu.Unlock()

			// Parse test results from pytest output
			if strings.Contains(line, " PASSED") {
				testsPassed++
				// Show every 10th passed test to indicate progress
				if testsPassed%10 == 0 {
					fmt.Printf("    ✓ %d tests passed...\n", testsPassed)
				}
			} else if strings.Contains(line, " FAILED") {
				testsFailed++
				// Always show failed tests
				fmt.Printf("    ✗ FAILED: %s\n", extractTestName(line))
			} else if strings.Contains(line, " SKIPPED") {
				testsSkipped++
			} else if strings.Contains(line, " ERROR") {
				testsFailed++
				fmt.Printf("    ✗ ERROR: %s\n", extractTestName(line))
			} else if strings.HasPrefix(line, "FAILED") || strings.HasPrefix(line, "ERROR") {
				// Summary lines
				fmt.Printf("    %s\n", line)
			} else if strings.Contains(line, "passed") && strings.Contains(line, "failed") {
				// Final summary line
				fmt.Printf("    📊 %s\n", line)
			} else if strings.Contains(line, "passed") && (strings.Contains(line, "warning") || strings.Contains(line, "skipped") || strings.Contains(line, " in ")) {
				// Final summary line variant
				fmt.Printf("    📊 %s\n", line)
			}
		}
	}

	// Process stdout and stderr concurrently
	var wg sync.WaitGroup
	wg.Add(2)
	go func() {
		defer wg.Done()
		processOutput(stdout, "")
	}()
	go func() {
		defer wg.Done()
		processOutput(stderr, "stderr: ")
	}()

	// Wait for output processing to complete
	wg.Wait()
	close(progressDone)

	// Wait for command to complete
	err = cmd.Wait()

	// Check for context timeout
	if ctx.Err() == context.DeadlineExceeded {
		return false, fmt.Errorf("test suite timed out after %v", timeout)
	}

	// Print final summary
	fmt.Printf("    Results: %d passed, %d failed, %d skipped\n", testsPassed, testsFailed, testsSkipped)

	if err != nil {
		// Exit code 1 means test failures, not a crash
		if exitErr, ok := err.(*exec.ExitError); ok {
			if exitErr.ExitCode() == 1 {
				return false, nil // Tests failed but pytest ran successfully
			}
		}
		return false, err
	}

	return testsFailed == 0, nil
}

// extractTestName extracts the test name from a pytest output line
func extractTestName(line string) string {
	// Format: "tests/unit/foo/test_bar.py::TestClass::test_method PASSED"
	parts := strings.Split(line, " ")
	if len(parts) > 0 {
		testPart := parts[0]
		// Get just the test name part after the last ::
		if idx := strings.LastIndex(testPart, "::"); idx >= 0 {
			return testPart[idx+2:]
		}
		return testPart
	}
	return line
}

// runPostSeedSimulations executes platform resilience simulations after seeding
func runPostSeedSimulations(opts *ResetOptions) (map[string]any, error) {
	results := map[string]any{
		"status":     "unknown",
		"pass_rate":  0.0,
		"categories": make(map[string]any),
	}

	output.PrintInfo("Running platform simulations...")

	// Timeout for simulations (15 minutes)
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Minute)
	defer cancel()

	// Build command args
	cmdArgs := []string{"exec", "laborforge-dev-api-1",
		"python", "-m", "modules.simulation", "run", "--all", "--json"}

	cmd := executil.CommandContext(ctx, "docker", cmdArgs...)

	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr

	// Progress indicator
	progressDone := make(chan struct{})
	go func() {
		ticker := time.NewTicker(30 * time.Second)
		defer ticker.Stop()
		elapsed := 0
		for {
			select {
			case <-progressDone:
				return
			case <-ticker.C:
				elapsed += 30
				fmt.Printf("    ⏳ Simulations running... (%ds elapsed)\n", elapsed)
			}
		}
	}()

	runErr := cmd.Run()
	close(progressDone)

	// Check for timeout
	if ctx.Err() == context.DeadlineExceeded {
		return results, fmt.Errorf("simulations timed out after 15 minutes")
	}

	// Parse JSON output. `python -m modules.simulation run --all --json` prints
	// human-readable progress text to stdout BEFORE the final JSON document, so
	// we scan for the first '{' (which begins the JSON object) and parse from
	// there. Without this slicing, json.Unmarshal sees "Simulation Run..." and
	// silently fails — the reset then reports "Could not parse simulation output".
	outputStr := stdout.String()
	if idx := strings.Index(outputStr, "\n{"); idx >= 0 {
		outputStr = outputStr[idx+1:]
	} else if idx := strings.Index(outputStr, "{"); idx >= 0 {
		outputStr = outputStr[idx:]
	}
	if outputStr != "" {
		// Try to parse the JSON output
		var simOutput struct {
			Health struct {
				Status   string  `json:"status"`
				PassRate float64 `json:"overall_pass_rate"`
				Message  string  `json:"message"`
			} `json:"health"`
			Results map[string][]struct {
				Scenario    string  `json:"scenario"`
				Status      string  `json:"status"`
				PassedCount int     `json:"passed_count"`
				FailedCount int     `json:"failed_count"`
				Total       int     `json:"total"`
				PassRate    float64 `json:"pass_rate"`
			} `json:"results"`
		}

		if err := json.Unmarshal([]byte(outputStr), &simOutput); err == nil {
			results["status"] = simOutput.Health.Status
			results["pass_rate"] = simOutput.Health.PassRate
			results["message"] = simOutput.Health.Message

			// Build category results
			categories := make(map[string]any)
			for cat, scenarios := range simOutput.Results {
				totalScenarios := len(scenarios)
				passedScenarios := 0
				totalPassed := 0
				totalTests := 0

				for _, s := range scenarios {
					if s.Status == "passed" {
						passedScenarios++
					}
					totalPassed += s.PassedCount
					totalTests += s.Total
				}

				catPassRate := 0.0
				if totalTests > 0 {
					catPassRate = float64(totalPassed) / float64(totalTests) * 100
				}

				status := "passed"
				if passedScenarios < totalScenarios {
					if passedScenarios == 0 {
						status = "failed"
					} else {
						status = "partial"
					}
				}

				categories[cat] = map[string]any{
					"status":    status,
					"pass_rate": catPassRate,
					"scenarios": float64(totalScenarios),
					"passed":    float64(passedScenarios),
					"failed":    float64(totalScenarios - passedScenarios),
				}
			}
			results["categories"] = categories

			// Print category summary
			output.PrintInfo(fmt.Sprintf("Simulation status: %s (%.0f%% overall pass rate)",
				simOutput.Health.Status, simOutput.Health.PassRate))

			for cat, scenarios := range simOutput.Results {
				passed := 0
				for _, s := range scenarios {
					if s.Status == "passed" {
						passed++
					}
				}
				if passed == len(scenarios) {
					output.PrintSuccess(fmt.Sprintf("  %s: %d/%d scenarios passed", cat, passed, len(scenarios)))
				} else {
					output.PrintWarning(fmt.Sprintf("  %s: %d/%d scenarios passed", cat, passed, len(scenarios)))
				}
			}
		} else {
			// JSON parsing failed, use basic status
			if runErr == nil {
				results["status"] = "healthy"
				results["pass_rate"] = 100.0
				output.PrintSuccess("Simulations completed")
			} else {
				results["status"] = "unknown"
				output.PrintWarning("Could not parse simulation output")
			}
		}
	}

	// Determine if there was an error
	if runErr != nil {
		status := results["status"].(string)
		if status == "critical" || status == "unknown" {
			return results, fmt.Errorf("simulations failed with status: %s", status)
		}
		// degraded is not a failure, just a warning
		if status == "degraded" {
			return results, fmt.Errorf("simulations completed with degraded status")
		}
	}

	// Check if status indicates issues
	status := results["status"].(string)
	if status == "critical" {
		return results, fmt.Errorf("critical simulation failures detected")
	}
	if status == "degraded" {
		return results, fmt.Errorf("some simulations failed")
	}

	return results, nil
}

// Helper functions

func removeVolumes() int {
	cmd := executil.Command("docker", "volume", "ls", "-q", "--filter", "name=laborforge")
	volumeOutput, _ := cmd.Output()
	volumes := strings.Split(strings.TrimSpace(string(volumeOutput)), "\n")
	removed := 0
	for _, vol := range volumes {
		if vol != "" {
			if executil.Command("docker", "volume", "rm", vol).Run() == nil {
				removed++
			}
		}
	}
	return removed
}

func runComposeCommandQuiet(composeFile string, action string, removeVolumes bool) error {
	cmdArgs := []string{}
	useV2 := dockerComposeV2Exists()
	if useV2 {
		cmdArgs = append(cmdArgs, "compose")
	}
	if composeFile != "" {
		cmdArgs = append(cmdArgs, "-f", composeFile)
	}
	cmdArgs = append(cmdArgs, action)
	if removeVolumes && action == "down" {
		cmdArgs = append(cmdArgs, "-v")
	}

	var cmd *exec.Cmd
	if useV2 {
		cmd = executil.Command("docker", cmdArgs...)
	} else {
		cmd = executil.Command("docker-compose", cmdArgs...)
	}
	return cmd.Run()
}

// runComposeCmdWithOutput runs docker compose (or docker-compose) and attaches
// combined stdout/stderr to the returned error. Plain cmd.Run() hides the real
// reason for exit status 1 (port conflicts, invalid service names, etc.).
func runComposeCmdWithOutput(cmd *exec.Cmd) error {
	out, err := cmd.CombinedOutput()
	if err == nil {
		return nil
	}
	msg := strings.TrimSpace(string(out))
	if msg != "" {
		return fmt.Errorf("%w\n%s", err, msg)
	}
	return err
}

func runComposeUpQuiet(composeFile string) error {
	return runComposeUpWithMCPProfile(composeFile, nil)
}

// runComposeUpWithMCPProfile starts services with selective MCP server startup based on options.
// If opts is nil, starts all services (full profile).
// IMPORTANT: This function waits for the API to be healthy before starting MCP servers
// to avoid race conditions where MCP servers fail because the API isn't ready.
func runComposeUpWithMCPProfile(composeFile string, opts *ResetOptions) error {
	useV2 := dockerComposeV2Exists()

	// Resolve manifest-declared shared secrets BEFORE the first `docker compose
	// up` so the same value lands in both the external MCP container (via
	// compose's env_file/.secrets.env) and later inside the api container (the
	// seeder reads the same env var via compose interpolation). If we minted
	// after compose-up the external container would start with a different
	// (stale or default) value and every signed call would fail with a JWT
	// signature error.
	manifestSecrets, secretsErr := ResolveManifestSecrets()
	if secretsErr != nil {
		// Non-fatal: print warning and continue with whatever env happens to
		// be set. Most resets don't depend on this path; only external-shared-
		// secret servers (e.g. liminal-game) do.
		fmt.Fprintf(os.Stderr, "[reset] WARN: failed to resolve manifest secrets: %v\n", secretsErr)
	}

	// Get list of MCP servers to start based on profile, plus always-on
	// infrastructure gateways (mcp-runtime) that have no manifest and so are
	// invisible to the profile registry. These start in this post-api-healthy
	// batch because mcp-runtime depends_on api:service_healthy.
	mcpServers := MCPServersToStart(opts)

	// Get list of skipped MCP servers for logging
	var skippedMCP []string
	if opts != nil {
		skippedMCP = GetSkippedMCPServers(opts)
	}

	// composeEnv is the env slice every `docker compose` subprocess in this
	// function inherits. It is layered in order so later additions win:
	//   1. inherited process env (PATH, HOME, COMPOSE_*, etc.)
	//   2. resolved manifest secrets (LIMINAL_AUTH_SECRET et al.) so compose
	//      interpolation puts the same value into every dependent container
	//   3. profile-driven overrides (LABORFORGE_ENV, …) so the Python seeder
	//      picks the matching env profile (admin_only / minimal / local / …)
	composeEnv := ApplyManifestSecretsToEnv(os.Environ(), manifestSecrets)
	composeEnv = withProfileEnv(opts, composeEnv)

	// Optional-service selection (launcher "Services" screen): when the operator
	// has explicitly configured a service set, activate those compose profiles
	// for every `docker compose` invocation in this function. An empty selection
	// keeps the legacy bring-up (voice/livekit always on, no extra profiles).
	if composeProfilesConfigured(opts) {
		composeEnv = append(composeEnv, "COMPOSE_PROFILES="+strings.Join(opts.ComposeProfiles, ","))
	}

	// First, start all non-MCP services.
	//
	// postgres/redis/chroma: explicit so this step still works if earlier
	// steps were skipped or containers were removed; idempotent with step 3.
	//
	// phoenix: OTLP receiver for OpenTelemetry spans from the API (see
	// docker-compose.dev.yml for the service definition and
	// docs/architecture/OBSERVABILITY.md for usage). It's an external
	// arizephoenix/phoenix image — not rebuilt — but listed here so a reset
	// leaves it healthy alongside the rest of the stack. Removing it from
	// this list will silently break the UI at http://localhost:17006 even
	// though the API is still happily exporting spans into the void.
	//
	// nginx is started in a separate compose invocation: it binds host ports
	// 80/443 and often fails fast on Windows (IIS, other listeners). A single
	// combined `up` makes the failure opaque (cmd.Run drops stderr).
	//
	// voice/livekit/livekit-agents have no compose profile in the dev file, so
	// naming them here is what starts them. They are historically always-on; the
	// launcher can opt out by configuring an optional-service set that omits
	// "voice" (voiceEnabled). An unconfigured reset keeps them on as before.
	coreServices := []string{
		"postgres", "redis", "chroma", "phoenix",
		"api", "frontend", "worker", "worker-low", "celery-beat",
	}
	if voiceEnabled(opts) {
		coreServices = append(coreServices, "voice", "livekit", "livekit-agents")
	}

	// Build images up front with LIVE progress before the `up -d` calls below.
	// The first reset builds ~40 images; the up path buffers the build log
	// (CombinedOutput) and prints nothing, so this used to look like a 10–30 min
	// hang. Streaming the build here makes progress visible; it is idempotent, so
	// the subsequent `up -d` calls are fast and re-runs are a quick no-op.
	// Targets = the heavy first-party images that will actually start (core +
	// nginx + the profile's MCP servers); external images without a build
	// directive are skipped by compose.
	buildTargets := append([]string{}, coreServices...)
	buildTargets = append(buildTargets, "nginx")
	buildTargets = append(buildTargets, mcpServers...)
	fmt.Printf("\n%sBuilding service images%s (first run builds ~40; live progress below)…\n",
		output.Bold, output.Reset)
	if err := streamComposeBuild(composeFile, composeEnv, useV2, buildTargets); err != nil {
		return fmt.Errorf("failed to build service images: %w", err)
	}

	cmdArgs := buildComposeArgs(useV2, composeFile)
	cmdArgs = append(cmdArgs, "up", "-d")
	cmdArgs = append(cmdArgs, coreServices...)

	var cmd *exec.Cmd
	if useV2 {
		cmd = executil.Command("docker", cmdArgs...)
	} else {
		cmd = executil.Command("docker-compose", cmdArgs...)
	}
	cmd.Env = composeEnv
	if err := runComposeCmdWithOutput(cmd); err != nil {
		return fmt.Errorf("failed to start core services: %w", err)
	}

	nginxArgs := buildComposeArgs(useV2, composeFile)
	nginxArgs = append(nginxArgs, "up", "-d", "nginx")
	if useV2 {
		cmd = executil.Command("docker", nginxArgs...)
	} else {
		cmd = executil.Command("docker-compose", nginxArgs...)
	}
	cmd.Env = composeEnv
	if err := runComposeCmdWithOutput(cmd); err != nil {
		return fmt.Errorf(
			"failed to start nginx (binds host ports 80 and 443; stop IIS/other listeners or adjust compose ports): %w",
			err,
		)
	}

	// Local image engine (dev/local only): bring up the dev-only LocalAI overlay
	// container and wait for its model, so the seed's ecosystem/agent image steps
	// have a working local endpoint. Gated on the profile flag (set only for
	// local profiles) — the overlay is never part of the prod compose. Runs here,
	// before the seed step, so the engine + model are ready when image generation
	// fires. Best-effort: image generation is fail-safe at seed time, so a
	// failure is a warning, not a reset-blocker.
	if opts != nil && opts.UseLocalImageEngine {
		fmt.Printf("\n%sLocal image engine:%s starting LocalAI (dev-only overlay)...\n", output.Bold, output.Reset)
		if err := StartLocalImageEngine(opts, composeFile, composeEnv, useV2); err != nil {
			fmt.Fprintf(os.Stderr,
				"[reset] WARN: local image engine not ready; ecosystem/agent images may be skipped: %v\n", err)
		}
	}

	// CRITICAL: Wait for API to be marked "healthy" by Docker before starting MCP servers.
	// MCP servers have "depends_on: api: condition: service_healthy" in docker-compose.
	// Docker's service_healthy condition checks Docker's INTERNAL health status, not HTTP availability.
	// The API healthcheck has start_period: 30s, so Docker won't even start checking until 30s after start.
	// If we only check HTTP and it responds, but Docker hasn't marked the container healthy yet,
	// MCP containers will go to "Created" state and never start.
	//
	// We use WaitForServiceHealthy which checks docker inspect {{.State.Health.Status}} == "healthy"
	// instead of just HTTP availability. This ensures Docker's dependency resolution will work.
	if len(mcpServers) > 0 {
		// Use 180 second timeout to account for:
		// - API container start_period (30s)
		// - Health check interval (15s) and retries
		// - Actual health check execution time
		// - Cold-cache start of postgres + alembic migration walk
		// See the matching constant at line ~330 for why 180.
		apiContainerName := GetContainerName(composeFile, "api")
		if !waitForDockerHealthy(apiContainerName, 180) {
			return fmt.Errorf("API container failed to become healthy within 180 seconds (Docker health status) - cannot start MCP servers. Check: docker inspect --format '{{.State.Health}}' %s", apiContainerName)
		}
	}

	// Now start MCP servers - API is confirmed healthy by Docker
	if len(mcpServers) > 0 {
		mcpArgs := buildComposeArgs(useV2, composeFile)
		// Profile-gated services (e.g. liminal-mcp under `gaming`) need their
		// compose profile activated on the `up` command so the gate opens.
		// ComposeProfilesForServers returns distinct profile names for the
		// services in the start list.
		for _, prof := range ComposeProfilesForServers(mcpServers) {
			mcpArgs = append(mcpArgs, "--profile", prof)
		}
		mcpArgs = append(mcpArgs, "up", "-d")
		mcpArgs = append(mcpArgs, mcpServers...)

		if useV2 {
			cmd = executil.Command("docker", mcpArgs...)
		} else {
			cmd = executil.Command("docker-compose", mcpArgs...)
		}
		cmd.Env = composeEnv
		if err := runComposeCmdWithOutput(cmd); err != nil {
			return fmt.Errorf("failed to start MCP servers: %w", err)
		}

		// Verify MCP containers actually started (not stuck in "Created" state)
		// Give them a moment to transition from Created to Running
		time.Sleep(3 * time.Second)

		stuckServers := getStuckMCPContainers(composeFile, mcpServers)
		if len(stuckServers) > 0 {
			// Some containers are stuck - this shouldn't happen now that we wait for Docker health,
			// but if it does, try one more time
			retryArgs := buildComposeArgs(useV2, composeFile)
			for _, prof := range ComposeProfilesForServers(stuckServers) {
				retryArgs = append(retryArgs, "--profile", prof)
			}
			retryArgs = append(retryArgs, "up", "-d")
			retryArgs = append(retryArgs, stuckServers...)

			if useV2 {
				cmd = executil.Command("docker", retryArgs...)
			} else {
				cmd = executil.Command("docker-compose", retryArgs...)
			}
			cmd.Env = composeEnv
			_ = cmd.Run() // Best effort retry

			// Check again after retry
			time.Sleep(2 * time.Second)
			stillStuck := getStuckMCPContainers(composeFile, stuckServers)
			if len(stillStuck) > 0 && opts != nil && opts.Verbose {
				output.PrintWarning(fmt.Sprintf("%d MCP containers may not have started: %v", len(stillStuck), stillStuck))
			}
		}
	}

	// Bring up operator-selected optional services (storage, ops_ui, video,
	// openclaw). voice/livekit are already handled in the core bring-up above.
	// The --profile flags + COMPOSE_PROFILES (set on composeEnv) open the gates;
	// naming the services explicitly mirrors the MCP bring-up pattern and
	// respects the selection precisely.
	if optServices := optionalServicesToStart(opts); len(optServices) > 0 {
		optArgs := buildComposeArgs(useV2, composeFile)
		for _, prof := range opts.ComposeProfiles {
			optArgs = append(optArgs, "--profile", prof)
		}
		optArgs = append(optArgs, "up", "-d")
		optArgs = append(optArgs, optServices...)
		if useV2 {
			cmd = executil.Command("docker", optArgs...)
		} else {
			cmd = executil.Command("docker-compose", optArgs...)
		}
		cmd.Env = composeEnv
		if err := runComposeCmdWithOutput(cmd); err != nil {
			// Optional services are non-critical: a flaky or broken one (e.g.
			// minio OOM-killing on a memory-constrained host) must NOT abort the
			// whole reset — that would trip the deferred failure-cleanup, which
			// tears the entire stack down (and the seed never runs). Warn and
			// continue; the core stack + seed proceed without the optional
			// service, and the operator can fix it separately.
			output.PrintWarning(fmt.Sprintf("Optional services %v failed to start (continuing without them): %v", optServices, err))
		}
	}

	// Log skipped servers if any
	if len(skippedMCP) > 0 && opts != nil && opts.Verbose {
		output.PrintInfo(fmt.Sprintf("Skipped %d MCP servers based on profile", len(skippedMCP)))
	}

	return nil
}

// getStuckMCPContainers returns a list of MCP servers that are in "Created" state (not running)
func getStuckMCPContainers(composeFile string, servers []string) []string {
	var stuck []string
	prefix := GetContainerPrefix(composeFile)

	for _, server := range servers {
		containerName := fmt.Sprintf("%s%s-1", prefix, server)

		// Check container status
		cmd := executil.Command("docker", "inspect", "--format", "{{.State.Status}}", containerName)
		output, err := cmd.Output()
		if err != nil {
			// Container might not exist at all
			stuck = append(stuck, server)
			continue
		}

		status := strings.TrimSpace(string(output))
		// "created" means container exists but never started
		// "running" is good
		// "exited" means it started but crashed
		if status == "created" {
			stuck = append(stuck, server)
		}
	}

	return stuck
}

// buildComposeArgs builds the base docker compose arguments
func buildComposeArgs(useV2 bool, composeFile string) []string {
	cmdArgs := []string{}
	if useV2 {
		cmdArgs = append(cmdArgs, "compose")
	}
	if composeFile != "" {
		cmdArgs = append(cmdArgs, "-f", composeFile)
	}
	return cmdArgs
}

func runComposeUpServicesQuiet(composeFile string, services []string) error {
	cmdArgs := []string{}
	useV2 := dockerComposeV2Exists()
	if useV2 {
		cmdArgs = append(cmdArgs, "compose")
	}
	if composeFile != "" {
		cmdArgs = append(cmdArgs, "-f", composeFile)
	}
	cmdArgs = append(cmdArgs, "up", "-d")
	cmdArgs = append(cmdArgs, services...)

	var cmd *exec.Cmd
	if useV2 {
		cmd = executil.Command("docker", cmdArgs...)
	} else {
		cmd = executil.Command("docker-compose", cmdArgs...)
	}
	return cmd.Run()
}

func runComposeUpServicesNoWaitQuiet(composeFile string, services []string) error {
	cmdArgs := []string{}
	useV2 := dockerComposeV2Exists()
	if useV2 {
		cmdArgs = append(cmdArgs, "compose")
	}
	if composeFile != "" {
		cmdArgs = append(cmdArgs, "-f", composeFile)
	}
	cmdArgs = append(cmdArgs, "up", "-d", "--no-deps")
	cmdArgs = append(cmdArgs, services...)

	var cmd *exec.Cmd
	if useV2 {
		cmd = executil.Command("docker", cmdArgs...)
	} else {
		cmd = executil.Command("docker-compose", cmdArgs...)
	}
	return cmd.Run()
}

func waitForPostgres(timeoutSeconds int) bool {
	for i := 0; i < timeoutSeconds; i++ {
		cmd := executil.Command("docker", "exec", "laborforge-dev-postgres-1",
			"pg_isready", "-U", "postgres", "-d", "app_db")
		if cmd.Run() == nil {
			return true
		}
		time.Sleep(time.Second)
	}
	return false
}

func waitForContainerRunning(containerName string, timeoutSeconds int) bool {
	for i := 0; i < timeoutSeconds; i++ {
		cmd := executil.Command("docker", "inspect", "--format", "{{.State.Running}}", containerName)
		cmdOutput, err := cmd.Output()
		if err == nil && strings.TrimSpace(string(cmdOutput)) == "true" {
			return true
		}
		time.Sleep(time.Second)
	}
	return false
}

// waitForContainerHealthy waits for a container to be running AND passing health checks.
// This is more reliable than just checking if the container is running.
func waitForContainerHealthy(containerName string, timeoutSeconds int) bool {
	for i := 0; i < timeoutSeconds; i++ {
		// First check if container is running
		cmd := executil.Command("docker", "inspect", "--format", "{{.State.Running}}", containerName)
		runningOutput, err := cmd.Output()
		if err != nil || strings.TrimSpace(string(runningOutput)) != "true" {
			time.Sleep(time.Second)
			continue
		}

		// Then check health status (if container has healthcheck)
		cmd = executil.Command("docker", "inspect", "--format", "{{.State.Health.Status}}", containerName)
		healthOutput, err := cmd.Output()
		if err == nil {
			status := strings.TrimSpace(string(healthOutput))
			if status == "healthy" {
				return true
			}
			// If no healthcheck defined, status will be empty - fall through to running check
			if status == "" {
				return true // No healthcheck, container running is good enough
			}
			// If starting or unhealthy, keep waiting
		}
		time.Sleep(time.Second)
	}
	return false
}

// waitForAPIReady waits for the API container to be running AND responding to HTTP requests.
// This ensures the API is actually ready to handle requests, not just that the container started.
//
// IMPORTANT: This function accepts BOTH 200 (healthy) and 503 (unhealthy but responding) as valid.
// The 503 response indicates the API is running but needs migrations - which is expected during reset
// because migrations run AFTER this health check passes. The API needs to be responding to HTTP
// requests so that docker exec commands (like running migrations) can work reliably.
func waitForAPIReady(timeoutSeconds int) bool {
	client := &http.Client{Timeout: 5 * time.Second}

	for i := 0; i < timeoutSeconds; i++ {
		// First verify container is running
		cmd := executil.Command("docker", "inspect", "--format", "{{.State.Running}}", "laborforge-dev-api-1")
		runningOutput, err := cmd.Output()
		if err != nil || strings.TrimSpace(string(runningOutput)) != "true" {
			time.Sleep(time.Second)
			continue
		}

		// Then check HTTP health endpoint - accept 200 (healthy) or 503 (needs migrations)
		// Both indicate the API is running and can accept requests.
		// 503 is expected during reset because migrations haven't run yet.
		resp, err := client.Get("http://localhost:17000/health")
		if err == nil && (resp.StatusCode == 200 || resp.StatusCode == 503) {
			resp.Body.Close()
			return true
		}
		if resp != nil {
			resp.Body.Close()
		}
		time.Sleep(time.Second)
	}
	return false
}

// waitForCeleryWorkers waits for Celery workers to be ready and accepting tasks.
// This ensures that tasks queued during seeding will actually be processed.
// Returns (ready, workerCount) - ready is true if at least one worker responded.
// Checks both worker (default queue) and worker-low (low priority queue).
func waitForCeleryWorkers(timeoutSeconds int) (bool, int) {
	// Wait for both worker containers to be running
	workerContainers := []string{"laborforge-dev-worker-1", "laborforge-dev-worker-low-1"}
	containersReady := 0

	for _, container := range workerContainers {
		if waitForContainerRunning(container, 30) {
			containersReady++
		}
	}

	if containersReady == 0 {
		return false, 0
	}

	// Wait for containers to initialize (but not too long - use exponential backoff)
	initialWait := 1 * time.Second
	for i := 0; i < 3; i++ {
		time.Sleep(initialWait)
		initialWait *= 2 // 1s, 2s, 4s = 7s total max initial wait

		// Try ping early
		cmd := executil.Command("docker", "exec", "laborforge-dev-worker-1",
			"celery", "-A", "modules.celery_app", "inspect", "ping", "--timeout", "3")
		if output, err := cmd.Output(); err == nil && strings.Contains(string(output), ": OK") {
			break // Workers responding, exit early
		}
	}

	// Now check if Celery workers are actually responding to ping
	for i := 0; i < timeoutSeconds; i++ {
		cmd := executil.Command("docker", "exec", "laborforge-dev-worker-1",
			"celery", "-A", "modules.celery_app", "inspect", "ping", "--timeout", "3")
		cmdOutput, err := cmd.Output()

		if err == nil {
			// Parse output to count responding workers
			// Output format: "-> celery@hostname: OK\n        pong"
			outputStr := string(cmdOutput)
			workerCount := strings.Count(outputStr, ": OK")
			if workerCount > 0 {
				// Verify we have workers from both queues if both containers started
				if containersReady == 2 && workerCount < 2 {
					// Wait for both workers to register
					time.Sleep(time.Second)
					continue
				}
				return true, workerCount
			}
		}

		time.Sleep(time.Second)
	}

	return false, 0
}

func runMigrationsQuiet() error {
	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1", "alembic", "upgrade", "head")

	// Use log window for migration output
	logConfig := output.LogWindowConfig{
		MaxLines:      6,
		Title:         "Migrations",
		ShowTimestamp: true,
	}
	logWindow := output.NewLogWindow(logConfig)
	logWindow.Start()

	// Create pipes for stdout and stderr
	stdoutPipe, err := cmd.StdoutPipe()
	if err != nil {
		logWindow.Stop()
		return cmd.Run() // Fall back to basic execution
	}
	stderrPipe, err := cmd.StderrPipe()
	if err != nil {
		logWindow.Stop()
		return cmd.Run() // Fall back to basic execution
	}

	// Start the command
	if err := cmd.Start(); err != nil {
		logWindow.Stop()
		return err
	}

	// Stream output to log window
	var wg sync.WaitGroup
	wg.Add(2)

	go func() {
		defer wg.Done()
		scanner := bufio.NewScanner(stdoutPipe)
		for scanner.Scan() {
			logWindow.AddLine(scanner.Text())
		}
	}()

	go func() {
		defer wg.Done()
		scanner := bufio.NewScanner(stderrPipe)
		for scanner.Scan() {
			logWindow.AddLine(scanner.Text())
		}
	}()

	wg.Wait()
	runErr := cmd.Wait()
	logWindow.Stop()

	return runErr
}

func ensurePostgresExtensions() error {
	// Skip the `/bin/sh -c` wrapper entirely — Windows CreateProcess mangles
	// the nested-quote payload (`psql ... -c "CREATE EXTENSION ..."` inside
	// a `sh -c '...'` shell arg) so the quoted SQL gets truncated to just
	// "CREATE" by the time it reaches psql, the command exits 1, and the
	// extension never gets created. The migration step then dies on
	// `CREATE EXTENSION IF NOT EXISTS vector` with InsufficientPrivilege
	// because the migration runs as `laborforge_admin`, not the postgres
	// superuser, and creating the vector extension requires superuser.
	//
	// Defaults match what `docker/docker-compose.dev.yml` hardcodes for the
	// postgres service:
	//   POSTGRES_USER=postgres   POSTGRES_DB=app_db
	// If those ever change in compose, this CLI side needs updating too —
	// a reasonable coupling for an internal dev tool.
	const (
		pgUser = "postgres"
		pgDB   = "app_db"
	)

	cmd := executil.Command(
		"docker", "exec", "laborforge-dev-postgres-1",
		"psql",
		"-v", "ON_ERROR_STOP=1",
		"-U", pgUser,
		"-d", pgDB,
		"-c", "CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS pg_trgm;",
	)

	var stderr bytes.Buffer
	cmd.Stderr = &stderr

	if err := cmd.Run(); err != nil {
		errOutput := strings.TrimSpace(stderr.String())
		if errOutput == "" {
			return err
		}
		return fmt.Errorf("%w: %s", err, errOutput)
	}

	return nil
}

// bootstrapLocalCodingAgent forces a fresh registration of the platform's
// trusted local-coding-agent profile (the one that backs
// “config/local_agent_access.json“ and the documented `/api/external/tools/execute`
// integration).
//
// We call the registration service directly via `docker exec` rather than
// hitting an HTTP endpoint because the agent's auth row needs to exist
// before the HTTP layer can authenticate calls. “force=True“ ensures the
// access row, agent row, and JSON token converge — necessary after `lf reset`
// wipes the DB but leaves a stale JSON file pointing at agents that no
// longer exist.
//
// Returns a short success message for the progress log, or an error if the
// underlying script failed.
func bootstrapLocalCodingAgent() (string, error) {
	// Short Python script — keeps the registration logic in Python where the
	// shape of the DB schema and ORM live, instead of duplicating it in Go.
	const bootstrapScript = `
import json
from modules.database import SessionLocal
from modules.services.local_coding_agent_registration_service import bootstrap_local_coding_agent

db = SessionLocal()
try:
    r = bootstrap_local_coding_agent(db, force=True)
    print(json.dumps({
        "success": bool(r.get("success")),
        "action": r.get("action"),
        "agent_id": (r.get("agent") or {}).get("id"),
        "agent_slug": (r.get("agent") or {}).get("slug"),
        "error": r.get("error"),
    }))
finally:
    db.close()
`

	cmd := executil.Command(
		"docker", "exec", "laborforge-dev-api-1",
		"python", "-c", bootstrapScript,
	)

	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr

	if err := cmd.Run(); err != nil {
		errOutput := strings.TrimSpace(stderr.String())
		if errOutput == "" {
			return "", err
		}
		return "", fmt.Errorf("%w: %s", err, errOutput)
	}

	// The Python script prints one JSON line. Tolerate other stdout noise
	// (e.g. deprecation warnings) by scanning for the last well-formed JSON
	// object on stdout.
	var lastResult map[string]interface{}
	for _, line := range strings.Split(strings.TrimSpace(stdout.String()), "\n") {
		line = strings.TrimSpace(line)
		if !strings.HasPrefix(line, "{") {
			continue
		}
		candidate := map[string]interface{}{}
		if err := json.Unmarshal([]byte(line), &candidate); err == nil {
			lastResult = candidate
		}
	}
	if lastResult == nil {
		return "", fmt.Errorf("bootstrap script produced no parseable JSON output (stdout: %q)", stdout.String())
	}

	if success, ok := lastResult["success"].(bool); !ok || !success {
		errMsg, _ := lastResult["error"].(string)
		if errMsg == "" {
			errMsg = "unknown error"
		}
		return "", fmt.Errorf("registration failed: %s", errMsg)
	}

	slug, _ := lastResult["agent_slug"].(string)
	action, _ := lastResult["action"].(string)
	if slug == "" {
		slug = "local-coding-agent"
	}
	if action == "" {
		action = "registered"
	}
	return fmt.Sprintf("Local Coding Agent %s (%s)", action, slug), nil
}

// bootstrapFederationPeers runs the post-seed federation peering for profiles
// that declare federation.seed_peers (currently local_dev_federated -> prod).
// The Python module is a no-op for profiles without peers, verifies each remote
// Instance Card before creating a peer, and is fail-open + idempotent. A failure
// here must never fail the reset — dev is fully usable un-federated.
func bootstrapFederationPeers() (string, error) {
	cmd := executil.Command(
		"docker", "exec", "laborforge-dev-api-1",
		"python", "-m", "modules.seeding.seed_federation_peers",
	)

	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr

	if err := cmd.Run(); err != nil {
		errOutput := strings.TrimSpace(stderr.String())
		if errOutput == "" {
			return "", err
		}
		return "", fmt.Errorf("%w: %s", err, errOutput)
	}

	// The module prints a one-line summary dict; surface the last non-empty line.
	last := ""
	for _, line := range strings.Split(strings.TrimSpace(stdout.String()), "\n") {
		if s := strings.TrimSpace(line); s != "" {
			last = s
		}
	}
	if last == "" {
		last = "complete"
	}
	return "Federation peering: " + last, nil
}

func apiKeysExists() bool {
	cwd, err := os.Getwd()
	if err != nil {
		return false
	}

	dir := cwd
	for i := 0; i < 6; i++ {
		testPath := filepath.Join(dir, "config", "api_keys.yaml")
		if info, err := os.Stat(testPath); err == nil && info.Size() > 100 {
			return true
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			break
		}
		dir = parent
	}
	return false
}

// ensureAPIKeysFromTemplate creates config/api_keys.yaml from
// config/api_keys_template.yaml when the former is missing, walking up from
// the cwd the same way apiKeysExists does. Returns (true, destPath) if it
// created the file. Keeps a fresh clone from hard-halting on the keys gate:
// the local/keyless reset paths don't need real keys, and placeholders are
// enough to seed a local stack.
func ensureAPIKeysFromTemplate() (bool, string) {
	cwd, err := os.Getwd()
	if err != nil {
		return false, ""
	}
	dir := cwd
	for i := 0; i < 6; i++ {
		tmpl := filepath.Join(dir, "config", "api_keys_template.yaml")
		if data, rerr := os.ReadFile(tmpl); rerr == nil {
			dest := filepath.Join(dir, "config", "api_keys.yaml")
			if werr := os.WriteFile(dest, data, 0o600); werr != nil {
				return false, ""
			}
			return true, dest
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			break
		}
		dir = parent
	}
	return false, ""
}

func checkAPIHealth() bool {
	// Widened from the original 5x5s (~35s window) after we observed the
	// health step warning on the last reset: a 14m44s seed had left
	// SQLAlchemy's pool with connections Postgres had already closed, and
	// the first few /health calls came back 503 while the pool re-warmed.
	// The next step (ecosystem validation) succeeded ~20s later, proving
	// the API was actually fine — we just hadn't budgeted enough time for
	// post-seed pool recovery. Now ~120s with a progressive backoff so a
	// truly broken API still fails fast but a slow warmup doesn't.
	client := &http.Client{Timeout: 5 * time.Second}
	const maxAttempts = 24
	for i := 0; i < maxAttempts; i++ {
		resp, err := client.Get("http://localhost:17000/health")
		if err == nil && resp.StatusCode == 200 {
			resp.Body.Close()
			return true
		}
		if resp != nil {
			resp.Body.Close()
		}
		// Progressive backoff: 2s for the first 5 attempts, 5s thereafter.
		// Keeps the early-feedback loop tight if the API is just initializing
		// while still tolerating a longer warmup on slow hardware.
		if i < 5 {
			time.Sleep(2 * time.Second)
		} else {
			time.Sleep(5 * time.Second)
		}
	}
	return false
}

// Legacy functions for backward compatibility

func runComposeCommand(composeFile string, action string, removeVolumes bool) error {
	cmdArgs := []string{}
	useV2 := dockerComposeV2Exists()
	if useV2 {
		cmdArgs = append(cmdArgs, "compose")
	}
	if composeFile != "" {
		cmdArgs = append(cmdArgs, "-f", composeFile)
	}
	cmdArgs = append(cmdArgs, action)
	if removeVolumes && action == "down" {
		cmdArgs = append(cmdArgs, "-v")
	}

	var cmd *exec.Cmd
	if useV2 {
		cmd = executil.Command("docker", cmdArgs...)
	} else {
		cmd = executil.Command("docker-compose", cmdArgs...)
	}
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	return cmd.Run()
}

func runComposeUp(composeFile string) error {
	cmdArgs := []string{}
	useV2 := dockerComposeV2Exists()
	if useV2 {
		cmdArgs = append(cmdArgs, "compose")
	}
	if composeFile != "" {
		cmdArgs = append(cmdArgs, "-f", composeFile)
	}
	cmdArgs = append(cmdArgs, "up", "-d")

	var cmd *exec.Cmd
	if useV2 {
		cmd = executil.Command("docker", cmdArgs...)
	} else {
		cmd = executil.Command("docker-compose", cmdArgs...)
	}
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	return cmd.Run()
}

func runComposeUpServices(composeFile string, services []string) error {
	cmdArgs := []string{}
	useV2 := dockerComposeV2Exists()
	if useV2 {
		cmdArgs = append(cmdArgs, "compose")
	}
	if composeFile != "" {
		cmdArgs = append(cmdArgs, "-f", composeFile)
	}
	cmdArgs = append(cmdArgs, "up", "-d")
	cmdArgs = append(cmdArgs, services...)

	var cmd *exec.Cmd
	if useV2 {
		cmd = executil.Command("docker", cmdArgs...)
	} else {
		cmd = executil.Command("docker-compose", cmdArgs...)
	}
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	return cmd.Run()
}

func runComposeUpServicesNoWait(composeFile string, services []string) error {
	cmdArgs := []string{}
	useV2 := dockerComposeV2Exists()
	if useV2 {
		cmdArgs = append(cmdArgs, "compose")
	}
	if composeFile != "" {
		cmdArgs = append(cmdArgs, "-f", composeFile)
	}
	cmdArgs = append(cmdArgs, "up", "-d", "--no-deps")
	cmdArgs = append(cmdArgs, services...)

	var cmd *exec.Cmd
	if useV2 {
		cmd = executil.Command("docker", cmdArgs...)
	} else {
		cmd = executil.Command("docker-compose", cmdArgs...)
	}
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	return cmd.Run()
}

func runMigrations() error {
	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1", "alembic", "upgrade", "head")
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	return cmd.Run()
}

func runSeed() error {
	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1",
		"python", "scripts/seed/run_seed.py")
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	return cmd.Run()
}

// enhanceMetricsFromJSONLogs reads JSON log files from the container and merges data into metrics
func enhanceMetricsFromJSONLogs(metrics *output.SeedMetrics) {
	if metrics == nil {
		return
	}

	// Find the most recent reset run directory
	runID := findMostRecentRunID()
	if runID == "" {
		return
	}

	// Read and parse reset_summary.json
	summaryJSON := readContainerFile(fmt.Sprintf("/app/logs/reset_results/%s/reset_summary.json", runID))
	if summaryJSON != "" {
		if summaryMetrics, err := output.ParseResetSummaryJSON(summaryJSON); err == nil {
			// Merge non-zero values
			if summaryMetrics.TotalTimeSeconds > 0 {
				metrics.TotalTimeSeconds = summaryMetrics.TotalTimeSeconds
			}
			if summaryMetrics.FreeTierModels > 0 {
				metrics.FreeTierModels = summaryMetrics.FreeTierModels
			}
			if summaryMetrics.VisionModels > 0 {
				metrics.VisionModels = summaryMetrics.VisionModels
			}
			if summaryMetrics.FunctionCallModels > 0 {
				metrics.FunctionCallModels = summaryMetrics.FunctionCallModels
			}
			if summaryMetrics.TotalProviders > 0 {
				metrics.TotalProviders = summaryMetrics.TotalProviders
				metrics.FileStorageProviders = summaryMetrics.FileStorageProviders
				metrics.ModelProviders = summaryMetrics.ModelProviders
				metrics.VectorStorageProviders = summaryMetrics.VectorStorageProviders
				metrics.SecretsProviders = summaryMetrics.SecretsProviders
			}
			if summaryMetrics.TestSuitesRun > 0 {
				metrics.TestSuitesRun = summaryMetrics.TestSuitesRun
				metrics.TestsPassed = summaryMetrics.TestsPassed
				metrics.TestsFailed = summaryMetrics.TestsFailed
				metrics.TestsSkipped = summaryMetrics.TestsSkipped
			}
		}
	}

	// Read and parse llm_recovery_state.json
	recoveryJSON := readContainerFile(fmt.Sprintf("/app/logs/reset_results/%s/llm_recovery_state.json", runID))
	if recoveryJSON != "" {
		if recoveryMetrics, err := output.ParseLLMRecoveryJSON(recoveryJSON); err == nil {
			metrics.MergeMetrics(recoveryMetrics)
		}
	}
}

func populateSeedMetricsFromLiveDB(metrics *output.SeedMetrics) {
	if metrics == nil {
		return
	}

	queryScript := `
import json

from modules.database import SessionLocal
from modules.models import (
    Agent,
    AgentMemory,
    Content,
    Conversation,
    Ecosystem,
    JobInstall,
    JobTemplate,
    MCPDiscoveredTool,
    MCPServerInstance,
    Message,
    ProviderModel,
    SocialRoom,
    Task,
    User,
    LangGraphWorkflow,
)

db = SessionLocal()
try:
    print(json.dumps({
        "ecosystems": db.query(Ecosystem).count(),
        "users": db.query(User).count(),
        "agents": db.query(Agent).count(),
        "content": db.query(Content).count(),
        "conversations": db.query(Conversation).count(),
        "messages": db.query(Message).count(),
        "memories": db.query(AgentMemory).count(),
        "tasks": db.query(Task).count(),
        "provider_models": db.query(ProviderModel).filter(ProviderModel.is_available == True).count(),
        "mcp_servers": db.query(MCPServerInstance).count(),
        "mcp_tools": db.query(MCPDiscoveredTool).count(),
        "workflows": db.query(LangGraphWorkflow).count(),
        "jobs": db.query(JobTemplate).count(),
        "job_installs": db.query(JobInstall).count(),
        "social_rooms": db.query(SocialRoom).count(),
    }))
finally:
    db.close()
`

	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1", "python", "-c", queryScript)
	outputBytes, err := cmd.Output()
	if err != nil {
		return
	}

	var liveMetrics struct {
		Ecosystems     int `json:"ecosystems"`
		Users          int `json:"users"`
		Agents         int `json:"agents"`
		Content        int `json:"content"`
		Conversations  int `json:"conversations"`
		Messages       int `json:"messages"`
		Memories       int `json:"memories"`
		Tasks          int `json:"tasks"`
		ProviderModels int `json:"provider_models"`
		MCPServers     int `json:"mcp_servers"`
		MCPTools       int `json:"mcp_tools"`
		Workflows      int `json:"workflows"`
		Jobs           int `json:"jobs"`
		JobInstalls    int `json:"job_installs"`
		SocialRooms    int `json:"social_rooms"`
	}
	if err := json.Unmarshal(bytes.TrimSpace(outputBytes), &liveMetrics); err != nil {
		return
	}

	if liveMetrics.Ecosystems > 0 {
		metrics.Ecosystems = liveMetrics.Ecosystems
	}
	if liveMetrics.Users > 0 {
		metrics.Users = liveMetrics.Users
	}
	if liveMetrics.Agents > 0 {
		metrics.Agents = liveMetrics.Agents
	}
	if liveMetrics.Content > 0 {
		metrics.Content = liveMetrics.Content
	}
	if liveMetrics.Conversations > 0 {
		metrics.Conversations = liveMetrics.Conversations
	}
	if liveMetrics.Messages > 0 {
		metrics.Messages = liveMetrics.Messages
	}
	if liveMetrics.Memories > 0 {
		metrics.Memories = liveMetrics.Memories
	}
	if liveMetrics.Tasks > 0 {
		metrics.Tasks = liveMetrics.Tasks
	}
	if liveMetrics.ProviderModels > 0 {
		metrics.ProviderModels = liveMetrics.ProviderModels
	}
	if liveMetrics.MCPServers > 0 {
		metrics.MCPServers = liveMetrics.MCPServers
	}
	if liveMetrics.MCPTools > 0 {
		metrics.MCPTools = liveMetrics.MCPTools
	}
	if liveMetrics.Workflows > 0 {
		metrics.Workflows = liveMetrics.Workflows
	}
	if liveMetrics.Jobs > 0 {
		metrics.Jobs = liveMetrics.Jobs
	}
	if liveMetrics.JobInstalls > 0 {
		metrics.JobInstalls = liveMetrics.JobInstalls
	}
	if liveMetrics.SocialRooms > 0 {
		metrics.SocialRooms = liveMetrics.SocialRooms
	}
}

// findMostRecentRunID finds the most recent reset run directory in the container
func findMostRecentRunID() string {
	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1",
		"ls", "-t", "/app/logs/reset_results/")
	cmdOutput, err := cmd.Output()
	if err != nil {
		return ""
	}

	lines := strings.Split(strings.TrimSpace(string(cmdOutput)), "\n")
	if len(lines) > 0 && lines[0] != "" {
		// Return the most recent directory (first in reverse time-sorted list)
		return strings.TrimSpace(lines[0])
	}
	return ""
}

// readContainerFile reads a file from inside the Docker container
func readContainerFile(path string) string {
	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1", "cat", path)
	cmdOutput, err := cmd.Output()
	if err != nil {
		return ""
	}
	return string(cmdOutput)
}

// =============================================================================
// OpenClaw Helper Functions
// =============================================================================

// openclawInstalled checks if OpenClaw service is configured in docker-compose
func openclawInstalled() bool {
	composeFile := findComposeFile()
	if composeFile == "" {
		return false
	}

	// Must use --profile openclaw to see the service since it's a profiled service
	cmd := executil.Command("docker", "compose", "-f", composeFile, "--profile", "openclaw", "config", "--services")
	output, err := cmd.Output()
	if err != nil {
		return false
	}

	services := strings.Split(strings.TrimSpace(string(output)), "\n")
	for _, svc := range services {
		if strings.TrimSpace(svc) == "openclaw" {
			return true
		}
	}
	return false
}

// openclawStart starts the OpenClaw container with the openclaw profile
func openclawStart() bool {
	composeFile := findComposeFile()
	if composeFile == "" {
		return false
	}

	// Start with profile
	cmd := executil.Command("docker", "compose", "-f", composeFile, "--profile", "openclaw", "up", "-d", "openclaw")
	if err := cmd.Run(); err != nil {
		return false
	}

	// Wait for container to be running
	for i := 0; i < 15; i++ {
		time.Sleep(2 * time.Second)
		checkCmd := executil.Command("docker", "ps", "--filter", "name=laborforge-dev-openclaw-1", "--format", "{{.Status}}")
		output, err := checkCmd.Output()
		if err == nil && strings.Contains(string(output), "Up") {
			return true
		}
	}

	return false
}

// openclawSeedAgents seeds OpenClaw agents into the LaborForge database
func openclawSeedAgents() bool {
	seedScript := `
from modules.database import SessionLocal
from modules.seed_external_agents import seed_external_agents

db = SessionLocal()
try:
    result = seed_external_agents(db)
    import json
    print(json.dumps(result))
finally:
    db.close()
`

	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1",
		"python", "-c", seedScript)

	_, err := cmd.CombinedOutput()
	return err == nil
}

// PackageSigningResult holds the result of the package signing step
type PackageSigningResult struct {
	Success         bool
	KeysGenerated   bool
	KeypairMismatch bool
	PackagesSigned  int
	AlreadySigned   int
	PackagesFailed  int
	Error           string
}

// ensurePackagesSigned ensures all package manifests are signed before seeding.
// This is a critical security step that:
// 1. Checks if signing keys exist (generates them if not)
// 2. Signs all unsigned package manifests
// 3. Reports the results
func ensurePackagesSigned() PackageSigningResult {
	result := PackageSigningResult{}

	signingScript := `
import json
import sys
from pathlib import Path

project_root = Path('/app')
keys_dir = project_root / 'keys'
private_key_path = keys_dir / 'manifest_private.pem'
public_key_path = keys_dir / 'manifest_public.pem'

result = {
    'success': True,
    'keys_generated': False,
    'keypair_mismatch': False,
    'packages_signed': 0,
    'already_signed': 0,
    'packages_failed': 0,
    'error': None,
}

try:
    # Step 1: Ensure signing keys exist
    if not private_key_path.exists():
        from modules.import_package.signature_verifier import generate_signing_keypair
        keys_dir.mkdir(parents=True, exist_ok=True)
        fingerprint, _ = generate_signing_keypair(private_key_path, public_key_path)
        result['keys_generated'] = True
        print(f"Generated signing keypair with fingerprint: {fingerprint}", file=sys.stderr)

    # Step 2: Sign all unsigned packages
    from modules.import_package.signature_verifier import ManifestSigner, ManifestSignatureVerifier

    signer = ManifestSigner(private_key_path)
    verifier = ManifestSignatureVerifier(public_key_path=public_key_path)

    # Detect a private/public key mismatch up front. If the keys are out of
    # sync (e.g. operator regenerated only one half of the pair, or pulled
    # a public-key rotation without the matching private), every manifest
    # signed locally will be unverifiable against the committed public —
    # so every subsequent reset will dirty the same files in a tight loop.
    # Surfacing this loudly here lets the operator regenerate the pair
    # instead of debugging "why are my manifests always dirty".
    try:
        import hashlib
        from cryptography.hazmat.primitives.serialization import load_pem_private_key
        from cryptography.hazmat.primitives import serialization as _ser
        priv = load_pem_private_key(private_key_path.read_bytes(), password=None)
        priv_pub_raw = priv.public_key().public_bytes(
            encoding=_ser.Encoding.Raw, format=_ser.PublicFormat.Raw,
        )
        priv_derived_fp = hashlib.sha256(priv_pub_raw).hexdigest()[:16]
        committed_fp = verifier.get_key_fingerprint()
        if priv_derived_fp != committed_fp:
            result['keypair_mismatch'] = True
            print(
                f"WARNING: keypair mismatch — private key derives fingerprint "
                f"{priv_derived_fp} but public key file has {committed_fp}. "
                f"All locally-signed manifests will fail verification on the "
                f"next reset. Fix with: "
                f"python -m modules.scripts.generate_signing_keys --force && "
                f"python -m modules.scripts.sign_all_packages --force",
                file=sys.stderr,
            )
    except Exception as _exc:
        print(f"keypair sanity check failed: {_exc}", file=sys.stderr)

    packages_dir = project_root / 'imports' / 'packages'
    if packages_dir.exists():
        for manifest_path in packages_dir.rglob('manifest.json'):
            # Skip hidden/private directories
            if any(part.startswith('_') or part.startswith('.') for part in manifest_path.parts):
                continue

            try:
                with open(manifest_path, 'r') as f:
                    manifest = json.load(f)

                # Check if already signed and valid
                if 'signature' in manifest:
                    is_valid, _ = verifier.verify_manifest_dict(manifest)
                    if is_valid:
                        result['already_signed'] += 1
                        continue

                # Sign the manifest
                signer.sign_manifest(manifest_path, signer_name='LaborForge Platform <platform@laborforge.com>')
                result['packages_signed'] += 1

            except Exception as e:
                result['packages_failed'] += 1
                print(f"Failed to sign {manifest_path}: {e}", file=sys.stderr)

except Exception as e:
    result['success'] = False
    result['error'] = str(e)

print(json.dumps(result))
`

	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1", "python", "-c", signingScript)
	outputBytes, err := cmd.CombinedOutput()
	if err != nil {
		// Check if there's JSON output despite the error
		outputStr := strings.TrimSpace(string(outputBytes))
		lines := strings.Split(outputStr, "\n")

		// Find the JSON line
		var jsonLine string
		for i := len(lines) - 1; i >= 0; i-- {
			if strings.HasPrefix(strings.TrimSpace(lines[i]), "{") {
				jsonLine = lines[i]
				break
			}
		}

		if jsonLine != "" {
			var parsedResult struct {
				Success         bool   `json:"success"`
				KeysGenerated   bool   `json:"keys_generated"`
				KeypairMismatch bool   `json:"keypair_mismatch"`
				PackagesSigned  int    `json:"packages_signed"`
				AlreadySigned   int    `json:"already_signed"`
				PackagesFailed  int    `json:"packages_failed"`
				Error           string `json:"error"`
			}
			if parseErr := json.Unmarshal([]byte(jsonLine), &parsedResult); parseErr == nil {
				result.Success = parsedResult.Success
				result.KeysGenerated = parsedResult.KeysGenerated
				result.KeypairMismatch = parsedResult.KeypairMismatch
				result.PackagesSigned = parsedResult.PackagesSigned
				result.AlreadySigned = parsedResult.AlreadySigned
				result.PackagesFailed = parsedResult.PackagesFailed
				result.Error = parsedResult.Error
				return result
			}
		}

		result.Success = false
		result.Error = fmt.Sprintf("signing script failed: %v", err)
		return result
	}

	// Parse JSON output
	outputStr := strings.TrimSpace(string(outputBytes))
	lines := strings.Split(outputStr, "\n")

	// Find the JSON line (last line that starts with {)
	var jsonLine string
	for i := len(lines) - 1; i >= 0; i-- {
		if strings.HasPrefix(strings.TrimSpace(lines[i]), "{") {
			jsonLine = lines[i]
			break
		}
	}

	if jsonLine == "" {
		result.Success = false
		result.Error = "no JSON output from signing script"
		return result
	}

	var parsedResult struct {
		Success         bool   `json:"success"`
		KeysGenerated   bool   `json:"keys_generated"`
		KeypairMismatch bool   `json:"keypair_mismatch"`
		PackagesSigned  int    `json:"packages_signed"`
		AlreadySigned   int    `json:"already_signed"`
		PackagesFailed  int    `json:"packages_failed"`
		Error           string `json:"error"`
	}

	if err := json.Unmarshal([]byte(jsonLine), &parsedResult); err != nil {
		result.Success = false
		result.Error = fmt.Sprintf("failed to parse signing result: %v", err)
		return result
	}

	result.Success = parsedResult.Success
	result.KeysGenerated = parsedResult.KeysGenerated
	result.KeypairMismatch = parsedResult.KeypairMismatch
	result.PackagesSigned = parsedResult.PackagesSigned
	result.AlreadySigned = parsedResult.AlreadySigned
	result.PackagesFailed = parsedResult.PackagesFailed
	result.Error = parsedResult.Error

	return result
}

// ConsentConvergenceResult mirrors the structured report emitted by
// scripts/run_consent_convergence.py. Counters are denormalised so
// the reset CLI can render the summary without re-walking the
// per-record list. “Fatal“ distinguishes a crashed convergence
// service (the script itself blew up — render as warning) from a
// pass that found records but couldn't resolve all of them (render
// as warning with a different message).
type ConsentConvergenceResult struct {
	Fatal               bool
	Error               string
	TotalCandidates     int
	Processed           int
	Consented           int
	Declined            int
	Deferred            int
	Stalled             int
	Failed              int
	DurationSeconds     float64
	TimeBudgetExhausted bool
}

// runConsentConvergence shells into the api container to invoke the
// Python convergence script. Returns a structured result for the
// reset orchestrator. Pattern matches validateEcosystemState below.
func runConsentConvergence() ConsentConvergenceResult {
	result := ConsentConvergenceResult{}

	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1",
		"python", "/app/scripts/run_consent_convergence.py", "--json")
	outputBytes, err := cmd.CombinedOutput()
	outputStr := strings.TrimSpace(string(outputBytes))

	// Exit code 2 from the script = service crashed. Surface that
	// distinctly so the reset step renders it as a service-level
	// warning instead of a "some records stalled" warning.
	if exitErr, ok := err.(*exec.ExitError); ok {
		if exitErr.ExitCode() == 2 {
			result.Fatal = true
			result.Error = "convergence script crashed (exit 2); see stdout"
			// Fall through to parse JSON if present — script tries to
			// emit a {fatal: true, error: ...} line before exiting 2.
		}
		// Exit 1 = at least one stalled/failed record. That's a
		// soft warning, not a fatal. Parse the JSON below.
	} else if err != nil {
		// docker exec failed entirely.
		result.Fatal = true
		result.Error = fmt.Sprintf("docker exec failed: %v", err)
		return result
	}

	// Find the last JSON line on stdout (matches the validateEcosystemState pattern).
	lines := strings.Split(outputStr, "\n")
	var jsonLine string
	for i := len(lines) - 1; i >= 0; i-- {
		if strings.HasPrefix(strings.TrimSpace(lines[i]), "{") {
			jsonLine = strings.TrimSpace(lines[i])
			break
		}
	}
	if jsonLine == "" {
		if !result.Fatal {
			result.Fatal = true
			result.Error = "no JSON output from convergence script"
		}
		return result
	}

	var parsed struct {
		Fatal               bool    `json:"fatal,omitempty"`
		Success             bool    `json:"success,omitempty"`
		Error               string  `json:"error,omitempty"`
		TotalCandidates     int     `json:"total_candidates"`
		Processed           int     `json:"processed"`
		Consented           int     `json:"consented"`
		Declined            int     `json:"declined"`
		Deferred            int     `json:"deferred"`
		Stalled             int     `json:"stalled"`
		Failed              int     `json:"failed"`
		DurationSeconds     float64 `json:"duration_seconds"`
		TimeBudgetExhausted bool    `json:"time_budget_exhausted"`
	}
	if err := json.Unmarshal([]byte(jsonLine), &parsed); err != nil {
		if !result.Fatal {
			result.Fatal = true
			result.Error = fmt.Sprintf("failed to parse convergence report: %v", err)
		}
		return result
	}

	if parsed.Fatal {
		result.Fatal = true
		result.Error = parsed.Error
		return result
	}

	result.TotalCandidates = parsed.TotalCandidates
	result.Processed = parsed.Processed
	result.Consented = parsed.Consented
	result.Declined = parsed.Declined
	result.Deferred = parsed.Deferred
	result.Stalled = parsed.Stalled
	result.Failed = parsed.Failed
	result.DurationSeconds = parsed.DurationSeconds
	result.TimeBudgetExhausted = parsed.TimeBudgetExhausted
	return result
}

// EcosystemValidationResult holds the result of post-seed ecosystem validation
type EcosystemValidationResult struct {
	Success             bool
	EcosystemsActivated int
	ActiveEcosystems    int
	GracePeriodSet      bool
	GracePeriodMinutes  int
	Error               string
}

// validateEcosystemState ensures all ecosystems are active and sets the degradation grace period
func validateEcosystemState() EcosystemValidationResult {
	result := EcosystemValidationResult{}

	validationScript := `
import json
from datetime import datetime, timezone, timedelta

from modules.database import SessionLocal
from modules.models import Ecosystem
from modules.services.threshold_monitor_service import (
    set_degradation_grace_period,
    DEGRADATION_GRACE_PERIOD_MINUTES,
    GRACE_PERIOD_SETTING_KEY,
)
from modules.constants import ADMIN_ECOSYSTEM_ID

db = SessionLocal()
try:
    result = {
        "success": True,
        "ecosystems_activated": 0,
        "active_ecosystems": 0,
        "grace_period_set": False,
        "grace_period_minutes": DEGRADATION_GRACE_PERIOD_MINUTES,
        "error": None,
    }

    # Step 1: Ensure all ecosystems are active
    inactive_ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == False).all()
    for eco in inactive_ecosystems:
        eco.is_active = True
        result["ecosystems_activated"] += 1
        print(f"Activated ecosystem: {eco.name} (slug: {eco.slug})")

    if inactive_ecosystems:
        db.commit()

    result["active_ecosystems"] = db.query(Ecosystem).filter(Ecosystem.is_active == True).count()

    # Step 2: Set degradation grace period
    grace_success = set_degradation_grace_period(db, minutes=DEGRADATION_GRACE_PERIOD_MINUTES)
    result["grace_period_set"] = grace_success

    if not grace_success:
        result["error"] = "Failed to set grace period"
        result["success"] = False

    # Step 3: Verify grace period was set
    admin_eco = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    if admin_eco and admin_eco.settings:
        grace_end = admin_eco.settings.get(GRACE_PERIOD_SETTING_KEY)
        if grace_end:
            print(f"Grace period verified: ends at {grace_end}")
        else:
            print("WARNING: Grace period not found in admin ecosystem settings")
            if result["success"]:
                result["error"] = "Grace period not persisted"
                result["success"] = False

    print(json.dumps(result))

except Exception as e:
    print(json.dumps({
        "success": False,
        "ecosystems_activated": 0,
        "active_ecosystems": 0,
        "grace_period_set": False,
        "grace_period_minutes": 30,
        "error": str(e),
    }))
finally:
    db.close()
`

	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1",
		"python", "-c", validationScript)

	outputBytes, err := cmd.CombinedOutput()
	if err != nil {
		result.Success = false
		result.Error = fmt.Sprintf("validation script failed: %v", err)
		return result
	}

	// Parse JSON output from the last line
	outputStr := strings.TrimSpace(string(outputBytes))
	lines := strings.Split(outputStr, "\n")

	// Find the JSON line (last line that starts with {)
	var jsonLine string
	for i := len(lines) - 1; i >= 0; i-- {
		if strings.HasPrefix(strings.TrimSpace(lines[i]), "{") {
			jsonLine = lines[i]
			break
		}
	}

	if jsonLine == "" {
		result.Success = false
		result.Error = "no JSON output from validation script"
		return result
	}

	var parsedResult struct {
		Success             bool   `json:"success"`
		EcosystemsActivated int    `json:"ecosystems_activated"`
		ActiveEcosystems    int    `json:"active_ecosystems"`
		GracePeriodSet      bool   `json:"grace_period_set"`
		GracePeriodMinutes  int    `json:"grace_period_minutes"`
		Error               string `json:"error"`
	}

	if err := json.Unmarshal([]byte(jsonLine), &parsedResult); err != nil {
		result.Success = false
		result.Error = fmt.Sprintf("failed to parse validation result: %v", err)
		return result
	}

	result.Success = parsedResult.Success
	result.EcosystemsActivated = parsedResult.EcosystemsActivated
	result.ActiveEcosystems = parsedResult.ActiveEcosystems
	result.GracePeriodSet = parsedResult.GracePeriodSet
	result.GracePeriodMinutes = parsedResult.GracePeriodMinutes
	result.Error = parsedResult.Error

	return result
}

// writeResetArtifacts writes reset summary files to /app/logs/reset_results/<runID>/
// by calling the Python reset_artifacts.py script inside the container.
//
// Carries the full ResetResult through to Python so the artifact files can
// reflect everything the operator saw on screen — every step's status and
// duration, every warning with its flagged interpretation, the captured
// seed stdout (including any tracebacks), test and simulation breakdowns,
// and all 17 entity counts (not just the 8-field summary the legacy
// payload carried).
func writeResetArtifacts(
	runID string,
	resultData map[string]any,
	success bool,
	testResults map[string]any,
	seedOutput string,
	resetResult *ResetResult,
) error {
	// Build the artifact data structure
	artifactData := map[string]any{
		"run_id": runID,
		"mode":   "reset",
		"result": map[string]any{
			"success": success,
		},
	}

	// Merge in result data — pass through ALL fields so the Python writer
	// can render every count we collected, not the 8-field subset the
	// legacy payload carried.
	if resultData != nil {
		result := artifactData["result"].(map[string]any)

		// Per-entity counts. Older RESET_SUMMARY.md keys are preserved for
		// back-compat with anything that scrapes the file by name; the
		// full ``metrics`` block under ``result.metrics`` is the canonical
		// source going forward.
		if metrics, ok := resultData["metrics"].(map[string]any); ok {
			result["metrics"] = metrics
			result["ecosystems_created"] = metrics["ecosystems"]
			result["users_created"] = metrics["users"]
			result["agents_created"] = metrics["agents"]
			result["mcp_instances"] = metrics["mcp_servers"]
			result["mcp_tools_discovered"] = metrics["mcp_tools"]
			result["models_seeded"] = metrics["provider_models"]
			result["workflows_seeded"] = metrics["workflows"]
			result["scheduled_tasks_created"] = metrics["tasks"]
			result["social_rooms"] = metrics["social_rooms"]
			result["content"] = metrics["content"]
			result["documents"] = metrics["documents"]
			result["conversations"] = metrics["conversations"]
			result["messages"] = metrics["messages"]
			result["memories"] = metrics["memories"]
			result["jobs"] = metrics["jobs"]
			result["job_installs"] = metrics["job_installs"]
			result["rag_tasks"] = metrics["rag_tasks"]
		}

		// Carry through profile + flag context so the reader can reproduce
		// what was asked of this run.
		for _, key := range []string{
			"profile",
			"preserved_documents",
			"limited_documents",
			"skipped_branding",
			"health_check",
			"total_warnings",
			"total_errors",
			"mcp_servers_started",
			"mcp_servers_skipped",
			"agent_exercise_audit_enabled",
			"agent_exercise_audit_blocking",
			"llm_status",
			"simulation_results",
		} {
			if v, ok := resultData[key]; ok && v != nil {
				result[key] = v
			}
		}
	}

	// Add test results if available
	if testResults != nil {
		artifactData["verification_checks"] = map[string]bool{
			"tests_passed": testResults["suites_failed"].(int) == 0,
		}
		artifactData["verification_details"] = map[string]any{
			"tests_run":    testResults["suites_run"],
			"tests_passed": testResults["suites_passed"],
			"tests_failed": testResults["suites_failed"],
		}
	}

	// Steps + per-step durations + the captured seed stdout. Python uses
	// these to write ``steps.jsonl``, ``warnings.jsonl``, and
	// ``seed_output.log`` — everything an operator saw scroll past while
	// the reset ran is now persisted.
	if resetResult != nil {
		stepRecords := make([]map[string]any, 0, len(resetResult.Steps))
		for _, s := range resetResult.Steps {
			stepRecords = append(stepRecords, map[string]any{
				"name":        s.Name,
				"status":      s.Status,
				"message":     s.Message,
				"duration_ms": s.Duration.Milliseconds(),
			})
		}
		artifactData["steps"] = stepRecords
		artifactData["total_duration_ms"] = resetResult.TotalDuration.Milliseconds()
		artifactData["started_at_utc"] = resetResult.StartTime.UTC().Format(time.RFC3339)
		artifactData["finished_at_utc"] = resetResult.EndTime.UTC().Format(time.RFC3339)

		if resetResult.SimulationsRun {
			artifactData["simulations"] = map[string]any{
				"status":     resetResult.SimulationStatus,
				"pass_rate":  resetResult.SimulationPassRate,
				"categories": resetResult.SimulationCategories,
			}
		}
	}

	if strings.TrimSpace(seedOutput) != "" {
		artifactData["seed_output"] = seedOutput
	}

	// Serialize to JSON
	jsonData, err := json.Marshal(artifactData)
	if err != nil {
		return fmt.Errorf("failed to serialize artifact data: %w", err)
	}

	// Call the Python script via `docker exec` with JSON on stdin — it needs the
	// container for DB enrichment (live counts, consent breakdown, integrity
	// report). The api container can be mid-recreate at the very end of a long
	// reset; that's what dropped the artifacts on 2026-06-15, when the exec hit
	// the container while it was "not running". So wait for it to be running and
	// retry transient exec failures. (-W ignore suppresses Python warnings that
	// would corrupt the JSON on stdout.)
	var outputBytes []byte
	var execErr error
	for attempt := 0; attempt < 3; attempt++ {
		if attempt > 0 {
			time.Sleep(2 * time.Second)
		}
		if !isContainerRunning("laborforge-dev-api-1") {
			execErr = fmt.Errorf("container laborforge-dev-api-1 is not running")
			continue
		}
		cmd := executil.Command("docker", "exec", "-i", "laborforge-dev-api-1",
			"python", "-W", "ignore", "-m", "scripts.reset.reset_artifacts")
		cmd.Stdin = bytes.NewReader(jsonData)
		outputBytes, execErr = cmd.CombinedOutput()
		if execErr == nil {
			break
		}
	}

	if execErr != nil {
		// The enriched (in-container) write failed. Don't lose the forensics:
		// the CLI runs on the host and logs/reset_results/ is bind-mounted into
		// the container, so write the raw payload directly to the host. It still
		// carries seed_output + steps + warnings — the post-mortem essentials —
		// and only misses the DB enrichment.
		if rawPath, rawErr := writeRawResetArtifactFallback(runID, jsonData); rawErr == nil {
			output.PrintWarning(fmt.Sprintf(
				"Enriched reset artifacts unavailable (%v); wrote raw payload host-side: %s",
				execErr, rawPath))
			return nil
		} else {
			return fmt.Errorf(
				"failed to write reset artifacts: %w (output: %s); host-side fallback also failed: %v",
				execErr, string(outputBytes), rawErr)
		}
	}

	// Parse the response
	var response struct {
		Success bool   `json:"success"`
		RunDir  string `json:"run_dir"`
		Error   string `json:"error"`
	}
	if err := json.Unmarshal(outputBytes, &response); err != nil {
		return fmt.Errorf("failed to parse artifact response: %w (output: %s)", err, string(outputBytes))
	}

	if !response.Success {
		return fmt.Errorf("artifact write failed: %s", response.Error)
	}

	output.PrintInfo(fmt.Sprintf("Reset artifacts written to %s", response.RunDir))
	return nil
}

// writeRawResetArtifactFallback persists the raw artifact payload to the host at
// logs/reset_results/<runID>/reset_input.json when the in-container
// (DB-enriched) writer can't run — e.g. the api container is mid-recreate at the
// end of a long reset. logs/reset_results/ is bind-mounted into the api
// container, so the rich writer (when it does run) lands its files in the same
// directory; this fallback guarantees the seed_output / steps / warnings survive
// regardless. Returns the path written.
func writeRawResetArtifactFallback(runID string, jsonData []byte) (string, error) {
	root := findRepoRoot()
	if root == "" {
		return "", fmt.Errorf("could not locate repo root for host-side artifact write")
	}
	dir := filepath.Join(root, "logs", "reset_results", runID)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return "", fmt.Errorf("mkdir %s: %w", dir, err)
	}
	path := filepath.Join(dir, "reset_input.json")
	if err := os.WriteFile(path, jsonData, 0o644); err != nil {
		return "", fmt.Errorf("write %s: %w", path, err)
	}
	return path, nil
}

// ---------------------------------------------------------------------------
// Tenant-state snapshot / restore helpers (Step 0 / Step 7b)
// ---------------------------------------------------------------------------

// runTenantStateSnapshot invokes scripts/snapshot/snapshot_all_tenants.py
// inside the running api container. Returns the path that the script
// wrote (printed as the last stdout line by design).
func runTenantStateSnapshot(opts *ResetOptions) (string, error) {
	dockerArgs := []string{"exec",
		"-e", "PYTHONUNBUFFERED=1",
		// Keep the default imports/snapshots/<timestamp>/ path — we
		// parse the last stdout line to know exactly which subdir
		// got written.
		"laborforge-dev-api-1",
		"python", "-u", "scripts/snapshot/snapshot_all_tenants.py",
	}
	cmd := executil.Command("docker", dockerArgs...)
	var stdout, stderr bytes.Buffer
	if opts.Verbose {
		cmd.Stdout = io.MultiWriter(&stdout, os.Stdout)
		cmd.Stderr = io.MultiWriter(&stderr, os.Stderr)
	} else {
		cmd.Stdout = &stdout
		cmd.Stderr = &stderr
	}
	if err := cmd.Run(); err != nil {
		return "", fmt.Errorf("snapshot script failed: %w (stderr: %s)", err, stderr.String())
	}
	// The script prints the output directory as its last stdout line.
	// Everything else goes through logging (which libpq routes to
	// stderr in our setup).
	lines := strings.Split(strings.TrimSpace(stdout.String()), "\n")
	if len(lines) == 0 {
		return "", fmt.Errorf("snapshot script produced no output")
	}
	path := strings.TrimSpace(lines[len(lines)-1])
	if path == "" {
		return "", fmt.Errorf("snapshot script produced empty output path")
	}
	return path, nil
}

// runTenantStateRestore invokes scripts/snapshot/restore_all_tenants.py
// with SNAPSHOT_INPUT_DIR pointing at the directory the snapshot step
// wrote. Restore mode is idempotent, so rows the seeder just inserted
// are left alone and only gap-entity state gets re-pinned.
func runTenantStateRestore(opts *ResetOptions, snapshotPath string) error {
	dockerArgs := []string{"exec",
		"-e", "PYTHONUNBUFFERED=1",
		"-e", fmt.Sprintf("SNAPSHOT_INPUT_DIR=%s", snapshotPath),
		"-e", "SNAPSHOT_MODE=restore",
		"laborforge-dev-api-1",
		"python", "-u", "scripts/snapshot/restore_all_tenants.py",
	}
	cmd := executil.Command("docker", dockerArgs...)
	var stdout, stderr bytes.Buffer
	if opts.Verbose {
		cmd.Stdout = io.MultiWriter(&stdout, os.Stdout)
		cmd.Stderr = io.MultiWriter(&stderr, os.Stderr)
	} else {
		cmd.Stdout = &stdout
		cmd.Stderr = &stderr
	}
	if err := cmd.Run(); err != nil {
		return fmt.Errorf("restore script failed: %w (stderr: %s)", err, stderr.String())
	}
	return nil
}
