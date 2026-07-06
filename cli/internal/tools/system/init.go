package system

import (
	"github.com/laborforge/cli/internal/tools"
)

func init() {
	// Register all system tools with the global registry
	tools.Register(&CheckPrerequisitesTool{})
	tools.Register(&DetectOSTool{})
	tools.Register(&CheckDockerTool{})
	tools.Register(&CheckKubectlTool{})
	tools.Register(&CheckGcloudTool{})
	tools.Register(&StatusTool{})
}
