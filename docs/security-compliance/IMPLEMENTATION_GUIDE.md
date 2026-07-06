# Security & Compliance Implementation Guide

## Overview

This guide provides step-by-step implementation instructions for the LaborForge Security & Compliance Enhancement project. It covers the technical implementation details, integration points, and best practices for each phase.

## Implementation Strategy

### Phase 5A: Core Security Infrastructure (Weeks 15-16)

#### Week 15: Unified RBAC System Implementation

**Step 1: Database Schema Updates**

```sql
-- Add security tables to existing database
-- Run these migrations in order

-- 1. Create roles table
CREATE TABLE roles (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) UNIQUE NOT NULL,
    description TEXT,
    is_system BOOLEAN DEFAULT FALSE,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- 2. Create permissions table
CREATE TABLE permissions (
    id SERIAL PRIMARY KEY,
    resource VARCHAR(100) NOT NULL,
    action VARCHAR(100) NOT NULL,
    scope VARCHAR(50) NOT NULL,
    conditions JSONB,
    metadata JSONB,
    created_at TIMESTAMP DEFAULT NOW()
);

-- 3. Create role_permissions junction table
CREATE TABLE role_permissions (
    id SERIAL PRIMARY KEY,
    role_id INTEGER REFERENCES roles(id),
    permission_id INTEGER REFERENCES permissions(id),
    granted_at TIMESTAMP DEFAULT NOW(),
    granted_by INTEGER REFERENCES users(id),
    UNIQUE(role_id, permission_id)
);

-- 4. Create user_roles table
CREATE TABLE user_roles (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id),
    role_id INTEGER REFERENCES roles(id),
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    agent_id INTEGER REFERENCES agents(id),
    assigned_at TIMESTAMP DEFAULT NOW(),
    assigned_by INTEGER REFERENCES users(id),
    expires_at TIMESTAMP,
    is_active BOOLEAN DEFAULT TRUE
);

-- 5. Insert default system roles
INSERT INTO roles (name, description, is_system) VALUES
('system_admin', 'System-wide administrator with full access', true),
('ecosystem_admin', 'Ecosystem administrator with full ecosystem access', true),
('agent_admin', 'Agent administrator with full agent access', true),
('user', 'Standard user with basic access', true),
('viewer', 'Read-only user with limited access', true);
```

**Step 2: Create RBAC Service**

```python
# modules/services/rbac_service.py
from typing import List, Dict, Optional, Any
from sqlalchemy.orm import Session
from modules.models import User, Role, Permission, UserRole, RolePermission
from modules.schemas.rbac import RoleCreate, PermissionCreate, UserRoleAssignment

class RBACService:
    def __init__(self, db: Session):
        self.db = db
    
    def create_role(self, role_data: RoleCreate) -> Role:
        """Create a new role"""
        role = Role(**role_data.dict())
        self.db.add(role)
        self.db.commit()
        self.db.refresh(role)
        return role
    
    def assign_role_to_user(self, assignment: UserRoleAssignment) -> UserRole:
        """Assign a role to a user"""
        user_role = UserRole(**assignment.dict())
        self.db.add(user_role)
        self.db.commit()
        self.db.refresh(user_role)
        return user_role
    
    def check_permission(self, user_id: int, resource: str, action: str, 
                        context: Optional[Dict[str, Any]] = None) -> bool:
        """Check if user has permission for specific resource and action"""
        # Implementation details...
        pass
    
    def get_user_permissions(self, user_id: int, 
                           context: Optional[Dict[str, Any]] = None) -> List[Permission]:
        """Get all permissions for a user"""
        # Implementation details...
        pass
```

**Step 3: Update Existing Models**

```python
# modules/models.py - Add to existing models

class Role(Base):
    __tablename__ = "roles"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(100), unique=True, nullable=False)
    description = Column(Text, nullable=True)
    is_system = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

class Permission(Base):
    __tablename__ = "permissions"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    resource = Column(String(100), nullable=False)
    action = Column(String(100), nullable=False)
    scope = Column(String(50), nullable=False)
    conditions = Column(JSON, nullable=True)
    metadata = Column(JSON, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
```

**Step 4: Create RBAC API Endpoints**

