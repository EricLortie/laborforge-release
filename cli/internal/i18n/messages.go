package i18n

// DefaultBundle creates the default English message bundle
func DefaultBundle() *Bundle {
	bundle := NewBundle(LocaleEnUS)
	bundle.AddAll(DefaultMessages)
	return bundle
}

// DefaultMessages contains the default English translations
var DefaultMessages = Messages{
	// General
	"app.name":        "LaborForge CLI",
	"app.description": "Command-line interface for LaborForge AI platform",
	"app.version":     "Version {0}",

	// Common actions
	"action.cancel":   "Cancel",
	"action.confirm":  "Confirm",
	"action.continue": "Continue",
	"action.done":     "Done",
	"action.exit":     "Exit",
	"action.retry":    "Retry",
	"action.skip":     "Skip",
	"action.back":     "Back",
	"action.next":     "Next",
	"action.save":     "Save",
	"action.delete":   "Delete",
	"action.edit":     "Edit",
	"action.create":   "Create",
	"action.select":   "Select",

	// Status messages
	"status.loading":    "Loading...",
	"status.saving":     "Saving...",
	"status.connecting": "Connecting...",
	"status.success":    "Success",
	"status.failed":     "Failed",
	"status.error":      "Error",
	"status.warning":    "Warning",
	"status.info":       "Info",

	// Error messages
	"error.generic":          "An error occurred: {0}",
	"error.not_found":        "{0} not found",
	"error.invalid_input":    "Invalid input: {0}",
	"error.required":         "{0} is required",
	"error.network":          "Network error: {0}",
	"error.auth":             "Authentication error: {0}",
	"error.permission":       "Permission denied: {0}",
	"error.timeout":          "Operation timed out",
	"error.config_not_found": "Configuration file not found",
	"error.config_invalid":   "Invalid configuration: {0}",

	// Auth commands
	"auth.login":             "Log in to LaborForge",
	"auth.logout":            "Log out of LaborForge",
	"auth.status":            "Show authentication status",
	"auth.prompt.email":      "Enter your email address",
	"auth.prompt.password":   "Enter your password",
	"auth.prompt.api_key":    "Enter your API key",
	"auth.success.login":     "Successfully logged in as {0}",
	"auth.success.logout":    "Successfully logged out",
	"auth.error.invalid":     "Invalid credentials",
	"auth.error.expired":     "Session expired, please log in again",
	"auth.status.logged_in":  "Logged in as {0}",
	"auth.status.logged_out": "Not logged in",

	// Config commands
	"config.show":            "Show current configuration",
	"config.set":             "Set a configuration value",
	"config.get":             "Get a configuration value",
	"config.reset":           "Reset configuration to defaults",
	"config.path":            "Configuration file: {0}",
	"config.key":             "Key: {0}",
	"config.value":           "Value: {0}",
	"config.success.set":     "Configuration updated: {0} = {1}",
	"config.success.reset":   "Configuration reset to defaults",
	"config.error.not_found": "Configuration key not found: {0}",

	// Provider commands
	"provider.list":            "List available providers",
	"provider.add":             "Add a provider",
	"provider.remove":          "Remove a provider",
	"provider.test":            "Test provider connection",
	"provider.default":         "Set default provider",
	"provider.name":            "Provider: {0}",
	"provider.type":            "Type: {0}",
	"provider.status.active":   "Active",
	"provider.status.inactive": "Inactive",
	"provider.status.error":    "Error",
	"provider.success.added":   "Provider {0} added successfully",
	"provider.success.removed": "Provider {0} removed",
	"provider.success.test":    "Connection to {0} successful",
	"provider.error.not_found": "Provider not found: {0}",
	"provider.error.exists":    "Provider already exists: {0}",
	"provider.error.test":      "Connection to {0} failed: {1}",

	// Agent commands
	"agent.list":            "List available agents",
	"agent.create":          "Create a new agent",
	"agent.delete":          "Delete an agent",
	"agent.info":            "Show agent information",
	"agent.name":            "Agent: {0}",
	"agent.model":           "Model: {0}",
	"agent.tools":           "Tools: {0}",
	"agent.success.created": "Agent {0} created successfully",
	"agent.success.deleted": "Agent {0} deleted",
	"agent.error.not_found": "Agent not found: {0}",
	"agent.error.exists":    "Agent already exists: {0}",
	"agent.count.one":       "{0} agent",
	"agent.count.other":     "{0} agents",

	// Chat commands
	"chat.start":               "Start a chat session",
	"chat.history":             "View chat history",
	"chat.clear":               "Clear chat history",
	"chat.prompt.message":      "Enter your message",
	"chat.prompt.agent":        "Select an agent",
	"chat.thinking":            "Thinking...",
	"chat.streaming":           "Receiving response...",
	"chat.success.cleared":     "Chat history cleared",
	"chat.error.empty":         "Message cannot be empty",
	"chat.message.count.one":   "{0} message",
	"chat.message.count.other": "{0} messages",

	// Tool commands
	"tool.list":            "List available tools",
	"tool.info":            "Show tool information",
	"tool.run":             "Run a tool",
	"tool.name":            "Tool: {0}",
	"tool.description":     "Description: {0}",
	"tool.parameters":      "Parameters:",
	"tool.success.run":     "Tool {0} executed successfully",
	"tool.error.not_found": "Tool not found: {0}",
	"tool.error.run":       "Tool execution failed: {0}",

	// MCP commands
	"mcp.servers":              "List MCP servers",
	"mcp.connect":              "Connect to MCP server",
	"mcp.disconnect":           "Disconnect from MCP server",
	"mcp.status":               "Show MCP connection status",
	"mcp.server.name":          "Server: {0}",
	"mcp.server.status":        "Status: {0}",
	"mcp.success.connected":    "Connected to {0}",
	"mcp.success.disconnected": "Disconnected from {0}",
	"mcp.error.connection":     "Failed to connect to {0}: {1}",

	// Ecosystem commands
	"ecosystem.list":            "List ecosystems",
	"ecosystem.switch":          "Switch ecosystem",
	"ecosystem.current":         "Current ecosystem: {0}",
	"ecosystem.success.switch":  "Switched to ecosystem: {0}",
	"ecosystem.error.not_found": "Ecosystem not found: {0}",

	// System commands
	"system.info":    "Show system information",
	"system.health":  "Check system health",
	"system.version": "Show version information",
	"system.update":  "Check for updates",

	// Wizard messages
	"wizard.welcome":  "Welcome to {0}",
	"wizard.step":     "Step {0} of {1}",
	"wizard.complete": "Setup complete!",
	"wizard.progress": "{0}% complete",

	// Help text
	"help.usage":    "Usage: {0}",
	"help.commands": "Commands:",
	"help.flags":    "Flags:",
	"help.examples": "Examples:",
	"help.more":     "Use \"{0} --help\" for more information",

	// Pluralization examples
	"items.zero":  "No items",
	"items.one":   "{0} item",
	"items.other": "{0} items",

	"files.zero":  "No files",
	"files.one":   "{0} file",
	"files.few":   "{0} files",
	"files.other": "{0} files",

	// Time-related
	"time.now":       "Just now",
	"time.seconds":   "{0} seconds ago",
	"time.minutes":   "{0} minutes ago",
	"time.hours":     "{0} hours ago",
	"time.days":      "{0} days ago",
	"time.yesterday": "Yesterday",

	// Confirmation prompts
	"confirm.delete":    "Are you sure you want to delete {0}?",
	"confirm.overwrite": "File {0} already exists. Overwrite?",
	"confirm.proceed":   "Do you want to proceed?",
	"confirm.yes":       "Yes",
	"confirm.no":        "No",

	// Keyboard hints
	"key.enter":  "Press Enter to continue",
	"key.escape": "Press Escape to cancel",
	"key.arrows": "Use arrow keys to navigate",
	"key.space":  "Press Space to select",
	"key.ctrl_c": "Press Ctrl+C to exit",
}
