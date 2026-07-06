package lifecycle

import (
	"bytes"
	"encoding/json"
	"fmt"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/output"
	"github.com/laborforge/cli/internal/tools"
)

// RecoveryTool retries failed LLM-dependent seeding tasks
type RecoveryTool struct{}

func (t *RecoveryTool) Name() string { return "seed_recovery" }

func (t *RecoveryTool) Description() string {
	return "Retry LLM-dependent seeding tasks that were skipped due to credit exhaustion or provider errors"
}

func (t *RecoveryTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"branding_only": map[string]any{
				"type":        "boolean",
				"description": "Only retry ecosystem branding generation",
				"default":     false,
			},
			"avatars_only": map[string]any{
				"type":        "boolean",
				"description": "Only retry agent avatar generation",
				"default":     false,
			},
			"bootstrap_only": map[string]any{
				"type":        "boolean",
				"description": "Only retry bootstrap conversations",
				"default":     false,
			},
			"force_check": map[string]any{
				"type":        "boolean",
				"description": "Force a provider health check before retrying",
				"default":     true,
			},
			"verbose": map[string]any{
				"type":        "boolean",
				"description": "Show detailed output",
				"default":     false,
			},
		},
	}
}

func (t *RecoveryTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryLifecycle,
		RequiresDocker: true,
		RequiresAPI:    true,
	}
}

// RecoveryState represents the state saved after a failed seed
type RecoveryState struct {
	RunID            string              `json:"run_id"`
	CreatedAt        string              `json:"created_at"`
	LLMAvailable     bool                `json:"llm_available"`
	LLMReason        string              `json:"llm_reason"`
	LLMProvider      string              `json:"llm_provider"`
	SkippedSteps     []map[string]string `json:"skipped_steps"`
	RecoveryCommands []string            `json:"recovery_commands"`
}