```python
# modules/api/rbac.py
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from modules.database import get_db
from modules.services.rbac_service import RBACService
from modules.schemas.rbac import RoleCreate, PermissionCreate, UserRoleAssignment

router = APIRouter(prefix="/rbac", tags=["RBAC"])

@router.post("/roles")
def create_role(role_data: RoleCreate, db: Session = Depends(get_db)):
    """Create a new role"""
    rbac_service = RBACService(db)
    return rbac_service.create_role(role_data)

@router.post("/assign-role")
def assign_role(assignment: UserRoleAssignment, db: Session = Depends(get_db)):
    """Assign a role to a user"""
    rbac_service = RBACService(db)
    return rbac_service.assign_role_to_user(assignment)

@router.get("/users/{user_id}/permissions")
def get_user_permissions(user_id: int, db: Session = Depends(get_db)):
    """Get all permissions for a user"""
    rbac_service = RBACService(db)
    return rbac_service.get_user_permissions(user_id)
```

#### Week 16: Audit Logging & Compliance Framework

**Step 1: Create Audit Service**

```python
# modules/services/audit_service.py
from typing import Dict, Any, Optional
from sqlalchemy.orm import Session
from modules.models import AuditEvent, SecurityEvent
from modules.schemas.audit import AuditEventCreate, SecurityEventCreate

class AuditService:
    def __init__(self, db: Session):
        self.db = db
    
    def log_event(self, event_data: AuditEventCreate) -> AuditEvent:
        """Log an audit event"""
        event = AuditEvent(**event_data.dict())
        self.db.add(event)
        self.db.commit()
        self.db.refresh(event)
        return event
    
    def log_security_event(self, event_data: SecurityEventCreate) -> SecurityEvent:
        """Log a security event"""
        event = SecurityEvent(**event_data.dict())
        self.db.add(event)
        self.db.commit()
        self.db.refresh(event)
        return event
    
    def get_events(self, filters: Dict[str, Any]) -> List[AuditEvent]:
        """Get audit events with filters"""
        # Implementation details...
        pass
```

**Step 2: Create Audit Middleware**

```python
# modules/middleware/audit_middleware.py
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from modules.services.audit_service import AuditService

class AuditMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, db: Session):
        super().__init__(app)
        self.db = db
        self.audit_service = AuditService(db)
    
    async def dispatch(self, request: Request, call_next):
        # Log request start
        start_time = time.time()
        
        # Process request
        response = await call_next(request)
        
        # Log request completion
        duration = time.time() - start_time
        await self._log_request(request, response, duration)
        
        return response
    
    async def _log_request(self, request: Request, response, duration: float):
        """Log request details for audit"""
        # Implementation details...
        pass
```

**Step 3: Integrate with Existing Services**

```python
# modules/services/ecosystem_service.py - Add audit logging

class EcosystemService:
    def __init__(self, db: Session):
        self.db = db
        self.audit_service = AuditService(db)
    
    def create_ecosystem(self, ecosystem_data: EcosystemCreate, user_id: int) -> Ecosystem:
        """Create a new ecosystem with audit logging"""
        ecosystem = Ecosystem(**ecosystem_data.dict())
        self.db.add(ecosystem)
        self.db.commit()
        
        # Log audit event
        self.audit_service.log_event(AuditEventCreate(
            user_id=user_id,
            resource_type="ecosystem",
            resource_id=str(ecosystem.id),
            action="create",
            details={"ecosystem_name": ecosystem.name}
        ))
        
        return ecosystem
```

### Phase 5B: Data Protection & Privacy (Weeks 17-18)

#### Week 17: Encryption & Key Management

**Step 1: Create Encryption Service**

```python
# modules/services/encryption_service.py
import cryptography
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
import base64
import os

class EncryptionService:
    def __init__(self):
        self.key_management = KeyManagementService()
    
    def encrypt_data(self, data: bytes, key_id: str) -> EncryptedData:
        """Encrypt data using specified key"""
        key = self.key_management.get_key(key_id)
        f = Fernet(key)
        encrypted_data = f.encrypt(data)
        
        return EncryptedData(
            encrypted_content=encrypted_data,
            key_id=key_id,
            algorithm="AES-256",
            timestamp=datetime.now().isoformat()
        )
    
    def decrypt_data(self, encrypted_data: EncryptedData) -> bytes:
        """Decrypt data using stored key"""
        key = self.key_management.get_key(encrypted_data.key_id)
        f = Fernet(key)
        return f.decrypt(encrypted_data.encrypted_content)
```

**Step 2: Update Database Models for Encryption**

