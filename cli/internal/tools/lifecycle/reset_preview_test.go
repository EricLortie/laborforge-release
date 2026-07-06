package lifecycle

import "testing"

func TestComputeResetPreviewLocalOllama(t *testing.T) {
	opts := LocalOllamaProfile()
	p := ComputeResetPreview(opts)
	if !opts.UseLocalModels {
		t.Fatal("fixture should use local models")
	}
	if p.DurationMinutesEst < 5 {
		t.Errorf("duration est too low: %d", p.DurationMinutesEst)
	}
	if len(p.Grades) < 5 {
		t.Fatalf("expected grades, got %d", len(p.Grades))
	}
	if p.Grades[0].Key != "cost" || p.Grades[0].Score < 4 {
		t.Errorf("local cost score = %d, want >= 4", p.Grades[0].Score)
	}
	if p.ProviderSummary == "" {
		t.Fatal("provider summary required")
	}
	found := false
	for _, c := range p.Inventory {
		if c.Key == "agents" && c.Est > 0 {
			found = true
		}
	}
	if !found {
		t.Fatal("inventory should include agents")
	}
}

func TestHydrateResetOptionsAppliesToggles(t *testing.T) {
	opts, err := HydrateResetOptions("local_ollama", map[string]bool{"skip_scheduled_tasks": false}, nil, "")
	if err != nil {
		t.Fatal(err)
	}
	if opts.SkipScheduledTasks {
		t.Fatal("toggle should disable skip_scheduled_tasks")
	}
}

func TestComputeResetPreviewMinimalCloudCostLow(t *testing.T) {
	opts := MinimalProfile()
	p := ComputeResetPreview(opts)
	if p.Grades[0].Score > 3 {
		t.Errorf("minimal cloud cost score = %d, want <= 3", p.Grades[0].Score)
	}
}

func TestComputeResetPreviewLocalLatencyBelowCloud(t *testing.T) {
	local := previewGradeByKey(ComputeResetPreview(LocalOllamaProfile()), "latency")
	cloud := previewGradeByKey(ComputeResetPreview(MinimalProfile()), "latency")
	if local.Score >= cloud.Score {
		t.Errorf("local latency score %d should be below cloud %d", local.Score, cloud.Score)
	}
	if local.Score >= 5 {
		t.Errorf("local latency score = %d, want < 5", local.Score)
	}
}

func previewGradeByKey(p ResetPreview, key string) PreviewGrade {
	for _, g := range p.Grades {
		if g.Key == key {
			return g
		}
	}
	return PreviewGrade{}
}
