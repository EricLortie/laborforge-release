# Comprehensive RBAC System: Superuser-Only System Configuration

## Executive Summary

**Goal**: Implement a DRY, efficient RBAC system where:
- **Superusers**: Can modify system-level configuration (anything outside ecosystem-scoped providers)
- **Ecosystem Admins**: Can configure ecosystem-scoped providers and manage ecosystem users
- **Regular Users**: Can use ecosystem features but cannot configure anything

**Scope**: Backend + Frontend  
**Effort**: 1-2 days  
**Risk**: Low (extends existing patterns)

---

## Current State Analysis

### Existing RBAC Infrastructure ✅

**Database Schema** (Already exists):
```python
class User(Base):
    is_superuser = Column(Boolean, default=False)  # Global admin

class UserEcosystemMembership(Base):
    user_id = Column(Integer, ForeignKey("users.id"))
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"))
    role = Column(String, default="user")  # "admin" or "user"
```

**Backend Helpers** (Already exist):
```python
# modules/api/auth.py
def get_current_superuser(user: User = Depends(current_active_user)):
    """Require superuser role"""

async def get_current_ecosystem_admin(request: Request):
    """Require ecosystem admin role"""
```

**Frontend Context** (Already exists):
```typescript
// frontend/src/components/EcosystemProvider.tsx
const { userRole } = useEcosystem();  // "admin" | "user" | undefined

// API endpoint returns role
GET /api/ecosystems/{ecosystem_id}/users/me
→ { "role": "admin" }  // or "user"

// Superusers get "admin" role in all ecosystems
```

---

## Permission Matrix

| Feature Category | Superuser | Ecosystem Admin | Regular User |
|-----------------|-----------|-----------------|--------------|
| **System Configuration** | | | |
| - Modify system settings | ✅ | ❌ | ❌ |
| - Create/delete ecosystems | ✅ | ❌ | ❌ |
| - Manage all users | ✅ | ❌ | ❌ |
| - Access admin panel | ✅ | ❌ | ❌ |
| **Ecosystem Configuration** | | | |
| - Configure providers (LLM, vector, file) | ✅ | ✅ | ❌ |
| - Configure tools | ✅ | ✅ | ❌ |
| - Manage ecosystem users | ✅ | ✅ | ❌ |
| - Invite users to ecosystem | ✅ | ✅ | ❌ |
| - Modify ecosystem settings | ✅ | ✅ | ❌ |
| **Workflow Nodes** | | | |
| - CodeExecutionNode | ✅ | ❌ | ❌ |
| - DatabaseQueryNode (future) | ✅ | ❌ | ❌ |
| - SystemConfigNode (future) | ✅ | ❌ | ❌ |
| - Regular nodes | ✅ | ✅ | ✅ |
| **Content & Features** | | | |
| - Create/use agents | ✅ | ✅ | ✅ |
| - Upload/process documents | ✅ | ✅ | ✅ |
| - Use chat/conversations | ✅ | ✅ | ✅ |
| - Create workflows | ✅ | ✅ | ✅ |
| - View analytics | ✅ | ✅ | ✅ |

---

## Implementation Strategy: DRY RBAC Utilities

### Backend: Centralized Permission System

#### 1. Create RBAC Utility Module (`modules/rbac/permissions.py`)

