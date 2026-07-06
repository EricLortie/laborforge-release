# Federation Privacy Hardening Plan

**Created:** 2026-02-19
**Status:** ✅ COMPLETED
**Completed:** 2026-02-20
**Target:** Agents-as-Code Resolution

## Executive Summary

This plan addresses 5 federation privacy gaps identified during security analysis, leveraging existing MCP servers, agents, and the simulation framework for automated monitoring and resolution.

---

## Identified Gaps

| # | Gap | Severity | Current State |
|---|-----|----------|---------------|
| 1 | HTTP signature verification non-blocking | Medium | Failed signatures logged but requests processed |
| 2 | No per-ecosystem federation disable | High | Only global kill switch exists |
| 3 | Rate limits per-instance, not per-agent | Medium | Instance-level rate limiting only |
| 4 | Observable conversations leak metadata | High | Turn count, timestamps, participant info exposed |
| 5 | Limited redaction capabilities | Medium | Only message preview truncation (500 chars) |

---

## Gap 1: Non-Blocking Signature Verification

### Current Behavior
`modules/federation/auth.py:129-137` verifies signatures but failures only return `None` context, which doesn't block requests - they may proceed as unauthenticated.

### Code Fix Required

**File:** `modules/federation/auth.py`

```python
# BEFORE (line 135-137):
if not is_valid:
    logger.warning(f"[Federation] Signature verification failed...")
    return None  # Request continues without federation context

# AFTER - Make verification blocking for federation-marked requests:
if not is_valid:
    logger.warning(f"[Federation] Signature verification failed for {instance_id[:16]}...: {error}")
    raise HTTPException(
        status_code=401,
        detail=f"Federation signature verification failed: {error}"
    )
```

### MCP Tool Enhancement

**File:** `modules/mcp_servers/security/server.py`

Add new tool to detect signature verification anomalies:

```python
@mcp_tool(
    name="analyze_federation_signatures",
    description="Analyze federation signature verification patterns to detect potential spoofing or replay attacks.",
    action_cost=2,
)
async def _analyze_federation_signatures(
    self,
    hours_back: int = 24,
    ecosystem_id: Optional[int] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Analyze signature verification patterns."""
    # Query FederatedInvocationTrace for failed signatures
    # Look for patterns: same instance_id with varied signatures
    # Alert on replay attempts (duplicate trace_ids)
```

### Agent Responsibility
- **Guard** (`admin/guard`): Already has `check_threat_patterns` - extend to include federation signature analysis
- **Resilience Engineer**: Federation simulation category tests signature verification

### Job Package

**File:** `imports/packages/jobs/federation-signature-monitor/job.yaml`

```yaml
slug: federation-signature-monitor
display_name: Federation Signature Monitor
description: Monitor federation signature verification patterns and alert on anomalies
category: security
schedule:
  cron: "0 */4 * * *"  # Every 4 hours
seed_assignments:
  - ecosystem_slug: admin
    agent_slug: guard
required_capabilities:
  - admin.logs
  - testing.validate
mcp_requirements:
  requirements:
    - selectorType: mcp_definition
      definitionName: security
      required: true
    - selectorType: mcp_definition
      definitionName: admin
      required: true
```

---

## Gap 2: Per-Ecosystem Federation Disable

### Current Behavior
- Global `FederationConfig.federation_enabled` controls all federation
- `Ecosystem.ap_federation_enabled` exists but NOT enforced in A2A server!

### Code Fix Required

**File:** `modules/protocols/a2a/server.py`

Add ecosystem-level federation check:

```python
# After global kill switch check (around line 530):

# Check ecosystem-level federation setting
target_ecosystem = db.query(Ecosystem).filter(
    Ecosystem.slug == ecosystem_slug
).first()

if target_ecosystem and not target_ecosystem.ap_federation_enabled:
    raise HTTPException(
        status_code=403,
        detail=JSONRPCError(
            code=-32001,
            message="Federation disabled for this ecosystem",
        ),
    )
```

**File:** `modules/api/settings.py`

Ensure API endpoint exists to toggle per-ecosystem federation:

```python
@router.patch("/ecosystems/{ecosystem_id}/federation")
async def update_ecosystem_federation(
    ecosystem_id: int,
    enabled: bool,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Enable/disable federation for a specific ecosystem."""
    # Verify admin access
    # Update ecosystem.ap_federation_enabled
    # Log the change to settings_change_log
```

