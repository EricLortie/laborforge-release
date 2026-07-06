package lifecycle

import "testing"

// TestEveryToggleSurvivesArgsDictRoundTrip is the generic guard for the
// launcher's lossy-args leak (the per-flag round-trip tests only covered a
// few). Flip every toggle to the opposite of the standard default, round-trip
// through buildOptionsFromArgs, and assert each flip survived. The menu writer
// (resetArgsFromOptions) and this reader are now both generic over ToToggleList,
// so a toggle added there is honored end-to-end with no per-flag plumbing — and
// this test fails loudly if ApplyToggle is ever missing a case for a
// ToToggleList key.
func TestEveryToggleSurvivesArgsDictRoundTrip(t *testing.T) {
	base := DefaultOptions()
	args := map[string]any{"profile": "standard"}
	want := map[string]bool{}
	for _, tg := range base.ToToggleList() {
		// use_local_models has a documented downstream side-effect (it force-
		// disables the agent-exercise audit in buildOptionsFromArgs), which
		// would mask this pure-plumbing check. Its own round-trip is covered by
		// a dedicated test; leave it at the profile default here.
		if tg.Key == "use_local_models" {
			continue
		}
		args[tg.Key] = !tg.Enabled // opposite of the standard default
		want[tg.Key] = !tg.Enabled
	}

	parsed := buildOptionsFromArgs(args)
	for _, tg := range parsed.ToToggleList() {
		if tg.Key == "use_local_models" {
			continue
		}
		if tg.Enabled != want[tg.Key] {
			t.Errorf("toggle %q dropped on args round-trip: got %v want %v", tg.Key, tg.Enabled, want[tg.Key])
		}
	}
}
