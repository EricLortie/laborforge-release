package setup

import (
	"fmt"
	"strings"

	"github.com/charmbracelet/bubbles/textinput"
	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/detect"
	"github.com/laborforge/cli/internal/ui"
)

// WizardStep represents the current step in the wizard
type WizardStep int

const (
	StepDetecting WizardStep = iota // New: initial detection
	StepDetected                    // New: show detection results
	StepWelcome
	StepSelectProvider
	StepEnterKey
	StepValidating
	StepSelectModel
	StepConfirm
	StepSaving
	StepComplete
	StepError
)

// DetectedAction represents what the user can do when installation is detected
type DetectedAction int

const (
	ActionChat DetectedAction = iota
	ActionReconfigure
	ActionStatus
	ActionReinstall
)

// WizardModel is the setup wizard TUI
type WizardModel struct {
	step     WizardStep
	cursor   int
	width    int
	height   int
	quitting bool

	// Detection
	systemState *detect.SystemState
	detecting   bool

	// Detected installation actions
	detectedActions []detectedActionItem

	// Data
	providers        []Provider
	selectedProvider *Provider
	apiKey           string
	selectedModel    string
	configPath       string

	// Input
	keyInput textinput.Model

	// Validation
	validating    bool
	validationMsg string
	validationOK  bool

	// Error
	errorMsg string
}

type detectedActionItem struct {
	action      DetectedAction
	label       string
	description string
	enabled     bool
}

// NewWizardModel creates a new setup wizard
func NewWizardModel() *WizardModel {
	ti := textinput.New()
	ti.Placeholder = "Paste your API key here..."
	ti.EchoMode = textinput.EchoPassword
	ti.EchoCharacter = '•'
	ti.CharLimit = 256
	ti.Width = 60

	return &WizardModel{
		step:       StepDetecting, // Start with detection
		detecting:  true,
		providers:  AvailableProviders(),
		keyInput:   ti,
		configPath: DefaultConfigPath(),
	}
}

// Init initializes the wizard
func (m *WizardModel) Init() tea.Cmd {
	return tea.Batch(textinput.Blink, m.runDetection())
}

// runDetection performs system detection
func (m *WizardModel) runDetection() tea.Cmd {
	return func() tea.Msg {
		detector := detect.NewDetector()
		state := detector.DetectAll()
		return detectionCompleteMsg{state: state}
	}
}

type detectionCompleteMsg struct {
	state *detect.SystemState
}

// Update handles input
func (m *WizardModel) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	var cmd tea.Cmd

	switch msg := msg.(type) {
	case detectionCompleteMsg:
		m.detecting = false
		m.systemState = msg.state
		m.buildDetectedActions()

		// Decide next step based on state
		if m.systemState.NeedsSetup() {
			m.step = StepWelcome
		} else {
			m.step = StepDetected
			m.cursor = 0
		}
		return m, nil

	case tea.KeyMsg:
		switch msg.String() {
		case "ctrl+c":
			m.quitting = true
			return m, tea.Quit

		case "q":
			if m.step != StepEnterKey {
				m.quitting = true
				return m, tea.Quit
			}

		case "esc":
			// Go back
			switch m.step {
			case StepDetected:
				// Can't go back from detected
			case StepSelectProvider:
				if m.systemState != nil && !m.systemState.NeedsSetup() {
					m.step = StepDetected
					m.cursor = 0
				} else {
					m.step = StepWelcome
				}
			case StepEnterKey:
				m.step = StepSelectProvider
				m.keyInput.SetValue("")
			case StepSelectModel:
				m.step = StepEnterKey
			case StepConfirm:
				m.step = StepSelectModel
			case StepError:
				m.step = StepSelectProvider
			}
			return m, nil

		case "enter":
			return m.handleEnter()

		case "up", "k":
			if m.step == StepDetected {
				if m.cursor > 0 {
					m.cursor--
				}
				// Skip disabled items
				for m.cursor > 0 && !m.detectedActions[m.cursor].enabled {
					m.cursor--
				}
			} else if m.step == StepSelectProvider || m.step == StepSelectModel {
				if m.cursor > 0 {
					m.cursor--
				}
			}

		case "down", "j":
			if m.step == StepDetected {
				if m.cursor < len(m.detectedActions)-1 {
					m.cursor++
				}
				// Skip disabled items
				for m.cursor < len(m.detectedActions)-1 && !m.detectedActions[m.cursor].enabled {
					m.cursor++
				}
			} else if m.step == StepSelectProvider {
				if m.cursor < len(m.providers)-1 {
					m.cursor++
				}
			} else if m.step == StepSelectModel && m.selectedProvider != nil {
				if m.cursor < len(m.selectedProvider.Models)-1 {
					m.cursor++
				}
			}
		}

	case tea.WindowSizeMsg:
		m.width = msg.Width
		m.height = msg.Height

	case validationResultMsg:
		m.validating = false
		m.validationOK = msg.ok
		m.validationMsg = msg.message
		if msg.ok {
			m.step = StepSelectModel
			m.cursor = 0
			// Find default model
			for i, model := range m.selectedProvider.Models {
				if model.Default {
					m.cursor = i
					break
				}
			}
		}
		return m, nil

	case saveResultMsg:
		if msg.err != nil {
			m.step = StepError
			m.errorMsg = msg.err.Error()
		} else {
			m.step = StepComplete
		}
		return m, nil
	}

	// Update text input if on key entry step
	if m.step == StepEnterKey {
		m.keyInput, cmd = m.keyInput.Update(msg)
		return m, cmd
	}

	return m, nil
}

