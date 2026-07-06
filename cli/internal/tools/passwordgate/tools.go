package passwordgate

import (
	"fmt"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/tools"
)

// findAPIContainer locates the running API container
func findAPIContainer() string {
	containers := []string{
		"laborforge-dev-api-1",
		"laborforge-api-1",
	}
	for _, name := range containers {
		cmd := executil.Command("docker", "inspect", name, "--format", "{{.State.Running}}")
		output, err := cmd.Output()
		if err == nil && strings.TrimSpace(string(output)) == "true" {
			return name
		}
	}
	return ""
}

// execPythonInContainer runs a Python script in the API container
func execPythonInContainer(container, script string) (string, error) {
	cmd := executil.Command("docker", "exec", container, "python", "-c", script)
	output, err := cmd.CombinedOutput()
	return string(output), err
}

// StatusTool shows the current password protection status
type StatusTool struct{}

func (t *StatusTool) Name() string { return "password_gate_status" }

func (t *StatusTool) Description() string {
	return "Show the current site-wide password protection status"
}

func (t *StatusTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
	}
}

func (t *StatusTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategorySecurity,
		RequiresDocker: true,
		Dangerous:      false,
	}
}

func (t *StatusTool) Execute(args map[string]any) (*tools.Result, error) {
	container := findAPIContainer()
	if container == "" {
		return &tools.Result{
			Success: false,
			Error:   "API container not found. Start the development environment first.",
		}, nil
	}

	script := `
from modules.database import SessionLocal
from modules.models import SitePasswordProtection, PasswordUnlockSession
from datetime import datetime, timezone
import json

db = SessionLocal()
config = db.query(SitePasswordProtection).first()

result = {"configured": False}
if config:
    result = {
        "configured": True,
        "enabled": config.enabled,
        "mode": config.protection_mode,
        "has_password": bool(config.password_hash),
        "bypass_authenticated": config.bypass_authenticated,
        "bypass_superuser": config.bypass_superuser,
        "unlock_duration_hours": config.unlock_duration_hours,
        "message": config.message,
    }
    if config.expected_launch_date:
        result["expected_launch_date"] = config.expected_launch_date.isoformat()

# Count active sessions
active_sessions = db.query(PasswordUnlockSession).filter(
    PasswordUnlockSession.is_active == True,
    PasswordUnlockSession.expires_at > datetime.now(timezone.utc)
).count()
result["active_sessions"] = active_sessions

db.close()
print(json.dumps(result))
`
	output, err := execPythonInContainer(container, script)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to get status: %v - %s", err, output),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Data: map[string]any{
			"status": strings.TrimSpace(output),
		},
	}, nil
}

// EnableTool enables site-wide password protection
type EnableTool struct{}

func (t *EnableTool) Name() string { return "password_gate_enable" }

func (t *EnableTool) Description() string {
	return "Enable site-wide password protection (coming soon mode)"
}

func (t *EnableTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"password": map[string]any{
				"type":        "string",
				"description": "The password to set for site access",
			},
			"message": map[string]any{
				"type":        "string",
				"description": "Optional message to display on the password page",
			},
			"bypass_authenticated": map[string]any{
				"type":        "boolean",
				"description": "Allow logged-in users to bypass the password gate (default: true)",
				"default":     true,
			},
		},
		"required": []string{"password"},
	}
}

func (t *EnableTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategorySecurity,
		RequiresDocker: true,
		Dangerous:      false,
	}
}

func (t *EnableTool) Execute(args map[string]any) (*tools.Result, error) {
	container := findAPIContainer()
	if container == "" {
		return &tools.Result{
			Success: false,
			Error:   "API container not found. Start the development environment first.",
		}, nil
	}

	password, _ := args["password"].(string)
	if password == "" {
		return &tools.Result{
			Success: false,
			Error:   "Password is required",
		}, nil
	}

	message, _ := args["message"].(string)
	if message == "" {
		message = "This site is currently protected."
	}

	bypassAuth := true
	if v, ok := args["bypass_authenticated"].(bool); ok {
		bypassAuth = v
	}

	// Escape for Python string
	password = strings.ReplaceAll(password, "'", "\\'")
	message = strings.ReplaceAll(message, "'", "\\'")

	script := fmt.Sprintf(`
from modules.database import SessionLocal
from modules.services.password_gate_service import PasswordGateService

db = SessionLocal()
service = PasswordGateService(db)
result = service.configure_site_protection(
    enabled=True,
    password='%s',
    protection_mode='full_access',
    bypass_authenticated=%v,
    bypass_superuser=True,
    message='%s',
)
print('Password protection enabled successfully')
db.close()
`, password, bypassAuth, message)

	output, err := execPythonInContainer(container, script)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to enable: %v - %s", err, output),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Data: map[string]any{
			"message":              "Password protection enabled",
			"bypass_authenticated": bypassAuth,
		},
	}, nil
}

