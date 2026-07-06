package installtools

import (
	"fmt"
	"sort"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/config"
	"github.com/laborforge/cli/internal/tools"
)

// ProfileListTool lists all deployment profiles
type ProfileListTool struct{}

func (t *ProfileListTool) Name() string {
	return "profile_list"
}

func (t *ProfileListTool) Description() string {
	return "List all saved deployment profiles. Profiles store configurations for different deployment targets (local Docker, GCP, AWS, etc.)."
}

func (t *ProfileListTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
		"required":   []string{},
	}
}

func (t *ProfileListTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryConfig,
		RequiresDocker: false,
	}
}

func (t *ProfileListTool) Execute(args map[string]any) (*tools.Result, error) {
	mgr, err := config.NewStateManager()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to initialize state manager: %v", err),
		}, nil
	}

	profiles, err := mgr.ListProfiles()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to load profiles: %v", err),
		}, nil
	}

	activeProfile, _ := mgr.GetActiveProfile()
	activeID := ""
	if activeProfile != nil {
		activeID = activeProfile.ID
	}

	if len(profiles) == 0 {
		return &tools.Result{
			Success: true,
			Message: "No deployment profiles found.\n\nCreate one with: laborforge tools run profile_create name=my-profile target=docker",
			Data: map[string]any{
				"profiles": []map[string]any{},
				"count":    0,
			},
		}, nil
	}

	// Sort by last used
	sort.Slice(profiles, func(i, j int) bool {
		return profiles[i].LastUsed.After(profiles[j].LastUsed)
	})

	var sb strings.Builder
	sb.WriteString("Deployment Profiles\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")

	profileData := make([]map[string]any, 0, len(profiles))
	for _, p := range profiles {
		active := ""
		if p.ID == activeID {
			active = " [ACTIVE]"
		}

		sb.WriteString(fmt.Sprintf("%s%s\n", p.Name, active))
		sb.WriteString(fmt.Sprintf("  ID:     %s\n", p.ID))
		sb.WriteString(fmt.Sprintf("  Target: %s\n", p.Target))
		sb.WriteString(fmt.Sprintf("  Bundle: %s\n", p.Bundle))

		if p.GCPProject != "" {
			sb.WriteString(fmt.Sprintf("  GCP:    %s / %s / %s\n", p.GCPProject, p.GCPZone, p.GCPInstance))
		}
		if p.AWSRegion != "" {
			sb.WriteString(fmt.Sprintf("  AWS:    %s (profile: %s)\n", p.AWSRegion, p.AWSProfile))
		}
		if p.K8sContext != "" {
			sb.WriteString(fmt.Sprintf("  K8s:    %s / %s\n", p.K8sContext, p.K8sNS))
		}

		sb.WriteString(fmt.Sprintf("  Used:   %s\n", p.LastUsed.Format("2006-01-02 15:04")))
		sb.WriteString("\n")

		profileData = append(profileData, map[string]any{
			"id":           p.ID,
			"name":         p.Name,
			"target":       p.Target,
			"bundle":       p.Bundle,
			"gcp_project":  p.GCPProject,
			"gcp_zone":     p.GCPZone,
			"gcp_instance": p.GCPInstance,
			"aws_region":   p.AWSRegion,
			"aws_profile":  p.AWSProfile,
			"k8s_context":  p.K8sContext,
			"k8s_ns":       p.K8sNS,
			"created_at":   p.CreatedAt,
			"last_used":    p.LastUsed,
			"is_active":    p.ID == activeID,
		})
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data: map[string]any{
			"profiles":  profileData,
			"count":     len(profiles),
			"active_id": activeID,
		},
	}, nil
}

// ProfileCreateTool creates a new deployment profile
type ProfileCreateTool struct{}

func (t *ProfileCreateTool) Name() string {
	return "profile_create"
}

func (t *ProfileCreateTool) Description() string {
	return "Create a new deployment profile for a specific target environment."
}

func (t *ProfileCreateTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"name": map[string]any{
				"type":        "string",
				"description": "Profile name (e.g., 'local-dev', 'gcp-prod')",
			},
			"target": map[string]any{
				"type":        "string",
				"description": "Deployment target: docker, kubernetes, gcp, aws, azure",
				"enum":        []string{"docker", "kubernetes", "gcp", "aws", "azure"},
			},
			"bundle": map[string]any{
				"type":        "string",
				"description": "Installation bundle: minimal, standard, full",
				"default":     "standard",
			},
			"gcp_project": map[string]any{
				"type":        "string",
				"description": "GCP project ID (for gcp target)",
			},
			"gcp_zone": map[string]any{
				"type":        "string",
				"description": "GCP zone (for gcp target)",
			},
			"gcp_instance": map[string]any{
				"type":        "string",
				"description": "GCP VM instance name (for gcp target)",
			},
			"aws_region": map[string]any{
				"type":        "string",
				"description": "AWS region (for aws target)",
			},
			"aws_profile": map[string]any{
				"type":        "string",
				"description": "AWS CLI profile (for aws target)",
			},
			"k8s_context": map[string]any{
				"type":        "string",
				"description": "Kubernetes context (for kubernetes target)",
			},
			"k8s_namespace": map[string]any{
				"type":        "string",
				"description": "Kubernetes namespace (for kubernetes target)",
			},
			"set_active": map[string]any{
				"type":        "boolean",
				"description": "Set this profile as active",
				"default":     true,
			},
		},
		"required": []string{"name", "target"},
	}
}

