package tui

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"time"

	"github.com/laborforge/cli/internal/llm"
)

// Telemetry tracks debug information for the session
type Telemetry struct {
	SessionStart    time.Time        `json:"session_start"`
	TotalMessages   int              `json:"total_messages"`
	UserMessages    int              `json:"user_messages"`
	AssistantMsgs   int              `json:"assistant_messages"`
	ToolCalls       int              `json:"tool_calls"`
	ToolErrors      int              `json:"tool_errors"`
	StreamingUsed   bool             `json:"streaming_used"`
	LLMProvider     string           `json:"llm_provider"`
	LLMModel        string           `json:"llm_model"`
	AgentSlug       string           `json:"agent_slug,omitempty"`
	AgentName       string           `json:"agent_name,omitempty"`
	UsingPlatform   bool             `json:"using_platform"`
	Errors          []TelemetryError `json:"errors,omitempty"`
	ToolExecutions  []ToolExecution  `json:"tool_executions,omitempty"`
	ResponseTimes   []time.Duration  `json:"-"` // Not serialized directly
	ResponseTimesMs []int64          `json:"response_times_ms,omitempty"`
}

// TelemetryError records an error that occurred during the session
type TelemetryError struct {
	Timestamp time.Time `json:"timestamp"`
	Context   string    `json:"context"`
	Message   string    `json:"message"`
}

// ToolExecution records a tool execution
type ToolExecution struct {
	Timestamp  time.Time     `json:"timestamp"`
	ToolName   string        `json:"tool_name"`
	Duration   time.Duration `json:"-"`
	DurationMs int64         `json:"duration_ms"`
	Success    bool          `json:"success"`
	Error      string        `json:"error,omitempty"`
}

// NewTelemetry creates a new telemetry tracker
func NewTelemetry() *Telemetry {
	return &Telemetry{
		SessionStart:   time.Now(),
		Errors:         make([]TelemetryError, 0),
		ToolExecutions: make([]ToolExecution, 0),
		ResponseTimes:  make([]time.Duration, 0),
	}
}

// RecordError adds an error to the telemetry
func (t *Telemetry) RecordError(context, message string) {
	t.Errors = append(t.Errors, TelemetryError{
		Timestamp: time.Now(),
		Context:   context,
		Message:   message,
	})
}

// RecordToolExecution adds a tool execution to the telemetry
func (t *Telemetry) RecordToolExecution(toolName string, duration time.Duration, success bool, errMsg string) {
	t.ToolCalls++
	if !success {
		t.ToolErrors++
	}
	t.ToolExecutions = append(t.ToolExecutions, ToolExecution{
		Timestamp:  time.Now(),
		ToolName:   toolName,
		Duration:   duration,
		DurationMs: duration.Milliseconds(),
		Success:    success,
		Error:      errMsg,
	})
}

// RecordResponseTime adds a response time measurement
func (t *Telemetry) RecordResponseTime(duration time.Duration) {
	t.ResponseTimes = append(t.ResponseTimes, duration)
	t.ResponseTimesMs = append(t.ResponseTimesMs, duration.Milliseconds())
}

// DebugExport contains all debug information for export
type DebugExport struct {
	ExportTime  time.Time         `json:"export_time"`
	SessionInfo SessionInfo       `json:"session_info"`
	Telemetry   *Telemetry        `json:"telemetry"`
	Messages    []ExportedMessage `json:"messages"`
	SystemInfo  SystemInfo        `json:"system_info"`
}

// SessionInfo contains session metadata
type SessionInfo struct {
	Duration       string `json:"duration"`
	DurationSecs   int64  `json:"duration_seconds"`
	InitialContext string `json:"initial_context,omitempty"`
}

// ExportedMessage is a message formatted for export
type ExportedMessage struct {
	Index      int            `json:"index"`
	Role       string         `json:"role"`
	Content    string         `json:"content"`
	ToolCalls  []llm.ToolCall `json:"tool_calls,omitempty"`
	ToolCallID string         `json:"tool_call_id,omitempty"`
	Timestamp  string         `json:"timestamp,omitempty"` // Approximate based on index
}

