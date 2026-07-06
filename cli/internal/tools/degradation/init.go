package degradation

import "github.com/laborforge/cli/internal/tools"

func init() {
	// Register all degradation management tools
	tools.Register(&DegradationStatusTool{})
	tools.Register(&DiagnoseEntityTool{})
	tools.Register(&ListEcosystemsTool{})
	tools.Register(&RecoverEcosystemTool{})
	tools.Register(&RecoverAllTool{})
	tools.Register(&SelfHealingCheckTool{})
	tools.Register(&ResetBackoffTool{})
	tools.Register(&ClearGracePeriodTool{})
}
