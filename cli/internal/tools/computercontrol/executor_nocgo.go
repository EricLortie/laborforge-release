//go:build !cgo && !windows
// +build !cgo,!windows

package computercontrol

import (
	"fmt"
	"image"
	"strings"
)

// ActionExecutor handles OS-level computer actions (stub for non-CGO builds)
type ActionExecutor struct {
	permGuard *PermissionGuard
}

// NewActionExecutor creates a new action executor (stub for non-CGO builds)
func NewActionExecutor(config PermissionConfig) *ActionExecutor {
	return &ActionExecutor{
		permGuard: NewPermissionGuard(config),
	}
}

// Execute performs the action and returns result (stub for non-CGO builds)
func (e *ActionExecutor) Execute(action ControlAction) ActionResult {
	return ActionResult{
		Type:     "action_result",
		ActionID: action.ActionID,
		Success:  false,
		Error:    "Computer control requires CGO build. Rebuild CLI with CGO_ENABLED=1 and a C compiler (MinGW-w64 on Windows)",
	}
}

// GetScreenSize returns the screen dimensions (stub - returns default values)
func GetScreenSize() (int, int) {
	return 1920, 1080 // Default values when CGO not available
}

// PermissionGuard enforces local permission policies
type PermissionGuard struct {
	config PermissionConfig
}

// NewPermissionGuard creates a new permission guard
func NewPermissionGuard(config PermissionConfig) *PermissionGuard {
	return &PermissionGuard{config: config}
}

// IsAllowed checks if an action is permitted
func (p *PermissionGuard) IsAllowed(action ControlAction) bool {
	// Check action type is in allowed list
	if len(p.config.AllowedActions) > 0 {
		allowed := false
		// Normalize action name
		actionName := strings.Replace(action.Action, "left_", "", 1)
		actionName = strings.Replace(actionName, "right_", "", 1)
		actionName = strings.Replace(actionName, "double_", "", 1)

		for _, a := range p.config.AllowedActions {
			if a == action.Action || a == actionName || a == "all" {
				allowed = true
				break
			}
		}
		if !allowed {
			return false
		}
	}

	// Check blocked regions for click/move actions
	if len(p.config.BlockedRegions) > 0 && len(action.Coordinate) == 2 {
		x, y := action.Coordinate[0], action.Coordinate[1]
		for _, region := range p.config.BlockedRegions {
			if p.pointInRegion(x, y, region) {
				return false
			}
		}
	}

	return true
}

func (p *PermissionGuard) pointInRegion(x, y int, r Region) bool {
	return x >= r.X && x <= r.X+r.Width && y >= r.Y && y <= r.Y+r.Height
}

// FilterScreenshot blacks out blocked regions in the screenshot (stub - returns original)
func (p *PermissionGuard) FilterScreenshot(img image.Image) image.Image {
	return img
}

// CheckCGOSupport returns whether CGO is supported in this build
func CheckCGOSupport() (bool, string) {
	return false, fmt.Sprintf("Computer control features require CGO. " +
		"To enable, rebuild with CGO_ENABLED=1 and a C compiler:\n" +
		"  - Windows: Install MinGW-w64 (https://www.mingw-w64.org/)\n" +
		"  - Linux: Install gcc (apt install gcc)\n" +
		"  - macOS: Install Xcode Command Line Tools (xcode-select --install)")
}
