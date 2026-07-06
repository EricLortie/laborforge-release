// Package output provides polished terminal output formatting for the LaborForge CLI.
package output

import (
	"bufio"
	"encoding/json"
	"fmt"
	"io"
	"regexp"
	"strconv"
	"strings"
	"time"
)

// ANSI color codes
const (
	Reset      = "\033[0m"
	Bold       = "\033[1m"
	Dim        = "\033[2m"
	Red        = "\033[31m"
	Green      = "\033[32m"
	Yellow     = "\033[33m"
	Blue       = "\033[34m"
	Magenta    = "\033[35m"
	Cyan       = "\033[36m"
	White      = "\033[37m"
	BrightCyan = "\033[96m"
)

// Icons for status indicators
const (
	IconSuccess = "✓"
	IconError   = "✗"
	IconWarning = "⚠"
	IconPending = "○"
	IconRunning = "◉"
	IconArrow   = "→"
	IconBullet  = "•"
	IconCheck   = "✔"
)

// SeedMetrics holds the parsed metrics from seeding output
type SeedMetrics struct {
	// Core entity counts
	Ecosystems     int
	Users          int
	Agents         int
	Content        int
	Conversations  int
	Messages       int
	Memories       int
	Tasks          int
	ProviderModels int
	MCPServers     int
	MCPTools       int
	Workflows      int
	Jobs           int
	JobInstalls    int
	SocialRooms    int
	Documents      int
	RAGTasks       int

	// Extended metrics from JSON log
	TotalTimeSeconds   float64
	FreeTierModels     int
	VisionModels       int
	FunctionCallModels int
	AgentsWithCaps     int
	JobAssignments     int

	// Provider counts
	FileStorageProviders   int
	ModelProviders         int
	VectorStorageProviders int
	SecretsProviders       int
	TestSuites             int
	TotalProviders         int

	// Test results
	TestSuitesRun int
	TestsPassed   int
	TestsFailed   int
	TestsSkipped  int

	// LLM availability status
	LLMAvailable   bool
	LLMReason      string
	LLMProvider    string
	SkippedSteps   []string
	RecoveryNeeded bool
}

// ResetProgress tracks the progress of a reset operation
type ResetProgress struct {
	StartTime      time.Time
	Steps          []StepResult
	CurrentStep    string
	CurrentStepNum int
	TotalSteps     int
	SeedMetrics    *SeedMetrics
	HealthCheckOK  bool
	TotalWarnings  int
	TotalErrors    int
}

// StepResult holds the result of a single step
type StepResult struct {
	Name      string
	Status    string // "success", "warning", "error", "skipped"
	Message   string
	Duration  time.Duration
	StartTime time.Time
	EndTime   time.Time
}

// NewResetProgress creates a new progress tracker
func NewResetProgress() *ResetProgress {
	return &ResetProgress{
		StartTime:   time.Now(),
		Steps:       []StepResult{},
		SeedMetrics: &SeedMetrics{},
		TotalSteps:  8,
	}
}

// SetTotalSteps sets the total number of steps
func (p *ResetProgress) SetTotalSteps(total int) {
	p.TotalSteps = total
}

// StartStep begins tracking a new step
func (p *ResetProgress) StartStep(name string) {
	p.CurrentStepNum++
	p.CurrentStep = name
	fmt.Printf("\n%s%sStep %d/%d:%s %s%s%s\n",
		Bold, Blue, p.CurrentStepNum, p.TotalSteps, Reset, White, name, Reset)
}

