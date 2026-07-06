package openclaw

import (
	"github.com/laborforge/cli/internal/tools"
)

func init() {
	// Register all OpenClaw tools with the global registry
	tools.Register(&StatusTool{})
	tools.Register(&StartTool{})
	tools.Register(&StopTool{})
	tools.Register(&SeedTool{})
}
