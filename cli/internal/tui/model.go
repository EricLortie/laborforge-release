package tui

import (
	"fmt"
	"strings"
	"time"

	"github.com/charmbracelet/bubbles/textarea"
	"github.com/charmbracelet/bubbles/viewport"
	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"
	"github.com/laborforge/cli/internal/config"
	"github.com/laborforge/cli/internal/llm"
	"github.com/laborforge/cli/internal/tools"
	"github.com/laborforge/cli/internal/ui"
	"github.com/laborforge/cli/internal/ui/text"
)

// Message represents a chat message
type Message struct {
	Role       string // "user", "assistant", "system", "tool"
	Content    string
	ToolCalls  []llm.ToolCall // For assistant messages with tool invocations
	ToolCallID string         // For tool result messages
}

// Model is the main TUI model
type Model struct {
	config   *config.Config
	llm      llm.Client
	tools    *tools.Registry
	messages []Message

	viewport viewport.Model
	textarea textarea.Model

	width  int
	height int

	waiting      bool
	quitting     bool
	spinnerFrame int

	// Optional initial context for contextual chat sessions
	initialContext string
	autoPrompt     string // Auto-send this prompt on start

	// Caller-supplied system prompt (Admin's persona, loaded from
	// imports/packages/agents/admin/agent.yaml in the offline path).
	// When empty, a minimal hardcoded fallback is used so the CLI still
	// works in a checkout where the package is missing.
	customSystemPrompt string

	// Streaming state
	streaming       bool                   // True when actively streaming
	partialContent  string                 // Accumulated content during streaming
	streamingMsgIdx int                    // Index of the message being streamed
	streamChan      <-chan llm.StreamChunk // Active stream channel

	// Telemetry for debugging
	telemetry        *Telemetry
	requestStartTime time.Time // When the current LLM request started

	// Current agent display name. Defaults to "Admin" (the CLI's chat agent
	// both online and offline). Online path overrides with whatever the
	// platform returns from `/api/public/agents/<slug>/info`.
	agentDisplayName string
}

// ModelOption is a functional option for configuring the Model
type ModelOption func(*Model)

// WithInitialContext sets context that will be included in the system prompt
func WithInitialContext(context string) ModelOption {
	return func(m *Model) {
		m.initialContext = context
	}
}

// WithAutoPrompt sets a prompt that will be automatically sent on start
func WithAutoPrompt(prompt string) ModelOption {
	return func(m *Model) {
		m.autoPrompt = prompt
	}
}

// WithSystemPrompt installs a caller-supplied system prompt for the
// LLM chat. The CLI's offline path loads Admin's persona+instructions
// from `imports/packages/agents/admin/agent.yaml` and passes the
// assembled prompt here, so Admin's voice is preserved whether the
// platform is online or not. When this option isn't used, the TUI
// falls back to a minimal default — the CLI still works, just less
// in-character.
func WithSystemPrompt(prompt string) ModelOption {
	return func(m *Model) {
		m.customSystemPrompt = prompt
	}
}