func (m *WizardModel) buildDetectedActions() {
	m.detectedActions = []detectedActionItem{
		{
			action:      ActionChat,
			label:       "Open Chat Mode",
			description: "Talk to the installer agent",
			enabled:     m.systemState.State == detect.StateRunning && m.systemState.HasConfiguredProvider(),
		},
		{
			action:      ActionReconfigure,
			label:       "Reconfigure LLM",
			description: "Change your API key or provider",
			enabled:     true,
		},
		{
			action:      ActionStatus,
			label:       "View Status",
			description: "Show detailed system status",
			enabled:     true,
		},
		{
			action:      ActionReinstall,
			label:       "Full Reinstall",
			description: "Wipe and reinstall (destructive)",
			enabled:     true,
		},
	}

	// Find first enabled action
	for i, a := range m.detectedActions {
		if a.enabled {
			m.cursor = i
			break
		}
	}
}

func (m *WizardModel) handleEnter() (tea.Model, tea.Cmd) {
	switch m.step {
	case StepDetecting:
		// Wait for detection
		return m, nil

	case StepDetected:
		action := m.detectedActions[m.cursor]
		if !action.enabled {
			return m, nil
		}

		switch action.action {
		case ActionChat:
			m.quitting = true
			return m, tea.Quit // Will signal to open chat mode
		case ActionReconfigure:
			m.step = StepSelectProvider
			m.cursor = 0
		case ActionStatus:
			// TODO: Show detailed status
			m.quitting = true
			return m, tea.Quit
		case ActionReinstall:
			m.step = StepWelcome
		}

	case StepWelcome:
		m.step = StepSelectProvider
		m.cursor = 0

	case StepSelectProvider:
		m.selectedProvider = &m.providers[m.cursor]

		// Check if this provider already has a configured API key
		existingKey := GetAPIKeyForProvider(m.selectedProvider.ID)

		if existingKey != "" {
			// Use existing key - skip key entry
			m.apiKey = existingKey
			m.step = StepValidating
			m.validating = true
			m.validationMsg = "Using existing API key from config"
			return m, m.validateKey()
		}

		m.step = StepEnterKey
		m.keyInput.Focus()
		m.keyInput.SetValue("")
		// For Ollama, skip key entry
		if m.selectedProvider.ID == "ollama" {
			m.apiKey = ""
			m.step = StepValidating
			m.validating = true
			return m, m.validateKey()
		}

	case StepEnterKey:
		// Ollama doesn't need a key - just validate connection
		if m.selectedProvider.ID == "ollama" {
			m.apiKey = ""
			m.step = StepValidating
			m.validating = true
			return m, m.validateKey()
		}

		key := strings.TrimSpace(m.keyInput.Value())
		if key == "" {
			return m, nil
		}
		m.apiKey = key
		m.step = StepValidating
		m.validating = true
		return m, m.validateKey()

	case StepSelectModel:
		m.selectedModel = m.selectedProvider.Models[m.cursor].ID
		m.step = StepConfirm

	case StepConfirm:
		m.step = StepSaving
		return m, m.saveConfig()

	case StepComplete:
		m.quitting = true
		return m, tea.Quit

	case StepError:
		m.step = StepSelectProvider
		m.cursor = 0
	}

	return m, nil
}

type validationResultMsg struct {
	ok      bool
	message string
}

type saveResultMsg struct {
	err error
}

func (m *WizardModel) validateKey() tea.Cmd {
	return func() tea.Msg {
		ok, msg := ValidateKey(m.selectedProvider, m.apiKey)
		return validationResultMsg{ok: ok, message: msg}
	}
}

func (m *WizardModel) saveConfig() tea.Cmd {
	return func() tea.Msg {
		config := &APIKeysConfig{
			Providers: map[string]ProviderConfig{
				m.selectedProvider.ID: {
					APIKey:       m.apiKey,
					Enabled:      true,
					DefaultModel: m.selectedModel,
				},
			},
		}

		err := SaveConfig(m.configPath, config)
		return saveResultMsg{err: err}
	}
}