```python
"""
Centralized RBAC permission system.

This module provides a DRY way to define and check permissions across the application.
"""

from enum import Enum
from typing import Optional
from sqlalchemy.orm import Session
from modules.models import User, UserEcosystemMembership

class Permission(str, Enum):
    """
    System-wide permission definitions.
    
    Naming convention: RESOURCE_ACTION
    """
    # System-level permissions (superuser only)
    SYSTEM_CONFIGURE = "system:configure"
    SYSTEM_MANAGE_ECOSYSTEMS = "system:manage_ecosystems"
    SYSTEM_MANAGE_USERS = "system:manage_users"
    SYSTEM_VIEW_ADMIN_PANEL = "system:view_admin_panel"
    
    # Ecosystem-level permissions (admin or superuser)
    ECOSYSTEM_CONFIGURE_PROVIDERS = "ecosystem:configure_providers"
    ECOSYSTEM_CONFIGURE_TOOLS = "ecosystem:configure_tools"
    ECOSYSTEM_MANAGE_USERS = "ecosystem:manage_users"
    ECOSYSTEM_INVITE_USERS = "ecosystem:invite_users"
    ECOSYSTEM_MODIFY_SETTINGS = "ecosystem:modify_settings"
    
    # Workflow node permissions
    NODE_CODE_EXECUTION = "node:code_execution"
    NODE_DATABASE_QUERY = "node:database_query"
    NODE_SYSTEM_CONFIG = "node:system_config"
    
    # Content permissions (all authenticated users)
    CONTENT_CREATE_AGENTS = "content:create_agents"
    CONTENT_UPLOAD_DOCUMENTS = "content:upload_documents"
    CONTENT_USE_CHAT = "content:use_chat"
    CONTENT_CREATE_WORKFLOWS = "content:create_workflows"
    CONTENT_VIEW_ANALYTICS = "content:view_analytics"


class PermissionChecker:
    """
    Check user permissions in a DRY way.
    
    Usage:
        checker = PermissionChecker(user, ecosystem_id, db)
        if checker.has_permission(Permission.ECOSYSTEM_CONFIGURE_PROVIDERS):
            # Allow action
    """
    
    def __init__(self, user: User, ecosystem_id: Optional[int] = None, db: Optional[Session] = None):
        self.user = user
        self.ecosystem_id = ecosystem_id
        self.db = db
        self._membership = None
        
        # Load membership if ecosystem context provided
        if ecosystem_id and db:
            self._membership = db.query(UserEcosystemMembership).filter_by(
                user_id=user.id,
                ecosystem_id=ecosystem_id
            ).first()
    
    @property
    def is_superuser(self) -> bool:
        """Check if user is a superuser"""
        return self.user.is_superuser
    
    @property
    def is_ecosystem_admin(self) -> bool:
        """Check if user is an admin in the current ecosystem"""
        if self.is_superuser:
            return True  # Superusers are admins everywhere
        return self._membership and self._membership.role == "admin"
    
    @property
    def is_ecosystem_member(self) -> bool:
        """Check if user is a member of the current ecosystem"""
        if self.is_superuser:
            return True  # Superusers are members everywhere
        return self._membership is not None
    
    def has_permission(self, permission: Permission) -> bool:
        """
        Check if user has a specific permission.
        
        Permission hierarchy:
        - System permissions: superuser only
        - Ecosystem permissions: superuser or ecosystem admin
        - Content permissions: any ecosystem member
        """
        # System-level permissions (superuser only)
        if permission.value.startswith("system:"):
            return self.is_superuser
        
        # Workflow node permissions (superuser only for now)
        if permission.value.startswith("node:"):
            return self.is_superuser
        
        # Ecosystem-level permissions (superuser or ecosystem admin)
        if permission.value.startswith("ecosystem:"):
            return self.is_ecosystem_admin
        
        # Content permissions (any ecosystem member)
        if permission.value.startswith("content:"):
            return self.is_ecosystem_member
        
        # Default: deny
        return False
    
    def require_permission(self, permission: Permission) -> None:
        """
        Require a permission or raise HTTPException.
        
        Usage:
            checker.require_permission(Permission.ECOSYSTEM_CONFIGURE_PROVIDERS)
        """
        from fastapi import HTTPException
        
        if not self.has_permission(permission):
            raise HTTPException(
                status_code=403,
                detail=f"Permission denied: {permission.value} (required role: {self._get_required_role(permission)})"
            )
    
    def _get_required_role(self, permission: Permission) -> str:
        """Get the required role for a permission"""
        if permission.value.startswith("system:") or permission.value.startswith("node:"):
            return "superuser"
        elif permission.value.startswith("ecosystem:"):
            return "ecosystem admin"
        elif permission.value.startswith("content:"):
            return "ecosystem member"
        return "unknown"


# Convenience dependency for FastAPI
def get_permission_checker(
    user: User,
    ecosystem_id: Optional[int] = None,
    db: Optional[Session] = None
) -> PermissionChecker:
    """
    FastAPI dependency to get a PermissionChecker instance.
    
    Usage:
        @router.post("/settings")
        async def update_settings(
            checker: PermissionChecker = Depends(get_permission_checker)
        ):
            checker.require_permission(Permission.ECOSYSTEM_CONFIGURE_PROVIDERS)
            # ... update settings
    """
    return PermissionChecker(user, ecosystem_id, db)
```

#### 2. Create FastAPI Dependencies (`modules/rbac/dependencies.py`)