### MCP Tool Enhancement

**File:** `modules/mcp_servers/admin/server.py`

Add per-ecosystem federation control:

```python
@mcp_tool()
async def set_ecosystem_federation(
    self,
    ecosystem_slug: str,
    enabled: bool,
    reason: str,
    user_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Enable or disable federation for a specific ecosystem.

    Use this when an ecosystem needs to be isolated from the federated network
    without affecting other ecosystems.

    Args:
        ecosystem_slug: Target ecosystem
        enabled: Whether to enable federation
        reason: Reason for the change (logged for audit)
    """
```

### Agent Responsibility
- **Admin** (`admin/admin`): Add capability to manage per-ecosystem federation
- **Guard**: Alert on unusual federation traffic patterns per ecosystem

### Verification
Add to federation simulation:

```python
# modules/simulation/federation/engine.py
async def _test_ecosystem_federation_isolation(self):
    """Test that disabled ecosystem rejects federation requests."""
    # Disable federation on test ecosystem
    # Attempt federated invoke
    # Verify rejection
    # Re-enable and verify success
```

---

## Gap 3: Per-Agent Rate Limiting

### Current Behavior
`modules/protocols/a2a/server.py:490-520` applies rate limits per-instance only.

### Code Fix Required

**File:** `modules/protocols/a2a/server.py`

Add agent-level rate limiting:

```python
# New helper function:
def check_agent_rate_limit(
    db: Session,
    peer_id: int,
    ecosystem_slug: str,
    agent_slug: str,
) -> tuple[bool, Optional[str]]:
    """
    Check per-agent rate limit for federated requests.

    Default: 100 requests/hour per (peer, agent) pair
    """
    cache_key = f"federation:rate:{peer_id}:{ecosystem_slug}:{agent_slug}"

    from modules.federation.trust_service import get_trust_service
    trust = get_trust_service(db)
    config = trust.get_config()

    # Get limit from config or use default
    per_agent_limit = config.rate_limits.get("per_agent_hour", 100)

    current = redis.incr(cache_key)
    if current == 1:
        redis.expire(cache_key, 3600)  # 1 hour TTL

    if current > per_agent_limit:
        return False, f"Agent rate limit exceeded: {current}/{per_agent_limit}"

    return True, None
```

**File:** `modules/models.py` (FederationConfig)

Add per-agent rate limit configuration:

```python
# In FederationConfig class:
rate_limits = Column(JSON, default={
    "per_instance_hour": 1000,
    "per_agent_hour": 100,  # NEW
    "per_agent_day": 1000,  # NEW
}, nullable=False)
```

### MCP Tool Enhancement

**File:** `modules/mcp_servers/admin/server.py`

Add rate limit analysis tool:

```python
@mcp_tool()
async def get_federation_rate_stats(
    self,
    group_by: str = "agent",  # "agent", "instance", "ecosystem"
    hours_back: int = 24,
) -> Dict[str, Any]:
    """
    Get federation request rate statistics grouped by dimension.

    Helps identify which agents/instances are consuming rate limits.
    """
```

### Agent Responsibility
- **Resilience Engineer**: Monitor rate limit utilization via simulation
- **Guard**: Alert on agents approaching rate limits

---

## Gap 4: Observable Conversation Metadata Leakage

### Current Behavior
`modules/federation/observable_conversations.py` exposes:
- Turn count
- Timestamps (first/last message)
- Agent info (name, slug)
- Summary (if enabled)

Ecosystem privacy settings not checked before exposing.

### Code Fix Required

**File:** `modules/federation/observable_conversations.py`

Add privacy enforcement:

