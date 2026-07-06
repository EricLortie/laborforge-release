package workflow

import "github.com/laborforge/cli/internal/tools"

func init() {
	// Register all workflow diagnostic tools
	tools.Register(&RunDiagnosticsTool{})
	tools.Register(&CheckContainerTool{})
	tools.Register(&DiagnosticsHelpTool{})
	tools.Register(&QuickHealthTool{})
	tools.Register(&ProviderDiagnosticsTool{})
	tools.Register(&MCPDiagnosticsTool{})
	tools.Register(&ExecutionDiagnosticsTool{})
}
