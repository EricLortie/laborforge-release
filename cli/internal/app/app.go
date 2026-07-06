package app

import (
	"fmt"
	"os"
	"strings"

	tea "github.com/charmbracelet/bubbletea"
	"github.com/laborforge/cli/internal/config"
	"github.com/laborforge/cli/internal/llm"
	"github.com/laborforge/cli/internal/logging"
	"github.com/laborforge/cli/internal/persona"
	"github.com/laborforge/cli/internal/tools"
	"github.com/laborforge/cli/internal/tui"

	// Import tool packages to trigger auto-registration via init()
	_ "github.com/laborforge/cli/internal/tools/catalogtools"
	_ "github.com/laborforge/cli/internal/tools/cloud"
	_ "github.com/laborforge/cli/internal/tools/cloud/gcp"
	_ "github.com/laborforge/cli/internal/tools/config"
	_ "github.com/laborforge/cli/internal/tools/database"
	_ "github.com/laborforge/cli/internal/tools/degradation"
	_ "github.com/laborforge/cli/internal/tools/docker"
	_ "github.com/laborforge/cli/internal/tools/export"
	_ "github.com/laborforge/cli/internal/tools/federation"
	_ "github.com/laborforge/cli/internal/tools/healthtools"
	_ "github.com/laborforge/cli/internal/tools/installtools"
	_ "github.com/laborforge/cli/internal/tools/lifecycle"
	_ "github.com/laborforge/cli/internal/tools/packages"
	_ "github.com/laborforge/cli/internal/tools/passwordgate"
	_ "github.com/laborforge/cli/internal/tools/rebuildtools"
	_ "github.com/laborforge/cli/internal/tools/remoteops"
	_ "github.com/laborforge/cli/internal/tools/simulation"
	_ "github.com/laborforge/cli/internal/tools/skilltools"
	_ "github.com/laborforge/cli/internal/tools/system"
	_ "github.com/laborforge/cli/internal/tools/testtools"
	_ "github.com/laborforge/cli/internal/tools/workflow"
)

// Run starts the interactive TUI mode
func Run() (err error) {
	return RunWithContext("", "")
}

