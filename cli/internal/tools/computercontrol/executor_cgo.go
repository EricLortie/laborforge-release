//go:build cgo && !windows
// +build cgo,!windows

package computercontrol

import (
	"bytes"
	"encoding/base64"
	"fmt"
	"image"
	"image/color"
	"image/draw"
	"image/png"
	"strings"

	"github.com/go-vgo/robotgo"
)

// ActionExecutor handles OS-level computer actions
type ActionExecutor struct {
	permGuard *PermissionGuard
}

// NewActionExecutor creates a new action executor
func NewActionExecutor(config PermissionConfig) *ActionExecutor {
	return &ActionExecutor{
		permGuard: NewPermissionGuard(config),
	}
}

// Execute performs the action and returns result
func (e *ActionExecutor) Execute(action ControlAction) ActionResult {
	// Check permissions
	if !e.permGuard.IsAllowed(action) {
		return ActionResult{
			Type:     "action_result",
			ActionID: action.ActionID,
			Success:  false,
			Error:    "Action not allowed by permission config",
		}
	}

	switch action.Action {
	case "screenshot":
		return e.screenshot(action)
	case "left_click", "click":
		return e.click(action, "left", false)
	case "right_click":
		return e.click(action, "right", false)
	case "double_click":
		return e.click(action, "left", true)
	case "type":
		return e.typeText(action)
	case "key":
		return e.pressKey(action)
	case "mouse_move", "move":
		return e.moveMouse(action)
	case "scroll":
		return e.scroll(action)
	default:
		return ActionResult{
			Type:     "action_result",
			ActionID: action.ActionID,
			Success:  false,
			Error:    fmt.Sprintf("Unknown action: %s", action.Action),
		}
	}
}

func (e *ActionExecutor) screenshot(action ControlAction) ActionResult {
	var img image.Image

	// Get screen size
	width, height := robotgo.GetScreenSize()

	if action.Region != nil {
		// Capture specific region
		bitmap := robotgo.CaptureScreen(
			action.Region.X,
			action.Region.Y,
			action.Region.Width,
			action.Region.Height,
		)
		if bitmap == nil {
			return ActionResult{
				Type:     "action_result",
				ActionID: action.ActionID,
				Success:  false,
				Error:    "Failed to capture screen region",
			}
		}
		defer robotgo.FreeBitmap(bitmap)
		img = robotgo.ToImage(bitmap)
		width = action.Region.Width
		height = action.Region.Height
	} else {
		// Capture full screen
		bitmap := robotgo.CaptureScreen()
		if bitmap == nil {
			return ActionResult{
				Type:     "action_result",
				ActionID: action.ActionID,
				Success:  false,
				Error:    "Failed to capture screen",
			}
		}
		defer robotgo.FreeBitmap(bitmap)
		img = robotgo.ToImage(bitmap)
	}

	if img == nil {
		return ActionResult{
			Type:     "action_result",
			ActionID: action.ActionID,
			Success:  false,
			Error:    "Failed to convert bitmap to image",
		}
	}

	// Apply blocked regions filter
	img = e.permGuard.FilterScreenshot(img)

	// Encode to PNG base64
	var buf bytes.Buffer
	if err := png.Encode(&buf, img); err != nil {
		return ActionResult{
			Type:     "action_result",
			ActionID: action.ActionID,
			Success:  false,
			Error:    fmt.Sprintf("PNG encode failed: %v", err),
		}
	}

	return ActionResult{
		Type:     "action_result",
		ActionID: action.ActionID,
		Success:  true,
		Image:    base64.StdEncoding.EncodeToString(buf.Bytes()),
		Width:    width,
		Height:   height,
	}
}

