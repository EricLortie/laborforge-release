package testing

import (
	"testing"

	"github.com/laborforge/cli/internal/tools"
)

// ToolContract defines the contract tests that every tool must pass
type ToolContract struct {
	t    *testing.T
	tool tools.Tool
}

// NewToolContract creates a new contract test runner
func NewToolContract(t *testing.T, tool tools.Tool) *ToolContract {
	return &ToolContract{t: t, tool: tool}
}

// RunAll runs all contract tests
func (tc *ToolContract) RunAll() {
	tc.t.Helper()
	tc.TestName()
	tc.TestDescription()
	tc.TestParameters()
	tc.TestMetadata()
	tc.TestExecuteWithEmptyArgs()
}

// TestName verifies the tool has a valid name
func (tc *ToolContract) TestName() {
	tc.t.Helper()
	tc.t.Run("Name", func(t *testing.T) {
		name := tc.tool.Name()
		if name == "" {
			t.Error("Tool name must not be empty")
		}
		// Name should be lowercase with underscores
		for _, c := range name {
			if !((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_') {
				t.Errorf("Tool name %q should only contain lowercase letters, numbers, and underscores", name)
				break
			}
		}
	})
}

// TestDescription verifies the tool has a valid description
func (tc *ToolContract) TestDescription() {
	tc.t.Helper()
	tc.t.Run("Description", func(t *testing.T) {
		desc := tc.tool.Description()
		if desc == "" {
			t.Error("Tool description must not be empty")
		}
		if len(desc) < 10 {
			t.Error("Tool description should be meaningful (at least 10 chars)")
		}
	})
}

// TestParameters verifies the parameters schema is valid
func (tc *ToolContract) TestParameters() {
	tc.t.Helper()
	tc.t.Run("Parameters", func(t *testing.T) {
		params := tc.tool.Parameters()
		if params == nil {
			t.Fatal("Parameters must not be nil")
		}

		// Must have type: object
		if typ, ok := params["type"].(string); !ok || typ != "object" {
			t.Error("Parameters must have type: object")
		}

		// Must have properties
		props, ok := params["properties"].(map[string]any)
		if !ok {
			t.Error("Parameters must have properties field")
			return
		}

		// Each property should have type and description
		for name, prop := range props {
			propMap, ok := prop.(map[string]any)
			if !ok {
				t.Errorf("Property %s should be a map", name)
				continue
			}
			if _, ok := propMap["type"]; !ok {
				t.Errorf("Property %s missing type", name)
			}
			if _, ok := propMap["description"]; !ok {
				t.Errorf("Property %s missing description", name)
			}
		}

		// Required should be an array of strings
		if required, ok := params["required"]; ok {
			reqArr, ok := required.([]string)
			if !ok {
				t.Error("Required must be []string")
				return
			}
			// All required fields should exist in properties
			for _, r := range reqArr {
				if _, ok := props[r]; !ok {
					t.Errorf("Required field %s not in properties", r)
				}
			}
		}
	})
}

// TestMetadata verifies the tool has valid metadata
func (tc *ToolContract) TestMetadata() {
	tc.t.Helper()
	tc.t.Run("Metadata", func(t *testing.T) {
		tm, ok := tc.tool.(tools.ToolWithMetadata)
		if !ok {
			t.Skip("Tool does not implement ToolWithMetadata")
			return
		}

		meta := tm.Metadata()

		// Category should be set
		if meta.Category == "" {
			t.Error("Tool category should be set")
		}

		// Category should be a known value
		validCategories := map[tools.Category]bool{
			tools.CategoryDocker:    true,
			tools.CategoryDatabase:  true,
			tools.CategorySystem:    true,
			tools.CategoryLifecycle: true,
			tools.CategoryCatalog:   true,
			tools.CategoryHealth:    true,
			tools.CategoryTesting:   true,
			tools.CategoryConfig:    true,
			tools.CategoryCloud:     true,
			tools.CategoryExports:   true,
		}
		if !validCategories[meta.Category] {
			t.Errorf("Unknown category: %s", meta.Category)
		}
	})
}

// TestExecuteWithEmptyArgs verifies the tool handles empty args gracefully
func (tc *ToolContract) TestExecuteWithEmptyArgs() {
	tc.t.Helper()
	tc.t.Run("ExecuteEmptyArgs", func(t *testing.T) {
		// Should not panic with empty args
		result, err := tc.tool.Execute(map[string]any{})

		// Either error or result should indicate missing required params
		// but it should never panic
		if err != nil {
			// Error is acceptable for tools requiring params
			return
		}

		if result == nil {
			t.Error("Execute should return a result (not nil)")
			return
		}

		// If tool has required params and succeeded with empty args,
		// that's likely a bug, but we'll let individual tests handle that
	})
}

// TestExecuteWithNilArgs verifies the tool handles nil args gracefully
func (tc *ToolContract) TestExecuteWithNilArgs() {
	tc.t.Helper()
	tc.t.Run("ExecuteNilArgs", func(t *testing.T) {
		// Should not panic with nil args
		defer func() {
			if r := recover(); r != nil {
				t.Errorf("Execute panicked with nil args: %v", r)
			}
		}()
		tc.tool.Execute(nil)
	})
}

// RunContractTests runs contract tests for all registered tools
func RunContractTests(t *testing.T, registry *tools.Registry) {
	t.Helper()
	names := registry.List()
	if len(names) == 0 {
		t.Skip("No tools registered")
	}

	for _, name := range names {
		t.Run(name, func(t *testing.T) {
			tool, ok := registry.Get(name)
			if !ok {
				t.Fatalf("Tool %s not found", name)
			}
			NewToolContract(t, tool).RunAll()
		})
	}
}

// RunCategoryContractTests runs contract tests for tools in a specific category
func RunCategoryContractTests(t *testing.T, registry *tools.Registry, category tools.Category) {
	t.Helper()
	names := registry.ListByCategory(category)
	if len(names) == 0 {
		t.Skipf("No tools in category %s", category)
	}

	for _, name := range names {
		t.Run(name, func(t *testing.T) {
			tool, ok := registry.Get(name)
			if !ok {
				t.Fatalf("Tool %s not found", name)
			}
			NewToolContract(t, tool).RunAll()
		})
	}
}
