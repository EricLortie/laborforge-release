# RBAC Enhancement Analysis: Ecosystem Admin Support for Workflow Nodes

## Executive Summary

**Current State**: CodeExecutionNode security only checks for `superuser` role  
**Desired State**: Support ecosystem-level `admin` role for restricted nodes  
**Scope**: Small, targeted changes (3-4 files)  
**Effort**: 2-3 hours  
**Risk**: Low (extends existing RBAC pattern)

---

## Current RBAC System

### Database Schema (Already Exists ✅)
```python
class UserEcosystemMembership(Base):
    user_id = Column(Integer, ForeignKey("users.id"))
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"))
    role = Column(String, default="user")  # "user", "admin", or custom
```

### Existing Role Hierarchy
1. **Superuser** (`user.is_superuser = True`)
   - Global admin across all ecosystems
   - Can do anything
   - Very few users (typically 1-3)

2. **Ecosystem Admin** (`membership.role = "admin"`)
   - Admin within specific ecosystem(s)
   - Most power users will have this role
   - Already used in: tasks, content, agents, invites

3. **Ecosystem User** (`membership.role = "user"`)
   - Regular user within ecosystem
   - Limited permissions

### Existing Helper Functions
```python
# modules/api/auth.py
def get_current_superuser(user: User = Depends(current_active_user)):
    """Check if user is global superuser"""
    
async def get_current_ecosystem_admin(request: Request):
    """Check if user is admin of specific ecosystem"""
```

---

## Current Workflow Security Implementation

### What We Built (Priority 3)
```python
# modules/workflows/compiler.py
class WorkflowCompiler:
    def __init__(self, reactflow_definition, user_role: str = None):
        self.user_role = user_role  # "superuser" or "user"
    
    def validate_security(self):
        for node in self.nodes:
            metadata = get_node_metadata(node_type)
            if metadata.get("restricted"):
                required_role = metadata.get("required_role")  # "superuser"
                if self.user_role != required_role:
                    errors.append(f"Node requires '{required_role}' role")
```

### Current API Implementation
```python
# modules/api/workflows.py
async def create_workflow(workflow_data, current_user):
    # Determine user role
    user_role = "superuser" if current_user.is_superuser else "user"
    
    compiler = WorkflowCompiler(workflow_data.reactflow_definition, user_role=user_role)
    security_errors = compiler.validate_security()
```

**Problem**: Ecosystem admins are treated as regular "user" role!

---

## Required Changes

### 1. Update Compiler to Support Ecosystem Context (modules/workflows/compiler.py)

**Current**:
```python
def __init__(self, reactflow_definition, user_role: str = None):
    self.user_role = user_role  # "superuser" or "user"
```

**Enhanced**:
```python
def __init__(self, reactflow_definition, user_role: str = None, ecosystem_id: int = None, db: Session = None):
    """
    Args:
        user_role: "superuser", "admin", or "user"
        ecosystem_id: Ecosystem context for admin checks
        db: Database session for membership lookups
    """
    self.user_role = user_role
    self.ecosystem_id = ecosystem_id
    self.db = db
```

**Update validate_security()**:
```python
def validate_security(self) -> List[str]:
    errors = []
    
    for node in self.nodes:
        metadata = get_node_metadata(node_type)
        
        if metadata.get("restricted"):
            required_role = metadata.get("required_role")  # e.g., "admin" or "superuser"
            
            # Check if user meets requirement
            if required_role == "superuser":
                # Only superusers allowed
                if self.user_role != "superuser":
                    errors.append(f"Node '{node_id}' requires superuser role")
            
            elif required_role == "admin":
                # Superusers OR ecosystem admins allowed
                if self.user_role not in ["superuser", "admin"]:
                    errors.append(f"Node '{node_id}' requires admin role")
            
            # Future: Could add more granular roles
    
    return errors
```

---

### 2. Update Node Metadata to Support Admin Role (modules/workflows/nodes/ai_services.py)

**Current**:
```python
class CodeExecutionNode(WorkflowNode):
    RESTRICTED = True
    REQUIRED_ROLE = "superuser"  # Only superusers
    SECURITY_LEVEL = "high"
```

**Enhanced** (if we want to allow ecosystem admins):
```python
class CodeExecutionNode(WorkflowNode):
    RESTRICTED = True
    REQUIRED_ROLE = "admin"  # Superusers OR ecosystem admins
    SECURITY_LEVEL = "high"
```

**Or keep as-is** (superuser-only):
```python
class CodeExecutionNode(WorkflowNode):
    RESTRICTED = True
    REQUIRED_ROLE = "superuser"  # ONLY superusers (most restrictive)
    SECURITY_LEVEL = "high"
```

**Decision Point**: Should ecosystem admins be allowed to use CodeExecutionNode?
- **Pro**: Gives ecosystem admins more power, reduces superuser bottleneck
- **Con**: Arbitrary code execution is risky, even for admins
- **Recommendation**: Start with `superuser`-only, add `admin` later if needed

---

### 3. Update API to Determine User Role (modules/api/workflows.py)

**Current**:
```python
async def create_workflow(workflow_data, current_user):
    user_role = "superuser" if current_user.is_superuser else "user"
    compiler = WorkflowCompiler(workflow_data.reactflow_definition, user_role=user_role)
```

**Enhanced**:
```python
async def create_workflow(workflow_data, current_user, db):
    ecosystem = get_user_ecosystem(current_user, db)
    
    # Determine user role in this ecosystem
    if current_user.is_superuser:
        user_role = "superuser"
    else:
        # Check ecosystem membership
        membership = db.query(UserEcosystemMembership).filter_by(
            user_id=current_user.id,
            ecosystem_id=ecosystem.id
        ).first()
        
        user_role = membership.role if membership else "user"  # "admin" or "user"
    
    compiler = WorkflowCompiler(
        workflow_data.reactflow_definition,
        user_role=user_role,
        ecosystem_id=ecosystem.id,
        db=db
    )
```

