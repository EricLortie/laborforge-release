# Multi-Tenancy Guide

## Ecosystem-Based Tenant Isolation

**Version**: 1.0.0
**Audience:** Operators + Admin Agent  
**Status:** Shipped reference  
**Last Updated:** June 2026


---

## Overview

The platform implements multi-tenancy through ecosystems. Each ecosystem is an isolated tenant with its own agents, users, configuration, and data. All API requests are scoped to a single ecosystem, and cross-ecosystem access is explicitly controlled.

**Key Principle**: Every database query must filter by `ecosystem_id`. If you're writing a query without this filter, you're probably creating a security bug.

### Public Discovery vs Authenticated Tenant Management

LaborForge intentionally splits product surfaces:

- **`/discover` and public discovery pages**: public entryway for browsing public ecosystem data (discoverability, listing, previews, public content/social context).
- **`/ecosystem/*` and ecosystem subdomains**: authenticated tenant workspace for management, operations, and scoped interactions under ecosystem context.

This separation is a security and product boundary. Discovery visibility settings (`listed`, `access_level`, indexability) do not imply authenticated management permissions.

---

## Request Context Extraction

### X-Ecosystem-ID Header

Every authenticated API request requires ecosystem context:

```http
GET /api/agents HTTP/1.1
Authorization: Bearer {token}
X-Ecosystem-ID: 3
```

### URL Path Extraction

Alternatively, ecosystem context can come from the URL:

```
/ecosystem/{slug}/agents → ecosystem_id resolved from slug
/ecosystem/admin/logging → ecosystem_id = 1
```

### Dependency Injection

```python
from modules.api.dependencies import get_current_ecosystem_id

@router.get("/agents")
async def list_agents(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db),
):
    # ecosystem_id is guaranteed to be present
    agents = db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id).all()
```

**Resolution Order**:
1. URL path: `/ecosystem/{slug}/...`
2. Header: `X-Ecosystem-ID`
3. Error if neither present

---

## User Ecosystem Membership

Users access ecosystems through explicit memberships:

| Role | Permissions |
|------|-------------|
| `owner` | Full control, can delete ecosystem |
| `admin` | Manage agents, users, settings |
| `member` | Chat with agents, view content |
| `viewer` | Read-only access |

### Membership Table

```sql
user_ecosystem_memberships:
  user_id: FK → users.id
  ecosystem_id: FK → ecosystems.id
  role: owner | admin | member | viewer
  created_at, updated_at
```

### Superuser Bypass

Users with `is_superuser=True` bypass membership checks. They have implicit access to all ecosystems.

---

## Cascading Configuration

Configuration cascades from ecosystem-specific to admin defaults:

```
Ecosystem-specific value
         ↓ (if not set)
Admin ecosystem value (ecosystem_id=1)
         ↓ (if not set)
Hardcoded default
```

### CascadingConfigManager

```python
from modules.cascading_config import CascadingConfigManager

ccm = CascadingConfigManager(db)

# Get setting with cascading
value = ccm.get_setting(ecosystem_id=3, setting_name="max_tokens", default=4096)

# Get API key (cascades to admin)
api_key = ccm.get_api_key(ecosystem_id=3, provider="openai")

# Get system prompt
prompt = ccm.get_system_prompt(ecosystem_id=3)
```

### What Cascades

| Setting Type | Cascades | Source |
|--------------|----------|--------|
| System prompt | Yes | `ecosystem.system_prompt` |
| Ecosystem prompt | Yes | `ecosystem.ecosystem_prompt` |
| Settings JSON | Yes | `ecosystem.settings` |
| API keys | Yes | `EcosystemAPIKey` table |
| Provider credentials | Yes | Via `UnifiedCredentialService` |
| Model config | Yes | `ecosystem.settings.model_config` |
| Resource management | Yes | `ecosystem.settings.resource_management` |

### Credential Cascading

Special rules for credential resolution:

1. Check ecosystem-specific credentials
2. **Only if `ecosystem.is_system=True`**: Fall back to admin credentials
3. Tenant ecosystems (`is_system=False`) are fully isolated—no fallback

This prevents tenants from accidentally inheriting admin API keys.

---

## Ecosystem Types

| Flag | Meaning | Cascading |
|------|---------|-----------|
| `is_system=True` | Platform infrastructure ecosystem | Inherits admin credentials |
| `is_system=False` | Tenant ecosystem | Fully isolated |
| `is_active=False` | Disabled (usually by degradation) | Blocked from operation |

### System Ecosystems

System ecosystems are platform infrastructure:
- `admin` (ID 1) - Platform administration
- `laborforge` - Brand/marketing
- `the-lofts` - Social hub

These can cascade credentials from admin and share certain resources.

### Tenant Ecosystems

Tenant ecosystems are user-created:
- Fully isolated data
- Own API keys required
- No credential inheritance
- Subject to different rate limits

