# Security Model

## Authentication, Authorization, and Account Security

**Version**: 1.0.0
**Audience:** Operators + security reviewers  
**Status:** Shipped reference  
**Last Updated:** June 2026


---

## Overview

The platform implements layered security: JWT authentication, ecosystem-based authorization, account lockout protection, and enterprise password policies. All API access requires authentication except explicitly public endpoints.

---

## Authentication

### JWT Tokens

Access tokens are issued via `/api/auth/login`:

```json
{
  "sub": "123",
  "email": "user@example.com",
  "roles": ["member", "admin"],
  "ecosystems": [1, 3, 5],
  "exp": 1708512000
}
```

| Claim | Purpose |
|-------|---------|
| `sub` | User ID |
| `email` | User email |
| `roles` | All roles across memberships |
| `ecosystems` | Ecosystem IDs user belongs to |
| `exp` | Expiration timestamp |

### Token Delivery

Tokens are delivered via HttpOnly cookies:

```python
cookie_transport = CookieTransport(
    cookie_name="auth",
    cookie_max_age=3600,  # 1 hour
    cookie_secure=True,   # HTTPS only (in production)
    cookie_httponly=True, # Not accessible via JS
    cookie_samesite="lax",
)
```

### Refresh Tokens

Refresh tokens provide 7-day session continuity:
- Stored in separate HttpOnly cookie
- Used to obtain new access tokens without re-authentication
- Invalidated on logout

---

## Authorization

### Ecosystem Membership

All resource access requires ecosystem membership:

```python
from modules.api.access import require_ecosystem_membership_or_superuser

@router.get("/agents/{agent_id}")
async def get_agent(
    agent_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    # User is now verified as member or superuser
```

### Role Hierarchy

| Role | Permissions |
|------|-------------|
| `owner` | Full control, delete ecosystem, transfer ownership |
| `admin` | Manage agents, users, settings (not delete ecosystem) |
| `member` | Chat, view content, create conversations |
| `viewer` | Read-only access |

### Superuser Bypass

Users with `is_superuser=True` bypass all membership checks:

```python
if user.is_superuser:
    return None  # Allow access

# Otherwise check membership
membership = db.query(UserEcosystemMembership).filter(...).first()
if not membership:
    raise HTTPException(status_code=403, detail="Not a member")
```

---

## Account Lockout

Protects against brute-force attacks:

### Configuration

| Setting | Default | Environment Variable |
|---------|---------|---------------------|
| Max attempts | 5 | `ACCOUNT_LOCKOUT_MAX_ATTEMPTS` |
| Lockout duration | 15 min | `ACCOUNT_LOCKOUT_DURATION_MINUTES` |
| Progressive | Yes | `ACCOUNT_LOCKOUT_PROGRESSIVE` |

### Progressive Lockout

When enabled, lockout duration doubles with each subsequent lockout:

| Lockout # | Duration |
|-----------|----------|
| 1st | 15 minutes |
| 2nd | 30 minutes |
| 3rd | 60 minutes |
| 4th+ | Caps at 24 hours |

### Login Flow

```python
# Check if locked
is_locked, seconds_remaining = check_account_locked(user)
if is_locked:
    raise HTTPException(
        status_code=423,
        detail=f"Account locked. Try again in {seconds_remaining} seconds."
    )

# Verify password
if not verify_password(password, user.hashed_password):
    is_now_locked, _ = record_failed_login(user, db, ip_address)
    if is_now_locked:
        raise HTTPException(status_code=423, detail="Account locked")
    raise HTTPException(status_code=401, detail="Invalid credentials")

# Success - reset counter
record_successful_login(user, db)
```

### Grace Period

Failed attempt counter resets after 24 hours of no failed attempts.

---

## Password Policy

### Complexity Requirements

| Requirement | Default |
|-------------|---------|
| Minimum length | 8 characters |
| Maximum length | 128 characters |
| Uppercase required | Yes |
| Lowercase required | Yes |
| Digit required | Yes |
| Special character required | Yes |

### Blocked Passwords

Common passwords are blocked:
- `password`, `123456`, `qwerty`, `admin`
- Platform-specific: `laborforge`
- Common variations: `p@ssw0rd`, `welcome123`

