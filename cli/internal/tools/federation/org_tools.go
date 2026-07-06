// Package federation provides organization identity and multi-environment federation tools.
package federation

import (
	"encoding/json"
	"fmt"
	"os/exec"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/compose"
	"github.com/laborforge/cli/internal/tools"
)

// OrgStatusTool shows the current organization identity status
type OrgStatusTool struct{}

func (t *OrgStatusTool) Name() string { return "org_status" }

func (t *OrgStatusTool) Description() string {
	return "Show current organization identity status. Returns whether this instance is part of an organization, and if so, its role (root/enrolled) and environment details."
}

func (t *OrgStatusTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
	}
}

func (t *OrgStatusTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryFederation,
		RequiresDocker: true,
		RequiresAPI:    true,
	}
}

func (t *OrgStatusTool) Execute(args map[string]any) (*tools.Result, error) {
	script := `
from modules.database import SessionLocal
from modules.services.organization_identity_service import OrganizationIdentityService
import json

db = SessionLocal()
try:
    svc = OrganizationIdentityService(db)
    org = svc.get_organization()
    if org:
        result = {
            "is_member": True,
            "is_root": org.is_root_instance,
            "org_id": org.org_id,
            "display_name": org.display_name,
            "domain": org.domain,
            "domain_verified": org.domain_verified,
            "environment_role": org.our_env_role,
            "environment_name": org.our_env_name,
            "instance_id": org.our_instance_id,
        }
    else:
        result = {"is_member": False}
    print(json.dumps(result))
finally:
    db.close()
`
	cmd := executil.Command("docker", "exec", compose.DefaultContainerName("api"), "python", "-c", script)
	output, err := cmd.Output()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to get org status: %v", err),
		}, nil
	}

	var result map[string]any
	if err := json.Unmarshal(output, &result); err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to parse response: %v", err),
		}, nil
	}

	isMember, _ := result["is_member"].(bool)
	if !isMember {
		return &tools.Result{
			Success: true,
			Message: "This instance is not part of any organization.\nUse 'org_init' to create a new organization (root instance) or 'org_enroll' to join an existing one.",
			Data:    result,
		}, nil
	}

	isRoot, _ := result["is_root"].(bool)
	var sb strings.Builder
	sb.WriteString("Organization Identity Status\n")
	sb.WriteString("============================\n\n")
	sb.WriteString(fmt.Sprintf("Organization ID: %s\n", result["org_id"]))
	sb.WriteString(fmt.Sprintf("Display Name:    %s\n", result["display_name"]))
	if result["domain"] != nil {
		verified := "No"
		if v, _ := result["domain_verified"].(bool); v {
			verified = "Yes"
		}
		sb.WriteString(fmt.Sprintf("Domain:          %s (verified: %s)\n", result["domain"], verified))
	}
	sb.WriteString(fmt.Sprintf("\nThis Instance:\n"))
	if isRoot {
		sb.WriteString("  Role: ROOT (can create enrollment tokens)\n")
	} else {
		sb.WriteString("  Role: ENROLLED\n")
	}
	sb.WriteString(fmt.Sprintf("  Environment: %s (%s)\n", result["environment_name"], result["environment_role"]))
	sb.WriteString(fmt.Sprintf("  Instance ID: %s\n", result["instance_id"]))

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data:    result,
	}, nil
}

// OrgInitTool initializes a new organization on this instance (makes it root)
type OrgInitTool struct{}

func (t *OrgInitTool) Name() string { return "org_init" }

func (t *OrgInitTool) Description() string {
	return "Initialize a new organization on this instance, making it the root instance. The root instance can create enrollment tokens for other environments (dev, staging, prod)."
}

func (t *OrgInitTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"org_id": map[string]any{
				"type":        "string",
				"description": "Unique organization identifier (3-64 chars, alphanumeric and hyphens only)",
			},
			"display_name": map[string]any{
				"type":        "string",
				"description": "Human-readable organization name",
			},
			"domain": map[string]any{
				"type":        "string",
				"description": "Organization domain (e.g., laborforge.io)",
			},
			"environment_role": map[string]any{
				"type":        "string",
				"description": "Role of this environment",
				"enum":        []string{"development", "staging", "production"},
				"default":     "production",
			},
			"environment_name": map[string]any{
				"type":        "string",
				"description": "Human-readable name for this environment",
			},
		},
		"required": []string{"org_id"},
	}
}

