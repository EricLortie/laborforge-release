# Users API Module

## Overview

The `modules/api/users.py` module provides user profile management functionality for the LaborForge platform. It handles user profile retrieval, updates, and API key generation with proper access control and ecosystem isolation.

## Purpose

This module handles:
- User profile information retrieval
- User profile updates and management
- API key generation and management
- Access control and authorization
- User data validation and security

## Key Components

### 1. API Router Configuration

#### **Router Setup**
```python
router = APIRouter(prefix="/users", tags=["users"])
```

**Base URL**: `/users`
**Tags**: `["users"]`

### 2. Data Models

#### **UserProfileUpdate Model**
**Purpose**: Pydantic model for user profile updates.

```python
from modules.schemas import UserProfileUpdate
```

### 3. Core API Endpoints

#### **`GET /users/{user_id}/profile` - Get User Profile**
**Purpose**: Get user profile information with access control.

**Implementation**:
```python
@router.get("/{user_id}/profile")
async def get_user_profile(
    user_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Get user profile information."""
    # Users can only access their own profile, unless they're superuser
    if current_user.id != user_id and not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to access this profile"
        )

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    return {
        "id": user.id,
        "email": user.email,
        "username": user.username,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "avatar_url": user.avatar_url,
        "bio": user.bio,
        "timezone": user.timezone,
        "language_preference": user.language_preference,
        "ui_theme": user.ui_theme,
        "notification_preferences": user.notification_preferences,
        "privacy_settings": user.privacy_settings,
        "api_key": user.api_key,
        "last_login_at": user.last_login_at,
        "login_count": user.login_count,
        "created_at": user.created_at,
        "updated_at": user.updated_at,
        "is_superuser": user.is_superuser,
        "is_active": user.is_active
    }
```

**Key Features**:
- **Access Control**: Users can only access their own profile unless they're superuser
- **Comprehensive Data**: Returns all user profile information
- **Error Handling**: Proper 403/404 error handling
- **Security**: Validates user permissions before data access

#### **`PUT /users/{user_id}/profile` - Update User Profile**
**Purpose**: Update user profile information with validation.

**Implementation**:
```python
@router.put("/{user_id}/profile")
async def update_user_profile(
    user_id: int,
    profile_update: UserProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Update user profile information."""
    # Users can only update their own profile, unless they're superuser
    if current_user.id != user_id and not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to update this profile"
        )

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    # Update fields if provided
    update_data = profile_update.dict(exclude_unset=True)

    for field, value in update_data.items():
        if hasattr(user, field):
            setattr(user, field, value)

    try:
        db.commit()
        db.refresh(user)
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update profile"
        )

    return {
        "id": user.id,
        "email": user.email,
        "username": user.username,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "avatar_url": user.avatar_url,
        "bio": user.bio,
        "timezone": user.timezone,
        "language_preference": user.language_preference,
        "ui_theme": user.ui_theme,
        "notification_preferences": user.notification_preferences,
        "privacy_settings": user.privacy_settings,
        "api_key": user.api_key,
        "last_login_at": user.last_login_at,
        "login_count": user.login_count,
        "created_at": user.created_at,
        "updated_at": user.updated_at,
        "is_superuser": user.is_superuser,
        "is_active": user.is_active
    }
```

**Key Features**:
- **Access Control**: Users can only update their own profile unless they're superuser
- **Selective Updates**: Only updates provided fields using `exclude_unset=True`
- **Validation**: Uses Pydantic model for data validation
- **Error Handling**: Comprehensive error handling with rollback
- **Security**: Validates user permissions before updates

#### **`POST /users/{user_id}/generate-api-key` - Generate API Key**
**Purpose**: Generate a new API key for the user.

**Implementation**:
```python
@router.post("/{user_id}/generate-api-key")
async def generate_api_key(
    user_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Generate a new API key for the user."""
    # Users can only generate API keys for themselves, unless they're superuser
    if current_user.id != user_id and not current_user.is_superuser:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to generate API key for this user"
        )

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    # Generate a new API key (you might want to use a more sophisticated method)
    import secrets
    new_api_key = f"lf_{secrets.token_urlsafe(32)}"

    user.api_key = new_api_key

    try:
        db.commit()
        db.refresh(user)
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate API key"
        )

    return {"api_key": new_api_key}
```

**Key Features**:
- **Access Control**: Users can only generate API keys for themselves unless they're superuser
- **Secure Generation**: Uses `secrets.token_urlsafe(32)` for secure key generation
- **Key Format**: Generates keys with `lf_` prefix for identification
- **Error Handling**: Comprehensive error handling with rollback
- **Security**: Validates user permissions before key generation

