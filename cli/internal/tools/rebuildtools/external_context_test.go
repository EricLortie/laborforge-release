package rebuildtools

import "testing"

func TestIsExternalContext(t *testing.T) {
	// Contexts resolve relative to projectRoot/docker (the compose file's dir).
	// root is any absolute path — isExternalContext does path math only.
	root := t.TempDir()
	cases := map[string]bool{
		"":                false, // no build context
		".":               false, // root/docker
		"frontend":        false, // root/docker/frontend
		"./modules":       false, // root/docker/modules
		"..":              false, // root — the repo root (api/worker build context)
		"../frontend":     false, // root/frontend (in-repo)
		"../modules":      false, // root/modules (in-repo)
		"../../hovergame": true,  // root/../hovergame — sibling repo, external
		"../..":           true,  // parent of the repo root
	}
	for in, want := range cases {
		if got := isExternalContext(root, in); got != want {
			t.Errorf("isExternalContext(root, %q) = %v, want %v", in, got, want)
		}
	}
}

// TestFullRebuildExcludesExternalContextServices guards the fix for the
// liminal-mcp build failure: a full rebuild must NOT add a sibling-repo build
// (external context like ../hovergame) to ServicesToBuild — laborforge can't
// build a repo it doesn't own. They're built by their own tooling / the launch
// up-step when their tenant is seeded.
func TestFullRebuildExcludesExternalContextServices(t *testing.T) {
	services := map[string]*DynamicServiceDef{
		"api":         {Name: "api", IsBuildable: true},
		"liminal-mcp": {Name: "liminal-mcp", IsBuildable: true, ExternalContext: true},
		"postgres":    {Name: "postgres", IsDataStore: true},
	}
	// forceAll=true → full rebuild; a non-repo projectRoot is fine here
	// (GetCurrentCommit falls back to "HEAD" and forceAll skips the git diff).
	plan, err := CreateDeploymentPlanDynamic(t.TempDir(), services, "", true, nil, true)
	if err != nil {
		t.Fatalf("CreateDeploymentPlanDynamic: %v", err)
	}

	if !planHas(plan.ServicesToBuild, "api") {
		t.Errorf("api should be built on a full rebuild, ServicesToBuild=%v", plan.ServicesToBuild)
	}
	if planHas(plan.ServicesToBuild, "liminal-mcp") {
		t.Errorf("external-context liminal-mcp must NOT be built on a full rebuild, ServicesToBuild=%v", plan.ServicesToBuild)
	}
	if !planHas(plan.ServicesUnchanged, "liminal-mcp") {
		t.Errorf("external-context liminal-mcp should be left Unchanged, ServicesUnchanged=%v", plan.ServicesUnchanged)
	}
}

func planHas(xs []string, s string) bool {
	for _, x := range xs {
		if x == s {
			return true
		}
	}
	return false
}
