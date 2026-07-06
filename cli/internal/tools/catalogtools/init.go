package catalogtools

import (
	"github.com/laborforge/cli/internal/tools"
)

func init() {
	// Register all catalog tools with the global registry
	tools.Register(NewListBundlesTool())
	tools.Register(NewGetBundleTool())
	tools.Register(NewListEcosystemsTool())
	tools.Register(NewListIntegrationsTool())
}
