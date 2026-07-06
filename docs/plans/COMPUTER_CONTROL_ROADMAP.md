# Computer Control Feature Roadmap

> Comprehensive roadmap for evolving LaborForge's computer control capabilities from MVP to enterprise-ready, based on industry research and best practices.

## Current State Analysis

### What We Have
- **Session Management**: WebSocket-based CLI ↔ API connection
- **Screenshot Capture**: Full-screen PNG via pure Go implementation
- **Basic Actions**: click, type, key, scroll, mouse_move
- **Permission Config**: Mode (per_action, auto_approve, supervised), blocked regions placeholder
- **MCP Integration**: 5 tools discoverable by agents
- **Auto-lifecycle**: Control daemon starts/stops with `lf start`/`lf stop`

### What's Missing (Critical Gaps)
1. **No screenshot storage** - Screenshots are transient, returned directly to agent
2. **No audit logging** - Actions are not persisted for compliance review
3. **No PII detection** - Sensitive content (passwords, SSNs, cards) captured unprotected
4. **No human-in-the-loop** - Permission modes exist but approval workflow not implemented
5. **No session timeout** - Sessions can persist indefinitely
6. **No cleanup** - Disconnected sessions never purged
7. **No prompt injection defense** - Agents can be manipulated via screen content

---

## Phase 1: Security Hardening (Critical)

### 1.1 Prompt Injection Defense
**Risk**: Screen content could contain adversarial instructions that manipulate agent behavior.

**Implementation**:
```
modules/services/computer_control/
├── screenshot_sanitizer.py      # Pre-return content analysis
├── action_validator.py          # Command validation before execution
└── guardrails.py               # Behavioral constraints
```

**Features**:
- [ ] Pre-flight screenshot analysis for embedded instructions
- [ ] OCR scanning for suspicious text patterns (e.g., "ignore previous instructions")
- [ ] Action sandboxing - validate coordinates are within allowed regions
- [ ] Command blocklist - prevent dangerous key combinations (Alt+F4, Ctrl+Alt+Del)
- [ ] Rate limiting per action type

