# API Key Security Hardening

> **Historical proposal.** This document describes a hardening plan
> written before the current credential architecture shipped. The
> system that actually ships
> (`UnifiedCredentialService` →
>  `SecretsProviderFactory` →
>  {`DatabaseSecretsProvider`, `HTTPSecretsProvider`, cloud-secret
>  backends}) is closest to "Option C: Hybrid" below but with
> different naming, structure, and additional features (admin
> cascade, defense-in-depth cache encryption, RLS-backed tenant
> isolation).
>
> For the current architecture, see
> [`CREDENTIAL_ARCHITECTURE.md`](../architecture/CREDENTIAL_ARCHITECTURE.md).
> For operator-facing env-var setup, see
> [`docker/env.template`](../../docker/env.template).

## Current State Analysis

### Existing Security Measures
- **Encryption at Rest**: API keys stored in PostgreSQL using Fernet (AES-128) with PBKDF2 key derivation
- **Ecosystem Isolation**: Keys scoped per ecosystem, not globally accessible
- **Role-Based Access**: Superuser and ecosystem membership checks on API endpoints
- **Encrypted Storage Tables**: `ecosystem_api_keys` and `ecosystem_tool_configs` with encrypted `api_key` fields

### Current Vulnerabilities
1. **Fixed Salt**: Uses hardcoded salt `laborforge_salt` for key derivation
2. **Fallback to Plaintext**: Encryption/decryption failures silently return plaintext
3. **Environment Variable Dependency**: Encryption key derived from `APP_SECRET` env var with weak default
4. **No Key Rotation**: No mechanism to rotate encryption keys or API keys
5. **Logging Exposure**: API keys potentially logged in error messages or debug logs
6. **Memory Exposure**: Decrypted keys held in memory during request processing
7. **No Rate Limiting**: No protection against brute force or key enumeration
8. **User API Keys**: User-level API keys (`lf_*`) stored in plaintext in database

---

## Hardening Options

### Option 1: External Secrets Management (Production-Grade)

**Approach**: Move API keys out of the database entirely into dedicated secrets management systems.

**Implementation Options**:
- **AWS Secrets Manager** / **Azure Key Vault** / **GCP Secret Manager**
- **HashiCorp Vault** (self-hosted or cloud)
- **Kubernetes Secrets** (if running on K8s)

**Changes Required**:
```python
# modules/secrets_manager.py
class SecretsManager:
    def __init__(self, backend: str = "vault"):
        self.backend = self._init_backend(backend)
    
    def get_api_key(self, ecosystem_id: int, provider: str) -> str:
        path = f"ecosystems/{ecosystem_id}/providers/{provider}/api_key"
        return self.backend.read_secret(path)
    
    def set_api_key(self, ecosystem_id: int, provider: str, api_key: str):
        path = f"ecosystems/{ecosystem_id}/providers/{provider}/api_key"
        self.backend.write_secret(path, api_key)
```

**Database Changes**:
- Store only secret **references** (paths/IDs) in database, not encrypted keys
- Add `secret_backend` and `secret_path` columns to `ecosystem_api_keys`