func (e *ActionExecutor) click(action ControlAction, button string, double bool) ActionResult {
	if len(action.Coordinate) != 2 {
		return ActionResult{
			Type:     "action_result",
			ActionID: action.ActionID,
			Success:  false,
			Error:    "Invalid coordinates - expected [x, y]",
		}
	}

	x, y := action.Coordinate[0], action.Coordinate[1]

	// Move to position
	robotgo.Move(x, y)

	// Click
	if double {
		robotgo.Click(button, true)
	} else {
		robotgo.Click(button)
	}

	return ActionResult{
		Type:     "action_result",
		ActionID: action.ActionID,
		Success:  true,
	}
}

func (e *ActionExecutor) typeText(action ControlAction) ActionResult {
	if action.Text == "" {
		return ActionResult{
			Type:     "action_result",
			ActionID: action.ActionID,
			Success:  false,
			Error:    "No text provided for type action",
		}
	}

	robotgo.TypeStr(action.Text)

	return ActionResult{
		Type:     "action_result",
		ActionID: action.ActionID,
		Success:  true,
	}
}

func (e *ActionExecutor) pressKey(action ControlAction) ActionResult {
	if action.Text == "" {
		return ActionResult{
			Type:     "action_result",
			ActionID: action.ActionID,
			Success:  false,
			Error:    "No key provided for key action",
		}
	}

	// Parse key combination like "ctrl+s"
	parts := strings.Split(strings.ToLower(action.Text), "+")

	if len(parts) == 1 {
		// Single key
		robotgo.KeyTap(parts[0])
	} else {
		// Key with modifiers
		key := parts[len(parts)-1]
		modifiers := parts[:len(parts)-1]
		robotgo.KeyTap(key, modifiers...)
	}

	return ActionResult{
		Type:     "action_result",
		ActionID: action.ActionID,
		Success:  true,
	}
}

func (e *ActionExecutor) moveMouse(action ControlAction) ActionResult {
	if len(action.Coordinate) != 2 {
		return ActionResult{
			Type:     "action_result",
			ActionID: action.ActionID,
			Success:  false,
			Error:    "Invalid coordinates - expected [x, y]",
		}
	}

	x, y := action.Coordinate[0], action.Coordinate[1]
	robotgo.Move(x, y)

	return ActionResult{
		Type:     "action_result",
		ActionID: action.ActionID,
		Success:  true,
	}
}

func (e *ActionExecutor) scroll(action ControlAction) ActionResult {
	// Move to position if specified
	if len(action.Coordinate) == 2 {
		robotgo.Move(action.Coordinate[0], action.Coordinate[1])
	}

	amount := action.ScrollAmount
	if amount == 0 {
		amount = 3 // Default scroll amount
	}

	switch action.ScrollDirection {
	case "up":
		robotgo.Scroll(0, amount)
	case "down":
		robotgo.Scroll(0, -amount)
	case "left":
		robotgo.Scroll(-amount, 0)
	case "right":
		robotgo.Scroll(amount, 0)
	default:
		// Default to down
		robotgo.Scroll(0, -amount)
	}

	return ActionResult{
		Type:     "action_result",
		ActionID: action.ActionID,
		Success:  true,
	}
}

// GetScreenSize returns the screen dimensions (requires CGO)
func GetScreenSize() (int, int) {
	return robotgo.GetScreenSize()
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

// FilterScreenshot blacks out blocked regions in the screenshot
func (p *PermissionGuard) FilterScreenshot(img image.Image) image.Image {
	if len(p.config.BlockedRegions) == 0 {
		return img
	}

	// Create a copy of the image
	bounds := img.Bounds()
	filtered := image.NewRGBA(bounds)
	draw.Draw(filtered, bounds, img, image.Point{}, draw.Src)

	// Black out blocked regions
	black := &image.Uniform{color.Black}
	for _, region := range p.config.BlockedRegions {
		rect := image.Rect(region.X, region.Y, region.X+region.Width, region.Y+region.Height)
		draw.Draw(filtered, rect, black, image.Point{}, draw.Src)
	}

	return filtered
}
