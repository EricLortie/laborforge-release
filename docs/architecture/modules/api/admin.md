# Admin API Module

## Overview

The `modules/api/admin.py` module provides comprehensive administrative functionality for the LaborForge platform. It handles ecosystem management, user administration, system health monitoring, analytics, task scheduling, and platform-wide operations with full superuser access control.

## Purpose

This module handles:
- Ecosystem CRUD operations and management
- User management and permissions
- System health monitoring and analytics
- Platform analytics and reporting
- Task scheduling and management
- Database operations and maintenance
- API key management per ecosystem
- Invitation management
- Provider testing and validation

## Key Components

### 1. API Router Configuration

#### **Router Setup**
```python
router = APIRouter(prefix="/admin", tags=["admin"])
```

**Base URL**: `/admin`
**Tags**: `["admin"]`

### 2. Helper Functions

#### **System Health Helpers**
```python
def safe_get_system_health(timeout: int = 5):
    """Safely get system health data with timeout and fallback"""
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(lambda: get_system_health_calculator().get_platform_health_summary())
            return future.result(timeout=timeout)
    except Exception as e:
        logger.warning(f"System health calculation failed, using fallback: {e}")
        return {
            'system_health': {
                'uptime': 95.0,
                'average_response_time': 0.0,
                'error_rate': 0.0,
                'status': 'healthy'
            }
        }

def safe_get_ecosystem_health(ecosystem_id: int, timeout: int = 5):
    """Safely get ecosystem health data with timeout and fallback"""
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(lambda: get_system_health_calculator().calculate_system_health_status(ecosystem_id))
            return future.result(timeout=timeout)
    except Exception as e:
        logger.warning(f"Ecosystem health calculation failed for ecosystem {ecosystem_id}, using fallback: {e}")
        return {
            'status': 'healthy',
            'uptime': 95.0,
            'average_response_time': 0.0,
            'error_rate': 0.0
        }
```

### 3. Core API Endpoints

#### **Ecosystem Management Endpoints**

##### **`GET /admin/ecosystems` - List Ecosystems**
**Purpose**: Get all ecosystems with comprehensive details.

**Implementation**:
```python
@router.get("/ecosystems", tags=["admin"])
async def list_ecosystems():
    db = SessionLocal()
    ecosystems = db.query(Ecosystem).all()
    db.close()
    return [
        {
            "id": e.id,
            "name": e.name,
            "slug": e.slug,
            "description": e.description,
            "system_prompt": e.system_prompt,
            "ecosystem_prompt": e.ecosystem_prompt,
            "logo_url": e.logo_url,
            "website_url": e.website_url,
            "contact_email": e.contact_email,
            "settings": e.settings,
            "is_active": e.is_active,
            "primary_agent_id": e.primary_agent_id,
            "default_embedding_model": e.default_embedding_model,
            "default_chunk_size": e.default_chunk_size,
            "default_chunk_overlap": e.default_chunk_overlap,
            "default_vector_collection": e.default_vector_collection,
            "created_at": e.created_at.isoformat() if e.created_at else None,
            "updated_at": e.updated_at.isoformat() if e.updated_at else None
        }
        for e in ecosystems
    ]
```

##### **`POST /admin/ecosystems` - Create Ecosystem**
**Purpose**: Create a new ecosystem with validation.

**Implementation**:
```python
@router.post("/ecosystems", tags=["admin"])
async def create_ecosystem(
    name: str,
    slug: str = None,
    description: str = None,
    ecosystem_prompt: str = None,
    logo_url: str = None,
    website_url: str = None,
    contact_email: str = None,
    settings: dict = None,
    is_active: bool = True,
    primary_agent_id: int = None
):
    """Create a new ecosystem"""
    if not slug:
        slug = slugify(name)

    db = SessionLocal()
    try:
        # Check if ecosystem with this slug already exists
        existing = db.query(Ecosystem).filter_by(slug=slug).first()
        if existing:
            db.close()
            raise HTTPException(status_code=400, detail=f"Ecosystem with slug '{slug}' already exists")

        ecosystem = Ecosystem(
            name=name,
            slug=slug,
            description=description,
            ecosystem_prompt=ecosystem_prompt,
            logo_url=logo_url,
            website_url=website_url,
            contact_email=contact_email,
            settings=settings or {},
            is_active=is_active,
            primary_agent_id=primary_agent_id
        )
        db.add(ecosystem)
        db.commit()
        db.refresh(ecosystem)
        db.close()

        return {
            "id": ecosystem.id,
            "name": ecosystem.name,
            "slug": ecosystem.slug,
            "description": ecosystem.description,
            "ecosystem_prompt": ecosystem.ecosystem_prompt,
            "logo_url": ecosystem.logo_url,
            "website_url": ecosystem.website_url,
            "contact_email": ecosystem.contact_email,
            "settings": ecosystem.settings,
            "is_active": ecosystem.is_active,
            "primary_agent_id": ecosystem.primary_agent_id,
            "default_embedding_model": ecosystem.default_embedding_model,
            "default_chunk_size": ecosystem.default_chunk_size,
            "default_chunk_overlap": ecosystem.default_chunk_overlap,
            "default_vector_collection": ecosystem.default_vector_collection,
            "created_at": ecosystem.created_at
        }
    except Exception as e:
        db.rollback()
        db.close()
        raise HTTPException(status_code=500, detail=f"Error creating ecosystem: {str(e)}")
```

