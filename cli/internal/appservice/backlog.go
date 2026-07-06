package appservice

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"
	"sync"
	"time"
)

// Backlog is sourced from `lf autonomy audit` — a docker-exec into the api
// container (~1-2s), too heavy to run on every few-second Overview auto-refresh.
// A short process-wide TTL cache keeps frequent callers cheap, so the readout can
// live on the auto-refresh path and any other surface can poll it freely. The
// pipeline changes slowly, so a stale-by-seconds view is fine; a manual Refresh
// that lands within the TTL just reuses the cached snapshot.
const backlogTTL = 20 * time.Second

var (
	backlogMu    sync.Mutex
	backlogCache *BacklogView
	backlogAt    time.Time
)

// BacklogTypeCount is one (key → count) bucket — the generic shape the audit
// snapshot's _top() lists use (by_task_type, by_action_type, …).
type BacklogTypeCount struct {
	Key   string `json:"key"`
	Count int    `json:"count"`
}

// BacklogGate is the activity-control gate (the snapshot's autonomy_status): why
// autonomous work is or isn't flowing. Mode is "active" or "paused"; when paused,
// Source + Reason explain it (operator / degradation / launch convergence …) and
// Blocked lists the suppressed activity classes. This is the single readout that
// answers "I bumped and nothing happened — why?".
type BacklogGate struct {
	Mode    string   `json:"mode"`
	Source  string   `json:"source"`
	Reason  string   `json:"reason"`
	Blocked []string `json:"blocked"`
}

// BacklogConvergence is the launch-convergence phase — a SEPARATE gate from the
// autonomy Gate. While Gating is true (phase != "active"), a TASK_GUARD defers
// most scheduled work, so the platform can read 0 tok/s with a growing backlog,
// no degradation, AND an active autonomy gate. This is the field that explains
// "everything's green but nothing runs".
type BacklogConvergence struct {
	Phase                string  `json:"phase"`
	Gating               bool    `json:"gating"`
	VectorPct            float64 `json:"vector_pct,omitempty"`
	LocalModeActive      bool    `json:"local_mode_active,omitempty"`
	VectorizationBlocked bool    `json:"vectorization_blocked,omitempty"`
	VectorizationReason  string  `json:"vectorization_reason,omitempty"`
	EmbeddingModel       string  `json:"embedding_model,omitempty"`
}

// BacklogView is the platform's scheduled-work pipeline + gate, distilled from
// the AutonomyAuditService snapshot — the SAME source as `lf autonomy audit`, the
// audit_scheduled_tasks MCP tool, and GET /admin/scheduler/tasks/audit. It is the
// "what's queued vs what's coming" half of the picture (WorkQueue is the live
// in-flight + drain-rate half). Deliberately generic — a status histogram, the
// overdue/upcoming counts, the pipeline by type, the gate, and a slop tally — so
// any surface (the Overview Activity panel today; a future Scheduler view, the
// Lifecycle screen) can render it without panel-specific shaping.
type BacklogView struct {
	StatusCounts map[string]int     `json:"status_counts"` // every status: queued/running/scheduled/paused/completed…
	InFlight     int                `json:"in_flight"`     // queued+running+processing+pending+retrying (derived)
	Scheduled    int                `json:"scheduled"`     // future/recurring pipeline depth
	PausedCount  int                `json:"paused_count"`  // tasks held paused (degradation/convergence/operator)
	DueNow       int                `json:"due_now"`       // scheduled tasks already overdue, waiting to fire
	NextToFire   int                `json:"next_to_fire"`  // future-dated scheduled tasks
	TopTypes     []BacklogTypeCount `json:"top_types"`     // scheduled pipeline, bucketed by task_type
	SlopSignals  int                `json:"slop_signals"`  // duplicate pile-ups / overdue flags the audit raised
	Gate         BacklogGate        `json:"gate"`
	Convergence  BacklogConvergence `json:"convergence"` // launch-convergence phase (a second, separate gate)
	GeneratedAt  string             `json:"generated_at"`
}

