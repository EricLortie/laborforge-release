# Computer Control: Agent-to-Agent Oversight Architecture

> A novel approach to autonomous computer control that embeds governance into the execution layer, enabling high-throughput operations with risk-proportional oversight. No step-by-step approval bottlenecks.

## Core Philosophy

Traditional human-in-the-loop creates bottlenecks. Step-by-step approval doesn't scale for autonomous agents doing complex work. The 2026 approach: **embed governance agents as peers in the execution stream**.

Key insight from [O'Reilly Control Planes for AI](https://www.oreilly.com/radar/control-planes-for-autonomous-ai-why-governance-has-to-move-inside-the-system/):
> "As AI systems move from assistive components to autonomous actors, governance imposed from the outside no longer scales. Embedding governance inside the system means separating decision execution from decision authority."

## Architecture: Oversight-as-a-Stream

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                          Computer Control Request                           │
│                     (Agent wants to control user's computer)                │
└─────────────────────────────────────────────────────────────────────────────┘
                                      │
                                      ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                         RISK CLASSIFICATION LAYER                           │
│  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────┐             │
│  │   Action Type   │  │  Context Score  │  │  History Score  │             │
│  │  screenshot: 1  │  │ banking app: 10 │  │ first use: 3    │             │
│  │  click: 2       │  │ login field: 8  │  │ 100 good: -2    │             │
│  │  type: 4        │  │ desktop: 0      │  │ 1 bad: +5       │             │
│  │  key combo: 6   │  │ terminal: 3     │  │                 │             │
│  └─────────────────┘  └─────────────────┘  └─────────────────┘             │
│                              │                                              │
│                    risk_score = sum(factors)                                │
└─────────────────────────────────────────────────────────────────────────────┘
                                      │
                    ┌─────────────────┼─────────────────┐
                    ▼                 ▼                 ▼
              risk < 5           5 ≤ risk < 15      risk ≥ 15
                    │                 │                 │
                    ▼                 ▼                 ▼
┌─────────────────────┐ ┌─────────────────────┐ ┌─────────────────────┐
│    AUTO-EXECUTE     │ │  GUARD OVERSIGHT    │ │  HUMAN APPROVAL     │
│                     │ │                     │ │                     │
│ - Log to audit      │ │ - Stream to Guard   │ │ - Pause execution   │
│ - Execute action    │ │ - Guard analyzes    │ │ - Notify user       │
│ - Emit telemetry    │ │ - If ok → execute   │ │ - Wait for approval │
│ - Update patterns   │ │ - If bad → block    │ │ - Log decision      │
│                     │ │ - Log + learn       │ │                     │
└─────────────────────┘ └─────────────────────┘ └─────────────────────┘
                    │                 │                 │
                    └─────────────────┴─────────────────┘
                                      │
                                      ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                          AUDITOR (Async/Background)                         │
│                                                                             │
│  - Pattern analysis across all actions                                      │
│  - Anomaly detection (unusual sequences, timing, targets)                   │
│  - Compliance reports (daily, weekly)                                       │
│  - Risk model updates (adjust classification weights)                       │
│  - Incident reconstruction                                                  │
└─────────────────────────────────────────────────────────────────────────────┘
```

## Key Innovation: Non-Blocking Guard Oversight

The critical insight: Guard doesn't approve individual actions. Guard **monitors the stream** and intervenes only on anomalies.

### How It Works

```python
# This is NOT how we do it (bottleneck):
for action in action_sequence:
    approval = await guard.approve(action)  # BLOCKS
    if approval:
        execute(action)

# This IS how we do it (stream monitoring):
async def execute_with_oversight(action_sequence, guard_session):
    """Execute actions while Guard monitors the stream."""

    for action in action_sequence:
        # 1. Classify risk
        risk = classify_risk(action)

        # 2. Low risk: just log and execute
        if risk < GUARD_THRESHOLD:
            await audit_log(action, "auto_executed", risk)
            result = await execute(action)
            await emit_telemetry(action, result)
            continue

        # 3. Medium risk: stream to Guard for async analysis
        # Guard runs IN PARALLEL, doesn't block
        guard_future = asyncio.create_task(
            guard_session.analyze_action(action)
        )

        # Execute immediately but mark as "under_review"
        await audit_log(action, "executed_under_review", risk)
        result = await execute(action)
        await emit_telemetry(action, result)

        # Check Guard's verdict (non-blocking)
        try:
            verdict = await asyncio.wait_for(guard_future, timeout=0.5)
            if verdict.should_halt:
                # Guard detected issue AFTER execution
                # Log incident, potentially undo if reversible
                await create_security_incident(action, verdict)
                await halt_session_if_critical(verdict)
        except asyncio.TimeoutError:
            # Guard still analyzing - that's fine, continue
            # Verdict will be logged when ready
            pass
```

### Guard's Role: Pattern-Based Intervention

Guard doesn't approve individual screenshots. Guard watches for:

1. **Velocity Anomalies**: 50 screenshots in 10 seconds → suspicious
2. **Target Anomalies**: Suddenly accessing banking app after 100 document actions
3. **Sequence Anomalies**: Click-type-click pattern in password field
4. **Content Anomalies**: OCR detects credential-like patterns in screenshot
5. **Behavioral Drift**: Agent acting differently than its established patterns

```python
class GuardComputerControlMonitor:
    """Real-time computer control oversight."""

    def __init__(self, ecosystem_id: int, session_id: str):
        self.session_id = session_id
        self.action_history = deque(maxlen=100)  # Rolling window
        self.pattern_detector = PatternDetector()
        self.risk_accumulator = 0.0
        self.baseline = None  # Learned from history

    async def analyze_action(self, action: ControlAction) -> GuardVerdict:
        """Analyze action against behavioral patterns."""

        # 1. Add to rolling history
        self.action_history.append(action)

        # 2. Check velocity (rate limiting with intelligence)
        if self._velocity_exceeded():
            return GuardVerdict(
                should_halt=True,
                reason="action_velocity_exceeded",
                severity="high"
            )

        # 3. Check for known bad patterns
        pattern_match = self.pattern_detector.match(
            list(self.action_history)[-10:]  # Last 10 actions
        )
        if pattern_match and pattern_match.is_malicious:
            return GuardVerdict(
                should_halt=True,
                reason=f"malicious_pattern:{pattern_match.name}",
                severity="critical"
            )

        # 4. Check for behavioral drift
        if self.baseline:
            drift = self._calculate_drift(action)
            if drift > DRIFT_THRESHOLD:
                return GuardVerdict(
                    should_halt=False,  # Don't block, but flag
                    should_flag=True,
                    reason="behavioral_drift",
                    severity="medium"
                )

        # 5. Update risk accumulator
        self.risk_accumulator += action.risk_score
        self.risk_accumulator *= 0.95  # Decay over time

        if self.risk_accumulator > CUMULATIVE_THRESHOLD:
            return GuardVerdict(
                should_halt=True,
                reason="cumulative_risk_threshold",
                severity="high"
            )

        return GuardVerdict(should_halt=False)
```

## Database Schema: Full Audit Trail

```sql
-- Core action log (immutable, append-only)
CREATE TABLE computer_control_action_log (
    id BIGSERIAL PRIMARY KEY,

    -- Identity
    session_id UUID NOT NULL,
    action_id UUID NOT NULL UNIQUE,
    ecosystem_id INT NOT NULL,
    agent_id INT NOT NULL,
    conversation_id INT,

    -- Action details
    action_type VARCHAR(50) NOT NULL,  -- screenshot, click, type, key, scroll
    action_params JSONB NOT NULL,      -- Sanitized (passwords masked)
    target_window VARCHAR(255),        -- Detected window title
    target_application VARCHAR(255),   -- Detected application
    coordinates POINT,                 -- For spatial actions

    -- Risk classification
    risk_score DECIMAL(5,2) NOT NULL,
    risk_factors JSONB NOT NULL,       -- What contributed to score
    risk_tier VARCHAR(20) NOT NULL,    -- auto, guard_monitored, human_approved

    -- Execution
    execution_status VARCHAR(20) NOT NULL,  -- executed, blocked, failed
    execution_duration_ms INT,
    executed_at TIMESTAMPTZ NOT NULL,

    -- Oversight
    oversight_mode VARCHAR(30),         -- auto, guard_async, guard_sync, human
    oversight_agent_id INT,             -- Guard or other oversight agent
    oversight_verdict VARCHAR(20),      -- approved, flagged, blocked
    oversight_reason TEXT,
    oversight_completed_at TIMESTAMPTZ,

    -- Screenshot reference (for screenshot actions)
    screenshot_id UUID,
    screenshot_hash VARCHAR(64),        -- SHA-256 for integrity
    screenshot_pii_detected BOOLEAN DEFAULT FALSE,
    screenshot_pii_masked BOOLEAN DEFAULT FALSE,

    -- Audit metadata
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    data_classification VARCHAR(50) DEFAULT 'internal',
    retention_days INT DEFAULT 90,
    deletion_scheduled_at TIMESTAMPTZ
);

-- Indexes for efficient querying
CREATE INDEX idx_ccal_session ON computer_control_action_log(session_id);
CREATE INDEX idx_ccal_agent ON computer_control_action_log(agent_id);
CREATE INDEX idx_ccal_ecosystem ON computer_control_action_log(ecosystem_id);
CREATE INDEX idx_ccal_executed_at ON computer_control_action_log(executed_at);
CREATE INDEX idx_ccal_risk_tier ON computer_control_action_log(risk_tier);

-- Guard verdicts (separate for async updates)
CREATE TABLE computer_control_guard_verdicts (
    id SERIAL PRIMARY KEY,
    action_id UUID NOT NULL REFERENCES computer_control_action_log(action_id),
    guard_agent_id INT NOT NULL,

    verdict VARCHAR(20) NOT NULL,       -- ok, flagged, blocked, escalated
    confidence DECIMAL(4,3) NOT NULL,   -- 0.000 to 1.000
    reason TEXT,
    analysis_details JSONB,

    -- Timing
    analysis_started_at TIMESTAMPTZ,
    analysis_completed_at TIMESTAMPTZ,
    analysis_duration_ms INT,

    -- Response
    response_action VARCHAR(50),        -- none, warn_user, halt_session, create_incident
    response_executed_at TIMESTAMPTZ,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Session-level analytics (updated in real-time)
CREATE TABLE computer_control_session_stats (
    session_id UUID PRIMARY KEY,
    ecosystem_id INT NOT NULL,
    agent_id INT NOT NULL,

    -- Counters
    total_actions INT DEFAULT 0,
    screenshots_taken INT DEFAULT 0,
    clicks_performed INT DEFAULT 0,
    keystrokes_typed INT DEFAULT 0,

    -- Risk tracking
    cumulative_risk_score DECIMAL(10,2) DEFAULT 0,
    peak_risk_score DECIMAL(5,2) DEFAULT 0,
    actions_flagged INT DEFAULT 0,
    actions_blocked INT DEFAULT 0,

    -- Timing
    session_started_at TIMESTAMPTZ,
    last_action_at TIMESTAMPTZ,
    session_ended_at TIMESTAMPTZ,

    -- Patterns
    common_targets JSONB DEFAULT '[]',  -- Most accessed windows/apps
    action_velocity_avg DECIMAL(5,2),   -- Actions per minute

    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Security incidents (from Guard escalations)
CREATE TABLE computer_control_incidents (
    id SERIAL PRIMARY KEY,
    incident_id UUID NOT NULL UNIQUE DEFAULT gen_random_uuid(),

    session_id UUID NOT NULL,
    ecosystem_id INT NOT NULL,
    detecting_agent_id INT NOT NULL,    -- Usually Guard

    severity VARCHAR(20) NOT NULL,       -- low, medium, high, critical
    incident_type VARCHAR(50) NOT NULL,  -- velocity_abuse, pattern_match, pii_exposure, etc.
    description TEXT NOT NULL,

    -- Evidence
    related_action_ids UUID[] NOT NULL,
    evidence_summary JSONB,

    -- Response
    response_status VARCHAR(30) DEFAULT 'open',  -- open, investigating, resolved, false_positive
    response_actions JSONB DEFAULT '[]',
    resolved_by_agent_id INT,
    resolved_by_user_id INT,
    resolved_at TIMESTAMPTZ,
    resolution_notes TEXT,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
```

## Integration: Guard Agent Tools

Add these MCP tools to Guard for computer control oversight:

```yaml
# imports/packages/mcp_servers/security/computer_control_tools.yaml

- name: monitor_control_session
  description: |
    Start real-time monitoring of a computer control session. Guard will
    analyze actions as they occur and flag/block anomalies.
  required_params:
    - session_id
  optional_params:
    - sensitivity_level  # low, medium, high
    - pattern_focus      # velocity, targets, content, all
  returns: monitoring_session_id

- name: get_session_risk_profile
  description: |
    Get the current risk profile for a computer control session including
    cumulative risk, recent patterns, and flagged actions.
  required_params:
    - session_id
  returns: risk_profile

- name: halt_control_session
  description: |
    Immediately halt a computer control session. Use for critical incidents.
    Session can be resumed after review.
  required_params:
    - session_id
    - reason
  optional_params:
    - create_incident  # default: true
  returns: halt_result

- name: flag_action_sequence
  description: |
    Flag a sequence of actions for review without halting the session.
    Creates a review task for Auditor or human.
  required_params:
    - action_ids
    - reason
  optional_params:
    - severity
    - assign_to_agent_id
  returns: flag_result

- name: get_control_pattern_analysis
  description: |
    Analyze patterns in recent computer control activity across sessions.
    Identify anomalies, common targets, and risk trends.
  optional_params:
    - time_range_hours
    - ecosystem_id
    - agent_id
  returns: pattern_analysis

- name: update_risk_model
  description: |
    Update risk classification weights based on incident analysis.
    Requires justification and creates version record.
  required_params:
    - model_updates  # {factor: new_weight}
    - justification
  returns: model_update_result
```

## Integration: Auditor Agent Tools

Add these for retrospective analysis:

```yaml
# imports/packages/mcp_servers/diagnostics/computer_control_audit_tools.yaml

- name: audit_control_sessions
  description: |
    Perform retrospective audit of computer control sessions.
    Generates compliance report with findings.
  required_params:
    - time_range  # {start: ISO, end: ISO}
  optional_params:
    - ecosystem_id
    - agent_id
    - focus_areas  # [compliance, patterns, incidents, costs]
  returns: audit_report

- name: investigate_incident
  description: |
    Deep investigation of a computer control incident.
    Reconstructs timeline, analyzes patterns, identifies root cause.
  required_params:
    - incident_id
  returns: investigation_report

- name: generate_compliance_evidence
  description: |
    Generate compliance evidence for computer control activities.
    Supports SOC2, GDPR, HIPAA formats.
  required_params:
    - compliance_framework
    - time_range
  optional_params:
    - ecosystem_id
  returns: evidence_package

- name: analyze_agent_behavior_drift
  description: |
    Compare agent's computer control behavior against established baseline.
    Identify deviations that may indicate compromise or malfunction.
  required_params:
    - agent_id
    - time_range
  returns: drift_analysis

- name: recommend_policy_updates
  description: |
    Based on audit findings, recommend updates to computer control policies.
    Includes risk assessment of proposed changes.
  required_params:
    - audit_report_id
  returns: policy_recommendations
```

## Implementation: Risk Classification Service

```python
# modules/services/computer_control/risk_classifier.py

from dataclasses import dataclass
from typing import Dict, List, Optional
from enum import Enum

class RiskTier(Enum):
    AUTO = "auto"                    # 0-5: Execute without oversight
    GUARD_ASYNC = "guard_async"      # 5-10: Execute, Guard analyzes async
    GUARD_SYNC = "guard_sync"        # 10-15: Wait for Guard verdict (fast)
    HUMAN = "human"                  # 15+: Requires human approval

@dataclass
class RiskFactors:
    action_type: float       # Base risk by action type
    target_context: float    # Risk based on target app/window
    content_risk: float      # Risk from detected content (OCR)
    behavioral: float        # Deviation from baseline
    velocity: float          # Recent action rate
    history: float           # Agent's track record

    @property
    def total(self) -> float:
        return sum([
            self.action_type,
            self.target_context,
            self.content_risk,
            self.behavioral,
            self.velocity,
            self.history
        ])

# Action type base scores
ACTION_RISK_SCORES = {
    "screenshot": 1.0,        # Read-only, low risk
    "mouse_move": 1.5,        # No interaction
    "scroll": 1.5,            # No interaction
    "left_click": 2.5,        # Single interaction
    "right_click": 3.0,       # Context menu
    "double_click": 3.0,      # Open/execute
    "type": 4.0,              # Data input
    "key": 5.0,               # Could be shortcuts
    "key_combo": 6.0,         # System commands possible
}

# Context risk multipliers
CONTEXT_RISK = {
    # High risk targets
    "password_field": 10.0,
    "banking_app": 8.0,
    "credential_manager": 9.0,
    "terminal_admin": 7.0,
    "system_settings": 6.0,

    # Medium risk
    "email_compose": 4.0,
    "file_browser": 3.0,
    "browser_general": 2.0,

    # Low risk
    "document_editor": 1.0,
    "media_player": 0.5,
    "unknown": 2.0,
}

class ComputerControlRiskClassifier:
    """Risk classification for computer control actions."""

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._load_custom_weights()

    def classify(
        self,
        action: ControlAction,
        session_context: SessionContext,
        agent_baseline: Optional[AgentBaseline] = None
    ) -> RiskClassification:
        """Classify risk for a computer control action."""

        factors = RiskFactors(
            action_type=self._score_action_type(action),
            target_context=self._score_target_context(action, session_context),
            content_risk=self._score_content(action),
            behavioral=self._score_behavioral(action, agent_baseline),
            velocity=self._score_velocity(session_context),
            history=self._score_history(session_context.agent_id),
        )

        total = factors.total

        # Determine tier
        if total < 5:
            tier = RiskTier.AUTO
        elif total < 10:
            tier = RiskTier.GUARD_ASYNC
        elif total < 15:
            tier = RiskTier.GUARD_SYNC
        else:
            tier = RiskTier.HUMAN

        return RiskClassification(
            tier=tier,
            score=total,
            factors=factors,
            requires_guard=tier in (RiskTier.GUARD_ASYNC, RiskTier.GUARD_SYNC),
            requires_human=tier == RiskTier.HUMAN,
        )

    def _score_action_type(self, action: ControlAction) -> float:
        base = ACTION_RISK_SCORES.get(action.action, 3.0)

        # Key combination detection
        if action.action == "key" and action.text:
            if any(mod in action.text.lower() for mod in ["ctrl+", "alt+", "win+"]):
                return base + 2.0  # Modifier keys increase risk
            if action.text.lower() in ["delete", "f4", "escape"]:
                return base + 1.0

        # Password typing detection
        if action.action == "type" and action.text:
            if self._looks_like_password(action.text):
                return base + 5.0

        return base

    def _score_target_context(
        self,
        action: ControlAction,
        context: SessionContext
    ) -> float:
        """Score based on target window/application."""
        window = context.active_window.lower() if context.active_window else ""
        app = context.active_application.lower() if context.active_application else ""

        # Check known high-risk contexts
        for pattern, score in CONTEXT_RISK.items():
            if pattern in window or pattern in app:
                return score

        # Heuristic detection
        if any(x in window for x in ["password", "login", "credential", "signin"]):
            return 8.0
        if any(x in window for x in ["bank", "paypal", "venmo", "transfer"]):
            return 8.0
        if any(x in app for x in ["1password", "lastpass", "bitwarden", "keepass"]):
            return 9.0

        return CONTEXT_RISK.get("unknown", 2.0)

    def _score_content(self, action: ControlAction) -> float:
        """Score based on detected content in screenshots."""
        if action.action != "screenshot":
            return 0.0

        # If PII was detected in the screenshot
        if action.metadata.get("pii_detected"):
            pii_types = action.metadata.get("pii_types", [])

            if "credit_card" in pii_types:
                return 8.0
            if "ssn" in pii_types:
                return 8.0
            if "password_visible" in pii_types:
                return 7.0
            if "email" in pii_types:
                return 2.0

            return 4.0  # Unknown PII type

        return 0.0

    def _score_velocity(self, context: SessionContext) -> float:
        """Score based on recent action rate."""
        recent_count = context.actions_last_minute

        if recent_count < 10:
            return 0.0
        elif recent_count < 30:
            return 2.0
        elif recent_count < 60:
            return 4.0
        else:
            return 8.0  # Suspiciously high

    def _score_behavioral(
        self,
        action: ControlAction,
        baseline: Optional[AgentBaseline]
    ) -> float:
        """Score based on deviation from agent's baseline behavior."""
        if not baseline:
            return 2.0  # No baseline = slight risk

        # Check if action type is unusual for this agent
        action_frequency = baseline.action_frequencies.get(action.action, 0)
        if action_frequency < 0.01:  # Very rare action for this agent
            return 4.0

        # Check if target is unusual
        # ... (implementation)

        return 0.0

    def _score_history(self, agent_id: int) -> float:
        """Score based on agent's track record."""
        # Get agent's incident history
        incidents = self.db.query(ComputerControlIncident).filter(
            ComputerControlIncident.related_agent_id == agent_id,
            ComputerControlIncident.created_at > datetime.now() - timedelta(days=30)
        ).all()

        if not incidents:
            return -2.0  # Clean history = risk reduction

        # Score based on incident severity
        score = 0.0
        for incident in incidents:
            if incident.severity == "critical":
                score += 5.0
            elif incident.severity == "high":
                score += 3.0
            elif incident.severity == "medium":
                score += 1.0

        return min(score, 10.0)  # Cap at 10
```

## Implementation: Guard Oversight Service

```python
# modules/services/computer_control/guard_oversight.py

class GuardOversightService:
    """
    Real-time oversight of computer control actions by Guard agent.

    Design principles:
    - Non-blocking by default (async analysis)
    - Pattern-based detection, not per-action approval
    - Learn from incidents to improve detection
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.pattern_detector = ControlPatternDetector()
        self.active_monitors: Dict[str, SessionMonitor] = {}

    async def start_session_monitoring(
        self,
        session_id: str,
        agent_id: int,
        sensitivity: str = "medium"
    ) -> str:
        """Start monitoring a control session."""

        # Create monitor
        monitor = SessionMonitor(
            session_id=session_id,
            agent_id=agent_id,
            sensitivity=sensitivity,
            pattern_detector=self.pattern_detector,
        )

        self.active_monitors[session_id] = monitor

        # Log monitoring start
        await self._log_monitoring_event(
            session_id=session_id,
            event_type="monitoring_started",
            details={"sensitivity": sensitivity}
        )

        return f"monitor_{session_id}"

    async def analyze_action_async(
        self,
        action: ControlAction,
        risk_classification: RiskClassification
    ) -> asyncio.Task:
        """
        Analyze action asynchronously. Returns a Task that resolves to GuardVerdict.
        Caller can await or fire-and-forget based on risk tier.
        """
        return asyncio.create_task(
            self._analyze_action_impl(action, risk_classification)
        )

    async def _analyze_action_impl(
        self,
        action: ControlAction,
        risk: RiskClassification
    ) -> GuardVerdict:
        """Internal analysis implementation."""

        monitor = self.active_monitors.get(action.session_id)
        if not monitor:
            # No active monitoring, auto-pass
            return GuardVerdict(should_halt=False, verdict="no_monitor")

        # Add to monitor's history
        monitor.add_action(action)

        # Run pattern checks
        patterns_matched = monitor.check_patterns()

        # Run velocity checks
        velocity_exceeded = monitor.check_velocity()

        # Run behavioral drift check
        drift_detected = await monitor.check_drift()

        # Determine verdict
        if patterns_matched.has_critical:
            verdict = GuardVerdict(
                should_halt=True,
                verdict="blocked",
                reason=f"Critical pattern: {patterns_matched.critical_pattern}",
                severity="critical",
                create_incident=True
            )
        elif patterns_matched.has_suspicious:
            verdict = GuardVerdict(
                should_halt=False,
                should_flag=True,
                verdict="flagged",
                reason=f"Suspicious pattern: {patterns_matched.suspicious_patterns}",
                severity="medium"
            )
        elif velocity_exceeded:
            verdict = GuardVerdict(
                should_halt=risk.tier == RiskTier.GUARD_SYNC,  # Only halt if sync required
                should_flag=True,
                verdict="velocity_warning",
                reason="Action velocity exceeded threshold",
                severity="medium"
            )
        elif drift_detected:
            verdict = GuardVerdict(
                should_halt=False,
                should_flag=True,
                verdict="drift_detected",
                reason="Behavioral drift from baseline",
                severity="low"
            )
        else:
            verdict = GuardVerdict(
                should_halt=False,
                verdict="ok",
                severity="none"
            )

        # Log verdict
        await self._log_verdict(action, verdict)

        # Handle verdict
        if verdict.create_incident:
            await self._create_incident(action, verdict)

        if verdict.should_halt:
            await self._halt_session(action.session_id, verdict)

        return verdict

    async def get_guard_agent(self) -> Agent:
        """Get the Guard agent for this ecosystem."""
        # Guard is a system agent, check admin ecosystem first
        guard = self.db.query(Agent).filter(
            Agent.slug == "guard",
            Agent.enabled == True
        ).first()

        if not guard:
            raise ValueError("Guard agent not found or disabled")

        return guard

    async def invoke_guard_decision(
        self,
        action: ControlAction,
        context: str
    ) -> GuardDecision:
        """
        For high-risk situations, invoke Guard agent for a decision.
        Uses the agent's actual LLM to make a judgment call.
        """
        guard = await self.get_guard_agent()

        # Build prompt for Guard
        prompt = f"""SECURITY REVIEW REQUIRED

A computer control action requires your review:

Action: {action.action}
Target: {action.metadata.get('target_window', 'Unknown')}
Agent: {action.agent_id}
Context: {context}

Risk Score: {action.risk_score}
Risk Factors: {action.risk_factors}

Recent session activity:
{self._summarize_recent_activity(action.session_id)}

Should this action be:
1. APPROVED - Allow execution
2. FLAGGED - Allow but mark for review
3. BLOCKED - Prevent execution
4. ESCALATE - Require human decision

Respond with your decision and brief reasoning."""

        # Execute Guard conversation
        from modules.conversations.graph_executor import ConversationGraphExecutor

        # ... (invoke Guard agent, get response)

        return self._parse_guard_decision(response)
```

## Integration with Existing Infrastructure

### Interrupt Config Extension

```python
# modules/conversations/interrupt_config.py (additions)

COMPUTER_CONTROL_TOOLS = {
    "computer_action": {
        "requires_approval": True,
        "reason": "Computer control action",
        "approval_category": "computer_control",
        "approval_route": "dynamic",  # New: determined by risk classifier
        "approval_strategy": "first_approval",
        "agent_reviewer_criteria": {
            "slug": "guard",
            "capabilities": ["admin.diagnostics", "security.audit"]
        },
        "risk_classification": True,  # Enable risk-based routing
        "ecosystem_configurable": True
    },
    "request_screenshot": {
        "requires_approval": False,  # Low risk by default
        "risk_classification": True,
        "context_sensitive": True  # Can escalate based on content
    }
}

def get_computer_control_approval_route(
    action: ControlAction,
    risk: RiskClassification
) -> ApprovalRoute:
    """Determine approval route based on risk classification."""

    if risk.tier == RiskTier.AUTO:
        return "auto"
    elif risk.tier == RiskTier.GUARD_ASYNC:
        return "agent"  # Guard monitors async
    elif risk.tier == RiskTier.GUARD_SYNC:
        return "agent"  # Guard must approve
    else:
        return "human"  # Human required
```

### LogEntry Integration

```python
# modules/log_handlers_utils.py (additions)

COMPUTER_CONTROL_LOG_TYPES = {
    "cc_action_executed": "Computer control action executed",
    "cc_action_blocked": "Computer control action blocked",
    "cc_session_started": "Computer control session started",
    "cc_session_ended": "Computer control session ended",
    "cc_guard_verdict": "Guard oversight verdict",
    "cc_incident_created": "Computer control security incident",
    "cc_risk_escalation": "Risk escalated to human",
}

async def log_computer_control_event(
    db: Session,
    event_type: str,
    session_id: str,
    agent_id: int,
    ecosystem_id: int,
    action_id: Optional[str] = None,
    details: Optional[Dict] = None,
    severity: str = "info"
):
    """Log computer control event to LogEntry."""

    log_entry = LogEntry(
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        category="computer_control",
        level=severity,
        message=COMPUTER_CONTROL_LOG_TYPES.get(event_type, event_type),
        context={
            "session_id": session_id,
            "action_id": action_id,
            "event_type": event_type,
            **(details or {})
        }
    )
    db.add(log_entry)
```

### Analytics Integration

```python
# modules/services/computer_control/analytics.py

class ComputerControlAnalytics:
    """Analytics for computer control activities."""

    def collect_session_analytics(
        self,
        session_id: str
    ) -> Dict[str, Any]:
        """Collect analytics for a control session."""

        stats = self.db.query(ComputerControlSessionStats).filter(
            ComputerControlSessionStats.session_id == session_id
        ).first()

        if not stats:
            return {}

        return {
            "total_actions": stats.total_actions,
            "by_type": {
                "screenshots": stats.screenshots_taken,
                "clicks": stats.clicks_performed,
                "keystrokes": stats.keystrokes_typed,
            },
            "risk_metrics": {
                "cumulative_score": float(stats.cumulative_risk_score),
                "peak_score": float(stats.peak_risk_score),
                "flagged_count": stats.actions_flagged,
                "blocked_count": stats.actions_blocked,
            },
            "duration_minutes": (
                (stats.last_action_at - stats.session_started_at).total_seconds() / 60
                if stats.last_action_at and stats.session_started_at
                else 0
            ),
            "velocity_avg": float(stats.action_velocity_avg or 0),
            "common_targets": stats.common_targets or [],
        }

    def collect_ecosystem_analytics(
        self,
        ecosystem_id: int,
        time_range: TimeRange
    ) -> Dict[str, Any]:
        """Collect computer control analytics for an ecosystem."""

        # Get all sessions in time range
        sessions = self.db.query(ComputerControlSessionStats).filter(
            ComputerControlSessionStats.ecosystem_id == ecosystem_id,
            ComputerControlSessionStats.session_started_at >= time_range.start,
            ComputerControlSessionStats.session_started_at <= time_range.end
        ).all()

        # Get incidents
        incidents = self.db.query(ComputerControlIncident).filter(
            ComputerControlIncident.ecosystem_id == ecosystem_id,
            ComputerControlIncident.created_at >= time_range.start,
            ComputerControlIncident.created_at <= time_range.end
        ).all()

        return {
            "sessions": {
                "total": len(sessions),
                "total_actions": sum(s.total_actions for s in sessions),
                "avg_duration_minutes": statistics.mean([
                    (s.last_action_at - s.session_started_at).total_seconds() / 60
                    for s in sessions
                    if s.last_action_at and s.session_started_at
                ]) if sessions else 0,
            },
            "risk": {
                "total_flagged": sum(s.actions_flagged for s in sessions),
                "total_blocked": sum(s.actions_blocked for s in sessions),
                "avg_risk_score": statistics.mean([
                    float(s.cumulative_risk_score) for s in sessions
                ]) if sessions else 0,
            },
            "incidents": {
                "total": len(incidents),
                "by_severity": {
                    severity: len([i for i in incidents if i.severity == severity])
                    for severity in ["low", "medium", "high", "critical"]
                },
                "resolved": len([i for i in incidents if i.response_status == "resolved"]),
                "open": len([i for i in incidents if i.response_status == "open"]),
            },
            "top_agents": self._get_top_control_agents(sessions),
        }
```

## User Experience: CLI Transparency

Users must see what's happening. Add to CLI:

```go
// cli/internal/tools/computercontrol/transparency.go

type OversightStatus struct {
    Mode            string    `json:"mode"`              // auto, guard_monitored, human_required
    GuardConnected  bool      `json:"guard_connected"`
    ActionsExecuted int       `json:"actions_executed"`
    ActionsFlagged  int       `json:"actions_flagged"`
    ActionsBlocked  int       `json:"actions_blocked"`
    RiskLevel       string    `json:"risk_level"`        // low, medium, high
    LastActivity    time.Time `json:"last_activity"`
}

func (d *Daemon) DisplayOversightStatus() {
    status := d.GetOversightStatus()

    fmt.Println(ui.SectionHeader("Control Session Oversight"))
    fmt.Printf("Mode: %s\n", ui.Highlight(status.Mode))
    fmt.Printf("Guard: %s\n", ui.StatusBadge(status.GuardConnected))
    fmt.Printf("Actions: %d executed, %d flagged, %d blocked\n",
        status.ActionsExecuted, status.ActionsFlagged, status.ActionsBlocked)
    fmt.Printf("Risk Level: %s\n", ui.RiskBadge(status.RiskLevel))
}

// Real-time action feed (optional, for supervised mode)
func (d *Daemon) ShowActionFeed() {
    for action := range d.actionStream {
        fmt.Printf("[%s] %s: %s → %s\n",
            action.Timestamp.Format("15:04:05"),
            ui.ActionType(action.Type),
            action.Target,
            ui.Verdict(action.Verdict))
    }
}
```

## Scheduled Tasks

```python
# modules/tasks/computer_control_tasks.py

@celery_app.task
def computer_control_session_cleanup():
    """Clean up stale computer control sessions and data."""
    # Run every 5 minutes
    # - Mark disconnected sessions
    # - Archive old sessions
    # - Apply retention policies to screenshots
    pass

@celery_app.task
def computer_control_pattern_analysis():
    """Analyze patterns across recent sessions."""
    # Run every hour
    # - Detect cross-session anomalies
    # - Update risk model weights
    # - Generate alerts for Auditor
    pass

@celery_app.task
def computer_control_compliance_report():
    """Generate daily compliance report for Auditor."""
    # Run daily at midnight
    # - Summarize all sessions
    # - List incidents
    # - Calculate compliance metrics
    # - Create Auditor task for review
    pass
```

## Implementation Phases

### Phase 1: Foundation (Week 1-2)
- [ ] Database schema migration
- [ ] Risk classification service
- [ ] Basic audit logging
- [ ] Session stats tracking

### Phase 2: Guard Integration (Week 3-4)
- [ ] Guard oversight service
- [ ] Pattern detector
- [ ] Real-time monitoring
- [ ] Guard MCP tools

### Phase 3: Auditor Integration (Week 5)
- [ ] Auditor MCP tools
- [ ] Compliance reporting
- [ ] Analytics integration
- [ ] Incident investigation

### Phase 4: CLI & UX (Week 6)
- [ ] CLI transparency features
- [ ] Action feed display
- [ ] Risk level indicators
- [ ] Session reports

### Phase 5: Learning & Optimization (Ongoing)
- [ ] Baseline learning
- [ ] Risk model tuning
- [ ] Pattern library expansion
- [ ] False positive reduction

## Success Metrics

| Metric | Target |
|--------|--------|
| Actions requiring human approval | < 5% |
| Guard analysis latency (async) | < 500ms |
| Guard analysis latency (sync) | < 2s |
| False positive rate | < 2% |
| Incident detection rate | > 95% |
| Compliance report accuracy | > 99% |

## Sources

- [O'Reilly: Control Planes for Autonomous AI](https://www.oreilly.com/radar/control-planes-for-autonomous-ai-why-governance-has-to-move-inside-the-system/)
- [WEF: AI Agents Safety](https://www.weforum.org/stories/2025/01/ai-agents-multi-agent-systems-safety/)
- [PWC: Validating Multi-Agent AI](https://www.pwc.com/us/en/services/audit-assurance/library/validating-multi-agent-ai-systems.html)
- [IBM: AI Agent Governance](https://www.ibm.com/think/insights/ai-agent-governance)
- [Permit.io: HITL Best Practices](https://www.permit.io/blog/human-in-the-loop-for-ai-agents-best-practices-frameworks-use-cases-and-demo)
- [OpenClaw Architecture](https://github.com/openclaw/openclaw)
- [CrowdStrike: OpenClaw Security](https://www.crowdstrike.com/en-us/blog/what-security-teams-need-to-know-about-openclaw-ai-super-agent/)
