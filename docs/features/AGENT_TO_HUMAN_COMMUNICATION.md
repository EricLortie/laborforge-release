# Agent-to-Human Communication Pattern

**Version**: 1.1.0  
**Last Updated**: 2025-11-12  
**Status**: Production

---

## Overview

LaborForge agents can proactively communicate with human users through a structured two-step workflow:

1. **User Discovery** (`find_user` tool) - Locate the correct person to contact
2. **Human Contact** (`contact_human` tool) - Send a message with notification

This pattern enables agents to:
- Escalate critical issues to administrators
- Request approval for sensitive actions
- Share proactive insights and recommendations
- Check in with users about ongoing work
- Deliver notifications about important events

---

## Architecture

### Components

#### 1. User Lookup System (`modules/tools/user_lookup_tools.py`)

Provides structured user discovery within ecosystem boundaries:

```python
class UserLookupTools:
    def find_user(search_type, search_value, return_all) -> Dict[str, Any]
    def list_ecosystem_members(role_filter, active_only) -> Dict[str, Any]
    def get_user_profile(user_id) -> Dict[str, Any]
```

**Search Types**:
- `role` - Find by ecosystem role (owner, admin, member)
- `email` - Exact email address match
- `name` - Fuzzy search across first name, last name, and email
- `id` - Direct user ID lookup
- `any` - Search across all fields

**Access Control**:
- **System agents** (Admin, Summarizer, etc.): Can search across ALL ecosystems platform-wide
- **Ecosystem agents** (regular agents): Can only search within their own ecosystem
- Multi-tenant isolation enforced for non-system agents
- Only active ecosystem members are returned by default
- Role prioritization: owner > admin > member

#### 2. Human Contact System (`modules/tools/human_contact_tools.py`)

Handles message delivery and notification:

```python
class HumanContactTools:
    def contact_human(
        user_identifier,  # User ID (preferred) or email
        message,          # Message content
        agent_id,         # Sending agent
        subject,          # Notification title
        priority,         # "low", "normal", "high", "critical"
        requires_response,# Explicit response needed?
        ...
    ) -> Dict[str, Any]
```

**Actions Performed**:
1. Resolves user from identifier
2. Creates or retrieves conversation between agent and user
3. Adds agent message to conversation
4. Sends in-app notification to user
5. Returns conversation and notification IDs

**Notification Channels**:
- In-app notification (always)
- WebSocket push (if user is online)
- Email notification (configurable per user)

---

## Standard Workflow

### Step 1: Find the User

Use `find_user` to locate the correct person:

```python
# Find ecosystem administrator
result = find_user(
    search_type="role",
    search_value="admin"
)

if result["success"]:
    user_id = result["user_id"]
    user_email = result["email"]
    user_role = result["role"]
```

### Step 2: Contact the User

Use `contact_human` with the user_id from Step 1:

```python
result = contact_human(
    user_identifier=user_id,  # From find_user
    message="I detected 3 failed security scans in the last hour...",
    subject="Security Alert",
    priority="high",
    requires_response=True
)

if result["success"]:
    conversation_id = result["conversation_id"]
    notification_id = result["notification_id"]
```

### Step 3: User Receives Notification

User sees:
- In-app notification with action button
- Click opens conversation with agent
- User can reply directly in the conversation
- Agent receives reply in real-time

---

## Use Cases

### 1. Critical Escalation

```python
# Scenario: Agent detects system failure

# Step 1: Find administrator
admin = find_user(search_type="role", search_value="admin")

# Step 2: Alert them immediately
contact_human(
    user_identifier=admin["user_id"],
    message=(
        "CRITICAL: Database connection pool exhausted!\n\n"
        "Current Metrics:\n"
        "- Active connections: 100/100 (MAX)\n"
        "- Queued requests: 247\n"
        "- Error rate: 85% (last 5 min)\n\n"
        "Recommended Actions:\n"
        "1. Scale database connections immediately\n"
        "2. Review slow queries\n"
        "3. Check for connection leaks\n\n"
        "I've attached a full report to this message."
    ),
    subject="🚨 CRITICAL: Database Pool Exhausted",
    priority="critical",
    requires_response=True,
    action_buttons=[
        {"label": "View Report", "action": "navigate", "url": "/reports/db-pool-alert"},
        {"label": "Scale Database", "action": "navigate", "url": "/admin/database"}
    ]
)
```

