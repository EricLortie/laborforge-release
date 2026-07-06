// Package smoketools provides agential smoke-test runners for the LaborForge CLI.
//
// These tests exercise the platform's tool surface the way an external agent
// (or any in-stack agent reaching tools through the same MCP gateway) would
// actually use it: not just endpoint pokes but multi-step workflows. They
// never trigger LLM inference, so they're safe and free to run before adding
// provider credits.
package smoketools

import (
	"github.com/laborforge/cli/internal/tools"
)

func init() {
	tools.Register(&SmokeTool{})
	tools.Register(&FreshInstallTool{})
}
