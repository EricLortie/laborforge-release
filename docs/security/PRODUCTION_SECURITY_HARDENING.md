# Production Security Hardening Guide

> **Historical 5-week plan.** Authored when the platform was at MVP
> stage. Many of the items below have shipped (e.g. encryption-at-
> rest, `:?Required` enforcement on production secrets, RLS-backed
> multi-tenant isolation, the `HTTPSecretsProvider` least-privilege
> pattern); some have not. Use this document for historical context
> and as a backlog of original intent — not as a current to-do list.
>
> Current operator references:
> - [`SECURITY.md`](../../SECURITY.md) (repo root) — threat model and
>   dev-vs-prod contract.
> - [`docs/architecture/CREDENTIAL_ARCHITECTURE.md`](../architecture/CREDENTIAL_ARCHITECTURE.md)
>   — what currently ships for credentials and secrets.
> - [`docker/env.template`](../../docker/env.template) — every env
>   var the platform reads.

## Overview

This document outlines the comprehensive security hardening steps required to move LaborForge from MVP/development status to production-grade deployment. This guide addresses authentication, authorization, data protection, infrastructure security, monitoring, and compliance requirements.

**Current Status:** Active MVP/Proof-of-Concept  
**Target:** Production-Grade Security Posture  
**Priority:** High - Required before public launch

---

## Executive Summary

### Current Security Posture

**Strengths:**
- ✅ JWT-based authentication with bcrypt password hashing
- ✅ Basic RBAC with ecosystem-scoped access control
- ✅ HTTPS-capable with cookie security flags
- ✅ Input sanitization framework
- ✅ Logging and audit trail foundation
- ✅ Rate limiting on public endpoints
- ✅ CORS middleware with origin validation

**Critical Gaps:**
- ❌ Hardcoded secrets in code (`AUTH_SECRET`, `REFRESH_SECRET` = "CHANGE_ME")
- ❌ No secrets rotation policy
- ❌ No security monitoring/alerting system
- ❌ No WAF (Web Application Firewall)
- ❌ No DDoS protection
- ❌ No comprehensive penetration testing
- ❌ No security incident response plan
- ❌ Database credentials in plaintext environment variables
- ❌ No container image scanning
- ❌ No vulnerability management process

---

## Phase 1: Critical Security Fixes (Week 1)

### 1.1 Secrets Management

**Priority:** CRITICAL - Must be completed before production deployment

#### Dev-only auth bypass removal (defense-in-depth)

LaborForge includes a **dev-only Local Test Login** feature used for local navigation and RBAC testing. Production deployments must ensure:

- Production API images are built using `docker/Dockerfile.prod`, which removes `modules/dev/` from the image.
- Build contexts do not bake local marker files or credentials into images (see `.dockerignore` exclusions).

#### Current Issues:
```python
# modules/api/auth.py - Line 24-26
SECRET = os.getenv("AUTH_SECRET", "CHANGE_ME")  # ❌ CRITICAL: Default secret
REFRESH_SECRET = os.getenv("REFRESH_SECRET", "CHANGE_ME_REFRESH")  # ❌ CRITICAL: Default secret
```

#### Solution:

**Step 1: Implement Proper Secrets Management**

```bash
# 1. Generate strong secrets
python scripts/generate_secrets.py

# 2. Use environment-specific secrets (NEVER commit to git)
# Create .env.production (add to .gitignore)
```

**Create secrets generation script:**

```python
# scripts/generate_secrets.py
import secrets
import base64
from cryptography.fernet import Fernet

def generate_strong_secret(length=64):
    """Generate cryptographically strong secret"""
    return base64.urlsafe_b64encode(secrets.token_bytes(length)).decode('utf-8')

def generate_encryption_key():
    """Generate Fernet encryption key"""
    return Fernet.generate_key().decode('utf-8')

if __name__ == "__main__":
    print("=== LaborForge Production Secrets ===")
    print(f"\nAUTH_SECRET={generate_strong_secret()}")
    print(f"REFRESH_SECRET={generate_strong_secret()}")
    print(f"ENCRYPTION_KEY={generate_encryption_key()}")
    print(f"DATABASE_ENCRYPTION_KEY={generate_encryption_key()}")
    print(f"\n⚠️  IMPORTANT: Store these in a secure secrets manager")
    print("⚠️  NEVER commit these to version control")
```

**Step 2: Update Authentication Module**

```python
# modules/api/auth.py - CRITICAL SECURITY FIX
import os
import sys

# ✅ SECURE: Fail-fast if secrets not configured
SECRET = os.getenv("AUTH_SECRET")
REFRESH_SECRET = os.getenv("REFRESH_SECRET")

if not SECRET or SECRET == "CHANGE_ME":
    if os.getenv("ENVIRONMENT") == "production":
        raise RuntimeError("AUTH_SECRET must be set to a strong secret in production")
    else:
        # Development fallback with warning
        SECRET = "dev-only-secret-do-not-use-in-production"
        print("⚠️  WARNING: Using insecure AUTH_SECRET for development")

if not REFRESH_SECRET or REFRESH_SECRET == "CHANGE_ME_REFRESH":
    if os.getenv("ENVIRONMENT") == "production":
        raise RuntimeError("REFRESH_SECRET must be set to a strong secret in production")
    else:
        REFRESH_SECRET = "dev-only-refresh-secret"
        print("⚠️  WARNING: Using insecure REFRESH_SECRET for development")

# Minimum secret length validation
if len(SECRET) < 32:
    raise ValueError("AUTH_SECRET must be at least 32 characters")
if len(REFRESH_SECRET) < 32:
    raise ValueError("REFRESH_SECRET must be at least 32 characters")
```

**Step 3: Environment Configuration**

```bash
# .env.production (DO NOT COMMIT)
ENVIRONMENT=production

# Authentication Secrets (CRITICAL - Generate with scripts/generate_secrets.py)
AUTH_SECRET=<generated-secret-64-chars>
REFRESH_SECRET=<generated-refresh-secret-64-chars>
ENCRYPTION_KEY=<generated-fernet-key>

# Database (use connection pooling and SSL)
DATABASE_URL=postgresql+psycopg2://user:pass@postgres:5432/app_db?sslmode=require

# Redis (use password protection)
REDIS_URL=redis://:strong-redis-password@redis:6379

# API Keys (encrypted at rest)
OPENAI_API_KEY_ENCRYPTED=<encrypted-key>
ANTHROPIC_API_KEY_ENCRYPTED=<encrypted-key>
```