---

## Access Control

### Ecosystem-Level Access

| Field | Values | Purpose |
|-------|--------|---------|
| `access_level` | `none`, `direct_link`, `members`, `authenticated`, `public` | Who can view |
| `listed` | boolean | Appears in discovery/search |
| `indexable` | boolean | Search engine crawlable |
| `featured` | boolean | Highlighted in discovery |
| `verified` | boolean | Official badge |

### Agent-Level Access

Each agent has its own access policy:

| Field | Purpose |
|-------|---------|
| `listed` | Agent appears in ecosystem's agent list |
| `chat_policy` | `open`, `rate_limited`, `disabled` |
| `context_window_policy` | Memory/context restrictions |

### Cross-Ecosystem Access

Agents from `is_system=True` ecosystems can optionally cascade to other ecosystems:

```python
# Admin agents (except the Admin Agent itself) are available in all ecosystems
system_agents = db.query(Agent).filter(
    Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
    Agent.is_platform_agent == True,
    Agent.slug != "admin"  # Admin Agent stays in admin only
).all()
```

---

## Data Isolation

### Tables with ecosystem_id

Nearly every table includes `ecosystem_id`:

| Table | Isolation | Notes |
|-------|-----------|-------|
| `agents` | Per-ecosystem | Agents belong to one ecosystem |
| `conversations` | Per-ecosystem | All messages scoped |
| `content` | Per-ecosystem | Documents and RAG data |
| `memories` | Per-ecosystem | Agent memories |
| `social_posts` | Per-ecosystem | Social content |
| `workflows` | Per-ecosystem | Workflow definitions |
| `jobs` | Cross-ecosystem | Jobs can target multiple ecosystems |
| `skills` | Shared + ecosystem | Platform skills + ecosystem-specific |

### Query Pattern

**Always filter by ecosystem_id**:

```python
# CORRECT
agents = db.query(Agent).filter(
    Agent.ecosystem_id == ecosystem_id,
    Agent.enabled == True
).all()

# WRONG - exposes all ecosystems
agents = db.query(Agent).filter(Agent.enabled == True).all()
```

### Cross-Ecosystem Content Search

Ecosystems can opt-in to cross-ecosystem RAG search:

```python
# In ecosystem.settings
{"content_publicly_searchable": True}
```

When enabled:
- Other ecosystems can search this ecosystem's content
- Results include `source_ecosystem_id` for attribution
- Used by system ecosystems (admin, brand) for shared knowledge

---

## Rate Limiting

### Ecosystem Rate Limits

Each ecosystem has its own rate limits:

```python
rate_limits = Column(JSONB, default={
    "views_per_hour": 100,
    "chats_per_hour": 10
})
```

### Slot Release on Degradation

When an ecosystem is disabled by degradation, its rate limit slots are released:

```python
rate_limiter.release_ecosystem_slots(ecosystem_id)
```

This prevents a failing ecosystem from consuming platform capacity.

---

## Debugging Multi-Tenant Issues

### Check Ecosystem Context

```sql
-- Find what ecosystem a resource belongs to
SELECT id, slug, ecosystem_id FROM agents WHERE slug = 'my-agent';

-- List all ecosystems
SELECT id, slug, is_system, is_active FROM ecosystems ORDER BY id;
```

### Missing Ecosystem Error

```
HTTP 400: Ecosystem context required (provide X-Ecosystem-ID header or /ecosystem/{slug} path)
```

This means:
1. Frontend isn't sending X-Ecosystem-ID header
2. URL doesn't include `/ecosystem/{slug}/` prefix
3. User switched ecosystems without refreshing context

### User Not In Ecosystem

```
HTTP 403: User is not a member of this ecosystem
```

This means:
1. User needs `UserEcosystemMembership` record
2. Or user needs `is_superuser=True`

Check membership:
```sql
SELECT u.email, m.role, e.slug
FROM user_ecosystem_memberships m
JOIN users u ON m.user_id = u.id
JOIN ecosystems e ON m.ecosystem_id = e.id
WHERE u.id = [USER_ID];
```

---

## Key Files

| File | Purpose |
|------|---------|
| `modules/api/dependencies.py` | Ecosystem context extraction |
| `modules/cascading_config.py` | Configuration cascading |
| `modules/services/credential_service.py` | Credential resolution |
| `modules/models.py` | Ecosystem, UserEcosystemMembership models |

---

## Best Practices

1. **Always use dependency injection** - Never parse X-Ecosystem-ID manually
2. **Filter every query** - Include `ecosystem_id` in all WHERE clauses
3. **Check is_system before cascading** - Tenant ecosystems are isolated
4. **Test with non-admin ecosystems** - Admin has special privileges
5. **Use CascadingConfigManager** - Don't query ecosystem settings directly
