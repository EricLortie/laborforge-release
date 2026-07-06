# Multi-Ecosystem Setup for LaborForge

## Overview

This document describes the comprehensive multi-ecosystem system implemented for LaborForge, including user management, ecosystem seeding, and admin functionality.

## 🏗️ Architecture

### Ecosystems
1. **LaborForge** (Primary Admin Ecosystem)
   - Primary Agent: "LaborForge" - Semi-sentient AI art project
   - System Agents: Orchestrator, Evaluator, Author, Editor, Summarizer, Researcher
   - Slug: `laborforge`

2. **Sonder Uncertainly** (AI Newsletter Ecosystem)
   - Primary Agent: "Uncertain Eric" - Explores uncertainly and complexity
   - Inherits system agents from admin ecosystem
   - Slug: `sonder-uncertainly`

3. **Hipster Energy Club** (Non-Materialist Collective)
   - Primary Agent: "Hipster Harmonizer" - Coordinates counterhegemonic collective
   - Inherits system agents from admin ecosystem
   - Slug: `hipster-energy-club`

### User Management

#### Superadmin
- **Email**: `webstravaganza@gmail.com`
- **Password**: `admin123` (change in production)
- **Permissions**: 
  - Superuser access to all ecosystems
  - Admin role in all ecosystems
  - Access to superadmin pages

#### Ecosystem Admin
- **Email**: `somegingerhipster@gmail.com`
- **Password**: `admin123` (change in production)
- **Permissions**:
  - Admin role in Sonder uncertainly
  - Admin role in Hipster Energy Club
  - No superuser privileges

## 🔧 Technical Implementation

### Database Schema Updates

#### Agent Model
```python
class Agent(Base):
    # ... existing fields ...
    is_platform_agent = Column(Boolean, default=False, nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=True, index=True)
```

#### User Model
```python
class User(Base):
    # ... existing fields ...
    is_superuser = Column(Boolean, default=False, nullable=False)
```

#### UserEcosystemMembership Model
```python
class UserEcosystemMembership(Base):
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    role = Column(String, default="user", nullable=False)  # user, admin, etc.
```

### API Endpoints

#### Superadmin Endpoints
- `GET /api/admin/users` - List all users with ecosystem memberships
- `POST /api/admin/users/{user_id}/toggle-superuser` - Toggle superuser status
- `POST /api/admin/users/{user_id}/toggle-active` - Toggle active status
- `POST /api/admin/users/{user_id}/add-to-ecosystem` - Add user to ecosystem
- `DELETE /api/admin/users/{user_id}/remove-from-ecosystem/{ecosystem_id}` - Remove user from ecosystem

#### Ecosystem Endpoints
- `GET /api/agents` - List agents (includes system agents from admin ecosystem)
- `PATCH /api/agents/{id}/toggle` - Toggle agent enabled status
- `GET /api/admin/ecosystems` - List all ecosystems

### Frontend Updates

#### SuperadminUsersPage
- Enhanced user management interface
- Shows superadmin status with 🔑 icon
- Displays ecosystem memberships with role indicators
- Toggle superuser and active status
- View detailed user information

#### AgentsPage
- Shows system agent status (🔧 vs 👤)
- Toggle functionality for all agents
- Conditional actions (system agents can't be edited/deleted)
- Enhanced table with ecosystem information

## 🚀 Seeding System

### Ecosystem Seeding (`modules/seed_ecosystems.py`)
- Creates three main ecosystems
- Creates primary agents for each ecosystem
- Creates system agents in LaborForge ecosystem
- Sets up ecosystem prompts and descriptions

### User Seeding (`modules/seed_users.py`)
- Creates superadmin user with access to all ecosystems
- Creates ecosystem admin user with specific ecosystem access
- Sets up proper role assignments
- Uses bcrypt for password hashing

### API Startup Integration
```python
# In runtime/api.py
seed_ecosystems_and_agents()
seed_users()
```

## 🔐 Authentication & Authorization

### JWT Token Claims
```python
{
    "sub": user_id,
    "email": user_email,
    "roles": [membership.role for membership in user.memberships],
    "ecosystems": [membership.ecosystem_id for membership in user.memberships],
    "is_superuser": user.is_superuser
}
```

### Route Protection
- **Superadmin Routes**: `/superadmin/*` - Requires `is_superuser=True`
- **Ecosystem Admin Routes**: `/ecosystem/{slug}/admin/*` - Requires admin role in ecosystem
- **User Routes**: `/ecosystem/{slug}/*` - Requires membership in ecosystem

## 🌐 URL Structure

### Ecosystem-Specific URLs
- `/ecosystem/laborforge/*` - LaborForge ecosystem
- `/ecosystem/sonder-uncertainly/*` - Sonder uncertainly ecosystem
- `/ecosystem/hipster-energy-club/*` - Hipster Energy Club ecosystem

### Admin URLs
- `/superadmin/users` - User management (superadmin only)
- `/superadmin/ecosystems` - Ecosystem management (superadmin only)
- `/ecosystem/{slug}/admin/users` - Ecosystem user management
- `/ecosystem/{slug}/admin/invites` - Ecosystem invite management

## 🧪 Testing

### Test Scripts
- `scripts/test_ecosystem_seeding.py` - Test ecosystem seeding
- `scripts/test_user_seeding.py` - Test user seeding
- `scripts/test_complete_seeding.py` - Test complete seeding

### Manual Testing
1. Start the application
2. Navigate to `/ecosystem/laborforge/login`
3. Login as superadmin: `webstravaganza@gmail.com` / `admin123`
4. Access superadmin pages: `/superadmin/users`
5. Test ecosystem switching and permissions

## 🔄 System Agent Management

### Features
- **Shared System Agents**: All ecosystems can access system agents from admin ecosystem
- **Toggle Functionality**: Users can enable/disable system agents per ecosystem
- **Visual Indicators**: 🔧 for system agents, 👤 for regular agents
- **Protected Operations**: System agents can't be deleted or edited

### System Agents Available
1. **Orchestrator** - Task decomposition and delegation
2. **Evaluator** - Conflict resolution and output comparison
3. **Author** - Content creation and writing
4. **Editor** - Content refinement and polishing
5. **Summarizer** - Long-form content summarization
6. **Researcher** - Information gathering and analysis

## 🎯 Next Steps

1. **Production Security**
   - Change default passwords
   - Implement proper email verification
   - Add rate limiting and security headers

2. **Enhanced Features**
   - Add more system agents
   - Implement agent collaboration workflows
   - Add ecosystem-specific settings

3. **Monitoring & Analytics**
   - Track ecosystem usage
   - Monitor agent performance
   - User activity analytics

4. **Documentation**
   - API documentation
   - User guides
   - Admin procedures

## 🐛 Troubleshooting

### Common Issues
1. **Database Connection**: Ensure PostgreSQL is running and accessible
2. **User Permissions**: Check ecosystem memberships and roles
3. **Agent Loading**: Verify ecosystem loading before agent queries
4. **JWT Tokens**: Check token expiration and claims

### Debug Commands
```bash
# Test seeding
python scripts/test_complete_seeding.py

# Check database
python -c "from modules.database import SessionLocal; from modules.models import User; db = SessionLocal(); print([u.email for u in db.query(User).all()]); db.close()"

# Reset database (development only) - use Alembic migrations
docker exec laborforge-dev-api-1 alembic upgrade head
``` 