// CompleteStep marks the current step as complete
func (p *ResetProgress) CompleteStep(status, message string, duration time.Duration) {
	result := StepResult{
		Name:     p.CurrentStep,
		Status:   status,
		Message:  message,
		Duration: duration,
	}
	p.Steps = append(p.Steps, result)

	icon := IconSuccess
	color := Green
	switch status {
	case "warning":
		icon = IconWarning
		color = Yellow
		p.TotalWarnings++
	case "error":
		icon = IconError
		color = Red
		p.TotalErrors++
	case "skipped":
		icon = IconPending
		color = Dim
	}

	if message != "" {
		fmt.Printf("  %s%s%s %s%s%s %s(%s)%s\n", color, icon, Reset, White, message, Reset, Dim, formatDuration(duration), Reset)
	} else {
		fmt.Printf("  %s%s%s Done %s(%s)%s\n", color, icon, Reset, Dim, formatDuration(duration), Reset)
	}
}

// AddSubStep adds a sub-step indicator
func (p *ResetProgress) AddSubStep(message string) {
	fmt.Printf("  %s%s%s %s\n", Dim, IconBullet, Reset, message)
}

// PrintHeader prints the reset operation header
func PrintHeader(title string) {
	width := 60
	line := strings.Repeat("═", width)
	padding := (width - len(title) - 4) / 2

	fmt.Printf("\n%s%s%s\n", BrightCyan, line, Reset)
	fmt.Printf("%s%s║%s%s %s %s%s║%s\n",
		BrightCyan, Bold, Reset,
		strings.Repeat(" ", padding),
		title,
		strings.Repeat(" ", width-len(title)-padding-4),
		BrightCyan, Reset)
	fmt.Printf("%s%s%s\n\n", BrightCyan, line, Reset)
}

// PrintSummary prints a beautiful summary of the reset operation
func (p *ResetProgress) PrintSummary() {
	totalDuration := time.Since(p.StartTime)
	width := 60

	// Summary header
	fmt.Printf("\n%s%s%s\n", Green, strings.Repeat("─", width), Reset)
	fmt.Printf("%s%s RESET COMPLETE %s\n", Bold, Green, Reset)
	fmt.Printf("%s%s%s\n", Green, strings.Repeat("─", width), Reset)

	// Steps summary
	fmt.Printf("\n%s%sSteps Completed:%s\n", Bold, White, Reset)
	for i, step := range p.Steps {
		icon := IconSuccess
		color := Green
		switch step.Status {
		case "warning":
			icon = IconWarning
			color = Yellow
		case "error":
			icon = IconError
			color = Red
		case "skipped":
			icon = IconPending
			color = Dim
		}
		fmt.Printf("  %s%d. %s%s%s%s %s%s%s %s%s%s\n",
			Dim, i+1, Reset,
			color, icon, Reset,
			White, step.Name, Reset,
			Dim, formatDuration(step.Duration), Reset)
	}

	// Seed metrics if available
	if p.SeedMetrics != nil && (p.SeedMetrics.Ecosystems > 0 || p.SeedMetrics.Agents > 0) {
		p.printMetricsTable(width)
	}

	// Final status
	fmt.Printf("\n%s%s%s\n", Green, strings.Repeat("─", width), Reset)

	statusIcon := IconSuccess
	statusColor := Green
	statusText := "SUCCESS"
	if p.TotalErrors > 0 {
		statusIcon = IconError
		statusColor = Red
		statusText = "COMPLETED WITH ERRORS"
	} else if p.TotalWarnings > 0 {
		statusIcon = IconWarning
		statusColor = Yellow
		statusText = "COMPLETED WITH WARNINGS"
	}

	fmt.Printf("%s%s %s%s %s%s%s", statusColor, statusIcon, Bold, statusText, Reset, Dim, " • ")
	fmt.Printf("Total time: %s%s\n", formatDuration(totalDuration), Reset)

	if p.TotalWarnings > 0 {
		fmt.Printf("%s%s %d warning(s)%s\n", Yellow, IconWarning, p.TotalWarnings, Reset)
	}
	if p.TotalErrors > 0 {
		fmt.Printf("%s%s %d error(s)%s\n", Red, IconError, p.TotalErrors, Reset)
	}

	fmt.Printf("%s%s%s\n\n", Green, strings.Repeat("─", width), Reset)
}