**Step 4: Docker Secrets Integration**

```yaml
# docker/docker-compose.prod.yml
services:
  api:
    secrets:
      - auth_secret
      - refresh_secret
      - database_password
      - redis_password
    environment:
      - AUTH_SECRET_FILE=/run/secrets/auth_secret
      - REFRESH_SECRET_FILE=/run/secrets/refresh_secret
      - DATABASE_PASSWORD_FILE=/run/secrets/database_password
      - REDIS_PASSWORD_FILE=/run/secrets/redis_password

secrets:
  auth_secret:
    external: true
  refresh_secret:
    external: true
  database_password:
    external: true
  redis_password:
    external: true
```

```python
# modules/config/secrets_loader.py - NEW FILE
import os
from typing import Optional

def load_secret(env_var_name: str, secret_file_env: Optional[str] = None) -> str:
    """
    Load secret from environment variable or Docker secret file.
    Priority: Docker secret > Environment variable
    """
    # Try Docker secret first
    secret_file_path = os.getenv(f"{env_var_name}_FILE")
    if secret_file_path and os.path.exists(secret_file_path):
        with open(secret_file_path, 'r') as f:
            return f.read().strip()
    
    # Fallback to environment variable
    secret = os.getenv(env_var_name)
    if not secret:
        raise ValueError(f"Secret {env_var_name} not found in environment or secret file")
    
    return secret
```

---

### 1.2 Database Security Hardening

**Priority:** CRITICAL

#### Current Issues:
- Database credentials in plaintext
- No connection encryption in development
- Weak password requirements

#### Solution:

**Step 1: Secure Database Credentials**

```sql
-- PostgreSQL security hardening

-- 1. Create restricted database user (not postgres superuser)
CREATE USER laborforge_app WITH ENCRYPTED PASSWORD '<strong-password-64-chars>';

-- 2. Grant minimal required permissions
GRANT CONNECT ON DATABASE app_db TO laborforge_app;
GRANT USAGE ON SCHEMA public TO laborforge_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO laborforge_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO laborforge_app;

-- 3. Revoke superuser privileges
ALTER USER laborforge_app WITH NOSUPERUSER NOCREATEDB NOCREATEROLE;

-- 4. Enable row-level security on sensitive tables
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversations ENABLE ROW LEVEL SECURITY;
ALTER TABLE agent_memories ENABLE ROW LEVEL SECURITY;

-- 5. Create RLS policies
CREATE POLICY user_isolation ON users
    USING (id = current_setting('app.current_user_id')::INTEGER);

CREATE POLICY ecosystem_isolation ON conversations
    USING (ecosystem_id = current_setting('app.current_ecosystem_id')::INTEGER);
```

**Step 2: Enable SSL/TLS for Database Connections**

```python
# modules/database.py - UPDATE
from sqlalchemy import create_engine, event
from sqlalchemy.pool import NullPool
import ssl

def create_production_engine(database_url: str):
    """Create database engine with production security settings"""
    
    # SSL context for PostgreSQL
    ssl_context = ssl.create_default_context(cafile="/path/to/ca-cert.pem")
    ssl_context.check_hostname = True
    ssl_context.verify_mode = ssl.CERT_REQUIRED
    
    engine = create_engine(
        database_url,
        pool_size=20,
        max_overflow=30,
        pool_pre_ping=True,
        pool_recycle=3600,
        connect_args={
            "sslmode": "verify-full",
            "sslcert": "/path/to/client-cert.pem",
            "sslkey": "/path/to/client-key.pem",
            "sslrootcert": "/path/to/ca-cert.pem",
            "connect_timeout": 10,
            "application_name": "laborforge-api",
        },
        echo=False,  # Disable SQL logging in production
        hide_parameters=True,  # Hide sensitive parameters in logs
    )
    
    # Set session parameters for security
    @event.listens_for(engine, "connect")
    def set_session_parameters(dbapi_conn, connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("SET SESSION statement_timeout = '30s'")
        cursor.execute("SET SESSION lock_timeout = '10s'")
        cursor.close()
    
    return engine

# Use different engines for dev vs. prod
if os.getenv("ENVIRONMENT") == "production":
    engine = create_production_engine(DATABASE_URL)
else:
    engine = create_engine(DATABASE_URL, echo=True)
```

**Step 3: Database Backup and Encryption**

```bash
# scripts/db_backup_encrypted.sh
#!/bin/bash

set -e

BACKUP_DIR="/secure/backups"
BACKUP_FILE="laborforge_backup_$(date +%Y%m%d_%H%M%S).sql.gpg"
GPG_RECIPIENT="backup@laborforge.com"

# Create encrypted backup
docker exec postgres-1 pg_dump -U postgres app_db | \
    gpg --encrypt --recipient "$GPG_RECIPIENT" \
    > "$BACKUP_DIR/$BACKUP_FILE"

# Verify backup
echo "✅ Backup created: $BACKUP_FILE"

# Retain only last 30 days
find "$BACKUP_DIR" -name "*.sql.gpg" -mtime +30 -delete
```

---

### 1.3 API Security Hardening

**Priority:** CRITICAL

#### Step 1: Implement Rate Limiting (All Endpoints)

```python
# modules/middleware/rate_limiting.py - NEW FILE
from fastapi import Request, HTTPException, status
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
import redis
from typing import Callable

# Redis-backed rate limiter for distributed deployments
redis_client = redis.from_url(os.getenv("REDIS_URL"), decode_responses=True)

limiter = Limiter(
    key_func=get_remote_address,
    storage_uri=os.getenv("REDIS_URL"),
    strategy="fixed-window",
)

# Production rate limits
RATE_LIMITS = {
    "auth_login": "5/minute",  # Prevent brute force
    "auth_register": "3/hour",  # Prevent account spam
    "auth_refresh": "10/minute",
    "api_read": "100/minute",
    "api_write": "50/minute",
    "api_delete": "20/minute",
    "chat": "30/minute",
    "embedding": "50/minute",
    "file_upload": "10/minute",
    "admin": "200/minute",
}

def get_rate_limit_key(request: Request, user_id: int = None):
    """Generate rate limit key based on user or IP"""
    if user_id:
        return f"user_{user_id}"
    return get_remote_address(request)

@limiter.limit(RATE_LIMITS["auth_login"])
async def rate_limit_login(request: Request):
    """Rate limit login attempts"""
    pass
```