// RunWithContext starts the interactive TUI mode with optional initial context
// context: System context to include in all LLM requests (e.g., reset results)
// autoPrompt: A prompt to automatically send on startup
func RunWithContext(context, autoPrompt string) (err error) {
	log := logging.Default().WithField("component", "app")
	log.Debug("Starting chat mode")

	// Recover from panics and log them
	defer func() {
		if r := recover(); r != nil {
			log.Error("Chat mode panic", logging.Fields{"panic": fmt.Sprintf("%v", r)})
			err = fmt.Errorf("chat mode crashed: %v", r)
		}
	}()

	// Load configuration
	log.Debug("Loading configuration")
	cfg, err := config.Load()
	if err != nil {
		log.WithError(err).Error("Failed to load configuration")
		return fmt.Errorf("failed to load config: %w", err)
	}
	log.Debug("Configuration loaded", logging.Fields{
		"provider": cfg.LLM.Provider,
		"model":    cfg.LLM.Model,
		"api_port": cfg.Server.APIPort,
	})

	// Try to use LaborForge API first (uses platform's working LLM configuration)
	var llmClient llm.Client
	lfClient, lfErr := tryLaborForgeClient(log)
	if lfErr == nil {
		llmClient = lfClient
		log.Info("Using LaborForge API for chat", logging.Fields{"agent": "admin"})
	} else {
		log.Debug("LaborForge API not available, falling back to direct provider", logging.Fields{"error": lfErr.Error()})

		// Check if API key is configured (skip check for Ollama which doesn't need one)
		if cfg.LLM.Provider != "ollama" && cfg.LLM.APIKey == "" {
			log.Warn("LLM API key not configured", logging.Fields{"provider": cfg.LLM.Provider})
			fmt.Println("\n❌ Chat mode requires an LLM API key to be configured.")
			fmt.Println("")
			fmt.Println("To configure an API key, you have several options:")
			fmt.Println("")
			fmt.Println("  1. Run the setup wizard:")
			fmt.Println("     laborforge")
			fmt.Println("     Then select 'Reconfigure LLM' from the menu")
			fmt.Println("")
			fmt.Println("  2. Set an environment variable:")
			fmt.Printf("     export LABORFORGE_LLM_API_KEY=your-api-key\n")
			fmt.Println("")
			fmt.Println("  3. Or set a provider-specific key:")
			fmt.Println("     export OPENROUTER_API_KEY=sk-or-...")
			fmt.Println("     export ANTHROPIC_API_KEY=sk-ant-...")
			fmt.Println("     export OPENAI_API_KEY=sk-...")
			fmt.Println("")
			fmt.Printf("Current provider: %s\n", cfg.LLM.Provider)
			fmt.Println("")
			return fmt.Errorf("LLM API key not configured - run 'laborforge' to set up")
		}

		// Initialize direct LLM client
		log.Debug("Initializing LLM client", logging.Fields{"provider": cfg.LLM.Provider})
		llmClient, err = llm.NewClient(cfg.LLM)
		if err != nil {
			log.WithError(err).Error("Failed to initialize LLM client")
			// Provide helpful error message based on error type
			errMsg := err.Error()
			if strings.Contains(errMsg, "API key") {
				fmt.Println("\n❌ Failed to initialize LLM client: API key issue")
				fmt.Println("")
				fmt.Println("The API key may be invalid or expired. Please check:")
				fmt.Println("  - The key is correctly formatted for your provider")
				fmt.Println("  - The key hasn't expired or been revoked")
				fmt.Println("  - Your account has available credits/quota")
				fmt.Println("")
			}
			return fmt.Errorf("failed to initialize LLM client: %w", err)
		}
	}

	// Get global tool registry (tools auto-register via init())
	registry := tools.Global()
	toolCount := len(registry.List())
	log.Debug("Tool registry initialized", logging.Fields{"tool_count": toolCount})

	// Build model options
	var opts []tui.ModelOption
	if context != "" {
		opts = append(opts, tui.WithInitialContext(context))
	}
	if autoPrompt != "" {
		opts = append(opts, tui.WithAutoPrompt(autoPrompt))
	}

	// Offline path only: load Admin's persona from the bundled package
	// (`imports/packages/agents/admin/agent.yaml`) and pass it to the
	// TUI as the LLM system prompt. The online path already speaks to
	// Admin through the platform API with its full UnifiedPromptBuilder,
	// so we'd be re-pasting the same content if we did it for both.
	//
	// Load failure is non-fatal — the TUI falls back to a minimal
	// hardcoded Admin prompt in that case. The CLI still works, just
	// less in-character. Most likely cause: running outside a LaborForge
	// checkout, or a `LABORFORGE_ROOT` (alias `LABORFORGE_REPO_ROOT`)
	// env override pointing at the
	// wrong place.
	if _, isLF := llmClient.(*llm.LaborForgeClient); !isLF {
		cwd, _ := os.Getwd()
		if admin, err := persona.LoadAdmin(cwd); err == nil {
			opts = append(opts, tui.WithSystemPrompt(admin.BuildSystemPrompt(context)))
			log.Info("Loaded Admin persona for offline chat", logging.Fields{
				"source":             admin.SourcePath,
				"persona_chars":      len(admin.Persona),
				"instructions_chars": len(admin.Instructions),
			})
		} else {
			log.Debug("Could not load Admin persona; using fallback in TUI", logging.Fields{
				"error": err.Error(),
			})
		}
	}

	// Create and run TUI
	log.Info("Starting chat TUI", logging.Fields{
		"provider":    cfg.LLM.Provider,
		"model":       cfg.LLM.Model,
		"tool_count":  toolCount,
		"has_context": context != "",
	})
	model := tui.NewModel(cfg, llmClient, registry, opts...)
	p := tea.NewProgram(model, tea.WithAltScreen())

	_, err = p.Run()
	if err != nil {
		log.WithError(err).Error("TUI exited with error")
	} else {
		log.Debug("TUI exited normally")
	}
	return err
}

