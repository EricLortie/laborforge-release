package appservice

import (
	"strings"
	"testing"

	"github.com/laborforge/cli/internal/tools/lifecycle"
)

// enrichSetupModes must attach curated copy to known blueprints and derive at
// least the seed/provider facts from the resolved loadout.
func TestEnrichSetupModes(t *testing.T) {
	sc := &ResetSchemaView{
		SetupModes: []SetupModeSchema{
			{Key: lifecycle.SetupModeValidate, Label: "Validate", DefaultModifiers: []string{lifecycle.SetupModLocalInference, lifecycle.SetupModLocalImages}},
			{Key: lifecycle.SetupModeSpecialist, Label: "Specialist"},
			{Key: "future_mode_with_no_copy", Label: "Future"},
		},
	}
	enrichSetupModes(sc)

	validate := sc.SetupModes[0]
	if validate.Tagline == "" || len(validate.Highlights) == 0 || validate.BestFor == "" {
		t.Errorf("validate not enriched with curated copy: %+v", validate)
	}
	if len(validate.Facts) == 0 {
		t.Error("validate got no live facts")
	}
	// Validate defaults to local inference — it must read as local, never cloud.
	joined := strings.Join(validate.Facts, " ")
	if strings.Contains(joined, "Cloud API") {
		t.Errorf("validate facts should be local, got %v", validate.Facts)
	}

	// A mode with no curated entry must still resolve facts and not panic.
	future := sc.SetupModes[2]
	if future.Tagline != "" {
		t.Error("unknown mode should have no curated tagline")
	}
}