**Update authentication endpoints:**

```python
# modules/api/auth.py - UPDATE
from modules.middleware.rate_limiting import limiter, RATE_LIMITS

@router.post("/auth/login", tags=["auth"])
@limiter.limit(RATE_LIMITS["auth_login"])
async def custom_login(
    request: Request,  # Required for rate limiting
    login_data: LoginRequest,
):
    # Implementation...
    pass

@router.post("/auth/register", tags=["auth"])
@limiter.limit(RATE_LIMITS["auth_register"])
async def custom_register(
    request: Request,
    register_data: RegisterRequest,
):
    # Implementation...
    pass
```

#### Step 2: Input Validation and Sanitization

```python
# modules/security/input_validation.py - NEW FILE
import re
import html
from typing import Any, Dict, List
from pydantic import BaseModel, validator

class SecurityConfig:
    """Security validation configuration"""
    
    MAX_STRING_LENGTH = 10000
    MAX_ARRAY_SIZE = 1000
    MAX_OBJECT_DEPTH = 10
    
    BLOCKED_PATTERNS = [
        r'<script[^>]*>.*?</script>',  # XSS
        r'javascript:',  # XSS
        r'on\w+\s*=',  # Event handlers
        r'<iframe',  # Clickjacking
        r'DROP\s+TABLE',  # SQL injection
        r'UNION\s+SELECT',  # SQL injection
        r'\.\./\.\.',  # Path traversal
        r'eval\(',  # Code injection
        r'exec\(',  # Code injection
    ]

def sanitize_string(value: str) -> str:
    """Sanitize string input"""
    if not isinstance(value, str):
        return value
    
    # Check length
    if len(value) > SecurityConfig.MAX_STRING_LENGTH:
        raise ValueError(f"String exceeds maximum length of {SecurityConfig.MAX_STRING_LENGTH}")
    
    # Check for malicious patterns
    for pattern in SecurityConfig.BLOCKED_PATTERNS:
        if re.search(pattern, value, re.IGNORECASE):
            raise ValueError(f"Input contains blocked pattern")
    
    # HTML escape
    value = html.escape(value)
    
    # Remove null bytes
    value = value.replace('\x00', '')
    
    return value.strip()

def sanitize_dict(data: Dict[str, Any], depth: int = 0) -> Dict[str, Any]:
    """Recursively sanitize dictionary"""
    if depth > SecurityConfig.MAX_OBJECT_DEPTH:
        raise ValueError(f"Object depth exceeds maximum of {SecurityConfig.MAX_OBJECT_DEPTH}")
    
    return {
        sanitize_string(k): sanitize_any(v, depth + 1)
        for k, v in data.items()
    }

def sanitize_list(data: List[Any], depth: int = 0) -> List[Any]:
    """Sanitize list"""
    if len(data) > SecurityConfig.MAX_ARRAY_SIZE:
        raise ValueError(f"Array size exceeds maximum of {SecurityConfig.MAX_ARRAY_SIZE}")
    
    return [sanitize_any(item, depth) for item in data]

def sanitize_any(value: Any, depth: int = 0) -> Any:
    """Sanitize any value"""
    if isinstance(value, str):
        return sanitize_string(value)
    elif isinstance(value, dict):
        return sanitize_dict(value, depth)
    elif isinstance(value, list):
        return sanitize_list(value, depth)
    else:
        return value

# Pydantic validator
def secure_string_validator(v: str) -> str:
    """Pydantic validator for secure strings"""
    return sanitize_string(v)
```

**Apply to all API models:**

```python
# modules/api/models.py - UPDATE ALL MODELS
from modules.security.input_validation import secure_string_validator

class AgentCreate(BaseModel):
    name: str
    description: Optional[str] = None
    
    _validate_name = validator('name', allow_reuse=True)(secure_string_validator)
    _validate_description = validator('description', allow_reuse=True)(secure_string_validator)

class ConversationCreate(BaseModel):
    title: str
    initial_message: Optional[str] = None
    
    _validate_title = validator('title', allow_reuse=True)(secure_string_validator)
    _validate_message = validator('initial_message', allow_reuse=True)(secure_string_validator)
```

---

## Phase 2: Authentication & Authorization Hardening (Week 2)

### 2.1 Multi-Factor Authentication (MFA)

```python
# modules/security/mfa.py - NEW FILE
import pyotp
import qrcode
from io import BytesIO
import base64
from typing import Tuple

class MFAService:
    """Multi-factor authentication service"""
    
    @staticmethod
    def generate_secret() -> str:
        """Generate TOTP secret"""
        return pyotp.random_base32()
    
    @staticmethod
    def generate_qr_code(user_email: str, secret: str) -> str:
        """Generate QR code for authenticator app"""
        totp = pyotp.TOTP(secret)
        provisioning_uri = totp.provisioning_uri(
            name=user_email,
            issuer_name="LaborForge"
        )
        
        qr = qrcode.QRCode(version=1, box_size=10, border=5)
        qr.add_data(provisioning_uri)
        qr.make(fit=True)
        
        img = qr.make_image(fill_color="black", back_color="white")
        buffer = BytesIO()
        img.save(buffer, format="PNG")
        
        return base64.b64encode(buffer.getvalue()).decode()
    
    @staticmethod
    def verify_token(secret: str, token: str) -> bool:
        """Verify TOTP token"""
        totp = pyotp.TOTP(secret)
        return totp.verify(token, valid_window=1)  # Allow 30s window
```

**Add to User model:**

```python
# modules/models.py - UPDATE User model
class User(Base):
    __tablename__ = "users"
    
    # Existing fields...
    
    # MFA fields
    mfa_enabled = Column(Boolean, default=False, nullable=False)
    mfa_secret = Column(String(32), nullable=True)  # Encrypted in production
    mfa_backup_codes = Column(JSON, nullable=True)  # Encrypted in production
    last_mfa_verification = Column(DateTime(timezone=True), nullable=True)
```

**MFA endpoints:**

