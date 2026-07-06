package config

import "github.com/laborforge/cli/internal/tools"

func init() {
	// Register all config tools
	tools.Register(&ListProvidersTool{})
	tools.Register(&SetAPIKeyTool{})
	tools.Register(&GetAPIKeyTool{})
	tools.Register(&ValidateAPIKeyTool{})
	tools.Register(&ImportKeysTool{})
	tools.Register(&ShowConfigTool{})
}