func (t *OrgInitTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryFederation,
		RequiresDocker: true,
		RequiresAPI:    true,
		Dangerous:      true,
	}
}

func (t *OrgInitTool) Execute(args map[string]any) (*tools.Result, error) {
	orgID, _ := args["org_id"].(string)
	if orgID == "" {
		return &tools.Result{
			Success: false,
			Error:   "org_id is required",
		}, nil
	}

	displayName, _ := args["display_name"].(string)
	domain, _ := args["domain"].(string)
	envRole, _ := args["environment_role"].(string)
	if envRole == "" {
		envRole = "production"
	}
	envName, _ := args["environment_name"].(string)
	if envName == "" {
		envName = strings.Title(envRole)
	}

	script := fmt.Sprintf(`
from modules.database import SessionLocal
from modules.services.organization_identity_service import OrganizationIdentityService
import json

db = SessionLocal()
try:
    svc = OrganizationIdentityService(db)
    success, org, error = svc.initialize_organization(
        org_id=%q,
        display_name=%q if %q else None,
        domain=%q if %q else None,
        environment_role=%q,
        environment_name=%q,
    )
    if success:
        result = {
            "success": True,
            "org_id": org.org_id,
            "instance_id": org.our_instance_id,
        }
    else:
        result = {"success": False, "error": error}
    print(json.dumps(result))
finally:
    db.close()
`, orgID, displayName, displayName, domain, domain, envRole, envName)

	cmd := executil.Command("docker", "exec", compose.DefaultContainerName("api"), "python", "-c", script)
	output, err := cmd.Output()
	if err != nil {
		// Try to get stderr for more info
		if exitErr, ok := err.(*exec.ExitError); ok {
			return &tools.Result{
				Success: false,
				Error:   fmt.Sprintf("Failed to initialize organization: %s", string(exitErr.Stderr)),
			}, nil
		}
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to initialize organization: %v", err),
		}, nil
	}

	var result map[string]any
	if err := json.Unmarshal(output, &result); err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to parse response: %v", err),
		}, nil
	}

	if success, _ := result["success"].(bool); !success {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Initialization failed: %v", result["error"]),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Organization '%s' initialized successfully!\n\nThis instance is now the ROOT of the organization.\nInstance ID: %s\n\nNext steps:\n1. Use 'org_create_token' to create enrollment tokens for other environments\n2. On other instances, use 'org_enroll' with the token to join this organization", orgID, result["instance_id"]),
		Data:    result,
	}, nil
}

// OrgCreateTokenTool creates an enrollment token for new environments
type OrgCreateTokenTool struct{}

func (t *OrgCreateTokenTool) Name() string { return "org_create_token" }

func (t *OrgCreateTokenTool) Description() string {
	return "Create an enrollment token that can be used to add another environment (dev, staging, etc.) to this organization. Only works on the root instance."
}

func (t *OrgCreateTokenTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"intended_role": map[string]any{
				"type":        "string",
				"description": "The environment role this token is intended for",
				"enum":        []string{"development", "staging", "production"},
			},
			"intended_name": map[string]any{
				"type":        "string",
				"description": "Optional name for the environment (e.g., 'Dev Server 1')",
			},
			"expires_in_hours": map[string]any{
				"type":        "integer",
				"description": "Hours until token expires (default: 24, max: 720)",
				"default":     24,
			},
			"max_uses": map[string]any{
				"type":        "integer",
				"description": "Maximum times this token can be used (default: 1)",
				"default":     1,
			},
		},
		"required": []string{"intended_role"},
	}
}

func (t *OrgCreateTokenTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryFederation,
		RequiresDocker: true,
		RequiresAPI:    true,
	}
}