```python
# modules/api/auth.py - ADD MFA ENDPOINTS

@router.post("/auth/mfa/enable", tags=["auth"])
async def enable_mfa(user: User = Depends(current_active_user), db: Session = Depends(get_db)):
    """Enable MFA for user"""
    mfa_service = MFAService()
    secret = mfa_service.generate_secret()
    qr_code = mfa_service.generate_qr_code(user.email, secret)
    
    # Store secret (encrypted in production)
    user.mfa_secret = secret
    user.mfa_enabled = False  # Not enabled until first verification
    db.commit()
    
    return {
        "secret": secret,
        "qr_code": qr_code,
        "message": "Scan QR code with authenticator app"
    }

@router.post("/auth/mfa/verify", tags=["auth"])
async def verify_mfa(
    token: str,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """Verify MFA token and complete setup"""
    if not user.mfa_secret:
        raise HTTPException(status_code=400, detail="MFA not initialized")
    
    mfa_service = MFAService()
    if not mfa_service.verify_token(user.mfa_secret, token):
        raise HTTPException(status_code=401, detail="Invalid MFA token")
    
    user.mfa_enabled = True
    user.last_mfa_verification = datetime.utcnow()
    db.commit()
    
    return {"message": "MFA enabled successfully"}

@router.post("/auth/login", tags=["auth"])
@limiter.limit(RATE_LIMITS["auth_login"])
async def custom_login(request: Request, login_data: LoginRequest):
    """Login with MFA support"""
    # ... existing authentication ...
    
    # Check if MFA required
    if user.mfa_enabled:
        if not login_data.mfa_token:
            return {
                "mfa_required": True,
                "temp_token": generate_temp_token(user.id)
            }
        
        # Verify MFA token
        mfa_service = MFAService()
        if not mfa_service.verify_token(user.mfa_secret, login_data.mfa_token):
            raise HTTPException(status_code=401, detail="Invalid MFA token")
    
    # ... return access tokens ...
```

### 2.2 Session Management

```python
# modules/security/session_manager.py - NEW FILE
import uuid
from datetime import datetime, timedelta
from typing import Optional, Dict, Any
import redis
import json

class SessionManager:
    """Secure session management with Redis"""
    
    def __init__(self, redis_client: redis.Redis):
        self.redis = redis_client
        self.session_timeout = timedelta(hours=24)
        self.max_sessions_per_user = 5  # Limit concurrent sessions
    
    def create_session(self, user_id: int, metadata: Dict[str, Any]) -> str:
        """Create new session"""
        session_id = str(uuid.uuid4())
        
        session_data = {
            "user_id": user_id,
            "created_at": datetime.utcnow().isoformat(),
            "last_activity": datetime.utcnow().isoformat(),
            "ip_address": metadata.get("ip_address"),
            "user_agent": metadata.get("user_agent"),
            "metadata": metadata
        }
        
        # Store session
        session_key = f"session:{session_id}"
        self.redis.setex(
            session_key,
            int(self.session_timeout.total_seconds()),
            json.dumps(session_data)
        )
        
        # Track user sessions
        user_sessions_key = f"user_sessions:{user_id}"
        self.redis.sadd(user_sessions_key, session_id)
        
        # Enforce session limit
        self._enforce_session_limit(user_id)
        
        return session_id
    
    def validate_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Validate and refresh session"""
        session_key = f"session:{session_id}"
        session_data = self.redis.get(session_key)
        
        if not session_data:
            return None
        
        session = json.loads(session_data)
        
        # Update last activity
        session["last_activity"] = datetime.utcnow().isoformat()
        self.redis.setex(
            session_key,
            int(self.session_timeout.total_seconds()),
            json.dumps(session)
        )
        
        return session
    
    def revoke_session(self, session_id: str):
        """Revoke specific session"""
        session_key = f"session:{session_id}"
        session_data = self.redis.get(session_key)
        
        if session_data:
            session = json.loads(session_data)
            user_id = session["user_id"]
            
            # Remove from user sessions
            self.redis.srem(f"user_sessions:{user_id}", session_id)
            
            # Delete session
            self.redis.delete(session_key)
    
    def revoke_all_sessions(self, user_id: int):
        """Revoke all sessions for user"""
        user_sessions_key = f"user_sessions:{user_id}"
        session_ids = self.redis.smembers(user_sessions_key)
        
        for session_id in session_ids:
            self.redis.delete(f"session:{session_id}")
        
        self.redis.delete(user_sessions_key)
    
    def _enforce_session_limit(self, user_id: int):
        """Enforce maximum concurrent sessions"""
        user_sessions_key = f"user_sessions:{user_id}"
        session_ids = list(self.redis.smembers(user_sessions_key))
        
        if len(session_ids) > self.max_sessions_per_user:
            # Remove oldest sessions
            sessions_to_remove = len(session_ids) - self.max_sessions_per_user
            for session_id in session_ids[:sessions_to_remove]:
                self.revoke_session(session_id)
```

---

## Phase 3: Infrastructure Security (Week 3)

### 3.1 Container Security

```dockerfile
# docker/Dockerfile.prod - SECURE PRODUCTION DOCKERFILE
FROM python:3.11-slim as builder

# Security: Run as non-root user
RUN groupadd -r appuser && useradd -r -g appuser appuser

# Security: Only install required packages
WORKDIR /app
COPY requirements.txt .
RUN pip install --user --no-cache-dir -r requirements.txt

# Production stage
FROM python:3.11-slim

# Security: Install security updates
RUN apt-get update && \
    apt-get upgrade -y && \
    apt-get install -y --no-install-recommends \
        ca-certificates && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

# Security: Copy only built dependencies
COPY --from=builder /root/.local /root/.local
ENV PATH=/root/.local/bin:$PATH

# Security: Set working directory
WORKDIR /app

# Security: Copy only necessary files (no .git, tests, docs)
COPY modules/ ./modules/
COPY runtime/ ./runtime/
COPY alembic/ ./alembic/
COPY alembic.ini .

# Security: Create non-root user
RUN groupadd -r appuser && \
    useradd -r -g appuser appuser && \
    chown -R appuser:appuser /app

# Security: Switch to non-root user
USER appuser

# Security: Healthcheck
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"

# Security: Expose only necessary port
EXPOSE 8000

# Security: Use exec form
CMD ["uvicorn", "runtime.api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4"]
```

