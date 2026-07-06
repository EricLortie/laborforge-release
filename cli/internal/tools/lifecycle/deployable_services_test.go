package lifecycle

import "testing"

func TestServicesForProfiles(t *testing.T) {
	got := ServicesForProfiles([]string{"voice", "storage", "openclaw"})
	want := []string{"voice", "livekit", "livekit-agents", "minio", "openclaw", "openseed-gateway"}
	if len(got) != len(want) {
		t.Fatalf("ServicesForProfiles = %v, want %v", got, want)
	}
	for i := range want {
		if got[i] != want[i] {
			t.Fatalf("ServicesForProfiles[%d] = %q, want %q (full: %v)", i, got[i], want[i], got)
		}
	}
	if s := ServicesForProfiles([]string{"nope"}); len(s) != 0 {
		t.Fatalf("unknown profile should yield no services, got %v", s)
	}
}

func TestVoiceEnabledLegacyVsConfigured(t *testing.T) {
	if !voiceEnabled(&ResetOptions{}) {
		t.Fatal("unconfigured opts should keep voice on (legacy behavior)")
	}
	if !voiceEnabled(nil) {
		t.Fatal("nil opts should keep voice on (legacy behavior)")
	}
	if voiceEnabled(&ResetOptions{ComposeProfiles: []string{"storage"}}) {
		t.Fatal("configured selection without voice should disable voice")
	}
	if !voiceEnabled(&ResetOptions{ComposeProfiles: []string{"voice", "storage"}}) {
		t.Fatal("configured selection with voice should enable voice")
	}
}

func TestOptionalServicesToStartExcludesVoice(t *testing.T) {
	opts := &ResetOptions{ComposeProfiles: []string{"voice", "ops_ui"}}
	got := optionalServicesToStart(opts)
	for _, name := range got {
		if name == "voice" || name == "livekit" || name == "livekit-agents" {
			t.Fatalf("optionalServicesToStart must exclude voice services (core handles them), got %v", got)
		}
	}
	found := false
	for _, name := range got {
		if name == "flower" {
			found = true
		}
	}
	if !found {
		t.Fatalf("optionalServicesToStart should include flower for ops_ui, got %v", got)
	}
	if s := optionalServicesToStart(&ResetOptions{}); s != nil {
		t.Fatalf("unconfigured opts should yield nil optional services, got %v", s)
	}
}

// TestDeployableServicesCatalogWellFormed guards against typos in the curated
// catalog: every entry needs a non-empty, unique ComposeProfile (== Key) and at
// least one compose service.
func TestDeployableServicesCatalogWellFormed(t *testing.T) {
	seen := make(map[string]struct{})
	for _, svc := range DeployableServices() {
		if svc.ComposeProfile == "" {
			t.Errorf("service %q has empty ComposeProfile", svc.Key)
		}
		if svc.Key != svc.ComposeProfile {
			t.Errorf("service %q: Key should equal ComposeProfile %q", svc.Key, svc.ComposeProfile)
		}
		if len(svc.Services) == 0 {
			t.Errorf("service %q has no compose services", svc.Key)
		}
		if _, dup := seen[svc.ComposeProfile]; dup {
			t.Errorf("duplicate ComposeProfile %q", svc.ComposeProfile)
		}
		seen[svc.ComposeProfile] = struct{}{}
	}
}
