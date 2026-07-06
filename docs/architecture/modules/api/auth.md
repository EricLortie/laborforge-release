# Authentication and Authorization Module

## Overview

The `modules/api/auth.py` module provides comprehensive authentication and authorization functionality for the LaborForge platform. It implements a multi-tenant authentication system with JWT tokens, user management, ecosystem-based access control, and OAuth2 integration.

## Purpose

This module handles:
- User authentication and session management
- JWT token generation and validation
- Multi-tenant ecosystem access control
- User registration and password management
- Ecosystem management and user invitations
- Role-based permissions within ecosystems

## Key Components

### 1. Custom JWT Strategy (`CustomJWTStrategy`)

**Purpose**: Extends FastAPI Users JWT strategy with custom claims for multi-tenant support.

**Key Features**:
- Custom token payload with user roles and ecosystem memberships
- 1-hour access token lifetime (3600 seconds)
- 7-day refresh token lifetime
- Ecosystem-specific access control

**Token Payload Structure**:
```json
{
  "sub": "user_id",
  "email": "user@example.com",
  "roles": ["admin", "user"],
  "ecosystems": [1, 2, 3],
  "exp": "expiration_timestamp"
}
```

### 2. User Manager (`UserManager`)

**Purpose**: Manages user lifecycle operations including registration, password reset, and verification.

**Key Methods**:
- `on_after_register()`: Handles post-registration logic
- `on_after_forgot_password()`: Manages password reset flow
- `on_after_update()`: Handles user profile updates

### 3. Authentication Backend

**Purpose**: Provides cookie-based authentication with JWT tokens.

**Configuration**:
- Cookie transport with secure settings
- Custom JWT strategy with ecosystem claims
- Automatic token refresh handling

## API Endpoints

### Authentication Endpoints

#### `POST /auth/login`
**Purpose**: Authenticate user and return access tokens.

**Parameters**:
- `email`: User email address
- `password`: User password

**Response**: Authentication tokens and user information

**Example Request**:
```json
{
  "email": "user@example.com",
  "password": "secure_password"
}
```

**Example Response**:
```json
{
  "access_token": "eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9...",
  "refresh_token": "refresh_token_string",
  "user": {
    "id": 1,
    "email": "user@example.com",
    "username": "username",
    "first_name": "John",
    "last_name": "Doe",
    "is_superuser": false,
    "is_active": true
  }
}
```

#### `POST /auth/register`
**Purpose**: Register a new user account.

**Parameters**:
- `email`: User email address
- `password`: User password

**Response**: User object with authentication tokens

**Example Request**:
```json
{
  "email": "newuser@example.com",
  "password": "secure_password"
}
```

#### `GET /auth/me`
**Purpose**: Get current user information.

**Authentication**: Required (JWT token)

**Response**: User profile with ecosystem memberships

#### `POST /auth/refresh`
**Purpose**: Refresh expired access tokens.

**Parameters**:
- `refresh_token`: Valid refresh token

**Response**: New access token

### Ecosystem Management Endpoints

#### `GET /user/ecosystems`
**Purpose**: Get user's ecosystem memberships.

**Authentication**: Required (JWT token)

**Response**: List of ecosystem memberships with roles

#### `POST /ecosystems/{ecosystem_slug}/invite`
**Purpose**: Create ecosystem invitation.

**Authentication**: Required (JWT token, admin role)

**Parameters**:
- `ecosystem_slug`: Target ecosystem slug
- `email`: Invitee email address
- `role`: Invitation role

**Response**: Invitation object

#### `POST /ecosystem/{ecosystem_slug}/accept-invite`
**Purpose**: Accept ecosystem invitation.

**Authentication**: Required (JWT token)

**Parameters**:
- `ecosystem_slug`: Ecosystem slug
- `invitation_token`: Valid invitation token

**Response**: Updated user memberships

#### `GET /ecosystems/{ecosystem_id}/users`
**Purpose**: List users in an ecosystem.

**Authentication**: Required (JWT token, admin role)

**Parameters**:
- `ecosystem_id`: Ecosystem identifier

**Response**: List of users in ecosystem

#### `POST /ecosystems/{ecosystem_id}/users/{user_id}/set-admin`
**Purpose**: Set user as admin in ecosystem.