**Container scanning:**

```bash
# scripts/scan_containers.sh
#!/bin/bash

# Scan Docker images for vulnerabilities
echo "🔍 Scanning Docker images for vulnerabilities..."

# Using Trivy (install: https://aquasecurity.github.io/trivy/)
trivy image --severity HIGH,CRITICAL laborforge-api:latest
trivy image --severity HIGH,CRITICAL laborforge-frontend:latest

# Using Grype (alternative)
grype laborforge-api:latest
grype laborforge-frontend:latest

# Check for misconfigurations
trivy config docker/
```

### 3.2 Network Security

```yaml
# docker/docker-compose.prod.yml - SECURE PRODUCTION CONFIG
services:
  # Nginx reverse proxy with security headers
  nginx:
    image: nginx:alpine
    ports:
      - "443:443"  # HTTPS only
      - "80:80"    # Redirect to HTTPS
    volumes:
      - ./nginx-prod.conf:/etc/nginx/nginx.conf:ro
      - ./ssl:/etc/nginx/ssl:ro
      - ./security-headers.conf:/etc/nginx/security-headers.conf:ro
    networks:
      - public
    depends_on:
      - api
    restart: always
    security_opt:
      - no-new-privileges:true
    cap_drop:
      - ALL
    cap_add:
      - NET_BIND_SERVICE

  # API backend (NOT exposed to public)
  api:
    build:
      context: ../
      dockerfile: docker/Dockerfile.prod
    networks:
      - backend
      - database
    security_opt:
      - no-new-privileges:true
      - seccomp:unconfined  # May need adjustment
    cap_drop:
      - ALL
    cap_add:
      - NET_BIND_SERVICE
    read_only: true
    tmpfs:
      - /tmp
      - /app/logs
    restart: always

  # PostgreSQL (isolated network)
  postgres:
    image: pgvector/pgvector:pg15
    networks:
      - database
    environment:
      - POSTGRES_PASSWORD_FILE=/run/secrets/postgres_password
    secrets:
      - postgres_password
    volumes:
      - postgres_data:/var/lib/postgresql/data:rw
      - ./postgresql.conf:/etc/postgresql/postgresql.conf:ro
    command: postgres -c config_file=/etc/postgresql/postgresql.conf
    security_opt:
      - no-new-privileges:true
    restart: always

  # Redis (isolated network, password protected)
  redis:
    image: redis:7-alpine
    networks:
      - backend
    command: >
      redis-server
      --requirepass ${REDIS_PASSWORD}
      --maxmemory 512mb
      --maxmemory-policy allkeys-lru
      --appendonly yes
      --dir /data
      --save 900 1
      --save 300 10
      --save 60 10000
    volumes:
      - redis_data:/data:rw
    security_opt:
      - no-new-privileges:true
    restart: always

networks:
  public:
    driver: bridge
  backend:
    driver: bridge
    internal: true  # No external access
  database:
    driver: bridge
    internal: true  # No external access

volumes:
  postgres_data:
    driver: local
  redis_data:
    driver: local

secrets:
  postgres_password:
    external: true
  redis_password:
    external: true
```

**Nginx security configuration:**

```nginx
# docker/nginx-prod.conf
user nginx;
worker_processes auto;
error_log /var/log/nginx/error.log warn;
pid /var/run/nginx.pid;

events {
    worker_connections 1024;
    use epoll;
    multi_accept on;
}

http {
    include /etc/nginx/mime.types;
    default_type application/octet-stream;
    
    # Security: Hide Nginx version
    server_tokens off;
    
    # Security: Buffer sizes
    client_body_buffer_size 1M;
    client_max_body_size 10M;
    client_header_buffer_size 1k;
    large_client_header_buffers 4 8k;
    
    # Security: Timeouts
    client_body_timeout 10s;
    client_header_timeout 10s;
    keepalive_timeout 65s;
    send_timeout 10s;
    
    # Performance
    sendfile on;
    tcp_nopush on;
    tcp_nodelay on;
    
    # Gzip
    gzip on;
    gzip_vary on;
    gzip_min_length 1000;
    gzip_types text/plain text/css application/json application/javascript;
    
    # Rate limiting zones
    limit_req_zone $binary_remote_addr zone=general:10m rate=10r/s;
    limit_req_zone $binary_remote_addr zone=auth:10m rate=5r/m;
    limit_req_zone $binary_remote_addr zone=api:10m rate=100r/m;
    
    # Connection limiting
    limit_conn_zone $binary_remote_addr zone=addr:10m;
    limit_conn addr 10;
    
    # HTTP -> HTTPS redirect
    server {
        listen 80;
        listen [::]:80;
        server_name _;
        
        # Allow Let's Encrypt challenges
        location /.well-known/acme-challenge/ {
            root /var/www/certbot;
        }
        
        # Redirect all other traffic
        location / {
            return 301 https://$host$request_uri;
        }
    }
    
    # HTTPS server
    server {
        listen 443 ssl http2;
        listen [::]:443 ssl http2;
        server_name yourdomain.com www.yourdomain.com;
        
        # SSL Configuration
        ssl_certificate /etc/nginx/ssl/fullchain.pem;
        ssl_certificate_key /etc/nginx/ssl/privkey.pem;
        ssl_session_timeout 1d;
        ssl_session_cache shared:SSL:50m;
        ssl_session_tickets off;
        
        # Modern SSL configuration
        ssl_protocols TLSv1.2 TLSv1.3;
        ssl_ciphers 'ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384:ECDHE-ECDSA-CHACHA20-POLY1305:ECDHE-RSA-CHACHA20-POLY1305:DHE-RSA-AES128-GCM-SHA256:DHE-RSA-AES256-GCM-SHA384';
        ssl_prefer_server_ciphers off;
        
        # OCSP Stapling
        ssl_stapling on;
        ssl_stapling_verify on;
        ssl_trusted_certificate /etc/nginx/ssl/chain.pem;
        resolver 8.8.8.8 8.8.4.4 valid=300s;
        resolver_timeout 5s;
        
        # Security Headers
        include /etc/nginx/security-headers.conf;
        
        # Frontend
        location / {
            proxy_pass http://frontend:3000;
            proxy_http_version 1.1;
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection 'upgrade';
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
            proxy_cache_bypass $http_upgrade;
            
            # Rate limiting
            limit_req zone=general burst=20 nodelay;
        }
        
        # API endpoints
        location /api/ {
            proxy_pass http://api:8000;
            proxy_http_version 1.1;
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
            
            # Rate limiting
            limit_req zone=api burst=50 nodelay;
            
            # Timeouts
            proxy_connect_timeout 30s;
            proxy_send_timeout 30s;
            proxy_read_timeout 30s;
        }
        
        # Auth endpoints (stricter rate limiting)
        location /api/auth/ {
            proxy_pass http://api:8000;
            proxy_http_version 1.1;
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
            
            # Strict rate limiting for auth
            limit_req zone=auth burst=5 nodelay;
        }
        
        # WebSocket support
        location /api/voice {
            proxy_pass http://api:8000;
            proxy_http_version 1.1;
            proxy_set_header Upgrade $http_upgrade;
            proxy_set_header Connection "upgrade";
            proxy_set_header Host $host;
            proxy_set_header X-Real-IP $remote_addr;
            proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
            proxy_set_header X-Forwarded-Proto $scheme;
            proxy_read_timeout 3600s;
            proxy_send_timeout 3600s;
        }
    }
}
```