```python
"""
FastAPI dependencies for RBAC.

These provide a clean, reusable way to enforce permissions in API endpoints.
"""

from typing import Optional
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session
from modules.database import get_db
from modules.api.auth import current_active_user
from modules.models import User
from .permissions import Permission, PermissionChecker


def get_current_ecosystem_id(request: Request) -> Optional[int]:
    """Extract ecosystem ID from request headers"""
    ecosystem_id = request.headers.get("X-Ecosystem-ID")
    return int(ecosystem_id) if ecosystem_id else None


def require_permission(permission: Permission):
    """
    Dependency factory to require a specific permission.
    
    Usage:
        @router.post("/settings")
        async def update_settings(
            _: None = Depends(require_permission(Permission.ECOSYSTEM_CONFIGURE_PROVIDERS))
        ):
            # User is guaranteed to have permission here
    """
    async def permission_checker(
        user: User = Depends(current_active_user),
        ecosystem_id: Optional[int] = Depends(get_current_ecosystem_id),
        db: Session = Depends(get_db)
    ) -> None:
        checker = PermissionChecker(user, ecosystem_id, db)
        checker.require_permission(permission)
    
    return permission_checker


def require_superuser(
    user: User = Depends(current_active_user)
) -> User:
    """
    Require superuser role.
    
    Usage:
        @router.post("/admin/something")
        async def admin_action(
            user: User = Depends(require_superuser)
        ):
            # User is guaranteed to be superuser
    """
    if not user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser role required")
    return user


def require_ecosystem_admin(
    user: User = Depends(current_active_user),
    ecosystem_id: Optional[int] = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db)
) -> User:
    """
    Require ecosystem admin role (or superuser).
    
    Usage:
        @router.post("/ecosystem/settings")
        async def update_ecosystem_settings(
            user: User = Depends(require_ecosystem_admin)
        ):
            # User is guaranteed to be admin or superuser
    """
    checker = PermissionChecker(user, ecosystem_id, db)
    if not checker.is_ecosystem_admin:
        raise HTTPException(status_code=403, detail="Ecosystem admin role required")
    return user
```

---

### Frontend: Centralized Permission Hooks

#### 1. Create Permission Hook (`frontend/src/hooks/usePermissions.ts`)

