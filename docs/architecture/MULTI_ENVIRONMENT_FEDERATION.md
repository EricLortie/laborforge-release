# Multi-Environment Federation Architecture

**Last updated**: 2026-06-17

> **Related**: [PROTOCOL_STACK.md](PROTOCOL_STACK.md) (instance tiering), [FEDERATION_IDENTITY_STANDARD.md](FEDERATION_IDENTITY_STANDARD.md)

## Implementation status

| Capability | Status |
|------------|--------|
| Instance Cards + federation tier in `instance_config.yaml` | **Shipped** |
| Per-instance `federation.tier` (`development` / `trusted` / `public`) | **Shipped** |
| Org identity + enrollment token API | **Partial** |
| Full trusted dev↔staging↔prod chain UX | **WIP** — remainder of this doc is target architecture |

---

## Overview

This document describes the architecture for linking multiple LaborForge instances (dev/staging/prod) as a **trusted environment chain**, enabling:

1. **Cryptographic proof** that instances belong to the same organization
2. **Elevated trust** between linked environments (beyond normal federation)
3. **Secure enrollment** that prevents unauthorized claims
4. **Go launcher integration** for managing multi-environment deployments
5. **Future: Agent/data migration** between environments

---

## Current State

### Instance Identity (What We Have)

Each LaborForge instance has an **Instance Card** containing:
```json
{
  "instance_id": "uuid-unique-per-install",
  "public_key": "ed25519-key-b64",
  "signature": "signed-canonical-json-b64",
  "endpoints": {
    "instance_card_url": "https://instance.io/api/federation/v1/instance-card"
  }
}
```

**Current limitations:**
- Identity is per-instance, stored in DB (rotates on reset)
- No concept of "organization" spanning multiple instances
- All federated peers treated equally (no special relationships)
- No way to prove "this dev instance belongs to laborforge.io"

### Go Launcher (What We Have)

- **Cloud deployment**: GCP VM creation, load balancer, managed certs
- **Remote operations**: Status, diagnostics, migrations via API
- **Profile management**: Single-environment profiles in `~/.laborforge/profiles.json`
- **No multi-environment chains**: Profiles are isolated, no linking concept

---

## Proposed Architecture

### 1. Organization Identity Layer

Introduce a **root organization identity** that spans all environments:

```
┌─────────────────────────────────────────────────────────────┐
│                    ORGANIZATION IDENTITY                     │
│  org_id: "laborforge"                                        │
│  org_public_key: ed25519 root key                           │
│  created_at: 2025-01-01                                     │
│  owner_verification: DNS TXT or well-known endpoint         │
└─────────────────────────────────────────────────────────────┘
           │                    │                    │
           ▼                    ▼                    ▼
┌─────────────────┐  ┌─────────────────┐  ┌─────────────────┐
│   DEV INSTANCE  │  │ STAGING INSTANCE│  │  PROD INSTANCE  │
│                 │  │                 │  │                 │
│ instance_id: A  │  │ instance_id: B  │  │ instance_id: C  │
│ env_role: dev   │  │ env_role: staging│ │ env_role: prod  │
│ org_id: lf      │  │ org_id: lf      │  │ org_id: lf      │
│ org_signature:  │  │ org_signature:  │  │ org_signature:  │
│   (signed by    │  │   (signed by    │  │   (signed by    │
│    org root)    │  │    org root)    │  │    org root)    │
└─────────────────┘  └─────────────────┘  └─────────────────┘
```

### 2. Extended Instance Card

Add organization membership to Instance Cards:

```json
{
  "instance_id": "uuid-instance-a",
  "public_key": "instance-ed25519-key",
  "signature": "self-signature",

  "organization": {
    "org_id": "laborforge",
    "org_public_key": "org-ed25519-key",
    "environment_role": "development",
    "environment_name": "Local Dev",
    "enrolled_at": "2025-01-15T00:00:00Z",
    "enrolled_by_instance": "uuid-instance-c",
    "org_signature": "org-signs-instance-membership"
  },

  "linked_environments": [
    {
      "instance_id": "uuid-instance-b",
      "role": "staging",
      "base_url": "https://staging.laborforge.io"
    },
    {
      "instance_id": "uuid-instance-c",
      "role": "production",
      "base_url": "https://laborforge.io"
    }
  ]
}
```

### 3. Enrollment Flow