**Security headers:**

```nginx
# docker/security-headers.conf
# Security Headers

# Prevent clickjacking
add_header X-Frame-Options "DENY" always;

# XSS Protection (legacy browsers)
add_header X-XSS-Protection "1; mode=block" always;

# Prevent MIME sniffing
add_header X-Content-Type-Options "nosniff" always;

# Referrer Policy
add_header Referrer-Policy "strict-origin-when-cross-origin" always;

# Content Security Policy
add_header Content-Security-Policy "default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; font-src 'self' data:; connect-src 'self' https://api.openai.com https://api.anthropic.com; frame-ancestors 'none'; base-uri 'self'; form-action 'self';" always;

# HSTS (Force HTTPS for 1 year)
add_header Strict-Transport-Security "max-age=31536000; includeSubDomains; preload" always;

# Permissions Policy
add_header Permissions-Policy "geolocation=(), microphone=(), camera=(), payment=(), usb=(), magnetometer=(), gyroscope=(), accelerometer=()" always;
```

---

## Phase 4: Monitoring & Incident Response (Week 4)

### 4.1 Security Monitoring

```python
# modules/security/security_monitor.py - NEW FILE
import logging
from typing import Dict, Any, List
from datetime import datetime, timedelta
from collections import defaultdict
import redis

logger = logging.getLogger("security")

class SecurityMonitor:
    """Real-time security monitoring and alerting"""
    
    def __init__(self, redis_client: redis.Redis):
        self.redis = redis_client
        self.alert_thresholds = {
            "failed_login_attempts": 5,
            "rapid_api_calls": 100,
            "suspicious_ips": 10,
            "data_export_requests": 5,
        }
    
    def log_security_event(self, event_type: str, details: Dict[str, Any]):
        """Log security event"""
        event = {
            "event_type": event_type,
            "timestamp": datetime.utcnow().isoformat(),
            "details": details
        }
        
        logger.warning(f"SECURITY EVENT: {event_type}", extra=event)
        
        # Store in Redis for real-time analysis
        event_key = f"security_event:{event_type}:{datetime.utcnow().strftime('%Y%m%d%H')}"
        self.redis.incr(event_key)
        self.redis.expire(event_key, 3600)  # 1 hour TTL
        
        # Check for alert conditions
        self._check_alert_conditions(event_type, details)
    
    def _check_alert_conditions(self, event_type: str, details: Dict[str, Any]):
        """Check if alert should be triggered"""
        # Failed login attempts
        if event_type == "failed_login":
            ip = details.get("ip_address")
            email = details.get("email")
            
            # Track by IP
            ip_key = f"failed_login:ip:{ip}:hourly"
            self.redis.incr(ip_key)
            self.redis.expire(ip_key, 3600)
            
            if int(self.redis.get(ip_key) or 0) >= self.alert_thresholds["failed_login_attempts"]:
                self._trigger_alert("BRUTE_FORCE_ATTACK", {
                    "ip_address": ip,
                    "attempts": self.redis.get(ip_key),
                    "timeframe": "1 hour"
                })
                
                # Temporary IP ban
                self._ban_ip(ip, duration=3600)  # 1 hour
    
    def _trigger_alert(self, alert_type: str, details: Dict[str, Any]):
        """Trigger security alert"""
        alert = {
            "alert_type": alert_type,
            "severity": "HIGH",
            "timestamp": datetime.utcnow().isoformat(),
            "details": details
        }
        
        logger.critical(f"SECURITY ALERT: {alert_type}", extra=alert)
        
        # Send to monitoring system (Sentry, PagerDuty, etc.)
        self._send_to_monitoring(alert)
        
        # Send email notification
        self._send_alert_email(alert)
    
    def _ban_ip(self, ip_address: str, duration: int = 3600):
        """Temporarily ban IP address"""
        ban_key = f"banned_ip:{ip_address}"
        self.redis.setex(ban_key, duration, "1")
        
        logger.warning(f"IP BANNED: {ip_address} for {duration} seconds")
    
    def is_ip_banned(self, ip_address: str) -> bool:
        """Check if IP is banned"""
        return self.redis.exists(f"banned_ip:{ip_address}") > 0
    
    def _send_to_monitoring(self, alert: Dict[str, Any]):
        """Send alert to monitoring system"""
        # TODO: Integrate with Sentry, DataDog, etc.
        pass
    
    def _send_alert_email(self, alert: Dict[str, Any]):
        """Send alert email to security team"""
        # TODO: Integrate with email service
        pass
```

**Integrate with middleware:**

```python
# modules/middleware.py - UPDATE
from modules.security.security_monitor import SecurityMonitor
import redis

redis_client = redis.from_url(os.getenv("REDIS_URL"))
security_monitor = SecurityMonitor(redis_client)

class SecurityMiddleware(BaseHTTPMiddleware):
    """Security monitoring middleware"""
    
    async def dispatch(self, request: Request, call_next):
        # Check if IP is banned
        client_ip = request.client.host if request.client else None
        
        if client_ip and security_monitor.is_ip_banned(client_ip):
            logger.warning(f"Blocked request from banned IP: {client_ip}")
            return JSONResponse(
                status_code=403,
                content={"error": "Access denied"}
            )
        
        # Continue processing
        response = await call_next(request)
        
        # Log suspicious patterns
        if response.status_code == 401:
            security_monitor.log_security_event("failed_authentication", {
                "ip_address": client_ip,
                "path": request.url.path,
                "method": request.method
            })
        
        return response
```