// Backlog returns the scheduled-work pipeline + gate by shelling the CLI
// (`lf autonomy audit --json`) — the same single-source path as TriggerAutonomy
// and RunReset. Best-effort: returns an error if the binary is missing or the
// command fails; the caller hides the readout then.
func (s *Service) Backlog(ctx context.Context) (*BacklogView, error) {
	backlogMu.Lock()
	if backlogCache != nil && time.Since(backlogAt) < backlogTTL {
		v := backlogCache
		backlogMu.Unlock()
		return v, nil
	}
	backlogMu.Unlock()

	cmd, err := s.lfCommand(ctx, "autonomy", "audit", "--json")
	if err != nil {
		return nil, err
	}
	out, err := cmd.CombinedOutput()
	if err != nil {
		return nil, fmt.Errorf("autonomy audit: %w: %s", err, strings.TrimSpace(string(out)))
	}
	line := lastJSONObjectLine(string(out))
	if line == "" {
		return nil, fmt.Errorf("autonomy audit: no result")
	}
	v, err := parseBacklog([]byte(line))
	if err != nil {
		return nil, err
	}

	backlogMu.Lock()
	backlogCache = v
	backlogAt = time.Now()
	backlogMu.Unlock()
	return v, nil
}

// parseBacklog distills the audit snapshot into a BacklogView. Split out from the
// CLI shell-out so it unit-tests against a captured snapshot with no docker/CLI,
// and tolerates the snapshot growing fields (it reads only the stable ones).
func parseBacklog(raw []byte) (*BacklogView, error) {
	var snap struct {
		GeneratedAt    string `json:"generated_at"`
		AutonomyStatus struct {
			Mode    string   `json:"mode"`
			Source  string   `json:"source"`
			Reason  string   `json:"reason"`
			Blocked []string `json:"blocked"`
		} `json:"autonomy_status"`
		Totals struct {
			StatusHistogram map[string]int `json:"status_histogram"`
		} `json:"totals"`
		Convergence struct {
			Phase                string  `json:"phase"`
			Gating               bool    `json:"gating"`
			VectorPct            float64 `json:"vector_pct"`
			LocalModeActive      bool    `json:"local_mode_active"`
			VectorizationBlocked bool    `json:"vectorization_blocked"`
			VectorizationReason  string  `json:"vectorization_reason"`
			EmbeddingModel       string  `json:"embedding_model"`
		} `json:"convergence"`
		ByStatus struct {
			Scheduled struct {
				Count      int                `json:"count"`
				ByTaskType []BacklogTypeCount `json:"by_task_type"`
				Overdue    struct {
					Count int `json:"count"`
				} `json:"overdue"`
				NextToFire struct {
					FutureDated int `json:"future_dated"`
				} `json:"next_to_fire"`
			} `json:"scheduled"`
		} `json:"by_status"`
		SlopSignals []json.RawMessage `json:"slop_signals"`
	}
	if err := json.Unmarshal(raw, &snap); err != nil {
		return nil, fmt.Errorf("parse audit snapshot: %w", err)
	}

	hist := snap.Totals.StatusHistogram
	if hist == nil {
		hist = map[string]int{}
	}
	// In-flight = every "actively being worked" status (mirrors workQueue.Pending
	// in /api/public/stats, kept here so a caller has it from one source).
	inflight := hist["queued"] + hist["running"] + hist["processing"] + hist["pending"] + hist["retrying"]

	topTypes := snap.ByStatus.Scheduled.ByTaskType
	if topTypes == nil {
		topTypes = []BacklogTypeCount{}
	}

	return &BacklogView{
		StatusCounts: hist,
		InFlight:     inflight,
		Scheduled:    snap.ByStatus.Scheduled.Count,
		PausedCount:  hist["paused"],
		DueNow:       snap.ByStatus.Scheduled.Overdue.Count,
		NextToFire:   snap.ByStatus.Scheduled.NextToFire.FutureDated,
		TopTypes:     topTypes,
		SlopSignals:  len(snap.SlopSignals),
		Gate: BacklogGate{
			Mode:    snap.AutonomyStatus.Mode,
			Source:  snap.AutonomyStatus.Source,
			Reason:  snap.AutonomyStatus.Reason,
			Blocked: snap.AutonomyStatus.Blocked,
		},
		Convergence: BacklogConvergence{
			Phase:                snap.Convergence.Phase,
			Gating:               snap.Convergence.Gating,
			VectorPct:            snap.Convergence.VectorPct,
			LocalModeActive:      snap.Convergence.LocalModeActive,
			VectorizationBlocked: snap.Convergence.VectorizationBlocked,
			VectorizationReason:  snap.Convergence.VectorizationReason,
			EmbeddingModel:       snap.Convergence.EmbeddingModel,
		},
		GeneratedAt: snap.GeneratedAt,
	}, nil
}