func (t *OrgCreateTokenTool) Execute(args map[string]any) (*tools.Result, error) {
	intendedRole, _ := args["intended_role"].(string)
	if intendedRole == "" {
		return &tools.Result{
			Success: false,
			Error:   "intended_role is required",
		}, nil
	}

	intendedName, _ := args["intended_name"].(string)
	expiresInHours := 24
	if v, ok := args["expires_in_hours"].(float64); ok {
		expiresInHours = int(v)
	}
	maxUses := 1
	if v, ok := args["max_uses"].(float64); ok {
		maxUses = int(v)
	}

	script := fmt.Sprintf(`
from modules.database import SessionLocal
from modules.services.organization_identity_service import OrganizationIdentityService
import json

db = SessionLocal()
try:
    svc = OrganizationIdentityService(db)
    success, token, error = svc.create_enrollment_token(
        intended_role=%q,
        intended_name=%q if %q else None,
        expires_in_hours=%d,
        max_uses=%d,
    )
    if success:
        result = {"success": True, "token": token}
    else:
        result = {"success": False, "error": error}
    print(json.dumps(result))
finally:
    db.close()
`, intendedRole, intendedName, intendedName, expiresInHours, maxUses)

	cmd := executil.Command("docker", "exec", compose.DefaultContainerName("api"), "python", "-c", script)
	output, err := cmd.Output()
	if err != nil {
		if exitErr, ok := err.(*exec.ExitError); ok {
			return &tools.Result{
				Success: false,
				Error:   fmt.Sprintf("Failed to create token: %s", string(exitErr.Stderr)),
			}, nil
		}
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to create token: %v", err),
		}, nil
	}

	var result map[string]any
	if err := json.Unmarshal(output, &result); err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to parse response: %v", err),
		}, nil
	}

	if success, _ := result["success"].(bool); !success {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Token creation failed: %v", result["error"]),
		}, nil
	}

	token := result["token"].(string)
	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Enrollment token created successfully!\n\nToken (save this - it won't be shown again):\n%s\n\nIntended for: %s environment\nExpires in: %d hours\nMax uses: %d\n\nTo enroll another instance, run 'org_enroll' on that instance with this token.", token, intendedRole, expiresInHours, maxUses),
		Data:    result,
	}, nil
}

// OrgListTokensTool lists active enrollment tokens
type OrgListTokensTool struct{}

func (t *OrgListTokensTool) Name() string { return "org_list_tokens" }

func (t *OrgListTokensTool) Description() string {
	return "List active enrollment tokens. Only works on the root instance."
}

func (t *OrgListTokensTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"include_expired": map[string]any{
				"type":        "boolean",
				"description": "Include expired tokens in the list",
				"default":     false,
			},
		},
	}
}

func (t *OrgListTokensTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryFederation,
		RequiresDocker: true,
		RequiresAPI:    true,
	}
}

func (t *OrgListTokensTool) Execute(args map[string]any) (*tools.Result, error) {
	includeExpired := false
	if v, ok := args["include_expired"].(bool); ok {
		includeExpired = v
	}

	script := fmt.Sprintf(`
from modules.database import SessionLocal
from modules.services.organization_identity_service import OrganizationIdentityService
import json

db = SessionLocal()
try:
    svc = OrganizationIdentityService(db)
    tokens = svc.list_enrollment_tokens(include_expired=%s)
    result = []
    for t in tokens:
        result.append({
            "id": t.id,
            "prefix": t.token_prefix,
            "role": t.environment_role,
            "name": t.environment_name,
            "expires_at": t.expires_at.isoformat() if t.expires_at else None,
            "max_uses": t.max_uses,
            "uses": t.uses_count,
            "revoked": t.is_revoked,
        })
    print(json.dumps(result))
finally:
    db.close()
`, boolToPython(includeExpired))

	cmd := executil.Command("docker", "exec", compose.DefaultContainerName("api"), "python", "-c", script)
	output, err := cmd.Output()
	if err != nil {
		if exitErr, ok := err.(*exec.ExitError); ok {
			return &tools.Result{
				Success: false,
				Error:   fmt.Sprintf("Failed to list tokens: %s", string(exitErr.Stderr)),
			}, nil
		}
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to list tokens: %v", err),
		}, nil
	}

	var tokens []map[string]any
	if err := json.Unmarshal(output, &tokens); err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to parse response: %v", err),
		}, nil
	}

	if len(tokens) == 0 {
		return &tools.Result{
			Success: true,
			Message: "No enrollment tokens found.\n\nUse 'org_create_token' to create one.",
			Data:    tokens,
		}, nil
	}

	var sb strings.Builder
	sb.WriteString("Enrollment Tokens\n")
	sb.WriteString("=================\n\n")
	for _, t := range tokens {
		sb.WriteString(fmt.Sprintf("ID: %v | Prefix: %s\n", t["id"], t["prefix"]))
		sb.WriteString(fmt.Sprintf("  Role: %s | Name: %v\n", t["role"], t["name"]))
		sb.WriteString(fmt.Sprintf("  Uses: %v/%v | Expires: %v\n", t["uses"], t["max_uses"], t["expires_at"]))
		if revoked, _ := t["revoked"].(bool); revoked {
			sb.WriteString("  Status: REVOKED\n")
		}
		sb.WriteString("\n")
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data:    tokens,
	}, nil
}

