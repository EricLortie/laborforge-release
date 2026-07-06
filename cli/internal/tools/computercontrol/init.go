package computercontrol

import (
	"github.com/laborforge/cli/internal/tools"
)

func init() {
	// Register computer control tools
	tools.Register(&StartControlTool{})
	tools.Register(&StopControlTool{})
	tools.Register(&ControlStatusTool{})
	tools.Register(&TestScreenshotTool{})
	tools.Register(&ListAllowedActionsTool{})
}