// printMetricsTable prints a beautiful metrics table
func (p *ResetProgress) printMetricsTable(width int) {
	m := p.SeedMetrics

	fmt.Printf("\n%s%sSeeded Data:%s\n", Bold, White, Reset)
	fmt.Printf("%s┌─────────────────────────┬────────┐%s\n", Cyan, Reset)
	fmt.Printf("%s│%s %-23s %s│%s %6s %s│%s\n", Cyan, White, "Category", Cyan, BrightCyan, "Count", Cyan, Reset)
	fmt.Printf("%s├─────────────────────────┼────────┤%s\n", Cyan, Reset)

	// Core entities
	printMetricRow("Ecosystems", m.Ecosystems)
	printMetricRow("Users", m.Users)
	printMetricRow("Agents", m.Agents)

	// Content & social
	if m.Content > 0 || m.Documents > 0 {
		fmt.Printf("%s├─────────────────────────┼────────┤%s\n", Cyan, Reset)
		printMetricRow("Content", m.Content)
		if m.Documents > 0 {
			printMetricRow("Documents", m.Documents)
		}
		if m.RAGTasks > 0 {
			printMetricRow("RAG Tasks Queued", m.RAGTasks)
		}
	}

	// Communication
	if m.Conversations > 0 || m.Messages > 0 || m.SocialRooms > 0 {
		fmt.Printf("%s├─────────────────────────┼────────┤%s\n", Cyan, Reset)
		printMetricRow("Conversations", m.Conversations)
		printMetricRow("Messages", m.Messages)
		if m.SocialRooms > 0 {
			printMetricRow("Social Rooms", m.SocialRooms)
		}
	}

	// Intelligence
	if m.Memories > 0 || m.MCPServers > 0 || m.MCPTools > 0 {
		fmt.Printf("%s├─────────────────────────┼────────┤%s\n", Cyan, Reset)
		if m.Memories > 0 {
			printMetricRow("Memories", m.Memories)
		}
		if m.MCPServers > 0 {
			printMetricRow("MCP Servers", m.MCPServers)
		}
		if m.MCPTools > 0 {
			printMetricRow("MCP Tools", m.MCPTools)
		}
	}

	// Automation
	if m.Tasks > 0 || m.Workflows > 0 || m.Jobs > 0 {
		fmt.Printf("%s├─────────────────────────┼────────┤%s\n", Cyan, Reset)
		if m.Tasks > 0 {
			printMetricRow("Scheduled Tasks", m.Tasks)
		}
		if m.Workflows > 0 {
			printMetricRow("Workflows", m.Workflows)
		}
		if m.Jobs > 0 {
			printMetricRow("Jobs", m.Jobs)
		}
		if m.JobInstalls > 0 {
			printMetricRow("Job Installs", m.JobInstalls)
		}
	}

	// Provider models
	if m.ProviderModels > 0 {
		fmt.Printf("%s├─────────────────────────┼────────┤%s\n", Cyan, Reset)
		printMetricRow("Provider Models", m.ProviderModels)
		if m.FreeTierModels > 0 {
			printMetricRow("  Free Tier", m.FreeTierModels)
		}
		if m.VisionModels > 0 {
			printMetricRow("  Vision-Capable", m.VisionModels)
		}
		if m.FunctionCallModels > 0 {
			printMetricRow("  Function-Calling", m.FunctionCallModels)
		}
	}

	// Provider counts
	if m.TotalProviders > 0 {
		fmt.Printf("%s├─────────────────────────┼────────┤%s\n", Cyan, Reset)
		printMetricRow("Providers Total", m.TotalProviders)
		if m.ModelProviders > 0 {
			printMetricRow("  LLM Providers", m.ModelProviders)
		}
		if m.FileStorageProviders > 0 {
			printMetricRow("  File Storage", m.FileStorageProviders)
		}
		if m.VectorStorageProviders > 0 {
			printMetricRow("  Vector Storage", m.VectorStorageProviders)
		}
		if m.SecretsProviders > 0 {
			printMetricRow("  Secrets", m.SecretsProviders)
		}
	}

	fmt.Printf("%s└─────────────────────────┴────────┘%s\n", Cyan, Reset)

	// LLM Status Section (if recovery is needed)
	if m.RecoveryNeeded || !m.LLMAvailable {
		p.printLLMRecoverySection()
	}
}