// OrgRevokeTokenTool revokes an enrollment token
type OrgRevokeTokenTool struct{}

func (t *OrgRevokeTokenTool) Name() string { return "org_revoke_token" }

func (t *OrgRevokeTokenTool) Description() string {
	return "Revoke an enrollment token so it can no longer be used. Only works on the root instance."
}

func (t *OrgRevokeTokenTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"token_id": map[string]any{
				"type":        "integer",
				"description": "ID of the token to revoke (from org_list_tokens)",
			},
		},
		"required": []string{"token_id"},
	}
}

func (t *OrgRevokeTokenTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryFederation,
		RequiresDocker: true,
		RequiresAPI:    true,
	}
}

func (t *OrgRevokeTokenTool) Execute(args map[string]any) (*tools.Result, error) {
	tokenID, ok := args["token_id"].(float64)
	if !ok {
		return &tools.Result{
			Success: false,
			Error:   "token_id is required",
		}, nil
	}

	script := fmt.Sprintf(`
from modules.database import SessionLocal
from modules.services.organization_identity_service import OrganizationIdentityService
import json

db = SessionLocal()
try:
    svc = OrganizationIdentityService(db)
    success = svc.revoke_enrollment_token(%d)
    print(json.dumps({"success": success}))
finally:
    db.close()
`, int(tokenID))

	cmd := executil.Command("docker", "exec", compose.DefaultContainerName("api"), "python", "-c", script)
	output, err := cmd.Output()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to revoke token: %v", err),
		}, nil
	}

	var result map[string]any
	if err := json.Unmarshal(output, &result); err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to parse response: %v", err),
		}, nil
	}

	if success, _ := result["success"].(bool); !success {
		return &tools.Result{
			Success: false,
			Error:   "Token not found or already revoked",
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Token %d revoked successfully.", int(tokenID)),
		Data:    result,
	}, nil
}

// OrgListEnvsTool lists enrolled environments
type OrgListEnvsTool struct{}

func (t *OrgListEnvsTool) Name() string { return "org_list_envs" }

func (t *OrgListEnvsTool) Description() string {
	return "List all environments enrolled in this organization. Works on root instance to see all, or on enrolled instance to see known peers."
}

func (t *OrgListEnvsTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
	}
}

func (t *OrgListEnvsTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryFederation,
		RequiresDocker: true,
		RequiresAPI:    true,
	}
}

func (t *OrgListEnvsTool) Execute(args map[string]any) (*tools.Result, error) {
	script := `
from modules.database import SessionLocal
from modules.services.organization_identity_service import OrganizationIdentityService
import json

db = SessionLocal()
try:
    svc = OrganizationIdentityService(db)
    envs = svc.list_enrolled_environments()
    print(json.dumps(envs))
finally:
    db.close()
`
	cmd := executil.Command("docker", "exec", compose.DefaultContainerName("api"), "python", "-c", script)
	output, err := cmd.Output()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to list environments: %v", err),
		}, nil
	}

	var envs []map[string]any
	if err := json.Unmarshal(output, &envs); err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to parse response: %v", err),
		}, nil
	}

	if len(envs) == 0 {
		return &tools.Result{
			Success: true,
			Message: "No enrolled environments found.\n\nThis instance may not be part of an organization.",
			Data:    envs,
		}, nil
	}

	var sb strings.Builder
	sb.WriteString("Enrolled Environments\n")
	sb.WriteString("=====================\n\n")
	for _, e := range envs {
		current := ""
		if isCurrent, _ := e["is_current"].(bool); isCurrent {
			current = " (current)"
		}
		sb.WriteString(fmt.Sprintf("%s - %s%s\n", e["role"], e["name"], current))
		sb.WriteString(fmt.Sprintf("  Instance ID: %s\n", e["instance_id"]))
		if e["enrolled_at"] != nil {
			sb.WriteString(fmt.Sprintf("  Enrolled: %s\n", e["enrolled_at"]))
		}
		sb.WriteString("\n")
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data:    envs,
	}, nil
}

