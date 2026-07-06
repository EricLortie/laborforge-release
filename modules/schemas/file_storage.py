"""
File Storage Schemas

Pydantic models for file storage operations and responses.
"""

from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
from datetime import datetime

class FileStorageProviderBase(BaseModel):
    """Base storage provider configuration"""
    provider_name: str = Field(..., description="Name of the storage provider")
    provider_config: Dict[str, Any] = Field(..., description="Provider-specific configuration")
    is_default: bool = Field(False, description="Whether this is the default provider")
    is_public: bool = Field(False, description="Whether this provider is publicly accessible")
    is_active: bool = Field(True, description="Whether this provider is active")

class FileStorageProviderCreate(FileStorageProviderBase):
    """Create a new storage provider"""
    pass

class FileStorageProviderUpdate(BaseModel):
    """Update storage provider settings"""
    provider_name: Optional[str] = None
    provider_config: Optional[Dict[str, Any]] = None
    is_default: Optional[bool] = None
    is_public: Optional[bool] = None
    is_active: Optional[bool] = None

class FileStorageProviderResponse(FileStorageProviderBase):
    """Storage provider response"""
    id: int
    ecosystem_id: int
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True

class FileRecordBase(BaseModel):
    """Base file record"""
    filename: str = Field(..., description="Original filename")
    canonical_key: str = Field(..., description="Canonical storage key")
    size_bytes: int = Field(..., description="File size in bytes")
    content_type: str = Field(..., description="MIME type")
    sha256_hash: str = Field(..., description="File hash for integrity")

class FileRecordCreate(FileRecordBase):
    """Create a new file record"""
    storage_provider_id: int
    agent_id: Optional[int] = None
    user_id: Optional[int] = None

class FileRecordResponse(FileRecordBase):
    """File record response"""
    id: int
    ecosystem_id: int
    storage_provider_id: int
    agent_id: Optional[int]
    user_id: Optional[int]
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True

class FileVersionBase(BaseModel):
    """Base file version"""
    version_number: int = Field(..., description="Version number")
    canonical_key: str = Field(..., description="Storage key for this version")
    size_bytes: int = Field(..., description="File size in bytes")
    content_type: str = Field(..., description="MIME type")
    sha256_hash: str = Field(..., description="File hash")

class FileVersionCreate(FileVersionBase):
    """Create a new file version"""
    file_id: int
    provider_version_id: Optional[str] = None

class FileVersionResponse(FileVersionBase):
    """File version response"""
    id: int
    file_id: int
    provider_version_id: Optional[str]
    created_at: datetime
    
    class Config:
        from_attributes = True

class FileProcessingJobBase(BaseModel):
    """Base file processing job"""
    pipeline_name: str = Field(..., description="Processing pipeline to use")
    status: str = Field("queued", description="Job status")
    progress: int = Field(0, description="Processing progress (0-100)")

class FileProcessingJobCreate(FileProcessingJobBase):
    """Create a new processing job"""
    file_id: int
    idempotency_key: str = Field(..., description="Unique key to prevent duplicate jobs")

class FileProcessingJobResponse(FileProcessingJobBase):
    """File processing job response"""
    id: int
    file_id: int
    idempotency_key: str
    retry_count: int
    last_retry_at: Optional[datetime]
    retry_after: Optional[datetime]
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True

class FileDeleteResponse(BaseModel):
    """File deletion response"""
    success: bool
    deleted_count: int
    error_message: Optional[str] = None

# Enhanced schemas for provider management (replacing the old ones below)
class ProviderStatistics(BaseModel):
    """Provider statistics and file counts"""
    provider_id: int
    file_count: int
    total_size_bytes: int
    directory_count: int
    last_file_upload: Optional[datetime]
    storage_used_percentage: float
    available_space: Optional[int]  # in bytes, null if not available
    error_rate: float  # percentage of failed operations
    avg_response_time_ms: float

class ProviderHealth(BaseModel):
    """Provider health and performance metrics"""
    provider_id: int
    is_healthy: bool
    last_check: datetime
    connectivity_status: str  # "connected", "disconnected", "degraded"
    storage_status: str  # "normal", "warning", "critical"
    performance_status: str  # "normal", "degraded", "poor"
    error_count: int
    warning_count: int
    recommendations: List[str]

class MigrationRequest(BaseModel):
    """Request to migrate files between providers"""
    source_provider_id: int
    target_provider_id: int
    file_ids: Optional[List[int]] = None  # None means migrate all files
    preserve_metadata: bool = True
    validate_after_migration: bool = True

class MigrationStatus(BaseModel):
    """Status of file migration operation"""
    migration_id: str
    status: str  # "pending", "running", "completed", "failed", "cancelled"
    progress: int  # 0-100
    files_total: int
    files_migrated: int
    files_failed: int
    total_size_bytes: int
    migrated_size_bytes: int
    started_at: datetime
    estimated_completion: Optional[datetime]
    error_message: Optional[str]
    details: Dict[str, Any]

class MigrationConfirmation(BaseModel):
    """Confirmation dialog for migration with warnings"""
    source_provider_name: str
    target_provider_name: str
    file_count: int
    total_size_bytes: int
    estimated_duration: str
    warnings: List[str]
    requires_confirmation: bool 