package appservice

import "testing"

// A representative AutonomyAuditService snapshot (the shape `lf autonomy audit
// --json` emits): a paused gate, a deep scheduled pipeline, a large overdue
// backlog, and the by-type buckets.
const sampleAuditSnapshot = `{
  "generated_at": "2026-06-30T21:00:00+00:00",
  "autonomy_status": {"success": true, "mode": "paused", "source": "launch_convergence",
    "reason": "Launch convergence phase 'summarize'", "blocked": ["autonomy_moment", "social"]},
  "convergence": {"phase": "summarize", "gating": true},
  "totals": {"all_tasks_in_scope": 362, "audited": 341,
    "status_histogram": {"completed": 19, "paused": 30, "scheduled": 311, "running": 2}},
  "by_status": {
    "scheduled": {
      "count": 311,
      "by_task_type": [{"key": "job_scheduled_work", "count": 243}, {"key": "seo_generation", "count": 16}],
      "overdue": {"count": 300},
      "next_to_fire": {"future_dated": 11}
    },
    "paused": {"count": 30}
  },
  "slop_signals": [{"signal": "duplicate_pileup"}, {"signal": "overdue_backlog"}]
}`

func TestParseBacklogDistillsAuditSnapshot(t *testing.T) {
	v, err := parseBacklog([]byte(sampleAuditSnapshot))
	if err != nil {
		t.Fatalf("parseBacklog: %v", err)
	}
	if v.Scheduled != 311 {
		t.Errorf("scheduled = %d, want 311", v.Scheduled)
	}
	if v.DueNow != 300 {
		t.Errorf("due_now = %d, want 300", v.DueNow)
	}
	if v.NextToFire != 11 {
		t.Errorf("next_to_fire = %d, want 11", v.NextToFire)
	}
	if v.PausedCount != 30 {
		t.Errorf("paused_count = %d, want 30", v.PausedCount)
	}
	if v.InFlight != 2 { // running:2 (no queued/pending in this sample)
		t.Errorf("in_flight = %d, want 2", v.InFlight)
	}
	if v.SlopSignals != 2 {
		t.Errorf("slop_signals = %d, want 2", v.SlopSignals)
	}
	if v.Gate.Mode != "paused" || v.Gate.Source != "launch_convergence" {
		t.Errorf("gate = %+v, want mode=paused source=launch_convergence", v.Gate)
	}
	if v.Convergence.Phase != "summarize" || !v.Convergence.Gating {
		t.Errorf("convergence = %+v, want phase=summarize gating=true", v.Convergence)
	}
	if len(v.TopTypes) != 2 || v.TopTypes[0].Key != "job_scheduled_work" || v.TopTypes[0].Count != 243 {
		t.Errorf("top_types = %+v", v.TopTypes)
	}
	if v.StatusCounts["scheduled"] != 311 {
		t.Errorf("status_counts should carry the raw histogram, got %v", v.StatusCounts)
	}
}

// An empty/minimal snapshot must not panic and must yield safe zero values with
// non-nil collections (the frontend indexes them directly).
func TestParseBacklogEmptyIsSafe(t *testing.T) {
	v, err := parseBacklog([]byte(`{}`))
	if err != nil {
		t.Fatalf("parseBacklog empty: %v", err)
	}
	if v.StatusCounts == nil || v.TopTypes == nil {
		t.Error("empty snapshot should yield non-nil map + slice")
	}
	if v.InFlight != 0 || v.Scheduled != 0 || v.DueNow != 0 {
		t.Errorf("empty snapshot should be all-zero, got %+v", v)
	}
}