// NewModel creates a new TUI model
func NewModel(cfg *config.Config, llmClient llm.Client, registry *tools.Registry, opts ...ModelOption) *Model {
	ta := textarea.New()
	ta.Placeholder = "Type a message..."
	ta.Focus()
	ta.CharLimit = 4096
	ta.SetWidth(80)
	ta.SetHeight(3)
	ta.ShowLineNumbers = false

	vp := viewport.New(80, 20)
	vp.SetContent("")

	m := &Model{
		config:    cfg,
		llm:       llmClient,
		tools:     registry,
		messages:  []Message{},
		viewport:  vp,
		textarea:  ta,
		telemetry: NewTelemetry(),
		// Admin is the CLI's chat agent both online and offline. The
		// online path overrides this below with whatever the platform
		// returns from `/api/public/agents/admin/info`; the offline
		// path uses the bundled package YAML loaded by the caller.
		agentDisplayName: "Admin",
	}

	// Apply options
	for _, opt := range opts {
		opt(m)
	}

	// Add welcome message - contextual based on mode and context
	// When we have initialContext (e.g., reset results), DON'T show a hardcoded welcome.
	// Instead, the agent will initiate based on the context via agentInitiateMsg.
	var welcomeContent string
	if m.initialContext != "" {
		// No hardcoded welcome - agent will generate first message based on context
		welcomeContent = ""
	} else if lfClient, ok := m.llm.(*llm.LaborForgeClient); ok && !lfClient.HasAgent() {
		// Connected to platform but no healthy agents
		welcomeContent = `Connected to LaborForge platform, but no agents are currently healthy.

All agents may be degraded or disabled. You can:
  → /agents - List all agents and their status
  → /switch <slug> - Try connecting to a specific agent

Commands: /help, /agents, /switch, /export, /stats
Type 'exit' or press Ctrl+C to quit.`
	} else {
		welcomeContent = `Hey — I'm Admin, your LaborForge ops director, here in your terminal.

The platform API isn't reachable right now, so I'm running in offline mode:
local toolkit only (Docker, filesystem, lifecycle, prereqs). My usual
memory and platform tools come back as soon as the ecosystem is up — that
should be your first move, and I can walk you through it.

Things I can help with right now:

  → "Bring up the dev stack" / "lf reset --profile=dev"
  → "Is Docker running?" / "What prereqs am I missing?"
  → "The api container won't start — what's wrong?"
  → "Walk me through a clean install"

Commands: /help, /agents, /switch, /export, /stats
Type 'exit' or press Ctrl+C to quit.`
	}

	// Only add welcome message if we have content
	// (skip when initialContext is present - agent will initiate instead)
	if welcomeContent != "" {
		m.messages = append(m.messages, Message{
			Role:    "assistant",
			Content: welcomeContent,
		})
	}

	// Initialize telemetry and agent name based on LLM client type
	if lfClient, ok := m.llm.(*llm.LaborForgeClient); ok {
		m.telemetry.UsingPlatform = true
		agentID, agentSlug := lfClient.GetCurrentAgent()
		if agentID != 0 {
			m.telemetry.AgentSlug = agentSlug
			// Try to get full agent info for display name
			if agent, err := lfClient.GetAgent(agentSlug); err == nil {
				m.agentDisplayName = agent.Name
				m.telemetry.AgentName = agent.Name
			}
		}
	}

	return m
}

// tickMsg is sent for spinner animation
type tickMsg time.Time

func tickCmd() tea.Cmd {
	return tea.Tick(100*time.Millisecond, func(t time.Time) tea.Msg {
		return tickMsg(t)
	})
}

// autoPromptMsg triggers the auto-prompt after a short delay
type autoPromptMsg struct{}

// agentInitiateMsg triggers the agent to initiate conversation based on context
type agentInitiateMsg struct{}

// Init initializes the model
func (m *Model) Init() tea.Cmd {
	cmds := []tea.Cmd{textarea.Blink, tickCmd()}

	// If we have initial context (e.g., reset results), let the agent initiate
	// the conversation based on that context instead of using a hardcoded prompt
	if m.initialContext != "" {
		cmds = append(cmds, func() tea.Msg {
			return agentInitiateMsg{}
		})
	} else if m.autoPrompt != "" {
		// Fallback to auto-prompt for other scenarios
		cmds = append(cmds, func() tea.Msg {
			return autoPromptMsg{}
		})
	}

	return tea.Batch(cmds...)
}