func (t *ProfileCreateTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryConfig,
		RequiresDocker: false,
	}
}

func (t *ProfileCreateTool) Execute(args map[string]any) (*tools.Result, error) {
	name, _ := args["name"].(string)
	target, _ := args["target"].(string)

	if name == "" || target == "" {
		return &tools.Result{
			Success: false,
			Error:   "name and target are required",
		}, nil
	}

	bundle := "standard"
	if v, ok := args["bundle"].(string); ok && v != "" {
		bundle = v
	}

	setActive := true
	if v, ok := args["set_active"].(bool); ok {
		setActive = v
	}

	// Generate ID from name
	id := strings.ToLower(strings.ReplaceAll(name, " ", "-"))

	profile := &config.DeploymentProfile{
		ID:          id,
		Name:        name,
		Target:      target,
		Bundle:      bundle,
		GCPProject:  getString(args, "gcp_project"),
		GCPZone:     getString(args, "gcp_zone"),
		GCPInstance: getString(args, "gcp_instance"),
		AWSRegion:   getString(args, "aws_region"),
		AWSProfile:  getString(args, "aws_profile"),
		K8sContext:  getString(args, "k8s_context"),
		K8sNS:       getString(args, "k8s_namespace"),
		CreatedAt:   time.Now(),
		LastUsed:    time.Now(),
	}

	mgr, err := config.NewStateManager()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to initialize state manager: %v", err),
		}, nil
	}

	if err := mgr.UpsertProfile(profile, setActive); err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to save profile: %v", err),
		}, nil
	}

	activeMsg := ""
	if setActive {
		activeMsg = " (set as active)"
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Created profile '%s'%s\n\nTarget: %s\nBundle: %s", name, activeMsg, target, bundle),
		Data: map[string]any{
			"id":        id,
			"name":      name,
			"target":    target,
			"bundle":    bundle,
			"is_active": setActive,
		},
	}, nil
}

// ProfileSwitchTool switches the active deployment profile
type ProfileSwitchTool struct{}

func (t *ProfileSwitchTool) Name() string {
	return "profile_switch"
}

func (t *ProfileSwitchTool) Description() string {
	return "Switch to a different deployment profile."
}

func (t *ProfileSwitchTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"profile_id": map[string]any{
				"type":        "string",
				"description": "Profile ID to switch to",
			},
		},
		"required": []string{"profile_id"},
	}
}

func (t *ProfileSwitchTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryConfig,
		RequiresDocker: false,
	}
}

func (t *ProfileSwitchTool) Execute(args map[string]any) (*tools.Result, error) {
	profileID, _ := args["profile_id"].(string)
	if profileID == "" {
		return &tools.Result{
			Success: false,
			Error:   "profile_id is required",
		}, nil
	}

	mgr, err := config.NewStateManager()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to initialize state manager: %v", err),
		}, nil
	}

	profiles, err := mgr.LoadProfiles()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to load profiles: %v", err),
		}, nil
	}

	profile, exists := profiles.Profiles[profileID]
	if !exists {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Profile '%s' not found", profileID),
		}, nil
	}

	if err := mgr.SetActiveProfile(profileID); err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to switch profile: %v", err),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Switched to profile '%s' (target: %s)", profile.Name, profile.Target),
		Data: map[string]any{
			"profile_id": profileID,
			"name":       profile.Name,
			"target":     profile.Target,
		},
	}, nil
}

// ProfileDeleteTool deletes a deployment profile
type ProfileDeleteTool struct{}

func (t *ProfileDeleteTool) Name() string {
	return "profile_delete"
}

func (t *ProfileDeleteTool) Description() string {
	return "Delete a deployment profile."
}

func (t *ProfileDeleteTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"profile_id": map[string]any{
				"type":        "string",
				"description": "Profile ID to delete",
			},
		},
		"required": []string{"profile_id"},
	}
}

func (t *ProfileDeleteTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryConfig,
		RequiresDocker: false,
		Dangerous:      true,
	}
}