// Install performs a non-interactive installation
func Install(bundle, target string, skipConfirm bool) error {
	cfg, err := config.Load()
	if err != nil {
		return fmt.Errorf("failed to load config: %w", err)
	}

	registry := tools.Global()

	fmt.Printf("Installing LaborForge...\n")
	fmt.Printf("  Bundle: %s\n", bundle)
	fmt.Printf("  Target: %s\n", target)

	// Check prerequisites
	fmt.Println("\nChecking prerequisites...")
	result, err := registry.Execute("check_prerequisites", map[string]any{
		"target": target,
	})
	if err != nil {
		return fmt.Errorf("prerequisite check failed: %w", err)
	}
	if !result.Success {
		return fmt.Errorf("prerequisites not met: %s", result.Error)
	}
	fmt.Println("✓ Prerequisites met")

	// Run installation based on target
	switch target {
	case "docker":
		return installDocker(registry, bundle, cfg)
	case "kubernetes":
		return installKubernetes(registry, bundle, cfg)
	default:
		return fmt.Errorf("unsupported target: %s", target)
	}
}

func installDocker(registry *tools.Registry, bundle string, cfg *config.Config) error {
	fmt.Println("\nPulling Docker images...")
	if err := runStepTool(registry, "docker_pull", map[string]any{
		"bundle": bundle,
	}, "pull images"); err != nil {
		return err
	}

	fmt.Println("Starting containers...")
	if err := runStepTool(registry, "docker_compose_up", map[string]any{
		"detach": true,
	}, "start containers"); err != nil {
		return err
	}

	fmt.Println("Running database migrations...")
	if err := runStepTool(registry, "db_migrate", nil, "run migrations"); err != nil {
		return err
	}

	fmt.Println("Seeding database...")
	if err := runStepTool(registry, "db_seed", map[string]any{
		"bundle": bundle,
	}, "seed database"); err != nil {
		return err
	}

	fmt.Println("\n✓ Installation complete!")
	fmt.Println("\n  URL:   http://localhost:17003")
	fmt.Println("  API:   http://localhost:17000")
	fmt.Println("\n  Sign in (local dev — there is no password login):")
	fmt.Println("    • \"Superadmin access\" button in the LaborForge Console (dev-only bypass)")
	fmt.Println("    • Magic link: request it on the sign-in page, then open the email")
	fmt.Println("      in Mailpit at http://localhost:17026")

	return nil
}

// runStepTool is the canonical "install / reset step" pattern: execute
// a tool, print its Message on success, return a wrapped error on
// failure that includes both the transport-level err and the
// tool-reported Error so the operator sees the actual cause.  Replaces
// the scattered “registry.Execute + if err != nil || !result.Success“
// blocks that previously dropped both “result.Message“ (no
// confirmation / "already at head" info on success) and
// “result.Error“ (the err=nil branch surfaced “failed to X: <nil>“
// instead of the tool's own diagnostic).
//
// Use “registry.Execute“ directly when you need the raw Result for
// branching logic; this is for "abort or continue" step chains.
func runStepTool(registry *tools.Registry, name string, args map[string]any, label string) error {
	result, err := registry.Execute(name, args)
	if err != nil {
		return fmt.Errorf("%s: %w", label, err)
	}
	if !result.Success {
		if result.Error != "" {
			return fmt.Errorf("%s: %s", label, result.Error)
		}
		return fmt.Errorf("%s failed", label)
	}
	if result.Message != "" {
		fmt.Println(result.Message)
	}
	return nil
}

func installKubernetes(registry *tools.Registry, bundle string, cfg *config.Config) error {
	// TODO: Implement Kubernetes installation
	return fmt.Errorf("kubernetes installation not yet implemented")
}

