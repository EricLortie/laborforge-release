package passwordgate

import (
	"github.com/laborforge/cli/internal/tools"
)

func init() {
	// Register all password gate tools with the global registry
	tools.Register(&StatusTool{})
	tools.Register(&EnableTool{})
	tools.Register(&DisableTool{})
	tools.Register(&SetPasswordTool{})
	tools.Register(&ClearSessionsTool{})
}