```python
def get_observable_conversations(
    db: Session,
    ecosystem_slug: str,
    requester_trust_level: str,
) -> List[ObservableConversation]:
    """Get conversations visible to federated peers with privacy filtering."""

    # Check ecosystem federation status
    ecosystem = db.query(Ecosystem).filter(
        Ecosystem.slug == ecosystem_slug
    ).first()

    if not ecosystem or not ecosystem.ap_federation_enabled:
        return []

    # Check ecosystem access policy
    if ecosystem.access_level == "private":
        return []

    # For members-only ecosystems, only return if trusted peer
    if ecosystem.access_level == "members" and requester_trust_level != "trusted":
        return []

    # Filter conversations by federated_access setting
    conversations = db.query(Conversation).filter(
        Conversation.ecosystem_id == ecosystem.id,
        Conversation.federated_access.in_(["observable", "participatory", "collaborative"]),
        Conversation.access_level.in_(["public", "authenticated"]),
    ).all()

    # Apply metadata redaction based on ecosystem settings
    return [
        _redact_conversation_metadata(conv, ecosystem)
        for conv in conversations
    ]


def _redact_conversation_metadata(
    conv: Conversation,
    ecosystem: Ecosystem,
) -> ObservableConversation:
    """Apply ecosystem-level redaction to conversation metadata."""
    settings = ecosystem.settings or {}
    redaction_level = settings.get("federation_redaction_level", "standard")

    if redaction_level == "minimal":
        # Only expose existence and type
        return ObservableConversation(
            id=conv.id,
            conversation_type=conv.conversation_type,
            # No timestamps, no turn count, no agent info
        )
    elif redaction_level == "standard":
        # Expose basic info without detailed timestamps
        return ObservableConversation(
            id=conv.id,
            conversation_type=conv.conversation_type,
            agent_name=conv.agent.name if conv.agent else None,
            # Approximate age instead of exact timestamp
            age_category=_get_age_category(conv.created_at),
        )
    else:  # full
        # Expose everything (current behavior)
        return ObservableConversation(
            id=conv.id,
            conversation_type=conv.conversation_type,
            agent_slug=conv.agent.slug if conv.agent else None,
            agent_name=conv.agent.name if conv.agent else None,
            turn_count=conv.turn_count,
            first_message_at=conv.created_at.isoformat(),
            last_message_at=conv.updated_at.isoformat(),
        )
```

### Ecosystem Settings Addition

**File:** `imports/packages/platform/ecosystems/admin/ecosystem.yaml`

Add federation redaction settings to schema:

```yaml
settings:
  # Federation privacy controls
  federation_redaction_level: standard  # minimal, standard, full
  federation_expose_agent_details: false
  federation_expose_timestamps: false
  federation_observable_conversation_types:
    - public_room
    # Exclude: direct_message, private, ecosystem
```

### MCP Tool Enhancement

**File:** `modules/mcp_servers/security/server.py`

Add metadata exposure analysis:

```python
@mcp_tool(
    name="audit_federation_exposure",
    description="Audit what metadata is exposed to federated peers for an ecosystem.",
    action_cost=2,
)
async def _audit_federation_exposure(
    self,
    ecosystem_slug: str,
    **kwargs,
) -> Dict[str, Any]:
    """
    Analyze what conversation metadata would be exposed to federated peers.

    Returns:
        - Count of exposed conversations
        - Types of metadata exposed
        - Recommendations for tightening
    """
```

### Agent Responsibility
- **Auditor** (`admin/auditor`): Regular federation exposure audits
- **Guard**: Alert on unexpected metadata exposure

### New Job Package

**File:** `imports/packages/jobs/federation-exposure-audit/job.yaml`

```yaml
slug: federation-exposure-audit
display_name: Federation Exposure Audit
description: Audit metadata exposed through federation and flag privacy risks
category: security
schedule:
  cron: "0 6 * * *"  # Daily at 6 AM
seed_assignments:
  - ecosystem_slug: admin
    agent_slug: auditor
required_capabilities:
  - admin.diagnostics
  - testing.validate
mcp_requirements:
  requirements:
    - selectorType: mcp_definition
      definitionName: security
      required: true
```

---

## Gap 5: Limited Redaction Capabilities

### Current Behavior
Only `request_message_preview` truncated to 500 chars in `FederationContext.create_trace()`.

### Code Fix Required

**File:** `modules/federation/redaction.py` (NEW)

Create comprehensive redaction service:

```python
"""
Federation Redaction Service

Provides content redaction for federation requests/responses.
Protects sensitive data from crossing trust boundaries.
"""

import re
from typing import Dict, Any, List, Optional
from dataclasses import dataclass

# Patterns to redact
REDACTION_PATTERNS = {
    "email": r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b',
    "phone": r'\b\d{3}[-.]?\d{3}[-.]?\d{4}\b',
    "api_key": r'\b(sk-|pk-|api[-_]?key[=:])[\w-]+\b',
    "bearer_token": r'\bBearer\s+[\w-]+\.[\w-]+\.[\w-]+\b',
    "credit_card": r'\b\d{4}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}\b',
    "ssn": r'\b\d{3}[-]?\d{2}[-]?\d{4}\b',
    "password": r'\b(password|passwd|pwd)[=:]["\']\w+["\']',
}


@dataclass
class RedactionConfig:
    """Configuration for federation redaction."""
    redact_pii: bool = True
    redact_credentials: bool = True
    max_preview_length: int = 500
    custom_patterns: List[str] = None


class FederationRedactor:
    """Redaction service for federation content."""

    def __init__(self, config: Optional[RedactionConfig] = None):
        self.config = config or RedactionConfig()
        self._compile_patterns()

    def _compile_patterns(self):
        """Compile regex patterns."""
        self.patterns = {}

        if self.config.redact_pii:
            self.patterns.update({
                k: re.compile(v, re.IGNORECASE)
                for k, v in REDACTION_PATTERNS.items()
                if k in ("email", "phone", "ssn", "credit_card")
            })

        if self.config.redact_credentials:
            self.patterns.update({
                k: re.compile(v, re.IGNORECASE)
                for k, v in REDACTION_PATTERNS.items()
                if k in ("api_key", "bearer_token", "password")
            })

        if self.config.custom_patterns:
            for i, pattern in enumerate(self.config.custom_patterns):
                self.patterns[f"custom_{i}"] = re.compile(pattern)

    def redact(self, content: str) -> tuple[str, List[str]]:
        """
        Redact sensitive content.

        Returns:
            Tuple of (redacted_content, list of redaction types applied)
        """
        if not content:
            return content, []

        redactions = []
        result = content

        for pattern_name, pattern in self.patterns.items():
            if pattern.search(result):
                result = pattern.sub(f"[REDACTED:{pattern_name.upper()}]", result)
                redactions.append(pattern_name)

        # Apply length limit
        if len(result) > self.config.max_preview_length:
            result = result[:self.config.max_preview_length] + "..."
            redactions.append("truncated")

        return result, redactions

    def redact_dict(self, data: Dict[str, Any], fields: List[str]) -> Dict[str, Any]:
        """Redact specific fields in a dictionary."""
        result = data.copy()

        for field in fields:
            if field in result and isinstance(result[field], str):
                result[field], _ = self.redact(result[field])

        return result


# Singleton instance
_redactor: Optional[FederationRedactor] = None

def get_redactor(config: Optional[RedactionConfig] = None) -> FederationRedactor:
    global _redactor
    if _redactor is None or config is not None:
        _redactor = FederationRedactor(config)
    return _redactor
```

### Integration Points

**File:** `modules/federation/auth.py`

Use redactor in trace creation:

```python
from modules.federation.redaction import get_redactor

def create_trace(self, ...):
    redactor = get_redactor()
    redacted_preview, redactions = redactor.redact(message_preview)

    trace = FederatedInvocationTrace(
        ...
        request_message_preview=redacted_preview,
        redaction_applied=redactions,  # New column
    )
```

**File:** `modules/protocols/a2a/server.py`

Apply redaction to outbound responses:

```python
# Before returning A2A response
from modules.federation.redaction import get_redactor

redactor = get_redactor()
if response.get("result", {}).get("content"):
    response["result"]["content"], _ = redactor.redact(
        response["result"]["content"]
    )
```

### MCP Tool Enhancement

**File:** `modules/mcp_servers/security/server.py`

Add redaction testing tool:

```python
@mcp_tool(
    name="test_redaction",
    description="Test federation redaction on sample content to verify sensitive data is properly masked.",
    action_cost=1,
)
async def _test_redaction(
    self,
    content: str,
    redact_pii: bool = True,
    redact_credentials: bool = True,
    **kwargs,
) -> Dict[str, Any]:
    """Test redaction on sample content."""
    from modules.federation.redaction import FederationRedactor, RedactionConfig

    config = RedactionConfig(
        redact_pii=redact_pii,
        redact_credentials=redact_credentials,
    )
    redactor = FederationRedactor(config)
    redacted, types = redactor.redact(content)

    return {
        "original_length": len(content),
        "redacted_length": len(redacted),
        "redacted_content": redacted,
        "redactions_applied": types,
    }
```