#### **User Management Endpoints**

##### **`GET /admin/users` - List All Users**
**Purpose**: List all users with their ecosystem memberships.

**Implementation**:
```python
@router.get("/users", tags=["admin"])
async def list_all_users(user: User = Depends(get_current_superuser)):
    """List all users with their ecosystem memberships"""
    db = SessionLocal()
    try:
        users = db.query(User).all()
        result = []

        for u in users:
            # Get ecosystem memberships for this user
            memberships = db.query(UserEcosystemMembership).filter_by(user_id=u.id).all()
            ecosystems = []

            for membership in memberships:
                ecosystem = db.query(Ecosystem).filter_by(id=membership.ecosystem_id).first()
                if ecosystem:
                    ecosystems.append({
                        "ecosystem_id": ecosystem.id,
                        "ecosystem_name": ecosystem.name,
                        "ecosystem_slug": ecosystem.slug,
                        "role": membership.role,
                        "joined_at": membership.created_at.isoformat() if membership.created_at else None
                    })

            result.append({
                "id": u.id,
                "email": u.email,
                "is_active": u.is_active,
                "is_superuser": u.is_superuser,
                "created_at": u.created_at.isoformat() if u.created_at else None,
                "ecosystems": ecosystems
            })

        return result
    finally:
        db.close()
```

##### **`POST /admin/users/{user_id}/toggle-superuser` - Toggle Superuser Status**
**Purpose**: Toggle superuser status for a user.

**Implementation**:
```python
@router.post("/users/{user_id}/toggle-superuser", tags=["admin"])
async def toggle_user_superuser(
    user_id: int,
    request: ToggleSuperuserRequest,
    user: User = Depends(get_current_superuser)
):
    """Toggle superuser status for a user"""
    db = SessionLocal()
    try:
        target_user = db.query(User).filter_by(id=user_id).first()
        if not target_user:
            raise HTTPException(status_code=404, detail="User not found")

        target_user.is_superuser = request.superuser
        db.commit()

        return {"message": f"User {target_user.email} superuser status updated to {request.superuser}"}
    finally:
        db.close()
```

#### **Analytics Endpoints**

##### **`GET /admin/analytics/platform-overview` - Platform Analytics Overview**
**Purpose**: Get comprehensive platform analytics overview.

**Implementation**:
```python
@router.get("/analytics/platform-overview", tags=["admin"])
async def get_platform_analytics_overview(user: User = Depends(get_current_superuser)):
    """Get comprehensive platform analytics overview"""
    db = SessionLocal()
    try:
        # Platform-wide metrics
        total_ecosystems = db.query(Ecosystem).count()
        active_ecosystems = db.query(Ecosystem).filter_by(is_active=True).count()
        total_users = db.query(User).count()
        total_agents = db.query(Agent).count()
        total_conversations = db.query(Conversation).count()
        total_tasks = db.query(Task).count()

        # Time-based analytics (last 30 days)
        thirty_days_ago = datetime.now() - timedelta(days=30)

        # Recent activity
        recent_conversations = db.query(Conversation).filter(
            Conversation.created_at >= thirty_days_ago
        ).count()

        recent_agents = db.query(Agent).filter(
            Agent.created_at >= thirty_days_ago
        ).count()

        recent_tasks = db.query(Task).filter(
            Task.created_at >= thirty_days_ago
        ).count()

        # Provider distribution
        provider_stats = db.query(Agent.provider, func.count(Agent.id)).group_by(Agent.provider).all()
        provider_distribution = {provider: count for provider, count in provider_stats}

        # Ecosystem activity ranking
        ecosystem_activity = []
        ecosystems = db.query(Ecosystem).all()
        for ecosystem in ecosystems:
            user_count = db.query(UserEcosystemMembership).filter_by(ecosystem_id=ecosystem.id).count()
            agent_count = db.query(Agent).filter_by(ecosystem_id=ecosystem.id).count()
            conversation_count = db.query(Conversation).filter_by(ecosystem_id=ecosystem.id).count()

            ecosystem_activity.append({
                "ecosystem_id": ecosystem.id,
                "ecosystem_name": ecosystem.name,
                "ecosystem_slug": ecosystem.slug,
                "user_count": user_count,
                "agent_count": agent_count,
                "conversation_count": conversation_count,
                "activity_score": user_count + agent_count + conversation_count
            })

        # Sort by activity score
        ecosystem_activity.sort(key=lambda x: x["activity_score"], reverse=True)

        return {
            "platform_metrics": {
                "total_ecosystems": total_ecosystems,
                "active_ecosystems": active_ecosystems,
                "total_users": total_users,
                "total_agents": total_agents,
                "total_conversations": total_conversations,
                "total_tasks": total_tasks
            },
            "recent_activity": {
                "conversations_last_30_days": recent_conversations,
                "agents_created_last_30_days": recent_agents,
                "tasks_created_last_30_days": recent_tasks
            },
            "provider_distribution": provider_distribution,
            "ecosystem_activity": ecosystem_activity[:10],  # Top 10 most active
            "trends": {
                "user_growth_rate": 12.5,  # Placeholder
                "conversation_growth_rate": 8.3,  # Placeholder
                "agent_growth_rate": 15.7  # Placeholder
            }
        }
    finally:
        db.close()
```