func (t *RecoveryTool) Execute(args map[string]any) (*tools.Result, error) {
	brandingOnly, _ := args["branding_only"].(bool)
	avatarsOnly, _ := args["avatars_only"].(bool)
	bootstrapOnly, _ := args["bootstrap_only"].(bool)
	forceCheck, _ := args["force_check"].(bool)
	verbose, _ := args["verbose"].(bool)

	// If no specific flags, default to force_check = true
	if !brandingOnly && !avatarsOnly && !bootstrapOnly {
		forceCheck = true
	}

	// Initialize progress tracker
	progress := output.NewResetProgress()
	totalSteps := 3
	progress.SetTotalSteps(totalSteps)

	output.PrintHeader("LLM RECOVERY")

	// Step 1: Check for recovery state
	progress.StartStep("Checking recovery state")
	stepStart := time.Now()

	recoveryState, err := t.loadRecoveryState()
	if err != nil {
		progress.CompleteStep("error", "No recovery state found", time.Since(stepStart))
		return &tools.Result{
			Success: false,
			Error:   "No recovery state found. Run a full reset first, or use specific flags like --branding-only",
		}, nil
	}

	if len(recoveryState.SkippedSteps) == 0 {
		progress.CompleteStep("success", "No skipped steps to recover", time.Since(stepStart))
		return &tools.Result{
			Success: true,
			Message: "No skipped steps to recover from previous seed run",
		}, nil
	}

	// Summarize skipped steps
	skippedTypes := make(map[string]int)
	for _, step := range recoveryState.SkippedSteps {
		stepType := step["step_type"]
		skippedTypes[stepType]++
	}

	progress.AddSubStep(fmt.Sprintf("Found %d skipped steps from run %s", len(recoveryState.SkippedSteps), recoveryState.RunID))
	for stepType, count := range skippedTypes {
		progress.AddSubStep(fmt.Sprintf("  %s: %d", stepType, count))
	}
	progress.CompleteStep("success", fmt.Sprintf("Found %d skipped steps", len(recoveryState.SkippedSteps)), time.Since(stepStart))

	// Step 2: Check LLM availability
	progress.StartStep("Checking LLM availability")
	stepStart = time.Now()

	llmStatus, err := t.checkLLMAvailability(forceCheck)
	if err != nil {
		progress.CompleteStep("warning", "Could not check LLM availability", time.Since(stepStart))
		// Continue anyway - let the actual operations determine if LLM works
	} else if !llmStatus.LLMAvailable {
		progress.CompleteStep("error", formatLLMStatus(llmStatus), time.Since(stepStart))
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("LLM still unavailable: %s. Fix the issue before retrying.", llmStatus.LLMReason),
			Data: map[string]any{
				"llm_status": llmStatus,
			},
		}, nil
	} else {
		progress.CompleteStep("success", fmt.Sprintf("LLM available via %s", llmStatus.LLMProvider), time.Since(stepStart))
	}

	// Step 3: Run recovery operations
	progress.StartStep("Running recovery operations")
	stepStart = time.Now()

	results := make(map[string]any)
	var recoveryErrors []string

	// Determine which steps to run
	runBranding := !avatarsOnly && !bootstrapOnly
	runAvatars := !brandingOnly && !bootstrapOnly
	runBootstrap := !brandingOnly && !avatarsOnly

	// If specific flags are set, override
	if brandingOnly {
		runBranding = true
		runAvatars = false
		runBootstrap = false
	}
	if avatarsOnly {
		runBranding = false
		runAvatars = true
		runBootstrap = false
	}
	if bootstrapOnly {
		runBranding = false
		runAvatars = false
		runBootstrap = true
	}

	// Run branding recovery
	if runBranding && (skippedTypes["branding"] > 0 || brandingOnly) {
		progress.AddSubStep("Generating ecosystem branding...")
		if err := t.runBrandingRecovery(verbose); err != nil {
			recoveryErrors = append(recoveryErrors, fmt.Sprintf("branding: %s", err.Error()))
			results["branding"] = "failed"
		} else {
			results["branding"] = "success"
		}
	}

	// Run avatar recovery
	if runAvatars && (skippedTypes["avatar"] > 0 || avatarsOnly) {
		progress.AddSubStep("Generating agent avatars...")
		if err := t.runAvatarRecovery(verbose); err != nil {
			recoveryErrors = append(recoveryErrors, fmt.Sprintf("avatars: %s", err.Error()))
			results["avatars"] = "failed"
		} else {
			results["avatars"] = "success"
		}
	}

	// Run bootstrap recovery
	if runBootstrap && (skippedTypes["conversation"] > 0 || bootstrapOnly) {
		progress.AddSubStep("Creating bootstrap conversations...")
		if err := t.runBootstrapRecovery(verbose); err != nil {
			recoveryErrors = append(recoveryErrors, fmt.Sprintf("bootstrap: %s", err.Error()))
			results["bootstrap"] = "failed"
		} else {
			results["bootstrap"] = "success"
		}
	}

	if len(recoveryErrors) > 0 {
		progress.CompleteStep("warning", fmt.Sprintf("Completed with %d errors", len(recoveryErrors)), time.Since(stepStart))
	} else {
		progress.CompleteStep("success", "All recovery operations complete", time.Since(stepStart))
	}

	// Print summary
	progress.PrintSummary()

	// Clear recovery state on success
	if len(recoveryErrors) == 0 {
		t.clearRecoveryState(recoveryState.RunID)
	}

	success := len(recoveryErrors) == 0
	message := "Recovery complete"
	if !success {
		message = fmt.Sprintf("Recovery completed with errors: %s", strings.Join(recoveryErrors, "; "))
	}

	return &tools.Result{
		Success: success,
		Message: message,
		Data: map[string]any{
			"original_run_id": recoveryState.RunID,
			"steps_recovered": len(recoveryState.SkippedSteps),
			"results":         results,
			"errors":          recoveryErrors,
		},
	}, nil
}

// loadRecoveryState finds and loads the most recent recovery state
func (t *RecoveryTool) loadRecoveryState() (*RecoveryState, error) {
	runID := findMostRecentRunID()
	if runID == "" {
		return nil, fmt.Errorf("no recovery state found")
	}

	recoveryJSON := readContainerFile(fmt.Sprintf("/app/logs/reset_results/%s/llm_recovery_state.json", runID))
	if recoveryJSON == "" {
		return nil, fmt.Errorf("recovery state file not found")
	}

	var state RecoveryState
	if err := json.Unmarshal([]byte(recoveryJSON), &state); err != nil {
		return nil, fmt.Errorf("failed to parse recovery state: %w", err)
	}

	return &state, nil
}

// LLMStatus represents LLM availability check result
type LLMStatus struct {
	LLMAvailable bool   `json:"llm_available"`
	LLMReason    string `json:"reason"`
	LLMProvider  string `json:"provider"`
	ErrorMessage string `json:"error_message"`
}