**Initial Organization Setup (First Instance - typically prod):**

```
┌─────────────────────────────────────────────────────────────┐
│ 1. laborforge env-chain init --org-id laborforge            │
│    --domain laborforge.io                                   │
│                                                             │
│ 2. Generates org root keypair                               │
│    - Private key encrypted, stored securely                 │
│    - Public key published to DNS TXT or /.well-known/       │
│                                                             │
│ 3. Signs this instance as "production" environment          │
│                                                             │
│ 4. Outputs enrollment token for other environments          │
└─────────────────────────────────────────────────────────────┘
```

**Enrolling Additional Environments (dev/staging):**

```
┌─────────────────────────────────────────────────────────────┐
│ 1. On dev machine:                                          │
│    laborforge env-chain enroll                              │
│      --prod-url https://laborforge.io                       │
│      --role development                                     │
│      --name "Local Dev"                                     │
│                                                             │
│ 2. Dev instance generates enrollment request                │
│    - Contains dev's instance_id + public_key                │
│    - Sent to prod's enrollment endpoint                     │
│                                                             │
│ 3. Prod admin approves (or uses pre-shared token)           │
│                                                             │
│ 4. Prod signs dev's membership with org root key            │
│                                                             │
│ 5. Dev stores org_signature in its Instance Card            │
│                                                             │
│ 6. Both instances now recognize each other as linked        │
└─────────────────────────────────────────────────────────────┘
```

### 4. Trust Escalation for Linked Environments

Linked environments get **automatic elevated trust**:

```python
class FederatedPeer:
    # Existing fields...
    trust_level: str  # unknown, verified, trusted, blocked

    # New fields for environment linking
    is_linked_environment: bool
    linked_org_id: str
    linked_env_role: str  # development, staging, production
    linked_env_verified_at: datetime

    # Linked environments get special permissions
    linked_permissions: dict = {
        "allow_agent_migration": True,
        "allow_data_sync": True,
        "allow_config_push": True,
        "allow_schema_compare": True,
    }
```

**Trust verification flow:**
```
1. Receive Instance Card from potential peer
2. Check if card has organization block
3. If org_id matches our org_id:
   a. Verify org_signature against org_public_key
   b. If valid, auto-set trust_level="trusted" + is_linked_environment=True
   c. Grant linked_permissions automatically
4. If org doesn't match or no org block:
   a. Standard federation flow (manual trust escalation)
```

### 5. Go Launcher Commands

**New tool category: `env-chain`**

```bash
# Initialize organization (run on prod first)
laborforge env-chain init \
  --org-id laborforge \
  --domain laborforge.io \
  --role production

# Generate enrollment token for other environments
laborforge env-chain token create \
  --role development \
  --expires 24h \
  --name "John's Dev Machine"

# Enroll this instance into an existing chain
laborforge env-chain enroll \
  --prod-url https://laborforge.io \
  --token <enrollment-token>

# Or interactive enrollment (requires prod admin approval)
laborforge env-chain enroll \
  --prod-url https://laborforge.io \
  --role staging \
  --name "Staging Environment" \
  --request-approval

# List linked environments
laborforge env-chain list

# Check status of all linked environments
laborforge env-chain status

# Compare schema/config across environments
laborforge env-chain compare \
  --source development \
  --target staging

# Sync configuration from prod to staging
laborforge env-chain sync \
  --from production \
  --to staging \
  --config-only

# Promote (future: with data migration)
laborforge env-chain promote \
  --from staging \
  --to production \
  --dry-run
```

### 6. Security Model

**Enrollment Security:**

| Method | Security Level | Use Case |
|--------|---------------|----------|
| Pre-shared token | High | Automated CI/CD enrollment |
| Interactive approval | Highest | Manual dev machine enrollment |
| DNS verification | High | Verify domain ownership |

**What prevents unauthorized claims:**

1. **Org signature verification**: Instance must have valid `org_signature` signed by `org_public_key`
2. **Enrollment approval**: Either pre-shared token or prod admin approval required
3. **Domain verification**: Optional DNS TXT record proves domain ownership
4. **Instance card freshness**: Enrollment timestamps prevent replay

**Key Storage:**

```
Production:
  - org_private_key: Encrypted, stored in secrets provider (GCP Secret Manager, etc.)
  - instance_private_key: In admin ecosystem settings (DB)

Dev/Staging:
  - org_signature: Proof of membership (no org private key access)
  - instance_private_key: In admin ecosystem settings (DB)
```