// View renders the wizard
func (m *WizardModel) View() string {
	if m.quitting && m.step != StepComplete {
		return ""
	}

	var b strings.Builder

	// Header
	b.WriteString(ui.Banner("dev"))
	b.WriteString("\n\n")

	// Title
	title := lipgloss.NewStyle().
		Foreground(ui.Primary).
		Bold(true).
		MarginLeft(2).
		Render("▸ SETUP WIZARD")
	b.WriteString(title + "\n\n")

	// Step content
	switch m.step {
	case StepDetecting:
		b.WriteString(m.viewDetecting())
	case StepDetected:
		b.WriteString(m.viewDetected())
	case StepWelcome:
		b.WriteString(m.viewWelcome())
	case StepSelectProvider:
		b.WriteString(m.viewSelectProvider())
	case StepEnterKey:
		b.WriteString(m.viewEnterKey())
	case StepValidating:
		b.WriteString(m.viewValidating())
	case StepSelectModel:
		b.WriteString(m.viewSelectModel())
	case StepConfirm:
		b.WriteString(m.viewConfirm())
	case StepSaving:
		b.WriteString(m.viewSaving())
	case StepComplete:
		b.WriteString(m.viewComplete())
	case StepError:
		b.WriteString(m.viewError())
	}

	return b.String()
}

func (m *WizardModel) viewDetecting() string {
	var b strings.Builder

	spinner := lipgloss.NewStyle().
		Foreground(ui.Secondary).
		MarginLeft(2).
		Render("⠋ Detecting system state...")
	b.WriteString(spinner + "\n")

	return b.String()
}

func (m *WizardModel) viewDetected() string {
	var b strings.Builder

	// State-based header
	var headerText string
	var headerStyle lipgloss.Style

	switch m.systemState.State {
	case detect.StateRunning:
		headerStyle = lipgloss.NewStyle().Foreground(ui.Success).Bold(true).MarginLeft(2)
		headerText = "✓ LaborForge is Running"
	case detect.StateDegraded:
		headerStyle = lipgloss.NewStyle().Foreground(ui.Warning).Bold(true).MarginLeft(2)
		headerText = "⚠ LaborForge Running with Issues"
	case detect.StateInstalled:
		headerStyle = lipgloss.NewStyle().Foreground(ui.Text).Bold(true).MarginLeft(2)
		headerText = "● LaborForge Installed (Stopped)"
	default:
		headerStyle = lipgloss.NewStyle().Foreground(ui.Text).Bold(true).MarginLeft(2)
		headerText = "● Existing Installation Detected"
	}

	b.WriteString(headerStyle.Render(headerText) + "\n\n")

	// Status summary
	labelStyle := lipgloss.NewStyle().Foreground(ui.TextMuted).Width(16).MarginLeft(4)
	valueStyle := lipgloss.NewStyle().Foreground(ui.Text)

	// Containers
	containerStatus := fmt.Sprintf("%d containers", m.systemState.Docker.ContainersUp)
	if m.systemState.Docker.ContainersUp > 0 {
		containerStatus = lipgloss.NewStyle().Foreground(ui.Success).Render(containerStatus + " running")
	} else if m.systemState.Docker.ContainersTotal > 0 {
		containerStatus = lipgloss.NewStyle().Foreground(ui.Warning).Render(containerStatus + " stopped")
	}
	b.WriteString(labelStyle.Render("Containers:") + containerStatus + "\n")

	// API
	if m.systemState.API.Reachable {
		apiStatus := lipgloss.NewStyle().Foreground(ui.Success).Render("responding")
		if m.systemState.API.ResponseMs > 0 {
			apiStatus += lipgloss.NewStyle().Foreground(ui.TextMuted).Render(fmt.Sprintf(" (%dms)", m.systemState.API.ResponseMs))
		}
		b.WriteString(labelStyle.Render("API:") + apiStatus + "\n")
	} else if m.systemState.Docker.ContainersUp > 0 {
		b.WriteString(labelStyle.Render("API:") + lipgloss.NewStyle().Foreground(ui.Error).Render("not responding") + "\n")
	}

	// Provider
	if m.systemState.Config.ProvidersActive > 0 {
		providerText := m.systemState.Config.PrimaryProvider
		if m.systemState.Config.ProvidersActive > 1 {
			providerText += fmt.Sprintf(" (+%d more)", m.systemState.Config.ProvidersActive-1)
		}
		b.WriteString(labelStyle.Render("LLM Provider:") + valueStyle.Render(providerText) + "\n")
	} else {
		b.WriteString(labelStyle.Render("LLM Provider:") + lipgloss.NewStyle().Foreground(ui.Warning).Render("not configured") + "\n")
	}

	// Issues
	if len(m.systemState.Issues) > 0 {
		b.WriteString("\n")
		issueHeader := lipgloss.NewStyle().Foreground(ui.Warning).MarginLeft(2).Render("Issues:")
		b.WriteString(issueHeader + "\n")
		for _, issue := range m.systemState.Issues {
			issueText := lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(4).Render("• " + issue)
			b.WriteString(issueText + "\n")
		}
	}

	// Divider
	b.WriteString("\n")
	divider := lipgloss.NewStyle().Foreground(ui.Border).MarginLeft(2).Render("────────────────────────────────────────────────────────────")
	b.WriteString(divider + "\n\n")

	// Actions header
	actionsHeader := lipgloss.NewStyle().
		Foreground(ui.Text).
		Bold(true).
		MarginLeft(2).
		Render("What would you like to do?")
	b.WriteString(actionsHeader + "\n\n")

	// Action list
	for i, action := range m.detectedActions {
		cursor := "   "
		nameStyle := lipgloss.NewStyle().Foreground(ui.Text).Width(20)
		descStyle := lipgloss.NewStyle().Foreground(ui.TextMuted)

		if !action.enabled {
			nameStyle = lipgloss.NewStyle().Foreground(ui.TextDim).Width(20)
			descStyle = lipgloss.NewStyle().Foreground(ui.TextDim)
		} else if m.cursor == i {
			cursor = lipgloss.NewStyle().Foreground(ui.Primary).Render(" ▸ ")
			nameStyle = lipgloss.NewStyle().Foreground(ui.Primary).Bold(true).Width(20)
			descStyle = lipgloss.NewStyle().Foreground(ui.Text)
		}

		name := nameStyle.Render(action.label)
		desc := descStyle.Render(action.description)

		b.WriteString(fmt.Sprintf("%s%s%s\n", cursor, name, desc))
	}

	b.WriteString("\n")
	controls := lipgloss.NewStyle().
		Foreground(ui.TextDim).
		MarginLeft(2).
		Render("↑/↓ Navigate  •  Enter Select  •  q Quit")
	b.WriteString(controls + "\n")

	return b.String()
}

