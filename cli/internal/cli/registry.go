package cli

import (
	"fmt"
	"sort"
	"sync"

	"github.com/spf13/cobra"
)

// CommandInfo contains metadata about a registered command
type CommandInfo struct {
	Name        string   // Command name
	Description string   // Short description
	Category    string   // Command category (e.g., "auth", "config", "agent")
	Aliases     []string // Command aliases
	Hidden      bool     // Whether command is hidden from help
}

// CommandFactory creates a cobra.Command instance
type CommandFactory func() *cobra.Command

// RegisteredCommand represents a command registration
type RegisteredCommand struct {
	Info    CommandInfo
	Factory CommandFactory
}

// CommandRegistry manages CLI command registration
type CommandRegistry struct {
	mu       sync.RWMutex
	commands map[string]*RegisteredCommand
	order    []string
}

// NewCommandRegistry creates a new command registry
func NewCommandRegistry() *CommandRegistry {
	return &CommandRegistry{
		commands: make(map[string]*RegisteredCommand),
		order:    make([]string, 0),
	}
}

// globalRegistry is the default command registry
var (
	globalRegistry     *CommandRegistry
	globalRegistryOnce sync.Once
)

// GlobalRegistry returns the global command registry
func GlobalRegistry() *CommandRegistry {
	globalRegistryOnce.Do(func() {
		globalRegistry = NewCommandRegistry()
	})
	return globalRegistry
}

// Register adds a command to the registry
func (r *CommandRegistry) Register(info CommandInfo, factory CommandFactory) error {
	r.mu.Lock()
	defer r.mu.Unlock()

	if info.Name == "" {
		return fmt.Errorf("command name is required")
	}

	if factory == nil {
		return fmt.Errorf("command factory is required")
	}

	if _, exists := r.commands[info.Name]; exists {
		return fmt.Errorf("command %q already registered", info.Name)
	}

	r.commands[info.Name] = &RegisteredCommand{
		Info:    info,
		Factory: factory,
	}
	r.order = append(r.order, info.Name)

	return nil
}

// Get retrieves a registered command by name
func (r *CommandRegistry) Get(name string) (*RegisteredCommand, bool) {
	r.mu.RLock()
	defer r.mu.RUnlock()

	cmd, ok := r.commands[name]
	return cmd, ok
}

// List returns all registered commands in registration order
func (r *CommandRegistry) List() []*RegisteredCommand {
	r.mu.RLock()
	defer r.mu.RUnlock()

	result := make([]*RegisteredCommand, 0, len(r.order))
	for _, name := range r.order {
		if cmd, ok := r.commands[name]; ok {
			result = append(result, cmd)
		}
	}
	return result
}

// ListByCategory returns commands grouped by category
func (r *CommandRegistry) ListByCategory() map[string][]*RegisteredCommand {
	r.mu.RLock()
	defer r.mu.RUnlock()

	result := make(map[string][]*RegisteredCommand)
	for _, name := range r.order {
		cmd := r.commands[name]
		category := cmd.Info.Category
		if category == "" {
			category = "other"
		}
		result[category] = append(result[category], cmd)
	}
	return result
}

// Categories returns all registered categories sorted alphabetically
func (r *CommandRegistry) Categories() []string {
	r.mu.RLock()
	defer r.mu.RUnlock()

	categorySet := make(map[string]bool)
	for _, cmd := range r.commands {
		category := cmd.Info.Category
		if category == "" {
			category = "other"
		}
		categorySet[category] = true
	}

	categories := make([]string, 0, len(categorySet))
	for cat := range categorySet {
		categories = append(categories, cat)
	}
	sort.Strings(categories)
	return categories
}

// Count returns the number of registered commands
func (r *CommandRegistry) Count() int {
	r.mu.RLock()
	defer r.mu.RUnlock()
	return len(r.commands)
}

// BuildCommands creates cobra.Command instances for all registered commands
func (r *CommandRegistry) BuildCommands() []*cobra.Command {
	r.mu.RLock()
	defer r.mu.RUnlock()

	result := make([]*cobra.Command, 0, len(r.order))
	for _, name := range r.order {
		if cmd, ok := r.commands[name]; ok {
			result = append(result, cmd.Factory())
		}
	}
	return result
}

// AttachTo adds all registered commands to a parent command
func (r *CommandRegistry) AttachTo(parent *cobra.Command) {
	for _, cmd := range r.BuildCommands() {
		parent.AddCommand(cmd)
	}
}

// RegisterCommand is a convenience function to register with the global registry
func RegisterCommand(info CommandInfo, factory CommandFactory) error {
	return GlobalRegistry().Register(info, factory)
}

// MustRegisterCommand registers a command and panics on error
func MustRegisterCommand(info CommandInfo, factory CommandFactory) {
	if err := RegisterCommand(info, factory); err != nil {
		panic(err)
	}
}

// CommandCategories defines standard command categories
var CommandCategories = struct {
	Auth   string
	Config string
	Agent  string
	Chat   string
	Tools  string
	System string
	Dev    string
	Other  string
}{
	Auth:   "auth",
	Config: "config",
	Agent:  "agent",
	Chat:   "chat",
	Tools:  "tools",
	System: "system",
	Dev:    "dev",
	Other:  "other",
}

// CategoryDescriptions provides human-readable descriptions for categories
var CategoryDescriptions = map[string]string{
	"auth":   "Authentication & Authorization",
	"config": "Configuration Management",
	"agent":  "Agent Operations",
	"chat":   "Chat & Conversations",
	"tools":  "Tool Management",
	"system": "System Administration",
	"dev":    "Development & Debugging",
	"other":  "Other Commands",
}