// printLLMRecoverySection prints LLM recovery information
func (p *ResetProgress) printLLMRecoverySection() {
	m := p.SeedMetrics
	if m == nil {
		return
	}

	fmt.Printf("\n%s%sLLM Status:%s\n", Bold, Yellow, Reset)

	// Status indicator
	if m.LLMAvailable {
		fmt.Printf("  %s%s%s LLM Available\n", Green, IconSuccess, Reset)
	} else {
		fmt.Printf("  %s%s%s LLM Unavailable\n", Red, IconError, Reset)
		if m.LLMReason != "" {
			reasonText := formatLLMReason(m.LLMReason)
			fmt.Printf("    %sReason:%s %s\n", Dim, Reset, reasonText)
		}
		if m.LLMProvider != "" {
			fmt.Printf("    %sProvider:%s %s\n", Dim, Reset, m.LLMProvider)
		}
	}

	// Skipped steps
	if len(m.SkippedSteps) > 0 {
		fmt.Printf("\n  %sSkipped LLM-dependent steps:%s\n", Yellow, Reset)
		for _, step := range m.SkippedSteps {
			fmt.Printf("    %s%s%s %s\n", Dim, IconPending, Reset, step)
		}
	}

	// Recovery commands
	if m.RecoveryNeeded {
		fmt.Printf("\n  %s%sRecovery:%s Run these after fixing LLM access:\n", Bold, Cyan, Reset)
		fmt.Printf("    %slaborforge seed --retry-llm%s\n", White, Reset)
	}
}

// printMetricRow prints a single row in the metrics table
func printMetricRow(label string, value int) {
	valueColor := BrightCyan
	if value == 0 {
		valueColor = Dim
	}
	fmt.Printf("%s│%s %-23s %s│%s %6d %s│%s\n", Cyan, White, label, Cyan, valueColor, value, Cyan, Reset)
}

// ResetSummaryJSON represents the structure of reset_summary.json
type ResetSummaryJSON struct {
	RunID        string `json:"run_id"`
	CreatedAtUTC string `json:"created_at_utc"`
	Mode         string `json:"mode"`
	Success      bool   `json:"success"`
	Error        string `json:"error,omitempty"`
	Result       struct {
		Success             bool           `json:"success"`
		EcosystemsCreated   int            `json:"ecosystems_created"`
		UsersCreated        int            `json:"users_created"`
		AgentsCreated       int            `json:"agents_created"`
		ScheduledTasks      int            `json:"scheduled_tasks_created"`
		AgentTasksCreated   int            `json:"agent_tasks_created"`
		WorkflowsSeeded     int            `json:"workflows_seeded"`
		ModelsSeeded        int            `json:"models_seeded"`
		MCPInstances        int            `json:"mcp_instances"`
		MCPToolsDiscovered  int            `json:"mcp_tools_discovered"`
		ProvidersConfigured map[string]int `json:"providers_configured"`
		TotalTimeSeconds    float64        `json:"total_time_seconds"`
		FreeTierModels      int            `json:"free_tier_models"`
		VisionModels        int            `json:"vision_models"`
		FunctionCallModels  int            `json:"function_call_models"`
	} `json:"result"`
	Verification struct {
		Checks  map[string]bool `json:"checks"`
		Details map[string]any  `json:"details"`
	} `json:"verification"`
}