```python
# modules/models.py - Add encryption fields

class EncryptedField(Base):
    __tablename__ = "encrypted_fields"
    __table_args__ = {"extend_existing": True}
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    table_name = Column(String(100), nullable=False)
    record_id = Column(Integer, nullable=False)
    field_name = Column(String(100), nullable=False)
    encrypted_value = Column(Text, nullable=False)
    key_id = Column(String(100), nullable=False)
    algorithm = Column(String(50), nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
```

**Step 3: Integrate Encryption with Existing Models**

```python
# modules/models.py - Update User model for encrypted fields

class User(Base):
    __tablename__ = "users"
    __table_args__ = {"extend_existing": True}
    
    # Existing fields...
    
    # Add encrypted field indicators
    _encrypted_fields = ['api_key', 'notification_preferences', 'privacy_settings']
    
    def get_encrypted_field(self, field_name: str) -> Any:
        """Get decrypted value of encrypted field"""
        if field_name in self._encrypted_fields:
            # Implementation for retrieving and decrypting field
            pass
        return getattr(self, field_name)
    
    def set_encrypted_field(self, field_name: str, value: Any):
        """Set encrypted value of encrypted field"""
        if field_name in self._encrypted_fields:
            # Implementation for encrypting and storing field
            pass
        setattr(self, field_name, value)
```

#### Week 18: Privacy & Data Governance

**Step 1: Create Privacy Service**

```python
# modules/services/privacy_service.py
from typing import List, Dict, Any
from sqlalchemy.orm import Session
from modules.models import DataClassification, PrivacyConsent
from modules.schemas.privacy import DataClassificationCreate, ConsentCreate

class PrivacyService:
    def __init__(self, db: Session):
        self.db = db
    
    def classify_data(self, data: Any, context: Dict[str, Any]) -> DataClassification:
        """Automatically classify data based on content and context"""
        # Implementation for AI-powered data classification
        pass
    
    def detect_pii(self, data: Any) -> List[str]:
        """Detect personally identifiable information in data"""
        # Implementation for PII detection
        pass
    
    def anonymize_data(self, data: Any, classification: DataClassification) -> Any:
        """Anonymize data based on classification level"""
        # Implementation for data anonymization
        pass
    
    def record_consent(self, consent_data: ConsentCreate) -> PrivacyConsent:
        """Record user consent for data processing"""
        consent = PrivacyConsent(**consent_data.dict())
        self.db.add(consent)
        self.db.commit()
        self.db.refresh(consent)
        return consent
```

**Step 2: Create Privacy Middleware**

```python
# modules/middleware/privacy_middleware.py
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from modules.services.privacy_service import PrivacyService

class PrivacyMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, db: Session):
        super().__init__(app)
        self.db = db
        self.privacy_service = PrivacyService(db)
    
    async def dispatch(self, request: Request, call_next):
        # Check consent requirements
        if not await self._check_consent(request):
            return JSONResponse(
                status_code=403,
                content={"error": "Consent required for this operation"}
            )
        
        # Process request
        response = await call_next(request)
        
        # Apply privacy controls to response
        response = await self._apply_privacy_controls(request, response)
        
        return response
```

### Phase 5C: Public Ecosystem & Data Export (Weeks 19-20)

#### Week 19: Public Ecosystem Framework

**Step 1: Update Database Schema**

```sql
-- Add public ecosystem capabilities
ALTER TABLE ecosystems ADD COLUMN is_public BOOLEAN DEFAULT FALSE;
ALTER TABLE ecosystems ADD COLUMN public_settings JSONB;
ALTER TABLE ecosystems ADD COLUMN discovery_enabled BOOLEAN DEFAULT FALSE;
ALTER TABLE ecosystems ADD COLUMN moderation_level VARCHAR(20) DEFAULT 'moderate';

-- Add public agent capabilities
ALTER TABLE agents ADD COLUMN is_public BOOLEAN DEFAULT FALSE;
ALTER TABLE agents ADD COLUMN public_settings JSONB;
ALTER TABLE agents ADD COLUMN usage_license VARCHAR(50);
ALTER TABLE agents ADD COLUMN attribution_required BOOLEAN DEFAULT TRUE;

-- Create community features tables
CREATE TABLE ecosystem_followers (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    user_id INTEGER REFERENCES users(id),
    followed_at TIMESTAMP DEFAULT NOW(),
    UNIQUE(ecosystem_id, user_id)
);

CREATE TABLE agent_ratings (
    id SERIAL PRIMARY KEY,
    agent_id INTEGER REFERENCES agents(id),
    user_id INTEGER REFERENCES users(id),
    rating INTEGER CHECK (rating >= 1 AND rating <= 5),
    review TEXT,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);
```

