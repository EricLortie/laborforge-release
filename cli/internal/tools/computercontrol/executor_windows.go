//go:build windows && !cgo
// +build windows,!cgo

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
	"syscall"

	"github.com/kbinani/screenshot"
)

var (
	user32           = syscall.NewLazyDLL("user32.dll")
	procSetCursorPos = user32.NewProc("SetCursorPos")
	procGetCursorPos = user32.NewProc("GetCursorPos")
	procMouseEvent   = user32.NewProc("mouse_event")
	procKeyboardEv   = user32.NewProc("keybd_event")
	procGetSystemMet = user32.NewProc("GetSystemMetrics")
)

const (
	MOUSEEVENTF_MOVE       = 0x0001
	MOUSEEVENTF_LEFTDOWN   = 0x0002
	MOUSEEVENTF_LEFTUP     = 0x0004
	MOUSEEVENTF_RIGHTDOWN  = 0x0008
	MOUSEEVENTF_RIGHTUP    = 0x0010
	MOUSEEVENTF_MIDDLEDOWN = 0x0020
	MOUSEEVENTF_MIDDLEUP   = 0x0040
	MOUSEEVENTF_WHEEL      = 0x0800
	MOUSEEVENTF_HWHEEL     = 0x1000
	MOUSEEVENTF_ABSOLUTE   = 0x8000
	KEYEVENTF_KEYUP        = 0x0002
	KEYEVENTF_EXTENDEDKEY  = 0x0001
	SM_CXSCREEN            = 0
	SM_CYSCREEN            = 1
	WHEEL_DELTA            = 120
)

// Virtual key codes
var keyMap = map[string]uint16{
	"backspace": 0x08, "tab": 0x09, "enter": 0x0D, "return": 0x0D,
	"shift": 0x10, "ctrl": 0x11, "control": 0x11, "alt": 0x12, "menu": 0x12,
	"pause": 0x13, "capslock": 0x14, "escape": 0x1B, "esc": 0x1B,
	"space": 0x20, "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24,
	"left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
	"printscreen": 0x2C, "insert": 0x2D, "delete": 0x2E,
	"0": 0x30, "1": 0x31, "2": 0x32, "3": 0x33, "4": 0x34,
	"5": 0x35, "6": 0x36, "7": 0x37, "8": 0x38, "9": 0x39,
	"a": 0x41, "b": 0x42, "c": 0x43, "d": 0x44, "e": 0x45,
	"f": 0x46, "g": 0x47, "h": 0x48, "i": 0x49, "j": 0x4A,
	"k": 0x4B, "l": 0x4C, "m": 0x4D, "n": 0x4E, "o": 0x4F,
	"p": 0x50, "q": 0x51, "r": 0x52, "s": 0x53, "t": 0x54,
	"u": 0x55, "v": 0x56, "w": 0x57, "x": 0x58, "y": 0x59, "z": 0x5A,
	"lwin": 0x5B, "rwin": 0x5C,
	"f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74,
	"f6": 0x75, "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79,
	"f11": 0x7A, "f12": 0x7B,
	"numlock": 0x90, "scrolllock": 0x91,
}

// ActionExecutor handles OS-level computer actions (Windows pure-Go version)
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
		return e.captureScreenshot(action)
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

