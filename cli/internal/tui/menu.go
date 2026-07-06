package tui

import (
	"fmt"
	"strings"

	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/install"
	"github.com/laborforge/cli/internal/ui"
)

// MenuItem represents a menu option
type MenuItem struct {
	ID          string
	Label       string
	Description string
	Category    string // Optional category header to display above this item
	Action      func() tea.Cmd
	SubMenu     []MenuItem
}

// MenuModel is the menu-driven TUI
type MenuModel struct {
	items    []MenuItem
	cursor   int
	selected string
	parent   *MenuModel
	title    string

	width  int
	height int

	quitting bool
	message  string // Status message to display

	// Platform state (computed once on init for main menu)
	platformState *install.StateDetails
}

// NewMenuModel creates a new menu model
func NewMenuModel() *MenuModel {
	// Detect platform state (empty string uses current directory)
	detector := install.NewStateDetector("")
	state, _ := detector.Detect()

	return &MenuModel{
		title:         "Full Menu",
		platformState: state,
		items: []MenuItem{
			// ─────────────────────────────────────────────────────────────────
			// SERVICES & OPERATIONS
			// ─────────────────────────────────────────────────────────────────
			{
				ID:          "services",
				Label:       "Services",
				Description: "Manage platform services and containers",
				SubMenu: []MenuItem{
					{ID: "status", Label: "Status", Description: "View current system status"},
					{ID: "start", Label: "Start All", Description: "Start all services"},
					{ID: "stop", Label: "Stop All", Description: "Stop all services"},
					{ID: "restart", Label: "Restart All", Description: "Restart all services"},
					{ID: "logs", Label: "View Logs", Description: "Show service logs"},
					{ID: "rebuild-smart", Label: "Smart Rebuild", Description: "Rebuild changed services", Category: "Rebuild"},
					{ID: "rebuild-full-cache", Label: "Full Rebuild", Description: "Rebuild all with cache"},
					{ID: "rebuild-full-no-cache", Label: "Clean Rebuild", Description: "Rebuild without cache"},
					{ID: "rebuild-specific", Label: "Rebuild One", Description: "Rebuild single service"},
					{ID: "disk-usage", Label: "Disk Usage", Description: "Report Docker disk usage", Category: "Maintenance"},
					{ID: "disk-cleanup", Label: "Reclaim Disk", Description: "Prune cache + compact the WSL2 disk"},
					{ID: "back", Label: "← Back", Description: "Return to menu"},
				},
			},

			// ─────────────────────────────────────────────────────────────────
			// HEALTH & MONITORING
			// ─────────────────────────────────────────────────────────────────
			{
				ID:          "health",
				Label:       "Health",
				Description: "System health, diagnostics, and monitoring",
				SubMenu: []MenuItem{
					{ID: "health-quick", Label: "Quick Check", Description: "Fast health check (~10s)"},
					{ID: "health-comprehensive", Label: "Full Audit", Description: "Comprehensive system audit"},
					{ID: "health-triage", Label: "Triage", Description: "Quick snapshot of issues"},
					{ID: "health-providers", Label: "LLM Providers", Description: "Check provider status", Category: "Providers"},
					{ID: "health-integrity", Label: "Integrity", Description: "Platform integrity checks"},
					{ID: "health-degradation", Label: "Degraded Entities", Description: "View degraded entities"},
					{ID: "health-recover", Label: "Recover All", Description: "Attempt recovery"},
					{ID: "remote-status", Label: "Remote Status", Description: "Check remote instances", Category: "Remote"},
					{ID: "remote-health", Label: "Remote Health", Description: "Probe remote health"},
					{ID: "remote-diagnostics", Label: "Remote Diagnostics", Description: "Run remote diagnostics"},
					{ID: "back", Label: "← Back", Description: "Return to menu"},
				},
			},

			// ─────────────────────────────────────────────────────────────────
			// TESTING & SIMULATIONS
			// ─────────────────────────────────────────────────────────────────
			{
				ID:          "testing",
				Label:       "Testing",
				Description: "Run tests and simulations",
				SubMenu: []MenuItem{
					{ID: "test-run", Label: "Run Tests", Description: "Execute pytest test suite"},
					{ID: "test-list", Label: "List Tests", Description: "Show available tests"},
					{ID: "workflow-diagnostics", Label: "Workflow Check", Description: "Workflow diagnostics", Category: "Diagnostics"},
					{ID: "workflow-containers", Label: "Container Check", Description: "Verify containers"},
					{ID: "workflow-mcp", Label: "MCP Check", Description: "Check MCP servers"},
					{ID: "sim-run-all", Label: "All Simulations", Description: "Run all simulations", Category: "Simulations"},
					{ID: "sim-status", Label: "Sim Status", Description: "View simulation health"},
					{ID: "sim-list", Label: "List Sims", Description: "Show available simulations"},
					{ID: "sim-history", Label: "Sim History", Description: "Past simulation runs"},
					{ID: "back", Label: "← Back", Description: "Return to menu"},
				},
			},

			// ─────────────────────────────────────────────────────────────────
			// DATA & BACKUP
			// ─────────────────────────────────────────────────────────────────
			{
				ID:          "data",
				Label:       "Data",
				Description: "Backups, migrations, exports, and skills",
				SubMenu: []MenuItem{
					{ID: "db-status", Label: "Migration Status", Description: "Show database migration status"},
					{ID: "db-migrate", Label: "Run Migrations", Description: "Apply pending database migrations"},
					{ID: "db-backup", Label: "Database Backup", Description: "Create database backup", Category: "Backups"},
					{ID: "export-list", Label: "List Exports", Description: "Show available exports"},
					{ID: "export-download", Label: "Download Export", Description: "Download specific export"},
					{ID: "export-download-all", Label: "Download All", Description: "Download all exports"},
					{ID: "export-cleanup", Label: "Cleanup Old", Description: "Remove old exports"},
					{ID: "skill-registries", Label: "Skill Registries", Description: "List skill registries", Category: "Skills"},
					{ID: "skill-search", Label: "Search Skills", Description: "Search external registries"},
					{ID: "skill-list", Label: "Imported Skills", Description: "List imported skills"},
					{ID: "skill-sync-all", Label: "Sync Skills", Description: "Sync all imported skills"},
					{ID: "back", Label: "← Back", Description: "Return to menu"},
				},
			},

			// ─────────────────────────────────────────────────────────────────
			// PACKAGE SECURITY
			// ─────────────────────────────────────────────────────────────────
			{
				ID:          "packages",
				Label:       "Package Security",
				Description: "Manifest signing, verification, audit, and recovery",
				SubMenu: []MenuItem{
					{ID: "package-status", Label: "Signing Status", Description: "Show key and manifest signature health"},
					{ID: "package-audit", Label: "Audit Signatures", Description: "Audit all or scoped package manifests"},
					{ID: "package-recover-dry", Label: "Recovery Preview", Description: "Dry run to preview re-sign actions"},
					{ID: "package-recover", Label: "Recover Signatures", Description: "Re-sign unsigned or invalid manifests", Category: "Audit & Recovery"},
					{ID: "package-generate-keys", Label: "Generate Keys", Description: "Create Ed25519 signing keypair", Category: "Signing"},
					{ID: "package-sign-all", Label: "Sign All Manifests", Description: "Sign all package manifests"},
					{ID: "package-sign-manifest", Label: "Sign One Manifest", Description: "Sign a specific manifest path"},
					{ID: "package-verify-manifest", Label: "Verify Manifest", Description: "Verify one manifest signature", Category: "Verification"},
					{ID: "package-federation-keys", Label: "Federation Keys", Description: "View federated signing key metadata"},
					{ID: "package-verify-federated", Label: "Verify Federated", Description: "Verify package with federated key context"},
					{ID: "back", Label: "← Back", Description: "Return to menu"},
				},
			},

			// ─────────────────────────────────────────────────────────────────
			// CONFIGURATION
			// ─────────────────────────────────────────────────────────────────
			{
				ID:          "config",
				Label:       "Configure",
				Description: "Settings, profiles, and installation",
				SubMenu: []MenuItem{
					{ID: "show-config", Label: "View Config", Description: "Display current settings"},
					{ID: "reconfigure", Label: "Reconfigure LLM", Description: "Change provider or API key"},
					{ID: "platform-state", Label: "Platform State", Description: "Detailed platform state"},
					{ID: "profile-list", Label: "List Profiles", Description: "View deployment profiles", Category: "Profiles"},
					{ID: "profile-create", Label: "Create Profile", Description: "Create new profile"},
					{ID: "profile-switch", Label: "Switch Profile", Description: "Change active profile"},
					{ID: "install-local", Label: "Install Local", Description: "Auto-detect and optimize for your hardware", Category: "Install"},
					{ID: "install-minimal", Label: "Install Minimal", Description: "Core services only"},
					{ID: "install-standard", Label: "Install Standard", Description: "Recommended setup"},
					{ID: "install-full", Label: "Install Full", Description: "All features"},
					{ID: "detect", Label: "Detect System", Description: "Analyze hardware and Ollama", Category: "System"},
					{ID: "doctor", Label: "System Check", Description: "Verify prerequisites"},
					{ID: "back", Label: "← Back", Description: "Return to menu"},
				},
			},

			// ─────────────────────────────────────────────────────────────────
			// CLOUD DEPLOYMENT
			// ─────────────────────────────────────────────────────────────────
			{
				ID:          "cloud",
				Label:       "Cloud",
				Description: "GCP deployment and infrastructure",
				SubMenu: []MenuItem{
					{ID: "gcp-vm-deploy", Label: "Deploy VM", Description: "Create new GCP VM"},
					{ID: "gcp-vm-manage", Label: "Manage VM", Description: "Start, stop, SSH into VM"},
					{ID: "gcp-lb-setup", Label: "Load Balancer", Description: "Setup HTTPS with SSL"},
					{ID: "gcp-lb-status", Label: "LB Status", Description: "Check load balancer health"},
					{ID: "gcs-create-bucket", Label: "Create Bucket", Description: "Create GCS storage bucket"},
					{ID: "gcs-list-buckets", Label: "List Buckets", Description: "List project buckets"},
					{ID: "gcp-set-secret", Label: "Push Secret", Description: "Securely set a prod secret (Stripe, email) on the VM"},
					{ID: "back", Label: "← Back", Description: "Return to menu"},
				},
			},

			// ─────────────────────────────────────────────────────────────────
			// OPENCLAW (External Agent Runtime)
			// ─────────────────────────────────────────────────────────────────
			{
				ID:          "openclaw",
				Label:       "OpenClaw",
				Description: "External agent runtime (Molty, etc.)",
				SubMenu: []MenuItem{
					{ID: "openclaw-status", Label: "Status", Description: "Check OpenClaw runtime status"},
					{ID: "openclaw-start", Label: "Start", Description: "Start OpenClaw container"},
					{ID: "openclaw-stop", Label: "Stop", Description: "Stop OpenClaw container"},
					{ID: "openclaw-seed", Label: "Seed Agents", Description: "Seed OpenClaw agents to LaborForge DB"},
					{ID: "back", Label: "← Back", Description: "Return to menu"},
				},
			},

			// ─────────────────────────────────────────────────────────────────
			// COMPUTER CONTROL (Remote Desktop Control)
			// ─────────────────────────────────────────────────────────────────
			{
				ID:          "computer-control",
				Label:       "Computer Control",
				Description: "Remote computer control for AI agents",
				SubMenu: []MenuItem{
					{ID: "control-start", Label: "Start Session", Description: "Start control session (foreground)"},
					{ID: "control-start-bg", Label: "Start Background", Description: "Start control session in background"},
					{ID: "control-status", Label: "Status", Description: "Check control session status"},
					{ID: "control-stop", Label: "Stop", Description: "Stop control session"},
					{ID: "back", Label: "← Back", Description: "Return to menu"},
				},
			},

			// ─────────────────────────────────────────────────────────────────
			// RESETS
			// ─────────────────────────────────────────────────────────────────
			{
				ID:          "reset-dev",
				Label:       "↻ Dev Reset",
				Description: "Fast reset: 5 docs/ecosystem, skip branding",
			},
			{
				ID:          "reset-full",
				Label:       "⚠ Full Reset",
				Description: "Wipe everything and reinstall (DESTRUCTIVE)",
			},

			// ─────────────────────────────────────────────────────────────────
			// NAVIGATION
			// ─────────────────────────────────────────────────────────────────
			{
				ID:          "back-home",
				Label:       "← Back to Home",
				Description: "Return to landing page",
			},
			{
				ID:          "help",
				Label:       "Help",
				Description: "Documentation and support",
			},
			{
				ID:          "exit",
				Label:       "Exit",
				Description: "Close LaborForge CLI",
			},
		},
	}
}

