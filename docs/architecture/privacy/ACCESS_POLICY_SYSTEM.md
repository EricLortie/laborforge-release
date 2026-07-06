# Access Policy System

> **Last Updated**: December 2025 (v0.32.0)  
> **Status**: Active  
> **Replaces**: `PRIVACY_VISIBILITY_MATRIX.md` (deprecated naming)

---

## Overview

LaborForge uses a unified **Access Policy System** to control discovery, access, and interaction with resources (Ecosystems, Agents, Conversations). This replaces the previous "visibility" terminology with clearer, action-oriented names.

## Core Concepts

### 1. Discovery (Can people find this?)

Controls whether a resource appears in search results and browse pages.

| Field | Type | Description |
|-------|------|-------------|
| `listed` | boolean | Appears in search/browse results |
| `indexable` | boolean | Allow search engines to crawl (SEO) |
| `featured` | boolean | Highlighted in discovery pages (curated) |
| `verified` | boolean | Official/verified badge (ecosystem only) |

### 2. Access (Who can view?)

Controls who can see the resource's profile and details.

| Access Level | Description |
|--------------|-------------|
| `none` | Completely hidden - no one can see |
| `direct_link` | Accessible only via direct URL (unlisted) |
| `members` | Only ecosystem members can access |
| `authenticated` | Any logged-in user can access |
| `public` | Anyone can access (with rate limits) |
| `inherit` | (Agents only) Inherit from parent ecosystem |

**Access Config** (`access_config` JSONB):
- Ecosystems: `show_agents`, `show_activity_metrics`, `show_creation_date`, `show_member_count`, `anonymize_users`
- Agents: `show_capabilities`, `show_tools`, `show_model_details`, `show_performance_metrics`
- Conversations: `show_participants`, `anonymize_participants`, `show_timestamps`

### 3. Interaction (Who can use/interact?)

Controls who can chat, fork, embed, or rate the resource.

#### Ecosystem Interaction Policy

| Field | Type | Description |
|-------|------|-------------|
| `interaction_policy.default_chat_policy` | string | Default for new agents |
| `interaction_policy.default_fork_policy` | string | Default for new agents |
| `interaction_policy.allow_anonymous` | boolean | Allow non-logged-in interactions |
| `rate_limits.views_per_hour` | int | Rate limit for viewing |
| `rate_limits.chats_per_hour` | int | Rate limit for chat |
| `fork_policy` | string | `disabled`, `with_attribution`, `open` |

#### Agent Interaction Policy

| Field | Type | Description |
|-------|------|-------------|
| `chat_policy` | string | `disabled`, `members_only`, `authenticated`, `rate_limited`, `open` |
| `chat_rate_limits.per_hour` | int | Hourly chat limit |
| `chat_rate_limits.per_day` | int | Daily chat limit |
| `fork_policy` | string | `disabled`, `with_attribution`, `open` |
| `embed_policy` | string | `disabled`, `authenticated`, `public` |

---

## Database Schema

### Ecosystem Fields

```sql
-- Discovery
listed BOOLEAN DEFAULT FALSE NOT NULL
indexable BOOLEAN DEFAULT FALSE NOT NULL
featured BOOLEAN DEFAULT FALSE NOT NULL
verified BOOLEAN DEFAULT FALSE NOT NULL

-- Access
access_level VARCHAR(20) DEFAULT 'private' NOT NULL  -- none, direct_link, members, authenticated, public
access_config JSONB DEFAULT '{}' NOT NULL

-- Interaction
interaction_policy JSONB DEFAULT '{}' NOT NULL
rate_limits JSONB DEFAULT '{"views_per_hour": 100, "chats_per_hour": 10}' NOT NULL
fork_policy VARCHAR(20) DEFAULT 'disabled' NOT NULL  -- disabled, with_attribution, open
```

### Agent Fields

```sql
-- Discovery
listed BOOLEAN DEFAULT FALSE NOT NULL
featured BOOLEAN DEFAULT FALSE NOT NULL

-- Access
access_level VARCHAR(20) DEFAULT 'inherit' NOT NULL  -- inherit, none, direct_link, members, authenticated, public
access_config JSONB DEFAULT '{}' NOT NULL

-- Interaction
chat_policy VARCHAR(20) DEFAULT 'disabled' NOT NULL  -- disabled, members_only, authenticated, rate_limited, open
chat_rate_limits JSONB DEFAULT '{"per_hour": 10, "per_day": 100}' NOT NULL
fork_policy VARCHAR(20) DEFAULT 'disabled' NOT NULL
embed_policy VARCHAR(20) DEFAULT 'disabled' NOT NULL
```

### Conversation Fields

```sql
-- Access
access_level VARCHAR(20) DEFAULT 'private' NOT NULL  -- private, participants, ecosystem, authenticated, public
access_config JSONB DEFAULT '{}' NOT NULL

-- Sharing (unchanged)
share_link_token VARCHAR(64) UNIQUE
share_link_expires_at TIMESTAMP WITH TIME ZONE
share_link_password_hash VARCHAR(255)
embeddable BOOLEAN DEFAULT FALSE NOT NULL
```