// LLMRecoveryJSON represents the structure of llm_recovery_state.json
type LLMRecoveryJSON struct {
	RunID            string              `json:"run_id"`
	CreatedAt        string              `json:"created_at"`
	LLMAvailable     bool                `json:"llm_available"`
	LLMReason        string              `json:"llm_reason,omitempty"`
	LLMProvider      string              `json:"llm_provider,omitempty"`
	SkippedSteps     []map[string]string `json:"skipped_steps"`
	RecoveryCommands []string            `json:"recovery_commands"`
}

// ParseResetSummaryJSON parses the reset_summary.json file and extracts metrics
func ParseResetSummaryJSON(jsonContent string) (*SeedMetrics, error) {
	var summary ResetSummaryJSON
	if err := json.Unmarshal([]byte(jsonContent), &summary); err != nil {
		return nil, err
	}

	m := &SeedMetrics{
		Ecosystems:         summary.Result.EcosystemsCreated,
		Users:              summary.Result.UsersCreated,
		Agents:             summary.Result.AgentsCreated,
		Tasks:              summary.Result.ScheduledTasks,
		Workflows:          summary.Result.WorkflowsSeeded,
		ProviderModels:     summary.Result.ModelsSeeded,
		MCPServers:         summary.Result.MCPInstances,
		MCPTools:           summary.Result.MCPToolsDiscovered,
		TotalTimeSeconds:   summary.Result.TotalTimeSeconds,
		FreeTierModels:     summary.Result.FreeTierModels,
		VisionModels:       summary.Result.VisionModels,
		FunctionCallModels: summary.Result.FunctionCallModels,
	}

	// Parse provider counts from providers_configured map
	if summary.Result.ProvidersConfigured != nil {
		for key, count := range summary.Result.ProvidersConfigured {
			switch key {
			case "file_storage":
				m.FileStorageProviders = count
			case "models", "llm":
				m.ModelProviders = count
			case "vector_storage", "vector":
				m.VectorStorageProviders = count
			case "secrets":
				m.SecretsProviders = count
			}
			m.TotalProviders += count
		}
	}

	// Parse verification results for test suite info
	if summary.Verification.Details != nil {
		if testResults, ok := summary.Verification.Details["test_results"].(map[string]any); ok {
			if suites, ok := testResults["suites_run"].(float64); ok {
				m.TestSuitesRun = int(suites)
			}
			if passed, ok := testResults["passed"].(float64); ok {
				m.TestsPassed = int(passed)
			}
			if failed, ok := testResults["failed"].(float64); ok {
				m.TestsFailed = int(failed)
			}
			if skipped, ok := testResults["skipped"].(float64); ok {
				m.TestsSkipped = int(skipped)
			}
		}
	}

	// Default LLM to available if not specified
	m.LLMAvailable = true

	return m, nil
}

// ParseLLMRecoveryJSON parses the llm_recovery_state.json and updates metrics
func ParseLLMRecoveryJSON(jsonContent string) (*SeedMetrics, error) {
	var recovery LLMRecoveryJSON
	if err := json.Unmarshal([]byte(jsonContent), &recovery); err != nil {
		return nil, err
	}

	m := &SeedMetrics{
		LLMAvailable:   recovery.LLMAvailable,
		LLMReason:      recovery.LLMReason,
		LLMProvider:    recovery.LLMProvider,
		RecoveryNeeded: len(recovery.SkippedSteps) > 0,
	}

	// Extract skipped step names
	for _, step := range recovery.SkippedSteps {
		if name, ok := step["step_name"]; ok {
			m.SkippedSteps = append(m.SkippedSteps, name)
		}
	}

	return m, nil
}