**References**:
- [OpenAI Prompt Injection Guide](https://openai.com/index/prompt-injections/)
- [NVIDIA Semantic Prompt Injection Research](https://developer.nvidia.com/blog/securing-agentic-ai-how-semantic-prompt-injections-bypass-ai-guardrails/)
- [Trail of Bits: Prompt Injection to RCE](https://blog.trailofbits.com/2025/10/22/prompt-injection-to-rce-in-ai-agents/)

### 1.2 Blocked Regions & PII Masking
**Risk**: Screenshots may capture sensitive information (passwords, banking, medical records).

**Implementation**:
```
cli/internal/tools/computercontrol/
├── pii_detector.go              # Local PII detection
├── region_blocker.go            # Apply blocked regions
└── screenshot_sanitizer.go      # Mask sensitive content
```

**Features**:
- [ ] Static blocked regions (user-configurable areas that are always masked)
- [ ] Dynamic PII detection using local regex patterns:
  - Credit card numbers (Luhn validation)
  - SSN patterns
  - Email addresses in password fields
  - Common password field indicators
- [ ] Window title scanning - auto-block sensitive applications (1Password, banking apps)
- [ ] OCR-based sensitive content detection (runs locally, never sent to server)
- [ ] Configurable masking style (black box, blur, pixelate)

**References**:
- [Strac Image Redaction](https://www.strac.io/blog/image-redaction)
- [Pimloc Secure Redact](https://www.pimloc.com/platform)
- [Privacy-Aware Visual Content Research](https://arxiv.org/html/2509.13051v2)

### 1.3 Zero-Trust Session Security
**Risk**: Session tokens could be stolen or replayed.

**Features**:
- [ ] Session tokens with cryptographic signatures
- [ ] Token rotation every 24 hours (or configurable)
- [ ] Session binding to client fingerprint (hostname + display + user)
- [ ] Ecosystem-scoped sessions (session only valid for originating ecosystem)
- [ ] IP allowlisting option
- [ ] Session invalidation API

**References**:
- [Rippling Agentic AI Security](https://www.rippling.com/blog/agentic-ai-security)
- [IBM Agentic AI Security Guide](https://www.ibm.com/think/insights/agentic-ai-security)

---

## Phase 2: Audit & Compliance (High Priority)

### 2.1 Comprehensive Audit Logging
**Requirement**: SOC2, GDPR, HIPAA require full audit trails for automated actions.

**Database Schema**:
```sql
CREATE TABLE computer_control_audit_log (
    id SERIAL PRIMARY KEY,
    session_id UUID NOT NULL,
    action_id UUID NOT NULL,
    ecosystem_id INT NOT NULL,
    agent_id INT,
    conversation_id INT,
    action_type VARCHAR(50) NOT NULL,      -- screenshot, click, type, etc.
    action_params JSONB,                    -- Sanitized parameters (no PII)
    coordinates POINT,                      -- For click/move actions
    result_status VARCHAR(20),              -- success, failed, denied
    error_message TEXT,
    executed_at TIMESTAMP NOT NULL,
    client_hostname VARCHAR(255),
    approval_status VARCHAR(20),            -- auto_approved, user_approved, denied
    approval_user_id INT,
    approval_at TIMESTAMP,
    -- For screenshot actions
    screenshot_id UUID,                     -- Reference to stored screenshot
    screenshot_hash VARCHAR(64),            -- SHA-256 for integrity
    -- Compliance metadata
    data_classification VARCHAR(50),        -- public, internal, confidential
    retention_policy VARCHAR(50),           -- 30_days, 90_days, 1_year
    deletion_scheduled_at TIMESTAMP
);
```

**Features**:
- [ ] Log every action request (before execution)
- [ ] Log every action result (after execution)
- [ ] Include requesting agent and conversation context
- [ ] Sanitize logged parameters (mask typed passwords)
- [ ] Immutable audit records (no UPDATE/DELETE)
- [ ] Export API for compliance reporting

**References**:
- [SOC2 for AI Companies Guide](https://trycomp.ai/soc-2-for-ai-companies)
- [AI Controls in SOC2 Reports](https://www.mossadams.com/articles/2025/12/ai-controls-for-soc-2-reports)
- [MindStudio AI Agent Compliance](https://www.mindstudio.ai/blog/ai-agent-compliance)

### 2.2 Screenshot Storage & Lifecycle
**Requirement**: Screenshots may need retention for audit, training, or debugging.

**Storage Architecture**:
```
modules/services/computer_control/
├── screenshot_storage.py        # Storage abstraction
├── retention_policy.py          # Lifecycle management
└── secure_deletion.py           # Cryptographic deletion
```

**Features**:
- [ ] Configurable storage backend (local filesystem, S3, GCS)
- [ ] Encryption at rest (AES-256)
- [ ] Retention policies:
  - Default: 24 hours
  - Audit mode: 90 days
  - Training mode: Until manual deletion
  - GDPR mode: 30 days + user deletion rights
- [ ] Automatic deletion job (Celery beat task)
- [ ] Deletion verification (cryptographic shredding)
- [ ] Storage quotas per ecosystem
- [ ] Screenshot tagging for retrieval (agent, conversation, timestamp)

**References**:
- [Data Retention Policies in AI Era](https://gimmal.com/data-retention-policies-in-the-ai-era-whats-changing/)
- [AI Data Retention GDPR Guide](https://www.profilebakery.com/en/know-how/ai-data-retention-explained-rules-best-practices-pitfalls/)
- [Microsoft AI Security Updates](https://helloitsliam.com/2025/12/02/whats-new-this-month-in-microsoft-ai-security-november-2025/)

### 2.3 Action Replay & Forensics
**Use Case**: Debug agent behavior, investigate incidents, training data generation.

**Features**:
- [ ] Session recording (store action sequence with timing)
- [ ] Playback API (replay actions without screenshots)
- [ ] Visual playback (reconstruct session from screenshots)
- [ ] Export session as video (for human review)
- [ ] Annotation API (mark actions as correct/incorrect for training)

---

## Phase 3: Human-in-the-Loop (High Priority)

### 3.1 Approval Workflow Engine
**Requirement**: High-risk actions should require explicit human approval.

**Implementation**:
```
modules/services/computer_control/
├── approval_workflow.py         # Approval state machine
├── approval_policies.py         # Policy definitions
└── notification_service.py      # Alert users for pending approvals
```

**Approval Modes**:
| Mode | Description | Use Case |
|------|-------------|----------|
| `auto_approve` | All actions executed immediately | Trusted automation |
| `supervised` | Actions shown to user, executed if no objection within timeout | Semi-automated |
| `per_action` | Every action requires explicit approval | High-security |
| `escalating` | Auto-approve screenshots, require approval for inputs | Balanced |
| `batch` | Collect actions, approve as group | Workflow review |

**Features**:
- [ ] Approval request via WebSocket push to CLI
- [ ] Mobile/web approval interface
- [ ] Approval timeout (configurable, default 60s)
- [ ] Approval delegation (allow another user to approve)
- [ ] Bulk approval for action sequences
- [ ] Approval policies based on:
  - Action type (screenshots vs. typing)
  - Target window/application
  - Text content (passwords require approval)
  - Time of day
  - Risk score

**References**:
- [Microsoft Human-in-the-Loop Workflows](https://learn.microsoft.com/en-us/agent-framework/workflows/human-in-the-loop)
- [Permit.io HITL Best Practices](https://www.permit.io/blog/human-in-the-loop-for-ai-agents-best-practices-frameworks-use-cases-and-demo)
- [Amazon Bedrock HITL Implementation](https://aws.amazon.com/blogs/machine-learning/implement-human-in-the-loop-confirmation-with-amazon-bedrock-agents/)

### 3.2 Return-of-Control Pattern
**Use Case**: Agent prepares action, user modifies before execution.

**Features**:
- [ ] Agent proposes action with parameters
- [ ] User sees proposed action in CLI/UI
- [ ] User can modify (adjust coordinates, change text)
- [ ] Modified action executed and logged
- [ ] Learning: Agent observes corrections for improvement

**References**:
- [Zapier HITL Patterns](https://zapier.com/blog/human-in-the-loop/)
- [Orkes HITL Walkthrough](https://orkes.io/blog/human-in-the-loop/)

---

## Phase 4: Session Management (Medium Priority)

### 4.1 Robust Session Lifecycle
**Current Gap**: No timeout, no reconnection, no cleanup.

**Features**:
- [ ] Session idle timeout (default 30 minutes)
- [ ] Session absolute timeout (default 8 hours)
- [ ] Heartbeat mechanism (every 30s)
- [ ] Graceful disconnection handling
- [ ] Automatic reconnection with session resumption
- [ ] Session state persistence (survive API restart)
- [ ] Multi-session per user (multiple machines)
- [ ] Session priority (prefer certain sessions)

**References**:
- [Microsoft RDP Session Management](https://learn.microsoft.com/en-us/previous-versions/windows/it-pro/windows-server-2008-R2-and-2008/cc754272(v=ws.11))
- [RDP Session Timeout Configuration](https://woshub.com/remote-desktop-session-time-limit/)

### 4.2 Session Cleanup Service
```python
# modules/tasks/computer_control_tasks.py
@celery_app.task
def cleanup_stale_sessions():
    """Run every 5 minutes to clean up disconnected sessions."""
    # Mark sessions as disconnected if no heartbeat for 2 minutes
    # Archive sessions disconnected for more than 1 hour
    # Delete session data after retention period
```

**Features**:
- [ ] Automatic session status updates
- [ ] Stale session archival
- [ ] Session data cleanup (screenshots, logs)
- [ ] Notification on unexpected disconnection

---

## Phase 5: Advanced Capabilities (Future)

### 5.1 Visual Verification & OCR
**Use Case**: Agent needs to verify UI state before/after actions.

**Features**:
- [ ] Built-in OCR for text extraction
- [ ] Element detection (buttons, text fields, checkboxes)
- [ ] Visual assertion API ("verify text X is visible")
- [ ] Screenshot diffing (detect changes)
- [ ] Wait-for-element patterns

### 5.2 Application Awareness
**Use Case**: Context-aware actions based on active application.

**Features**:
- [ ] Active window detection
- [ ] Application-specific action templates
- [ ] Accessibility tree integration (Windows UI Automation, macOS Accessibility)
- [ ] Semantic element targeting ("click the Submit button")

### 5.3 Multi-Monitor Support
**Current Gap**: Only primary display captured.

**Features**:
- [ ] Multi-monitor enumeration
- [ ] Per-monitor screenshots
- [ ] Coordinate translation across monitors
- [ ] Monitor selection API

### 5.4 Mobile Device Support
**Future**: Extend to mobile device control.

**Features**:
- [ ] Android via ADB
- [ ] iOS via Xcode instruments
- [ ] Cross-platform action abstraction

### 5.5 Recording & Playback for Training
**Use Case**: Generate training data from human demonstrations.

**Features**:
- [ ] Record human actions with screenshots
- [ ] Export as training dataset
- [ ] Annotation interface (label actions, mark errors)
- [ ] Import training data for agent fine-tuning

---

## Phase 6: Enterprise Features

### 6.1 Policy Engine
**Requirement**: Enterprise IT needs centralized control over computer use capabilities.

**Features**:
- [ ] Centralized policy management
- [ ] Role-based access control for computer control
- [ ] Department/team-level policies
- [ ] Time-based restrictions (business hours only)
- [ ] Application blocklists/allowlists
- [ ] Geo-restrictions

### 6.2 SSO & Enterprise Identity
**Features**:
- [ ] SAML/OIDC integration for CLI authentication
- [ ] Session binding to enterprise identity
- [ ] MFA requirement for high-risk actions
- [ ] Enterprise audit integration (SIEM)

### 6.3 Compliance Reporting
**Features**:
- [ ] SOC2 evidence collection automation
- [ ] GDPR data subject access requests
- [ ] HIPAA audit trail reports
- [ ] Custom compliance report builder

**References**:
- [Comp AI SOC2 Evidence Collection](https://censinet.com/perspectives/ai-powered-soc-2-evidence-collection-explained)
- [Colorado AI Act Requirements](https://trycomp.ai/soc-2-compliance-requirements)

---

## Implementation Priority Matrix

| Phase | Feature | Effort | Impact | Priority |
|-------|---------|--------|--------|----------|
| 1.1 | Prompt Injection Defense | High | Critical | P0 |
| 1.2 | PII Masking | Medium | Critical | P0 |
| 1.3 | Session Security | Medium | High | P1 |
| 2.1 | Audit Logging | Medium | Critical | P0 |
| 2.2 | Screenshot Storage | High | High | P1 |
| 3.1 | Approval Workflow | High | Critical | P0 |
| 4.1 | Session Lifecycle | Medium | Medium | P2 |
| 4.2 | Cleanup Service | Low | Medium | P2 |
| 5.1 | Visual Verification | High | Medium | P3 |
| 5.2 | Application Awareness | Very High | Medium | P3 |
| 6.1 | Policy Engine | High | High (Enterprise) | P2 |

---

## Risk Assessment

### Security Risks
| Risk | Current State | Mitigation |
|------|--------------|------------|
| Prompt injection via screen | None | Phase 1.1 |
| PII exposure | None | Phase 1.2 |
| Session hijacking | Basic | Phase 1.3 |
| Unauthorized access | Ecosystem-scoped | Phase 6.1 |

### Compliance Risks
| Regulation | Current State | Mitigation |
|------------|--------------|------------|
| SOC2 | No audit trail | Phase 2.1 |
| GDPR | No data lifecycle | Phase 2.2 |
| HIPAA | No access controls | Phase 2.1, 6.1 |

### Operational Risks
| Risk | Current State | Mitigation |
|------|--------------|------------|
| Session leaks | No cleanup | Phase 4.2 |
| Storage exhaustion | No retention | Phase 2.2 |
| Agent manipulation | No guardrails | Phase 1.1 |

---

## Research Sources

### Security & Prompt Injection
- [Prompt Security: Claude Computer Use Risks](https://prompt.security/blog/claude-computer-use-a-ticking-time-bomb)
- [Check Point: Claude Code Vulnerabilities](https://research.checkpoint.com/2026/rce-and-api-token-exfiltration-through-claude-code-project-files-cve-2025-59536/)
- [Lakera: Indirect Prompt Injection](https://www.lakera.ai/blog/indirect-prompt-injection)
- [Obsidian Security: Prompt Injection 2025](https://www.obsidiansecurity.com/blog/prompt-injection)
- [OWASP Agentic AI Top 10](https://genai.owasp.org/2025/12/09/owasp-genai-security-project-releases-top-10-risks-and-mitigations-for-agentic-ai-security/)

### Enterprise AI Security
- [Obsidian: AI Agent Security Risks](https://www.obsidiansecurity.com/blog/ai-agent-security-risks)
- [Federal Register: AI Agent Security RFI](https://www.federalregister.gov/documents/2026/01/08/2026-00206/request-for-information-regarding-security-considerations-for-artificial-intelligence-agents)
- [ISACA: Agentic AI Defender](https://www.isaca.org/resources/news-and-trends/isaca-now-blog/2025/the-rise-of-the-agentic-ai-defender)

### Human-in-the-Loop
- [Stack AI: Agentic Workflow Architectures 2026](https://www.stack-ai.com/blog/the-2026-guide-to-agentic-workflow-architectures)
- [Beetroot: HITL Meets Agentic AI](https://beetroot.co/ai-ml/human-in-the-loop-meets-agentic-ai-building-trust-and-control-in-automated-workflows/)
- [Svitla: Agentic AI Trends 2025](https://svitla.com/blog/agentic-ai-trends-2025/)

### Compliance
- [VerifyWise: Data Retention Policies for AI](https://verifywise.ai/lexicon/data-retention-policies-for-ai)
- [Iron Mountain: Retention, Privacy, Security](https://resources.ironmountain.com/whitepapers/r/retention-privacy-and-security-keys-to-ai-success)

---

## Version History

| Version | Date | Changes |
|---------|------|---------|
| 0.1 | 2026-02-27 | Initial roadmap based on MVP analysis |
