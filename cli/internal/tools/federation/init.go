package federation

import (
	"github.com/laborforge/cli/internal/tools"
)

func init() {
	// Register all federation/organization tools with the global registry
	tools.Register(&OrgStatusTool{})
	tools.Register(&OrgInitTool{})
	tools.Register(&OrgCreateTokenTool{})
	tools.Register(&OrgListTokensTool{})
	tools.Register(&OrgEnrollTool{})
	tools.Register(&OrgListEnvsTool{})
	tools.Register(&OrgRevokeTokenTool{})
}
