// Package testing provides test utilities for the tools package.
package testing

import (
	"context"
	"fmt"
	"strings"
	"sync"

	"github.com/laborforge/cli/internal/tools"
)

// MockCommandExecutor provides a mock implementation for command execution.
// It allows tests to define expected commands and their responses.
type MockCommandExecutor struct {
	mu       sync.Mutex
	commands []CommandCall
	handlers map[string]CommandHandler
	fallback CommandHandler
}

// CommandCall records a command that was executed
type CommandCall struct {
	Command string
	Args    []string
	Timeout int
}

// CommandHandler defines how to handle a command
type CommandHandler func(args []string) (stdout, stderr string, exitCode int, err error)

// NewMockExecutor creates a new mock command executor
func NewMockExecutor() *MockCommandExecutor {
	return &MockCommandExecutor{
		commands: make([]CommandCall, 0),
		handlers: make(map[string]CommandHandler),
	}
}

// OnCommand registers a handler for a specific command pattern.
// The pattern matches the first argument (command name).
func (m *MockCommandExecutor) OnCommand(pattern string, handler CommandHandler) *MockCommandExecutor {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.handlers[pattern] = handler
	return m
}

// OnAnyCommand registers a fallback handler for any command
func (m *MockCommandExecutor) OnAnyCommand(handler CommandHandler) *MockCommandExecutor {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.fallback = handler
	return m
}

// Execute simulates command execution
func (m *MockCommandExecutor) Execute(ctx context.Context, command string, args []string, timeout int) (stdout, stderr string, exitCode int, err error) {
	m.mu.Lock()
	defer m.mu.Unlock()

	// Record the call
	m.commands = append(m.commands, CommandCall{
		Command: command,
		Args:    args,
		Timeout: timeout,
	})

	// Find a matching handler
	for pattern, handler := range m.handlers {
		if matchesPattern(args, pattern) {
			return handler(args)
		}
	}

	// Use fallback if available
	if m.fallback != nil {
		return m.fallback(args)
	}

	return "", "command not mocked", 1, fmt.Errorf("no mock handler for command: %s %v", command, args)
}

// Calls returns all recorded command calls
func (m *MockCommandExecutor) Calls() []CommandCall {
	m.mu.Lock()
	defer m.mu.Unlock()
	return append([]CommandCall{}, m.commands...)
}

// Reset clears all recorded calls
func (m *MockCommandExecutor) Reset() {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.commands = m.commands[:0]
}

// AssertCalled checks if a command matching the pattern was called
func (m *MockCommandExecutor) AssertCalled(pattern string) bool {
	m.mu.Lock()
	defer m.mu.Unlock()

	for _, call := range m.commands {
		if matchesPattern(call.Args, pattern) {
			return true
		}
	}
	return false
}

// CallCount returns the number of times a command matching the pattern was called
func (m *MockCommandExecutor) CallCount(pattern string) int {
	m.mu.Lock()
	defer m.mu.Unlock()

	count := 0
	for _, call := range m.commands {
		if matchesPattern(call.Args, pattern) {
			count++
		}
	}
	return count
}

func matchesPattern(args []string, pattern string) bool {
	joined := strings.Join(args, " ")
	return strings.Contains(joined, pattern)
}

// MockTool is a simple mock tool for testing the registry
type MockTool struct {
	name        string
	description string
	parameters  map[string]any
	metadata    tools.ToolMetadata
	executeFunc func(args map[string]any) (*tools.Result, error)
}

// NewMockTool creates a new mock tool
func NewMockTool(name string) *MockTool {
	return &MockTool{
		name:        name,
		description: "Mock tool for testing",
		parameters: map[string]any{
			"type":       "object",
			"properties": map[string]any{},
			"required":   []string{},
		},
		metadata: tools.ToolMetadata{
			Category: tools.CategoryHealth,
		},
		executeFunc: func(args map[string]any) (*tools.Result, error) {
			return &tools.Result{Success: true, Message: "mock executed"}, nil
		},
	}
}

func (t *MockTool) Name() string                 { return t.name }
func (t *MockTool) Description() string          { return t.description }
func (t *MockTool) Parameters() map[string]any   { return t.parameters }
func (t *MockTool) Metadata() tools.ToolMetadata { return t.metadata }
func (t *MockTool) Execute(args map[string]any) (*tools.Result, error) {
	return t.executeFunc(args)
}

// WithDescription sets the description
func (t *MockTool) WithDescription(desc string) *MockTool {
	t.description = desc
	return t
}

// WithParameters sets the parameters schema
func (t *MockTool) WithParameters(params map[string]any) *MockTool {
	t.parameters = params
	return t
}

// WithMetadata sets the metadata
func (t *MockTool) WithMetadata(meta tools.ToolMetadata) *MockTool {
	t.metadata = meta
	return t
}

// WithExecute sets the execute function
func (t *MockTool) WithExecute(fn func(args map[string]any) (*tools.Result, error)) *MockTool {
	t.executeFunc = fn
	return t
}

// GCloudMockBuilder helps build mock responses for gcloud commands
type GCloudMockBuilder struct {
	executor *MockCommandExecutor
}

