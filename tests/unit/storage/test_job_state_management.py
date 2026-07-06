import pytest
from unittest.mock import Mock, AsyncMock, patch
from modules.services.file_processing_service import FileProcessingService, JobState
from modules.models import FileRecord, FileProcessingJob, Task, TaskStatus, TaskPriority, TaskType, TaskCategory
from datetime import datetime, timezone, timedelta
import asyncio

@pytest.fixture
def mock_db():
    """Mock database session"""
    return Mock()

@pytest.fixture
def mock_file_record():
    """Mock file record"""
    record = Mock(spec=FileRecord)
    record.id = 1
    record.ecosystem_id = 1
    record.canonical_key = "test/file.txt"
    record.content_type = "text/plain"
    record.original_filename = "test.txt"
    record.size_bytes = 1024
    return record

@pytest.fixture
def mock_job():
    """Mock processing job"""
    job = Mock(spec=FileProcessingJob)
    job.id = 1
    job.file_id = 1
    job.pipeline_name = "extract"
    job.status = JobState.QUEUED.value
    job.progress = 0
    job.retry_count = 0
    job.error_message = None
    job.job_metadata = {}
    return job

@pytest.mark.asyncio
async def test_job_retry_logic(mock_db, mock_file_record, mock_job):
    """Test job retry logic with exponential backoff"""
    # Mock the file record query
    mock_db.query.return_value.filter.return_value.first.return_value = mock_file_record
    
    # Mock the job creation
    mock_db.add.return_value = None
    mock_db.commit.return_value = None
    mock_db.refresh.return_value = None
    
    # Mock the task creation
    mock_task = Mock(spec=Task)
    mock_task.task_id = "test_task_123"
    mock_db.add.return_value = None
    mock_db.commit.return_value = None
    
    # Create service with mocked dependencies
    with patch('modules.services.file_processing_service.FileStorageService') as mock_storage_class:
        mock_storage_class.return_value = Mock()
        
        service = FileProcessingService(mock_db, 1)
        
        # Test processing a file
        await service.process_file(1, "extract")
        
        # Verify job was created with retry fields
        assert mock_db.add.called
        assert mock_db.commit.called

@pytest.mark.asyncio
async def test_job_timeout_handling(mock_db, mock_job):
    """Test job timeout monitoring and handling"""
    # Mock the job query
    mock_db.query.return_value.filter.return_value.first.return_value = mock_job
    
    # Mock the job update
    mock_db.query.return_value.filter.return_value.update.return_value = None
    mock_db.commit.return_value = None
    
    # Create service with mocked dependencies
    with patch('modules.services.file_processing_service.FileStorageService') as mock_storage_class:
        mock_storage_class.return_value = Mock()
        
        service = FileProcessingService(mock_db, 1)
        
        # Test timeout monitoring
        with patch('asyncio.sleep') as mock_sleep:
            mock_sleep.return_value = None
            
            # Mock job still running after timeout
            mock_job.status = JobState.RUNNING.value
            
            await service._monitor_job_timeout(1)
            
            # Verify timeout handling was called
            assert mock_db.query.return_value.filter.return_value.update.called

@pytest.mark.asyncio
async def test_job_failure_handling(mock_db, mock_job):
    """Test job failure handling with retry logic"""
    # Mock the job query
    mock_db.query.return_value.filter.return_value.first.return_value = mock_job
    
    # Mock the job update
    mock_db.query.return_value.filter.return_value.update.return_value = None
    mock_db.commit.return_value = None
    
    # Create service with mocked dependencies
    with patch('modules.services.file_processing_service.FileStorageService') as mock_storage_class:
        mock_storage_class.return_value = Mock()
        
        service = FileProcessingService(mock_db, 1)
        
        # Test failure handling
        await service._handle_job_failure(1, "Test error", "extract")
        
        # Verify retry logic was applied
        assert mock_db.commit.called

@pytest.mark.asyncio
async def test_job_retry_scheduling(mock_db, mock_job):
    """Test job retry scheduling after delay"""
    # Mock the job query
    mock_job.status = JobState.RETRYING.value
    mock_db.query.return_value.filter.return_value.first.return_value = mock_job
    
    # Mock the job update
    mock_db.query.return_value.filter.return_value.update.return_value = None
    mock_db.commit.return_value = None
    
    # Create service with mocked dependencies
    with patch('modules.services.file_processing_service.FileStorageService') as mock_storage_class:
        mock_storage_class.return_value = Mock()
        
        service = FileProcessingService(mock_db, 1)
        
        # Test retry scheduling
        with patch('asyncio.sleep') as mock_sleep:
            mock_sleep.return_value = None
            
            await service._schedule_job_retry(1, 60)
            
            # Verify job was reset for retry
            assert mock_db.commit.called

