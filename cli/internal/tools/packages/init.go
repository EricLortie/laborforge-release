// Package packages provides tools for managing LaborForge package signing and security.
package packages

import (
	"github.com/laborforge/cli/internal/tools"
)

func init() {
	// Register all package management tools with the global registry

	// Core signing tools
	tools.Register(&SigningStatusTool{})
	tools.Register(&GenerateKeysTool{})
	tools.Register(&ProvisionRootKeyTool{}) // release ROOT key (trust model B)
	tools.Register(&SignAllTool{})
	tools.Register(&SignManifestTool{})
	tools.Register(&VerifyManifestTool{})
	tools.Register(&AuditRecoverTool{})

	// Federation-aware signing tools for multi-tenant environments
	tools.Register(&FederationKeysTool{})
	tools.Register(&VerifyFederatedPackageTool{})
}