func (m *WizardModel) viewWelcome() string {
	var b strings.Builder

	// Check if this is a reinstall scenario
	isReinstall := m.systemState != nil && !m.systemState.NeedsSetup()

	if isReinstall {
		header := lipgloss.NewStyle().
			Foreground(ui.Warning).
			Bold(true).
			MarginLeft(2).
			Render("⚠ Reinstall Mode")
		b.WriteString(header + "\n\n")

		warning := lipgloss.NewStyle().
			Foreground(ui.Text).
			MarginLeft(2).
			Width(72).
			Render("This will configure a new LLM provider. Your existing configuration will be updated.")
		b.WriteString(warning + "\n\n")
	} else {
		// Main heading
		heading := lipgloss.NewStyle().
			Foreground(ui.Primary).
			Bold(true).
			MarginLeft(2).
			Render("Welcome to LaborForge")
		b.WriteString(heading + "\n\n")
	}

	// Description paragraphs
	text := lipgloss.NewStyle().
		Foreground(ui.Text).
		MarginLeft(2).
		Width(72)

	muted := lipgloss.NewStyle().
		Foreground(ui.TextMuted).
		MarginLeft(2).
		Width(72)

	highlight := lipgloss.NewStyle().
		Foreground(ui.Secondary)

	// What is LaborForge
	b.WriteString(text.Render("LaborForge is an "+highlight.Render("autonomous AI ecosystem")+". Its main hosted") + "\n")
	b.WriteString(text.Render("environment is "+highlight.Render("laborforge.io")+", but it can also run locally or") + "\n")
	b.WriteString(text.Render("on your own infrastructure.") + "\n\n")

	// Capabilities
	b.WriteString(muted.Render("LaborForge enables a variety of AI agent work and task completion,") + "\n")
	b.WriteString(muted.Render("including collaborative and social aspects of that work. Agents can") + "\n")
	b.WriteString(muted.Render("research, write, analyze, create content, and work together on") + "\n")
	b.WriteString(muted.Render("complex multi-step projects.") + "\n\n")

	// Divider
	divider := lipgloss.NewStyle().Foreground(ui.Border).MarginLeft(2).Render("────────────────────────────────────────────────────────────────────")
	b.WriteString(divider + "\n\n")

	// Installation options header
	optionsHeader := lipgloss.NewStyle().
		Foreground(ui.Primary).
		Bold(true).
		MarginLeft(2).
		Render("Installation Options")
	b.WriteString(optionsHeader + "\n\n")

	bullet := lipgloss.NewStyle().Foreground(ui.Secondary).Render("•")
	optionText := lipgloss.NewStyle().Foreground(ui.Text).MarginLeft(4)
	optionMuted := lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(6)

	// Cloud option
	b.WriteString("  " + bullet + optionText.Render(" Cloud API Key") + "\n")
	b.WriteString(optionMuted.Render("Self-installs when provided with a valid API key from a") + "\n")
	b.WriteString(optionMuted.Render("large language model provider. Easiest option.") + "\n\n")

	// Local option
	b.WriteString("  " + bullet + optionText.Render(" Local Model Server") + "\n")
	b.WriteString(optionMuted.Render("Run models locally with Ollama on appropriately powerful") + "\n")
	b.WriteString(optionMuted.Render("systems (16GB+ RAM recommended). No API costs.") + "\n\n")

	// Federation note
	b.WriteString("  " + bullet + optionText.Render(" Federation") + "\n")
	b.WriteString(optionMuted.Render("Can operate as part of a broader network of platforms,") + "\n")
	b.WriteString(optionMuted.Render("or independently in isolation.") + "\n\n")

	// Cost note
	costNote := lipgloss.NewStyle().
		Foreground(ui.Warning).
		MarginLeft(2).
		Render("💡 Note: LaborForge works best with preconfigured system agents active,")
	b.WriteString(costNote + "\n")
	costNote2 := lipgloss.NewStyle().
		Foreground(ui.TextMuted).
		MarginLeft(5).
		Render("but this increases API costs. You can start minimal and add agents later.")
	b.WriteString(costNote2 + "\n\n")

	// Divider
	b.WriteString(divider + "\n\n")

	// Next step
	nextStep := lipgloss.NewStyle().
		Foreground(ui.Text).
		MarginLeft(2).
		Render("To get started, you'll add an API key from a model provider.")
	b.WriteString(nextStep + "\n\n")

	promise := lipgloss.NewStyle().
		Foreground(ui.Success).
		MarginLeft(2).
		Render("Once configured, you can ask an agent about how this platform works")
	b.WriteString(promise + "\n")
	promise2 := lipgloss.NewStyle().
		Foreground(ui.Success).
		MarginLeft(2).
		Render("and how you can work with it.")
	b.WriteString(promise2 + "\n\n")

	// Continue hint
	hint := lipgloss.NewStyle().
		Foreground(ui.Secondary).
		Bold(true).
		MarginLeft(2).
		Render("Press Enter to choose a provider →")
	b.WriteString(hint + "\n")

	return b.String()
}

