package cli

import (
	"bufio"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/app"
	"github.com/laborforge/cli/internal/config"
	"github.com/laborforge/cli/internal/llm"
	"github.com/laborforge/cli/internal/logging"
	"github.com/laborforge/cli/internal/tools"
	"github.com/laborforge/cli/internal/tools/computercontrol"
	"github.com/laborforge/cli/internal/tools/lifecycle"
	"github.com/laborforge/cli/internal/tui"
	"github.com/laborforge/cli/internal/ui"
)

// runMenuMode runs the menu-driven interface with landing page
func (c *CLI) runMenuMode() error {
	// Check if agent chat is available (LaborForge API running with agents)
	agentChatAvailable := c.checkAgentChatAvailable()

	for {
		// Show landing page
		landing := tui.NewLandingModelWithChatStatus(agentChatAvailable)
		p := tea.NewProgram(landing, tea.WithAltScreen())

		finalModel, err := p.Run()
		if err != nil {
			return err
		}

		m, ok := finalModel.(*tui.LandingModel)
		if !ok {
			return nil
		}

		selected := m.Selected()
		if selected == "" {
			return nil // User quit
		}

		// Handle landing page selection
		switch selected {
		case "launch":
			// Guided multi-environment installer.
			if err := c.runLauncher(); err != nil {
				fmt.Println(ui.ErrorMessage(fmt.Sprintf("Launcher error: %v", err)))
			}

		case "sync":
			// Guided sync & rebuild (switch branch, rebuild, migrate).
			if err := c.runSync(); err != nil {
				fmt.Println(ui.ErrorMessage(fmt.Sprintf("Sync error: %v", err)))
			}

		case "menu":
			// Show full menu
			if err := c.runFullMenu(); err != nil {
				if err.Error() == "exit" {
					return nil // Clean exit
				}
				return err
			}
			// runFullMenu returned nil - user went back to landing

		case "chat":
			// Handle chat based on availability
			c.handleChatSelection(agentChatAvailable)

		default:
			// Handle other actions (status, etc.)
			if done := c.handleMenuAction(selected); done {
				return nil
			}
		}
	}
}

// checkAgentChatAvailable checks if the LaborForge API is running and has
// at least one enabled agent. This runs before the TUI renders, so it MUST
// fail fast — we use a short-timeout direct probe rather than the shared
// LaborForgeClient (which inherits a 120s timeout intended for LLM streams).
// If the API is slow or unreachable, returning false simply falls back to
// launcher chat; we don't want to block the menu for two minutes.
func (c *CLI) checkAgentChatAvailable() bool {
	baseURL := os.Getenv("LABORFORGE_API_URL")
	if baseURL == "" {
		baseURL = "http://localhost:17000"
	}
	baseURL = strings.TrimSuffix(baseURL, "/")

	ecosystemID := os.Getenv("LABORFORGE_ECOSYSTEM_ID")
	if ecosystemID == "" {
		ecosystemID = "1"
	}

	usePublicAPI := os.Getenv("LABORFORGE_API_TOKEN") == ""
	path := "/api/agents"
	if usePublicAPI {
		path = "/api/public/agents?limit=20"
	}

	ctx, cancel := context.WithTimeout(context.Background(), 1500*time.Millisecond)
	defer cancel()

	req, err := http.NewRequestWithContext(ctx, "GET", baseURL+path, nil)
	if err != nil {
		return false
	}
	req.Header.Set("X-Ecosystem-ID", ecosystemID)
	if token := os.Getenv("LABORFORGE_API_TOKEN"); token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}

	client := &http.Client{Timeout: 1500 * time.Millisecond}
	resp, err := client.Do(req)
	if err != nil || resp.StatusCode != http.StatusOK {
		if resp != nil {
			resp.Body.Close()
		}
		return false
	}
	defer resp.Body.Close()

	// Public API returns paginated `{ results: [...] }`; authenticated returns a bare array.
	if usePublicAPI {
		var paginated struct {
			Results []llm.LaborForgeAgent `json:"results"`
		}
		if err := json.NewDecoder(resp.Body).Decode(&paginated); err != nil {
			return false
		}
		for _, agent := range paginated.Results {
			if agent.Enabled {
				return true
			}
		}
		return false
	}

	var agents []llm.LaborForgeAgent
	if err := json.NewDecoder(resp.Body).Decode(&agents); err != nil {
		return false
	}
	for _, agent := range agents {
		if agent.Enabled {
			return true
		}
	}
	return false
}

// handleChatSelection handles the Chat menu selection
func (c *CLI) handleChatSelection(agentChatAvailable bool) {
	if !agentChatAvailable {
		// Only launcher chat available - go directly to it
		logging.Info("Starting launcher chat mode")
		if err := app.Run(); err != nil {
			logging.Error("Chat mode error", logging.Fields{"error": err.Error()})
			fmt.Println(ui.ErrorMessage(fmt.Sprintf("Chat error: %v", err)))
			waitForKey()
		}
		return
	}

	// Both options available - show submenu
	for {
		submenu := tui.NewChatSubmenuModel()
		p := tea.NewProgram(submenu, tea.WithAltScreen())

		finalModel, err := p.Run()
		if err != nil {
			return
		}

		m, ok := finalModel.(*tui.ChatSubmenuModel)
		if !ok {
			return
		}

		selected := m.Selected()

		switch selected {
		case "agent-chat":
			c.runAgentChatSubmenu()
		case "launcher-chat":
			logging.Info("Starting launcher chat mode")
			if err := app.Run(); err != nil {
				logging.Error("Chat mode error", logging.Fields{"error": err.Error()})
				fmt.Println(ui.ErrorMessage(fmt.Sprintf("Chat error: %v", err)))
				waitForKey()
			}
			return
		case "back", "":
			return
		}
	}
}

// runFullMenu runs the full detailed menu
func (c *CLI) runFullMenu() error {
	for {
		menu := tui.NewMenuModel()
		p := tea.NewProgram(menu, tea.WithAltScreen())

		finalModel, err := p.Run()
		if err != nil {
			return err
		}

		m, ok := finalModel.(*tui.MenuModel)
		if !ok {
			return nil
		}

		selected := m.Selected()
		if selected == "" {
			// User pressed q/ctrl+c - go back to landing
			return nil
		}

		// Handle selected action
		done, exit := c.handleMenuActionEx(selected)
		if exit {
			// User selected exit - exit entire app
			return fmt.Errorf("exit")
		}
		if done {
			// User selected back-home - return to landing
			return nil
		}
	}
}

