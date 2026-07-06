package healthtools

import (
	"github.com/laborforge/cli/internal/tools"
)

func init() {
	// Register all health tools with the global registry
	tools.Register(&HealthTool{})
	tools.Register(&DoctorTool{})
}
