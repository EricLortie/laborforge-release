# LaborForge Security Guide

> **Historical document.** Authored at an earlier stage of the
> platform's development. Some examples reference env vars
> (e.g. `SECRET_KEY`) that the shipped code does not read — the
> current canonical names are `AUTH_SECRET` (JWT signing),
> `APP_SECRET` (encryption-at-rest KDF), and
> `INTERNAL_SERVICE_JWT_SECRET` (service-to-service). The
> authoritative current references are:
>
> - [`SECURITY.md`](../../SECURITY.md) (repo root) — threat model
>   and disclosure flow.
> - [`docs/architecture/CREDENTIAL_ARCHITECTURE.md`](../architecture/CREDENTIAL_ARCHITECTURE.md)
>   — credential architecture, trust-domain table, container
>   responsibilities, troubleshooting.
> - [`docker/env.template`](../../docker/env.template) — every
>   required env var with inline explanations.
>
> Treat the sections below as supplementary commentary; cross-
> reference against the authoritative docs before applying the
> patterns described here.

## Overview

This document outlines the security architecture, best practices, and implementation details for the LaborForge platform.

## Security Architecture

### 1. Authentication System

#### JWT-Based Authentication
```python
# modules/auth.py
from datetime import datetime, timedelta
from typing import Optional
from jose import JWTError, jwt
from passlib.context import CryptContext
from fastapi import HTTPException, status, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

# Configuration
SECRET_KEY = os.getenv("SECRET_KEY", "your-secret-key")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30

# Password hashing
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
security = HTTPBearer()

class AuthManager:
    def __init__(self):
        self.secret_key = SECRET_KEY
        self.algorithm = ALGORITHM
        self.access_token_expire_minutes = ACCESS_TOKEN_EXPIRE_MINUTES
    
    def verify_password(self, plain_password: str, hashed_password: str) -> bool:
        """Verify password against hash."""
        return pwd_context.verify(plain_password, hashed_password)
    
    def get_password_hash(self, password: str) -> str:
        """Generate password hash."""
        return pwd_context.hash(password)
    
    def create_access_token(self, data: dict, expires_delta: Optional[timedelta] = None) -> str:
        """Create JWT access token."""
        to_encode = data.copy()
        if expires_delta:
            expire = datetime.utcnow() + expires_delta
        else:
            expire = datetime.utcnow() + timedelta(minutes=self.access_token_expire_minutes)
        
        to_encode.update({"exp": expire})
        encoded_jwt = jwt.encode(to_encode, self.secret_key, algorithm=self.algorithm)
        return encoded_jwt
    
    def verify_token(self, token: str) -> dict:
        """Verify and decode JWT token."""
        try:
            payload = jwt.decode(token, self.secret_key, algorithms=[self.algorithm])
            return payload
        except JWTError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Could not validate credentials",
                headers={"WWW-Authenticate": "Bearer"},
            )

# Authentication endpoints
@router.post("/login")
async def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    """User login endpoint."""
    user = authenticate_user(db, form_data.username, form_data.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": user.email, "user_id": user.id, "roles": user.roles},
        expires_delta=access_token_expires
    )
    
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "email": user.email,
            "username": user.username,
            "is_superuser": user.is_superuser,
            "ecosystems": [membership.ecosystem_id for membership in user.ecosystem_memberships]
        }
    }
```