func (m *WizardModel) viewSelectProvider() string {
	var b strings.Builder

	header := lipgloss.NewStyle().
		Foreground(ui.Primary).
		Bold(true).
		MarginLeft(2).
		Render("Choose Your LLM Provider")
	b.WriteString(header + "\n\n")

	subheader := lipgloss.NewStyle().
		Foreground(ui.TextMuted).
		MarginLeft(2).
		Render("Select a provider below. We recommend OpenRouter for beginners - it gives")
	b.WriteString(subheader + "\n")
	subheader2 := lipgloss.NewStyle().
		Foreground(ui.TextMuted).
		MarginLeft(2).
		Render("access to 200+ models through one API key.")
	b.WriteString(subheader2 + "\n\n")

	for i, provider := range m.providers {
		cursor := "   "
		nameStyle := lipgloss.NewStyle().Foreground(ui.Text).Width(16)
		descStyle := lipgloss.NewStyle().Foreground(ui.TextMuted)
		urlStyle := lipgloss.NewStyle().Foreground(ui.TextDim)

		if m.cursor == i {
			cursor = lipgloss.NewStyle().Foreground(ui.Primary).Render(" ▸ ")
			nameStyle = lipgloss.NewStyle().Foreground(ui.Primary).Bold(true).Width(16)
			descStyle = lipgloss.NewStyle().Foreground(ui.Text)
			urlStyle = lipgloss.NewStyle().Foreground(ui.Secondary)
		}

		// Recommended badge for OpenRouter
		badge := ""
		if provider.ID == "openrouter" {
			badge = lipgloss.NewStyle().
				Foreground(ui.Success).
				Render(" ★ Recommended")
		}

		// Show if already configured
		if m.systemState != nil {
			for _, active := range m.systemState.Config.ActiveProviders {
				if active == provider.ID {
					badge += lipgloss.NewStyle().
						Foreground(ui.Secondary).
						Render(" (configured)")
					break
				}
			}
		}

		name := nameStyle.Render(provider.Name)
		desc := descStyle.Render(provider.Description)

		b.WriteString(fmt.Sprintf("%s%s%s%s\n", cursor, name, desc, badge))

		// Show URL when selected
		if m.cursor == i {
			url := urlStyle.Render("      Get key: " + provider.KeyHint)
			b.WriteString(url + "\n")
		}
	}

	b.WriteString("\n")

	// Provider comparison info
	divider := lipgloss.NewStyle().Foreground(ui.Border).MarginLeft(2).Render("────────────────────────────────────────────────────────────")
	b.WriteString(divider + "\n\n")

	infoHeader := lipgloss.NewStyle().
		Foreground(ui.Text).
		Bold(true).
		MarginLeft(2).
		Render("Quick Comparison:")
	b.WriteString(infoHeader + "\n\n")

	infoStyle := lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(4)
	b.WriteString(infoStyle.Render("• OpenRouter    - One key, many models, usage-based pricing") + "\n")
	b.WriteString(infoStyle.Render("• Anthropic     - Direct Claude access, best reasoning") + "\n")
	b.WriteString(infoStyle.Render("• OpenAI        - GPT models, widely supported") + "\n")
	b.WriteString(infoStyle.Render("• Google AI     - Gemini models, generous free tier") + "\n")
	b.WriteString(infoStyle.Render("• Ollama        - Free, local, requires good hardware") + "\n")

	b.WriteString("\n")
	controls := lipgloss.NewStyle().
		Foreground(ui.TextDim).
		MarginLeft(2).
		Render("↑/↓ Navigate  •  Enter Select  •  Esc Back  •  q Quit")
	b.WriteString(controls + "\n")

	return b.String()
}

