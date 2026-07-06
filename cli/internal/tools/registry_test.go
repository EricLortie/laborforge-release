package tools

import (
	"testing"
)

func TestRegistry_NewRegistry(t *testing.T) {
	r := NewRegistry()
	if r == nil {
		t.Fatal("NewRegistry returned nil")
	}
	if r.Count() != 0 {
		t.Errorf("New registry should be empty, got %d tools", r.Count())
	}
}

func TestRegistry_Register(t *testing.T) {
	r := NewRegistry()

	tool := &mockTool{name: "test_tool"}
	r.Register(tool)

	if r.Count() != 1 {
		t.Errorf("Expected 1 tool, got %d", r.Count())
	}

	got, ok := r.Get("test_tool")
	if !ok {
		t.Fatal("Tool not found after registration")
	}
	if got.Name() != "test_tool" {
		t.Errorf("Got wrong tool: %s", got.Name())
	}
}

func TestRegistry_RegisterWithMetadata(t *testing.T) {
	r := NewRegistry()

	tool := &mockTool{name: "test_tool"}
	meta := ToolMetadata{
		Category:       CategoryHealth,
		RequiresDocker: true,
	}
	r.RegisterWithMetadata(tool, meta)

	gotMeta, ok := r.GetMetadata("test_tool")
	if !ok {
		t.Fatal("Metadata not found")
	}
	if gotMeta.Category != CategoryHealth {
		t.Errorf("Category = %s, want %s", gotMeta.Category, CategoryHealth)
	}
	if !gotMeta.RequiresDocker {
		t.Error("RequiresDocker should be true")
	}
}

func TestRegistry_Get_NotFound(t *testing.T) {
	r := NewRegistry()

	_, ok := r.Get("nonexistent")
	if ok {
		t.Error("Expected not found")
	}
}

func TestRegistry_Execute(t *testing.T) {
	r := NewRegistry()

	executed := false
	tool := &mockTool{
		name: "test_tool",
		execute: func(args map[string]any) (*Result, error) {
			executed = true
			return &Result{Success: true, Message: "done"}, nil
		},
	}
	r.Register(tool)

	result, err := r.Execute("test_tool", map[string]any{})
	if err != nil {
		t.Fatalf("Execute error: %v", err)
	}
	if !executed {
		t.Error("Tool was not executed")
	}
	if !result.Success {
		t.Error("Expected success")
	}
}

func TestRegistry_Execute_NotFound(t *testing.T) {
	r := NewRegistry()

	_, err := r.Execute("nonexistent", map[string]any{})
	if err == nil {
		t.Error("Expected error for nonexistent tool")
	}
}

func TestRegistry_List(t *testing.T) {
	r := NewRegistry()

	r.Register(&mockTool{name: "tool_b"})
	r.Register(&mockTool{name: "tool_a"})
	r.Register(&mockTool{name: "tool_c"})

	names := r.List()
	if len(names) != 3 {
		t.Fatalf("Expected 3 tools, got %d", len(names))
	}

	// Should be sorted
	expected := []string{"tool_a", "tool_b", "tool_c"}
	for i, name := range names {
		if name != expected[i] {
			t.Errorf("List[%d] = %s, want %s", i, name, expected[i])
		}
	}
}

func TestRegistry_ListByCategory(t *testing.T) {
	r := NewRegistry()

	r.RegisterWithMetadata(&mockTool{name: "health_1"}, ToolMetadata{Category: CategoryHealth})
	r.RegisterWithMetadata(&mockTool{name: "health_2"}, ToolMetadata{Category: CategoryHealth})
	r.RegisterWithMetadata(&mockTool{name: "cloud_1"}, ToolMetadata{Category: CategoryCloud})

	healthTools := r.ListByCategory(CategoryHealth)
	if len(healthTools) != 2 {
		t.Errorf("Expected 2 health tools, got %d", len(healthTools))
	}

	cloudTools := r.ListByCategory(CategoryCloud)
	if len(cloudTools) != 1 {
		t.Errorf("Expected 1 cloud tool, got %d", len(cloudTools))
	}
}

func TestRegistry_Categories(t *testing.T) {
	r := NewRegistry()

	r.RegisterWithMetadata(&mockTool{name: "h1"}, ToolMetadata{Category: CategoryHealth})
	r.RegisterWithMetadata(&mockTool{name: "c1"}, ToolMetadata{Category: CategoryCloud})
	r.RegisterWithMetadata(&mockTool{name: "h2"}, ToolMetadata{Category: CategoryHealth})

	cats := r.Categories()
	if len(cats) != 2 {
		t.Errorf("Expected 2 categories, got %d", len(cats))
	}

	catSet := make(map[Category]bool)
	for _, c := range cats {
		catSet[c] = true
	}
	if !catSet[CategoryHealth] {
		t.Error("Missing CategoryHealth")
	}
	if !catSet[CategoryCloud] {
		t.Error("Missing CategoryCloud")
	}
}

func TestRegistry_GetDefinitions(t *testing.T) {
	r := NewRegistry()

	r.Register(&mockTool{
		name:        "test_tool",
		description: "Test description",
		parameters: map[string]any{
			"type":       "object",
			"properties": map[string]any{},
		},
	})

	defs := r.GetDefinitions()
	if len(defs) != 1 {
		t.Fatalf("Expected 1 definition, got %d", len(defs))
	}

	def := defs[0]
	if def.Name != "test_tool" {
		t.Errorf("Name = %s, want test_tool", def.Name)
	}
	if def.Description != "Test description" {
		t.Errorf("Description = %s, want 'Test description'", def.Description)
	}
}

func TestRegistry_Concurrent(t *testing.T) {
	r := NewRegistry()

	// Register tools concurrently
	done := make(chan bool)
	for i := 0; i < 10; i++ {
		go func(n int) {
			tool := &mockTool{name: "tool_" + string(rune('a'+n))}
			r.Register(tool)
			done <- true
		}(i)
	}

	// Wait for all goroutines
	for i := 0; i < 10; i++ {
		<-done
	}

	if r.Count() != 10 {
		t.Errorf("Expected 10 tools after concurrent registration, got %d", r.Count())
	}
}

func TestGlobalRegistry(t *testing.T) {
	// Global() should return the same instance
	r1 := Global()
	r2 := Global()

	if r1 != r2 {
		t.Error("Global() should return the same instance")
	}
}

// mockTool is a simple mock for testing
type mockTool struct {
	name        string
	description string
	parameters  map[string]any
	execute     func(map[string]any) (*Result, error)
}

func (t *mockTool) Name() string {
	return t.name
}

func (t *mockTool) Description() string {
	if t.description != "" {
		return t.description
	}
	return "Mock tool"
}

func (t *mockTool) Parameters() map[string]any {
	if t.parameters != nil {
		return t.parameters
	}
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
		"required":   []string{},
	}
}

func (t *mockTool) Execute(args map[string]any) (*Result, error) {
	if t.execute != nil {
		return t.execute(args)
	}
	return &Result{Success: true}, nil
}