// NewGCloudMock creates a new gcloud mock builder
func NewGCloudMock() *GCloudMockBuilder {
	return &GCloudMockBuilder{
		executor: NewMockExecutor(),
	}
}

// Executor returns the underlying mock executor
func (g *GCloudMockBuilder) Executor() *MockCommandExecutor {
	return g.executor
}

// WithInstanceExists mocks an existing instance
func (g *GCloudMockBuilder) WithInstanceExists(instanceName, status string) *GCloudMockBuilder {
	g.executor.OnCommand("instances describe "+instanceName, func(args []string) (string, string, int, error) {
		return status, "", 0, nil
	})
	return g
}

// WithInstanceNotExists mocks a non-existent instance
func (g *GCloudMockBuilder) WithInstanceNotExists(instanceName string) *GCloudMockBuilder {
	g.executor.OnCommand("instances describe "+instanceName, func(args []string) (string, string, int, error) {
		return "", "NOT_FOUND", 1, nil
	})
	return g
}

// WithInstanceCreate mocks instance creation
func (g *GCloudMockBuilder) WithInstanceCreate(success bool) *GCloudMockBuilder {
	g.executor.OnCommand("instances create", func(args []string) (string, string, int, error) {
		if success {
			return "Created", "", 0, nil
		}
		return "", "Creation failed", 1, nil
	})
	return g
}

// WithBucketExists mocks an existing bucket
func (g *GCloudMockBuilder) WithBucketExists(bucketName string) *GCloudMockBuilder {
	g.executor.OnCommand("buckets describe gs://"+bucketName, func(args []string) (string, string, int, error) {
		return bucketName, "", 0, nil
	})
	return g
}

// WithBucketNotExists mocks a non-existent bucket
func (g *GCloudMockBuilder) WithBucketNotExists(bucketName string) *GCloudMockBuilder {
	g.executor.OnCommand("buckets describe gs://"+bucketName, func(args []string) (string, string, int, error) {
		return "", "NOT_FOUND", 1, nil
	})
	return g
}

// WithBucketCreate mocks bucket creation
func (g *GCloudMockBuilder) WithBucketCreate(success bool) *GCloudMockBuilder {
	g.executor.OnCommand("buckets create", func(args []string) (string, string, int, error) {
		if success {
			return "Created bucket", "", 0, nil
		}
		return "", "Creation failed", 1, nil
	})
	return g
}

// WithBucketList mocks bucket listing
func (g *GCloudMockBuilder) WithBucketList(buckets []string) *GCloudMockBuilder {
	g.executor.OnCommand("buckets list", func(args []string) (string, string, int, error) {
		return strings.Join(buckets, "\n"), "", 0, nil
	})
	return g
}

// WithMachineTypes mocks machine type listing
func (g *GCloudMockBuilder) WithMachineTypes(types []string) *GCloudMockBuilder {
	g.executor.OnCommand("machine-types list", func(args []string) (string, string, int, error) {
		// Return JSON format
		items := make([]string, len(types))
		for i, t := range types {
			items[i] = fmt.Sprintf(`{"name":"%s","guestCpus":4,"memoryMb":16384}`, t)
		}
		return "[" + strings.Join(items, ",") + "]", "", 0, nil
	})
	return g
}

// WithSSHCommand mocks SSH command execution
func (g *GCloudMockBuilder) WithSSHCommand(success bool) *GCloudMockBuilder {
	g.executor.OnCommand("compute ssh", func(args []string) (string, string, int, error) {
		if success {
			return "[OK]", "", 0, nil
		}
		return "", "SSH failed", 1, nil
	})
	return g
}

// WithIPAddress mocks getting instance IP
func (g *GCloudMockBuilder) WithIPAddress(ip string) *GCloudMockBuilder {
	g.executor.OnCommand("networkInterfaces", func(args []string) (string, string, int, error) {
		return ip, "", 0, nil
	})
	return g
}

// WithAddressExists mocks an existing static IP
func (g *GCloudMockBuilder) WithAddressExists(name, ip string) *GCloudMockBuilder {
	g.executor.OnCommand("addresses describe "+name, func(args []string) (string, string, int, error) {
		return fmt.Sprintf(`{"address":"%s","status":"RESERVED"}`, ip), "", 0, nil
	})
	return g
}

// WithAddressNotExists mocks a non-existent static IP
func (g *GCloudMockBuilder) WithAddressNotExists(name string) *GCloudMockBuilder {
	g.executor.OnCommand("addresses describe "+name, func(args []string) (string, string, int, error) {
		return "", "NOT_FOUND", 1, nil
	})
	return g
}

// WithHealthCheckExists mocks an existing health check
func (g *GCloudMockBuilder) WithHealthCheckExists(name string) *GCloudMockBuilder {
	g.executor.OnCommand("health-checks describe "+name, func(args []string) (string, string, int, error) {
		return name, "", 0, nil
	})
	return g
}

// WithResourceCreate mocks any resource creation
func (g *GCloudMockBuilder) WithResourceCreate(resourceType string, success bool) *GCloudMockBuilder {
	g.executor.OnCommand(resourceType+" create", func(args []string) (string, string, int, error) {
		if success {
			return "Created", "", 0, nil
		}
		return "", "Creation failed", 1, nil
	})
	return g
}