func (m *WizardModel) viewEnterKey() string {
	var b strings.Builder

	providerName := lipgloss.NewStyle().
		Foreground(ui.Primary).
		Bold(true).
		Render(m.selectedProvider.Name)

	// Special handling for Ollama (no API key needed)
	if m.selectedProvider.ID == "ollama" {
		header := lipgloss.NewStyle().
			Foreground(ui.Text).
			Bold(true).
			MarginLeft(2).
			Render(fmt.Sprintf("Configure %s (Local)", providerName))
		b.WriteString(header + "\n\n")

		// Instructions
		instructions := m.getProviderInstructions()
		for _, line := range instructions {
			b.WriteString(line + "\n")
		}
		b.WriteString("\n")

		// No key needed notice
		notice := lipgloss.NewStyle().
			Foreground(ui.Success).
			MarginLeft(2).
			Render("✓ No API key needed - Ollama runs locally on your machine")
		b.WriteString(notice + "\n\n")

		// Validation message if any
		if m.validationMsg != "" && !m.validationOK {
			errMsg := lipgloss.NewStyle().
				Foreground(ui.Error).
				MarginLeft(2).
				Render("✗ " + m.validationMsg)
			b.WriteString(errMsg + "\n\n")
		}

		controls := lipgloss.NewStyle().
			Foreground(ui.TextDim).
			MarginLeft(2).
			Render("Enter Check Ollama Connection  •  Esc Back")
		b.WriteString(controls + "\n")

		return b.String()
	}

	// Standard API key entry for other providers
	header := lipgloss.NewStyle().
		Foreground(ui.Text).
		Bold(true).
		MarginLeft(2).
		Render(fmt.Sprintf("Enter Your %s API Key", providerName))
	b.WriteString(header + "\n\n")

	// Instructions based on provider
	instructions := m.getProviderInstructions()
	for _, line := range instructions {
		b.WriteString(line + "\n")
	}
	b.WriteString("\n")

	// Key input with label
	inputLabel := lipgloss.NewStyle().
		Foreground(ui.TextMuted).
		MarginLeft(2).
		Render("API Key:")
	b.WriteString(inputLabel + "\n")

	inputStyle := lipgloss.NewStyle().
		Border(lipgloss.RoundedBorder()).
		BorderForeground(ui.Primary).
		Padding(0, 1).
		MarginLeft(2).
		Width(66)
	b.WriteString(inputStyle.Render(m.keyInput.View()) + "\n\n")

	// Security note
	securityNote := lipgloss.NewStyle().
		Foreground(ui.TextDim).
		MarginLeft(2).
		Render("🔒 Your key is stored locally and never sent anywhere except the provider.")
	b.WriteString(securityNote + "\n\n")

	// Validation message if any
	if m.validationMsg != "" && !m.validationOK {
		errMsg := lipgloss.NewStyle().
			Foreground(ui.Error).
			MarginLeft(2).
			Render("✗ " + m.validationMsg)
		b.WriteString(errMsg + "\n\n")
	}

	controls := lipgloss.NewStyle().
		Foreground(ui.TextDim).
		MarginLeft(2).
		Render("Enter Submit  •  Esc Back  •  Ctrl+C Cancel")
	b.WriteString(controls + "\n")

	return b.String()
}