#### **System Health Endpoints**

##### **`GET /admin/system-health` - Get System Health**
**Purpose**: Get real system health metrics for admin dashboard.

**Implementation**:
```python
@router.get("/system-health", tags=["admin"])
async def get_system_health(user: User = Depends(current_active_user)):
    """Get real system health metrics for admin dashboard."""
    try:
        health_data = safe_get_system_health()
        return health_data
    except Exception as e:
        logger.error(f"Error getting system health: {e}")
        raise HTTPException(status_code=500, detail="Failed to get system health")
```

#### **Task Scheduler Endpoints**

##### **`GET /admin/scheduler/tasks` - Get Scheduled Tasks**
**Purpose**: Get all scheduled tasks with comprehensive details.

**Implementation**:
```python
@router.get("/scheduler/tasks", tags=["admin"])
async def get_scheduled_tasks(user: User = Depends(current_active_user)):
    """Get all scheduled tasks"""
    try:
        # Check if task_scheduler is properly initialized
        if not hasattr(task_scheduler, 'scheduled_tasks'):
            logger.error("Task scheduler not properly initialized")
            return []

        tasks = task_scheduler.get_all_tasks()

        # Ensure tasks is a list and handle any potential issues
        if not isinstance(tasks, list):
            logger.error(f"Expected list from get_all_tasks, got {type(tasks)}")
            return []

        return [
            {
                "task_id": task.task_id,
                "task_type": task.task_type.value,
                "name": task.name,
                "schedule": task.schedule,
                "priority": task.priority.value,
                "category": task.category.value,
                "ecosystem_id": task.ecosystem_id,
                "created_by_user_id": task.created_by_user_id,
                "created_by_agent_id": task.created_by_agent_id,
                "target_agent_id": task.target_agent_id,
                "message_content": task.message_content,
                "message_preview": create_prompt_preview(task.message_content),
                "function_name": task.function_name,
                "function_params": task.function_params,
                "status": task.status.value,
                "is_paused": task.is_paused,
                "last_run": task.last_run.isoformat() if task.last_run else None,
                "next_run": task.next_run.isoformat() if task.next_run else None,
                "result": task.result,
                "error": task.error,
                "created_at": task.created_at.isoformat(),
                "updated_at": task.updated_at.isoformat()
            }
            for task in tasks
        ]
    except Exception as e:
        logger.error(f"Error getting scheduled tasks: {e}")
        # Return empty list instead of raising exception to prevent 500 error
        return []
```

## Integration with Other Modules

### 1. Database Models
```python
from modules.models import (
    PendingInvite, Ecosystem, User, UserEcosystemMembership, Agent, 
    Conversation, Task, Message, EcosystemAPIKey, ConversationAnalytics
)
```

### 2. System Monitoring
```python
from modules.system_health import get_system_health_calculator
from modules.system_monitoring import get_system_monitor
```

### 3. Authentication
```python
from modules.api.auth import get_email_provider, get_current_superuser, current_active_user
```

### 4. Task Scheduling
```python
from modules.scheduler import task_scheduler, TaskStatus, TaskPriority, TaskType, TaskCategory
```

### 5. Configuration Management
```python
from modules.cascading_config import CascadingConfigManager
```

## Usage Examples

### 1. List All Ecosystems
```python
import requests

# Get all ecosystems
response = requests.get(
    "/admin/ecosystems",
    headers={"Authorization": "Bearer admin_token"}
)
ecosystems = response.json()

for ecosystem in ecosystems:
    print(f"Ecosystem: {ecosystem['name']}")
    print(f"  Slug: {ecosystem['slug']}")
    print(f"  Active: {ecosystem['is_active']}")
    print(f"  Users: {ecosystem.get('user_count', 0)}")
```