**Step 2: Create Public Ecosystem Service**

```python
# modules/services/public_ecosystem_service.py
from typing import List, Optional
from sqlalchemy.orm import Session
from modules.models import Ecosystem, Agent, EcosystemFollower, AgentRating

class PublicEcosystemService:
    def __init__(self, db: Session):
        self.db = db
    
    def get_public_ecosystems(self, filters: Dict[str, Any]) -> List[Ecosystem]:
        """Get list of public ecosystems with filtering"""
        query = self.db.query(Ecosystem).filter(Ecosystem.is_public == True)
        
        # Apply filters
        if 'category' in filters:
            query = query.filter(Ecosystem.public_settings['category'].astext == filters['category'])
        
        if 'tags' in filters:
            query = query.filter(Ecosystem.public_settings['tags'].contains(filters['tags']))
        
        return query.all()
    
    def follow_ecosystem(self, ecosystem_id: int, user_id: int) -> EcosystemFollower:
        """Follow a public ecosystem"""
        follower = EcosystemFollower(
            ecosystem_id=ecosystem_id,
            user_id=user_id
        )
        self.db.add(follower)
        self.db.commit()
        self.db.refresh(follower)
        return follower
```

#### Week 20: Data Export & Portability

**Step 1: Create Data Export Service**

```python
# modules/services/data_export_service.py
from typing import Dict, Any, List
from sqlalchemy.orm import Session
from modules.models import DataExportRequest
from modules.schemas.export import ExportRequestCreate

class DataExportService:
    def __init__(self, db: Session):
        self.db = db
    
    def create_export_request(self, request_data: ExportRequestCreate) -> DataExportRequest:
        """Create a new data export request"""
        export_request = DataExportRequest(**request_data.dict())
        self.db.add(export_request)
        self.db.commit()
        self.db.refresh(export_request)
        return export_request
    
    def process_export_request(self, request_id: str) -> str:
        """Process export request and generate file"""
        # Implementation for data extraction and file generation
        pass
    
    def get_export_status(self, request_id: str) -> Dict[str, Any]:
        """Get status of export request"""
        export_request = self.db.query(DataExportRequest).filter(
            DataExportRequest.id == request_id
        ).first()
        
        if not export_request:
            raise ValueError(f"Export request {request_id} not found")
        
        return {
            "id": export_request.id,
            "status": export_request.status,
            "progress": export_request.progress,
            "download_url": export_request.download_url,
            "created_at": export_request.created_at,
            "completed_at": export_request.completed_at
        }
```

**Step 2: Create Export API Endpoints**

```python
# modules/api/data_export.py
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from sqlalchemy.orm import Session
from modules.database import get_db
from modules.services.data_export_service import DataExportService
from modules.schemas.export import ExportRequestCreate

router = APIRouter(prefix="/data-export", tags=["Data Export"])

@router.post("/requests")
def create_export_request(
    request_data: ExportRequestCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    """Create a new data export request"""
    export_service = DataExportService(db)
    export_request = export_service.create_export_request(request_data)
    
    # Process export in background
    background_tasks.add_task(
        export_service.process_export_request,
        str(export_request.id)
    )
    
    return export_request

@router.get("/requests/{request_id}")
def get_export_status(request_id: str, db: Session = Depends(get_db)):
    """Get status of export request"""
    export_service = DataExportService(db)
    return export_service.get_export_status(request_id)

@router.get("/requests/{request_id}/download")
def download_export(request_id: str, db: Session = Depends(get_db)):
    """Download completed export file"""
    export_service = DataExportService(db)
    # Implementation for file download
    pass
```

## Integration Points

### Frontend Integration

**Step 1: Update EcosystemProvider**

```typescript
// frontend/src/components/EcosystemProvider.tsx
import { usePermissions } from '../hooks/usePermissions';

export const EcosystemProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { permissions, checkPermission } = usePermissions();
  
  const value = {
    // Existing ecosystem context
    ...ecosystemContext,
    
    // Add permission context
    permissions,
    checkPermission,
    hasPermission: (resource: string, action: string) => 
      checkPermission(resource, action, { ecosystemId: ecosystemContext.id })
  };
  
  return (
    <EcosystemContext.Provider value={value}>
      {children}
    </EcosystemContext.Provider>
  );
};
```