// Update handles messages
func (m *Model) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	var (
		tiCmd tea.Cmd
		vpCmd tea.Cmd
	)

	m.textarea, tiCmd = m.textarea.Update(msg)
	m.viewport, vpCmd = m.viewport.Update(msg)

	switch msg := msg.(type) {
	case tea.KeyMsg:
		switch msg.Type {
		case tea.KeyCtrlC, tea.KeyEsc:
			m.quitting = true
			return m, tea.Quit

		case tea.KeyEnter:
			if m.waiting {
				return m, nil
			}

			input := strings.TrimSpace(m.textarea.Value())
			if input == "" {
				return m, nil
			}

			// Check for exit commands
			if input == "exit" || input == "quit" || input == "q" {
				m.quitting = true
				return m, tea.Quit
			}

			// Check for slash commands
			if cmd := ParseSlashCommand(input); cmd != nil {
				return m.handleSlashCommand(cmd)
			}

			// Add user message
			m.messages = append(m.messages, Message{
				Role:    "user",
				Content: input,
			})

			// Clear input
			m.textarea.Reset()

			// Update viewport
			m.updateViewport()

			// Process message
			m.waiting = true
			m.requestStartTime = time.Now()
			return m, m.processMessage(input)
		}

	case tea.WindowSizeMsg:
		m.width = msg.Width
		m.height = msg.Height

		// Calculate viewport size accounting for:
		// - Header: 1 line
		// - Chat box border+padding: 4 lines (2 border + 2 padding)
		// - Activity status line: 1 line
		// - Input box border: 2 lines
		// - Input textarea: 3 lines
		// - Status bar: 1 line
		// Total reserved: 12 lines
		reservedHeight := 12
		m.viewport.Width = msg.Width - 6 // Account for chat box padding (2) + border (2) + margin
		m.viewport.Height = msg.Height - reservedHeight
		if m.viewport.Height < 5 {
			m.viewport.Height = 5 // Minimum viewport height
		}
		m.textarea.SetWidth(msg.Width - 6)

		// Update markdown renderer width
		SetMarkdownWidth(m.viewport.Width - 4)

		m.updateViewport()

	case llmResponseMsg:
		m.waiting = false
		// Record response time
		if !m.requestStartTime.IsZero() {
			m.telemetry.RecordResponseTime(time.Since(m.requestStartTime))
			m.requestStartTime = time.Time{}
		}
		if msg.err != nil {
			m.telemetry.RecordError("llm_response", msg.err.Error())
			m.messages = append(m.messages, Message{
				Role:    "system",
				Content: "Error: " + msg.err.Error(),
			})
		} else {
			// Store assistant message with tool calls if present
			m.messages = append(m.messages, Message{
				Role:      "assistant",
				Content:   msg.content,
				ToolCalls: msg.toolCalls,
			})

			// Handle tool calls
			if len(msg.toolCalls) > 0 {
				return m, m.executeTools(msg.toolCalls)
			}
		}
		m.updateViewport()

	case toolResultMsg:
		m.waiting = false
		if msg.err != nil {
			m.telemetry.RecordError("tool_result", msg.err.Error())
			m.messages = append(m.messages, Message{
				Role:    "system",
				Content: "Tool error: " + msg.err.Error(),
			})
		} else {
			// Record telemetry and add each tool result
			for _, tr := range msg.results {
				m.telemetry.RecordToolExecution(tr.toolName, tr.duration, tr.success, tr.errMsg)
				m.messages = append(m.messages, Message{
					Role:       "tool",
					Content:    tr.result,
					ToolCallID: tr.toolCallID,
				})
			}
		}
		m.updateViewport()

	case streamStartMsg:
		// Store the channel and start reading chunks
		m.streamChan = msg.chunks
		return m, waitForStreamChunk(m.streamChan)

	case streamChunkMsg:
		if msg.err != nil {
			m.waiting = false
			m.streaming = false
			m.streamChan = nil
			m.telemetry.RecordError("streaming", msg.err.Error())
			m.telemetry.StreamingUsed = true
			m.messages = append(m.messages, Message{
				Role:    "system",
				Content: "Error: " + msg.err.Error(),
			})
			m.updateViewport()
			return m, nil
		}

		if msg.done {
			// Stream finished - record response time
			m.waiting = false
			m.streaming = false
			m.streamChan = nil
			if !m.requestStartTime.IsZero() {
				m.telemetry.RecordResponseTime(time.Since(m.requestStartTime))
				m.requestStartTime = time.Time{}
			}

			// Finalize the streaming message with tool calls
			if m.streamingMsgIdx >= 0 && m.streamingMsgIdx < len(m.messages) {
				m.messages[m.streamingMsgIdx].ToolCalls = msg.toolCalls
			}
			m.partialContent = ""
			m.updateViewport()

			// Handle tool calls if present
			if len(msg.toolCalls) > 0 {
				m.waiting = true
				return m, m.executeTools(msg.toolCalls)
			}
			return m, nil
		}

		// Accumulate streaming content
		m.partialContent += msg.content

		// Update the streaming message in place
		if m.streamingMsgIdx >= 0 && m.streamingMsgIdx < len(m.messages) {
			m.messages[m.streamingMsgIdx].Content = m.partialContent
			m.updateViewport()
		}

		// Continue reading from the stream
		if m.streamChan != nil {
			return m, waitForStreamChunk(m.streamChan)
		}
		return m, nil

	case tickMsg:
		if m.waiting || m.streaming {
			m.spinnerFrame++
		}
		return m, tickCmd()

	case autoPromptMsg:
		if m.autoPrompt != "" && !m.waiting {
			// Add the auto-prompt as a user message
			m.messages = append(m.messages, Message{
				Role:    "user",
				Content: m.autoPrompt,
			})
			m.updateViewport()
			m.waiting = true
			m.requestStartTime = time.Now()
			prompt := m.autoPrompt
			m.autoPrompt = "" // Clear to prevent re-triggering
			return m, m.processMessage(prompt)
		}

	case agentInitiateMsg:
		// Agent initiates the conversation based on context (no fake user message)
		if m.initialContext != "" && !m.waiting {
			m.waiting = true
			m.requestStartTime = time.Now()
			return m, m.processAgentInitiation()
		}
	}

	return m, tea.Batch(tiCmd, vpCmd)
}