// checkLLMAvailability checks if LLM is now available
func (t *RecoveryTool) checkLLMAvailability(forceCheck bool) (*LLMStatus, error) {
	forceFlag := "False"
	if forceCheck {
		forceFlag = "True"
	}

	checkScript := fmt.Sprintf(`
import sys
sys.path.insert(0, '/app')
import json

try:
    from modules.database import SessionLocal
    from modules.services.seed_llm_availability_service import check_llm_for_seeding

    db = SessionLocal()
    try:
        status = check_llm_for_seeding(db, ecosystem_id=1, force_check=%s)
        result = status.to_dict()
        print("LLM_CHECK_RESULT:" + json.dumps(result))
    finally:
        db.close()
except Exception as e:
    print("LLM_CHECK_ERROR:" + str(e))
`, forceFlag)

	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1", "python", "-c", checkScript)
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr

	if err := cmd.Run(); err != nil {
		return nil, fmt.Errorf("failed to check LLM availability: %w", err)
	}

	output := stdout.String()
	for _, line := range strings.Split(output, "\n") {
		if strings.HasPrefix(line, "LLM_CHECK_RESULT:") {
			jsonStr := strings.TrimPrefix(line, "LLM_CHECK_RESULT:")
			var status LLMStatus
			if err := json.Unmarshal([]byte(jsonStr), &status); err != nil {
				return nil, fmt.Errorf("failed to parse LLM status: %w", err)
			}
			return &status, nil
		}
		if strings.HasPrefix(line, "LLM_CHECK_ERROR:") {
			return nil, fmt.Errorf("LLM check error: %s", strings.TrimPrefix(line, "LLM_CHECK_ERROR:"))
		}
	}

	return nil, fmt.Errorf("no LLM check result found in output")
}

// runBrandingRecovery runs ecosystem branding generation
func (t *RecoveryTool) runBrandingRecovery(verbose bool) error {
	script := `
import sys
sys.path.insert(0, '/app')
import asyncio

async def run():
    from modules.database import SessionLocal
    from modules.services.entity_image_service import EntityImageService
    from modules.models import Ecosystem

    db = SessionLocal()
    try:
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()
        for eco in ecosystems:
            service = EntityImageService(db, eco.id)
            # Generate logo if missing
            if not eco.logo_url:
                print(f"Generating logo for {eco.name}...")
                await service.generate_image("ecosystem", eco.id, "logo")
            # Generate cover if missing
            if not eco.cover_photo_url:
                print(f"Generating cover for {eco.name}...")
                await service.generate_image("ecosystem", eco.id, "cover_photo")
        db.commit()
        print("Branding recovery complete")
    finally:
        db.close()

asyncio.run(run())
`
	return t.runPythonScript(script, verbose)
}

// runAvatarRecovery runs agent avatar generation
func (t *RecoveryTool) runAvatarRecovery(verbose bool) error {
	script := `
import sys
sys.path.insert(0, '/app')
import asyncio

async def run():
    from modules.database import SessionLocal
    from modules.services.entity_image_service import EntityImageService
    from modules.models import Agent

    db = SessionLocal()
    try:
        agents = db.query(Agent).filter(Agent.enabled == True, Agent.avatar_url == None).all()
        print(f"Found {len(agents)} agents without avatars")
        for agent in agents:
            service = EntityImageService(db, agent.ecosystem_id)
            print(f"Generating avatar for {agent.slug}...")
            await service.generate_image("agent", agent.id, "avatar")
        db.commit()
        print("Avatar recovery complete")
    finally:
        db.close()

asyncio.run(run())
`
	return t.runPythonScript(script, verbose)
}

// runBootstrapRecovery runs bootstrap conversation creation
func (t *RecoveryTool) runBootstrapRecovery(verbose bool) error {
	script := `
import sys
sys.path.insert(0, '/app')

from modules.database import SessionLocal
from modules.seed_bootstrap_tasks import create_bootstrap_tasks

db = SessionLocal()
try:
    result = create_bootstrap_tasks(db)
    print(f"Bootstrap recovery complete: {result}")
finally:
    db.close()
`
	return t.runPythonScript(script, verbose)
}

// runPythonScript executes a Python script in the container
func (t *RecoveryTool) runPythonScript(script string, verbose bool) error {
	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1", "python", "-c", script)

	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr

	err := cmd.Run()

	if verbose {
		if stdout.Len() > 0 {
			fmt.Println(stdout.String())
		}
		if stderr.Len() > 0 {
			fmt.Println(stderr.String())
		}
	}

	return err
}

// clearRecoveryState removes the recovery state file after successful recovery
func (t *RecoveryTool) clearRecoveryState(runID string) {
	// Mark recovery as complete by renaming the file
	cmd := executil.Command("docker", "exec", "laborforge-dev-api-1",
		"mv",
		fmt.Sprintf("/app/logs/reset_results/%s/llm_recovery_state.json", runID),
		fmt.Sprintf("/app/logs/reset_results/%s/llm_recovery_state.recovered.json", runID))
	cmd.Run() // Ignore errors - this is just cleanup
}

// formatLLMStatus formats LLM status for display
func formatLLMStatus(status *LLMStatus) string {
	if status == nil {
		return "unknown"
	}
	if status.LLMAvailable {
		return fmt.Sprintf("available via %s", status.LLMProvider)
	}
	return fmt.Sprintf("unavailable: %s", status.LLMReason)
}