// DisableTool disables site-wide password protection
type DisableTool struct{}

func (t *DisableTool) Name() string { return "password_gate_disable" }

func (t *DisableTool) Description() string {
	return "Disable site-wide password protection"
}

func (t *DisableTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"confirm": map[string]any{
				"type":        "boolean",
				"description": "Must be true to confirm disabling",
			},
		},
		"required": []string{"confirm"},
	}
}

func (t *DisableTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategorySecurity,
		RequiresDocker: true,
		Dangerous:      false,
	}
}

func (t *DisableTool) Execute(args map[string]any) (*tools.Result, error) {
	confirm, _ := args["confirm"].(bool)
	if !confirm {
		return &tools.Result{
			Success: false,
			Error:   "Confirmation required. Set confirm=true to proceed.",
		}, nil
	}

	container := findAPIContainer()
	if container == "" {
		return &tools.Result{
			Success: false,
			Error:   "API container not found. Start the development environment first.",
		}, nil
	}

	script := `
from modules.database import SessionLocal
from modules.services.password_gate_service import PasswordGateService

db = SessionLocal()
service = PasswordGateService(db)
result = service.configure_site_protection(enabled=False)
print('Password protection disabled')
db.close()
`
	output, err := execPythonInContainer(container, script)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to disable: %v - %s", err, output),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Data: map[string]any{
			"message": "Password protection disabled",
		},
	}, nil
}

// SetPasswordTool updates the protection password
type SetPasswordTool struct{}

func (t *SetPasswordTool) Name() string { return "password_gate_set_password" }

func (t *SetPasswordTool) Description() string {
	return "Update the site-wide password protection password"
}

func (t *SetPasswordTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"password": map[string]any{
				"type":        "string",
				"description": "The new password",
			},
		},
		"required": []string{"password"},
	}
}

func (t *SetPasswordTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategorySecurity,
		RequiresDocker: true,
		Dangerous:      false,
	}
}

func (t *SetPasswordTool) Execute(args map[string]any) (*tools.Result, error) {
	container := findAPIContainer()
	if container == "" {
		return &tools.Result{
			Success: false,
			Error:   "API container not found. Start the development environment first.",
		}, nil
	}

	password, _ := args["password"].(string)
	if password == "" {
		return &tools.Result{
			Success: false,
			Error:   "Password is required",
		}, nil
	}

	// Escape for Python string
	password = strings.ReplaceAll(password, "'", "\\'")

	script := fmt.Sprintf(`
from modules.database import SessionLocal
from modules.services.password_gate_service import PasswordGateService

db = SessionLocal()
service = PasswordGateService(db)
config = service.get_site_protection()
if not config:
    service.configure_site_protection(enabled=False, password='%s')
else:
    service.configure_site_protection(
        enabled=config.enabled,
        password='%s',
        protection_mode=config.protection_mode,
        bypass_authenticated=config.bypass_authenticated,
        bypass_superuser=config.bypass_superuser,
        message=config.message,
    )
print('Password updated successfully')
db.close()
`, password, password)

	output, err := execPythonInContainer(container, script)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to update password: %v - %s", err, output),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Data: map[string]any{
			"message": "Password updated",
		},
	}, nil
}

// ClearSessionsTool clears all unlock sessions
type ClearSessionsTool struct{}

func (t *ClearSessionsTool) Name() string { return "password_gate_clear_sessions" }

func (t *ClearSessionsTool) Description() string {
	return "Clear all password unlock sessions, forcing users to re-enter the password"
}

func (t *ClearSessionsTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"confirm": map[string]any{
				"type":        "boolean",
				"description": "Must be true to confirm clearing sessions",
			},
		},
		"required": []string{"confirm"},
	}
}

func (t *ClearSessionsTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategorySecurity,
		RequiresDocker: true,
		Dangerous:      true,
	}
}

func (t *ClearSessionsTool) Execute(args map[string]any) (*tools.Result, error) {
	confirm, _ := args["confirm"].(bool)
	if !confirm {
		return &tools.Result{
			Success: false,
			Error:   "Confirmation required. Set confirm=true to proceed.",
		}, nil
	}

	container := findAPIContainer()
	if container == "" {
		return &tools.Result{
			Success: false,
			Error:   "API container not found. Start the development environment first.",
		}, nil
	}

	script := `
from modules.database import SessionLocal
from modules.models import PasswordUnlockSession

db = SessionLocal()
count = db.query(PasswordUnlockSession).delete()
db.commit()
print(f'Cleared {count} unlock sessions')
db.close()
`
	output, err := execPythonInContainer(container, script)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to clear sessions: %v - %s", err, output),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Data: map[string]any{
			"message": strings.TrimSpace(output),
		},
	}, nil
}