#### Password Security
```python
# Password validation
import re
from typing import Tuple

def validate_password(password: str) -> Tuple[bool, str]:
    """Validate password strength."""
    if len(password) < 8:
        return False, "Password must be at least 8 characters long"
    
    if not re.search(r"[A-Z]", password):
        return False, "Password must contain at least one uppercase letter"
    
    if not re.search(r"[a-z]", password):
        return False, "Password must contain at least one lowercase letter"
    
    if not re.search(r"\d", password):
        return False, "Password must contain at least one digit"
    
    if not re.search(r"[!@#$%^&*(),.?\":{}|<>]", password):
        return False, "Password must contain at least one special character"
    
    return True, "Password is valid"

# Password reset functionality
@router.post("/forgot-password")
async def forgot_password(email: str, db: Session = Depends(get_db)):
    """Send password reset email."""
    user = db.query(User).filter(User.email == email).first()
    if user:
        # Generate reset token
        reset_token = create_reset_token(user.email)
        
        # Send email (implement email service)
        send_password_reset_email(user.email, reset_token)
    
    # Always return success to prevent email enumeration
    return {"message": "If the email exists, a reset link has been sent"}

@router.post("/reset-password")
async def reset_password(token: str, new_password: str, db: Session = Depends(get_db)):
    """Reset password using token."""
    try:
        payload = verify_reset_token(token)
        user = db.query(User).filter(User.email == payload["email"]).first()
        
        if not user:
            raise HTTPException(status_code=400, detail="Invalid token")
        
        # Validate new password
        is_valid, message = validate_password(new_password)
        if not is_valid:
            raise HTTPException(status_code=400, detail=message)
        
        # Update password
        user.hashed_password = get_password_hash(new_password)
        db.commit()
        
        return {"message": "Password updated successfully"}
        
    except JWTError:
        raise HTTPException(status_code=400, detail="Invalid or expired token")
```

### 2. Authorization System

#### Role-Based Access Control (RBAC)
```python
# modules/auth.py
from enum import Enum
from typing import List, Optional

class UserRole(str, Enum):
    USER = "user"
    ADMIN = "admin"
    SUPERUSER = "superuser"

class Permission(str, Enum):
    READ_AGENTS = "read_agents"
    WRITE_AGENTS = "write_agents"
    DELETE_AGENTS = "delete_agents"
    READ_CONVERSATIONS = "read_conversations"
    WRITE_CONVERSATIONS = "write_conversations"
    DELETE_CONVERSATIONS = "delete_conversations"
    READ_ANALYTICS = "read_analytics"
    WRITE_ANALYTICS = "write_analytics"
    ADMIN_ACCESS = "admin_access"
    SUPERUSER_ACCESS = "superuser_access"

# Permission mapping
ROLE_PERMISSIONS = {
    UserRole.USER: [
        Permission.READ_AGENTS,
        Permission.READ_CONVERSATIONS,
        Permission.WRITE_CONVERSATIONS,
    ],
    UserRole.ADMIN: [
        Permission.READ_AGENTS,
        Permission.WRITE_AGENTS,
        Permission.READ_CONVERSATIONS,
        Permission.WRITE_CONVERSATIONS,
        Permission.READ_ANALYTICS,
        Permission.ADMIN_ACCESS,
    ],
    UserRole.SUPERUSER: [
        Permission.READ_AGENTS,
        Permission.WRITE_AGENTS,
        Permission.DELETE_AGENTS,
        Permission.READ_CONVERSATIONS,
        Permission.WRITE_CONVERSATIONS,
        Permission.DELETE_CONVERSATIONS,
        Permission.READ_ANALYTICS,
        Permission.WRITE_ANALYTICS,
        Permission.ADMIN_ACCESS,
        Permission.SUPERUSER_ACCESS,
    ]
}

def require_permission(permission: Permission):
    """Decorator to require specific permission."""
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            user = get_current_user()
            if not has_permission(user, permission):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Insufficient permissions"
                )
            return await func(*args, **kwargs)
        return wrapper
    return decorator

def has_permission(user: User, permission: Permission) -> bool:
    """Check if user has specific permission."""
    user_roles = [UserRole(role) for role in user.roles]
    
    for role in user_roles:
        if permission in ROLE_PERMISSIONS.get(role, []):
            return True
    
    return False

def require_ecosystem_membership(user: User, ecosystem_id: int, db: Session):
    """Require user to be member of specific ecosystem."""
    if user.is_superuser:
        return  # Superusers can access any ecosystem
    
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user.id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id
    ).first()
    
    if not membership:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not a member of this ecosystem"
        )
```

