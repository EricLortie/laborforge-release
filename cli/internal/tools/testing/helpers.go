package testing

import (
	"os"
	"path/filepath"
	"testing"

	"github.com/laborforge/cli/internal/tools"
)

// ToolTest provides testing utilities for tool implementations
type ToolTest struct {
	t       *testing.T
	tool    tools.Tool
	tempDir string
}

// NewToolTest creates a new tool test helper
func NewToolTest(t *testing.T, tool tools.Tool) *ToolTest {
	t.Helper()
	return &ToolTest{
		t:    t,
		tool: tool,
	}
}

// WithTempDir creates a temporary directory for the test
func (tt *ToolTest) WithTempDir() *ToolTest {
	tt.t.Helper()
	dir, err := os.MkdirTemp("", "tool_test_*")
	if err != nil {
		tt.t.Fatalf("Failed to create temp dir: %v", err)
	}
	tt.tempDir = dir
	tt.t.Cleanup(func() {
		os.RemoveAll(dir)
	})
	return tt
}

// TempDir returns the temporary directory path
func (tt *ToolTest) TempDir() string {
	return tt.tempDir
}

// CreateFile creates a file in the temp directory
func (tt *ToolTest) CreateFile(name, content string) string {
	tt.t.Helper()
	if tt.tempDir == "" {
		tt.t.Fatal("Call WithTempDir() before CreateFile()")
	}
	path := filepath.Join(tt.tempDir, name)
	if err := os.MkdirAll(filepath.Dir(path), 0755); err != nil {
		tt.t.Fatalf("Failed to create directories: %v", err)
	}
	if err := os.WriteFile(path, []byte(content), 0644); err != nil {
		tt.t.Fatalf("Failed to write file: %v", err)
	}
	return path
}

// AssertName checks the tool name
func (tt *ToolTest) AssertName(expected string) *ToolTest {
	tt.t.Helper()
	if got := tt.tool.Name(); got != expected {
		tt.t.Errorf("Tool name: got %q, want %q", got, expected)
	}
	return tt
}

// AssertDescriptionNotEmpty checks description is set
func (tt *ToolTest) AssertDescriptionNotEmpty() *ToolTest {
	tt.t.Helper()
	if tt.tool.Description() == "" {
		tt.t.Error("Tool description should not be empty")
	}
	return tt
}

// AssertHasParameters checks required parameters exist
func (tt *ToolTest) AssertHasParameters(names ...string) *ToolTest {
	tt.t.Helper()
	params := tt.tool.Parameters()
	props, ok := params["properties"].(map[string]any)
	if !ok {
		tt.t.Fatal("Parameters missing 'properties' field")
	}

	for _, name := range names {
		if _, exists := props[name]; !exists {
			tt.t.Errorf("Missing parameter: %s", name)
		}
	}
	return tt
}

// AssertRequiredParameters checks required parameters are declared
func (tt *ToolTest) AssertRequiredParameters(names ...string) *ToolTest {
	tt.t.Helper()
	params := tt.tool.Parameters()
	required, ok := params["required"].([]string)
	if !ok {
		tt.t.Fatal("Parameters missing 'required' field")
	}

	requiredSet := make(map[string]bool)
	for _, r := range required {
		requiredSet[r] = true
	}

	for _, name := range names {
		if !requiredSet[name] {
			tt.t.Errorf("Parameter %s should be required", name)
		}
	}
	return tt
}

// AssertCategory checks the tool category
func (tt *ToolTest) AssertCategory(expected tools.Category) *ToolTest {
	tt.t.Helper()
	if tm, ok := tt.tool.(tools.ToolWithMetadata); ok {
		if got := tm.Metadata().Category; got != expected {
			tt.t.Errorf("Tool category: got %q, want %q", got, expected)
		}
	} else {
		tt.t.Error("Tool does not implement ToolWithMetadata")
	}
	return tt
}

// Execute runs the tool and returns the result
func (tt *ToolTest) Execute(args map[string]any) *tools.Result {
	tt.t.Helper()
	result, err := tt.tool.Execute(args)
	if err != nil {
		tt.t.Fatalf("Execute returned error: %v", err)
	}
	return result
}

// ExecuteExpectError runs the tool expecting an error
func (tt *ToolTest) ExecuteExpectError(args map[string]any) error {
	tt.t.Helper()
	_, err := tt.tool.Execute(args)
	return err
}

// ResultAssertion provides assertions on tool results
type ResultAssertion struct {
	t      *testing.T
	result *tools.Result
}

// AssertResult creates a result assertion helper
func AssertResult(t *testing.T, result *tools.Result) *ResultAssertion {
	t.Helper()
	if result == nil {
		t.Fatal("Result is nil")
	}
	return &ResultAssertion{t: t, result: result}
}

// IsSuccess asserts the result is successful
func (ra *ResultAssertion) IsSuccess() *ResultAssertion {
	ra.t.Helper()
	if !ra.result.Success {
		ra.t.Errorf("Expected success, got failure: %s", ra.result.Error)
	}
	return ra
}

