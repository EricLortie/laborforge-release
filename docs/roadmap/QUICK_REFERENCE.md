# Agent-Driven Automation Quick Reference

A developer's guide to the agent automation roadmap.

## TL;DR

We're building a system where agents can:
1. **Execute commands** → Terminal MCP Server
2. **See screens** → Computer Use integration
3. **Fix issues** → Self-healing systems
4. **Develop code** → Claude Code integration

## Implementation Priority

| Phase | Priority | Effort | Impact |
|-------|----------|--------|--------|
| 1. Terminal MCP | **HIGH** | 2-3 weeks | Foundation for all automation |
| 2. Claude Code | HIGH | 2-3 weeks | Enables code changes |
| 3. Computer Use | MEDIUM | 3-4 weeks | Visual debugging/testing |
| 4. Self-Healing | MEDIUM | 4-6 weeks | Reduces operational burden |
| 5. Remote Exec | LOW | 2-3 weeks | Multi-environment support |
| 6. Dev Automation | LOW | 6-8 weeks | Full SDLC automation |

## Key Files to Create

### Phase 1: Terminal MCP Server

```
modules/mcp_servers/terminal/
├── server.py          # MCP tool definitions
├── policy_engine.py   # Security policy evaluation
├── audit_logger.py    # Comprehensive logging
└── executors/         # Command executors
```

### Phase 2: Claude Code Integration

```
modules/terminal/
├── session_manager.py  # Terminal session lifecycle
├── claude_code.py      # Claude Code process management
└── output_parser.py    # Parse Claude Code output
```

### Phase 3: Computer Use

```
modules/mcp_servers/computer_use/
├── server.py          # Screenshot, click, type tools
├── display.py         # Display management (Xvfb)
└── vision.py          # Claude vision integration
```

### Phase 4: Self-Healing

```
modules/health/
├── monitors/          # Health check implementations
├── incident_classifier.py
├── remediation_engine.py
└── learning_system.py
```

## Quick Starts

### Add a New Terminal Command Policy

```python
# In migration or seed
op.execute("""
    INSERT INTO terminal_policies (name, command_pattern, action, risk_level, priority)
    VALUES ('allow_my_command', '^my-safe-command', 'allow', 'safe', 900)
""")
```

### Create a Health Monitor

```python
class MyMonitor(HealthMonitor):
    name = "my_monitor"
    check_interval_seconds = 60

    async def check(self) -> HealthCheckResult:
        # Your check logic
        return HealthCheckResult(
            monitor_name=self.name,
            status=HealthStatus.HEALTHY,
            message="All good",
            metrics={"key": "value"},
            timestamp=datetime.utcnow(),
            duration_ms=100,
        )
```

### Add a Remediation Pattern

```python
INCIDENT_PATTERNS["my_issue"] = {
    "patterns": [r"my error pattern"],
    "severity": IncidentSeverity.MEDIUM,
    "strategy": RemediationStrategy.AUTO,
    "actions": ["action 1", "action 2"],
    "auto_safe": True,
}
```

## Security Checklist

- [ ] Command policies configured for all dangerous commands
- [ ] Audit logging enabled and retained
- [ ] Rate limits set appropriately
- [ ] Confirmation gates for risky operations
- [ ] Kill switch accessible
- [ ] Rollback tested for remediation steps

## Testing Strategy

### Unit Tests
```python
# Test policy evaluation
def test_dangerous_command_blocked():
    policy = PolicyEngine(mock_db, ecosystem_id=1)
    result = await policy.evaluate("rm -rf /")
    assert result.action == "deny"

# Test health monitor
def test_container_monitor():
    monitor = ContainerMonitor()
    result = await monitor.check()
    assert result.status in HealthStatus
```

### Integration Tests
```python
# Test full remediation cycle
async def test_remediation_cycle():
    # Simulate incident
    incident = IncidentClassification(...)

    # Execute remediation
    engine = RemediationEngine(terminal, db)
    result = await engine.execute_remediation(incident)

    # Verify fix
    assert result.success
```

### E2E Tests
```python
# Test agent-driven workflow
async def test_health_monitor_agent():
    # Trigger health check
    await trigger_scheduled_task("health_check")

    # Verify response
    incidents = await get_recent_incidents()
    # ...
```

## Monitoring & Observability

### Key Metrics
- `terminal.commands.executed` - Total commands run
- `terminal.commands.blocked` - Commands blocked by policy
- `health.checks.failed` - Failed health checks
- `remediation.attempts` - Remediation attempts
- `remediation.success_rate` - Success percentage

### Alerts
- Any CRITICAL health status
- Remediation failure
- Policy block rate > threshold
- Unknown incident types

## Related Documentation

| Document | Purpose |
|----------|---------|
| [AGENT_DRIVEN_AUTOMATION.md](./AGENT_DRIVEN_AUTOMATION.md) | Full roadmap |
| [PHASE1_TERMINAL_MCP.md](./PHASE1_TERMINAL_MCP.md) | Terminal server spec |
| [COMPUTER_USE_INTEGRATION.md](./COMPUTER_USE_INTEGRATION.md) | Vision automation |
| [SELF_HEALING_SYSTEMS.md](./SELF_HEALING_SYSTEMS.md) | Auto-remediation |

## Getting Help

1. **Architecture questions** → Review the full roadmap
2. **Security concerns** → Check policy engine docs
3. **Implementation details** → Phase-specific specs
4. **Contributing** → Create a branch, implement, test, PR

## Next Steps

1. Read [PHASE1_TERMINAL_MCP.md](./PHASE1_TERMINAL_MCP.md)
2. Create database migration
3. Implement Terminal MCP Server
4. Add default policies
5. Write tests
6. Create job template
7. Test with Health Monitor agent