// MergeMetrics merges additional metrics into the base metrics
func (m *SeedMetrics) MergeMetrics(other *SeedMetrics) {
	if other == nil {
		return
	}

	// Merge LLM status
	m.LLMAvailable = other.LLMAvailable
	m.LLMReason = other.LLMReason
	m.LLMProvider = other.LLMProvider
	m.SkippedSteps = other.SkippedSteps
	m.RecoveryNeeded = other.RecoveryNeeded

	// Merge numeric fields if not set
	if m.TotalTimeSeconds == 0 {
		m.TotalTimeSeconds = other.TotalTimeSeconds
	}
	if m.FreeTierModels == 0 {
		m.FreeTierModels = other.FreeTierModels
	}
	if m.VisionModels == 0 {
		m.VisionModels = other.VisionModels
	}
	if m.FunctionCallModels == 0 {
		m.FunctionCallModels = other.FunctionCallModels
	}
}

// ParseSeedOutput parses seed script output and extracts metrics
func ParseSeedOutput(output string) *SeedMetrics {
	m := &SeedMetrics{
		// Default LLM to available - only set to false if explicitly indicated
		LLMAvailable: true,
	}

	// Parse the SEEDING SUMMARY block
	lines := strings.Split(output, "\n")
	inSummary := false
	summaryLineCount := 0

	for _, line := range lines {
		trimmed := strings.TrimSpace(line)

		// Look for SEEDING SUMMARY header
		if strings.Contains(trimmed, "SEEDING SUMMARY") {
			inSummary = true
			summaryLineCount = 0
			continue
		}

		if inSummary {
			// Skip separator lines (=== or ---)
			if len(trimmed) > 0 && (trimmed[0] == '=' || trimmed[0] == '-') {
				// If we've already parsed metrics, this is the end
				if summaryLineCount > 5 {
					inSummary = false
				}
				continue
			}

			// Parse metric lines like "  Ecosystems:           3"
			if strings.Contains(trimmed, ":") {
				m.parseMetricLine(trimmed)
				summaryLineCount++
			}
		}

		// Also parse inline metrics from log messages
		m.parseLogLine(trimmed)
	}

	return m
}

// parseMetricLine parses a line from the SEEDING SUMMARY block
func (m *SeedMetrics) parseMetricLine(line string) {
	// Remove leading/trailing whitespace and parse "Key: Value" format
	parts := strings.SplitN(line, ":", 2)
	if len(parts) != 2 {
		return
	}

	key := strings.TrimSpace(parts[0])
	valueStr := strings.TrimSpace(parts[1])
	value, err := strconv.Atoi(valueStr)
	if err != nil {
		return
	}

	switch key {
	case "Ecosystems":
		m.Ecosystems = value
	case "Users":
		m.Users = value
	case "Agents":
		m.Agents = value
	case "Content":
		m.Content = value
	case "Conversations":
		m.Conversations = value
	case "Messages":
		m.Messages = value
	case "Memories":
		m.Memories = value
	case "Tasks":
		m.Tasks = value
	case "Provider Models":
		m.ProviderModels = value
	case "MCP Servers":
		m.MCPServers = value
	case "MCP Tools":
		m.MCPTools = value
	case "Workflows":
		m.Workflows = value
	case "Jobs":
		m.Jobs = value
	case "Job Installs":
		m.JobInstalls = value
	case "Social Rooms":
		m.SocialRooms = value
	}
}

// parseLogLine parses log lines for additional metrics
func (m *SeedMetrics) parseLogLine(line string) {
	// Parse document processing: "INFO:...Document seeding...52 documents processed, 52 RAG tasks queued"
	if strings.Contains(line, "documents processed") {
		re := regexp.MustCompile(`(\d+)\s+documents processed`)
		if matches := re.FindStringSubmatch(line); len(matches) > 1 {
			if val, err := strconv.Atoi(matches[1]); err == nil {
				m.Documents = val
			}
		}
	}
	if strings.Contains(line, "RAG tasks queued") {
		re := regexp.MustCompile(`(\d+)\s+RAG tasks queued`)
		if matches := re.FindStringSubmatch(line); len(matches) > 1 {
			if val, err := strconv.Atoi(matches[1]); err == nil {
				m.RAGTasks = val
			}
		}
	}
}