#### API Endpoint Protection
```python
# modules/api/agents.py
@router.get("", response_model=List[AgentResponseDTO])
@require_permission(Permission.READ_AGENTS)
async def list_agents(
    current_user: User = Depends(get_current_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db)
):
    """List agents in current ecosystem."""
    # Check ecosystem membership for non-superusers
    if not current_user.is_superuser:
        require_ecosystem_membership(current_user, ecosystem_id, db)
    
    agents = db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id).all()
    return agents

@router.post("", response_model=AgentResponseDTO)
@require_permission(Permission.WRITE_AGENTS)
async def create_agent(
    agent_data: CreateAgentRequest,
    current_user: User = Depends(get_current_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db)
):
    """Create new agent."""
    # Check ecosystem membership for non-superusers
    if not current_user.is_superuser:
        require_ecosystem_membership(current_user, ecosystem_id, db)
    
    agent = Agent(
        **agent_data.dict(),
        ecosystem_id=ecosystem_id,
        created_by_user_id=current_user.id
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent

@router.delete("/{agent_id}")
@require_permission(Permission.DELETE_AGENTS)
async def delete_agent(
    agent_id: int,
    current_user: User = Depends(get_current_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db)
):
    """Delete agent."""
    # Check ecosystem membership for non-superusers
    if not current_user.is_superuser:
        require_ecosystem_membership(current_user, ecosystem_id, db)
    
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.ecosystem_id == ecosystem_id
    ).first()
    
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    
    db.delete(agent)
    db.commit()
    return {"message": "Agent deleted successfully"}
```

### 3. Data Protection

#### Encryption
```python
# modules/encryption.py
from cryptography.fernet import Fernet
from base64 import b64encode, b64decode
import os

class EncryptionManager:
    def __init__(self):
        self.key = os.getenv("ENCRYPTION_KEY", Fernet.generate_key())
        self.cipher_suite = Fernet(self.key)
    
    def encrypt_data(self, data: str) -> str:
        """Encrypt sensitive data."""
        encrypted_data = self.cipher_suite.encrypt(data.encode())
        return b64encode(encrypted_data).decode()
    
    def decrypt_data(self, encrypted_data: str) -> str:
        """Decrypt sensitive data."""
        try:
            decoded_data = b64decode(encrypted_data.encode())
            decrypted_data = self.cipher_suite.decrypt(decoded_data)
            return decrypted_data.decode()
        except Exception as e:
            raise ValueError(f"Failed to decrypt data: {e}")

# API key encryption
class APIKeyManager:
    def __init__(self):
        self.encryption_manager = EncryptionManager()
    
    def encrypt_api_key(self, api_key: str) -> str:
        """Encrypt API key for storage."""
        return self.encryption_manager.encrypt_data(api_key)
    
    def decrypt_api_key(self, encrypted_key: str) -> str:
        """Decrypt API key for use."""
        return self.encryption_manager.decrypt_data(encrypted_key)
    
    def store_api_key(self, ecosystem_id: int, provider: str, api_key: str, db: Session):
        """Store encrypted API key."""
        encrypted_key = self.encrypt_api_key(api_key)
        
        # Check if key already exists
        existing_key = db.query(EcosystemAPIKey).filter(
            EcosystemAPIKey.ecosystem_id == ecosystem_id,
            EcosystemAPIKey.provider == provider
        ).first()
        
        if existing_key:
            existing_key.encrypted_key = encrypted_key
            existing_key.updated_at = datetime.utcnow()
        else:
            new_key = EcosystemAPIKey(
                ecosystem_id=ecosystem_id,
                provider=provider,
                encrypted_key=encrypted_key
            )
            db.add(new_key)
        
        db.commit()
    
    def get_api_key(self, ecosystem_id: int, provider: str, db: Session) -> Optional[str]:
        """Retrieve and decrypt API key."""
        api_key_record = db.query(EcosystemAPIKey).filter(
            EcosystemAPIKey.ecosystem_id == ecosystem_id,
            EcosystemAPIKey.provider == provider,
            EcosystemAPIKey.is_active == True
        ).first()
        
        if api_key_record:
            return self.decrypt_api_key(api_key_record.encrypted_key)
        
        return None
```