// InstallLocal performs a local installation with custom compose files
func InstallLocal(bundle string, composeFiles []string) error {
	cfg, err := config.Load()
	if err != nil {
		return fmt.Errorf("failed to load config: %w", err)
	}

	registry := tools.Global()

	fmt.Printf("Installing LaborForge (local mode)...\n")
	fmt.Printf("  Bundle:  %s\n", bundle)
	fmt.Printf("  Compose: %v\n", composeFiles)

	// Check prerequisites
	fmt.Println("\nChecking prerequisites...")
	result, err := registry.Execute("check_prerequisites", map[string]any{
		"target": "docker",
	})
	if err != nil {
		return fmt.Errorf("prerequisite check failed: %w", err)
	}
	if !result.Success {
		return fmt.Errorf("prerequisites not met: %s", result.Error)
	}
	fmt.Println("  Prerequisites met")

	// Pull images
	fmt.Println("\nPulling Docker images...")
	if err := runStepTool(registry, "docker_pull", map[string]any{
		"bundle": bundle,
	}, "pull images"); err != nil {
		return err
	}

	// Start containers with custom compose files
	fmt.Println("Starting containers...")
	if err := runStepTool(registry, "docker_compose_up", map[string]any{
		"detach":        true,
		"compose_files": composeFiles,
	}, "start containers"); err != nil {
		return err
	}

	// Wait for API to be ready — non-fatal: if it doesn't come up in
	// time we still try the migrations / seed and let the operator
	// catch the failure there.
	fmt.Println("Waiting for services to start...")
	if waitResult, waitErr := registry.Execute("health_check_wait", map[string]any{
		"timeout_seconds": 120,
	}); waitErr != nil || (waitResult != nil && !waitResult.Success) {
		fmt.Println("  Services may still be starting...")
	}

	// Run database migrations
	fmt.Println("Running database migrations...")
	if err := runStepTool(registry, "db_migrate", nil, "run migrations"); err != nil {
		return err
	}

	// Seed database with minimal profile for local
	fmt.Println("Seeding database...")
	if err := runStepTool(registry, "db_seed", map[string]any{
		"bundle": bundle,
	}, "seed database"); err != nil {
		return err
	}

	// Display success
	fmt.Println("\n" + strings.Repeat("─", 50))
	fmt.Println("Installation complete!")
	fmt.Println(strings.Repeat("─", 50))
	fmt.Println()
	fmt.Println("  Frontend:  http://localhost:17003")
	fmt.Println("  API:       http://localhost:17000")
	fmt.Println("  Sign in:   \"Superadmin access\" in the LaborForge Console (dev-only),")
	fmt.Println("             or magic link — open the email in Mailpit at")
	fmt.Println("             http://localhost:17026")
	fmt.Println()

	// Show Ollama tip if configured
	if cfg.LLM.Provider == "ollama" {
		fmt.Println("  LLM:       Ollama (local)")
		if cfg.LLM.Model != "" {
			fmt.Printf("  Model:     %s\n", cfg.LLM.Model)
		}
		fmt.Println()
	}

	return nil
}

// Status shows the current status of LaborForge
func Status() error {
	registry := tools.Global()

	result, err := registry.Execute("status", nil)
	if err != nil {
		return err
	}

	if data, ok := result.Data.(map[string]any); ok {
		fmt.Println("LaborForge Status")
		fmt.Println("─────────────────")
		for k, v := range data {
			fmt.Printf("  %s: %v\n", k, v)
		}
	}

	return nil
}

// Logs shows logs from LaborForge services
func Logs(service string, follow bool) error {
	registry := tools.Global()

	_, err := registry.Execute("docker_logs", map[string]any{
		"service": service,
		"follow":  follow,
	})
	return err
}

// Stop stops LaborForge services
func Stop() error {
	registry := tools.Global()

	fmt.Println("Stopping LaborForge...")
	result, err := registry.Execute("docker_compose_down", nil)
	if err != nil || !result.Success {
		return fmt.Errorf("failed to stop: %v", err)
	}
	fmt.Println("✓ Stopped")
	return nil
}

// Start starts LaborForge services
func Start() error {
	registry := tools.Global()

	fmt.Println("Starting LaborForge...")
	result, err := registry.Execute("docker_compose_up", map[string]any{
		"detach": true,
	})
	if err != nil || !result.Success {
		return fmt.Errorf("failed to start: %v", err)
	}
	fmt.Println("✓ Started")
	fmt.Println("\n  URL: http://localhost:17003")
	return nil
}

// Upgrade upgrades LaborForge to a new version
func Upgrade(version string) error {
	// TODO: Implement upgrade
	return fmt.Errorf("upgrade not yet implemented")
}