// Init initializes the menu
func (m *MenuModel) Init() tea.Cmd {
	return nil
}

// Update handles input
func (m *MenuModel) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	switch msg := msg.(type) {
	case tea.KeyMsg:
		switch msg.String() {
		case "ctrl+c", "q":
			if m.parent != nil {
				// Go back to parent menu
				return m.parent, nil
			}
			m.quitting = true
			return m, tea.Quit

		case "up", "k":
			if m.cursor > 0 {
				m.cursor--
			}

		case "down", "j":
			if m.cursor < len(m.items)-1 {
				m.cursor++
			}

		case "enter", " ":
			return m.selectItem()

		case "esc":
			if m.parent != nil {
				return m.parent, nil
			}
		}

	case tea.WindowSizeMsg:
		m.width = msg.Width
		m.height = msg.Height
	}

	return m, nil
}

func (m *MenuModel) selectItem() (tea.Model, tea.Cmd) {
	if m.cursor >= len(m.items) {
		return m, nil
	}

	item := m.items[m.cursor]

	// Handle special items
	switch item.ID {
	case "exit":
		m.quitting = true
		return m, tea.Quit

	case "back":
		if m.parent != nil {
			return m.parent, nil
		}
		return m, nil

	case "chat":
		// Signal to switch to chat mode
		m.selected = "chat"
		return m, tea.Quit
	}

	// If has submenu, navigate to it
	if len(item.SubMenu) > 0 {
		subMenu := &MenuModel{
			title:  item.Label,
			items:  item.SubMenu,
			parent: m,
			width:  m.width,
			height: m.height,
		}
		return subMenu, nil
	}

	// Execute action
	m.selected = item.ID
	return m, tea.Quit
}