#### Data Sanitization
```python
# modules/utils.py
import html
import re
from typing import Any

def sanitize_input(data: Any) -> Any:
    """Sanitize user input to prevent XSS and injection attacks."""
    if isinstance(data, str):
        # Remove HTML tags
        data = re.sub(r'<[^>]+>', '', data)
        # Escape HTML entities
        data = html.escape(data)
        # Remove script tags
        data = re.sub(r'<script[^>]*>.*?</script>', '', data, flags=re.IGNORECASE | re.DOTALL)
        return data
    elif isinstance(data, dict):
        return {key: sanitize_input(value) for key, value in data.items()}
    elif isinstance(data, list):
        return [sanitize_input(item) for item in data]
    else:
        return data

def validate_email(email: str) -> bool:
    """Validate email format."""
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(pattern, email) is not None

def validate_username(username: str) -> bool:
    """Validate username format."""
    # Username must be 3-20 characters, alphanumeric and underscores only
    pattern = r'^[a-zA-Z0-9_]{3,20}$'
    return re.match(pattern, username) is not None

# Input validation decorator
def validate_input(func):
    """Decorator to validate and sanitize input."""
    @wraps(func)
    async def wrapper(*args, **kwargs):
        # Sanitize string arguments
        sanitized_args = tuple(sanitize_input(arg) if isinstance(arg, str) else arg for arg in args)
        sanitized_kwargs = {key: sanitize_input(value) if isinstance(value, str) else value 
                           for key, value in kwargs.items()}
        
        return await func(*sanitized_args, **sanitized_kwargs)
    return wrapper
```

### 4. API Security

#### Rate Limiting
```python
# modules/middleware.py
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from fastapi import Request, Response

limiter = Limiter(key_func=get_remote_address)

# Rate limiting configuration
RATE_LIMITS = {
    "auth": "10/minute",  # Login attempts
    "api": "100/minute",  # General API calls
    "chat": "50/minute",  # Chat messages
    "analytics": "20/minute",  # Analytics requests
}

@limiter.limit(RATE_LIMITS["auth"])
@router.post("/login")
async def login(request: Request, form_data: OAuth2PasswordRequestForm = Depends()):
    """Rate-limited login endpoint."""
    # Login implementation
    pass

@limiter.limit(RATE_LIMITS["api"])
@router.get("/agents")
async def list_agents(request: Request):
    """Rate-limited agents endpoint."""
    # Implementation
    pass

@limiter.limit(RATE_LIMITS["chat"])
@router.post("/conversations/{conversation_id}/messages")
async def send_message(request: Request, conversation_id: int):
    """Rate-limited message sending."""
    # Implementation
    pass

# Rate limit exceeded handler
@app.exception_handler(RateLimitExceeded)
async def ratelimit_handler(request: Request, exc: RateLimitExceeded):
    return _rate_limit_exceeded_handler(request, exc)
```

#### CORS Configuration
```python
# modules/middleware.py
from fastapi.middleware.cors import CORSMiddleware

# CORS configuration
CORS_ORIGINS = [
    "http://localhost:3000",  # Development
    "http://localhost",        # Production
    "https://laborforge.com",  # Production domain
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["X-Total-Count", "X-Page", "X-Limit"],
)
```

#### Request Validation
```python
# modules/validation.py
from pydantic import BaseModel, validator, Field
from typing import Optional

class CreateAgentRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: Optional[str] = Field(None, max_length=500)
    model: str = Field(..., regex=r'^[a-zA-Z0-9\-_]+$')
    provider: str = Field(..., regex=r'^[a-zA-Z0-9\-_]+$')
    system_prompt: Optional[str] = Field(None, max_length=2000)
    is_active: bool = True
    
    @validator('name')
    def validate_name(cls, v):
        if not v.strip():
            raise ValueError('Name cannot be empty')
        return v.strip()
    
    @validator('model')
    def validate_model(cls, v):
        allowed_models = ['gpt-4', 'gpt-3.5-turbo', 'claude-3', 'gemini-pro']
        if v not in allowed_models:
            raise ValueError(f'Model must be one of: {allowed_models}')
        return v
    
    @validator('provider')
    def validate_provider(cls, v):
        allowed_providers = ['openai', 'anthropic', 'gemini', 'ollama']
        if v not in allowed_providers:
            raise ValueError(f'Provider must be one of: {allowed_providers}')
        return v

class CreateConversationRequest(BaseModel):
    agent_id: int = Field(..., gt=0)
    title: str = Field(..., min_length=1, max_length=200)
    initial_message: Optional[str] = Field(None, max_length=1000)
    
    @validator('title')
    def validate_title(cls, v):
        if not v.strip():
            raise ValueError('Title cannot be empty')
        return v.strip()
```

