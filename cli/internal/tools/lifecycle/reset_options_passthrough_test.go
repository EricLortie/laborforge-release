package lifecycle

import "testing"

// The raw "options" overlay must set ResetOptions fields that have NO dedicated toggle/arg —
// the whole point of the passthrough (granular config without a per-knob commit).
func TestBuildOptionsFromArgs_OptionsOverlaySetsUntoggledFields(t *testing.T) {
	args := map[string]any{
		"confirm": true,
		"profile": "triad",
		"options": map[string]any{
			"IncludePerfTests": true,  // not in ToToggleList — only reachable via overlay
			"SkipVision":       false, // triad default is true; overlay flips it
			"AgentTags":        []any{"creative", "media"},
		},
	}
	opts := buildOptionsFromArgs(args)

	if !opts.IncludePerfTests {
		t.Errorf("IncludePerfTests should be true from the options overlay")
	}
	if opts.SkipVision {
		t.Errorf("SkipVision should be false from the options overlay (triad default is true)")
	}
	if len(opts.AgentTags) != 2 || opts.AgentTags[0] != "creative" || opts.AgentTags[1] != "media" {
		t.Errorf("AgentTags should be [creative media] from the overlay, got %v", opts.AgentTags)
	}
	if opts.Profile != ProfileTriad {
		t.Errorf("Profile should stay triad, got %v", opts.Profile)
	}
}

// A stray Profile key in the overlay must NOT desync the resolved profile (owned by `profile`).
func TestBuildOptionsFromArgs_OptionsProfileKeyDoesNotDesync(t *testing.T) {
	args := map[string]any{
		"confirm": true,
		"profile": "triad",
		"options": map[string]any{"Profile": "minimal"},
	}
	opts := buildOptionsFromArgs(args)
	if opts.Profile != ProfileTriad {
		t.Errorf("options.Profile must not override the profile arg; got %v", opts.Profile)
	}
}

// Without an options key, behavior is unchanged (profile defaults intact).
func TestBuildOptionsFromArgs_NoOptionsKeyIsUnchanged(t *testing.T) {
	opts := buildOptionsFromArgs(map[string]any{"confirm": true, "profile": "triad"})
	if opts.Profile != ProfileTriad {
		t.Errorf("expected triad profile, got %v", opts.Profile)
	}
	// triad's declared default — a regression here would mean the overlay ran when it shouldn't.
	if !opts.SkipVision {
		t.Errorf("triad default SkipVision=true should hold without an options overlay")
	}
}