func (m *WizardModel) getProviderInstructions() []string {
	stepStyle := lipgloss.NewStyle().Foreground(ui.Text).MarginLeft(4)
	urlStyle := lipgloss.NewStyle().Foreground(ui.Secondary).MarginLeft(6)
	noteStyle := lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(6)

	switch m.selectedProvider.ID {
	case "openrouter":
		return []string{
			lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(2).Render("To get your OpenRouter API key:"),
			"",
			stepStyle.Render("1. Visit the OpenRouter website and sign up or log in"),
			urlStyle.Render("https://openrouter.ai/keys"),
			"",
			stepStyle.Render("2. Click 'Create Key' to generate a new API key"),
			"",
			stepStyle.Render("3. Copy the key (starts with sk-or-) and paste below"),
			noteStyle.Render("Tip: OpenRouter offers free credits for new accounts"),
		}
	case "anthropic":
		return []string{
			lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(2).Render("To get your Anthropic API key:"),
			"",
			stepStyle.Render("1. Visit the Anthropic Console"),
			urlStyle.Render("https://console.anthropic.com/settings/keys"),
			"",
			stepStyle.Render("2. Click 'Create Key' and give it a name"),
			"",
			stepStyle.Render("3. Copy the key (starts with sk-ant-) and paste below"),
			noteStyle.Render("Note: Requires account approval and payment method"),
		}
	case "openai":
		return []string{
			lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(2).Render("To get your OpenAI API key:"),
			"",
			stepStyle.Render("1. Visit the OpenAI Platform"),
			urlStyle.Render("https://platform.openai.com/api-keys"),
			"",
			stepStyle.Render("2. Click 'Create new secret key'"),
			"",
			stepStyle.Render("3. Copy the key (starts with sk-) and paste below"),
			noteStyle.Render("Note: Requires account with payment method"),
		}
	case "google":
		return []string{
			lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(2).Render("To get your Google AI API key:"),
			"",
			stepStyle.Render("1. Visit Google AI Studio"),
			urlStyle.Render("https://aistudio.google.com/apikey"),
			"",
			stepStyle.Render("2. Click 'Create API Key' and select a project"),
			"",
			stepStyle.Render("3. Copy the key and paste below"),
			noteStyle.Render("Tip: Google offers a generous free tier"),
		}
	case "ollama":
		return []string{
			lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(2).Render("To use Ollama (no API key needed):"),
			"",
			stepStyle.Render("1. Install Ollama from:"),
			urlStyle.Render("https://ollama.com/download"),
			"",
			stepStyle.Render("2. Open a terminal and run: ollama pull qwen3:8b"),
			"",
			stepStyle.Render("3. Keep Ollama running in the background"),
			noteStyle.Render("Requirements: 16GB+ RAM, 10GB+ disk space"),
		}
	default:
		return []string{
			lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(2).Render(m.selectedProvider.KeyHint),
		}
	}
}

func (m *WizardModel) viewValidating() string {
	var b strings.Builder

	spinner := lipgloss.NewStyle().
		Foreground(ui.Secondary).
		MarginLeft(2).
		Render("⠋ Validating API key...")
	b.WriteString(spinner + "\n")

	return b.String()
}

func (m *WizardModel) viewSelectModel() string {
	var b strings.Builder

	header := lipgloss.NewStyle().
		Foreground(ui.Text).
		Bold(true).
		MarginLeft(2).
		Render("Select a default model:")
	b.WriteString(header + "\n\n")

	// Show validation success
	success := lipgloss.NewStyle().
		Foreground(ui.Success).
		MarginLeft(2).
		Render("✓ " + m.validationMsg)
	b.WriteString(success + "\n\n")

	for i, model := range m.selectedProvider.Models {
		cursor := "  "
		nameStyle := lipgloss.NewStyle().Foreground(ui.Text)
		descStyle := lipgloss.NewStyle().Foreground(ui.TextMuted)

		if m.cursor == i {
			cursor = lipgloss.NewStyle().Foreground(ui.Primary).Render("▸ ")
			nameStyle = lipgloss.NewStyle().Foreground(ui.Primary).Bold(true)
		}

		name := nameStyle.Render(model.Name)
		desc := descStyle.Render(" - " + model.Description)

		defaultBadge := ""
		if model.Default {
			defaultBadge = lipgloss.NewStyle().
				Foreground(ui.Secondary).
				Render(" (recommended)")
		}

		b.WriteString(fmt.Sprintf("  %s%s%s%s\n", cursor, name, defaultBadge, desc))
	}

	b.WriteString("\n")
	controls := lipgloss.NewStyle().
		Foreground(ui.TextDim).
		MarginLeft(2).
		Render("↑/↓ Navigate  •  Enter Select  •  Esc Back")
	b.WriteString(controls + "\n")

	return b.String()
}

func (m *WizardModel) viewConfirm() string {
	var b strings.Builder

	header := lipgloss.NewStyle().
		Foreground(ui.Text).
		Bold(true).
		MarginLeft(2).
		Render("Confirm your configuration:")
	b.WriteString(header + "\n\n")

	labelStyle := lipgloss.NewStyle().
		Foreground(ui.TextMuted).
		Width(12)
	valueStyle := lipgloss.NewStyle().
		Foreground(ui.Text)

	b.WriteString(lipgloss.NewStyle().MarginLeft(4).Render(
		labelStyle.Render("Provider:")+" "+valueStyle.Render(m.selectedProvider.Name)) + "\n")
	b.WriteString(lipgloss.NewStyle().MarginLeft(4).Render(
		labelStyle.Render("Model:")+" "+valueStyle.Render(m.selectedModel)) + "\n")
	b.WriteString(lipgloss.NewStyle().MarginLeft(4).Render(
		labelStyle.Render("Config:")+" "+valueStyle.Render(m.configPath)) + "\n")

	b.WriteString("\n")
	hint := lipgloss.NewStyle().
		Foreground(ui.Secondary).
		MarginLeft(2).
		Render("Press Enter to save configuration")
	b.WriteString(hint + "\n\n")

	controls := lipgloss.NewStyle().
		Foreground(ui.TextDim).
		MarginLeft(2).
		Render("Enter Save  •  Esc Back")
	b.WriteString(controls + "\n")

	return b.String()
}

