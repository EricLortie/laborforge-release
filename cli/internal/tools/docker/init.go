package docker

import (
	"github.com/laborforge/cli/internal/tools"
)

func init() {
	// Register all docker tools with the global registry
	tools.Register(&PullTool{})
	tools.Register(&ComposeUpTool{})
	tools.Register(&ComposeDownTool{})
	tools.Register(&ComposeBuildTool{})
	tools.Register(&LogsTool{})
	tools.Register(&StatusTool{})
}
