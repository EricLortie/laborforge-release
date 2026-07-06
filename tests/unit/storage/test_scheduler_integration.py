import pytest
from unittest.mock import Mock, AsyncMock, patch
from modules.services.file_processing_service import FileProcessingService
from modules.models import FileRecord, FileProcessingJob, Task, TaskStatus, TaskPriority, TaskType, TaskCategory
from datetime import datetime, timezone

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
    return record

@pytest.fixture
def mock_storage_service():
    """Mock storage service"""
    service = Mock()
    service._get_storage_provider_instance.return_value = Mock()
    return service

@pytest.mark.asyncio
async def test_create_processing_task(mock_db, mock_file_record):
    """Test creating a processing task with AP Scheduler integration"""
    # Mock the file record query
    mock_db.query.return_value.filter.return_value.first.return_value = mock_file_record
    
    # Mock the job creation
    mock_job = Mock(spec=FileProcessingJob)
    mock_job.id = 1
    mock_job.job_metadata = {}
    mock_db.add.return_value = None
    mock_db.commit.return_value = None
    mock_db.refresh.return_value = None
    
    # Mock the task creation
    mock_task = Mock(spec=Task)
    mock_db.add.return_value = None
    mock_db.commit.return_value = None
    
    # Create service with mocked dependencies
    with patch('modules.services.file_processing_service.FileStorageService') as mock_storage_class:
        mock_storage_class.return_value = Mock()
        
        service = FileProcessingService(mock_db, 1)
        
        # Test creating a processing task
        task_id = await service._create_processing_task(1, "extract", 1)
        
        # Verify task was created with correct parameters
        assert task_id.startswith("file_processing_1_extract_")
        assert mock_db.add.called
        assert mock_db.commit.called

@pytest.mark.asyncio
async def test_process_file_integration(mock_db, mock_file_record):
    """Test the complete file processing integration"""
    # Mock the file record query
    mock_db.query.return_value.filter.return_value.first.return_value = mock_file_record
    
    # Mock the job creation and update
    mock_job = Mock(spec=FileProcessingJob)
    mock_job.id = 1
    mock_job.job_metadata = {}
    mock_job.status = "queued"
    
    # Mock the task creation
    mock_task = Mock(spec=Task)
    mock_task.task_id = "test_task_123"
    
    # Mock database operations
    mock_db.add.return_value = None
    mock_db.commit.return_value = None
    mock_db.refresh.return_value = None
    
    # Create service with mocked dependencies
    with patch('modules.services.file_processing_service.FileStorageService') as mock_storage_class:
        mock_storage_class.return_value = Mock()
        
        service = FileProcessingService(mock_db, 1)
        
        # Test processing a file
        await service.process_file(1, "extract")
        
        # Verify job was created
        assert mock_db.add.called
        assert mock_db.commit.called
        
        # Verify task was created
        # The task creation should have been called
        assert mock_db.add.call_count >= 2  # Once for job, once for task

def test_get_task_by_job(mock_db):
    """Test retrieving AP Scheduler task by job ID"""
    # Mock job with task reference
    mock_job = Mock(spec=FileProcessingJob)
    mock_job.job_metadata = {"task_id": "test_task_123"}
    
    # Mock task
    mock_task = Mock(spec=Task)
    mock_task.task_id = "test_task_123"
    
    # Mock database queries
    mock_db.query.return_value.filter.return_value.first.side_effect = [mock_job, mock_task]
    
    service = FileProcessingService(mock_db, 1)
    
    # Test getting task by job
    task = service.get_task_by_job(1)
    
    assert task is not None
    assert task.task_id == "test_task_123"

def test_get_task_by_job_no_reference(mock_db):
    """Test retrieving task when job has no task reference"""
    # Mock job without task reference
    mock_job = Mock(spec=FileProcessingJob)
    mock_job.job_metadata = {}
    
    # Mock database query
    mock_db.query.return_value.filter.return_value.first.return_value = mock_job
    
    service = FileProcessingService(mock_db, 1)
    
    # Test getting task by job
    task = service.get_task_by_job(1)
    
    assert task is None

def test_get_task_by_job_job_not_found(mock_db):
    """Test retrieving task when job is not found"""
    # Mock database query returning None
    mock_db.query.return_value.filter.return_value.first.return_value = None
    
    service = FileProcessingService(mock_db, 1)
    
    # Test getting task by job
    task = service.get_task_by_job(999)
    
    assert task is None 