---

## API Endpoints

### Ecosystem Access Policy

```
GET  /api/settings/ecosystems/{id}/access-policy
PUT  /api/settings/ecosystems/{id}/access-policy
```

### Agent Access Policy

```
GET  /api/agents/{id}/access-policy
PUT  /api/agents/{id}/access-policy
```

### Conversation Access Policy

```
GET  /api/conversations/{id}/access-policy
PUT  /api/conversations/{id}/access-policy
```

---

## Permission Resolution

The `AccessPolicyChecker` class resolves permissions hierarchically:

1. **Owner/Admin**: Full access
2. **Ecosystem Member**: Based on membership role
3. **Authenticated User**: Based on `access_level`
4. **Anonymous Visitor**: Based on `access_level` + rate limits

### Permission Set

```python
@dataclass
class PermissionSet:
    discover: bool = False      # Can find in search
    view: bool = False          # Can see profile
    interact: bool = False      # Can chat/use
    fork: bool = False          # Can clone
    embed: bool = False         # Can embed externally
    edit: bool = False          # Can modify
    delete: bool = False        # Can remove
    manage: bool = False        # Can change permissions
    rate: bool = False          # Can leave reviews
    rate_limited: bool = False  # Currently rate limited
    rate_limit_remaining: Optional[int] = None
```

### Usage Example

```python
from modules.permissions import AccessPolicyChecker, PermissionSet

checker = AccessPolicyChecker(db)

# Check discovery
if checker.can_discover(ecosystem, viewer):
    # Show in search results

# Check access
perms = checker.can_access(agent, viewer, ip_address)
if perms.view:
    # Show agent profile
if perms.interact:
    # Allow chat

# Check specific interaction
result = checker.can_interact(agent, viewer, 'chat', ip_address)
if result.allowed:
    # Proceed with chat
else:
    print(result.reason)  # "Rate limit exceeded"
```

---

## YAML Configuration

### System Defaults

File: `imports/system/access_policies.yaml`

```yaml
defaults:
  ecosystem:
    listed: false
    access_level: private
    interaction_policy:
      default_chat_policy: disabled
      allow_anonymous: true
    rate_limits:
      views_per_hour: 100
      chats_per_hour: 10
    fork_policy: disabled

  agent:
    listed: false
    access_level: inherit
    chat_policy: disabled
    chat_rate_limits:
      per_hour: 10
      per_day: 100
    fork_policy: disabled
    embed_policy: disabled
```

### Per-Ecosystem Configuration

File: `imports/ecosystems/{slug}/ecosystem.yaml`

```yaml
access_policy:
  listed: true
  indexable: true
  featured: true
  access_level: public
  access_config:
    show_agents: true
    show_activity_metrics: true
  interaction_policy:
    default_chat_policy: rate_limited
    allow_anonymous: true
  rate_limits:
    views_per_hour: 500
    chats_per_hour: 50
  fork_policy: with_attribution
```

### Per-Agent Configuration

File: `imports/ecosystems/{slug}/agents.yaml`

```yaml
- name: "My Agent"
  access_policy:
    listed: true
    featured: true
    access_level: inherit
    chat_policy: rate_limited
    chat_rate_limits:
      per_hour: 20
      per_day: 200
    fork_policy: with_attribution
    embed_policy: authenticated
```

---

## Frontend Components

### AccessPolicyEditor

Location: `frontend/src/components/settings/AccessPolicyEditor.tsx`

A unified component for editing access policies on ecosystems and agents.

```tsx
<AccessPolicyEditor
  resourceType="agent"
  resourceId={agentId}
  currentPolicy={policy}
  onSave={handleSave}
/>
```

### API Client

Location: `frontend/src/api/accessPolicy.ts`

```typescript
import { 
  getAgentAccessPolicy, 
  updateAgentAccessPolicy,
  getEcosystemAccessPolicy,
  updateEcosystemAccessPolicy,
} from '../api/accessPolicy';
```

---

## Migration from Legacy Fields

The following fields have been deprecated:

| Old Field | New Field |
|-----------|-----------|
| `visibility` | `access_level` |
| `visibility_config` | `access_config` |
| `interaction_config` | `interaction_policy` |
| `discoverable` | `listed` |
| `chat_enabled` | `chat_policy != 'disabled'` |
| `fork_enabled` | `fork_policy != 'disabled'` |
| `embed_enabled` | `embed_policy != 'disabled'` |
| `chat_rate_limit` | `chat_rate_limits` |

Migration is handled automatically by Alembic migration `44d4248af5d8_restructure_access_policy_fields.py`.

---

## Security Considerations

1. **Rate Limiting**: All public interactions are rate limited by IP/user
2. **Permission Cascade**: Agent permissions are intersected with ecosystem permissions
3. **Sanitization**: `sanitize_for_public()` removes sensitive data based on permissions
4. **Audit Trail**: All permission checks can be logged for compliance

---

## See Also

- `.cursorrules` - Core principles and field names
- `modules/permissions/access_policy.py` - AccessPolicyChecker implementation
- `imports/system/access_policies.yaml` - Default policies