### Personal Information Check

Passwords cannot contain:
- User's email local part (if 4+ characters)
- Username (if 4+ characters)

### Password History

Last 5 passwords are remembered:

```python
if password_history:
    for old_hash in password_history[:5]:
        if verify_password(new_password, old_hash):
            raise PasswordPolicyError(["Cannot reuse recent passwords"])
```

### Strength Scoring

| Score | Label | Criteria |
|-------|-------|----------|
| 0 | Very Weak | Common password or failing basic checks |
| 1 | Weak | 8+ chars |
| 2 | Fair | 12+ chars |
| 3 | Strong | 16+ chars, 3+ character classes |
| 4 | Very Strong | 16+ chars, all 4 character classes |

Penalties applied for:
- Common passwords
- Repeated characters (`aaa`)
- Sequential digits (`123`)
- Sequential letters (`abc`)

---

## Rate Limiting

### Per-Endpoint Limits

| Endpoint | Limit | Window |
|----------|-------|--------|
| Login | 20/min | Per IP + email |
| Token refresh | 30/min | Per IP |
| Invite send | 10/min | Per IP + ecosystem |
| Invite accept | 10/min | Per IP |
| Role change | 10/min | Per IP + ecosystem |

### Implementation

```python
from modules.auth.rate_limiter import RateLimit, enforce_rate_limit

RL_LOGIN = RateLimit(limit=20, window_seconds=60)

@router.post("/login")
async def login(request: Request, ...):
    enforce_rate_limit(request, RL_LOGIN, key=f"{ip}:{email}")
```

---

## Session Management

### User Sessions Table

Active sessions are tracked:

| Column | Purpose |
|--------|---------|
| `session_id` | Unique identifier |
| `user_id` | Session owner |
| `ip_address` | Client IP |
| `user_agent` | Browser/client info |
| `created_at` | Session start |
| `last_activity_at` | Last API call |
| `expires_at` | Session expiration |

### Session Invalidation

Sessions can be invalidated:
- On logout (single session)
- On password change (all sessions)
- By admin (specific session or all)

---

## Cookie Security

### Production Settings

| Setting | Value | Purpose |
|---------|-------|---------|
| `HttpOnly` | `true` | Prevent XSS access |
| `Secure` | `true` | HTTPS only |
| `SameSite` | `lax` | CSRF protection |

### Development Override

In development (`ENVIRONMENT=development`):
- `Secure` defaults to `false` for localhost HTTP
- Override with `AUTH_COOKIE_SECURE=true`

---

## Key Files

| File | Purpose |
|------|---------|
| `modules/api/auth.py` | Authentication endpoints and JWT strategy |
| `modules/api/access.py` | Authorization helpers |
| `modules/security/account_lockout.py` | Lockout service |
| `modules/security/password_policy.py` | Password validation |
| `modules/security/passwords.py` | Password hashing (argon2) |
| `modules/auth/rate_limiter.py` | Rate limiting |

---

## Environment Variables

| Variable | Purpose | Default |
|----------|---------|---------|
| `AUTH_SECRET` | JWT signing key | `CHANGE_ME` (must change) |
| `REFRESH_SECRET` | Refresh token signing | `CHANGE_ME_REFRESH` (must change) |
| `AUTH_COOKIE_SECURE` | Force HTTPS cookies | Auto (based on ENVIRONMENT) |
| `AUTH_COOKIE_SAMESITE` | Cookie SameSite policy | `lax` |
| `ACCOUNT_LOCKOUT_MAX_ATTEMPTS` | Failed login threshold | `5` |
| `ACCOUNT_LOCKOUT_DURATION_MINUTES` | Base lockout duration | `15` |
| `ACCOUNT_LOCKOUT_PROGRESSIVE` | Double lockout each time | `true` |

---

## Security Checklist

1. **Change default secrets** - `AUTH_SECRET` and `REFRESH_SECRET` must be changed in production
2. **Enable HTTPS** - Cookies are only secure over HTTPS
3. **Review superusers** - Minimize accounts with `is_superuser=True`
4. **Monitor lockouts** - High lockout rates may indicate attack
5. **Audit memberships** - Regularly review ecosystem membership grants