// runAgentChatSubmenu runs the agent chat submenu directly
func (c *CLI) runAgentChatSubmenu() {
	for {
		// Show agent selection first
		fmt.Println()
		c.runAgentList()
		fmt.Println()

		reader := bufio.NewReader(os.Stdin)
		fmt.Print("  Select action (list/select/chat/back): ")
		input, _ := reader.ReadString('\n')
		input = strings.TrimSpace(strings.ToLower(input))

		switch input {
		case "list", "l":
			c.runAgentList()
			waitForKey()
		case "select", "s":
			c.runAgentSelect()
			waitForKey()
		case "chat", "c":
			c.runAgentChat()
		case "back", "b", "":
			return
		default:
			fmt.Println("  Unknown command. Use: list, select, chat, or back")
			waitForKey()
		}
	}
}

// handleMenuActionEx processes menu selections with exit signal
// Returns (done, exit) - done=true means return to landing, exit=true means quit app
func (c *CLI) handleMenuActionEx(action string) (bool, bool) {
	switch action {
	case "exit":
		return false, true // Signal to exit entire app
	case "back-home":
		return true, false // Signal to return to landing
	default:
		done := c.handleMenuAction(action)
		return done, false
	}
}

// handleMenuAction processes menu selections, returns true if should exit
func (c *CLI) handleMenuAction(action string) bool {
	registry := tools.Global()

	switch action {
	case "chat":
		// Switch to chat mode
		logging.Info("Starting chat mode from menu")
		if err := app.Run(); err != nil {
			logging.Error("Chat mode crashed", logging.Fields{"error": err.Error()})
			fmt.Println(ui.ErrorMessage(fmt.Sprintf("Chat mode error: %v", err)))
			waitForKey()
		}
		return true

	case "status":
		c.runStatusQuick()
		waitForKey()

	case "doctor":
		c.runDoctor()
		waitForKey()

	case "start":
		c.runStart()
		waitForKey()

	case "stop":
		c.runStop()
		waitForKey()

	case "restart":
		c.runRestart()
		waitForKey()

	case "logs":
		c.runLogs()
		waitForKey()

	case "disk-usage":
		c.runDiskReport()
		waitForKey()

	case "disk-cleanup":
		c.runDiskCleanup()
		waitForKey()

	case "install-local":
		c.runLocalInstallMenu()
		waitForKey()

	case "install-minimal":
		c.runInstall("minimal")
		waitForKey()

	case "install-standard":
		c.runInstall("standard")
		waitForKey()

	case "install-full":
		c.runInstall("full")
		waitForKey()

	case "detect":
		c.runDetectMenu()
		waitForKey()

	case "help":
		c.showHelp()
		waitForKey()

	case "reconfigure":
		if err := c.runSetupWizard(); err != nil {
			fmt.Println(ui.ErrorMessage(err.Error()))
		}

	case "show-config":
		c.showConfiguration()
		waitForKey()

	// Cloud Operations
	case "gcp-vm-deploy":
		c.runToolInteractive("gcp_vm_deploy", []string{"project_id", "zone"})
		waitForKey()

	case "gcp-vm-manage":
		c.runToolInteractive("gcp_vm_manage", []string{"project_id", "zone", "instance_name", "action"})
		waitForKey()

	case "gcp-lb-setup":
		c.runToolInteractive("gcp_lb_setup", []string{"project_id", "zone", "instance_name", "domain"})
		waitForKey()

	case "gcp-lb-status":
		c.runToolInteractive("gcp_lb_status", []string{"project_id"})
		waitForKey()

	case "gcs-create-bucket":
		c.runToolInteractive("gcs_bucket_create", []string{"project_id", "bucket_name"})
		waitForKey()

	case "gcs-list-buckets":
		c.runToolInteractive("gcs_bucket_list", []string{"project_id"})
		waitForKey()

	case "gcp-set-secret":
		c.runProdSecretInteractive()
		waitForKey()

	// Health & Diagnostics
	case "health-quick":
		c.runTool(registry, "quick_health", nil)
		waitForKey()

	case "health-comprehensive":
		c.runTool(registry, "workflow_diagnostics", map[string]any{"mode": "comprehensive"})
		waitForKey()

	case "health-providers":
		c.runTool(registry, "provider_diagnostics", nil)
		waitForKey()

	case "health-integrity":
		c.runTool(registry, "health_check", map[string]any{"scope": "platform"})
		waitForKey()

	case "health-degradation":
		c.runTool(registry, "degradation_status", nil)
		waitForKey()

	case "health-recover":
		c.runTool(registry, "recover_all", nil)
		waitForKey()

	case "health-triage":
		c.runTool(registry, "remote_triage", nil)
		waitForKey()

	// Rebuild Containers
	case "rebuild-smart":
		c.runSmartRebuild()
		waitForKey()

	case "rebuild-full-cache":
		c.runFullRebuild(false)
		waitForKey()

	case "rebuild-full-no-cache":
		c.runFullRebuild(true)
		waitForKey()

	case "rebuild-specific":
		c.runRebuildSpecific()
		waitForKey()

	case "rebuild-plan":
		c.runTool(registry, "smart_rebuild_plan", nil)
		waitForKey()

	case "rebuild-status":
		c.runTool(registry, "smart_rebuild_status", nil)
		waitForKey()

	// Exports
	case "export-list":
		c.runTool(registry, "export_list", nil)
		waitForKey()

	case "export-download":
		c.runToolInteractive("export_download", []string{"export_name"})
		waitForKey()

	case "export-download-all":
		c.runTool(registry, "export_download_all", nil)
		waitForKey()

	case "export-cleanup":
		c.runTool(registry, "export_cleanup", nil)
		waitForKey()

	case "db-backup":
		c.runToolInteractive("db_backup", []string{"output"})
		waitForKey()

	// Workflows & Testing
	case "workflow-diagnostics":
		c.runTool(registry, "workflow_diagnostics", nil)
		waitForKey()

	case "workflow-containers":
		c.runTool(registry, "check_container", nil)
		waitForKey()

	case "workflow-mcp":
		c.runTool(registry, "mcp_diagnostics", nil)
		waitForKey()

	case "test-run":
		c.runToolInteractive("test_run", []string{"test_path"})
		waitForKey()

	case "test-list":
		c.runTool(registry, "test_list", nil)
		waitForKey()

	// Simulation & Testing (Unified)
	case "sim-run-all":
		c.runTool(registry, "simulation_run", map[string]any{"all": true, "save": true})
		waitForKey()

	case "sim-status":
		c.runTool(registry, "simulation_status", nil)
		waitForKey()

	case "sim-list":
		c.runTool(registry, "simulation_list", nil)
		waitForKey()

	case "sim-history":
		c.runTool(registry, "simulation_history", map[string]any{"limit": 10})
		waitForKey()

	case "sim-federation":
		c.runTool(registry, "simulation_run", map[string]any{"category": "federation", "save": true})
		waitForKey()

	case "sim-providers":
		c.runTool(registry, "simulation_run", map[string]any{"category": "providers", "save": true})
		waitForKey()

	case "sim-degradation":
		c.runTool(registry, "simulation_run", map[string]any{"category": "degradation", "save": true})
		waitForKey()

	case "sim-isolation":
		c.runTool(registry, "simulation_run", map[string]any{"category": "isolation", "save": true})
		waitForKey()

	case "sim-mcp":
		c.runTool(registry, "simulation_run", map[string]any{"category": "mcp", "save": true})
		waitForKey()

	case "sim-infrastructure":
		c.runTool(registry, "simulation_run", map[string]any{"category": "infrastructure", "save": true})
		waitForKey()

	case "sim-workflow":
		c.runTool(registry, "simulation_run", map[string]any{"category": "workflow", "save": true})
		waitForKey()

	case "sim-memory":
		c.runTool(registry, "simulation_run", map[string]any{"category": "memory", "save": true})
		waitForKey()

	case "sim-conversation":
		c.runTool(registry, "simulation_run", map[string]any{"category": "conversation", "save": true})
		waitForKey()

	case "sim-security":
		c.runTool(registry, "simulation_run", map[string]any{"category": "security", "save": true})
		waitForKey()

	case "sim-rag":
		c.runTool(registry, "simulation_run", map[string]any{"category": "rag", "save": true})
		waitForKey()

	case "sim-social":
		c.runTool(registry, "simulation_run", map[string]any{"category": "social", "save": true})
		waitForKey()

	// Remote Operations
	case "remote-status":
		c.runTool(registry, "remote_status", nil)
		waitForKey()

	case "remote-diagnostics":
		c.runTool(registry, "remote_diagnostics", nil)
		waitForKey()

	case "remote-analytics":
		c.runTool(registry, "remote_analytics", nil)
		waitForKey()

	case "remote-health":
		c.runTool(registry, "remote_health_probe", nil)
		waitForKey()

	case "remote-conversations":
		c.runTool(registry, "remote_conversations", nil)
		waitForKey()

	case "remote-mcp":
		c.runTool(registry, "remote_mcp", nil)
		waitForKey()

	// Profile Management
	case "profile-list":
		c.runTool(registry, "profile_list", nil)
		waitForKey()

	case "profile-create":
		c.runToolInteractive("profile_create", []string{"name", "target"})
		waitForKey()

	case "profile-switch":
		c.runToolInteractive("profile_switch", []string{"profile_id"})
		waitForKey()

	case "platform-state":
		c.runTool(registry, "platform_state", nil)
		waitForKey()

	// Database & Reset Operations
	case "reset-full":
		c.runResetFull()
		waitForKey()

	case "reset-dev":
		c.runResetDev()
		waitForKey()

	case "seed-only":
		c.runSeedOnly()
		waitForKey()

	case "db-migrate":
		// Menu invokes the safe variant -- interactive callers
		// almost always have workers + api running, which is
		// exactly the scenario where plain `upgrade` deadlocks on
		// ACCESS EXCLUSIVE locks (DROP/ALTER TABLE migrations).
		c.runTool(registry, "db_migrate", map[string]any{"action": "safe_upgrade"})
		waitForKey()

	case "db-status":
		c.runTool(registry, "db_migration_status", nil)
		waitForKey()

	// Package Security
	case "package-status":
		c.runTool(registry, "package_signing_status", nil)
		waitForKey()

	case "package-audit":
		c.runPackageAuditRecoverInteractive(false, true)
		waitForKey()

	case "package-recover-dry":
		c.runPackageAuditRecoverInteractive(true, true)
		waitForKey()

	case "package-recover":
		c.runPackageAuditRecoverInteractive(true, false)
		waitForKey()

	case "package-generate-keys":
		c.runPackageGenerateKeysInteractive()
		waitForKey()

	case "package-sign-all":
		c.runPackageSignAllInteractive()
		waitForKey()

	case "package-sign-manifest":
		c.runToolInteractive("package_sign_manifest", []string{"manifest_path"})
		waitForKey()

	case "package-verify-manifest":
		c.runToolInteractive("package_verify_manifest", []string{"manifest_path"})
		waitForKey()

	case "package-federation-keys":
		c.runTool(registry, "package_federation_keys", nil)
		waitForKey()

	case "package-verify-federated":
		c.runToolInteractive("package_verify_federated", []string{"manifest_path", "instance_id"})
		waitForKey()

	// Agent Chat
	case "agent-list":
		c.runAgentList()
		waitForKey()

	case "agent-select":
		c.runAgentSelect()
		waitForKey()

	case "agent-start-chat":
		c.runAgentChat()
		// Don't wait for key - chat mode handles its own exit

	// OpenClaw Management
	case "openclaw-status":
		c.runTool(registry, "openclaw_status", nil)
		waitForKey()

	case "openclaw-start":
		c.runTool(registry, "openclaw_start", map[string]any{"wait": true})
		waitForKey()

	case "openclaw-stop":
		c.runTool(registry, "openclaw_stop", nil)
		waitForKey()

	case "openclaw-seed":
		c.runTool(registry, "openclaw_seed", nil)
		waitForKey()

	// Skills Management
	case "skill-registries":
		c.runTool(registry, "skill_registries", nil)
		waitForKey()

	case "skill-search":
		c.runSkillSearch()
		waitForKey()

	case "skill-list":
		c.runTool(registry, "skill_list", nil)
		waitForKey()

	case "skill-sync-all":
		c.runSkillSyncAll()
		waitForKey()

	// Computer Control
	case "control-start":
		c.runComputerControlStart(false)

	case "control-start-bg":
		c.runComputerControlStart(true)

	case "control-status":
		c.runTool(registry, "control_status", nil)
		waitForKey()

	case "control-stop":
		c.runTool(registry, "stop_control", nil)
		waitForKey()
	}

	return false
}