### 2. Approval Request

```python
# Scenario: Agent wants to modify system configuration

# Step 1: Find creator (the person who created this agent)
creator = find_user(search_type="role", search_value="creator")

# Step 2: Request approval
contact_human(
    user_identifier=creator["user_id"],
    message=(
        "I've completed analysis of model performance over the last week.\n\n"
        "Current Model: gpt-3.5-turbo\n"
        "- Average response time: 3.2s\n"
        "- Cost per 1k requests: $0.42\n"
        "- Quality score: 7.1/10\n\n"
        "Recommended Upgrade: gpt-4\n"
        "- Predicted response time: 2.1s (-34%)\n"
        "- Cost per 1k requests: $1.20 (+186%)\n"
        "- Quality score: 9.3/10 (+31%)\n\n"
        "May I proceed with the model upgrade? The quality improvement "
        "justifies the increased cost based on our premium tier pricing."
    ),
    subject="Model Upgrade Request",
    priority="normal",
    requires_response=True
)
```

### 3. Proactive Insight Sharing

```python
# Scenario: Agent discovers optimization opportunity

# Step 1: Find relevant stakeholders
admins = find_user(
    search_type="role",
    search_value="admin",
    return_all=True  # Get all admins
)

# Step 2: Share insights with each
for admin in admins["users"]:
    contact_human(
        user_identifier=admin["user_id"],
        message=(
            "Weekly Analysis Complete 📊\n\n"
            "I've processed 1,247 documents this week and identified "
            "some interesting patterns:\n\n"
            "Top Topics:\n"
            "- API documentation (42% of queries)\n"
            "- Deployment guides (28%)\n"
            "- Troubleshooting (18%)\n\n"
            "Opportunities:\n"
            "1. 5 knowledge gaps in API docs (I can fill these)\n"
            "2. 3 outdated deployment guides (need updates)\n"
            "3. Common troubleshooting patterns (can be automated)\n\n"
            "Would you like me to create a detailed report or start "
            "addressing these gaps?"
        ),
        subject="Weekly Insights: Documentation Analysis",
        priority="low",
        requires_response=False
    )
```

### 4. Status Update / Check-in

```python
# Scenario: Long-running task completion

# Step 1: Find the user who requested this
result = find_user(search_type="id", search_value="42")

# Step 2: Update them on completion
contact_human(
    user_identifier=result["user_id"],
    message=(
        "Your data migration task is complete! ✓\n\n"
        "Summary:\n"
        "- Total records processed: 145,832\n"
        "- Successful: 145,789 (99.97%)\n"
        "- Failed: 43 (0.03%)\n"
        "- Duration: 2h 14m\n\n"
        "Failed Records:\n"
        "I've saved a detailed report of the 43 failed records. "
        "Most failures were due to missing foreign key references in "
        "the source database.\n\n"
        "Next Steps:\n"
        "- Review failed records report\n"
        "- Run data validation checks\n"
        "- Deploy to production when ready"
    ),
    subject="Data Migration Complete",
    priority="normal",
    requires_response=False
)
```

---

## Best Practices

### 1. Always Use find_user First

❌ **DON'T** hardcode user identifiers:
```python
# Bad: Ambiguous and unreliable
contact_human(user_identifier="superadmin", ...)
```

✅ **DO** use find_user to get the correct user_id:
```python
# Good: Explicit and reliable
admin = find_user(search_type="role", search_value="admin")
contact_human(user_identifier=admin["user_id"], ...)
```

### 2. Be Specific and Actionable

✅ **DO** provide context, data, and clear next steps:
```python
message=(
    "Issue: Database backup failed\n"
    "Time: 2025-11-12 03:00 UTC\n"
    "Error: Disk space insufficient\n"
    "Current Usage: 95% (450GB/500GB)\n\n"
    "Recommended Actions:\n"
    "1. Expand storage by 200GB\n"
    "2. Clean up old backups (>30 days)\n"
    "3. Enable backup compression\n\n"
    "I can execute actions 2 and 3 if you approve."
)
```

❌ **DON'T** be vague or generic:
```python
message="Something went wrong with the backup. Please check."
```

### 3. Use Appropriate Priority Levels

