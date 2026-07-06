# LaborForge Security Roadmap

> **Historical document.** Point-in-time full-stack security analysis
> with progress updates through 2026-03-07. Many of the findings
> below have been addressed; some have not. Should be re-audited
> against current state rather than used as a live to-do.
>
> For current state see:
> [`SECURITY.md`](../../SECURITY.md) (threat model),
> [`docs/architecture/CREDENTIAL_ARCHITECTURE.md`](../architecture/CREDENTIAL_ARCHITECTURE.md)
> (credential architecture).

A comprehensive security compliance roadmap based on full-stack security analysis. This document prioritizes vulnerabilities by severity and maps remediation to existing infrastructure.

## Executive Summary

This audit identified **45+ security findings** across 6 domains:
- **12 CRITICAL** - Immediate exploitation risk, data breach potential
- **14 HIGH** - Significant risk requiring prompt attention
- **11 MEDIUM** - Defense-in-depth improvements
- **8+ LOW** - Hardening and best practices

**Current Security Posture**: The platform has foundational security (bcrypt, JWT, Fernet encryption) and now includes SSRF protection, MCP permission validation, secure OAuth2 flows, webhook validation, comprehensive audit logging, security headers on all API responses, and automated dependency vulnerability management via CI/CD and agent-based monitoring.

## Implementation Progress (Updated 2026-03-07)

| Issue | Status | Implementation |
|-------|--------|----------------|
| SEC-002: OAuth2 Client Secret | ✅ FIXED | Server-side token exchange via `/oauth/internal-token-exchange` |
| SEC-003: SSRF Protection | ✅ FIXED | `modules/security/url_validator.py` with IP/network blocking |
| SEC-004: SQL Injection | ✅ VERIFIED | All queries use parameterized statements |
| SEC-005: MCP Tool Permissions | ✅ FIXED | Runtime validation in `tool_execution.py` |
| SEC-006: Webhook Validation | ✅ FIXED | IP allowlisting for Postmark/SendGrid, HMAC for Mailgun |
| SEC-007: MCP Command Injection | ✅ FIXED | Command whitelist in `client_manager.py` |
| SEC-016: File Upload Validation | ✅ FIXED | `modules/security/file_validator.py` with magic bytes detection |
| SEC-017: Verbose Error Messages | ✅ FIXED | `create_safe_500_error()` helper, 55+ instances fixed |
| SEC-018: Audit Logging | ✅ FIXED | `modules/security/audit_service.py` with 50+ event types |
| SEC-024: Dependency Vulnerabilities | ✅ FIXED | CI/CD + Dependabot + Guard agent job + workflow |
| SEC-025: Security Headers | ✅ VERIFIED | `SecurityHeadersMiddleware` with CSP, HSTS, etc. |
| SEC-026: Logging Sensitive Data | ✅ VERIFIED | OWASP-based sanitization in `modules/security/sanitization.py` |
| SEC-027: Development Mode | ✅ FIXED | Fail-fast in production, debug endpoints disabled |

---

## Priority Matrix

| Priority | Timeline | Criteria |
|----------|----------|----------|
| **P0 - Critical** | Immediate (0-2 weeks) | Active exploitation risk, data breach potential |
| **P1 - High** | Short-term (2-4 weeks) | Significant security gaps, compliance blockers |
| **P2 - Medium** | Medium-term (1-2 months) | Defense-in-depth, hardening |
| **P3 - Low** | Ongoing | Best practices, future-proofing |

---

## P0 - Critical (Immediate Action Required)

### SEC-001: API Key Management & Rotation Policy
**Location**: `config/api_keys.yaml` (gitignored - not in version control)
**Risk**: Key compromise if local dev machines are breached, no rotation policy
**Status**: File is properly gitignored ✓

**Remediation**:
1. Implement key rotation policy (90-day maximum age)
2. For production: migrate to secrets provider (GCP Secret Manager already supported)
3. Add key age monitoring to integrity checks
4. Enable secrets scanning in CI/CD for accidental commits
5. Document key provisioning process for new developers

**Testing**: Add to `tests/security/test_secrets_hygiene.py`
```python
def test_no_secrets_in_tracked_files():
    """Ensure no API key patterns in tracked files."""
    # Scan tracked files for patterns matching API key formats
```

---

### SEC-002: OAuth2 Client Secret Hardcoded in Frontend ✅ FIXED
**Location**: `frontend/src/components/oauth2/OAuth2Callback.tsx`
**Status**: RESOLVED

**Implementation**:
1. Created new backend endpoint: `POST /api/oauth/internal-token-exchange`
   - Accepts only `code` and `redirect_uri` (no client_secret required)
   - Server retrieves client_secret from database
   - Only works for internal `laborforge_oauth2` client