// IsFailure asserts the result is a failure
func (ra *ResultAssertion) IsFailure() *ResultAssertion {
	ra.t.Helper()
	if ra.result.Success {
		ra.t.Error("Expected failure, got success")
	}
	return ra
}

// HasMessage checks the message contains expected text
func (ra *ResultAssertion) HasMessage(substr string) *ResultAssertion {
	ra.t.Helper()
	if ra.result.Message == "" {
		ra.t.Error("Result has no message")
	} else if !contains(ra.result.Message, substr) {
		ra.t.Errorf("Message %q does not contain %q", ra.result.Message, substr)
	}
	return ra
}

// HasError checks the error contains expected text
func (ra *ResultAssertion) HasError(substr string) *ResultAssertion {
	ra.t.Helper()
	if ra.result.Error == "" {
		ra.t.Error("Result has no error")
	} else if !contains(ra.result.Error, substr) {
		ra.t.Errorf("Error %q does not contain %q", ra.result.Error, substr)
	}
	return ra
}

// HasData checks data contains expected key
func (ra *ResultAssertion) HasData(key string) *ResultAssertion {
	ra.t.Helper()
	if ra.result.Data == nil {
		ra.t.Error("Result has no data")
		return ra
	}
	dataMap, ok := ra.result.Data.(map[string]any)
	if !ok {
		ra.t.Error("Result data is not a map[string]any")
		return ra
	}
	if _, ok := dataMap[key]; !ok {
		ra.t.Errorf("Data missing key: %s", key)
	}
	return ra
}

// HasDataValue checks data has expected key-value
func (ra *ResultAssertion) HasDataValue(key string, expected any) *ResultAssertion {
	ra.t.Helper()
	if ra.result.Data == nil {
		ra.t.Error("Result has no data")
		return ra
	}
	dataMap, ok := ra.result.Data.(map[string]any)
	if !ok {
		ra.t.Error("Result data is not a map[string]any")
		return ra
	}
	if got, ok := dataMap[key]; !ok {
		ra.t.Errorf("Data missing key: %s", key)
	} else if got != expected {
		ra.t.Errorf("Data[%s]: got %v, want %v", key, got, expected)
	}
	return ra
}

func contains(s, substr string) bool {
	return len(substr) == 0 || (len(s) >= len(substr) && containsSubstring(s, substr))
}

func containsSubstring(s, substr string) bool {
	for i := 0; i <= len(s)-len(substr); i++ {
		if s[i:i+len(substr)] == substr {
			return true
		}
	}
	return false
}

// TableTest represents a single test case in a table-driven test
type TableTest struct {
	Name     string
	Args     map[string]any
	WantErr  bool
	WantFail bool
	Check    func(*testing.T, *tools.Result)
}

// RunTableTests executes table-driven tests for a tool
func RunTableTests(t *testing.T, tool tools.Tool, tests []TableTest) {
	t.Helper()
	for _, tt := range tests {
		t.Run(tt.Name, func(t *testing.T) {
			result, err := tool.Execute(tt.Args)

			if tt.WantErr {
				if err == nil {
					t.Error("Expected error, got nil")
				}
				return
			}

			if err != nil {
				t.Fatalf("Unexpected error: %v", err)
			}

			if tt.WantFail && result.Success {
				t.Error("Expected failure result, got success")
			}
			if !tt.WantFail && !result.Success {
				t.Errorf("Expected success, got failure: %s", result.Error)
			}

			if tt.Check != nil {
				tt.Check(t, result)
			}
		})
	}
}

// SkipIfNoDocker skips the test if Docker is not available
func SkipIfNoDocker(t *testing.T) {
	t.Helper()
	if os.Getenv("SKIP_DOCKER_TESTS") != "" {
		t.Skip("Skipping Docker test (SKIP_DOCKER_TESTS set)")
	}
	// Could add actual Docker availability check here
}

// SkipIfNoGCloud skips the test if gcloud credentials are not available
func SkipIfNoGCloud(t *testing.T) {
	t.Helper()
	if os.Getenv("SKIP_GCLOUD_TESTS") != "" {
		t.Skip("Skipping GCloud test (SKIP_GCLOUD_TESTS set)")
	}
	// Check for gcloud config
	home, _ := os.UserHomeDir()
	configPaths := []string{
		filepath.Join(home, ".config", "gcloud"),
		filepath.Join(os.Getenv("APPDATA"), "gcloud"),
	}
	for _, p := range configPaths {
		if _, err := os.Stat(p); err == nil {
			return // Found config
		}
	}
	t.Skip("Skipping GCloud test (no gcloud config found)")
}

// SkipIfNoNetwork skips the test if network tests are disabled
func SkipIfNoNetwork(t *testing.T) {
	t.Helper()
	if os.Getenv("SKIP_NETWORK_TESTS") != "" {
		t.Skip("Skipping network test (SKIP_NETWORK_TESTS set)")
	}
}