// View renders the menu
func (m *MenuModel) View() string {
	if m.quitting {
		goodbye := lipgloss.NewStyle().
			Foreground(ui.Primary).
			Bold(true).
			Render("Thanks for using LaborForge!")
		return "\n" + goodbye + "\n\n"
	}

	var b strings.Builder

	// Header
	b.WriteString(ui.Banner("dev"))
	b.WriteString("\n")

	// Platform state indicator (only show on main menu)
	if m.parent == nil && m.platformState != nil {
		b.WriteString(m.renderStateBar())
	}
	b.WriteString("\n")

	// Menu title
	titleStyle := lipgloss.NewStyle().
		Foreground(ui.Primary).
		Bold(true).
		MarginLeft(2)
	b.WriteString(titleStyle.Render("▸ "+strings.ToUpper(m.title)) + "\n\n")

	// Category header style
	categoryStyle := lipgloss.NewStyle().
		Foreground(ui.TextDim).
		Bold(true).
		MarginLeft(2)

	// Menu items
	for i, item := range m.items {
		// Render category header if present
		if item.Category != "" {
			if i > 0 {
				b.WriteString("\n") // Add spacing before category
			}
			b.WriteString(categoryStyle.Render("── "+item.Category+" ──") + "\n")
		}

		cursor := "  "
		itemStyle := lipgloss.NewStyle().Foreground(ui.Text)
		descStyle := lipgloss.NewStyle().Foreground(ui.TextMuted)

		if m.cursor == i {
			cursor = lipgloss.NewStyle().Foreground(ui.Primary).Render("▸ ")
			itemStyle = lipgloss.NewStyle().Foreground(ui.Primary).Bold(true)
			descStyle = lipgloss.NewStyle().Foreground(ui.TextMuted)
		}

		label := itemStyle.Render(item.Label)
		desc := descStyle.Render(" - " + item.Description)

		b.WriteString(fmt.Sprintf("  %s%s%s\n", cursor, label, desc))
	}

	// Footer with controls
	b.WriteString("\n")
	controlsStyle := lipgloss.NewStyle().Foreground(ui.TextDim)
	controls := controlsStyle.Render("  ↑/↓ Navigate  •  Enter Select  •  q Quit")
	b.WriteString(controls + "\n")

	// Status message if any
	if m.message != "" {
		b.WriteString("\n")
		msgStyle := lipgloss.NewStyle().
			Foreground(ui.Success).
			MarginLeft(2)
		b.WriteString(msgStyle.Render(m.message) + "\n")
	}

	return b.String()
}