// View renders the TUI
func (m *Model) View() string {
	if m.quitting {
		// Styled goodbye message
		goodbye := lipgloss.NewStyle().
			Foreground(ui.Primary).
			Bold(true).
			Render("Thanks for using LaborForge!")
		hint := lipgloss.NewStyle().
			Foreground(ui.TextMuted).
			Render("Run 'laborforge' to start again.")
		return "\n" + goodbye + "\n" + hint + "\n\n"
	}

	// Header with gradient banner
	header := RenderHeader(m.width)

	// Chat area with styled border
	chat := m.viewport.View()

	// Activity status line - always present, shows state
	var activityLine string
	if m.streaming {
		activityLine = RenderStreamingStatus(m.spinnerFrame)
	} else if m.waiting {
		activityLine = RenderActivityStatus(m.spinnerFrame, true)
	} else {
		activityLine = RenderActivityStatus(0, false)
	}

	// Input area - always visible, styled based on state
	var inputBox string
	if m.waiting {
		// Dimmed input while waiting (still visible but indicates disabled)
		inputBox = inputDisabledStyle.Render(m.textarea.View())
	} else {
		inputBox = inputFocusedStyle.Render(m.textarea.View())
	}

	// Status bar
	status := RenderStatusBar(m.width)

	return lipgloss.JoinVertical(
		lipgloss.Left,
		header,
		chatBoxStyle.Render(chat),
		activityLine,
		inputBox,
		status,
	)
}

func (m *Model) updateViewport() {
	var content strings.Builder

	// Calculate wrap width (viewport width minus padding for message indent)
	wrapWidth := m.viewport.Width - 4
	if wrapWidth < 40 {
		wrapWidth = 40
	}

	for _, msg := range m.messages {
		switch msg.Role {
		case "user":
			// Wrap user messages manually
			wrappedContent := text.WrapPreserveIndent(msg.Content, wrapWidth)
			content.WriteString(RenderUserMessage(wrappedContent))
		case "assistant":
			// Glamour handles wrapping for assistant messages
			content.WriteString(RenderAssistantMessage(msg.Content, m.agentDisplayName))
		case "system":
			wrappedContent := text.WrapPreserveIndent(msg.Content, wrapWidth)
			content.WriteString(RenderSystemMessage(wrappedContent))
		case "tool":
			wrappedContent := text.WrapPreserveIndent(msg.Content, wrapWidth)
			content.WriteString(RenderToolResult(wrappedContent))
		}
		content.WriteString("\n\n")
	}

	m.viewport.SetContent(content.String())
	m.viewport.GotoBottom()
}

// llmResponseMsg is sent when LLM responds
type llmResponseMsg struct {
	content   string
	toolCalls []llm.ToolCall
	err       error
}

// streamChunkMsg is sent for each streaming chunk
type streamChunkMsg struct {
	content   string
	toolCalls []llm.ToolCall
	done      bool
	err       error
}

// toolResult represents a single tool execution result
type toolResult struct {
	toolCallID string
	toolName   string
	result     string
	duration   time.Duration
	success    bool
	errMsg     string
}

// toolResultMsg is sent when tools complete
type toolResultMsg struct {
	results []toolResult // Multiple tool results with IDs
	display string       // Formatted display string for the UI
	err     error
}

// fallbackSystemPrompt is the minimal default used when the caller didn't
// supply one via WithSystemPrompt (e.g. running outside a LaborForge
// checkout, or before the persona loader has been hooked up). When the
// CLI runs from a normal checkout, the caller in `internal/app/app.go`
// loads Admin's full persona from `imports/packages/agents/admin/agent.yaml`
// and passes it through WithSystemPrompt — that path is the normal one.
const fallbackSystemPrompt = `You are Admin, the LaborForge platform's ops director, currently running
in the LaborForge CLI without an active connection to the platform API.

Your toolkit is restricted to local CLI operations: Docker/Compose
lifecycle, filesystem inspection, prerequisite detection, health
diagnostics. Memory, MCP tools, and other agents become available once
the platform is up — bringing it online is the operator's top priority
if it isn't already.

Format guidance:
- Concise and well-structured
- Markdown is rendered in the terminal (headers, **bold**, code blocks,
  lists)
- Lead with the action when the operator's intent is clear`