**Authentication**: Required (JWT token, admin role)

**Parameters**:
- `ecosystem_id`: Ecosystem identifier
- `user_id`: User identifier

**Response**: Updated user membership

#### `GET /ecosystems/{ecosystem_id}/users/me`
**Purpose**: Get current user's membership in ecosystem.

**Authentication**: Required (JWT token)

**Parameters**:
- `ecosystem_id`: Ecosystem identifier

**Response**: User membership information

#### `GET /ecosystems/{ecosystem_id}/primary-agent`
**Purpose**: Get primary agent for ecosystem.

**Authentication**: Required (JWT token)

**Parameters**:
- `ecosystem_id`: Ecosystem identifier

**Response**: Primary agent information

### Admin Endpoints

#### `GET /admin/ecosystems`
**Purpose**: List all ecosystems (admin only).

**Authentication**: Required (JWT token, superuser)

**Response**: List of all ecosystems

#### `POST /admin/ecosystems`
**Purpose**: Create a new ecosystem (admin only).

**Authentication**: Required (JWT token, superuser)

**Request Body**: Ecosystem creation data

**Response**: Created ecosystem object

#### `GET /admin/ecosystems/{ecosystem_id}`
**Purpose**: Get specific ecosystem details (admin only).

**Authentication**: Required (JWT token, superuser)

**Parameters**:
- `ecosystem_id`: Ecosystem identifier

**Response**: Ecosystem details

#### `PUT /admin/ecosystems/{ecosystem_id}`
**Purpose**: Update ecosystem (admin only).

**Authentication**: Required (JWT token, superuser)

**Parameters**:
- `ecosystem_id`: Ecosystem identifier

**Request Body**: Updated ecosystem data

**Response**: Updated ecosystem object

#### `DELETE /admin/ecosystems/{ecosystem_id}`
**Purpose**: Delete ecosystem (admin only).

**Authentication**: Required (JWT token, superuser)

**Parameters**:
- `ecosystem_id`: Ecosystem identifier

**Response**: Success confirmation

### Tool Configuration Endpoints

#### `GET /ecosystems/{ecosystem_slug}/tools`
**Purpose**: Get available tools for ecosystem.

**Authentication**: Required (JWT token)

**Parameters**:
- `ecosystem_slug`: Ecosystem slug

**Response**: List of available tools

#### `POST /ecosystems/{ecosystem_slug}/tools/{tool_id}/configure`
**Purpose**: Configure tool for ecosystem.

**Authentication**: Required (JWT token, admin role)

**Parameters**:
- `ecosystem_slug`: Ecosystem slug
- `tool_id`: Tool identifier

**Request Body**: Tool configuration data

**Response**: Updated tool configuration

### Test Endpoints

#### `GET /test`
**Purpose**: Test endpoint for development.

**Authentication**: None

**Response**: Test response

#### `GET /protected-superadmin`
**Purpose**: Test superadmin access.

**Authentication**: Required (JWT token, superuser)

**Response**: Success confirmation

## Authentication Flow

### 1. User Registration
```
User Registration → Email Verification → Ecosystem Assignment → Access Granted
```

### 2. User Login
```
Login Request → Credential Validation → JWT Generation → Token Response
```

### 3. Token Refresh
```
Expired Token → Refresh Request → Token Validation → New Token Generation
```

### 4. Ecosystem Access
```
Request → Token Validation → Ecosystem Check → Role Verification → Access Granted/Denied
```

## Security Features

### 1. JWT Token Security
- **Secret Key**: Configurable via `AUTH_SECRET` environment variable
- **Algorithm**: HS256 for token signing
- **Expiration**: 1-hour access token lifetime
- **Refresh Tokens**: Separate secret for refresh token validation

### 2. Password Security
- **Hashing**: bcrypt password hashing
- **Strength**: Configurable password requirements
- **Reset**: Secure password reset with time-limited tokens

### 3. Multi-Tenant Security
- **Ecosystem Isolation**: Users can only access assigned ecosystems
- **Role-Based Access**: Granular permissions within ecosystems
- **Invitation System**: Secure ecosystem invitation and acceptance

### 4. Cookie Security
- **Secure**: Only sent over HTTPS
- **HttpOnly**: Not accessible via JavaScript
- **SameSite**: Lax policy for CSRF protection
- **Max Age**: 1-hour cookie lifetime