func (e *ActionExecutor) captureScreenshot(action ControlAction) ActionResult {
	var img *image.RGBA
	var err error
	var width, height int

	if action.Region != nil {
		// Capture specific region
		rect := image.Rect(
			action.Region.X,
			action.Region.Y,
			action.Region.X+action.Region.Width,
			action.Region.Y+action.Region.Height,
		)
		img, err = screenshot.CaptureRect(rect)
		width = action.Region.Width
		height = action.Region.Height
	} else {
		// Capture primary display
		bounds := screenshot.GetDisplayBounds(0)
		img, err = screenshot.CaptureRect(bounds)
		width = bounds.Dx()
		height = bounds.Dy()
	}

	if err != nil {
		return ActionResult{
			Type:     "action_result",
			ActionID: action.ActionID,
			Success:  false,
			Error:    fmt.Sprintf("Screenshot failed: %v", err),
		}
	}

	// Apply blocked regions filter
	filtered := e.permGuard.FilterScreenshot(img)

	// Encode to PNG base64
	var buf bytes.Buffer
	if err = png.Encode(&buf, filtered); err != nil {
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

	// Move cursor
	procSetCursorPos.Call(uintptr(x), uintptr(y))

	// Determine button events
	var downEvent, upEvent uint32
	switch button {
	case "right":
		downEvent = MOUSEEVENTF_RIGHTDOWN
		upEvent = MOUSEEVENTF_RIGHTUP
	case "middle":
		downEvent = MOUSEEVENTF_MIDDLEDOWN
		upEvent = MOUSEEVENTF_MIDDLEUP
	default: // left
		downEvent = MOUSEEVENTF_LEFTDOWN
		upEvent = MOUSEEVENTF_LEFTUP
	}

	// Perform click
	procMouseEvent.Call(uintptr(downEvent), 0, 0, 0, 0)
	procMouseEvent.Call(uintptr(upEvent), 0, 0, 0, 0)

	// Double click
	if double {
		procMouseEvent.Call(uintptr(downEvent), 0, 0, 0, 0)
		procMouseEvent.Call(uintptr(upEvent), 0, 0, 0, 0)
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

	// Type each character
	for _, ch := range action.Text {
		vk, shift := charToVK(ch)
		if vk == 0 {
			continue
		}

		if shift {
			procKeyboardEv.Call(uintptr(0x10), 0, 0, 0) // Shift down
		}
		procKeyboardEv.Call(uintptr(vk), 0, 0, 0)                        // Key down
		procKeyboardEv.Call(uintptr(vk), 0, uintptr(KEYEVENTF_KEYUP), 0) // Key up
		if shift {
			procKeyboardEv.Call(uintptr(0x10), 0, uintptr(KEYEVENTF_KEYUP), 0) // Shift up
		}
	}

	return ActionResult{
		Type:     "action_result",
		ActionID: action.ActionID,
		Success:  true,
	}
}

func charToVK(ch rune) (uint16, bool) {
	// Basic ASCII to VK mapping
	if ch >= 'a' && ch <= 'z' {
		return uint16(0x41 + (ch - 'a')), false
	}
	if ch >= 'A' && ch <= 'Z' {
		return uint16(0x41 + (ch - 'A')), true
	}
	if ch >= '0' && ch <= '9' {
		return uint16(0x30 + (ch - '0')), false
	}
	switch ch {
	case ' ':
		return 0x20, false
	case '\n', '\r':
		return 0x0D, false
	case '\t':
		return 0x09, false
	case '.':
		return 0xBE, false
	case ',':
		return 0xBC, false
	case '-':
		return 0xBD, false
	case '=':
		return 0xBB, false
	case '/':
		return 0xBF, false
	case '\\':
		return 0xDC, false
	case '[':
		return 0xDB, false
	case ']':
		return 0xDD, false
	case ';':
		return 0xBA, false
	case '\'':
		return 0xDE, false
	case '`':
		return 0xC0, false
	}
	return 0, false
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

	var modifiers []uint16
	var mainKey uint16

	for i, part := range parts {
		if vk, ok := keyMap[part]; ok {
			if i == len(parts)-1 {
				mainKey = vk
			} else {
				modifiers = append(modifiers, vk)
			}
		}
	}

	if mainKey == 0 {
		return ActionResult{
			Type:     "action_result",
			ActionID: action.ActionID,
			Success:  false,
			Error:    fmt.Sprintf("Unknown key: %s", action.Text),
		}
	}

	// Press modifiers
	for _, mod := range modifiers {
		procKeyboardEv.Call(uintptr(mod), 0, 0, 0)
	}

	// Press main key
	procKeyboardEv.Call(uintptr(mainKey), 0, 0, 0)
	procKeyboardEv.Call(uintptr(mainKey), 0, uintptr(KEYEVENTF_KEYUP), 0)

	// Release modifiers
	for i := len(modifiers) - 1; i >= 0; i-- {
		procKeyboardEv.Call(uintptr(modifiers[i]), 0, uintptr(KEYEVENTF_KEYUP), 0)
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
	procSetCursorPos.Call(uintptr(x), uintptr(y))

	return ActionResult{
		Type:     "action_result",
		ActionID: action.ActionID,
		Success:  true,
	}
}

func (e *ActionExecutor) scroll(action ControlAction) ActionResult {
	// Move to position if specified
	if len(action.Coordinate) == 2 {
		procSetCursorPos.Call(uintptr(action.Coordinate[0]), uintptr(action.Coordinate[1]))
	}

	amount := action.ScrollAmount
	if amount == 0 {
		amount = 3
	}

	wheelAmount := amount * WHEEL_DELTA

	switch action.ScrollDirection {
	case "up":
		procMouseEvent.Call(uintptr(MOUSEEVENTF_WHEEL), 0, 0, uintptr(uint32(wheelAmount)), 0)
	case "down":
		procMouseEvent.Call(uintptr(MOUSEEVENTF_WHEEL), 0, 0, uintptr(uint32(-wheelAmount)), 0)
	case "left":
		procMouseEvent.Call(uintptr(MOUSEEVENTF_HWHEEL), 0, 0, uintptr(uint32(-wheelAmount)), 0)
	case "right":
		procMouseEvent.Call(uintptr(MOUSEEVENTF_HWHEEL), 0, 0, uintptr(uint32(wheelAmount)), 0)
	default:
		procMouseEvent.Call(uintptr(MOUSEEVENTF_WHEEL), 0, 0, uintptr(uint32(-wheelAmount)), 0)
	}

	return ActionResult{
		Type:     "action_result",
		ActionID: action.ActionID,
		Success:  true,
	}
}

// GetScreenSize returns the screen dimensions
func GetScreenSize() (int, int) {
	bounds := screenshot.GetDisplayBounds(0)
	return bounds.Dx(), bounds.Dy()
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
	if len(p.config.AllowedActions) > 0 {
		allowed := false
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

	bounds := img.Bounds()
	filtered := image.NewRGBA(bounds)
	draw.Draw(filtered, bounds, img, image.Point{}, draw.Src)

	black := &image.Uniform{color.Black}
	for _, region := range p.config.BlockedRegions {
		rect := image.Rect(region.X, region.Y, region.X+region.Width, region.Y+region.Height)
		draw.Draw(filtered, rect, black, image.Point{}, draw.Src)
	}

	return filtered
}

// CheckCGOSupport returns whether CGO is supported in this build
func CheckCGOSupport() (bool, string) {
	return false, "Using pure-Go Windows implementation (no CGO required)"
}