// runTool executes a registered tool and displays the result
func (c *CLI) runTool(registry *tools.Registry, name string, args map[string]any) {
	fmt.Println(ui.SectionHeader(name))
	fmt.Println()

	result, err := registry.Execute(name, args)
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Tool error: %v", err)))
		return
	}

	if result.Success {
		if result.Message != "" {
			fmt.Println(result.Message)
		}
	} else {
		fmt.Println(ui.ErrorMessage(result.Error))
	}
}

func (c *CLI) runToolWithIndicator(registry *tools.Registry, name string, args map[string]any, activity string) (*tools.Result, error) {
	frames := ui.SpinnerFrames
	if len(frames) == 0 {
		frames = []string{"-"}
	}
	if strings.TrimSpace(activity) == "" {
		activity = "Working..."
	}

	type toolExecResult struct {
		result *tools.Result
		err    error
	}
	done := make(chan toolExecResult, 1)

	go func() {
		result, err := registry.Execute(name, args)
		done <- toolExecResult{result: result, err: err}
	}()

	ticker := time.NewTicker(100 * time.Millisecond)
	defer ticker.Stop()

	frameIdx := 0
	for {
		select {
		case exec := <-done:
			// Clear the spinner line before printing normal output.
			fmt.Print("\r\033[K")
			return exec.result, exec.err
		case <-ticker.C:
			fmt.Printf("\r%s %s", frames[frameIdx%len(frames)], activity)
			frameIdx++
		}
	}
}