### 4.2 Incident Response Plan

**Create incident response documentation:**

```markdown
# docs/security/INCIDENT_RESPONSE_PLAN.md

## Security Incident Response Plan

### Incident Severity Levels

**CRITICAL (P0):**
- Data breach or unauthorized access to sensitive data
- System-wide compromise
- Active exploitation of vulnerability
- **Response Time:** Immediate (< 15 minutes)

**HIGH (P1):**
- Failed login attack detected
- Suspected unauthorized access attempt
- DDoS attack in progress
- **Response Time:** < 1 hour

**MEDIUM (P2):**
- Vulnerability discovered
- Suspicious activity detected
- Configuration issue
- **Response Time:** < 4 hours

**LOW (P3):**
- Potential security issue
- Policy violation
- **Response Time:** < 24 hours

### Incident Response Team

- **Incident Commander:** [Name/Role]
- **Security Lead:** [Name/Role]
- **Technical Lead:** [Name/Role]
- **Communications Lead:** [Name/Role]

### Response Procedures

#### 1. Detection & Reporting
- Security alerts trigger via monitoring system
- Security team notified via PagerDuty/Slack
- Incident ticket created automatically

#### 2. Assessment
- Determine severity level
- Identify affected systems/data
- Document initial findings
- Escalate if necessary

#### 3. Containment
- **Immediate Actions:**
  - Isolate affected systems
  - Revoke compromised credentials
  - Block malicious IPs
  - Disable affected accounts

- **Short-term Containment:**
  - Deploy emergency patches
  - Implement temporary security controls
  - Monitor for continued activity

#### 4. Eradication
- Remove malicious code/access
- Patch vulnerabilities
- Reset compromised credentials
- Clean affected systems

#### 5. Recovery
- Restore systems from clean backups
- Verify system integrity
- Monitor for re-infection
- Gradual service restoration

#### 6. Post-Incident
- Document lessons learned
- Update security controls
- Conduct root cause analysis
- Implement preventive measures

### Emergency Contacts

```yaml
security_team:
  - name: Security Lead
    phone: "+1-XXX-XXX-XXXX"
    email: "security@laborforge.com"
    slack: "@security-lead"

  - name: CTO
    phone: "+1-XXX-XXX-XXXX"
    email: "cto@laborforge.com"
    slack: "@cto"

external_contacts:
  - name: Security Consultant
    phone: "+1-XXX-XXX-XXXX"
    email: "consultant@securityfirm.com"

  - name: Law Enforcement (if needed)
    phone: "FBI IC3: 1-800-CALL-FBI"
    url: "https://www.ic3.gov"
```

### Communication Templates

**Internal Communication:**
```
SECURITY INCIDENT ALERT
Severity: [P0/P1/P2/P3]
Status: [Detected/Contained/Resolved]

Summary: [Brief description]
Impact: [Affected systems/users]
Actions Taken: [Steps completed]
Next Steps: [Ongoing actions]

War Room: [Slack channel/Zoom link]
Incident Commander: [Name]
```

**User Communication (if breach):**
```
Subject: Important Security Notice - LaborForge

Dear [User Name],

We are writing to inform you of a security incident that may have affected your account...