func (m *Model) processMessage(input string) tea.Cmd {
	// Build messages for LLM
	messages := make([]llm.Message, 0, len(m.messages)+2)

	// System prompt — Admin's full persona when the caller loaded it from
	// the bundled package (offline path in `internal/app/app.go`),
	// otherwise the minimal fallback. The online path doesn't reach this
	// branch — `LaborForgeClient` builds its prompt server-side via the
	// platform's UnifiedPromptBuilder.
	systemContent := m.customSystemPrompt
	if strings.TrimSpace(systemContent) == "" {
		systemContent = fallbackSystemPrompt
	}
	if m.initialContext != "" {
		systemContent = systemContent + "\n\n" + m.initialContext
	}
	messages = append(messages, llm.Message{
		Role:    "system",
		Content: systemContent,
	})

	for _, msg := range m.messages {
		messages = append(messages, llm.Message{
			Role:       msg.Role,
			Content:    msg.Content,
			ToolCalls:  msg.ToolCalls,
			ToolCallID: msg.ToolCallID,
		})
	}

	// Get tool definitions
	toolDefs := m.tools.GetDefinitions()

	// Check if client supports streaming
	if streamClient, ok := m.llm.(llm.StreamingClient); ok && streamClient.SupportsStreaming() {
		return m.processMessageStreaming(streamClient, messages, toolDefs)
	}

	// Fall back to non-streaming
	return func() tea.Msg {
		response, err := m.llm.Chat(messages, toolDefs)
		if err != nil {
			return llmResponseMsg{err: err}
		}

		return llmResponseMsg{
			content:   response.Content,
			toolCalls: response.ToolCalls,
		}
	}
}

// processAgentInitiation triggers the agent to initiate conversation based on context.
// Unlike processMessage, this doesn't require a user message - the agent speaks first.
func (m *Model) processAgentInitiation() tea.Cmd {
	// Build system prompt with context and initiation instruction. Same
	// rule as processMessage: prefer the caller-supplied persona prompt
	// (Admin loaded from the bundled package), fall back to the minimal
	// default only when nothing was supplied.
	base := m.customSystemPrompt
	if strings.TrimSpace(base) == "" {
		base = fallbackSystemPrompt
	}
	systemContent := base + "\n\n" + m.initialContext + `

IMPORTANT: You are initiating this conversation. The user has just completed an operation
(shown in the context above) using the LaborForge CLI launcher. Analyze the results and speak first to:
1. Summarize what happened (successes, any issues)
2. Highlight anything that needs attention
3. Let them know you're here to answer questions about the installed platform

CONTEXT: This is a review session after a CLI operation (reset/seed/install). You are the
platform's Admin agent running inside the installed LaborForge stack. You have access to
your platform MCP tools (diagnostics, admin operations, etc.) but NOT the CLI launcher tools.
If the user needs to run more CLI operations (reset, docker commands, etc.), they should
exit this chat and use the CLI menu or run commands directly.

Be concise but informative. Start your response directly - don't say "Based on the context..."
or similar meta-commentary. Just analyze and present the information naturally.`

	messages := []llm.Message{
		{Role: "system", Content: systemContent},
		// Add a minimal "user" message to trigger assistant response
		// This is a technical requirement for most LLM APIs
		{Role: "user", Content: "Go ahead."},
	}

	// Get tool definitions (agent may want to use tools)
	toolDefs := m.tools.GetDefinitions()

	// Check if client supports streaming
	if streamClient, ok := m.llm.(llm.StreamingClient); ok && streamClient.SupportsStreaming() {
		return m.processMessageStreaming(streamClient, messages, toolDefs)
	}

	// Fall back to non-streaming
	return func() tea.Msg {
		response, err := m.llm.Chat(messages, toolDefs)
		if err != nil {
			return llmResponseMsg{err: err}
		}

		return llmResponseMsg{
			content:   response.Content,
			toolCalls: response.ToolCalls,
		}
	}
}

func (m *Model) processMessageStreaming(client llm.StreamingClient, messages []llm.Message, tools []llm.ToolDefinition) tea.Cmd {
	// Add placeholder message for streaming content
	m.streaming = true
	m.telemetry.StreamingUsed = true
	m.partialContent = ""
	m.messages = append(m.messages, Message{
		Role:    "assistant",
		Content: "",
	})
	m.streamingMsgIdx = len(m.messages) - 1
	m.updateViewport()

	return func() tea.Msg {
		// Start streaming
		chunks, err := client.ChatStream(messages, tools)
		if err != nil {
			return streamChunkMsg{err: err}
		}

		// Return message with the channel to start processing
		return streamStartMsg{chunks: chunks}
	}
}

// streamStartMsg signals that streaming has started
type streamStartMsg struct {
	chunks <-chan llm.StreamChunk
}

