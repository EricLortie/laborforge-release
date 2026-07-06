package tools

import (
	"fmt"
	"log"
	"sort"
	"sync"

	"github.com/laborforge/cli/internal/llm"
)

// globalRegistry is the singleton registry instance
var globalRegistry = &Registry{
	tools:    make(map[string]Tool),
	metadata: make(map[string]ToolMetadata),
}

// Registry manages available tools with thread-safe access
type Registry struct {
	tools    map[string]Tool
	metadata map[string]ToolMetadata
	mu       sync.RWMutex
}

// Global returns the global tool registry.
// Tool packages use this to register themselves via init().
func Global() *Registry {
	return globalRegistry
}

// Register adds a tool to the registry.
// This is typically called from init() functions in tool packages.
func Register(tool Tool) {
	globalRegistry.Register(tool)
}

// RegisterWithMetadata adds a tool with metadata to the registry.
func RegisterWithMetadata(tool Tool, meta ToolMetadata) {
	globalRegistry.RegisterWithMetadata(tool, meta)
}

// NewRegistry creates a new isolated tool registry.
// Use Global() for the standard registry.
func NewRegistry() *Registry {
	return &Registry{
		tools:    make(map[string]Tool),
		metadata: make(map[string]ToolMetadata),
	}
}

// Register adds a tool to the registry
func (r *Registry) Register(tool Tool) {
	r.mu.Lock()
	defer r.mu.Unlock()

	name := tool.Name()
	if _, exists := r.tools[name]; exists {
		log.Printf("[warn] tool %q re-registered; replacing previous instance", name)
	}
	r.tools[name] = tool

	// Extract metadata if available
	if tm, ok := tool.(ToolWithMetadata); ok {
		r.metadata[name] = tm.Metadata()
	}
}

// RegisterWithMetadata adds a tool with explicit metadata
func (r *Registry) RegisterWithMetadata(tool Tool, meta ToolMetadata) {
	r.mu.Lock()
	defer r.mu.Unlock()

	name := tool.Name()
	if _, exists := r.tools[name]; exists {
		log.Printf("[warn] tool %q re-registered via metadata path; replacing previous instance", name)
	}
	r.tools[name] = tool
	r.metadata[name] = meta
}

// Get retrieves a tool by name
func (r *Registry) Get(name string) (Tool, bool) {
	r.mu.RLock()
	defer r.mu.RUnlock()
	tool, ok := r.tools[name]
	return tool, ok
}

// GetMetadata retrieves metadata for a tool
func (r *Registry) GetMetadata(name string) (ToolMetadata, bool) {
	r.mu.RLock()
	defer r.mu.RUnlock()
	meta, ok := r.metadata[name]
	return meta, ok
}

// Execute runs a tool by name with the given arguments
func (r *Registry) Execute(name string, args map[string]any) (*Result, error) {
	tool, ok := r.Get(name)
	if !ok {
		return nil, fmt.Errorf("tool not found: %s", name)
	}
	return tool.Execute(args)
}

// GetDefinitions returns all tool definitions for LLM consumption
func (r *Registry) GetDefinitions() []llm.ToolDefinition {
	r.mu.RLock()
	defer r.mu.RUnlock()

	defs := make([]llm.ToolDefinition, 0, len(r.tools))
	for _, tool := range r.tools {
		defs = append(defs, llm.ToolDefinition{
			Name:        tool.Name(),
			Description: tool.Description(),
			Parameters:  tool.Parameters(),
		})
	}

	// Sort by name for consistent ordering
	sort.Slice(defs, func(i, j int) bool {
		return defs[i].Name < defs[j].Name
	})

	return defs
}

// List returns all registered tool names, sorted alphabetically
func (r *Registry) List() []string {
	r.mu.RLock()
	defer r.mu.RUnlock()

	names := make([]string, 0, len(r.tools))
	for name := range r.tools {
		names = append(names, name)
	}
	sort.Strings(names)
	return names
}

// ListByCategory returns tools filtered by category
func (r *Registry) ListByCategory(category Category) []string {
	r.mu.RLock()
	defer r.mu.RUnlock()

	var names []string
	for name := range r.tools {
		if meta, ok := r.metadata[name]; ok && meta.Category == category {
			names = append(names, name)
		}
	}
	sort.Strings(names)
	return names
}

// Count returns the number of registered tools
func (r *Registry) Count() int {
	r.mu.RLock()
	defer r.mu.RUnlock()
	return len(r.tools)
}

// Categories returns all unique categories with registered tools
func (r *Registry) Categories() []Category {
	r.mu.RLock()
	defer r.mu.RUnlock()

	catSet := make(map[Category]bool)
	for _, meta := range r.metadata {
		catSet[meta.Category] = true
	}

	cats := make([]Category, 0, len(catSet))
	for cat := range catSet {
		cats = append(cats, cat)
	}
	return cats
}