### 7. Implementation Phases

**Phase 1: Organization Identity (Backend)**
- [ ] Add `OrganizationIdentity` to `platform_instance_service.py`
- [ ] Extend Instance Card schema with organization block
- [ ] Add `linked_environments` field to `FederatedPeer` model
- [ ] Create enrollment API endpoints
- [ ] Add org signature verification to federation trust service

**Phase 2: Go Launcher Integration**
- [ ] Create `cli/internal/tools/envchain/` package
- [ ] Implement `env-chain init` command
- [ ] Implement `env-chain enroll` command
- [ ] Implement `env-chain list/status` commands
- [ ] Add enrollment token generation

**Phase 3: Trust Escalation**
- [ ] Auto-trust linked environments on verification
- [ ] Add linked environment permissions model
- [ ] Update federation health checks for linked envs
- [ ] Dashboard UI for environment chain visualization

**Phase 4: Cross-Environment Operations**
- [ ] Schema comparison across environments
- [ ] Configuration sync (cascading config push)
- [ ] Agent capability comparison
- [ ] Promotion workflows with validation

**Phase 5: Agent Migration (Future)**
- [ ] Agent export/import with memories
- [ ] Conversation history migration
- [ ] MCP tool permission sync
- [ ] Gradual migration with traffic splitting

---

## Data Models

### New: OrganizationIdentity

```python
@dataclass
class OrganizationIdentity:
    org_id: str                    # "laborforge"
    org_public_key_b64: str        # Ed25519 public key
    org_private_key_b64: str       # Encrypted, only on root instance
    domain: str                    # "laborforge.io"
    created_at: datetime
    created_by_instance_id: str    # Which instance initialized org
```

### Extended: PlatformInstanceIdentity

```python
@dataclass
class PlatformInstanceIdentity:
    # Existing fields
    instance_id: str
    public_key_b64: str
    private_key_b64: str
    created_at: datetime

    # New organization fields
    org_id: Optional[str]
    org_public_key_b64: Optional[str]
    org_signature_b64: Optional[str]      # Org signs this instance
    environment_role: Optional[str]        # development, staging, production
    environment_name: Optional[str]        # "John's Dev Machine"
    enrolled_at: Optional[datetime]
    enrolled_by_instance_id: Optional[str]
```

### New: EnvironmentEnrollment (tracking)

```python
class EnvironmentEnrollment(Base):
    id: int
    org_id: str
    instance_id: str
    environment_role: str
    environment_name: str
    enrolled_at: datetime
    enrolled_by_user_id: int
    enrollment_method: str  # "token", "approval", "self" (for root)
    token_id: Optional[str]
    is_active: bool
    revoked_at: Optional[datetime]
    revoked_by_user_id: Optional[int]
```

---

## API Endpoints

### New: Environment Chain Management

```
POST /api/federation/v1/org/init
  - Initialize organization identity
  - Only works if no org exists

GET /api/federation/v1/org
  - Get organization info (public parts only)

POST /api/federation/v1/org/tokens
  - Generate enrollment token
  - Requires: org admin permission

DELETE /api/federation/v1/org/tokens/{token_id}
  - Revoke enrollment token

POST /api/federation/v1/org/enroll
  - Enroll this instance using token

POST /api/federation/v1/org/enrollment-requests
  - Request enrollment (needs approval)

GET /api/federation/v1/org/enrollment-requests
  - List pending enrollment requests

POST /api/federation/v1/org/enrollment-requests/{id}/approve
  - Approve enrollment request

GET /api/federation/v1/org/environments
  - List all enrolled environments

POST /api/federation/v1/org/environments/{instance_id}/revoke
  - Revoke environment enrollment
```

---

## Go CLI Tool Structure

```
cli/internal/tools/envchain/
├── init.go           # Tool registration
├── types.go          # EnvChain types
├── init_org.go       # env-chain init command
├── enroll.go         # env-chain enroll command
├── token.go          # env-chain token create/revoke
├── list.go           # env-chain list
├── status.go         # env-chain status (all envs)
├── compare.go        # env-chain compare
├── sync.go           # env-chain sync (future)
└── promote.go        # env-chain promote (future)
```

---

## Example Workflow

### Setting Up laborforge.io (Production)