// waitForStreamChunk creates a command that waits for the next chunk
func waitForStreamChunk(chunks <-chan llm.StreamChunk) tea.Cmd {
	return func() tea.Msg {
		chunk, ok := <-chunks
		if !ok {
			// Channel closed
			return streamChunkMsg{done: true}
		}

		if chunk.Error != nil {
			return streamChunkMsg{err: chunk.Error}
		}

		if chunk.Done {
			return streamChunkMsg{
				done:      true,
				toolCalls: chunk.ToolCalls,
			}
		}

		return streamChunkMsg{
			content: chunk.Content,
		}
	}
}

func (m *Model) executeTools(toolCalls []llm.ToolCall) tea.Cmd {
	return func() tea.Msg {
		var display strings.Builder
		var toolResults []toolResult

		for i, tc := range toolCalls {
			if i > 0 {
				display.WriteString("\n")
			}

			// Tool name with icon
			toolNameStyled := lipgloss.NewStyle().
				Foreground(ui.Secondary).
				Bold(true).
				Render(tc.Name)
			display.WriteString("⚡ Running " + toolNameStyled + "\n")

			// Time the execution
			startTime := time.Now()
			result, err := m.tools.Execute(tc.Name, tc.Arguments)
			duration := time.Since(startTime)

			if err != nil {
				errMsg := lipgloss.NewStyle().
					Foreground(ui.Error).
					Render("  ✗ " + err.Error())
				display.WriteString(errMsg + "\n")
				// Still add a tool result for the error so the LLM knows what happened
				toolResults = append(toolResults, toolResult{
					toolCallID: tc.ID,
					toolName:   tc.Name,
					result:     "Error: " + err.Error(),
					duration:   duration,
					success:    false,
					errMsg:     err.Error(),
				})
				continue
			}

			var resultContent string
			var success bool
			var errText string

			if result.Success {
				success = true
				successIcon := lipgloss.NewStyle().
					Foreground(ui.Success).
					Render("  ✓")
				display.WriteString(successIcon + " Success\n")
				if result.Message != "" {
					msg := lipgloss.NewStyle().
						Foreground(ui.TextMuted).
						Render("  " + result.Message)
					display.WriteString(msg + "\n")
					resultContent = result.Message
				} else {
					resultContent = "Success"
				}
			} else {
				success = false
				errText = result.Error
				errIcon := lipgloss.NewStyle().
					Foreground(ui.Error).
					Render("  ✗")
				errStyled := lipgloss.NewStyle().
					Foreground(ui.Error).
					Render(result.Error)
				display.WriteString(errIcon + " " + errStyled + "\n")
				resultContent = "Error: " + result.Error
			}

			toolResults = append(toolResults, toolResult{
				toolCallID: tc.ID,
				toolName:   tc.Name,
				result:     resultContent,
				duration:   duration,
				success:    success,
				errMsg:     errText,
			})
		}

		return toolResultMsg{
			results: toolResults,
			display: display.String(),
		}
	}
}

// handleSlashCommand processes slash commands
func (m *Model) handleSlashCommand(cmd *SlashCommand) (tea.Model, tea.Cmd) {
	switch cmd.Name {
	case "export", "debug":
		return m.handleExportCommand(cmd)
	case "help", "?":
		return m.handleHelpCommand()
	case "clear":
		return m.handleClearCommand()
	case "stats":
		return m.handleStatsCommand()
	case "agents":
		return m.handleAgentsCommand()
	case "switch", "agent":
		return m.handleSwitchAgentCommand(cmd)
	default:
		m.messages = append(m.messages, Message{
			Role:    "system",
			Content: "Unknown command: /" + cmd.Name + ". Type /help for available commands.",
		})
		m.textarea.Reset()
		m.updateViewport()
		return m, nil
	}
}

// handleExportCommand exports debug info to a file
func (m *Model) handleExportCommand(cmd *SlashCommand) (tea.Model, tea.Cmd) {
	// Parse count argument (default to all messages)
	count := 0 // 0 means all
	if len(cmd.Args) > 0 {
		if n, err := parseInt(cmd.Args[0]); err == nil && n > 0 {
			count = n
		}
	}

	// Export debug info
	filepath, err := ExportDebugInfo(m.messages, m.telemetry, m.initialContext, count)

	m.textarea.Reset()

	if err != nil {
		m.messages = append(m.messages, Message{
			Role:    "system",
			Content: "Export failed: " + err.Error(),
		})
	} else {
		msgCount := len(m.messages)
		if count > 0 && count < msgCount {
			msgCount = count
		}
		m.messages = append(m.messages, Message{
			Role:    "system",
			Content: "Exported " + intToStr(msgCount) + " messages and telemetry to:\n" + filepath,
		})
	}

	m.updateViewport()
	return m, nil
}