// StreamOutput creates a live output processor that shows filtered progress
func StreamOutput(reader io.Reader, prefix string, verbose bool) string {
	var output strings.Builder
	scanner := bufio.NewScanner(reader)

	// Buffer for long lines
	buf := make([]byte, 64*1024)
	scanner.Buffer(buf, len(buf))

	for scanner.Scan() {
		line := scanner.Text()
		output.WriteString(line + "\n")

		// In verbose mode, show all output
		if verbose {
			fmt.Printf("  %s%s%s %s\n", Dim, prefix, Reset, line)
			continue
		}

		// In normal mode, filter to important lines
		shouldShow := false
		trimmed := strings.TrimSpace(line)

		// Show success messages
		if strings.Contains(trimmed, "SUCCESS:") {
			shouldShow = true
		}
		// Show warnings and errors
		if strings.Contains(trimmed, "WARNING:") || strings.Contains(trimmed, "ERROR:") {
			shouldShow = true
		}
		// Show progress indicators
		if strings.Contains(trimmed, "Running ") || strings.Contains(trimmed, "Seeding ") {
			shouldShow = true
		}
		// Show summary block
		if strings.Contains(trimmed, "SEEDING SUMMARY") || (strings.HasPrefix(trimmed, "Ecosystems:") || strings.HasPrefix(trimmed, "Users:") || strings.HasPrefix(trimmed, "Agents:")) {
			shouldShow = true
		}

		if shouldShow {
			// Color based on content
			color := Dim
			if strings.Contains(trimmed, "SUCCESS") {
				color = Green
			} else if strings.Contains(trimmed, "WARNING") {
				color = Yellow
			} else if strings.Contains(trimmed, "ERROR") {
				color = Red
			}
			fmt.Printf("  %s%s%s\n", color, trimmed, Reset)
		}
	}

	return output.String()
}

// formatLLMReason converts LLM unavailability reason codes to human-readable text
func formatLLMReason(reason string) string {
	switch reason {
	case "no_credits":
		return "No credits available - payment required"
	case "rate_limited":
		return "Rate limited by provider"
	case "auth_failed":
		return "Authentication failed - check API key"
	case "circuit_open":
		return "Circuit breaker open (too many failures)"
	case "provider_error":
		return "Provider returned an error"
	case "no_provider_configured":
		return "No LLM provider configured"
	case "timeout":
		return "Provider request timed out"
	case "unknown":
		return "Unknown error"
	default:
		return reason
	}
}

// formatDuration formats a duration in a human-readable way
func formatDuration(d time.Duration) string {
	if d < time.Second {
		return fmt.Sprintf("%dms", d.Milliseconds())
	}
	if d < time.Minute {
		return fmt.Sprintf("%.1fs", d.Seconds())
	}
	minutes := int(d.Minutes())
	seconds := int(d.Seconds()) % 60
	return fmt.Sprintf("%dm %ds", minutes, seconds)
}

// PrintStep prints a step header
func PrintStep(stepNum int, total int, description string) {
	fmt.Printf("\n%s%sStep %d/%d:%s %s%s%s\n",
		Bold, Blue, stepNum, total, Reset, White, description, Reset)
}

// PrintProgress prints a progress indicator
func PrintProgress(message string) {
	fmt.Printf("  %s%s%s %s\n", Blue, IconRunning, Reset, message)
}

// PrintSuccess prints a success message
func PrintSuccess(message string) {
	fmt.Printf("  %s%s%s %s\n", Green, IconSuccess, Reset, message)
}

// PrintWarning prints a warning message
func PrintWarning(message string) {
	fmt.Printf("  %s%s%s %s\n", Yellow, IconWarning, Reset, message)
}

// PrintError prints an error message
func PrintError(message string) {
	fmt.Printf("  %s%s%s %s\n", Red, IconError, Reset, message)
}

// PrintInfo prints an info message
func PrintInfo(message string) {
	fmt.Printf("  %s%s%s %s\n", Cyan, IconArrow, Reset, message)
}