## Integration with Other Modules

### 1. Authentication
```python
from modules.api.auth import get_current_user
```

### 2. Database Models
```python
from modules.models import User
```

### 3. Schemas
```python
from modules.schemas import UserProfileUpdate
```

### 4. Database Session
```python
from modules.database import get_db
```

## Usage Examples

### 1. Get User Profile
```python
import requests

# Get user profile
response = requests.get(
    "/users/123/profile",
    headers={"Authorization": "Bearer token"}
)
profile = response.json()

print(f"User: {profile['username']}")
print(f"Email: {profile['email']}")
print(f"Bio: {profile['bio']}")
print(f"UI Theme: {profile['ui_theme']}")
print(f"Last Login: {profile['last_login_at']}")
```

### 2. Update User Profile
```python
import requests

# Update user profile
profile_update = {
    "first_name": "John",
    "last_name": "Doe",
    "bio": "Updated bio",
    "timezone": "America/New_York",
    "language_preference": "en",
    "ui_theme": "dark",
    "notification_preferences": {
        "email_notifications": True,
        "push_notifications": False
    }
}
response = requests.put(
    "/users/123/profile",
    json=profile_update,
    headers={"Authorization": "Bearer token"}
)
updated_profile = response.json()

print(f"Updated profile: {updated_profile['username']}")
```

### 3. Generate API Key
```python
import requests

# Generate new API key
response = requests.post(
    "/users/123/generate-api-key",
    headers={"Authorization": "Bearer token"}
)
result = response.json()

print(f"New API Key: {result['api_key']}")
```

## Security Considerations

### 1. Access Control
- **Self-Access Only**: Users can only access their own profile data
- **Superuser Override**: Superusers can access any user's profile
- **Permission Validation**: Validates permissions before any operation

### 2. Data Validation
- **Pydantic Models**: Uses Pydantic for input validation
- **Selective Updates**: Only updates provided fields
- **Type Safety**: Ensures data type consistency

### 3. API Key Security
- **Secure Generation**: Uses cryptographically secure random generation
- **Key Format**: Consistent key format with prefix
- **Access Control**: Only authorized users can generate keys

### 4. Error Handling
- **Information Disclosure**: Avoids exposing sensitive information in errors
- **Proper Status Codes**: Uses appropriate HTTP status codes
- **Transaction Safety**: Database rollback on errors

## Performance Considerations

### 1. Database Optimization
- **Efficient Queries**: Single query to fetch user data
- **Connection Management**: Proper database connection handling
- **Transaction Management**: Proper commit/rollback handling

### 2. Caching
- **Profile Caching**: User profiles could be cached for performance
- **API Key Caching**: API keys could be cached for validation
- **Session Management**: Efficient session handling

### 3. Validation
- **Client-Side Validation**: Frontend validation for better UX
- **Server-Side Validation**: Backend validation for security
- **Input Sanitization**: Proper input sanitization

## Dependencies

### External Libraries
- **`fastapi`**: Web framework and API routing
- **`sqlalchemy`**: Database ORM
- **`pydantic`**: Data validation and serialization
- **`secrets`**: Secure random number generation

### Internal Modules
- **`modules.api.auth`**: Authentication and authorization
- **`modules.models`**: Database models
- **`modules.schemas`**: Pydantic schemas
- **`modules.database`**: Database session management

## Testing

### Unit Tests
- Test profile retrieval with different user permissions
- Test profile updates with various data combinations
- Test API key generation and validation
- Test access control scenarios
- Test error handling and edge cases

### Integration Tests
- Test with authentication system
- Test with database models
- Test with ecosystem isolation
- Test end-to-end user management flow

## Maintenance

### Regular Tasks
- Monitor user profile access patterns
- Review API key generation security
- Monitor error rates and patterns
- Review access control effectiveness

### Monitoring
- Track profile update frequency
- Monitor API key generation requests
- Alert on unauthorized access attempts
- Monitor database performance

## Future Enhancements

### Planned Features
- **Profile Picture Upload**: Support for avatar image uploads
- **Advanced Preferences**: More granular user preferences
- **Profile Privacy**: Enhanced privacy controls
- **API Key Management**: API key rotation and expiration
- **Two-Factor Authentication**: Enhanced security options

### Performance Improvements
- **Caching**: Enhanced caching strategies
- **Batch Operations**: Batch profile updates
- **Async Operations**: More async operations
- **Optimized Queries**: Database query optimization
