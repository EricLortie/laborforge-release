package cloud

import (
	"github.com/laborforge/cli/internal/tools"
)

func init() {
	// Register cloud tools
	tools.Register(&ListInstancesTool{})
	tools.Register(&GetStatusTool{})
	tools.Register(&TriageTool{})
	tools.Register(&ContainerControlTool{})
	tools.Register(&SSHCommandTool{})
	tools.Register(&MigrationsTool{})
	tools.Register(&GitDeployTool{})
	tools.Register(&ProvidersListTool{})
}