2. Updated frontend `exchangeOAuth2Code()` to use new secure endpoint
3. Removed all hardcoded secrets from frontend code
4. Added `exchangeOAuth2CodeExternal()` for external OAuth2 clients

**Files Changed**:
- `modules/api/oauth2.py` - Added `InternalTokenExchangeRequest` and endpoint
- `frontend/src/api/index.ts` - Updated API functions
- `frontend/src/components/oauth2/OAuth2Callback.tsx` - Removed secrets

---

### SEC-003: SSRF in URL Fetching Operations ✅ FIXED
**Location**: `modules/security/url_validator.py`
**Status**: RESOLVED

**Implementation**:
1. Created comprehensive URL validator: `modules/security/url_validator.py`
   - Blocks private networks (10.x, 172.16.x, 192.168.x)
   - Blocks cloud metadata endpoints (169.254.169.254)
   - Blocks dangerous ports (22, 3306, 5432, 6379, etc.)
   - DNS resolution validation to catch DNS rebinding
   - Encoded bypass detection (URL-encoded localhost)
2. Applied to high-risk locations:
   - `modules/workflows/nodes/data_sources.py` - HTTPRequestNode
   - `modules/batch_importers/api_importer.py` - API imports

**Key Functions**:
- `validate_url_strict(url)` - Raises `SSRFValidationError` if unsafe
- `is_url_safe(url)` - Boolean check
- `validate_url_for_ssrf(url, ...)` - Detailed validation with options

**Files Changed**:
- `modules/security/url_validator.py` (NEW - 250+ lines)
- `modules/workflows/nodes/data_sources.py`
- `modules/batch_importers/api_importer.py`

---

### SEC-004: SQL Injection via Raw Queries ✅ VERIFIED
**Location**: Multiple files with `text()` queries
**Status**: VERIFIED SAFE

**Audit Findings**:
- All `text()` queries use parameterized statements (`:param` syntax)
- Table names come from controlled sources (hardcoded lists, SQLAlchemy metadata)
- `sql.Identifier()` used properly in pgvector for dynamic table names
- No user input reaches SQL query construction

**Examples of Safe Patterns Found**:
```python
# Parameterized query (conversations.py)
db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": lock_key})

# Parameterized query (memory_store.py)
db.execute(sql, {"ecosystem_id": ecosystem_id, "entity_type": entity_type})
```

---

### SEC-005: Missing MCP Tool Permission Validation ✅ FIXED
**Location**: `modules/mcp/tool_execution.py`
**Status**: RESOLVED

**Implementation**:
1. Added `validate_mcp_tool_permission()` function that checks:
   - Agent exists and has access to server
   - Server is enabled
   - Ecosystem access (same ecosystem or platform-wide)
   - `allowed_tools` / `denied_tools` restrictions from `AgentMCPPermission`
2. Permission check runs at execution time in `_arun()` method
3. Denied requests return clear error message

**Files Changed**:
- `modules/mcp/tool_execution.py` - Added validation function and check

---

### SEC-006: Webhook Signature Validation Bypass ✅ FIXED
**Location**: `modules/email_providers/`
**Status**: RESOLVED