```typescript
/**
 * Centralized permission checking for the frontend.
 * 
 * This provides a DRY way to check permissions across all components.
 */

import { useEcosystem } from '../components/EcosystemProvider';
import { useSession } from '../components/SessionManager';

export enum Permission {
  // System-level permissions (superuser only)
  SYSTEM_CONFIGURE = 'system:configure',
  SYSTEM_MANAGE_ECOSYSTEMS = 'system:manage_ecosystems',
  SYSTEM_MANAGE_USERS = 'system:manage_users',
  SYSTEM_VIEW_ADMIN_PANEL = 'system:view_admin_panel',
  
  // Ecosystem-level permissions (admin or superuser)
  ECOSYSTEM_CONFIGURE_PROVIDERS = 'ecosystem:configure_providers',
  ECOSYSTEM_CONFIGURE_TOOLS = 'ecosystem:configure_tools',
  ECOSYSTEM_MANAGE_USERS = 'ecosystem:manage_users',
  ECOSYSTEM_INVITE_USERS = 'ecosystem:invite_users',
  ECOSYSTEM_MODIFY_SETTINGS = 'ecosystem:modify_settings',
  
  // Workflow node permissions
  NODE_CODE_EXECUTION = 'node:code_execution',
  NODE_DATABASE_QUERY = 'node:database_query',
  NODE_SYSTEM_CONFIG = 'node:system_config',
  
  // Content permissions (all authenticated users)
  CONTENT_CREATE_AGENTS = 'content:create_agents',
  CONTENT_UPLOAD_DOCUMENTS = 'content:upload_documents',
  CONTENT_USE_CHAT = 'content:use_chat',
  CONTENT_CREATE_WORKFLOWS = 'content:create_workflows',
  CONTENT_VIEW_ANALYTICS = 'content:view_analytics',
}

export interface PermissionChecker {
  isSuperuser: boolean;
  isEcosystemAdmin: boolean;
  isEcosystemMember: boolean;
  hasPermission: (permission: Permission) => boolean;
  canAccessPage: (page: string) => boolean;
  canAccessFeature: (feature: string) => boolean;
}

export function usePermissions(): PermissionChecker {
  const { userRole } = useEcosystem();
  const { user } = useSession();
  
  const isSuperuser = user?.is_superuser || false;
  const isEcosystemAdmin = isSuperuser || userRole === 'admin';
  const isEcosystemMember = !!userRole;  // Has any role in ecosystem
  
  const hasPermission = (permission: Permission): boolean => {
    // System-level permissions (superuser only)
    if (permission.startsWith('system:')) {
      return isSuperuser;
    }
    
    // Workflow node permissions (superuser only)
    if (permission.startsWith('node:')) {
      return isSuperuser;
    }
    
    // Ecosystem-level permissions (admin or superuser)
    if (permission.startsWith('ecosystem:')) {
      return isEcosystemAdmin;
    }
    
    // Content permissions (any member)
    if (permission.startsWith('content:')) {
      return isEcosystemMember;
    }
    
    return false;
  };
  
  const canAccessPage = (page: string): boolean => {
    const pagePermissions: Record<string, Permission> = {
      'admin': Permission.SYSTEM_VIEW_ADMIN_PANEL,
      'settings': Permission.ECOSYSTEM_MODIFY_SETTINGS,
      'agents': Permission.CONTENT_CREATE_AGENTS,
      'chat': Permission.CONTENT_USE_CHAT,
      'workflows': Permission.CONTENT_CREATE_WORKFLOWS,
      'analytics': Permission.CONTENT_VIEW_ANALYTICS,
    };
    
    const requiredPermission = pagePermissions[page];
    return requiredPermission ? hasPermission(requiredPermission) : true;
  };
  
  const canAccessFeature = (feature: string): boolean => {
    const featurePermissions: Record<string, Permission> = {
      'configure_providers': Permission.ECOSYSTEM_CONFIGURE_PROVIDERS,
      'configure_tools': Permission.ECOSYSTEM_CONFIGURE_TOOLS,
      'invite_users': Permission.ECOSYSTEM_INVITE_USERS,
      'code_execution_node': Permission.NODE_CODE_EXECUTION,
    };
    
    const requiredPermission = featurePermissions[feature];
    return requiredPermission ? hasPermission(requiredPermission) : true;
  };
  
  return {
    isSuperuser,
    isEcosystemAdmin,
    isEcosystemMember,
    hasPermission,
    canAccessPage,
    canAccessFeature,
  };
}
```

#### 2. Create Permission Components (`frontend/src/components/rbac/PermissionGate.tsx`)

```typescript
/**
 * Permission gate components for conditional rendering.
 * 
 * Usage:
 *   <RequirePermission permission={Permission.ECOSYSTEM_CONFIGURE_PROVIDERS}>
 *     <ProviderConfigForm />
 *   </RequirePermission>
 */

import React, { ReactNode } from 'react';
import { Alert, AlertTitle } from '@mui/material';
import { usePermissions, Permission } from '../../hooks/usePermissions';

interface RequirePermissionProps {
  permission: Permission;
  children: ReactNode;
  fallback?: ReactNode;
  showError?: boolean;
}

export function RequirePermission({
  permission,
  children,
  fallback = null,
  showError = false,
}: RequirePermissionProps) {
  const { hasPermission } = usePermissions();
  
  if (hasPermission(permission)) {
    return <>{children}</>;
  }
  
  if (showError) {
    return (
      <Alert severity="error">
        <AlertTitle>Permission Denied</AlertTitle>
        You do not have permission to access this feature. Required: {permission}
      </Alert>
    );
  }
  
  return <>{fallback}</>;
}

interface RequireSuperuserProps {
  children: ReactNode;
  fallback?: ReactNode;
}

export function RequireSuperuser({ children, fallback = null }: RequireSuperuserProps) {
  const { isSuperuser } = usePermissions();
  return isSuperuser ? <>{children}</> : <>{fallback}</>;
}

interface RequireEcosystemAdminProps {
  children: ReactNode;
  fallback?: ReactNode;
}

export function RequireEcosystemAdmin({ children, fallback = null }: RequireEcosystemAdminProps) {
  const { isEcosystemAdmin } = usePermissions();
  return isEcosystemAdmin ? <>{children}</> : <>{fallback}</>;
}
```

---

## Migration Plan: Update Existing Code

### Phase 1: Backend Migration (4 hours)

