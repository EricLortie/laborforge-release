package cli

import (
	"testing"

	"github.com/laborforge/cli/internal/tools/lifecycle"
)

// TestResetArgsForwardsEveryToggle guards the launcher/menu writer against the
// lossy-args leak: resetArgsFromOptions must place every ToToggleList key into
// the args dict it hands the reset tool. The menu previously hand-listed ~13 of
// ~28 toggles, silently dropping the rest (skip_avatars, skip_scheduled_tasks,
// skip_documents, …) so launcher selections never reached the seed. Pairs with
// lifecycle.TestEveryToggleSurvivesArgsDictRoundTrip (the reader end).
func TestResetArgsForwardsEveryToggle(t *testing.T) {
	opts := lifecycle.MinimalProfile() // a profile with a mix of true/false toggles
	args := resetArgsFromOptions(opts)

	for _, tg := range opts.ToToggleList() {
		got, ok := args[tg.Key]
		if !ok {
			t.Errorf("toggle %q missing from reset args dict — it would silently drop", tg.Key)
			continue
		}
		if b, _ := got.(bool); b != tg.Enabled {
			t.Errorf("toggle %q forwarded with wrong value: got %v want %v", tg.Key, got, tg.Enabled)
		}
	}

	// The profile name must survive too (drives MCP-profile selection downstream).
	if args["profile"] != string(opts.Profile) {
		t.Errorf("profile not forwarded: got %v want %q", args["profile"], opts.Profile)
	}
}