// runToolInteractive prompts for required parameters then runs the tool
func (c *CLI) runToolInteractive(name string, requiredParams []string) {
	registry := tools.Global()
	fmt.Println(ui.SectionHeader(name))
	fmt.Println()

	args := make(map[string]any)
	reader := bufio.NewReader(os.Stdin)

	for _, param := range requiredParams {
		fmt.Printf("  %s: ", param)
		input, _ := reader.ReadString('\n')
		input = strings.TrimSpace(input)
		if input != "" {
			args[param] = input
		}
	}

	fmt.Println()
	c.runTool(registry, name, args)
}

func (c *CLI) runPackageAuditRecoverInteractive(recoverMode, dryRun bool) {
	registry := tools.Global()
	fmt.Println(ui.SectionHeader("Package Signature Audit"))
	fmt.Println()

	reader := bufio.NewReader(os.Stdin)

	if recoverMode && !dryRun {
		fmt.Print("  Recovery will modify manifests. Continue? (y/n): ")
		confirm, _ := reader.ReadString('\n')
		confirm = strings.TrimSpace(strings.ToLower(confirm))
		if confirm != "y" && confirm != "yes" {
			fmt.Println(ui.ErrorMessage("Recovery cancelled."))
			return
		}
	}

	fmt.Print("  Optional path prefix under imports/packages (Enter for all): ")
	pathPrefix, _ := reader.ReadString('\n')
	pathPrefix = strings.TrimSpace(pathPrefix)

	args := map[string]any{
		"recover": recoverMode,
		"dry_run": dryRun,
	}
	if pathPrefix != "" {
		args["path_prefix"] = pathPrefix
	}

	fmt.Println()
	activity := "Auditing package signatures..."
	if recoverMode {
		if dryRun {
			activity = "Previewing signature recovery..."
		} else {
			activity = "Recovering package signatures..."
		}
	}
	result, err := c.runToolWithIndicator(registry, "package_audit_recover", args, activity)
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Tool error: %v", err)))
		return
	}
	if result.Message != "" {
		fmt.Println(result.Message)
	}
	if !result.Success {
		// Non-success here means "action required" for signature health, not execution failure.
		fmt.Println(ui.WarningMessage("Audit completed: action required based on findings."))
	}
}

func (c *CLI) runPackageGenerateKeysInteractive() {
	registry := tools.Global()
	fmt.Println(ui.SectionHeader("Generate Package Signing Keys"))
	fmt.Println()

	reader := bufio.NewReader(os.Stdin)
	fmt.Print("  Overwrite existing keys if present? (y/n, default: no): ")
	confirm, _ := reader.ReadString('\n')
	confirm = strings.TrimSpace(strings.ToLower(confirm))
	force := confirm == "y" || confirm == "yes"

	fmt.Println()
	result, err := c.runToolWithIndicator(registry, "package_generate_keys", map[string]any{
		"force": force,
	}, "Generating signing keypair...")
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Tool error: %v", err)))
		return
	}
	if result.Success {
		if result.Message != "" {
			fmt.Println(result.Message)
		}
	} else {
		fmt.Println(ui.ErrorMessage(result.Error))
	}
}

func (c *CLI) runPackageSignAllInteractive() {
	registry := tools.Global()
	fmt.Println(ui.SectionHeader("Sign Package Manifests"))
	fmt.Println()

	reader := bufio.NewReader(os.Stdin)
	fmt.Print("  Dry run first? (y/n, default: yes): ")
	dryInput, _ := reader.ReadString('\n')
	dryInput = strings.TrimSpace(strings.ToLower(dryInput))
	dryRun := dryInput != "n" && dryInput != "no"

	fmt.Print("  Force re-sign already signed manifests? (y/n, default: no): ")
	forceInput, _ := reader.ReadString('\n')
	forceInput = strings.TrimSpace(strings.ToLower(forceInput))
	force := forceInput == "y" || forceInput == "yes"

	fmt.Println()
	result, err := c.runToolWithIndicator(registry, "package_sign_all", map[string]any{
		"dry_run": dryRun,
		"force":   force,
	}, "Signing manifests...")
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Tool error: %v", err)))
		return
	}
	if result.Success {
		if result.Message != "" {
			fmt.Println(result.Message)
		}
	} else {
		fmt.Println(ui.ErrorMessage(result.Error))
	}
}

// showHelp displays help information
func (c *CLI) showHelp() {
	fmt.Println(ui.SectionHeader("Help"))
	fmt.Println()
	fmt.Println("  LaborForge is a source-available autonomous AI ecosystem.")
	fmt.Println()
	fmt.Println(lipgloss.NewStyle().Foreground(ui.Primary).Bold(true).Render("  Getting Started"))
	fmt.Println("    1. Run 'System Check' to verify prerequisites")
	fmt.Println("    2. Choose 'Install LaborForge' and select a bundle")
	fmt.Println("    3. Use 'Manage Services' to control the platform")
	fmt.Println()
	fmt.Println(lipgloss.NewStyle().Foreground(ui.Primary).Bold(true).Render("  Resources"))
	fmt.Println("    Documentation: https://laborforge.io/docs")
	fmt.Println("    GitHub:        https://github.com/laborforge")
	fmt.Println("    Discord:       https://discord.gg/laborforge")
	fmt.Println()
}