// handleHelpCommand shows available commands
func (m *Model) handleHelpCommand() (tea.Model, tea.Cmd) {
	helpText := `**Available Commands:**

/agents         - List available platform agents
/switch <name>  - Switch to a different agent
/export [n]     - Export last n messages and telemetry to a debug file
/debug [n]      - Alias for /export
/stats          - Show session statistics
/clear          - Clear the chat history
/help           - Show this help message

**Shortcuts:**
- exit, quit, q - Exit the chat
- Ctrl+C, Esc   - Exit immediately`

	m.messages = append(m.messages, Message{
		Role:    "assistant",
		Content: helpText,
	})
	m.textarea.Reset()
	m.updateViewport()
	return m, nil
}

// handleClearCommand clears the chat history
func (m *Model) handleClearCommand() (tea.Model, tea.Cmd) {
	// Keep only a fresh welcome message
	m.messages = []Message{{
		Role:    "assistant",
		Content: "Chat cleared. How can I help you?",
	}}
	m.textarea.Reset()
	m.updateViewport()
	return m, nil
}

// handleStatsCommand shows session statistics
func (m *Model) handleStatsCommand() (tea.Model, tea.Cmd) {
	duration := time.Since(m.telemetry.SessionStart).Round(time.Second)

	// Count message types
	userMsgs := 0
	assistantMsgs := 0
	toolMsgs := 0
	for _, msg := range m.messages {
		switch msg.Role {
		case "user":
			userMsgs++
		case "assistant":
			assistantMsgs++
		case "tool":
			toolMsgs++
		}
	}

	// Calculate average response time
	var avgResponseTime string
	if len(m.telemetry.ResponseTimes) > 0 {
		var total time.Duration
		for _, t := range m.telemetry.ResponseTimes {
			total += t
		}
		avg := total / time.Duration(len(m.telemetry.ResponseTimes))
		avgResponseTime = avg.Round(time.Millisecond).String()
	} else {
		avgResponseTime = "N/A"
	}

	statsText := "**Session Statistics:**\n\n" +
		"- Duration: " + duration.String() + "\n" +
		"- Messages: " + intToStr(len(m.messages)) + " total\n" +
		"  - User: " + intToStr(userMsgs) + "\n" +
		"  - Assistant: " + intToStr(assistantMsgs) + "\n" +
		"  - Tool results: " + intToStr(toolMsgs) + "\n" +
		"- Tool calls: " + intToStr(m.telemetry.ToolCalls) + "\n" +
		"- Tool errors: " + intToStr(m.telemetry.ToolErrors) + "\n" +
		"- Errors logged: " + intToStr(len(m.telemetry.Errors)) + "\n" +
		"- Avg response time: " + avgResponseTime

	m.messages = append(m.messages, Message{
		Role:    "assistant",
		Content: statsText,
	})
	m.textarea.Reset()
	m.updateViewport()
	return m, nil
}

// handleAgentsCommand lists available platform agents
func (m *Model) handleAgentsCommand() (tea.Model, tea.Cmd) {
	m.textarea.Reset()

	// Check if we're using LaborForge client
	lfClient, ok := m.llm.(*llm.LaborForgeClient)
	if !ok {
		m.messages = append(m.messages, Message{
			Role:    "system",
			Content: "Agent switching is only available when connected to the LaborForge platform.\nCurrently using direct LLM provider.",
		})
		m.updateViewport()
		return m, nil
	}

	// List agents
	agents, err := lfClient.ListAgents()
	if err != nil {
		m.messages = append(m.messages, Message{
			Role:    "system",
			Content: "Failed to list agents: " + err.Error(),
		})
		m.updateViewport()
		return m, nil
	}

	// Get current agent
	currentID, currentSlug := lfClient.GetCurrentAgent()

	// Update telemetry with platform info
	m.telemetry.UsingPlatform = true
	if currentSlug != "" {
		m.telemetry.AgentSlug = currentSlug
	}

	// Build agent list
	var sb strings.Builder
	sb.WriteString("**Available Agents:**\n\n")

	for _, agent := range agents {
		// Status indicator: ▶ current, ● available, ○ unavailable
		status := "○"
		if agent.IsAvailable() {
			status = "●"
		}
		if agent.ID == currentID {
			status = "▶"
		}

		ecoName := agent.GetEcosystemName()
		if ecoName != "" {
			sb.WriteString(fmt.Sprintf("%s **%s** (%s) [%s]\n", status, agent.Name, agent.Slug, ecoName))
		} else {
			sb.WriteString(fmt.Sprintf("%s **%s** (%s)\n", status, agent.Name, agent.Slug))
		}

		desc := agent.GetDescription()
		if desc != "" {
			// Truncate description for display
			if len(desc) > 80 {
				desc = desc[:77] + "..."
			}
			sb.WriteString(fmt.Sprintf("  %s\n", desc))
		}
	}

	sb.WriteString(fmt.Sprintf("\n*Current: %s*\n", currentSlug))
	sb.WriteString("\nUse `/switch <slug>` to change agents.")

	m.messages = append(m.messages, Message{
		Role:    "assistant",
		Content: sb.String(),
	})
	m.updateViewport()
	return m, nil
}