- **`critical`**: System down, security breach, data loss
- **`high`**: Major functionality blocked, urgent user issue
- **normal**: Important updates, approval requests
- **`low`**: Proactive insights, weekly reports, check-ins

### 4. Set requires_response Correctly

✅ **Use `requires_response=True`** when you need input:
- Approval requests
- Clarification questions
- Decision points
- Critical escalations

✅ **Use `requires_response=False`** for informational updates:
- Status updates
- Weekly reports
- Proactive insights
- FYI notifications

### 5. Provide Action Buttons

Make it easy for users to take action:

```python
action_buttons=[
    {"label": "View Report", "action": "navigate", "url": "/reports/123"},
    {"label": "Approve", "action": "api_call", "endpoint": "/api/approve/123"},
    {"label": "Reject", "action": "api_call", "endpoint": "/api/reject/123"}
]
```

---

## Access Control & Multi-Tenancy

### System Agents vs. Ecosystem Agents

LaborForge enforces different access control rules based on agent type:

#### **System Agents** (Platform-Wide Access)
- **Who**: Admin, Summarizer, Robopsychologist (agents with `is_platform_agent=true`)
- **Access**: Can search and contact users across ALL ecosystems
- **Use Case**: Platform administration, cross-ecosystem monitoring, system-level escalations

**Example - System Agent**:
```python
# Admin agent (system agent) can find users in ANY ecosystem
admin_result = find_user(search_type="role", search_value="admin")
# Returns admins from ALL ecosystems, not just one

# Can contact users in any ecosystem
contact_human(
    user_identifier=admin_result["user_id"],
    message="Platform-wide security update...",
    priority="high"
)
```

#### **Ecosystem Agents** (Scoped Access)
- **Who**: All regular agents created within an ecosystem
- **Access**: Can ONLY search and contact users within their own ecosystem
- **Use Case**: Normal agent operations, ecosystem-specific tasks, user interactions

**Example - Ecosystem Agent**:
```python
# Regular agent in "The Lofts" ecosystem
# Can only find users who are members of "The Lofts"
admin_result = find_user(search_type="role", search_value="admin")
# Returns ONLY admins from "The Lofts" ecosystem

# Cannot contact users outside their ecosystem
contact_human(user_identifier=admin_result["user_id"], ...)
# ✅ Works if user is in "The Lofts"
# ❌ Fails if user is only in "Admin" or another ecosystem
```

### Multi-Tenancy Enforcement

**Database Level**:
- All queries include ecosystem filter for non-system agents
- Active membership verification (`UserEcosystemMembership.is_active=True`)
- System agents bypass ecosystem filter but still respect active status

**Automatic Detection**:
- Tools automatically check if calling agent is a system agent
- No special configuration needed - works transparently
- Logged for audit: `"System agent search (platform-wide)"` vs. `"Ecosystem agent search (ecosystem 3)"`

**Response Format**:
```json
{
  "success": true,
  "platform_wide": true,    // ← Only true for system agents
  "ecosystem_id": null,     // ← null for platform-wide, ID for scoped
  "count": 42,
  "members": [...]
}
```

### Security Implications

✅ **Safe Cross-Ecosystem Operations**:
- System agents can coordinate across ecosystems for monitoring
- Platform administrators can be notified from any ecosystem
- System-level escalations can reach appropriate staff

✅ **Tenant Isolation**:
- Regular agents cannot discover users in other ecosystems
- User privacy protected across tenant boundaries
- Prevents accidental cross-tenant communication

❌ **Potential Risks** (Mitigated):
- System agents must be carefully configured (not user-editable)
- System agent credentials should be audited
- Platform-wide searches logged for compliance

---

## Agent Instructions Template

When configuring agents, include this in their instructions:

```yaml
instructions: |
  **CONTACTING HUMANS:**
  
  When you need to contact a human user:
  
  1. Use `find_user` to locate the correct person:
     - For administrators: find_user(search_type="role", search_value="admin")
     - For specific people: find_user(search_type="email", search_value="user@example.com")
     - For creators: find_user(search_type="role", search_value="creator")
  
  2. Use `contact_human` with the user_id from step 1:
     - Craft a clear, actionable message
     - Set appropriate priority level
     - Use requires_response=True if you need a reply
  
  3. Report success:
     - Confirm message was sent
     - Note conversation_id for follow-up
     - Update your memory if relevant
  
  Example workflow:
  ```
  admin = find_user(search_type="role", search_value="admin")
  result = contact_human(
      user_identifier=admin["user_id"],
      message="Your attention is needed...",
      subject="Important Update",
      priority="normal"
  )
  save_agent_memory(
      content=f"Contacted admin about X. Conversation ID: {result['conversation_id']}"
  )
  ```
```