// OrgEnrollTool enrolls this instance into an organization using a token
type OrgEnrollTool struct{}

func (t *OrgEnrollTool) Name() string { return "org_enroll" }

func (t *OrgEnrollTool) Description() string {
	return "Enroll this instance into an existing organization using an enrollment token from the root instance. This connects your dev/staging environment to production."
}

func (t *OrgEnrollTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"prod_url": map[string]any{
				"type":        "string",
				"description": "Base URL of the production/root instance (e.g., https://laborforge.io)",
			},
			"token": map[string]any{
				"type":        "string",
				"description": "Enrollment token from the root instance (starts with lf_enroll_)",
			},
			"environment_name": map[string]any{
				"type":        "string",
				"description": "Optional custom name for this environment",
			},
		},
		"required": []string{"prod_url", "token"},
	}
}

func (t *OrgEnrollTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryFederation,
		RequiresDocker: true,
		RequiresAPI:    true,
		Dangerous:      true,
	}
}

func (t *OrgEnrollTool) Execute(args map[string]any) (*tools.Result, error) {
	prodURL, _ := args["prod_url"].(string)
	token, _ := args["token"].(string)
	envName, _ := args["environment_name"].(string)

	if prodURL == "" || token == "" {
		return &tools.Result{
			Success: false,
			Error:   "prod_url and token are required",
		}, nil
	}

	envNameArg := "None"
	if envName != "" {
		envNameArg = fmt.Sprintf("%q", envName)
	}

	script := fmt.Sprintf(`
from modules.database import SessionLocal
from modules.services.organization_identity_service import OrganizationIdentityService
import json

db = SessionLocal()
try:
    svc = OrganizationIdentityService(db)

    # Check if already a member
    org = svc.get_organization()
    if org and org.our_membership_signature:
        print(json.dumps({
            "success": False,
            "error": "This instance is already part of organization: " + org.org_id
        }))
    else:
        # Call the enrollment service which contacts the production instance
        result = svc.enroll_with_token(
            prod_base_url=%q,
            token_string=%q,
            environment_name=%s,
        )
        if result.success:
            print(json.dumps({
                "success": True,
                "org_id": result.membership.org_id,
                "role": result.membership.environment_role,
                "name": result.membership.environment_name,
                "enrolled_by": result.membership.enrolled_by_instance_id,
            }))
        else:
            print(json.dumps({
                "success": False,
                "error": result.error
            }))
finally:
    db.close()
`, prodURL, token, envNameArg)

	cmd := executil.Command("docker", "exec", compose.DefaultContainerName("api"), "python", "-c", script)
	output, err := cmd.CombinedOutput()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to enroll: %v\nOutput: %s", err, string(output)),
		}, nil
	}

	var result map[string]any
	if err := json.Unmarshal(output, &result); err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to parse response: %v\nRaw output: %s", err, string(output)),
		}, nil
	}

	if success, _ := result["success"].(bool); !success {
		errMsg, _ := result["error"].(string)
		return &tools.Result{
			Success: false,
			Error:   errMsg,
		}, nil
	}

	var sb strings.Builder
	sb.WriteString("Successfully enrolled in organization!\n\n")
	sb.WriteString(fmt.Sprintf("Organization: %s\n", result["org_id"]))
	sb.WriteString(fmt.Sprintf("Environment Role: %s\n", result["role"]))
	sb.WriteString(fmt.Sprintf("Environment Name: %s\n", result["name"]))
	sb.WriteString(fmt.Sprintf("Enrolled By: %s\n", result["enrolled_by"]))
	sb.WriteString("\nThis instance is now linked to the organization.")

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data:    result,
	}, nil
}

// Helper function
func boolToPython(b bool) string {
	if b {
		return "True"
	}
	return "False"
}