// SystemInfo contains system information for debugging
type SystemInfo struct {
	OS           string `json:"os"`
	Arch         string `json:"arch"`
	GoVersion    string `json:"go_version"`
	NumCPU       int    `json:"num_cpu"`
	NumGoroutine int    `json:"num_goroutine"`
}

// ExportDebugInfo exports debug information to a file
func ExportDebugInfo(messages []Message, telemetry *Telemetry, initialContext string, count int) (string, error) {
	// Determine how many messages to export
	startIdx := 0
	if count > 0 && count < len(messages) {
		startIdx = len(messages) - count
	}

	// Convert messages for export
	exportedMsgs := make([]ExportedMessage, 0, len(messages)-startIdx)
	for i := startIdx; i < len(messages); i++ {
		msg := messages[i]
		exportedMsgs = append(exportedMsgs, ExportedMessage{
			Index:      i,
			Role:       msg.Role,
			Content:    msg.Content,
			ToolCalls:  msg.ToolCalls,
			ToolCallID: msg.ToolCallID,
		})
	}

	// Calculate session duration
	duration := time.Since(telemetry.SessionStart)

	// Build export
	export := DebugExport{
		ExportTime: time.Now(),
		SessionInfo: SessionInfo{
			Duration:       duration.Round(time.Second).String(),
			DurationSecs:   int64(duration.Seconds()),
			InitialContext: initialContext,
		},
		Telemetry: telemetry,
		Messages:  exportedMsgs,
		SystemInfo: SystemInfo{
			OS:           runtime.GOOS,
			Arch:         runtime.GOARCH,
			GoVersion:    runtime.Version(),
			NumCPU:       runtime.NumCPU(),
			NumGoroutine: runtime.NumGoroutine(),
		},
	}

	// Update telemetry counts
	telemetry.TotalMessages = len(messages)
	for _, msg := range messages {
		switch msg.Role {
		case "user":
			telemetry.UserMessages++
		case "assistant":
			telemetry.AssistantMsgs++
		}
	}

	// Create logs directory
	logsDir := "logs/cli_debug"
	if err := os.MkdirAll(logsDir, 0755); err != nil {
		// Try current directory as fallback
		logsDir = "."
	}

	// Generate filename with timestamp
	timestamp := time.Now().Format("20060102_150405")
	filename := filepath.Join(logsDir, fmt.Sprintf("cli_debug_%s.json", timestamp))

	// Marshal to JSON
	data, err := json.MarshalIndent(export, "", "  ")
	if err != nil {
		return "", fmt.Errorf("failed to marshal debug info: %w", err)
	}

	// Write to file
	if err := os.WriteFile(filename, data, 0644); err != nil {
		return "", fmt.Errorf("failed to write debug file: %w", err)
	}

	// Get absolute path for display
	absPath, err := filepath.Abs(filename)
	if err != nil {
		absPath = filename
	}

	return absPath, nil
}

// SlashCommand represents a parsed slash command
type SlashCommand struct {
	Name string
	Args []string
}

// ParseSlashCommand parses a slash command from input
func ParseSlashCommand(input string) *SlashCommand {
	if len(input) == 0 || input[0] != '/' {
		return nil
	}

	// Split into parts
	parts := splitArgs(input[1:])
	if len(parts) == 0 {
		return nil
	}

	return &SlashCommand{
		Name: parts[0],
		Args: parts[1:],
	}
}

// splitArgs splits a string into arguments, handling quotes
func splitArgs(s string) []string {
	var args []string
	var current string
	inQuote := false

	for _, r := range s {
		switch {
		case r == '"':
			inQuote = !inQuote
		case r == ' ' && !inQuote:
			if current != "" {
				args = append(args, current)
				current = ""
			}
		default:
			current += string(r)
		}
	}

	if current != "" {
		args = append(args, current)
	}

	return args
}
