package lifecycle

import (
	"github.com/laborforge/cli/internal/tools"
)

func init() {
	// Register all lifecycle tools with the global registry
	tools.Register(&ResetTool{})
	tools.Register(&RebuildTool{})
	tools.Register(&RestartTool{})
	tools.Register(&ExecTool{})
	tools.Register(&RecoveryTool{})
	tools.Register(&FrontendTool{})
	tools.Register(&MaintenanceModeTool{})
}