// runResetInteractive runs the interactive reset menu
func (c *CLI) runResetInteractive() {
	// Launch the interactive reset menu
	resetMenu := tui.NewResetMenuModel()
	p := tea.NewProgram(resetMenu, tea.WithAltScreen())

	finalModel, err := p.Run()
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Menu error: %v", err)))
		return
	}

	m, ok := finalModel.(*tui.ResetMenuModel)
	if !ok || m.IsCancelled() {
		fmt.Println(ui.ErrorMessage("Reset cancelled."))
		return
	}

	if !m.IsConfirmed() {
		fmt.Println(ui.ErrorMessage("Reset not confirmed."))
		return
	}

	// Get the configured options
	opts := m.GetOptions()

	// Ask about review (post-menu question since it affects post-reset behavior)
	reader := bufio.NewReader(os.Stdin)
	fmt.Print("\n  Review results with AI assistant after reset? (y/n): ")
	reviewInput, _ := reader.ReadString('\n')
	reviewInput = strings.TrimSpace(strings.ToLower(reviewInput))
	review := reviewInput == "y" || reviewInput == "yes"
	opts.ReviewWithAgent = review

	// Execute the reset with configured options
	c.executeResetWithOptions(opts)
}

// executeResetWithOptions executes a reset with the given options. Returns true
// when the reset succeeded (false on tool error or a non-success result), so
// callers can show an accurate status before the alt-screen menu redraws.
// resetArgsFromOptions serializes ResetOptions into the reset tool's args dict.
// Non-toggle values (strings/slices) are listed explicitly; every boolean toggle
// is forwarded generically from ToToggleList so none can silently drop between
// the TUI/launcher and the reset tool's parsing. reset.go's buildOptionsFromArgs
// applies these back by key — ToToggleList is the single source of truth shared
// by both ends. This dict previously hand-listed ~13 of ~28 toggles, so launcher
// selections like skip_avatars and skip_scheduled_tasks never reached the seed
// (a "minimal" reset still generated paid avatars and a recurring job cadence).
func resetArgsFromOptions(opts *lifecycle.ResetOptions) map[string]any {
	args := map[string]any{
		"confirm":          true,
		"profile":          string(opts.Profile),
		"seeding_strategy": opts.SeedingStrategy,
		"review":           opts.ReviewWithAgent,
		"snapshot_first":   opts.SnapshotFirst,
		"ecosystems":       opts.EcosystemSlugs,
		"compose_profiles": opts.ComposeProfiles,
	}
	for _, t := range opts.ToToggleList() {
		args[t.Key] = t.Enabled
	}
	if opts.LocalTextModel != "" {
		args["text_model"] = opts.LocalTextModel
	}
	if opts.LocalVisionModel != "" {
		args["vision_model"] = opts.LocalVisionModel
	}
	if opts.LocalEmbedModel != "" {
		args["embed_model"] = opts.LocalEmbedModel
	}
	return args
}

func (c *CLI) executeResetWithOptions(opts *lifecycle.ResetOptions) bool {
	registry := tools.Global()

	result, err := registry.Execute("reset", resetArgsFromOptions(opts))

	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Reset error: %v", err)))
		return false
	}

	if !result.Success {
		fmt.Println(ui.ErrorMessage(result.Error))
		return false
	}

	// Handle review if requested
	if opts.ReviewWithAgent {
		if data, ok := result.Data.(map[string]any); ok {
			if context, _ := data["review_context"].(string); context != "" {
				fmt.Println("\nStarting review session...")
				if err := app.RunWithContext(context, ""); err != nil {
					fmt.Printf("Review session ended: %v\n", err)
				}
			}
		}
	}

	return true
}

// pauseForMenu holds the terminal after a long streamed operation (reset/deploy)
// so its output stays visible until the operator acknowledges. Without it the
// launcher returns straight to runMenuMode, which re-enters the alt-screen and
// redraws the menu over the result — which read as "the process vanished" even
// though the reset had finished (its output is on the primary buffer).
func (c *CLI) pauseForMenu() {
	fmt.Print("\n  Press Enter to return to the menu...")
	reader := bufio.NewReader(os.Stdin)
	_, _ = reader.ReadString('\n')
}

// runResetFull performs a full platform reset with the interactive menu
func (c *CLI) runResetFull() {
	c.runResetInteractive()
}

// runResetDev performs a dev reset - redirects to interactive menu
func (c *CLI) runResetDev() {
	// Use the interactive menu - it now supports all profiles including dev
	c.runResetInteractive()
}

// runSeedOnly re-seeds the database without wiping containers
func (c *CLI) runSeedOnly() {
	registry := tools.Global()
	fmt.Println(ui.SectionHeader("Seed Database"))
	fmt.Println()
	fmt.Println("  This will re-seed the database from YAML imports.")
	fmt.Println("  Existing data may be overwritten.")
	fmt.Println()

	reader := bufio.NewReader(os.Stdin)

	// Ask for bundle
	fmt.Println("  Select bundle:")
	fmt.Println("    1. minimal  - Admin ecosystem only")
	fmt.Println("    2. standard - Admin + main ecosystems (default)")
	fmt.Println("    3. full     - All ecosystems including extras")
	fmt.Print("  Choice (1-3): ")
	bundleInput, _ := reader.ReadString('\n')
	bundleInput = strings.TrimSpace(bundleInput)

	bundle := "standard"
	switch bundleInput {
	case "1":
		bundle = "minimal"
	case "3":
		bundle = "full"
	}

	// Confirm
	fmt.Print("\n  Continue with " + bundle + " bundle? (y/n): ")
	confirm, _ := reader.ReadString('\n')
	confirm = strings.TrimSpace(strings.ToLower(confirm))

	if confirm != "y" && confirm != "yes" {
		fmt.Println(ui.ErrorMessage("Seed cancelled."))
		return
	}

	fmt.Println()
	c.runTool(registry, "db_seed", map[string]any{
		"bundle":        bundle,
		"skip_branding": false,
	})
}