func (t *ProfileDeleteTool) Execute(args map[string]any) (*tools.Result, error) {
	profileID, _ := args["profile_id"].(string)
	if profileID == "" {
		return &tools.Result{
			Success: false,
			Error:   "profile_id is required",
		}, nil
	}

	mgr, err := config.NewStateManager()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to initialize state manager: %v", err),
		}, nil
	}

	if err := mgr.DeleteProfile(profileID); err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to delete profile: %v", err),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Deleted profile '%s'", profileID),
		Data: map[string]any{
			"profile_id": profileID,
		},
	}, nil
}

// ProfileShowTool shows details of the active or specified profile
type ProfileShowTool struct{}

func (t *ProfileShowTool) Name() string {
	return "profile_show"
}

func (t *ProfileShowTool) Description() string {
	return "Show details of the active or specified deployment profile."
}

func (t *ProfileShowTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"profile_id": map[string]any{
				"type":        "string",
				"description": "Profile ID to show (defaults to active profile)",
			},
		},
		"required": []string{},
	}
}

func (t *ProfileShowTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryConfig,
		RequiresDocker: false,
	}
}

func (t *ProfileShowTool) Execute(args map[string]any) (*tools.Result, error) {
	mgr, err := config.NewStateManager()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Failed to initialize state manager: %v", err),
		}, nil
	}

	profileID, _ := args["profile_id"].(string)

	var profile *config.DeploymentProfile

	if profileID == "" {
		// Get active profile
		profile, err = mgr.GetActiveProfile()
		if err != nil {
			return &tools.Result{
				Success: false,
				Error:   fmt.Sprintf("Failed to get active profile: %v", err),
			}, nil
		}
		if profile == nil {
			return &tools.Result{
				Success: true,
				Message: "No active profile set.\n\nCreate one with: laborforge tools run profile_create name=my-profile target=docker",
			}, nil
		}
	} else {
		profiles, err := mgr.LoadProfiles()
		if err != nil {
			return &tools.Result{
				Success: false,
				Error:   fmt.Sprintf("Failed to load profiles: %v", err),
			}, nil
		}
		profile = profiles.Profiles[profileID]
		if profile == nil {
			return &tools.Result{
				Success: false,
				Error:   fmt.Sprintf("Profile '%s' not found", profileID),
			}, nil
		}
	}

	var sb strings.Builder
	sb.WriteString(fmt.Sprintf("Profile: %s\n", profile.Name))
	sb.WriteString(strings.Repeat("=", 40) + "\n\n")
	sb.WriteString(fmt.Sprintf("ID:      %s\n", profile.ID))
	sb.WriteString(fmt.Sprintf("Target:  %s\n", profile.Target))
	sb.WriteString(fmt.Sprintf("Bundle:  %s\n", profile.Bundle))
	sb.WriteString(fmt.Sprintf("Created: %s\n", profile.CreatedAt.Format("2006-01-02 15:04")))
	sb.WriteString(fmt.Sprintf("Used:    %s\n", profile.LastUsed.Format("2006-01-02 15:04")))

	if profile.GCPProject != "" {
		sb.WriteString("\nGCP Configuration:\n")
		sb.WriteString(fmt.Sprintf("  Project:  %s\n", profile.GCPProject))
		sb.WriteString(fmt.Sprintf("  Zone:     %s\n", profile.GCPZone))
		sb.WriteString(fmt.Sprintf("  Instance: %s\n", profile.GCPInstance))
	}

	if profile.AWSRegion != "" {
		sb.WriteString("\nAWS Configuration:\n")
		sb.WriteString(fmt.Sprintf("  Region:  %s\n", profile.AWSRegion))
		sb.WriteString(fmt.Sprintf("  Profile: %s\n", profile.AWSProfile))
	}

	if profile.K8sContext != "" {
		sb.WriteString("\nKubernetes Configuration:\n")
		sb.WriteString(fmt.Sprintf("  Context:   %s\n", profile.K8sContext))
		sb.WriteString(fmt.Sprintf("  Namespace: %s\n", profile.K8sNS))
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data: map[string]any{
			"id":            profile.ID,
			"name":          profile.Name,
			"target":        profile.Target,
			"bundle":        profile.Bundle,
			"gcp_project":   profile.GCPProject,
			"gcp_zone":      profile.GCPZone,
			"gcp_instance":  profile.GCPInstance,
			"aws_region":    profile.AWSRegion,
			"aws_profile":   profile.AWSProfile,
			"k8s_context":   profile.K8sContext,
			"k8s_namespace": profile.K8sNS,
			"created_at":    profile.CreatedAt,
			"last_used":     profile.LastUsed,
		},
	}, nil
}

func getString(args map[string]any, key string) string {
	if v, ok := args[key].(string); ok {
		return v
	}
	return ""
}

func init() {
	tools.Register(&ProfileListTool{})
	tools.Register(&ProfileCreateTool{})
	tools.Register(&ProfileSwitchTool{})
	tools.Register(&ProfileDeleteTool{})
	tools.Register(&ProfileShowTool{})
}