## Configuration

### Environment Variables
- `AUTH_SECRET`: JWT signing secret (required)
- `REFRESH_SECRET`: Refresh token secret (required)
- `REFRESH_TOKEN_EXPIRE_SECONDS`: Refresh token lifetime (default: 7 days)

### Database Dependencies
- `User`: User account information
- `Ecosystem`: Multi-tenant ecosystem data
- `UserEcosystemMembership`: User-ecosystem relationships
- `PendingInvite`: Ecosystem invitation management

## Error Handling

### Common Error Responses

#### 401 Unauthorized
```json
{
  "detail": "Invalid credentials"
}
```

#### 403 Forbidden
```json
{
  "detail": "Insufficient permissions for this ecosystem"
}
```

#### 404 Not Found
```json
{
  "detail": "User or ecosystem not found"
}
```

#### 422 Validation Error
```json
{
  "detail": "Invalid input data",
  "errors": ["field_name": "error_message"]
}
```

## Usage Examples

### 1. User Login
```python
import requests

response = requests.post("/auth/login", json={
    "email": "user@example.com",
    "password": "secure_password"
})

if response.status_code == 200:
    tokens = response.json()
    access_token = tokens["access_token"]
    # Use access_token for authenticated requests
```

### 2. Authenticated Request
```python
headers = {"Authorization": f"Bearer {access_token}"}
response = requests.get("/auth/me", headers=headers)

if response.status_code == 200:
    user_info = response.json()
    print(f"Current user: {user_info['email']}")
```

### 3. Ecosystem Management
```python
# Get user's ecosystems
response = requests.get("/user/ecosystems", headers=headers)
ecosystems = response.json()

# Invite user to ecosystem
response = requests.post(
    "/ecosystems/laborforge/invite",
    headers=headers,
    json={"email": "newuser@example.com", "role": "user"}
)
```

### 4. Admin Operations
```python
# List all ecosystems (superuser only)
response = requests.get("/admin/ecosystems", headers=headers)
ecosystems = response.json()

# Create new ecosystem
response = requests.post(
    "/admin/ecosystems",
    headers=headers,
    json={
        "name": "New Ecosystem",
        "slug": "new-ecosystem",
        "description": "A new ecosystem"
    }
)
```

## Dependencies

### External Libraries
- `fastapi`: Web framework
- `fastapi-users`: User management framework
- `sqlalchemy`: Database ORM
- `passlib`: Password hashing
- `python-jose`: JWT token handling
- `slugify`: String slugification

### Internal Modules
- `modules.models`: Database models
- `modules.database`: Database connection
- `modules.api.models`: API request/response models

## Performance Considerations

### 1. Token Validation
- JWT tokens are stateless and don't require database lookups
- Token validation is performed on every request
- Consider implementing token blacklisting for logout

### 2. Database Queries
- User memberships are cached in JWT tokens
- Minimize database queries for authentication
- Use efficient queries for ecosystem membership checks

### 3. Session Management
- Cookie-based sessions for web clients
- Stateless JWT tokens for API clients
- Automatic token refresh to maintain sessions

## Testing

### Unit Tests
- Test JWT token generation and validation
- Test user registration and login flows
- Test ecosystem membership management
- Test password reset functionality

### Integration Tests
- Test complete authentication flows
- Test multi-tenant access control
- Test invitation system
- Test admin operations

### Security Tests
- Test token security and expiration
- Test password strength requirements
- Test ecosystem isolation
- Test role-based access control

## Maintenance

### Regular Tasks
- Monitor authentication logs for security issues
- Review and rotate JWT secrets periodically
- Update password requirements as needed
- Clean up expired invitations and tokens

### Monitoring
- Track authentication success/failure rates
- Monitor token usage patterns
- Alert on suspicious authentication attempts
- Monitor ecosystem access patterns

## Future Enhancements

### Planned Features
- Multi-factor authentication (MFA)
- Single sign-on (SSO) integration
- Advanced role management
- Audit logging for authentication events
- Rate limiting for authentication endpoints

### Security Improvements
- Token blacklisting for logout
- Advanced threat detection
- Biometric authentication support
- Hardware security key integration