### 5. Database Security

#### SQL Injection Prevention
```python
# Use parameterized queries
def get_agents_by_ecosystem(ecosystem_id: int, db: Session) -> List[Agent]:
    """Get agents by ecosystem using parameterized query."""
    return db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id).all()

# Avoid string concatenation
def get_agents_by_name(name: str, db: Session) -> List[Agent]:
    """Get agents by name using parameterized query."""
    return db.query(Agent).filter(Agent.name.ilike(f"%{name}%")).all()

# Use ORM methods instead of raw SQL
def get_user_by_email(email: str, db: Session) -> Optional[User]:
    """Get user by email using ORM."""
    return db.query(User).filter(User.email == email).first()
```

#### Database Connection Security
```python
# modules/database.py
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import ssl

# Secure database connection
def create_secure_engine(database_url: str):
    """Create database engine with security settings."""
    engine = create_engine(
        database_url,
        pool_size=20,
        max_overflow=30,
        pool_pre_ping=True,
        pool_recycle=3600,
        # SSL configuration for production
        connect_args={
            "sslmode": "require" if os.getenv("ENVIRONMENT") == "production" else "prefer"
        } if "postgresql" in database_url else {}
    )
    return engine

# Connection pooling with security
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=create_secure_engine(DATABASE_URL)
)
```

### 6. Logging and Monitoring

#### Security Event Logging
```python
# modules/logging_utils.py
import logging
import json
from datetime import datetime
from typing import Dict, Any

class SecurityLogger:
    def __init__(self):
        self.logger = logging.getLogger('security')
        self.logger.setLevel(logging.INFO)
        
        # File handler for security events
        file_handler = logging.FileHandler('logs/security.log')
        file_handler.setLevel(logging.INFO)
        
        formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        )
        file_handler.setFormatter(formatter)
        self.logger.addHandler(file_handler)
    
    def log_login_attempt(self, email: str, success: bool, ip_address: str):
        """Log login attempts."""
        event = {
            "event_type": "login_attempt",
            "email": email,
            "success": success,
            "ip_address": ip_address,
            "timestamp": datetime.utcnow().isoformat()
        }
        self.logger.info(json.dumps(event))
    
    def log_permission_denied(self, user_id: int, action: str, resource: str):
        """Log permission denied events."""
        event = {
            "event_type": "permission_denied",
            "user_id": user_id,
            "action": action,
            "resource": resource,
            "timestamp": datetime.utcnow().isoformat()
        }
        self.logger.warning(json.dumps(event))
    
    def log_suspicious_activity(self, user_id: int, activity: str, details: Dict[str, Any]):
        """Log suspicious activities."""
        event = {
            "event_type": "suspicious_activity",
            "user_id": user_id,
            "activity": activity,
            "details": details,
            "timestamp": datetime.utcnow().isoformat()
        }
        self.logger.error(json.dumps(event))

# Usage in authentication
security_logger = SecurityLogger()

@router.post("/login")
async def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
    request: Request = None
):
    """Login with security logging."""
    ip_address = request.client.host if request else "unknown"
    
    try:
        user = authenticate_user(db, form_data.username, form_data.password)
        if user:
            security_logger.log_login_attempt(form_data.username, True, ip_address)
            # Return success response
        else:
            security_logger.log_login_attempt(form_data.username, False, ip_address)
            raise HTTPException(status_code=401, detail="Invalid credentials")
    except Exception as e:
        security_logger.log_login_attempt(form_data.username, False, ip_address)
        raise
```

