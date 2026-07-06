package lifecycle

import "testing"

func TestResolveSetupDefaultIsSoloAgent(t *testing.T) {
	got, err := ResolveSetup(DefaultSetupSelection())
	if err != nil {
		t.Fatal(err)
	}
	// The default is the desire path: the powerful local solo agent (admin
	// ecosystem, one broad-tool agent) on $0 local models — not the full platform.
	if got.Profile != ArchetypeSoloAgent {
		t.Errorf("default profile = %q, want solo_agent", got.Profile)
	}
	if !got.Features["use_local_models"] {
		t.Error("default should run $0 local — use_local_models=true")
	}
	if !sameStringSlice(got.Ecosystems, []string{"admin"}) {
		t.Errorf("default ecosystems = %v, want [admin] only", got.Ecosystems)
	}
}

func TestParadigmEcosystems(t *testing.T) {
	cases := []struct {
		name string
		sel  SetupSelection
		want []string
	}{
		{"solo → admin only", SetupSelection{Mode: SetupModeSoloAgent}, []string{"admin"}},
		{"branded workspace → trio", SetupSelection{Mode: SetupModeWorkspace}, []string{"admin", "brand", "social"}},
		{"specialist → admin only", SetupSelection{Mode: SetupModeSpecialist, Specialist: SetupSpecialistResearch}, []string{"admin"}},
		{"validate → admin only", SetupSelection{Mode: SetupModeValidate}, []string{"admin"}},
		{"triad modifier adds brand+social", SetupSelection{Mode: SetupModeValidate, Modifiers: []string{SetupModTriad}}, []string{"admin", "brand", "social"}},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			r, err := ResolveSetup(c.sel)
			if err != nil {
				t.Fatal(err)
			}
			if !sameStringSlice(r.Ecosystems, c.want) {
				t.Errorf("ecosystems = %v, want %v", r.Ecosystems, c.want)
			}
		})
	}
}

func sameStringSlice(a, b []string) bool {
	if len(a) != len(b) {
		return false
	}
	for i := range a {
		if a[i] != b[i] {
			return false
		}
	}
	return true
}

func TestSeedAllProvidersModifier(t *testing.T) {
	// "Seed all providers" is a modifier (kick the tires) that layers onto any
	// paradigm — here the multi-agent workspace — and stays cloud.
	got, err := ResolveSetup(SetupSelection{Mode: SetupModeWorkspace, Modifiers: []string{SetupModSeedAllProviders}})
	if err != nil {
		t.Fatal(err)
	}
	if got.Profile != ProfileQuiet {
		t.Errorf("profile = %q, want %q", got.Profile, ProfileQuiet)
	}
	if got.Features["use_local_models"] {
		t.Error("workspace+seed_all must stay cloud (use_local_models=false)")
	}
	// SeedAllProviders is a non-toggle field (absent from the feature map, so it
	// never perturbs promoteCanonicalProfile). Verify the modifier sets it and it
	// emits SEED_ALL_PROVIDERS=1.
	opts := cloneResetOptions(GetProfileOptions(ProfileQuiet))
	applySetupModifiers(opts, []string{SetupModSeedAllProviders}, SetupModeWorkspace)
	if !opts.SeedAllProviders {
		t.Error("the seed_all_providers modifier did not set SeedAllProviders")
	}
	if opts.GetEnvVars()["SEED_ALL_PROVIDERS"] != "1" {
		t.Error("GetEnvVars did not emit SEED_ALL_PROVIDERS=1")
	}
	// Without the modifier it must never be set (no leakage into plain paradigms).
	other := cloneResetOptions(GetProfileOptions(ProfileQuiet))
	applySetupModifiers(other, nil, SetupModeWorkspace)
	if other.SeedAllProviders {
		t.Error("workspace without the modifier must not set SeedAllProviders")
	}
	if _, ok := other.GetEnvVars()["SEED_ALL_PROVIDERS"]; ok {
		t.Error("workspace without the modifier must not emit SEED_ALL_PROVIDERS")
	}
}

func TestLegacyProfilesResolvable(t *testing.T) {
	for id, sel := range legacyProfileSelections() {
		t.Run(id, func(t *testing.T) {
			resolved, err := ResolveSetup(sel)
			if err != nil {
				t.Fatal(err)
			}
			p, err := ParseProfile(id)
			if err != nil {
				t.Fatal(err)
			}
			want := GetProfileOptions(p)
			wantFeat := OptionsFeatureMap(want)
			if !featureMapsEqual(resolved.Features, wantFeat) {
				t.Errorf("profile %s: resolved features differ from GetProfileOptions", id)
			}
			if resolved.Profile != want.Profile {
				t.Errorf("profile id = %q, want %q", resolved.Profile, want.Profile)
			}
		})
	}
}

func TestResolveSetupTriadModifierOverridesMode(t *testing.T) {
	resolved, err := ResolveSetup(SetupSelection{
		Mode:      SetupModeValidate,
		Modifiers: []string{SetupModTriad},
	})
	if err != nil {
		t.Fatal(err)
	}
	if resolved.Profile != ProfileTriad {
		t.Errorf("profile = %q, want triad", resolved.Profile)
	}
}

func TestResolveSetupSoloAgentMode(t *testing.T) {
	// "One broad agent" is now a top-level paradigm (was Specialist → Solo).
	resolved, err := ResolveSetup(SetupSelection{Mode: SetupModeSoloAgent})
	if err != nil {
		t.Fatal(err)
	}
	if resolved.Profile != ArchetypeSoloAgent {
		t.Errorf("profile = %q, want solo_agent", resolved.Profile)
	}
}

func TestResolveSetupTriadFederatedConflict(t *testing.T) {
	resolved, err := ResolveSetup(SetupSelection{
		Mode:      SetupModeWorkspace,
		Modifiers: []string{SetupModTriad, SetupModFederatedDev},
	})
	if err != nil {
		t.Fatal(err)
	}
	if resolved.Profile != ProfileTriad {
		t.Errorf("triad should win over federated_dev, got %q", resolved.Profile)
	}
}

func TestInferSetupSelectionRoundTrip(t *testing.T) {
	for id, sel := range legacyProfileSelections() {
		t.Run(id, func(t *testing.T) {
			resolved, err := ResolveSetup(sel)
			if err != nil {
				t.Fatal(err)
			}
			inferred := InferSetupSelection(string(resolved.Profile), resolved.Features)
			reResolved, err := ResolveSetup(inferred)
			if err != nil {
				t.Fatal(err)
			}
			if reResolved.Profile != resolved.Profile {
				t.Errorf("round-trip profile = %q, want %q", reResolved.Profile, resolved.Profile)
			}
			if !featureMapsEqual(reResolved.Features, resolved.Features) {
				t.Error("round-trip features differ")
			}
		})
	}
}

func TestResolveSetupLocalLatencyBelowCloud(t *testing.T) {
	local, _ := ResolveSetup(DefaultSetupSelection())
	cloud, _ := ResolveSetup(SetupSelection{Mode: SetupModeValidate})
	localGrade := previewGradeByKey(ComputeResetPreview(HydrateFromResolved(local)), "latency")
	cloudGrade := previewGradeByKey(ComputeResetPreview(HydrateFromResolved(cloud)), "latency")
	if localGrade.Score >= cloudGrade.Score {
		t.Errorf("local latency %d should be below cloud %d", localGrade.Score, cloudGrade.Score)
	}
}

func HydrateFromResolved(r *ResolvedSetup) *ResetOptions {
	opts, _ := HydrateResetOptions(string(r.Profile), r.Features, nil, r.Seeding)
	return opts
}