---

## Security & Privacy

### Ecosystem Isolation

All user lookups are scoped to the agent's ecosystem:
- Agents cannot find users in other ecosystems
- `find_user` enforces multi-tenant isolation
- Cross-ecosystem communication is not supported

### Role-Based Access

Users are prioritized by role:
1. **Owner** - Full ecosystem control
2. **Admin** - Administrative privileges
3. **Member** - Standard access

When searching by "role=admin", owners are included and prioritized.

### Audit Trail

All agent-to-human communications are logged:
- Conversation records in database
- Message history preserved
- Notification delivery tracked
- Agent actions logged for compliance

---

## Troubleshooting

### "User not found" Error

**Problem**: `find_user` returns `success: False`

**Solutions**:
1. Verify search parameters are correct
2. Check user has ecosystem membership
3. Confirm user is active (`is_active=True`)
4. Try broader search (use `search_type="any"`)

### Agent Not Executing Tools

**Problem**: Agent explains what it would do instead of executing

**Solutions**:
1. Add explicit "EXECUTE IMMEDIATELY" instructions
2. Use step-by-step workflow format in system prompt
3. Include example tool call sequence
4. Add "DO NOT explain, just execute" directive

### Notification Not Delivered

**Problem**: User doesn't receive notification

**Solutions**:
1. Verify user has valid email address
2. Check notification preferences in user settings
3. Confirm WebSocket connection is active
4. Review notification service logs

---

## Testing

### Manual Testing

```python
# Test user lookup
result = find_user(search_type="email", search_value="test@example.com")
print(result)

# Test human contact
result = contact_human(
    user_identifier=1,  # Use test user ID
    message="This is a test notification",
    subject="Test",
    priority="low"
)
print(result)
```

### Integration Testing

See `tests/integration/test_human_contact_workflow.py` for complete test suite.

---

## API Reference

### find_user

```python
find_user(
    search_type: str,      # "role", "email", "name", "id", "any"
    search_value: str,     # Search query
    return_all: bool = False  # Return all matches vs first match
) -> Dict[str, Any]
```

**Returns**:
```json
{
  "success": true,
  "user_id": 1,
  "email": "admin@example.com",
  "display_name": "Admin User",
  "role": "admin",
  "is_active": true,
  "ecosystem_id": 1
}
```

### contact_human

```python
contact_human(
    user_identifier: str,         # User ID (preferred) or email
    message: str,                 # Message content
    agent_id: int,                # Sending agent ID
    subject: Optional[str] = None,# Notification title
    priority: str = "normal",     # "low", "normal", "high", "critical"
    requires_response: bool = False,
    action_url: Optional[str] = None,
    action_buttons: Optional[List[Dict]] = None,
    ...
) -> Dict[str, Any]
```

**Returns**:
```json
{
  "success": true,
  "conversation_id": 42,
  "message_id": 123,
  "notification_id": 456,
  "user_email": "admin@example.com",
  "requires_response": false,
  "delivery_methods": ["in_app", "email"]
}
```

---

## Changelog

### v1.0.0 (2025-11-12)
- Initial implementation of `find_user` and `list_ecosystem_members` tools
- Enhanced `contact_human` with find_user workflow documentation
- Standardized agent-to-human communication pattern
- Added comprehensive documentation and examples
- Updated Admin agent instructions with autonomous execution pattern

---

## Related Documentation

- `docs/architecture/modules/api/agents.md` - Agent system architecture
- `docs/features/NOTIFICATIONS.md` - Notification system details
- `modules/tools/user_lookup_tools.py` - User lookup implementation
- `modules/tools/human_contact_tools.py` - Human contact implementation
- `.cursor/rules/agents-api.mdc` - Quick reference for agents API

---

## Support

For issues or questions about agent-to-human communication:
1. Check this documentation first
2. Review agent logs for execution details
3. Test with manual tool calls (see Testing section)
4. Consult comprehensive docs in `docs/architecture/`