```bash
# On production server
laborforge env-chain init \
  --org-id laborforge \
  --domain laborforge.io \
  --role production \
  --name "LaborForge Production"

# Output:
# ✓ Organization 'laborforge' initialized
# ✓ This instance enrolled as 'production'
#
# To enroll other environments, generate tokens:
#   laborforge env-chain token create --role staging
#   laborforge env-chain token create --role development
```

### Enrolling Staging

```bash
# Generate token on prod
laborforge env-chain token create \
  --role staging \
  --name "Staging Environment" \
  --expires 1h

# Output:
# Enrollment Token: lf_enroll_1a2b3c4d5e6f...
# Expires: 2025-01-15T12:00:00Z
# Use on staging: laborforge env-chain enroll --token <token>

# On staging server
laborforge env-chain enroll \
  --prod-url https://laborforge.io \
  --token lf_enroll_1a2b3c4d5e6f...

# Output:
# ✓ Connected to laborforge.io
# ✓ Token validated
# ✓ Enrolled as 'staging' in organization 'laborforge'
# ✓ Linked environments:
#   - production: https://laborforge.io
```

### Enrolling Local Dev

```bash
# Generate dev token on prod
laborforge env-chain token create \
  --role development \
  --name "John's Dev Machine" \
  --expires 24h

# On local machine
laborforge env-chain enroll \
  --prod-url https://laborforge.io \
  --token lf_enroll_xyz...

# Output:
# ✓ Enrolled as 'development' in organization 'laborforge'
# ✓ Linked environments:
#   - production: https://laborforge.io
#   - staging: https://staging.laborforge.io
```

### Checking Chain Status

```bash
laborforge env-chain status

# Output:
# Organization: laborforge (laborforge.io)
#
# Environments:
# ┌─────────────┬──────────────────────────────┬──────────┬─────────────┐
# │ Role        │ Name                         │ Status   │ Last Seen   │
# ├─────────────┼──────────────────────────────┼──────────┼─────────────┤
# │ production  │ LaborForge Production        │ ✓ healthy│ 2 min ago   │
# │ staging     │ Staging Environment          │ ✓ healthy│ 5 min ago   │
# │ development │ John's Dev Machine (current) │ ✓ healthy│ now         │
# └─────────────┴──────────────────────────────┴──────────┴─────────────┘
```

---

## Migration Path

### Existing Instances

Existing LaborForge instances can be upgraded:

1. **Single instance (no federation needed)**: No changes required
2. **Want to create org**: Run `env-chain init` on primary instance
3. **Want to join existing org**: Get token from org admin, run `env-chain enroll`

### Backward Compatibility

- Instance Cards without `organization` block continue to work
- Federation with non-linked peers unchanged
- Existing `FederatedPeer` records remain valid

---

## Security Considerations

### Threat Mitigation

| Threat | Mitigation |
|--------|-----------|
| Fake org claim | Org signature verified against org public key |
| Token theft | Short expiration, single-use, revocable |
| Rogue dev instance | Enrollment requires token or approval |
| Org key compromise | Key rotation mechanism (future) |
| Instance impersonation | Instance keys + org signature both required |

### Best Practices

1. **Secure org private key**: Use secrets provider (GCP Secret Manager, etc.)
2. **Short-lived tokens**: 1-24 hour expiration for enrollment tokens
3. **Audit trail**: Log all enrollment/revocation events
4. **Periodic re-verification**: Health checks verify org signatures
5. **Revocation capability**: Can revoke any enrolled environment

---

## Future Extensions

### Agent Migration
- Export agent with memories, conversations, tool permissions
- Import to different environment with conflict resolution
- Shadow mode: Agent runs in both envs, traffic gradually shifted

### Data Sync
- Database snapshot and restore across environments
- Incremental sync for large datasets
- Schema migration coordination

### Configuration Cascade
- Push config changes from prod to staging to dev
- Or reverse: test config in dev, promote upward
- Diff visualization before applying

### Traffic Splitting
- Route percentage of prod traffic to staging for testing
- A/B testing across environments
- Gradual rollout with automatic rollback

---

## Related Documents

- `docs/architecture/FEDERATION.md` - General federation architecture
- `docs/architecture/INSTANCE_CARD.md` - Instance identity details
- `installer/launcher_app/cloud/` - GCP deployment (Python)
- `cli/internal/tools/cloud/` - Cloud operations (Go)