**Step 2: Create Permission Components**

```typescript
// frontend/src/components/security/PermissionGuard.tsx
import React from 'react';
import { useEcosystem } from '../EcosystemProvider';

interface PermissionGuardProps {
  resource: string;
  action: string;
  fallback?: React.ReactNode;
  children: React.ReactNode;
}

export const PermissionGuard: React.FC<PermissionGuardProps> = ({
  resource,
  action,
  fallback = null,
  children
}) => {
  const { hasPermission } = useEcosystem();
  
  if (!hasPermission(resource, action)) {
    return <>{fallback}</>;
  }
  
  return <>{children}</>;
};
```

**Step 3: Update Existing Components**

```typescript
// frontend/src/pages/ContentPage.tsx
import { PermissionGuard } from '../components/security/PermissionGuard';

export const ContentPage: React.FC = () => {
  return (
    <div>
      {/* Existing content */}
      
      {/* Add permission-based rendering */}
      <PermissionGuard resource="file" action="upload">
        <DocumentUploadDialog />
      </PermissionGuard>
      
      <PermissionGuard resource="file" action="delete">
        <DeleteButton />
      </PermissionGuard>
      
      <PermissionGuard resource="file" action="export">
        <ExportButton />
      </PermissionGuard>
    </div>
  );
};
```

## Testing Strategy

### Unit Tests

```python
# tests/unit/services/test_rbac_service.py
import pytest
from modules.services.rbac_service import RBACService
from modules.schemas.rbac import RoleCreate, PermissionCreate

class TestRBACService:
    def test_create_role(self, db_session):
        service = RBACService(db_session)
        role_data = RoleCreate(
            name="test_role",
            description="Test role for testing"
        )
        
        role = service.create_role(role_data)
        assert role.name == "test_role"
        assert role.description == "Test role for testing"
    
    def test_check_permission(self, db_session):
        service = RBACService(db_session)
        # Test permission checking logic
        pass
```

### Integration Tests

```python
# tests/integration/test_rbac_integration.py
import pytest
from fastapi.testclient import TestClient
from modules.main import app

client = TestClient(app)

def test_create_role_endpoint():
    response = client.post("/api/rbac/roles", json={
        "name": "test_role",
        "description": "Test role"
    })
    
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "test_role"

def test_permission_checking():
    # Test permission checking in API endpoints
    pass
```

## Deployment Checklist

### Pre-Deployment

- [ ] **Database Migrations**: All schema changes applied
- [ ] **Environment Variables**: Security configuration set
- [ ] **SSL Certificates**: HTTPS enabled for all endpoints
- [ ] **Firewall Rules**: Network security configured
- [ ] **Monitoring**: Security monitoring tools deployed

### Deployment

- [ ] **Staged Rollout**: Deploy to staging environment first
- [ ] **Feature Flags**: Enable security features gradually
- [ ] **Performance Testing**: Verify security overhead is acceptable
- [ ] **Security Testing**: Run penetration tests
- [ ] **User Acceptance**: Test with real users

### Post-Deployment

- [ ] **Monitoring**: Monitor security events and performance
- [ ] **User Training**: Provide security feature documentation
- [ ] **Support**: Activate security support procedures
- [ ] **Audit**: Conduct security audit and compliance review
- [ ] **Documentation**: Update security documentation

## Troubleshooting

### Common Issues

1. **Permission Denied Errors**
   - Check user role assignments
   - Verify permission definitions
   - Check ecosystem context

2. **Performance Degradation**
   - Monitor permission check timing
   - Optimize database queries
   - Implement caching for permissions

3. **Encryption Errors**
   - Verify key management configuration
   - Check key rotation schedules
   - Validate encryption algorithms

4. **Audit Log Issues**
   - Check database connection
   - Verify audit service configuration
   - Monitor log storage capacity

### Debug Mode

```python
# Enable debug mode for troubleshooting
DEBUG_MODE = True

if DEBUG_MODE:
    logging.basicConfig(level=logging.DEBUG)
    logger.debug("Security debug mode enabled")
```

---

**Last Updated:** [Current Date]  
**Version:** 1.0  
**Status:** Active Development 