// runSmartRebuild performs an incremental rebuild based on changed files
func (c *CLI) runSmartRebuild() {
	registry := tools.Global()
	fmt.Println(ui.SectionHeader("Smart Rebuild"))
	fmt.Println()
	fmt.Println("  Analyzing changes to determine which services need rebuilding...")
	fmt.Println()

	// First show the plan
	planResult, err := registry.Execute("smart_rebuild_plan", nil)
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Failed to create rebuild plan: %v", err)))
		return
	}

	if !planResult.Success {
		fmt.Println(ui.ErrorMessage(planResult.Error))
		return
	}

	fmt.Println(planResult.Message)

	// Extract services to build from plan data
	var servicesToBuild []string
	if data, ok := planResult.Data.(map[string]any); ok {
		if plan, ok := data["plan"].(interface{ GetServicesToBuild() []string }); ok {
			servicesToBuild = plan.GetServicesToBuild()
		} else if buildCount, ok := data["build_count"].(int); ok && buildCount == 0 {
			fmt.Println("\n  No services need rebuilding.")
			return
		}
	}

	// Confirm
	reader := bufio.NewReader(os.Stdin)
	fmt.Print("\n  Proceed with smart rebuild? (y/n): ")
	input, _ := reader.ReadString('\n')
	input = strings.TrimSpace(strings.ToLower(input))

	if input != "y" && input != "yes" {
		fmt.Println(ui.ErrorMessage("Rebuild cancelled."))
		return
	}

	fmt.Println()

	// Execute rebuild (smart rebuild uses the plan internally)
	if len(servicesToBuild) > 0 {
		for _, service := range servicesToBuild {
			c.runTool(registry, "rebuild", map[string]any{
				"service":  service,
				"no_cache": false,
			})
		}
	} else {
		// Fallback to regular rebuild with cache
		c.runTool(registry, "rebuild", map[string]any{
			"no_cache": false,
		})
	}

	// Mark as deployed
	registry.Execute("smart_rebuild_mark_deployed", nil)
	fmt.Println("\n  Deployment state updated.")
}

// runFullRebuild performs a full rebuild of all services
func (c *CLI) runFullRebuild(noCache bool) {
	registry := tools.Global()

	cacheMode := "with cache"
	if noCache {
		cacheMode = "without cache (clean build)"
	}

	fmt.Println(ui.SectionHeader(fmt.Sprintf("Full Rebuild (%s)", cacheMode)))
	fmt.Println()
	fmt.Println("  This will rebuild ALL services including:")
	fmt.Println("    - Core: api, frontend, worker, worker-low, celery-beat")
	fmt.Println("    - Infrastructure: nginx, livekit-agents, voice")
	fmt.Println("    - All MCP servers (37 servers)")
	fmt.Println()
	fmt.Println("  After rebuilding, ALL containers will be started.")
	fmt.Println()

	if noCache {
		fmt.Println("  ⚠️  Building without cache will take significantly longer but ensures a clean build.")
		fmt.Println()
	}

	reader := bufio.NewReader(os.Stdin)
	fmt.Print("  Continue? (y/n): ")
	input, _ := reader.ReadString('\n')
	input = strings.TrimSpace(strings.ToLower(input))

	if input != "y" && input != "yes" {
		fmt.Println(ui.ErrorMessage("Rebuild cancelled."))
		return
	}

	fmt.Println()
	c.runTool(registry, "rebuild", map[string]any{
		"no_cache": noCache,
		"full":     true,
	})

	// Mark as deployed
	registry.Execute("smart_rebuild_mark_deployed", nil)
	fmt.Println("\n  Deployment state updated.")
}

// runRebuildSpecific prompts for a specific service and rebuilds it
func (c *CLI) runRebuildSpecific() {
	registry := tools.Global()
	fmt.Println(ui.SectionHeader("Rebuild Specific Container"))
	fmt.Println()
	fmt.Println("  Available services:")
	fmt.Println("    1. api       - FastAPI backend")
	fmt.Println("    2. frontend  - React frontend")
	fmt.Println("    3. worker    - Celery worker (default priority)")
	fmt.Println("    4. worker-low - Celery worker (low priority)")
	fmt.Println("    5. celery-beat - Celery beat scheduler")
	fmt.Println("    6. Cancel")
	fmt.Println()

	reader := bufio.NewReader(os.Stdin)
	fmt.Print("  Select service (1-6): ")
	input, _ := reader.ReadString('\n')
	input = strings.TrimSpace(input)

	var service string
	switch input {
	case "1":
		service = "api"
	case "2":
		service = "frontend"
	case "3":
		service = "worker"
	case "4":
		service = "worker-low"
	case "5":
		service = "celery-beat"
	case "6":
		fmt.Println(ui.ErrorMessage("Rebuild cancelled."))
		return
	default:
		fmt.Println(ui.ErrorMessage("Invalid selection."))
		return
	}

	// Ask about cache
	fmt.Print("\n  Use cache? (y/n, default: yes): ")
	cacheInput, _ := reader.ReadString('\n')
	cacheInput = strings.TrimSpace(strings.ToLower(cacheInput))
	noCache := cacheInput == "n" || cacheInput == "no"

	fmt.Println()
	fmt.Printf("  Rebuilding %s...\n\n", service)

	c.runTool(registry, "rebuild", map[string]any{
		"service":  service,
		"no_cache": noCache,
	})
}

// runSkillSearch performs an interactive skill search
func (c *CLI) runSkillSearch() {
	registry := tools.Global()
	fmt.Println(ui.SectionHeader("Search Skills"))
	fmt.Println()

	reader := bufio.NewReader(os.Stdin)

	// Get search query
	fmt.Print("  Search query: ")
	query, _ := reader.ReadString('\n')
	query = strings.TrimSpace(query)

	if query == "" {
		fmt.Println(ui.ErrorMessage("Search query required."))
		return
	}

	// Select registry
	fmt.Println()
	fmt.Println("  Select registry:")
	fmt.Println("    1. ClawHub (default)")
	fmt.Println("    2. MCP Registry")
	fmt.Print("  Choice (1-2): ")
	regInput, _ := reader.ReadString('\n')
	regInput = strings.TrimSpace(regInput)

	registrySlug := "clawhub"
	if regInput == "2" {
		registrySlug = "mcp-registry"
	}

	fmt.Println()

	// Execute search
	result, err := registry.Execute("skill_search", map[string]any{
		"query":    query,
		"registry": registrySlug,
		"limit":    float64(15),
	})

	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Search error: %v", err)))
		return
	}

	if !result.Success {
		fmt.Println(ui.ErrorMessage(result.Error))
		return
	}

	fmt.Println(result.Message)

	// Offer to preview/import
	if data, ok := result.Data.(map[string]any); ok {
		if results, ok := data["results"].([]interface{}); ok && len(results) > 0 {
			fmt.Println()
			fmt.Print("  Enter skill slug to preview (or press Enter to skip): ")
			slugInput, _ := reader.ReadString('\n')
			slugInput = strings.TrimSpace(slugInput)

			if slugInput != "" {
				c.runSkillPreviewAndImport(slugInput, registrySlug)
			}
		}
	}
}