#### Step 1: Create RBAC Module
1. Create `modules/rbac/__init__.py`
2. Create `modules/rbac/permissions.py` (permission definitions + checker)
3. Create `modules/rbac/dependencies.py` (FastAPI dependencies)

#### Step 2: Update API Endpoints (Replace ad-hoc checks)

**Before** (scattered throughout codebase):
```python
@router.post("/settings")
async def update_settings(user: User = Depends(current_active_user)):
    if not user.is_superuser and user_role != "admin":
        raise HTTPException(status_code=403, detail="Admin required")
```

**After** (DRY with dependencies):
```python
from modules.rbac import require_permission, Permission

@router.post("/settings")
async def update_settings(
    _: None = Depends(require_permission(Permission.ECOSYSTEM_CONFIGURE_PROVIDERS))
):
    # User is guaranteed to have permission
```

**Files to Update**:
- `modules/api/settings.py` - Provider/tool configuration endpoints
- `modules/api/auth.py` - User management endpoints
- `modules/api/admin.py` - Admin panel endpoints
- `modules/api/workflows.py` - Workflow creation/validation
- `modules/api/agents.py` - Agent management
- `modules/api/tasks.py` - Task approval endpoints

#### Step 3: Update Workflow Compiler

**Before**:
```python
user_role = "superuser" if current_user.is_superuser else "user"
compiler = WorkflowCompiler(reactflow_definition, user_role=user_role)
```

**After**:
```python
from modules.rbac import PermissionChecker

checker = PermissionChecker(current_user, ecosystem_id, db)
compiler = WorkflowCompiler(reactflow_definition, permission_checker=checker)
```

---

### Phase 2: Frontend Migration (4 hours)

#### Step 1: Create Permission Utilities
1. Create `frontend/src/hooks/usePermissions.ts`
2. Create `frontend/src/components/rbac/PermissionGate.tsx`
3. Create `frontend/src/components/rbac/index.ts` (exports)

#### Step 2: Update Components

**Before** (scattered checks):
```typescript
const canConfigure = userRole === 'admin' || userRole === 'superuser';
if (canConfigure) {
  // Show config UI
}
```

**After** (DRY with hook):
```typescript
import { usePermissions, Permission } from '../hooks/usePermissions';
import { RequirePermission } from '../components/rbac';

const { hasPermission } = usePermissions();

<RequirePermission permission={Permission.ECOSYSTEM_CONFIGURE_PROVIDERS}>
  <ProviderConfigForm />
</RequirePermission>
```

**Files to Update**:
- `frontend/src/pages/SettingsPage.tsx` - Provider/tool tabs
- `frontend/src/components/Sidebar.tsx` - Menu item visibility
- `frontend/src/pages/WorkflowBuilderPage.tsx` - Node availability
- `frontend/src/pages/TasksPage.tsx` - Task approval UI
- `frontend/src/pages/AdminPage.tsx` - Admin panel access

#### Step 3: Update Sidebar Menu

**Before**:
```typescript
if (item.adminOnly && userRole !== 'admin') return null;
if (item.superadminOnly && userRole !== 'superadmin') return null;
```

**After**:
```typescript
import { usePermissions } from '../hooks/usePermissions';

const { canAccessPage } = usePermissions();

const menuItems = [
  { text: 'Admin Panel', path: '/admin', permission: Permission.SYSTEM_VIEW_ADMIN_PANEL },
  { text: 'Settings', path: '/settings', permission: Permission.ECOSYSTEM_MODIFY_SETTINGS },
];

menuItems.filter(item => !item.permission || hasPermission(item.permission))
```

---

## Example Usage

### Backend Example: Settings API

```python
from modules.rbac import require_permission, Permission

@router.put("/settings/providers")
async def update_provider_settings(
    provider_config: ProviderConfig,
    _: None = Depends(require_permission(Permission.ECOSYSTEM_CONFIGURE_PROVIDERS)),
    db: Session = Depends(get_db)
):
    """
    Update provider settings.
    
    Requires: Ecosystem admin or superuser
    """
    # User is guaranteed to have permission here
    # ... update provider settings
    return {"message": "Provider settings updated"}


@router.post("/admin/ecosystems")
async def create_ecosystem(
    ecosystem_data: EcosystemCreate,
    user: User = Depends(require_superuser),
    db: Session = Depends(get_db)
):
    """
    Create a new ecosystem.
    
    Requires: Superuser only
    """
    # User is guaranteed to be superuser here
    # ... create ecosystem
    return {"message": "Ecosystem created"}
```