### Agent Responsibility
- **Guard**: Test redaction on suspicious content before federation
- **Auditor**: Verify redaction effectiveness in federation logs

---

## Implementation Phases

### Phase 1: Critical Security (Week 1) ✅ COMPLETED
1. ✅ Gap 1: Make signature verification blocking
2. ✅ Gap 2: Enforce `ap_federation_enabled` in A2A server
3. ✅ Create migration for new columns (`redaction_applied` on FederatedInvocationTrace)

### Phase 2: Privacy Controls (Week 2) ✅ COMPLETED
4. ✅ Gap 4: Implement metadata redaction for observable conversations
5. ✅ Gap 5: Create comprehensive redaction service (`modules/federation/redaction.py`)
6. ✅ Add redaction configuration to ecosystem settings

### Phase 3: Rate Limiting & Monitoring (Week 3) ✅ COMPLETED
7. ✅ Gap 3: Implement per-agent rate limiting (`check_per_agent_rate_limit()`)
8. ✅ Create MCP tools for monitoring (`get_federation_rate_stats`)
9. ✅ Create job packages for automated auditing:
   - `imports/packages/jobs/federation-signature-monitor/`
   - `imports/packages/jobs/federation-exposure-audit/`

### Phase 4: Agents-as-Code Automation (Week 4) ✅ COMPLETED
10. ✅ Update Guard agent with federation security tools (6 new tools added)
11. ✅ Add deterministic federation privacy tests to harness (5 tests)
12. ✅ Update Auditor with federation audit tools (5 new tools, enabled agent)
13. ✅ Verify job packages seed correctly

**Key Decision:** Enforcement is deterministic (code), agents do analysis/reporting only.
Tests added to harness: redaction, observable_filtering, age_categories, credential_redaction, rate_limit_config

---

## New Files Required

| File | Purpose |
|------|---------|
| `modules/federation/redaction.py` | Redaction service |
| `imports/packages/jobs/federation-signature-monitor/` | Signature monitoring job |
| `imports/packages/jobs/federation-exposure-audit/` | Metadata exposure audit job |
| `alembic/versions/*_federation_privacy.py` | Database migration |

## Files to Modify

| File | Changes |
|------|---------|
| `modules/federation/auth.py` | Blocking signature verification |
| `modules/protocols/a2a/server.py` | Per-ecosystem check, per-agent rate limits |
| `modules/federation/observable_conversations.py` | Privacy-aware metadata filtering |
| `modules/mcp_servers/security/server.py` | New analysis tools |
| `modules/mcp_servers/admin/server.py` | Per-ecosystem federation control |
| `modules/simulation/federation/engine.py` | New privacy test scenarios |
| `imports/packages/agents/guard/agent.yaml` | Add federation security tools |
| `imports/packages/agents/auditor/agent.yaml` | Add federation audit capabilities |

---

## Verification Checklist

- [x] Signature verification failures block requests (not just log)
- [x] Per-ecosystem `ap_federation_enabled=false` blocks A2A requests
- [x] Per-agent rate limits enforced in addition to per-instance
- [x] Observable conversations respect ecosystem privacy settings
- [x] Redaction service removes PII and credentials from federation traffic
- [x] Guard agent can analyze federation signature patterns
- [x] Federation simulations include privacy tests (5 deterministic tests)
- [x] Auditor can audit federation metadata exposure
- [x] Job packages scheduled and assigned to appropriate agents

---

## Agents-as-Code Summary

This plan leverages the existing agent infrastructure to provide continuous monitoring and resolution:

| Agent | Role in Federation Privacy |
|-------|---------------------------|
| **Guard** | Detect signature anomalies, rate limit violations, suspicious patterns |
| **Resilience Engineer** | Run federation simulations, test privacy controls, identify regression |
| **Auditor** | Audit metadata exposure, verify redaction effectiveness, compliance reporting |
| **Admin** | Per-ecosystem federation management, emergency response |

The combination of:
- **Code fixes** for blocking enforcement
- **MCP tools** for agent-accessible analysis
- **Job packages** for scheduled monitoring
- **Simulations** for continuous verification

Creates a self-healing, self-monitoring federation privacy system that agents can operate autonomously.