// runSkillPreviewAndImport previews a skill and optionally imports it
func (c *CLI) runSkillPreviewAndImport(slug, registrySlug string) {
	registry := tools.Global()

	fmt.Println()
	fmt.Println(ui.SectionHeader("Skill Preview"))
	fmt.Println()

	// Execute preview
	result, err := registry.Execute("skill_preview", map[string]any{
		"slug":     slug,
		"registry": registrySlug,
	})

	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Preview error: %v", err)))
		return
	}

	if !result.Success {
		fmt.Println(ui.ErrorMessage(result.Error))
		return
	}

	fmt.Println(result.Message)

	// Check if already imported
	if data, ok := result.Data.(map[string]any); ok {
		if alreadyImported, _ := data["already_imported"].(bool); alreadyImported {
			return
		}
	}

	// Offer to import
	reader := bufio.NewReader(os.Stdin)
	fmt.Println()
	fmt.Print("  Import this skill? (y/n): ")
	importInput, _ := reader.ReadString('\n')
	importInput = strings.TrimSpace(strings.ToLower(importInput))

	if importInput != "y" && importInput != "yes" {
		return
	}

	// Select sync policy
	fmt.Println()
	fmt.Println("  Sync policy:")
	fmt.Println("    1. manual (default) - Sync manually")
	fmt.Println("    2. daily - Auto-sync daily")
	fmt.Println("    3. on_access - Sync when used")
	fmt.Print("  Choice (1-3): ")
	policyInput, _ := reader.ReadString('\n')
	policyInput = strings.TrimSpace(policyInput)

	syncPolicy := "manual"
	switch policyInput {
	case "2":
		syncPolicy = "daily"
	case "3":
		syncPolicy = "on_access"
	}

	fmt.Println()

	// Execute import
	importResult, err := registry.Execute("skill_import", map[string]any{
		"slug":        slug,
		"registry":    registrySlug,
		"sync_policy": syncPolicy,
	})

	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Import error: %v", err)))
		return
	}

	if importResult.Success {
		fmt.Println(importResult.Message)
	} else {
		fmt.Println(ui.ErrorMessage(importResult.Error))
	}
}

// runSkillSyncAll syncs all imported skills with their sources
func (c *CLI) runSkillSyncAll() {
	registry := tools.Global()
	fmt.Println(ui.SectionHeader("Sync All Skills"))
	fmt.Println()

	// First get the list of imported skills
	listResult, err := registry.Execute("skill_list", nil)
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Failed to list skills: %v", err)))
		return
	}

	if !listResult.Success {
		fmt.Println(ui.ErrorMessage(listResult.Error))
		return
	}

	// Extract skill IDs
	var skillIDs []int
	if data, ok := listResult.Data.(map[string]any); ok {
		if skills, ok := data["skills"].([]interface{}); ok {
			for _, s := range skills {
				if skill, ok := s.(map[string]interface{}); ok {
					if id, ok := skill["id"].(float64); ok {
						skillIDs = append(skillIDs, int(id))
					}
				}
			}
		}
	}

	if len(skillIDs) == 0 {
		fmt.Println("  No imported skills to sync.")
		return
	}

	fmt.Printf("  Syncing %d skills...\n\n", len(skillIDs))

	// Sync each skill
	synced := 0
	updated := 0
	failed := 0

	for _, id := range skillIDs {
		result, err := registry.Execute("skill_sync", map[string]any{
			"skill_id": float64(id),
		})

		if err != nil {
			failed++
			continue
		}

		if result.Success {
			synced++
			if data, ok := result.Data.(map[string]any); ok {
				if wasUpdated, _ := data["was_updated"].(bool); wasUpdated {
					updated++
				}
			}
		} else {
			failed++
		}
	}

	fmt.Printf("  Sync complete:\n")
	fmt.Printf("    - Synced: %d\n", synced)
	fmt.Printf("    - Updated: %d\n", updated)
	if failed > 0 {
		fmt.Printf("    - Failed: %d\n", failed)
	}
}

// =============================================================================
// Agent Chat Functions
// =============================================================================

// selectedAgentID stores the currently selected agent for chat
var selectedAgentID int
var selectedAgentSlug string
var selectedAgentName string

// runAgentList displays available agents from LaborForge
func (c *CLI) runAgentList() {
	fmt.Println(ui.SectionHeader("Available Agents"))
	fmt.Println()

	// Create LaborForge client
	cfg := config.LLMConfig{Provider: "laborforge"}
	client, err := llm.NewLaborForgeClient(cfg)
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Failed to connect: %v", err)))
		return
	}

	agents, err := client.ListAgents()
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Failed to list agents: %v", err)))
		fmt.Println()
		fmt.Println("  Make sure LaborForge is running (laborforge start)")
		return
	}

	if len(agents) == 0 {
		fmt.Println("  No agents available in this ecosystem.")
		return
	}

	fmt.Printf("  Found %d agents:\n\n", len(agents))

	for i, agent := range agents {
		status := "enabled"
		if !agent.Enabled {
			status = "disabled"
		}
		systemTag := ""
		if agent.IsPlatformAgent {
			systemTag = " [system]"
		}

		fmt.Printf("  %2d. %s (%s)%s [%s]\n", i+1, agent.Name, agent.Slug, systemTag, status)
		if agent.Persona != "" {
			// Truncate persona to first line or 80 chars
			persona := agent.Persona
			if idx := strings.Index(persona, "\n"); idx > 0 {
				persona = persona[:idx]
			}
			if len(persona) > 80 {
				persona = persona[:77] + "..."
			}
			fmt.Printf("      %s\n", persona)
		}
	}

	// Show currently selected agent
	if selectedAgentID > 0 {
		fmt.Printf("\n  Currently selected: %s (ID: %d)\n", selectedAgentName, selectedAgentID)
	}
}