**Same change needed in**:
- `validate_workflow()` endpoint
- `execute_workflow()` endpoint (for runtime checks)

---

### 4. Update Frontend Metadata Endpoint (modules/api/workflows.py)

**Current**:
```python
@router.get("/node-types/{node_type}/metadata")
async def get_node_type_metadata(node_type, current_user):
    user_role = "superuser" if current_user.is_superuser else "user"
    metadata["available"] = not metadata.get("restricted") or user_role == metadata.get("required_role")
```

**Enhanced**:
```python
@router.get("/node-types/{node_type}/metadata")
async def get_node_type_metadata(node_type, current_user, db, ecosystem_id):
    # Determine user role in this ecosystem
    if current_user.is_superuser:
        user_role = "superuser"
    else:
        membership = db.query(UserEcosystemMembership).filter_by(
            user_id=current_user.id,
            ecosystem_id=ecosystem_id
        ).first()
        user_role = membership.role if membership else "user"
    
    # Check availability based on role hierarchy
    required_role = metadata.get("required_role")
    if required_role == "superuser":
        available = user_role == "superuser"
    elif required_role == "admin":
        available = user_role in ["superuser", "admin"]
    else:
        available = True
    
    metadata["available"] = available
    metadata["current_user_role"] = user_role
```

---

## Implementation Plan

### Phase 1: Core RBAC Enhancement (2-3 hours)

**Files to Modify**:
1. `modules/workflows/compiler.py` (~30 lines)
   - Add `ecosystem_id` and `db` parameters to `__init__`
   - Update `validate_security()` to support role hierarchy
   
2. `modules/api/workflows.py` (~60 lines)
   - Add role determination logic to `create_workflow()`
   - Add role determination logic to `validate_workflow()`
   - Update `get_node_type_metadata()` endpoint
   
3. `modules/workflows/nodes/ai_services.py` (optional, ~1 line)
   - Change `REQUIRED_ROLE = "admin"` if we want to allow ecosystem admins

**Testing**:
- Superuser can create workflow with CodeExecutionNode ✅
- Ecosystem admin can/cannot (depending on REQUIRED_ROLE setting)
- Regular user cannot ❌
- Error messages are clear and accurate

---

### Phase 2: Additional Restricted Nodes (future)

**Example**: Create more restricted nodes with different permission levels

```python
class DatabaseQueryNode(WorkflowNode):
    """Execute SQL queries - admin-level access"""
    RESTRICTED = True
    REQUIRED_ROLE = "admin"  # Ecosystem admins OR superusers
    SECURITY_LEVEL = "medium"

class SystemConfigNode(WorkflowNode):
    """Modify system configuration - superuser only"""
    RESTRICTED = True
    REQUIRED_ROLE = "superuser"  # ONLY superusers
    SECURITY_LEVEL = "high"

class ExternalAPINode(WorkflowNode):
    """Call external APIs - no restriction"""
    RESTRICTED = False
    SECURITY_LEVEL = "low"
```

---

## Role Hierarchy Decision Matrix

| Node Type | Required Role | Superuser | Ecosystem Admin | Regular User |
|-----------|---------------|-----------|-----------------|--------------|
| **CodeExecutionNode** | `superuser` | ✅ | ❌ | ❌ |
| **CodeExecutionNode** (alt) | `admin` | ✅ | ✅ | ❌ |
| **DatabaseQueryNode** | `admin` | ✅ | ✅ | ❌ |
| **SystemConfigNode** | `superuser` | ✅ | ❌ | ❌ |
| **WebSearchNode** | (none) | ✅ | ✅ | ✅ |

---

## Recommendations

### Immediate (Priority 3 Enhancement)
1. ✅ **Implement ecosystem admin support** (2-3 hours)
   - Update compiler to accept ecosystem context
   - Update API to determine user role correctly
   - Keep `CodeExecutionNode` as `superuser`-only for now

2. ✅ **Add role hierarchy validation**
   - `superuser` > `admin` > `user`
   - Superusers can use any node
   - Admins can use `admin`-level nodes
   - Users can use unrestricted nodes

### Future Enhancements
1. **Granular Permissions** (Phase 2)
   - Add custom roles beyond admin/user
   - Per-node permission overrides
   - Ecosystem-level permission policies

2. **Audit Logging** (Phase 3)
   - Log all restricted node usage
   - Track who created workflows with sensitive nodes
   - Alert on suspicious activity

3. **Frontend UX** (Phase 2)
   - Show lock icons on restricted nodes
   - Display user's current role in workflow builder
   - Provide clear upgrade path ("Contact admin to use this node")

---

## Summary

### Scope of Change
- **Files**: 3 files (compiler, API, node definition)
- **Lines**: ~90 lines of code
- **Effort**: 2-3 hours
- **Risk**: Low (extends existing pattern)
- **Breaking**: No (backward compatible)

### Key Benefits
1. **Proper RBAC**: Ecosystem admins get appropriate permissions
2. **Scalable**: Easy to add more restricted nodes with different levels
3. **Secure**: Maintains security while reducing superuser bottleneck
4. **Clear**: Role hierarchy is explicit and well-documented

### Decision Required
**Should ecosystem admins be allowed to use CodeExecutionNode?**
- **Option A**: Keep as `superuser`-only (most secure, recommended)
- **Option B**: Allow `admin` role (more flexible, slightly riskier)

**Recommendation**: Start with Option A, evaluate after deployment.