// Selected returns the selected item ID
func (m *MenuModel) Selected() string {
	return m.selected
}

// renderStateBar renders the platform state indicator bar
func (m *MenuModel) renderStateBar() string {
	if m.platformState == nil {
		return ""
	}

	var b strings.Builder

	// State badge with appropriate color
	stateColor := ui.TextMuted
	stateIcon := "○"

	switch m.platformState.State {
	case install.StateOperational:
		stateColor = ui.Success
		stateIcon = "●"
	case install.StateRunning, install.StateSeeded:
		stateColor = ui.Primary
		stateIcon = "●"
	case install.StateDegraded:
		stateColor = ui.Warning
		stateIcon = "◐"
	case install.StateStopped:
		stateColor = ui.TextMuted
		stateIcon = "○"
	case install.StatePrerequisitesMissing:
		stateColor = ui.Error
		stateIcon = "✗"
	case install.StateFresh, install.StateCloned, install.StateConfigured:
		stateColor = ui.TextMuted
		stateIcon = "○"
	}

	// Build state bar
	stateStyle := lipgloss.NewStyle().Foreground(stateColor)
	labelStyle := lipgloss.NewStyle().Foreground(ui.TextMuted)

	b.WriteString("  ")
	b.WriteString(stateStyle.Render(stateIcon + " " + m.platformState.State.String()))

	// Add container info if relevant
	if m.platformState.ContainersTotal > 0 {
		b.WriteString(labelStyle.Render("  │  Containers: "))
		containerStr := fmt.Sprintf("%d/%d", m.platformState.ContainersRunning, m.platformState.ContainersTotal)
		if m.platformState.ContainersRunning == m.platformState.ContainersTotal {
			b.WriteString(lipgloss.NewStyle().Foreground(ui.Success).Render(containerStr))
		} else if m.platformState.ContainersRunning > 0 {
			b.WriteString(lipgloss.NewStyle().Foreground(ui.Warning).Render(containerStr))
		} else {
			b.WriteString(lipgloss.NewStyle().Foreground(ui.TextMuted).Render(containerStr))
		}
	}

	// Add database status
	if m.platformState.State >= install.StateRunning {
		b.WriteString(labelStyle.Render("  │  DB: "))
		if m.platformState.DatabaseReady {
			b.WriteString(lipgloss.NewStyle().Foreground(ui.Success).Render("✓"))
		} else {
			b.WriteString(lipgloss.NewStyle().Foreground(ui.Error).Render("✗"))
		}
	}

	// Add LLM status
	if m.platformState.LLMConfigured {
		b.WriteString(labelStyle.Render("  │  LLM: ✓"))
	}

	b.WriteString("\n")
	return b.String()
}