// runAgentSelect allows user to select an agent for chat
func (c *CLI) runAgentSelect() {
	fmt.Println(ui.SectionHeader("Select Agent"))
	fmt.Println()

	// Create LaborForge client
	cfg := config.LLMConfig{Provider: "laborforge"}
	client, err := llm.NewLaborForgeClient(cfg)
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Failed to connect: %v", err)))
		return
	}

	agents, err := client.ListAgents()
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Failed to list agents: %v", err)))
		return
	}

	if len(agents) == 0 {
		fmt.Println("  No agents available.")
		return
	}

	// Show agents with numbers
	enabledAgents := make([]llm.LaborForgeAgent, 0)
	for _, agent := range agents {
		if agent.Enabled {
			enabledAgents = append(enabledAgents, agent)
		}
	}

	if len(enabledAgents) == 0 {
		fmt.Println("  No enabled agents available.")
		return
	}

	fmt.Printf("  Select an agent (1-%d):\n\n", len(enabledAgents))
	for i, agent := range enabledAgents {
		fmt.Printf("    %2d. %s (%s)\n", i+1, agent.Name, agent.Slug)
	}

	reader := bufio.NewReader(os.Stdin)
	fmt.Print("\n  Choice: ")
	input, _ := reader.ReadString('\n')
	input = strings.TrimSpace(input)

	// Parse selection
	var choice int
	_, err = fmt.Sscanf(input, "%d", &choice)
	if err != nil || choice < 1 || choice > len(enabledAgents) {
		fmt.Println(ui.ErrorMessage("Invalid selection"))
		return
	}

	agent := enabledAgents[choice-1]
	selectedAgentID = agent.ID
	selectedAgentSlug = agent.Slug
	selectedAgentName = agent.Name

	fmt.Printf("\n  Selected: %s\n", agent.Name)
	fmt.Println("  Use 'Start Chat' to begin a conversation.")
}

// runAgentChat starts a chat session with the selected agent
func (c *CLI) runAgentChat() {
	if selectedAgentID == 0 {
		fmt.Println(ui.ErrorMessage("No agent selected. Use 'Select Agent' first."))
		waitForKey()
		return
	}

	fmt.Println(ui.SectionHeader(fmt.Sprintf("Chat with %s", selectedAgentName)))
	fmt.Println()

	// Create LaborForge client
	cfg := config.LLMConfig{Provider: "laborforge"}
	client, err := llm.NewLaborForgeClient(cfg)
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Failed to connect: %v", err)))
		waitForKey()
		return
	}

	// Set the agent
	client.SetAgent(selectedAgentID, selectedAgentSlug)

	// Create conversation
	conv, err := client.CreateConversation(fmt.Sprintf("CLI Chat with %s", selectedAgentName))
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Failed to create conversation: %v", err)))
		waitForKey()
		return
	}

	fmt.Printf("  Conversation started (ID: %d)\n", conv.ID)
	fmt.Println("  Type your messages below. Type 'exit' or 'quit' to end.")
	fmt.Println()

	reader := bufio.NewReader(os.Stdin)
	agentStyle := lipgloss.NewStyle().Foreground(ui.Primary).Bold(true)

	for {
		// User input
		fmt.Print("You: ")
		input, err := reader.ReadString('\n')
		if err != nil {
			break
		}
		input = strings.TrimSpace(input)

		if input == "" {
			continue
		}

		if input == "exit" || input == "quit" {
			fmt.Println("\n  Chat ended.")
			break
		}

		// Send message with streaming
		fmt.Print(agentStyle.Render(selectedAgentName) + ": ")

		response, err := client.SendMessageStream(input, func(chunk string) {
			fmt.Print(chunk)
		})

		if err != nil {
			fmt.Println()
			fmt.Println(ui.ErrorMessage(fmt.Sprintf("Error: %v", err)))
			// Try non-streaming fallback
			response, err = client.SendMessage(input)
			if err != nil {
				fmt.Println(ui.ErrorMessage(fmt.Sprintf("Fallback also failed: %v", err)))
				continue
			}
			fmt.Println(response)
		}

		fmt.Println() // Newline after response
		fmt.Println()
	}
}

// runComputerControlStart starts a computer control session
func (c *CLI) runComputerControlStart(background bool) {
	fmt.Println(ui.SectionHeader("Computer Control"))
	fmt.Println()

	// Import computercontrol package
	config := computercontrol.DaemonConfig{
		ServerURL:  "http://localhost:17000",
		ClientName: "LaborForge CLI",
		PermissionConfig: computercontrol.PermissionConfig{
			Mode:           "auto_approve",
			AllowedActions: []string{"screenshot", "click", "type", "key", "scroll", "move"},
			BlockedRegions: []computercontrol.Region{},
			SessionTimeout: 60,
		},
		EcosystemID: 1,
	}

	daemon := computercontrol.NewDaemon(config)
	if err := daemon.Start(config); err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("Failed to start: %v", err)))
		waitForKey()
		return
	}

	computercontrol.SetGlobalDaemon(daemon)
	session := daemon.GetSession()

	fmt.Println(ui.SuccessMessage("Control session started!"))
	fmt.Printf("  Session ID: %s\n", session.SessionID)
	fmt.Printf("  Display: %dx%d\n", session.DisplayWidth, session.DisplayHeight)
	fmt.Printf("  Connected: %v\n", session.Connected)
	fmt.Println()

	if background {
		fmt.Println("Session running in background. Use 'control stop' to stop.")
		waitForKey()
	} else {
		// Foreground mode - blocks until Ctrl+C
		fmt.Println("Listening for control requests... Press Ctrl+C to stop.")

		sigChan := make(chan os.Signal, 1)
		signal.Notify(sigChan, syscall.SIGINT, syscall.SIGTERM)
		<-sigChan

		fmt.Println()
		fmt.Println("Stopping control session...")
		if err := daemon.Stop(); err != nil {
			fmt.Printf("Error stopping: %v\n", err)
		}
		computercontrol.SetGlobalDaemon(nil)
		fmt.Println("Control session stopped.")
	}
}

// runLocalInstallMenu runs the local install flow from menu
func (c *CLI) runLocalInstallMenu() {
	fmt.Println(ui.SectionHeader("Local Installation"))
	fmt.Println()
	fmt.Println("  This will auto-detect your system and configure LaborForge")
	fmt.Println("  optimally for your hardware.")
	fmt.Println()

	if err := c.runLocalInstall(false, false); err != nil {
		fmt.Println(ui.ErrorMessage(err.Error()))
	}
}

// runDetectMenu runs system detection from menu
func (c *CLI) runDetectMenu() {
	if err := c.runDetect(false); err != nil {
		fmt.Println(ui.ErrorMessage(err.Error()))
	}
}