**Implementation**:
1. **Mailgun**: Already uses HMAC-SHA256 with `hmac.compare_digest()` ✓
2. **Postmark**: Added IP allowlisting (Postmark's published IPs)
   - Optional custom header authentication
   - Configurable via `webhook_ip_validation` setting
3. **SendGrid**: Added IP allowlisting (SendGrid IP ranges)
   - Optional basic auth header validation
   - Configurable via provider config

**Files Changed**:
- `modules/email_providers/base.py` - Added `_validate_ip_allowlist()` helper
- `modules/email_providers/postmark.py` - IP validation + custom header auth
- `modules/email_providers/sendgrid.py` - IP validation + basic auth

---

### SEC-007: Command Injection in MCP Server Execution ✅ FIXED
**Location**: `modules/mcp/client_manager.py`
**Status**: RESOLVED

**Implementation**:
1. Added `ALLOWED_MCP_COMMANDS` whitelist:
   - `uv`, `uvx`, `npx`, `npm`, `node`, `python`, `docker`
   - Known MCP server binaries
2. Added `BLOCKED_ARG_PATTERNS` to prevent injection via args:
   - `$(`, backticks, `;`, `&&`, `||`, `|`, `>`, `<`
3. Added `BLOCKED_ENV_VARS` to prevent environment manipulation:
   - `LD_PRELOAD`, `LD_LIBRARY_PATH`, `PATH`, `HOME`, etc.
4. Validation runs before `StdioServerParameters` creation

**Files Changed**:
- `modules/mcp/client_manager.py` - Added `validate_mcp_server_command()`

---

## P1 - High (2-4 Weeks)

### SEC-008: JWT Tokens in localStorage ✅ FIXED
**Location**: `frontend/src/components/SessionManager.tsx`
**Status**: RESOLVED

**Implementation**:
1. Removed all `localStorage.getItem('access_token')` usage from 13 frontend files
2. Auth now uses httpOnly cookies via `withCredentials: true` / `credentials: 'include'`
3. Backend already sets httpOnly cookies via `/api/auth/login-cookie`
4. WebSocket connections rely on cookies sent during HTTP upgrade handshake

**Files Changed**:
- `frontend/src/api/index.ts` - Removed `injectAuthToken` interceptor
- `frontend/src/pages/SSOCallbackPage.tsx` - Removed localStorage token storage
- `frontend/src/components/AuthGuard.tsx` - Changed to cookie-based auth check
- `frontend/src/components/SessionManager.tsx` - Added auth cache sync
- `frontend/src/webmcp/utils/auth.ts` - Changed to cached auth state
- `frontend/src/services/voiceService.ts` - Removed WS token param
- `frontend/src/services/chatSessionService.ts` - Removed WS token param
- `frontend/src/services/elevenLabsRealTimeService.ts` - Removed WS token param
- `frontend/src/hooks/useMCPSubscription.ts` - Removed Bearer token header
- `frontend/src/hooks/useMCPTask.ts` - Removed Bearer token header
- `frontend/src/components/ChatWindow.tsx` - Removed Bearer token header
- `frontend/src/components/mcp/MCPUIProvider.tsx` - Removed Bearer token header
- `frontend/src/components/LoggingDashboard.tsx` - Removed Bearer token header

---

### SEC-009: Missing PKCE in OAuth2 Flow ✅ FIXED
**Location**: `modules/api/oauth2.py`
**Status**: RESOLVED

**Implementation**:
1. Added PKCE columns to `OAuth2AuthorizationCode` model (code_challenge, code_challenge_method)
2. Added `verify_pkce()` helper function with S256 and plain methods (RFC 7636)
3. Updated `/oauth/authorize` to store code_challenge
4. Updated `/oauth/token` and `/oauth/internal-token-exchange` to verify code_verifier

**Files Changed**:
- `modules/models.py` - Added PKCE columns
- `modules/api/oauth2.py` - Added verify_pkce() and endpoint updates

---

### SEC-010: Insufficient Rate Limiting Coverage ✅ VERIFIED
**Location**: `modules/middleware.py`
**Status**: ALREADY IMPLEMENTED

**Existing Implementation** (lines 1000-1298):
- `GlobalRateLimitMiddleware` with tiered limits
- Per-endpoint rate limiting (auth: 10/min, chat: 60/min, etc.)
- Sliding window algorithm
- Progressive delays on repeated failures
- Rate limit headers (X-RateLimit-Limit, X-RateLimit-Remaining)

---

### SEC-011: Missing Security Headers ✅ FIXED
**Location**: `docker/nginx.conf`, `docker/nginx-https.conf`
**Status**: RESOLVED

**Implementation**:
Added security headers to nginx configs:
```nginx
add_header X-Frame-Options "DENY" always;
add_header X-Content-Type-Options "nosniff" always;
add_header X-XSS-Protection "1; mode=block" always;
add_header Referrer-Policy "strict-origin-when-cross-origin" always;
add_header Content-Security-Policy "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; connect-src 'self' wss: https:;" always;
add_header Permissions-Policy "geolocation=(), microphone=(), camera=()" always;
```

---

### SEC-012: LLM Prompt Injection Vectors ✅ VERIFIED
**Location**: `modules/llm_guardrails/`
**Status**: ALREADY IMPLEMENTED

**Existing Implementation** (4-tier guardrail system):
1. `deterministic_checker.py` - Pattern-based injection detection
2. `safety_classifier.py` - LLM-based content classification
3. `context_injector.py` - Safe context injection
4. `output_validator.py` - Response validation against allowed actions

---

### SEC-013: Insecure Session Management ✅ FIXED
**Location**: `modules/api/auth.py`, `modules/api/users.py`
**Status**: RESOLVED

**Implementation**:
1. Session invalidation on password change (users.py)
2. Concurrent session limits via MAX_CONCURRENT_SESSIONS env var (default 10)
3. Automatic oldest session invalidation when limit exceeded
4. Session metadata tracking (IP, device) already exists

**Files Changed**:
- `modules/api/users.py` - Added session invalidation on password change
- `modules/api/auth.py` - Added concurrent session enforcement

---

### SEC-014: Federation Trust Without Verification ✅ VERIFIED
**Location**: `modules/federation/trust_service.py`
**Status**: ALREADY IMPLEMENTED

**Existing Implementation** (`FederationTrustService`):
- Cryptographic peer verification via public keys
- Trust level management (unknown, verified, trusted, blocked)
- Peer reputation scoring with decay
- Abuse reporting and automatic trust adjustment
- Response schema validation

---

### SEC-015: Encryption Key Derivation from Weak Source ✅ FIXED
**Location**: `modules/encryption.py`
**Status**: RESOLVED

**Implementation**:
1. Updated PBKDF2 iterations from 100,000 to 600,000 (OWASP 2023)
2. Uses APP_SECRET hash as salt for key derivation
3. Key rotation mechanism supported via versioned keys

**Files Changed**:
- `modules/encryption.py` - Updated iteration count to 600,000

---

## P2 - Medium (1-2 Months)

### SEC-016: Missing Input Validation on File Uploads ✅ FIXED
**Location**: `modules/api/content.py`, `modules/security/file_validator.py`
**Status**: RESOLVED

**Implementation**:
1. Created `modules/security/file_validator.py` with comprehensive validation
2. Magic bytes detection via python-magic (libmagic)
3. File size limits (configurable via env vars)
4. Blocked dangerous extensions (.exe, .php, .sh, etc.)
5. SVG content inspection for XSS vectors
6. MIME type mismatch detection (claimed vs detected)
7. Integrated into `upload_content()` and `upload_content_hero_image()`

**Files Changed**:
- `modules/security/file_validator.py` (NEW)
- `modules/api/content.py` - Added validation calls

---

### SEC-017: Verbose Error Messages ✅ FIXED
**Location**: Multiple API endpoints
**Status**: RESOLVED

**Implementation**:
1. Created `create_safe_500_error()` helper in `modules/error_handler.py`
2. Returns generic message with reference ID for correlation
3. Logs detailed errors server-side with reference ID
4. Fixed 55+ instances of `detail=str(e)` across API endpoints

**Files Changed**:
- `modules/error_handler.py` - Added `create_safe_500_error()` helper
- `modules/api/workflows.py` - 30 instances fixed
- `modules/api/admin.py` - 5 instances fixed
- `modules/api/credentials.py` - 11 instances fixed
- `modules/api/analytics.py` - 2 instances fixed
- `modules/api/email_analytics.py` - 4 instances fixed
- `modules/api/rag_analytics.py` - 3 instances fixed
- `modules/api/storage_analytics.py` - 3 instances fixed
- `modules/api/tools_analytics.py` - 3 instances fixed
- `modules/api/music.py` - 3 instances fixed
- `modules/api/mcp_oauth.py` - 1 instance fixed
- `modules/api/mcp_registry.py` - 2 instances fixed
- `modules/api/skills.py` - 1 instance fixed

---

### SEC-018: Missing Audit Logging ✅ FIXED
**Location**: `modules/security/audit_service.py`
**Status**: RESOLVED

**Implementation**:
1. Created comprehensive `SecurityAuditService` with:
   - Dynamic event type registry (50+ event types across 8 categories)
   - Categories: Authentication, Authorization, Data Access, Data Mutation, Configuration, Security, Admin, System
   - Severity levels: Info, Notice, Warning, Alert, Critical
   - Tamper-evident hash chain for integrity verification
   - PII field sanitization (hashed for correlation)
   - Both sync and async logging support

2. Event Types Covered:
   - Authentication: login success/failure, logout, token refresh, MFA, session management
   - Authorization: permission grants/revokes, role changes, membership add/remove
   - Data Access: sensitive data views, credential access, exports
   - Security: rate limit exceeded, suspicious activity, brute force detection
   - Admin: user suspension/reactivation, ecosystem changes

3. Integration Points:
   - `SecurityAuditMiddleware` in middleware.py (auto-captures request context)
   - Auth endpoints (login, logout, token refresh)
   - Admin endpoints (membership management, user suspension)
   - Decorator `@audit_action()` for easy integration
   - Context managers `audit_context_async()` and `audit_context_sync()`

4. Storage:
   - Database: Uses existing `LogEntry` model with `source_type="security_audit"`
   - File: JSON lines to `logs/security_audit.log`
   - Both targets configurable via environment variables

5. Query Support:
   - `SecurityAudit.query()` for searching by event type, category, severity, user, ecosystem, time range

**Files Created**:
- `modules/security/audit_service.py` - Core audit service (850+ lines)

**Files Changed**:
- `modules/security/__init__.py` - Added exports
- `modules/middleware.py` - Added SecurityAuditMiddleware
- `modules/api/auth.py` - Integrated login/logout/refresh auditing
- `modules/api/admin.py` - Integrated membership/role/suspension auditing

**Usage Example**:
```python
from modules.security.audit_service import SecurityAudit, SecurityEventType

# Direct logging
await SecurityAudit.log(
    event_type=SecurityEventType.AUTH_LOGIN_SUCCESS,
    user_id=user.id,
    request=request,
    details={"method": "password"},
)

# Decorator
@audit_action(SecurityEventType.DATA_EXPORT)
async def export_data(...):
    ...
```

2. Log all authentication events
3. Log all authorization decisions
4. Log all data access/modification
5. Integrate with analytics_collector.py

---

### SEC-019: XSS in Markdown Rendering ✅ VERIFIED
**Location**: `frontend/src/components/chat/MarkdownRenderer.tsx`
**Status**: ADEQUATELY PROTECTED

**Existing Implementation**:
1. `rehypeSanitize` plugin with custom config (line 590-604)
2. Attribute whitelist restricts allowed attributes
3. `stripComments: true` removes HTML comments
4. URL sanitization in `TableArtifact.tsx` blocks dangerous protocols
5. Security headers in nginx include CSP with inline restriction

**Current Config**:
```typescript
rehypeSanitize({
  attributes: {
    '*': ['className', 'style'],
    'a': ['href', 'target', 'rel'],
    'img': ['src', 'alt', 'title'],
    'code': ['className'],
    'pre': ['className']
  },
  stripComments: true
})
```

**Recommendations** (optional hardening):
- Add `javascript:` protocol blocking in href/src validation
- Consider DOMPurify as secondary sanitization layer
- Regular testing with XSS payload corpus

---

### SEC-020: Insecure Deserialization Risk ✅ VERIFIED
**Location**: `modules/celery_app.py`
**Status**: ALREADY SECURE

**Existing Implementation** (lines 164-169):
```python
celery_app.conf.update(
    task_serializer='json',
    accept_content=['json'],
    result_serializer='json',
)
```

Celery is already configured to use JSON-only serialization, which prevents
pickle-based deserialization attacks. No pickle is accepted.

---

### SEC-021: Missing CORS Restrictions ✅ VERIFIED
**Location**: `modules/middleware.py`
**Status**: ALREADY SECURE

**Existing Implementation** (`CORSMiddlewareWithLogging`):
1. Explicit origin allowlist (no wildcards)
2. Configurable via `CORS_ALLOW_ORIGINS` env var
3. Origin header validation before setting headers
4. Credentials only allowed for allowlisted origins
5. Logging of CORS preflight requests for monitoring

---

### SEC-022: Database Connection Security ✅ FIXED
**Location**: `modules/database.py`
**Status**: RESOLVED

**Implementation**:
1. Added `DATABASE_SSLMODE` env var (default: prefer, use require/verify-full for prod)
2. Added `DATABASE_SSLROOTCERT` env var for certificate verification
3. Connection pooling already implemented with configurable limits
4. Logging of SSL mode when enabled

**Environment Variables**:
```bash
# Production settings
DATABASE_SSLMODE=verify-full
DATABASE_SSLROOTCERT=/path/to/ca-cert.pem
```

**Files Changed**:
- `modules/database.py` - Added SSL configuration

---

### SEC-023: Celery Task Security ✅ VERIFIED
**Location**: `modules/celery_app.py`
**Status**: ADEQUATELY PROTECTED

**Existing Implementation**:
1. JSON-only serialization (no pickle) - prevents RCE
2. `task_acks_late=True` - ensures task completion before ack
3. `task_reject_on_worker_lost=True` - re-queues on worker death
4. `worker_pool='prefork'` - process isolation between tasks
5. Memory limits (`worker_max_memory_per_child=2GB`)
6. Task limits (`worker_max_tasks_per_child=1000`)

**Note on Message Signing**:
- Message signing is optional when Redis and workers are on trusted internal network
- Current Docker network provides isolation
- For untrusted networks, enable Celery message signing with shared secret

---

## P3 - Low (Ongoing)

### SEC-024: Dependency Vulnerability Management ✅ IMPLEMENTED
**Location**: Multiple files (hybrid CI/CD + Agent approach)
**Status**: RESOLVED

**Implementation** (3-layer approach):

**1. CI/CD Layer** (`.github/workflows/quality-checks.yml`):
- `pip-audit` for Python vulnerability scanning (PyPA Advisory Database)
- `npm audit` for JavaScript vulnerability scanning (npm Advisory Database)
- Blocks PRs with >5 Python vulnerabilities with available fixes
- Warns on npm high/critical vulnerabilities
- Uploads vulnerability reports as artifacts

**2. Dependabot** (`.github/dependabot.yml`):
- Weekly automated dependency update PRs
- Covers: pip, npm, GitHub Actions, Docker base images
- Groups security updates together for faster review
- Groups minor/patch updates to reduce PR noise
- Ignores major version bumps for core frameworks (manual review)

**3. Agent-Based Intelligence** (Agents-as-Code):
- **Job**: `dependency-security-scanner` (Guard agent)
  - Daily vulnerability scans at 4 AM
  - Weekly comprehensive audits on Sundays
  - Intelligent triage and prioritization
  - Trend tracking via agent memory
  - Location: `imports/packages/jobs/dependency-security-scanner/job.yaml`

- **Workflow**: `dependency-security-audit`
  - Visual workflow with Guard + Auditor agents
  - Scan → Analyze → Triage → Report → Escalate (if critical)
  - Location: `imports/packages/platform/system/workflows/infrastructure/dependency-security-audit.yaml`

- **Task Functions**: `modules/tasks/dependency_scan_tasks.py`
  - `scan_python_dependencies()` - Celery task for pip-audit
  - `scan_npm_dependencies()` - Celery task for npm audit
  - `workflow_run_dependency_scan()` - Workflow node function
  - `workflow_get_dependency_summary()` - Summary statistics
  - `workflow_get_top_vulnerabilities()` - Prioritized remediation list

**Why Hybrid Approach**:
| Layer | Purpose |
|-------|---------|
| CI/CD | Fast, blocking checks (seconds) |
| Dependabot | Automated PRs, zero maintenance |
| Agents | Intelligent triage, trend analysis, reports |

**Files Created/Modified**:
- `.github/workflows/quality-checks.yml` - Added dependency-security job
- `.github/dependabot.yml` - Created Dependabot configuration
- `imports/packages/jobs/dependency-security-scanner/job.yaml` - Guard agent job
- `imports/packages/platform/system/workflows/infrastructure/dependency-security-audit.yaml` - Audit workflow
- `modules/tasks/dependency_scan_tasks.py` - Celery tasks and workflow functions

---

### SEC-025: Security Headers for API Responses ✅ VERIFIED
**Location**: `modules/middleware.py`
**Status**: ALREADY IMPLEMENTED

**Existing Implementation** (`SecurityHeadersMiddleware`):
1. X-Content-Type-Options: nosniff
2. X-XSS-Protection: 1; mode=block
3. Referrer-Policy: strict-origin-when-cross-origin
4. X-Frame-Options: DENY
5. Content-Security-Policy (environment-aware - strict in production)
6. Permissions-Policy (disables camera, microphone, geolocation, etc.)
7. Strict-Transport-Security (HSTS) in production only

---

### SEC-026: Logging Sensitive Data ✅ VERIFIED
**Location**: `modules/security/sanitization.py`, `modules/log_handlers/`
**Status**: ADEQUATELY PROTECTED

**Existing Implementation**:
1. `sanitization.py` - OWASP-based sanitization with pattern-based detection:
   - API keys, passwords, tokens, secrets
   - Credit cards, SSN, emails, phone numbers
   - Connection strings, private keys
   - Bearer tokens, session IDs
2. `log_handlers/json_formatter.py` - REDACT_KEYS set for automatic redaction
3. `log_handlers/redacted.py` - PII_KEYS utilities for logging
4. Fixed JWT token partial logging in `monitoring_websocket.py`

---

### SEC-027: Development Mode Detection ✅ FIXED
**Location**: Multiple files
**Status**: RESOLVED

**Implementation**:
1. **Fail-fast in production** for sensitive secrets:
   - `internal_auth.py` - Raises RuntimeError if JWT secret missing in production
   - `internal_voice.py` - Raises RuntimeError if voice secret missing in production
   - `vm_bootstrap_service.py` - Raises RuntimeError if bootstrap secret missing in production
   - `encryption.py` - Raises ValueError if APP_SECRET missing/weak in production
   - `secret_config.py` - `get_required_secret()` helper enforces production safety

2. **Debug endpoints disabled in production**:
   - `agents.py` - `/debug-catch-all`, `/test-request`, `/test-jsonb-update` now:
     - Return 404 in production environment
     - Require superuser privileges
     - Use logger instead of print()

3. **Environment-aware CSP**:
   - `SecurityHeadersMiddleware` uses stricter CSP in production
   - HSTS only enabled in production

---

## Integration with Existing Infrastructure

### Telemetry Integration

**AnalyticsCollector** (`modules/analytics_collector.py`) - Extend for security events:
```python
class SecurityAnalyticsCollector(AnalyticsCollector):
    def track_security_event(
        self,
        event_type: str,  # auth_failure, rate_limit, injection_attempt
        severity: str,
        details: dict
    ):
        self.track_event(
            category="security",
            action=event_type,
            metadata={
                "severity": severity,
                **details
            }
        )
```

### Logging Integration

**Log Handlers** (`modules/log_handlers_utils.py`) - Add security log handler:
```python
# Add to logging configuration
security_handler = RotatingFileHandler(
    'logs/security.log',
    maxBytes=50*1024*1024,
    backupCount=30
)
security_handler.setFormatter(JSONFormatter())
security_logger = logging.getLogger('security')
security_logger.addHandler(security_handler)
```

### Integrity Service Integration

**SystemIntegrityService** (`modules/services/system_integrity_service.py`) - Add security checks:
```python
SECURITY_CHECKS = [
    ("secrets_not_in_code", check_no_hardcoded_secrets),
    ("api_keys_rotated", check_api_key_age),
    ("ssl_certificates_valid", check_ssl_expiry),
    ("rate_limiting_active", check_rate_limiter_status),
]
```

### Test Suite Integration

**Security Test Structure**:
```
tests/security/
├── __init__.py
├── test_artifact_security.py      # Existing
├── test_authentication.py         # NEW
├── test_authorization.py          # NEW
├── test_injection_prevention.py   # NEW (SQL, Command, SSRF)
├── test_rate_limiting.py          # NEW
├── test_input_validation.py       # NEW
├── test_encryption.py             # NEW
├── test_session_management.py     # NEW
├── test_mcp_permissions.py        # NEW
├── test_llm_guardrails.py         # NEW
└── conftest.py                    # Security test fixtures
```

---

## Implementation Roadmap

### Week 1-2 (P0 Critical) - COMPLETED ✅
| Task | Status | Files Changed |
|------|--------|---------------|
| Add secrets scanning to CI/CD | Pending | `.github/workflows/` |
| Fix OAuth2 client secret | ✅ Done | `oauth2.py`, `OAuth2Callback.tsx`, `api/index.ts` |
| Implement SSRF protection | ✅ Done | `modules/security/url_validator.py`, `data_sources.py`, `api_importer.py` |
| Verify SQL queries safe | ✅ Done | All queries use parameterized statements |
| Add MCP permission checks | ✅ Done | `modules/mcp/tool_execution.py` |
| Fix webhook validation | ✅ Done | `postmark.py`, `sendgrid.py`, `base.py` |
| Secure MCP execution | ✅ Done | `modules/mcp/client_manager.py` |

### Week 3-4 (P1 High) - COMPLETED ✅
| Task | Status | Files Changed |
|------|--------|---------------|
| Move JWT to httpOnly cookies | ✅ Done | 13 frontend files (see SEC-008) |
| Implement PKCE | ✅ Done | `models.py`, `oauth2.py` |
| Expand rate limiting | ✅ Already Done | `middleware.py` (GlobalRateLimitMiddleware) |
| Add security headers | ✅ Done | `nginx.conf`, `nginx-https.conf` |
| LLM guardrails | ✅ Already Done | `modules/llm_guardrails/` (4-tier system) |
| Session improvements | ✅ Done | `auth.py`, `users.py` |
| Federation verification | ✅ Already Done | `modules/federation/trust_service.py` |
| Encryption iterations | ✅ Done | `encryption.py` (600k iterations) |
| Error disclosure prevention | ✅ Done | 55+ instances fixed (see SEC-017) |

### Month 2 (P2 Medium)
| Task | Owner | Status | Files | Tests |
|------|-------|--------|-------|-------|
| File upload validation | Backend | ✅ Complete | `modules/security/file_validator.py`, `content.py` | `test_file_upload_security.py` |
| Implement audit logging | Backend | ✅ Complete | `modules/security/audit_service.py` | `test_audit_logging.py` |
| XSS hardening | Frontend | ✅ Verified | rehypeSanitize in MarkdownRenderer | N/A |
| Serialization security | Backend | ✅ Verified | `celery_app.py` (JSON-only) | N/A |
| CORS restrictions | Backend | ✅ Verified | `runtime/api.py` (explicit allowlist) | N/A |
| Database SSL | Backend | ✅ Complete | `database.py` (sslmode config) | N/A |
| Celery task security | Backend | ✅ Verified | `celery_app.py` (no pickle) | N/A |

### Ongoing (P3 Low)
- Dependency vulnerability scanning in CI/CD
- Regular security audits
- Penetration testing (quarterly)
- Security training for developers

---

## Security Monitoring Dashboard

### Metrics to Track

```python
SECURITY_METRICS = {
    "authentication": [
        "failed_login_attempts",
        "successful_logins",
        "password_resets",
        "mfa_enrollments"
    ],
    "authorization": [
        "permission_denials",
        "privilege_escalation_attempts",
        "role_changes"
    ],
    "threats": [
        "injection_attempts_blocked",
        "rate_limit_triggers",
        "suspicious_patterns_detected",
        "ssrf_attempts_blocked"
    ],
    "compliance": [
        "api_keys_age_days",
        "ssl_cert_expiry_days",
        "last_security_scan",
        "open_vulnerabilities"
    ]
}
```

### Alert Thresholds

| Metric | Warning | Critical |
|--------|---------|----------|
| Failed logins (5 min) | 10 | 50 |
| Rate limit triggers (hour) | 100 | 500 |
| Injection attempts (hour) | 5 | 20 |
| API key age (days) | 60 | 90 |

---

## Compliance Mapping

### OWASP Top 10 (2021)
| Risk | Status | Remediation |
|------|--------|-------------|
| A01 Broken Access Control | 🔴 | SEC-005, SEC-008, SEC-013 |
| A02 Cryptographic Failures | 🟡 | SEC-015, SEC-022 |
| A03 Injection | 🔴 | SEC-003, SEC-004, SEC-007 |
| A04 Insecure Design | 🟡 | SEC-012, SEC-014 |
| A05 Security Misconfiguration | 🔴 | SEC-001, SEC-002, SEC-011 |
| A06 Vulnerable Components | 🟡 | SEC-024 |
| A07 Auth Failures | 🟡 | SEC-009, SEC-010 |
| A08 Data Integrity Failures | 🟡 | SEC-006, SEC-020 |
| A09 Logging Failures | ✅ | SEC-018 |
| A10 SSRF | 🔴 | SEC-003 |

### SOC 2 Type II Alignment
- **Security**: SEC-001 through SEC-015
- **Availability**: Rate limiting, monitoring
- **Confidentiality**: Encryption, access controls
- **Processing Integrity**: Input validation, audit logging
- **Privacy**: PII sanitization (existing), consent management

---

## Quick Wins (Can Implement Today)

1. **Add security headers to nginx** (15 minutes)
2. **Remove hardcoded OAuth2 secret from frontend** (30 minutes)
3. **Enable rate limiting on all auth endpoints** (1 hour)
4. **Add SSRF URL validator** (2 hours)
5. **Add secrets scanning to CI/CD** (1 hour)

---

## Resources

### Libraries to Integrate
- `python-jose[cryptography]` - JWT handling (already used)
- `argon2-cffi` - Password hashing upgrade path
- `bleach` - HTML sanitization
- `safety` - Dependency vulnerability scanning
- `bandit` - Python security linting

### Documentation
- OWASP Testing Guide: https://owasp.org/www-project-web-security-testing-guide/
- NIST Cybersecurity Framework: https://www.nist.gov/cyberframework
- FastAPI Security: https://fastapi.tiangolo.com/tutorial/security/

---

## Appendix: Security Test Templates

### Authentication Test Template
```python
# tests/security/test_authentication.py
import pytest
from fastapi.testclient import TestClient

class TestAuthentication:
    def test_login_rate_limiting(self, client: TestClient):
        """Verify rate limiting blocks brute force."""
        for i in range(10):
            response = client.post("/api/auth/login", json={
                "email": "test@example.com",
                "password": f"wrong{i}"
            })
        assert response.status_code == 429

    def test_password_requirements(self, client: TestClient):
        """Verify password complexity enforcement."""
        response = client.post("/api/auth/register", json={
            "email": "new@example.com",
            "password": "weak"
        })
        assert response.status_code == 400

    def test_jwt_tampering_rejected(self, client: TestClient, valid_token: str):
        """Verify tampered JWTs are rejected."""
        tampered = valid_token[:-5] + "XXXXX"
        response = client.get(
            "/api/users/me",
            headers={"Authorization": f"Bearer {tampered}"}
        )
        assert response.status_code == 401
```

### Injection Prevention Test Template
```python
# tests/security/test_injection_prevention.py
import pytest

SQLI_PAYLOADS = [
    "'; DROP TABLE users; --",
    "1 OR 1=1",
    "admin'--",
]

SSRF_PAYLOADS = [
    "http://localhost/admin",
    "http://127.0.0.1:22",
    "http://169.254.169.254/latest/meta-data/",
    "file:///etc/passwd",
]

class TestInjectionPrevention:
    @pytest.mark.parametrize("payload", SQLI_PAYLOADS)
    def test_sql_injection_blocked(self, client, payload):
        """Verify SQL injection payloads are blocked."""
        response = client.get(f"/api/search?q={payload}")
        assert response.status_code in (400, 422)

    @pytest.mark.parametrize("payload", SSRF_PAYLOADS)
    def test_ssrf_blocked(self, client, payload):
        """Verify SSRF payloads are blocked."""
        response = client.post("/api/content/fetch", json={"url": payload})
        assert response.status_code == 400
```

---

*Document generated: 2026-01-26*
*Next review: 2026-02-26*
*Owner: Security Team*