[Specific details about incident]
[Steps we've taken]
[Steps users should take]

We take security very seriously and are taking all necessary measures...

For questions, please contact: security@laborforge.com
```
```

---

## Phase 5: Compliance & Documentation (Week 5)

### 5.1 GDPR/Privacy Compliance

```python
# modules/services/data_privacy_service.py - NEW FILE
from typing import List, Dict, Any
from sqlalchemy.orm import Session
from modules.models import User, Conversation, Agent, DataProcessingLog

class DataPrivacyService:
    """GDPR and privacy compliance service"""
    
    def __init__(self, db: Session):
        self.db = db
    
    def export_user_data(self, user_id: int) -> Dict[str, Any]:
        """Export all user data (GDPR Article 15 - Right of Access)"""
        user = self.db.query(User).filter(User.id == user_id).first()
        
        if not user:
            raise ValueError(f"User {user_id} not found")
        
        # Collect all user data
        data = {
            "personal_information": {
                "id": user.id,
                "email": user.email,
                "username": user.username,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "created_at": user.created_at.isoformat(),
                "last_login": user.last_login_at.isoformat() if user.last_login_at else None
            },
            "conversations": [
                {
                    "id": conv.id,
                    "title": conv.title,
                    "created_at": conv.created_at.isoformat(),
                    "messages": [
                        {
                            "role": msg.role,
                            "content": msg.content,
                            "timestamp": msg.timestamp.isoformat()
                        }
                        for msg in conv.messages
                    ]
                }
                for conv in user.conversations
            ],
            "ecosystems": [
                {
                    "id": m.ecosystem_id,
                    "role": m.role,
                    "joined_at": m.created_at.isoformat()
                }
                for m in user.memberships
            ],
            "export_date": datetime.utcnow().isoformat()
        }
        
        return data
    
    def delete_user_data(self, user_id: int, keep_anonymized: bool = True):
        """Delete user data (GDPR Article 17 - Right to Erasure)"""
        user = self.db.query(User).filter(User.id == user_id).first()
        
        if not user:
            raise ValueError(f"User {user_id} not found")
        
        if keep_anonymized:
            # Anonymize instead of delete (retain for statistics)
            user.email = f"deleted_user_{user.id}@anonymized.local"
            user.username = f"deleted_user_{user.id}"
            user.first_name = None
            user.last_name = None
            user.hashed_password = ""
            user.api_key = None
            user.is_active = False
            
            # Anonymize conversations
            for conv in user.conversations:
                for msg in conv.messages:
                    if msg.role == "user":
                        msg.content = "[Message deleted by user]"
            
            self.db.commit()
        else:
            # Hard delete (may violate data retention requirements)
            self.db.delete(user)
            self.db.commit()
        
        # Log data deletion
        self._log_data_processing("deletion", user_id, {
            "keep_anonymized": keep_anonymized
        })
    
    def _log_data_processing(self, operation: str, user_id: int, details: Dict[str, Any]):
        """Log data processing activities (GDPR Article 30)"""
        log_entry = DataProcessingLog(
            operation=operation,
            user_id=user_id,
            timestamp=datetime.utcnow(),
            details=details
        )
        self.db.add(log_entry)
        self.db.commit()
```

**Create privacy policy API:**

```python
# modules/api/privacy.py - NEW FILE
from fastapi import APIRouter, Depends, BackgroundTasks
from sqlalchemy.orm import Session
from modules.database import get_db
from modules.api.auth import current_active_user
from modules.models import User
from modules.services.data_privacy_service import DataPrivacyService

router = APIRouter(prefix="/api/privacy", tags=["Privacy"])

@router.get("/export-data")
async def export_my_data(
    background_tasks: BackgroundTasks,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """Request data export (GDPR compliant)"""
    privacy_service = DataPrivacyService(db)
    
    # Generate export in background
    background_tasks.add_task(
        privacy_service.export_user_data,
        user.id
    )
    
    return {
        "message": "Data export initiated. You will receive an email when ready.",
        "estimated_time": "15 minutes"
    }

@router.delete("/delete-account")
async def delete_my_account(
    keep_anonymized: bool = True,
    user: User = Depends(current_active_user),
    db: Session = Depends(get_db)
):
    """Delete user account (GDPR compliant)"""
    privacy_service = DataPrivacyService(db)
    
    privacy_service.delete_user_data(user.id, keep_anonymized=keep_anonymized)
    
    return {
        "message": "Account deletion completed",
        "anonymized": keep_anonymized
    }
```

---

## Deployment Checklist

### Pre-Production Security Audit

- [ ] **Secrets Management**
  - [ ] All secrets rotated to production values
  - [ ] No hardcoded secrets in code
  - [ ] Secrets stored in secure vault (AWS Secrets Manager, HashiCorp Vault)
  - [ ] Docker secrets configured

- [ ] **Authentication & Authorization**
  - [ ] MFA enabled for admin accounts
  - [ ] Password complexity requirements enforced
  - [ ] Session management implemented
  - [ ] JWT token expiration configured (< 1 hour)
  - [ ] Refresh token rotation enabled

- [ ] **Database Security**
  - [ ] SSL/TLS enabled for connections
  - [ ] Minimal privilege database user
  - [ ] Row-level security policies active
  - [ ] Automated encrypted backups configured
  - [ ] Connection pooling limits set

- [ ] **API Security**
  - [ ] Rate limiting on all endpoints
  - [ ] Input validation on all parameters
  - [ ] CORS properly configured
  - [ ] API versioning implemented
  - [ ] Request size limits enforced

- [ ] **Infrastructure Security**
  - [ ] Containers run as non-root
  - [ ] Container images scanned for vulnerabilities
  - [ ] Network segmentation (public/backend/database)
  - [ ] Firewall rules configured
  - [ ] SSL/TLS certificates valid and auto-renewing

- [ ] **Monitoring & Alerting**
  - [ ] Security event logging enabled
  - [ ] Real-time alerting configured
  - [ ] Log retention policy set (90 days minimum)
  - [ ] Incident response plan documented
  - [ ] Security team contacts updated

- [ ] **Compliance**
  - [ ] Privacy policy published
  - [ ] Terms of service published
  - [ ] GDPR data export implemented
  - [ ] GDPR data deletion implemented
  - [ ] Cookie consent implemented

- [ ] **Testing**
  - [ ] Penetration testing completed
  - [ ] Vulnerability scanning passed
  - [ ] Load testing passed with security features
  - [ ] Security regression tests passing
  - [ ] Failed login brute force testing

- [ ] **Documentation**
  - [ ] Security architecture documented
  - [ ] Incident response plan documented
  - [ ] Runbooks for security incidents
  - [ ] Security training materials
  - [ ] API security documentation

---

## Security Maintenance (Ongoing)

### Daily Tasks
- Monitor security alerts
- Review failed login attempts
- Check for unusual API activity

### Weekly Tasks
- Review security logs
- Update security rules based on patterns
- Check for new CVEs affecting dependencies

### Monthly Tasks
- Rotate secrets and keys
- Security patch deployment
- Security metrics review
- Vulnerability scanning
- Access control audit

### Quarterly Tasks
- Comprehensive security audit
- Penetration testing
- Security training for team
- Incident response drill
- Compliance review

---

## Emergency Procedures

### Security Breach Response

```bash
# 1. IMMEDIATE CONTAINMENT
# Revoke all user sessions
docker exec -it api-1 python scripts/security/revoke_all_sessions.py

# 2. BLOCK MALICIOUS IPS
# Add to Nginx config
docker exec -it nginx-1 sh -c "echo 'deny <IP_ADDRESS>;' >> /etc/nginx/blocked_ips.conf"
docker exec -it nginx-1 nginx -s reload

# 3. FORCE PASSWORD RESET
docker exec -it api-1 python scripts/security/force_password_reset.py --all-users

# 4. ROTATE SECRETS
python scripts/security/rotate_all_secrets.py --environment production

# 5. AUDIT LOGS
docker exec -it api-1 python scripts/security/audit_security_logs.py --since "2025-01-01" --output /secure/audit_report.json
```

---

## Additional Resources

### Security Tools
- **Secrets Management:** HashiCorp Vault, AWS Secrets Manager
- **Container Scanning:** Trivy, Grype, Snyk
- **Vulnerability Scanning:** OWASP ZAP, Burp Suite
- **Monitoring:** Sentry, DataDog, New Relic
- **WAF:** Cloudflare, AWS WAF, ModSecurity
- **SIEM:** Splunk, ELK Stack, Sumo Logic

### Security Standards & Frameworks
- OWASP Top 10
- CIS Benchmarks
- NIST Cybersecurity Framework
- ISO 27001
- SOC 2 Type II
- GDPR Compliance

### Training Resources
- OWASP WebGoat (https://owasp.org/www-project-webgoat/)
- Security training videos for team
- Incident response tabletop exercises

---

**Document Version:** 1.0  
**Last Updated:** 2025-10-29  
**Next Review:** 2025-12-01  
**Owner:** Security Team  
**Classification:** Internal - Confidential
