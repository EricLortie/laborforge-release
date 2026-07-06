package testtools

import (
	"github.com/laborforge/cli/internal/tools"
)

func init() {
	// Register all testing tools with the global registry
	tools.Register(&TestTool{})
	tools.Register(&LogsTool{})
}