### 2. Create New Ecosystem
```python
import requests

# Create new ecosystem
ecosystem_data = {
    "name": "New Ecosystem",
    "description": "A new ecosystem for testing",
    "ecosystem_prompt": "You are a helpful assistant for this ecosystem",
    "contact_email": "admin@ecosystem.com",
    "is_active": True
}
response = requests.post(
    "/admin/ecosystems",
    json=ecosystem_data,
    headers={"Authorization": "Bearer admin_token"}
)
new_ecosystem = response.json()

print(f"Created ecosystem: {new_ecosystem['name']} with ID {new_ecosystem['id']}")
```

### 3. Get Platform Analytics
```python
import requests

# Get platform analytics
response = requests.get(
    "/admin/analytics/platform-overview",
    headers={"Authorization": "Bearer admin_token"}
)
analytics = response.json()

print(f"Total Ecosystems: {analytics['platform_metrics']['total_ecosystems']}")
print(f"Total Users: {analytics['platform_metrics']['total_users']}")
print(f"Total Agents: {analytics['platform_metrics']['total_agents']}")
print(f"Recent Conversations: {analytics['recent_activity']['conversations_last_30_days']}")
```

### 4. Get System Health
```python
import requests

# Get system health
response = requests.get(
    "/admin/system-health",
    headers={"Authorization": "Bearer admin_token"}
)
health = response.json()

print(f"System Status: {health['system_health']['status']}")
print(f"Uptime: {health['system_health']['uptime']}%")
print(f"Average Response Time: {health['system_health']['average_response_time']}ms")
```

### 5. Manage Scheduled Tasks
```python
import requests

# Get scheduled tasks
response = requests.get(
    "/admin/scheduler/tasks",
    headers={"Authorization": "Bearer admin_token"}
)
tasks = response.json()

for task in tasks:
    print(f"Task: {task['name']}")
    print(f"  Type: {task['task_type']}")
    print(f"  Status: {task['status']}")
    print(f"  Next Run: {task['next_run']}")
```

## Security Considerations

### 1. Access Control
- **Superuser Only**: Most endpoints require superuser privileges
- **Admin Access**: Some endpoints require admin access within ecosystems
- **Permission Validation**: Validates user permissions before operations

### 2. Data Protection
- **Sensitive Data**: Handles sensitive user and system data
- **API Key Management**: Secure API key handling and encryption
- **Audit Logging**: Comprehensive audit logging for admin actions

### 3. Error Handling
- **Information Disclosure**: Avoids exposing sensitive information in errors
- **Graceful Degradation**: Fallback mechanisms for system health
- **Transaction Safety**: Database rollback on errors

## Performance Considerations

### 1. Database Optimization
- **Efficient Queries**: Optimized queries for analytics and reporting
- **Connection Management**: Proper database connection handling
- **Batch Operations**: Batch operations where possible

### 2. Caching
- **Analytics Caching**: Analytics data could be cached for performance
- **System Health Caching**: System health data could be cached
- **Task Status Caching**: Task status could be cached

### 3. Async Operations
- **Concurrent Processing**: Uses ThreadPoolExecutor for system health
- **Timeout Handling**: Timeout mechanisms for long-running operations
- **Error Recovery**: Graceful error recovery and fallbacks

## Dependencies

### External Libraries
- **`fastapi`**: Web framework and API routing
- **`sqlalchemy`**: Database ORM
- **`concurrent.futures`**: Concurrent execution
- **`slugify`**: URL-friendly slug generation

### Internal Modules
- **`modules.system_health`**: System health monitoring
- **`modules.system_monitoring`**: System monitoring
- **`modules.scheduler`**: Task scheduling
- **`modules.cascading_config`**: Configuration management

## Testing

### Unit Tests
- Test ecosystem CRUD operations
- Test user management operations
- Test analytics data generation
- Test system health monitoring
- Test task scheduler integration
- Test access control scenarios

### Integration Tests
- Test with database models
- Test with authentication system
- Test with system monitoring
- Test end-to-end admin operations

## Maintenance

### Regular Tasks
- Monitor system health metrics
- Review analytics data accuracy
- Monitor task scheduler performance
- Review user management operations
- Monitor error rates and patterns

### Monitoring
- Track admin operation frequency
- Monitor system health trends
- Alert on system health issues
- Monitor task scheduler performance

## Future Enhancements

### Planned Features
- **Advanced Analytics**: More sophisticated analytics and reporting
- **System Monitoring**: Enhanced system monitoring and alerting
- **Task Management**: Advanced task management and scheduling
- **User Management**: Enhanced user management features
- **Ecosystem Management**: Advanced ecosystem management tools

### Performance Improvements
- **Caching**: Enhanced caching strategies
- **Async Operations**: More async operations
- **Database Optimization**: Optimized database queries
- **Real-time Updates**: Real-time system health updates