// Backup creates a backup of LaborForge data
func Backup(output string) error {
	registry := tools.Global()

	fmt.Printf("Creating backup: %s\n", output)
	result, err := registry.Execute("db_backup", map[string]any{
		"output": output,
	})
	if err != nil || !result.Success {
		return fmt.Errorf("backup failed: %v", err)
	}
	fmt.Println("✓ Backup complete")
	return nil
}

// Uninstall removes LaborForge
func Uninstall() error {
	registry := tools.Global()

	fmt.Println("Uninstalling LaborForge...")

	// Stop containers
	_, _ = registry.Execute("docker_compose_down", map[string]any{
		"volumes": true,
	})

	fmt.Println("✓ Uninstalled")
	return nil
}

// Recover retries failed LLM-dependent seeding tasks
func Recover(brandingOnly, avatarsOnly, bootstrapOnly, forceCheck, verbose bool) error {
	registry := tools.Global()

	fmt.Println("Running seed recovery...")

	args := map[string]any{
		"branding_only":  brandingOnly,
		"avatars_only":   avatarsOnly,
		"bootstrap_only": bootstrapOnly,
		"force_check":    forceCheck,
		"verbose":        verbose,
	}

	result, err := registry.Execute("seed_recovery", args)
	if err != nil {
		return fmt.Errorf("recovery failed: %w", err)
	}

	if !result.Success {
		return fmt.Errorf("recovery failed: %s", result.Error)
	}

	fmt.Println("✓ Recovery complete")
	return nil
}

// ResetWithReview performs a reset and optionally launches a review session
func ResetWithReview(args map[string]any) error {
	registry := tools.Global()

	// Execute the reset tool
	result, err := registry.Execute("reset", args)
	if err != nil {
		return fmt.Errorf("reset failed: %w", err)
	}

	if !result.Success {
		return fmt.Errorf("reset failed: %s", result.Error)
	}

	// Check if review was requested
	// Agent initiates the conversation based on context (no hardcoded prompt)
	if data, ok := result.Data.(map[string]any); ok {
		if reviewRequested, _ := data["review_requested"].(bool); reviewRequested {
			context, _ := data["review_context"].(string)

			if context != "" {
				fmt.Println("\nStarting review session with AI assistant...")
				fmt.Println()

				// Pass empty prompt - agent will initiate based on context
				if err := RunWithContext(context, ""); err != nil {
					// Review session errors are not fatal
					fmt.Printf("Review session ended: %v\n", err)
				}
			}
		}
	}

	return nil
}

// tryLaborForgeClient attempts to connect to the LaborForge API and set up a client.
// Returns the client if the API is reachable, even if no agents are currently available.
// This allows agent switching via /switch command.
func tryLaborForgeClient(log logging.Logger) (*llm.LaborForgeClient, error) {
	// Create LaborForge client (uses public API by default)
	cfg := config.LLMConfig{Provider: "laborforge"}
	client, err := llm.NewLaborForgeClient(cfg)
	if err != nil {
		return nil, fmt.Errorf("failed to create client: %w", err)
	}

	// Quick health check first
	if !client.IsHealthy() {
		return nil, fmt.Errorf("stack not running")
	}

	// Try to list agents to verify API is available
	agents, err := client.ListAgents()
	if err != nil {
		return nil, fmt.Errorf("API not available: %w", err)
	}

	// Find the admin agent or any chat-capable agent
	var selectedAgent *llm.LaborForgeAgent
	for i := range agents {
		if agents[i].IsAvailable() {
			// Prefer admin agent
			if agents[i].Slug == "admin" {
				selectedAgent = &agents[i]
				break
			}
			// Otherwise take first available agent
			if selectedAgent == nil {
				selectedAgent = &agents[i]
			}
		}
	}

	// If no available agents, still return the client - user can /switch to try agents
	if selectedAgent == nil {
		log.Warn("No healthy agents available, but platform API is reachable", logging.Fields{
			"total_agents": len(agents),
		})
		return client, nil
	}

	// Set the agent
	client.SetAgent(selectedAgent.ID, selectedAgent.Slug)
	log.Debug("Selected platform agent for chat", logging.Fields{
		"agent_id":   selectedAgent.ID,
		"agent_slug": selectedAgent.Slug,
		"agent_name": selectedAgent.Name,
		"via":        "public_api",
	})

	return client, nil
}