**Pros**:
- Industry standard for production systems
- Centralized audit logging
- Built-in key rotation and versioning
- Separation of concerns (app doesn't handle encryption)
- Compliance-ready (SOC2, HIPAA, PCI-DSS)

**Cons**:
- Infrastructure dependency (requires external service)
- Increased operational complexity
- Cost (managed services charge per secret/operation)
- Latency (network call per key retrieval)

**Effort**: High (2-3 weeks)

---

### Option 2: Enhanced Database Encryption (Incremental Improvement)

**Approach**: Improve existing encryption without external dependencies.

**Key Changes**:

1. **Proper Key Management**:
```python
# Use per-ecosystem encryption keys derived from master key
def get_encryption_key(ecosystem_id: int) -> bytes:
    master_key = os.getenv("MASTER_ENCRYPTION_KEY")  # 256-bit key
    if not master_key:
        raise RuntimeError("MASTER_ENCRYPTION_KEY not set")
    
    # Derive per-ecosystem key using HKDF
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=os.urandom(16),  # Store salt in database per ecosystem
        info=f"ecosystem_{ecosystem_id}".encode(),
    )
    return hkdf.derive(master_key.encode())
```

2. **Remove Plaintext Fallback**:
```python
def decrypt_api_key(encrypted_key: str, ecosystem_id: int) -> str:
    if not encrypted_key:
        raise ValueError("No encrypted key provided")
    
    try:
        fernet = Fernet(get_encryption_key(ecosystem_id))
        decrypted = fernet.decrypt(base64.urlsafe_b64decode(encrypted_key))
        return decrypted.decode()
    except Exception as e:
        # FAIL FAST - never return plaintext
        logger.error(f"Decryption failed for ecosystem {ecosystem_id}: {e}")
        raise RuntimeError("Failed to decrypt API key") from e
```

3. **Add Key Rotation**:
```python
# Store multiple key versions
class EcosystemAPIKey(Base):
    api_key = Column(String, nullable=False)  # Current encrypted key
    previous_key = Column(String, nullable=True)  # Previous version
    key_version = Column(Integer, default=1)
    rotated_at = Column(DateTime, nullable=True)
```

4. **Encrypt User API Keys**:
```python
# Change User model
class User(Base):
    api_key_encrypted = Column(String, nullable=True)  # Encrypted
    api_key_hash = Column(String, nullable=True)  # For lookup
```

**Pros**:
- No external dependencies
- Moderate complexity increase
- Works with existing infrastructure
- Immediate improvement to security posture

**Cons**:
- Still vulnerable to database compromise
- App still responsible for encryption
- No centralized audit trail
- Key rotation requires application downtime

**Effort**: Medium (1 week)

---

### Option 3: Hybrid Approach (Pragmatic Balance)

**Approach**: Use external secrets for production, enhanced encryption for development/self-hosted.

**Architecture**:
```python
# modules/secrets/factory.py
def get_secrets_backend() -> SecretsBackend:
    backend_type = os.getenv("SECRETS_BACKEND", "database")
    
    if backend_type == "vault":
        return VaultBackend(url=os.getenv("VAULT_URL"))
    elif backend_type == "aws":
        return AWSSecretsBackend(region=os.getenv("AWS_REGION"))
    elif backend_type == "database":
        return DatabaseBackend()  # Enhanced encryption
    else:
        raise ValueError(f"Unknown secrets backend: {backend_type}")
```

**Configuration**:
```yaml
# docker-compose.yml (development)
environment:
  SECRETS_BACKEND: database
  MASTER_ENCRYPTION_KEY: ${MASTER_ENCRYPTION_KEY}

# docker-compose.prod.yml (production)
environment:
  SECRETS_BACKEND: vault
  VAULT_URL: https://vault.company.com
  VAULT_TOKEN: ${VAULT_TOKEN}
```

**Pros**:
- Flexibility for different deployment scenarios
- Production-grade security when needed
- Simple setup for development/self-hosted
- Gradual migration path

**Cons**:
- More code to maintain (multiple backends)
- Testing complexity (need to test all backends)
- Configuration complexity

**Effort**: High (2-3 weeks)

---

### Option 4: Minimal Hardening (Quick Wins)

**Approach**: Fix critical issues without architectural changes.

**Immediate Actions**:

1. **Remove Plaintext Fallback**:
```python
# modules/encryption.py - Line 46-48, 62-64
# DELETE the fallback returns, raise exceptions instead
```

2. **Require Strong Master Key**:
```python
def get_encryption_key() -> bytes:
    key = os.getenv("ENCRYPTION_KEY") or os.getenv("MASTER_ENCRYPTION_KEY")
    if not key or len(key) < 32:
        raise RuntimeError(
            "ENCRYPTION_KEY or MASTER_ENCRYPTION_KEY must be set "
            "and at least 32 characters. Generate with: "
            "python -c 'import secrets; print(secrets.token_urlsafe(32))'"
        )
    # ... rest of function
```

3. **Sanitize Logs**:
```python
# modules/logging_config.py
class APIKeySanitizer(logging.Filter):
    def filter(self, record):
        if hasattr(record, 'msg'):
            # Redact anything that looks like an API key
            record.msg = re.sub(
                r'(api[_-]?key["\s:=]+)([a-zA-Z0-9_-]{20,})',
                r'\1***REDACTED***',
                str(record.msg),
                flags=re.IGNORECASE
            )
        return True

# Add to all loggers
for handler in logging.root.handlers:
    handler.addFilter(APIKeySanitizer())
```

4. **Add Rate Limiting**:
```python
# modules/api/settings.py
from slowapi import Limiter
from slowapi.util import get_remote_address

limiter = Limiter(key_func=get_remote_address)

@router.post("/providers/{provider_name}/api-key")
@limiter.limit("5/minute")  # Max 5 key updates per minute
def set_provider_api_key(...):
    # ... existing code
```

5. **Encrypt User API Keys**:
```python
# modules/api/users.py - Line 138-140
new_api_key = f"lf_{secrets.token_urlsafe(32)}"
api_key_hash = hashlib.sha256(new_api_key.encode()).hexdigest()
user.api_key_encrypted = encrypt_api_key(new_api_key)
user.api_key_hash = api_key_hash  # For lookup
```

6. **Add Startup Validation**:
```python
# runtime/api.py - Add to startup
@app.on_event("startup")
async def validate_security_config():
    if not os.getenv("ENCRYPTION_KEY") and not os.getenv("MASTER_ENCRYPTION_KEY"):
        logger.critical("CRITICAL: No encryption key configured!")
        raise RuntimeError("Encryption key required for production")
    
    if os.getenv("APP_SECRET") == "default-secret-key-change-in-production":
        logger.critical("CRITICAL: Using default APP_SECRET!")
        raise RuntimeError("APP_SECRET must be changed for production")
```

**Pros**:
- Immediate impact
- Low complexity
- No infrastructure changes
- Can be done incrementally

**Cons**:
- Doesn't address fundamental architecture
- Still vulnerable to database compromise
- No key rotation

**Effort**: Low (2-3 days)

---

## Additional Security Measures (All Options)

### 1. Audit Logging
```python
# modules/audit_log.py
def log_api_key_access(ecosystem_id: int, provider: str, user_id: int, action: str):
    db.add(AuditLog(
        ecosystem_id=ecosystem_id,
        user_id=user_id,
        action=f"api_key_{action}",
        resource=f"provider:{provider}",
        timestamp=datetime.utcnow(),
        ip_address=request.client.host
    ))
```

### 2. API Key Expiration
```python
class EcosystemAPIKey(Base):
    expires_at = Column(DateTime, nullable=True)
    last_used_at = Column(DateTime, nullable=True)
    
    def is_expired(self) -> bool:
        return self.expires_at and datetime.utcnow() > self.expires_at
```

### 3. Least Privilege Access
```python
# Only decrypt keys when actually needed
def get_llm_client(provider: str, ecosystem_id: int):
    # Decrypt key just-in-time
    api_key = decrypt_api_key(...)
    
    try:
        client = ProviderClient(api_key=api_key)
        return client
    finally:
        # Clear from memory
        del api_key
```

### 4. Network Segmentation
- Run database on private network
- Use VPC/VNET with no public access
- Require VPN or bastion host for database access
- Use SSL/TLS for all database connections

### 5. Database-Level Encryption
- Enable PostgreSQL encryption at rest (pgcrypto extension)
- Use encrypted EBS volumes (AWS) or equivalent
- Enable transparent data encryption (TDE) if available

---

## Recommendation

**For MVP/Self-Hosted**: **Option 4 (Minimal Hardening)** → **Option 2 (Enhanced Encryption)**
- Start with quick wins (2-3 days)
- Implement enhanced encryption for v1.0 (1 week)
- Total effort: ~2 weeks
- Provides significant security improvement without infrastructure complexity

**For Production/Enterprise**: **Option 3 (Hybrid Approach)**
- Implement database backend with enhanced encryption (1 week)
- Add Vault/AWS Secrets backend (1 week)
- Add audit logging and monitoring (3 days)
- Total effort: ~3 weeks
- Provides production-grade security with flexibility

---

## Implementation Priority

### Phase 1 (Immediate - 2-3 days)
1. Remove plaintext fallbacks
2. Require strong master key
3. Sanitize logs
4. Add rate limiting
5. Encrypt user API keys
6. Add startup validation

### Phase 2 (Short-term - 1 week)
1. Per-ecosystem encryption keys
2. Key rotation mechanism
3. API key expiration
4. Audit logging

### Phase 3 (Medium-term - 2-3 weeks)
1. External secrets backend (Vault/AWS)
2. Automated key rotation
3. Comprehensive monitoring
4. Compliance documentation

---

## Testing Requirements

### Security Tests
```python
# tests/security/test_api_keys.py
def test_no_plaintext_fallback():
    """Ensure encryption failures raise exceptions, not return plaintext"""
    with pytest.raises(RuntimeError):
        decrypt_api_key("invalid_encrypted_data", ecosystem_id=1)

def test_api_keys_not_in_logs(caplog):
    """Ensure API keys are sanitized in logs"""
    logger.info(f"Setting API key: sk-1234567890abcdefghij")
    assert "sk-1234567890abcdefghij" not in caplog.text
    assert "***REDACTED***" in caplog.text

def test_api_key_expiration():
    """Ensure expired keys are rejected"""
    expired_key = create_expired_api_key()
    with pytest.raises(ValueError, match="API key expired"):
        get_api_key(ecosystem_id=1, provider="openai")
```

### Penetration Testing
- SQL injection attempts on API key endpoints
- Timing attacks on key comparison
- Memory dump analysis for plaintext keys
- Log file analysis for leaked keys

---

## Compliance Considerations

### SOC 2 Type II
- ✅ Encryption at rest
- ✅ Access controls
- ⚠️ Need: Audit logging, key rotation, monitoring

### GDPR
- ✅ Data encryption
- ✅ Access restrictions
- ⚠️ Need: Data retention policies, right to deletion

### PCI-DSS (if handling payment data)
- ✅ Encrypted storage
- ⚠️ Need: Key rotation every 90 days, HSM for key storage

---

## Cost Analysis

| Option | Infrastructure Cost | Development Cost | Maintenance Cost |
|--------|-------------------|------------------|------------------|
| Option 1 (External Secrets) | $50-500/month | 2-3 weeks | Low |
| Option 2 (Enhanced DB) | $0 | 1 week | Medium |
| Option 3 (Hybrid) | $0-500/month | 2-3 weeks | Medium |
| Option 4 (Minimal) | $0 | 2-3 days | Low |

---

## References

- [OWASP API Security Top 10](https://owasp.org/www-project-api-security/)
- [NIST Cryptographic Standards](https://csrc.nist.gov/projects/cryptographic-standards-and-guidelines)
- [HashiCorp Vault Best Practices](https://www.vaultproject.io/docs/internals/security)
- [AWS Secrets Manager Best Practices](https://docs.aws.amazon.com/secretsmanager/latest/userguide/best-practices.html)