### Frontend Example: Settings Page

```typescript
import { usePermissions, Permission } from '../hooks/usePermissions';
import { RequirePermission } from '../components/rbac';

export default function SettingsPage() {
  const { hasPermission } = usePermissions();
  
  return (
    <Box>
      <Tabs>
        {/* All users can view general settings */}
        <Tab label="General" />
        
        {/* Only admins can configure providers */}
        <RequirePermission permission={Permission.ECOSYSTEM_CONFIGURE_PROVIDERS}>
          <Tab label="Providers" />
        </RequirePermission>
        
        {/* Only superusers can access system settings */}
        <RequirePermission permission={Permission.SYSTEM_CONFIGURE}>
          <Tab label="System" />
        </RequirePermission>
      </Tabs>
      
      <TabPanel>
        <RequirePermission 
          permission={Permission.ECOSYSTEM_CONFIGURE_PROVIDERS}
          showError={true}
        >
          <ProviderConfigForm />
        </RequirePermission>
      </TabPanel>
    </Box>
  );
}
```

---

## Testing Strategy

### Backend Tests
```python
def test_superuser_can_configure_system():
    """Superuser can access system configuration"""
    checker = PermissionChecker(superuser, ecosystem_id=1, db=db)
    assert checker.has_permission(Permission.SYSTEM_CONFIGURE)

def test_admin_can_configure_providers():
    """Ecosystem admin can configure providers"""
    checker = PermissionChecker(admin_user, ecosystem_id=1, db=db)
    assert checker.has_permission(Permission.ECOSYSTEM_CONFIGURE_PROVIDERS)
    assert not checker.has_permission(Permission.SYSTEM_CONFIGURE)

def test_user_cannot_configure():
    """Regular user cannot configure anything"""
    checker = PermissionChecker(regular_user, ecosystem_id=1, db=db)
    assert not checker.has_permission(Permission.ECOSYSTEM_CONFIGURE_PROVIDERS)
    assert not checker.has_permission(Permission.SYSTEM_CONFIGURE)
```

### Frontend Tests
```typescript
test('admin can see provider settings', () => {
  const { hasPermission } = usePermissions();
  expect(hasPermission(Permission.ECOSYSTEM_CONFIGURE_PROVIDERS)).toBe(true);
});

test('user cannot see provider settings', () => {
  const { hasPermission } = usePermissions();
  expect(hasPermission(Permission.ECOSYSTEM_CONFIGURE_PROVIDERS)).toBe(false);
});
```

---

## Summary

### Benefits of This Approach

1. **DRY**: Single source of truth for permissions
2. **Type-Safe**: Enum-based permissions prevent typos
3. **Maintainable**: Easy to add new permissions
4. **Consistent**: Same pattern across backend + frontend
5. **Testable**: Easy to unit test permission logic
6. **Scalable**: Can add fine-grained permissions later

### Files to Create
- `modules/rbac/__init__.py`
- `modules/rbac/permissions.py`
- `modules/rbac/dependencies.py`
- `frontend/src/hooks/usePermissions.ts`
- `frontend/src/components/rbac/PermissionGate.tsx`
- `frontend/src/components/rbac/index.ts`

### Files to Update (~20 files)
**Backend**:
- `modules/api/settings.py`
- `modules/api/auth.py`
- `modules/api/admin.py`
- `modules/api/workflows.py`
- `modules/api/agents.py`
- `modules/api/tasks.py`
- `modules/workflows/compiler.py`

**Frontend**:
- `frontend/src/pages/SettingsPage.tsx`
- `frontend/src/pages/WorkflowBuilderPage.tsx`
- `frontend/src/pages/TasksPage.tsx`
- `frontend/src/pages/AdminPage.tsx`
- `frontend/src/components/Sidebar.tsx`

### Effort Estimate
- **Backend**: 4 hours (create module + migrate endpoints)
- **Frontend**: 4 hours (create hooks + migrate components)
- **Testing**: 2 hours
- **Total**: 10 hours (1.5 days)

### Next Steps
1. Review and approve this design
2. Create RBAC module (backend)
3. Create permission hooks (frontend)
4. Migrate existing code incrementally
5. Add tests
6. Update documentation