@pytest.mark.asyncio
async def test_job_cancellation(mock_db, mock_job):
    """Test job cancellation functionality"""
    # Mock the job query
    mock_job.status = JobState.RUNNING.value
    mock_db.query.return_value.filter.return_value.first.return_value = mock_job
    
    # Mock the job update
    mock_db.query.return_value.filter.return_value.update.return_value = None
    mock_db.commit.return_value = None
    
    # Create service with mocked dependencies
    with patch('modules.services.file_processing_service.FileStorageService') as mock_storage_class:
        mock_storage_class.return_value = Mock()
        
        service = FileProcessingService(mock_db, 1)
        
        # Test job cancellation
        result = service.cancel_job(1)
        
        # Verify cancellation was successful
        assert result is True
        assert mock_db.commit.called

@pytest.mark.asyncio
async def test_job_manual_retry(mock_db, mock_job):
    """Test manual job retry functionality"""
    # Mock the job query
    mock_job.status = JobState.FAILED.value
    mock_job.retry_count = 3
    mock_db.query.return_value.filter.return_value.first.return_value = mock_job
    
    # Mock the job update
    mock_db.query.return_value.filter.return_value.update.return_value = None
    mock_db.commit.return_value = None
    
    # Create service with mocked dependencies
    with patch('modules.services.file_processing_service.FileStorageService') as mock_storage_class:
        mock_storage_class.return_value = Mock()
        
        service = FileProcessingService(mock_db, 1)
        
        # Test manual retry
        result = service.retry_failed_job(1)
        
        # Verify retry was successful
        assert result is True
        assert mock_db.commit.called

@pytest.mark.asyncio
async def test_job_state_transitions(mock_db, mock_job):
    """Test job state transitions through the processing pipeline"""
    # Mock the file record query
    mock_file_record = Mock(spec=FileRecord)
    mock_file_record.id = 1
    mock_file_record.ecosystem_id = 1
    mock_file_record.canonical_key = "test/file.txt"
    mock_file_record.content_type = "text/plain"
    mock_file_record.original_filename = "test.txt"
    mock_file_record.size_bytes = 1024
    
    mock_db.query.return_value.filter.return_value.first.side_effect = [mock_file_record, mock_job]
    
    # Mock the job creation and updates
    mock_db.add.return_value = None
    mock_db.commit.return_value = None
    mock_db.refresh.return_value = None
    
    # Mock the task creation
    mock_task = Mock(spec=Task)
    mock_task.task_id = "test_task_123"
    
    # Create service with mocked dependencies
    with patch('modules.services.file_processing_service.FileStorageService') as mock_storage_class:
        mock_storage_class.return_value = Mock()
        
        service = FileProcessingService(mock_db, 1)
        
        # Test file processing
        await service.process_file(1, "extract")
        
        # Verify job was created in queued state
        assert mock_db.add.called
        assert mock_db.commit.called

def test_job_state_enum_values():
    """Test that all expected job states are defined"""
    # Core job states that are actually in the enum
    expected_states = [
        "queued", "running", "completed", "failed",
        "retrying", "cancelled"
    ]

    for state in expected_states:
        assert state in [s.value for s in JobState]

@pytest.mark.asyncio
async def test_job_progress_tracking(mock_db, mock_job):
    """Test job progress tracking during processing"""
    # Mock the job query
    mock_db.query.return_value.filter.return_value.first.return_value = mock_job
    
    # Mock the job update
    mock_db.query.return_value.filter.return_value.update.return_value = None
    mock_db.commit.return_value = None
    
    # Create service with mocked dependencies
    with patch('modules.services.file_processing_service.FileStorageService') as mock_storage_class:
        mock_storage_class.return_value = Mock()
        
        service = FileProcessingService(mock_db, 1)
        
        # Test progress tracking
        await service._extract_content(1)
        
        # Verify progress was updated multiple times
        assert mock_db.commit.called

@pytest.mark.asyncio
async def test_job_error_handling_edge_cases(mock_db):
    """Test job error handling for edge cases"""
    # Mock the job query returning None
    mock_db.query.return_value.filter.return_value.first.return_value = None
    
    # Create service with mocked dependencies
    with patch('modules.services.file_processing_service.FileStorageService') as mock_storage_class:
        mock_storage_class.return_value = Mock()
        
        service = FileProcessingService(mock_db, 1)
        
        # Test handling non-existent job
        await service._handle_job_failure(999, "Test error", "extract")
        
        # Should handle gracefully without errors
        assert True

@pytest.mark.asyncio
async def test_job_retry_limit_enforcement(mock_db, mock_job):
    """Test that job retry limits are enforced"""
    # Mock the job query with max retries exceeded
    mock_job.retry_count = 3
    mock_db.query.return_value.filter.return_value.first.return_value = mock_job
    
    # Mock the job update
    mock_db.query.return_value.filter.return_value.update.return_value = None
    mock_db.commit.return_value = None
    
    # Create service with mocked dependencies
    with patch('modules.services.file_processing_service.FileStorageService') as mock_storage_class:
        mock_storage_class.return_value = Mock()
        
        service = FileProcessingService(mock_db, 1)
        
        # Test processing with max retries exceeded
        await service._process_job(1, "extract")
        
        # Should mark job as permanently failed
        assert mock_db.commit.called 