#### Audit Trail
```python
# modules/audit.py
from sqlalchemy import Column, Integer, String, DateTime, JSON, Text
from sqlalchemy.ext.declarative import declarative_base

Base = declarative_base()

class AuditLog(Base):
    __tablename__ = "audit_logs"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=True)
    action = Column(String, nullable=False)
    resource_type = Column(String, nullable=False)
    resource_id = Column(Integer, nullable=True)
    details = Column(JSON, nullable=True)
    ip_address = Column(String, nullable=True)
    user_agent = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

def log_audit_event(
    user_id: Optional[int],
    action: str,
    resource_type: str,
    resource_id: Optional[int] = None,
    details: Optional[Dict] = None,
    request: Optional[Request] = None,
    db: Session = None
):
    """Log audit event."""
    audit_log = AuditLog(
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        details=details,
        ip_address=request.client.host if request else None,
        user_agent=request.headers.get("user-agent") if request else None
    )
    
    if db:
        db.add(audit_log)
        db.commit()

# Audit decorator
def audit_action(action: str, resource_type: str):
    """Decorator to audit API actions."""
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            # Get current user and request
            current_user = kwargs.get('current_user')
            request = kwargs.get('request')
            db = kwargs.get('db')
            
            # Execute function
            result = await func(*args, **kwargs)
            
            # Log audit event
            if current_user and db:
                log_audit_event(
                    user_id=current_user.id,
                    action=action,
                    resource_type=resource_type,
                    details={"result": "success"},
                    request=request,
                    db=db
                )
            
            return result
        return wrapper
    return decorator

# Usage in API endpoints
@audit_action("create", "agent")
@router.post("", response_model=AgentResponseDTO)
async def create_agent(
    agent_data: CreateAgentRequest,
    current_user: User = Depends(get_current_user),
    request: Request = None,
    db: Session = Depends(get_db)
):
    """Create agent with audit logging."""
    # Implementation
    pass
```

### 7. Environment Security

#### Environment Variables
```bash
# .env.production
# Database
DATABASE_URL=postgresql://user:password@localhost:5432/laborforge?sslmode=require

# Authentication
SECRET_KEY=your-super-secret-key-here
ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=30

# External APIs (encrypted)
OPENAI_API_KEY=encrypted_key_here
ANTHROPIC_API_KEY=encrypted_key_here
GOOGLE_API_KEY=encrypted_key_here

# Security
ENCRYPTION_KEY=your-encryption-key-here
ENABLE_RATE_LIMITING=true
ENABLE_AUDIT_LOGGING=true
LOG_LEVEL=WARNING

# CORS
ALLOWED_ORIGINS=https://laborforge.com,https://www.laborforge.com

# Monitoring
SENTRY_DSN=your-sentry-dsn
```

#### Security Headers
```python
# modules/middleware.py
from fastapi import FastAPI
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.middleware.httpsredirect import HTTPSRedirectMiddleware

# Security headers middleware
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Add security headers to all responses."""
    response = await call_next(request)
    
    # Security headers
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self' 'unsafe-inline'"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    
    return response

# Trusted host middleware
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["laborforge.com", "www.laborforge.com", "localhost"]
)

# HTTPS redirect in production
if os.getenv("ENVIRONMENT") == "production":
    app.add_middleware(HTTPSRedirectMiddleware)
```

### 8. Security Testing