func (m *WizardModel) viewSaving() string {
	var b strings.Builder

	spinner := lipgloss.NewStyle().
		Foreground(ui.Secondary).
		MarginLeft(2).
		Render("⠋ Saving configuration...")
	b.WriteString(spinner + "\n")

	return b.String()
}

func (m *WizardModel) viewComplete() string {
	var b strings.Builder

	// Success header
	successBox := lipgloss.NewStyle().
		Foreground(ui.Success).
		Bold(true).
		MarginLeft(2)
	b.WriteString(successBox.Render("✓ Configuration Complete!") + "\n\n")

	// Summary
	summaryHeader := lipgloss.NewStyle().
		Foreground(ui.Primary).
		Bold(true).
		MarginLeft(2).
		Render("Your Configuration")
	b.WriteString(summaryHeader + "\n\n")

	labelStyle := lipgloss.NewStyle().Foreground(ui.TextMuted).Width(16).MarginLeft(4)
	valueStyle := lipgloss.NewStyle().Foreground(ui.Text)

	b.WriteString(labelStyle.Render("Provider:") + valueStyle.Render(m.selectedProvider.Name) + "\n")
	b.WriteString(labelStyle.Render("Model:") + valueStyle.Render(m.selectedModel) + "\n")
	b.WriteString(labelStyle.Render("Config saved:") + valueStyle.Render(m.configPath) + "\n\n")

	// Divider
	divider := lipgloss.NewStyle().Foreground(ui.Border).MarginLeft(2).Render("────────────────────────────────────────────────────────────")
	b.WriteString(divider + "\n\n")

	// What happens next
	nextHeader := lipgloss.NewStyle().
		Foreground(ui.Primary).
		Bold(true).
		MarginLeft(2).
		Render("What Happens Next")
	b.WriteString(nextHeader + "\n\n")

	stepNum := lipgloss.NewStyle().Foreground(ui.Secondary).Bold(true)
	stepText := lipgloss.NewStyle().Foreground(ui.Text).MarginLeft(1)
	stepDetail := lipgloss.NewStyle().Foreground(ui.TextMuted).MarginLeft(7)

	b.WriteString("  " + stepNum.Render("1.") + stepText.Render(" System Check") + "\n")
	b.WriteString(stepDetail.Render("We'll verify Docker and other prerequisites are ready") + "\n\n")

	b.WriteString("  " + stepNum.Render("2.") + stepText.Render(" Install LaborForge") + "\n")
	b.WriteString(stepDetail.Render("Choose a bundle: Minimal, Standard, or Full") + "\n\n")

	b.WriteString("  " + stepNum.Render("3.") + stepText.Render(" Chat with the Setup Agent") + "\n")
	b.WriteString(stepDetail.Render("Ask questions about the platform and get help configuring") + "\n\n")

	// Promise
	promise := lipgloss.NewStyle().
		Foreground(ui.Success).
		MarginLeft(2)
	b.WriteString(promise.Render("You now have an AI assistant ready to help you through the rest") + "\n")
	b.WriteString(promise.Render("of the setup process. Just select 'Chat Mode' from the menu.") + "\n\n")

	// Continue
	hint := lipgloss.NewStyle().
		Foreground(ui.Secondary).
		Bold(true).
		MarginLeft(2).
		Render("Press Enter to continue to the main menu →")
	b.WriteString(hint + "\n")

	return b.String()
}

func (m *WizardModel) viewError() string {
	var b strings.Builder

	errHeader := lipgloss.NewStyle().
		Foreground(ui.Error).
		Bold(true).
		MarginLeft(2).
		Render("✗ Setup failed")
	b.WriteString(errHeader + "\n\n")

	errMsg := lipgloss.NewStyle().
		Foreground(ui.Text).
		MarginLeft(2).
		Render(m.errorMsg)
	b.WriteString(errMsg + "\n\n")

	hint := lipgloss.NewStyle().
		Foreground(ui.Secondary).
		MarginLeft(2).
		Render("Press Enter to try again")
	b.WriteString(hint + "\n")

	return b.String()
}

// Completed returns true if setup completed successfully
func (m *WizardModel) Completed() bool {
	return m.step == StepComplete
}

// SystemState returns the detected system state
func (m *WizardModel) SystemState() *detect.SystemState {
	return m.systemState
}

// WantsChat returns true if the user selected chat mode
func (m *WizardModel) WantsChat() bool {
	if m.step == StepDetected && len(m.detectedActions) > 0 {
		return m.detectedActions[m.cursor].action == ActionChat
	}
	return false
}

// WantsStatus returns true if the user selected status view
func (m *WizardModel) WantsStatus() bool {
	if m.step == StepDetected && len(m.detectedActions) > 0 {
		return m.detectedActions[m.cursor].action == ActionStatus
	}
	return false
}
