package appservice

import "testing"

// recommendedProfile mirrors the runtime's env→profile default
// (modules/concurrency_config.py::_default_profile_for_environment). These cases
// pin that mirror so the Console never drifts from what the platform actually
// runs when CONCURRENCY_PROFILE is unset — the whole point of showing a
// "recommended" profile instead of the misleading blank="cloud/10" default.
func TestRecommendedProfile(t *testing.T) {
	cases := []struct {
		name      string
		env       map[string]string
		wantEnv   string
		wantProf  string
	}{
		{"unset defaults to local (dev compose :-local)", map[string]string{}, "local", "conservative"},
		{"explicit local", map[string]string{"LABORFORGE_ENV": "local"}, "local", "conservative"},
		{"minimal is local-class", map[string]string{"LABORFORGE_ENV": "minimal"}, "minimal", "conservative"},
		{"admin_only is local-class", map[string]string{"LABORFORGE_ENV": "admin_only"}, "admin_only", "conservative"},
		{"workstation maps to local", map[string]string{"LABORFORGE_ENV": "workstation"}, "local", "conservative"},
		{"dev", map[string]string{"LABORFORGE_ENV": "dev"}, "dev", "balanced"},
		{"development maps to dev", map[string]string{"LABORFORGE_ENV": "development"}, "dev", "balanced"},
		{"test maps to dev", map[string]string{"LABORFORGE_ENV": "test"}, "dev", "balanced"},
		{"prod", map[string]string{"LABORFORGE_ENV": "prod"}, "prod", "cloud"},
		{"production maps to prod", map[string]string{"LABORFORGE_ENV": "production"}, "prod", "cloud"},
		{"whitespace/case tolerated", map[string]string{"LABORFORGE_ENV": "  LOCAL "}, "local", "conservative"},
		{"unknown fails closed to cloud", map[string]string{"LABORFORGE_ENV": "banana"}, "banana", "cloud"},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			gotEnv, gotProf := recommendedProfile(c.env)
			if gotEnv != c.wantEnv || gotProf != c.wantProf {
				t.Fatalf("recommendedProfile(%v) = (%q, %q); want (%q, %q)",
					c.env, gotEnv, gotProf, c.wantEnv, c.wantProf)
			}
		})
	}
}

// The recommended profile name must exist in the selectable profile list (so the
// UI can preselect/badge it) and carry a sane LLM concurrency for the coupling
// warning. Also guards that the blank "Auto" entry stays first and LLM-neutral.
func TestConcurrencyProfilesShape(t *testing.T) {
	if len(concurrencyProfiles) == 0 || concurrencyProfiles[0].Name != "" {
		t.Fatalf("expected the blank Auto profile first, got %+v", concurrencyProfiles)
	}
	if concurrencyProfiles[0].LLM != 0 {
		t.Fatalf("Auto profile must have LLM=0 (env-resolved), got %d", concurrencyProfiles[0].LLM)
	}
	byName := map[string]ProfileInfo{}
	for _, p := range concurrencyProfiles {
		byName[p.Name] = p
	}
	// Every env→profile mapping must resolve to a real, non-Auto profile.
	for _, prof := range []string{"conservative", "balanced", "cloud"} {
		p, ok := byName[prof]
		if !ok {
			t.Fatalf("recommended profile %q missing from selectable list", prof)
		}
		if p.LLM < 1 {
			t.Fatalf("profile %q must have LLM>=1 for the coupling warning, got %d", prof, p.LLM)
		}
	}
	// The numbers back the coupling warning; pin the load-bearing ones.
	if byName["conservative"].LLM != 1 || byName["balanced"].LLM != 2 || byName["aggressive"].LLM != 4 {
		t.Fatalf("profile LLM concurrency drifted from concurrency_config.py: %+v", byName)
	}
}