#### Security Test Cases
```python
# tests/test_security.py
import pytest
from fastapi.testclient import TestClient
from modules.auth import create_access_token

class TestSecurity:
    def test_authentication_required(self, client: TestClient):
        """Test that protected endpoints require authentication."""
        response = client.get("/api/agents")
        assert response.status_code == 401
    
    def test_invalid_token_rejected(self, client: TestClient):
        """Test that invalid tokens are rejected."""
        response = client.get("/api/agents", headers={
            "Authorization": "Bearer invalid_token"
        })
        assert response.status_code == 401
    
    def test_ecosystem_isolation(self, client: TestClient, test_user, test_ecosystem):
        """Test that users can only access their ecosystem data."""
        # Create user in ecosystem 1
        user1 = create_test_user(ecosystem_id=1)
        token1 = create_access_token({"sub": user1.email, "user_id": user1.id})
        
        # Create user in ecosystem 2
        user2 = create_test_user(ecosystem_id=2)
        token2 = create_access_token({"sub": user2.email, "user_id": user2.id})
        
        # User 1 should not see ecosystem 2 data
        response1 = client.get("/api/agents", headers={
            "Authorization": f"Bearer {token1}",
            "X-Ecosystem-ID": "2"
        })
        assert response1.status_code == 403
        
        # User 2 should not see ecosystem 1 data
        response2 = client.get("/api/agents", headers={
            "Authorization": f"Bearer {token2}",
            "X-Ecosystem-ID": "1"
        })
        assert response2.status_code == 403
    
    def test_rate_limiting(self, client: TestClient):
        """Test rate limiting on authentication endpoints."""
        for i in range(11):  # Exceed 10/minute limit
            response = client.post("/api/auth/login", json={
                "username": "test@example.com",
                "password": "wrong_password"
            })
            
            if i < 10:
                assert response.status_code == 401  # Invalid credentials
            else:
                assert response.status_code == 429  # Rate limit exceeded
    
    def test_sql_injection_prevention(self, client: TestClient, test_user):
        """Test SQL injection prevention."""
        token = create_access_token({"sub": test_user.email, "user_id": test_user.id})
        
        # Attempt SQL injection
        malicious_input = "'; DROP TABLE users; --"
        
        response = client.get(f"/api/agents?search={malicious_input}", headers={
            "Authorization": f"Bearer {token}",
            "X-Ecosystem-ID": "1"
        })
        
        # Should not crash and should handle gracefully
        assert response.status_code in [200, 400, 422]
    
    def test_xss_prevention(self, client: TestClient, test_user):
        """Test XSS prevention."""
        token = create_access_token({"sub": test_user.email, "user_id": test_user.id})
        
        # Attempt XSS
        xss_payload = "<script>alert('xss')</script>"
        
        response = client.post("/api/agents", json={
            "name": xss_payload,
            "model": "gpt-4",
            "provider": "openai"
        }, headers={
            "Authorization": f"Bearer {token}",
            "X-Ecosystem-ID": "1"
        })
        
        # Should sanitize input
        if response.status_code == 201:
            agent_data = response.json()
            assert "<script>" not in agent_data["name"]
            assert "&lt;script&gt;" in agent_data["name"] or xss_payload not in agent_data["name"]
```

### 9. Security Best Practices

#### Code Review Security Checklist
- [ ] Input validation and sanitization
- [ ] SQL injection prevention
- [ ] XSS prevention
- [ ] CSRF protection
- [ ] Authentication and authorization
- [ ] Rate limiting
- [ ] Error handling (no information leakage)
- [ ] Secure communication (HTTPS)
- [ ] Data encryption
- [ ] Audit logging
- [ ] Security headers
- [ ] Dependency vulnerabilities

#### Security Monitoring
```python
# modules/security_monitoring.py
import logging
from typing import Dict, Any
from datetime import datetime, timedelta

class SecurityMonitor:
    def __init__(self):
        self.logger = logging.getLogger('security_monitor')
        self.suspicious_activities = []
    
    def monitor_login_attempts(self, email: str, success: bool, ip_address: str):
        """Monitor login attempts for suspicious activity."""
        # Check for rapid failed attempts
        recent_failures = self._get_recent_failures(email, ip_address)
        
        if len(recent_failures) > 5:
            self.logger.warning(f"Multiple failed login attempts for {email} from {ip_address}")
            self._trigger_alert("multiple_failed_logins", {
                "email": email,
                "ip_address": ip_address,
                "attempts": len(recent_failures)
            })
    
    def monitor_api_usage(self, user_id: int, endpoint: str, ip_address: str):
        """Monitor API usage for suspicious patterns."""
        # Check for unusual API usage patterns
        recent_requests = self._get_recent_requests(user_id, ip_address)
        
        if len(recent_requests) > 100:  # More than 100 requests in 1 minute
            self.logger.warning(f"High API usage for user {user_id} from {ip_address}")
            self._trigger_alert("high_api_usage", {
                "user_id": user_id,
                "ip_address": ip_address,
                "requests": len(recent_requests)
            })
    
    def _trigger_alert(self, alert_type: str, details: Dict[str, Any]):
        """Trigger security alert."""
        alert = {
            "type": alert_type,
            "details": details,
            "timestamp": datetime.utcnow().isoformat()
        }
        
        self.logger.error(f"SECURITY ALERT: {alert}")
        
        # Send to monitoring service (e.g., Sentry, custom alerting)
        # self._send_alert(alert)
```

This comprehensive security guide ensures that the LaborForge platform maintains high security standards and protects user data and system integrity. 