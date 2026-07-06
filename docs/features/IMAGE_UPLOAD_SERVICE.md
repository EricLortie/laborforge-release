# Image Upload Service - Centralized Image Management

**Status**: ✅ Implemented  
**Version**: 0.27.0  
**Date**: 2025-10-29

## Overview

The Image Upload Service provides a centralized, reusable system for uploading and managing images (avatars, logos, cover photos, etc.) across all entities in LaborForge. This DRY (Don't Repeat Yourself) approach ensures consistent handling, validation, and storage of images.

## Architecture

### Core Components

1. **`ImageUploadService`** (`modules/services/image_upload_service.py`)
   - Centralized service for all image uploads
   - Handles validation, storage, and URL generation
   - Multi-tenant: Uses ecosystem-scoped file storage providers
   - Supports local, S3, Azure, GCS, MinIO storage

2. **`images` API** (`modules/api/images.py`)
   - Unified endpoint for serving uploaded images
   - Path: `GET /api/images/{file_path:path}`
   - Security: Path traversal protection, 404 for missing files

3. **Entity-Specific APIs**
   - **Users**: `modules/api/users.py` - Avatar upload/delete
   - **Ecosystems**: `modules/api/ecosystem_images.py` - Logo and cover photo upload/delete

## Features

### Image Upload Service

```python
from modules.services.image_upload_service import ImageUploadService

# Initialize service for an ecosystem
service = ImageUploadService(db, ecosystem_id)

# Upload an image
result = await service.upload_image(
    file=uploaded_file,
    entity_type="user",  # or "ecosystem", "agent", etc.
    entity_id=user.id,
    image_type="avatar",  # or "logo", "cover", etc.
    max_size_mb=5,
    user_id=current_user.id
)
# Returns: {"success": True, "url": "/api/images/...", "file_id": 123, ...}

# Delete an image
result = await service.delete_image(
    canonical_key="ecosystem_1/branding/logo.jpg",
    entity_type="ecosystem",
    entity_id=ecosystem_id,
    user_id=current_user.id
)
```

### Validation

- **File Types**: Only images allowed (JPEG, PNG, GIF, WebP, SVG)
- **Size Limits**: Configurable per entity type
  - User avatars: 5MB
  - Ecosystem logos: 10MB
  - Ecosystem covers: 20MB
  - Agent avatars: 5MB
  - Content thumbnails: 5MB

### Storage

- **Multi-Tenant**: Each ecosystem uses its own configured storage provider
- **Organization**: Files organized by entity type and ID
  - Example: `ecosystem_1/branding/logo_ecosystem_1_20251029_120000.jpg`
- **Metadata**: Includes entity type, entity ID, upload timestamp, uploader

### URL Generation

- **Consistent Format**: `/api/images/{canonical_key}`
- **Example**: `/api/images/ecosystem_1/branding/logo_ecosystem_1_20251029_120000.jpg`
- **Cloud Storage**: For S3/Azure/GCS, uses pre-signed URLs (future enhancement)

## API Endpoints

### User Avatars

```http
POST /api/users/avatar
Authorization: Bearer {token}
Content-Type: multipart/form-data

file: <image file>
```

```http
DELETE /api/users/avatar
Authorization: Bearer {token}
```

### Ecosystem Branding

```http
POST /api/ecosystems/{ecosystem_id}/logo
Authorization: Bearer {token}
Content-Type: multipart/form-data

file: <image file>
```

```http
DELETE /api/ecosystems/{ecosystem_id}/logo
Authorization: Bearer {token}
```

```http
POST /api/ecosystems/{ecosystem_id}/cover-photo
Authorization: Bearer {token}
Content-Type: multipart/form-data

file: <image file>
```

```http
DELETE /api/ecosystems/{ecosystem_id}/cover-photo
Authorization: Bearer {token}
```

### Image Serving

```http
GET /api/images/{canonical_key}
```

Example: `GET /api/images/ecosystem_1/branding/logo_ecosystem_1_20251029_120000.jpg`

## Authorization

### User Avatars
- Users can only upload/delete their own avatars

### Ecosystem Branding
- **Superusers**: Can manage any ecosystem's images
- **Ecosystem Admins**: Can manage their own ecosystem's images
- **Members**: Cannot manage ecosystem branding

## Security Features

1. **File Type Validation**: Only allowed image MIME types
2. **Size Limits**: Enforced per entity type
3. **Path Traversal Protection**: Prevents accessing files outside uploads directory
4. **Audit Logging**: All uploads/deletions logged with user ID and timestamp
5. **Unique Filenames**: Timestamp-based to prevent collisions

## Database Schema

### User Model
```python
class User(Base):
    avatar_url = Column(String, nullable=True)
```

### Ecosystem Model
```python
class Ecosystem(Base):
    logo_url = Column(String, nullable=True)
    cover_photo_url = Column(String, nullable=True)
```

## Frontend Integration

### User Avatar Upload (Example)

```typescript
// Upload avatar
const formData = new FormData();
formData.append('file', avatarFile);

const response = await api.post('/api/users/avatar', formData, {
  headers: { 'Content-Type': 'multipart/form-data' }
});

// Avatar URL is returned and saved to user record
const avatarUrl = response.data.avatar_url;
// Example: "/api/images/ecosystem_1/vector_source/avatar_user_1_20251029_120000.jpg"
```

### Ecosystem Logo Upload (Example)

```typescript
// Upload logo
const formData = new FormData();
formData.append('file', logoFile);

const response = await api.post(`/api/ecosystems/${ecosystemId}/logo`, formData, {
  headers: { 'Content-Type': 'multipart/form-data' }
});

// Logo URL is returned and saved to ecosystem record
const logoUrl = response.data.logo_url;
```

## Usage Examples

### Adding a New Image Type

To add support for a new image type (e.g., agent avatars):

1. **Add size limit** to `ImageUploadService.DEFAULT_SIZE_LIMITS`:
   ```python
   "agent_avatar": 5,
   ```

2. **Create API endpoint** (e.g., in `modules/api/agents.py`):
   ```python
   @router.post("/{agent_id}/avatar")
   async def upload_agent_avatar(
       agent_id: int,
       file: UploadFile = File(...),
       current_user: User = Depends(current_active_user),
       db: Session = Depends(get_db)
   ):
       # Check authorization
       agent = check_agent_access(agent_id, current_user, db)
       
       # Use ImageUploadService
       image_service = ImageUploadService(db, agent.ecosystem_id)
       upload_result = await image_service.upload_image(
           file=file,
           entity_type="agent",
           entity_id=agent_id,
           image_type="avatar",
           max_size_mb=5,
           user_id=current_user.id
       )
       
       # Update agent's avatar_url
       agent.avatar_url = upload_result['url']
       db.commit()
       
       return {"success": True, "avatar_url": upload_result['url']}
   ```

3. **Add database column** (if not exists):
   ```python
   # In modules/models.py
   class Agent(Base):
       avatar_url = Column(String, nullable=True)
   ```

4. **Create migration**:
   ```bash
   docker exec -it api-1 alembic revision --autogenerate -m "add_agent_avatar_url"
   docker exec -it api-1 alembic upgrade head
   ```

## Benefits

### DRY Principle
- ✅ Single source of truth for image upload logic
- ✅ Consistent validation across all entity types
- ✅ Reusable service for any new image types

### Multi-Tenancy
- ✅ Each ecosystem uses its own storage provider
- ✅ Supports local, S3, Azure, GCS, MinIO
- ✅ Files organized by ecosystem

### Security
- ✅ Comprehensive validation (type, size)
- ✅ Path traversal protection
- ✅ Audit logging for all operations
- ✅ Authorization checks per entity type

### Maintainability
- ✅ Centralized service reduces code duplication
- ✅ Easy to add new image types
- ✅ Consistent error handling and logging

## Future Enhancements

1. **Image Processing**
   - Automatic resizing/optimization
   - Thumbnail generation
   - Format conversion

2. **Cloud Storage URLs**
   - Pre-signed URLs for S3/Azure/GCS
   - CDN integration for faster delivery

3. **Image Metadata**
   - EXIF data extraction
   - Dimensions, color profile
   - Alt text for accessibility

4. **Bulk Operations**
   - Upload multiple images at once
   - Batch delete/update

5. **Image Gallery**
   - Browse all images for an entity
   - Search and filter
   - Usage tracking

## Related Documentation

- **File Storage Service**: `modules/services/file_storage_service.py`
- **User Profile Enhancement**: `docs/features/FUTURE_NAVIGATION_ENHANCEMENTS.md`
- **Ecosystem Management**: `docs/architecture/modules/api/ecosystems.md`

## Changelog

### Version 0.27.0 (2025-10-29)
- ✅ Created `ImageUploadService` for centralized image handling
- ✅ Created unified `/api/images/` serving endpoint
- ✅ Refactored user avatar upload to use `ImageUploadService`
- ✅ Added ecosystem logo and cover photo upload endpoints
- ✅ Implemented consistent validation, storage, and URL generation
- ✅ Added comprehensive documentation