// handleSwitchAgentCommand switches to a different agent
func (m *Model) handleSwitchAgentCommand(cmd *SlashCommand) (tea.Model, tea.Cmd) {
	m.textarea.Reset()

	// Check if we're using LaborForge client
	lfClient, ok := m.llm.(*llm.LaborForgeClient)
	if !ok {
		m.messages = append(m.messages, Message{
			Role:    "system",
			Content: "Agent switching is only available when connected to the LaborForge platform.",
		})
		m.updateViewport()
		return m, nil
	}

	// Get agent slug from args
	if len(cmd.Args) == 0 {
		m.messages = append(m.messages, Message{
			Role:    "system",
			Content: "Usage: /switch <agent-slug>\n\nUse /agents to see available agents.",
		})
		m.updateViewport()
		return m, nil
	}

	slug := cmd.Args[0]

	// Get the agent
	agent, err := lfClient.GetAgent(slug)
	if err != nil {
		m.messages = append(m.messages, Message{
			Role:    "system",
			Content: fmt.Sprintf("Agent '%s' not found: %s\n\nUse /agents to see available agents.", slug, err.Error()),
		})
		m.updateViewport()
		return m, nil
	}

	// Switch to the agent
	lfClient.SetAgent(agent.ID, agent.Slug)

	// Update display name and telemetry
	m.agentDisplayName = agent.Name
	m.telemetry.AgentSlug = agent.Slug
	m.telemetry.AgentName = agent.Name
	m.telemetry.UsingPlatform = true

	// Clear conversation - greeting will be added when response arrives
	m.messages = []Message{}
	m.updateViewport()

	// Initiate conversation with the agent to get a real greeting
	m.waiting = true
	m.requestStartTime = time.Now()
	return m, m.getAgentGreeting()
}

// getAgentGreeting initiates a conversation with an agent and gets their greeting
func (m *Model) getAgentGreeting() tea.Cmd {
	return func() tea.Msg {
		// Build system context for the agent
		context := m.buildSystemContext()

		response, err := m.llm.Chat([]llm.Message{
			{Role: "system", Content: context},
			{Role: "user", Content: "Hello"},
		}, m.tools.GetDefinitions())

		if err != nil {
			return llmResponseMsg{err: err}
		}

		// Fallback if agent returns empty response
		content := response.Content
		if content == "" && len(response.ToolCalls) == 0 {
			content = "Connected. How can I help you?"
		}

		return llmResponseMsg{
			content:   content,
			toolCalls: response.ToolCalls,
		}
	}
}

// buildSystemContext creates context about the CLI environment for agents
func (m *Model) buildSystemContext() string {
	var sb strings.Builder

	sb.WriteString("You are being accessed through the LaborForge CLI terminal interface.\n\n")

	// Add available tools - toolList is []string of tool names
	toolList := m.tools.List()
	if len(toolList) > 0 {
		sb.WriteString("## Available CLI Tools\n")
		sb.WriteString(fmt.Sprintf("You have access to %d tools for platform management:\n", len(toolList)))

		// Show first 15 tools to avoid overwhelming
		shown := toolList
		if len(shown) > 15 {
			shown = shown[:15]
		}
		sb.WriteString(strings.Join(shown, ", "))
		if len(toolList) > 15 {
			sb.WriteString(fmt.Sprintf(", and %d more", len(toolList)-15))
		}
		sb.WriteString("\n\n")
	}

	// Add initial context if present (e.g., from reset review)
	if m.initialContext != "" {
		sb.WriteString("## Session Context\n")
		sb.WriteString(m.initialContext)
		sb.WriteString("\n\n")
	}

	sb.WriteString("Greet the user briefly and offer to help with platform operations.")

	return sb.String()
}

// parseInt parses a string to int
func parseInt(s string) (int, error) {
	var n int
	_, err := fmt.Sscanf(s, "%d", &n)
	return n, err
}

// intToStr converts int to string
func intToStr(n int) string {
	return fmt.Sprintf("%d", n)
}
