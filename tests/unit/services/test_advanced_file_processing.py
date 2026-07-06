"""
Advanced File Processing Service Tests

Comprehensive unit tests for content extraction, vector embedding,
file transformation, and batch processing services.
"""

import pytest
import asyncio
import tempfile
import os
from unittest.mock import Mock, patch, AsyncMock, MagicMock
from typing import Dict, Any, List
from datetime import datetime, timezone
from pathlib import Path

from modules.services.content_extraction_service import (
    ContentExtractionService, PDFExtractor, OfficeDocumentExtractor,
    ImageExtractor, TextFileExtractor
)
from modules.services.vector_embedding_service import (
    VectorEmbeddingService, TextChunker
)
from modules.services.file_transformation_service import (
    FileTransformationService, ImageTransformer, PDFTransformer, MediaTransformer
)
from modules.services.batch_processing_service import (
    BatchProcessingService, ProcessingWorkflow, BatchProcessingJob
)

@pytest.fixture
def mock_ecosystem_id():
    return 1

@pytest.fixture
def mock_cache_service():
    cache_service = Mock()
    cache_service.cache_file_metadata = AsyncMock(return_value=True)
    cache_service.get_cached_file_metadata = AsyncMock(return_value=None)
    return cache_service

@pytest.fixture
def mock_file_performance_monitor():
    monitor = Mock()
    monitor.monitor_operation = AsyncMock()
    return monitor

@pytest.fixture
def mock_file_message_bus():
    bus = Mock()
    bus.publish_event = Mock(return_value=True)
    return bus

@pytest.fixture
def sample_text_content():
    return """
    This is a sample text document for testing purposes.
    
    It contains multiple paragraphs with different content.
    
    The text includes various elements like:
    - Bullet points
    - Multiple sentences
    - Different formatting
    
    This should be sufficient for testing text processing capabilities.
    """

@pytest.fixture
def sample_pdf_content():
    return b"%PDF-1.4\n1 0 obj\n<<\n/Type /Catalog\n/Pages 2 0 R\n>>\nendobj\n2 0 obj\n<<\n/Type /Pages\n/Kids [3 0 R]\n/Count 1\n>>\nendobj\n3 0 obj\n<<\n/Type /Page\n/Parent 2 0 R\n/MediaBox [0 0 612 792]\n/Contents 4 0 R\n>>\nendobj\n4 0 obj\n<<\n/Length 44\n>>\nstream\nBT\n/F1 12 Tf\n72 720 Td\n(Hello World) Tj\nET\nendstream\nendobj\nxref\n0 5\n0000000000 65535 f \n0000000009 00000 n \n0000000058 00000 n \n0000000111 00000 n \n0000000206 00000 n \ntrailer\n<<\n/Size 5\n/Root 1 0 R\n>>\nstartxref\n297\n%%EOF"

@pytest.fixture
def sample_image_content():
    # Create a simple test image
    from PIL import Image, ImageDraw
    
    # Create a 100x100 white image with some text
    img = Image.new('RGB', (100, 100), color='white')
    draw = ImageDraw.Draw(img)
    draw.text((10, 40), "Test Image", fill='black')
    
    return img

class TestTextChunker:
    """Test text chunking strategies"""
    
    def test_fixed_size_chunking(self, sample_text_content):
        chunker = TextChunker(chunk_size=100, chunk_overlap=20)
        chunks = chunker.chunk_text(sample_text_content, "fixed_size")
        
        assert len(chunks) > 0
        assert all(chunk["length"] <= 100 for chunk in chunks)
        assert all("text" in chunk for chunk in chunks)
        assert all("chunk_id" in chunk for chunk in chunks)
    
    def test_semantic_chunking(self, sample_text_content):
        chunker = TextChunker(chunk_size=200, chunk_overlap=50)
        chunks = chunker.chunk_text(sample_text_content, "semantic")
        
        assert len(chunks) > 0
        assert all(chunk["length"] <= 200 for chunk in chunks)
        assert all("chunk_type" in chunk for chunk in chunks)
        assert all(chunk["chunk_type"] == "semantic" for chunk in chunks)
    
    def test_paragraph_chunking(self, sample_text_content):
        chunker = TextChunker()
        chunks = chunker.chunk_text(sample_text_content, "paragraph")
        
        assert len(chunks) > 0
        assert all(chunk["chunk_type"] == "paragraph" for chunk in chunks)
    
    def test_unknown_strategy_fallback(self, sample_text_content):
        chunker = TextChunker()
        chunks = chunker.chunk_text(sample_text_content, "unknown_strategy")
        
        # Should fall back to fixed_size
        assert len(chunks) > 0

class TestContentExtractionService:
    """Test content extraction service"""
    
    @pytest.mark.asyncio
    async def test_get_supported_mime_types(self, mock_ecosystem_id):
        with patch('modules.services.content_extraction_service.get_file_cache_service'):
            service = ContentExtractionService(mock_ecosystem_id)
            supported_types = await service.get_supported_mime_types()
            
            assert len(supported_types) > 0
            assert "application/pdf" in supported_types
            assert "image/jpeg" in supported_types
    
    @pytest.mark.asyncio
    async def test_can_extract(self, mock_ecosystem_id):
        with patch('modules.services.content_extraction_service.get_file_cache_service'):
            service = ContentExtractionService(mock_ecosystem_id)
            
            # Test supported types
            assert await service.can_extract("application/pdf") == True
            assert await service.can_extract("image/jpeg") == True
            
            # Test unsupported types
            assert await service.can_extract("application/unknown") == False
    
    @pytest.mark.asyncio
    async def test_extract_content_with_cache(self, mock_ecosystem_id):
        with patch('modules.services.content_extraction_service.get_file_cache_service') as mock_cache:
            mock_cache.return_value.get_cached_file_metadata = AsyncMock(return_value={
                "success": True,
                "text_content": "Cached content"
            })

            service = ContentExtractionService(mock_ecosystem_id)
            result = await service.extract_content("test.pdf", "application/pdf")

            assert result["success"] == True
            assert result["text_content"] == "Cached content"
    
    @pytest.mark.asyncio
    async def test_batch_extract(self, mock_ecosystem_id):
        with patch('modules.services.content_extraction_service.get_file_cache_service'):
            service = ContentExtractionService(mock_ecosystem_id)
            
            files = [
                ("file1.pdf", "application/pdf", {}),
                ("file2.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", {})
            ]
            
            results = await service.batch_extract(files)
            assert len(results) == 2

class TestPDFExtractor:
    """Test PDF content extraction"""
    
    @pytest.mark.asyncio
    async def test_pdf_extractor_initialization(self, mock_ecosystem_id):
        extractor = PDFExtractor(mock_ecosystem_id)
        
        assert extractor.extractor_name == "pdf_extractor"
        assert "application/pdf" in extractor.supported_mime_types
        assert extractor.ecosystem_id == mock_ecosystem_id
    
    @pytest.mark.asyncio
    async def test_can_extract_pdf(self, mock_ecosystem_id):
        extractor = PDFExtractor(mock_ecosystem_id)
        
        assert await extractor.can_extract("application/pdf") == True
        assert await extractor.can_extract("text/plain") == False
    
    @pytest.mark.asyncio
    async def test_pdf_extraction_with_mock_libraries(self, mock_ecosystem_id, sample_pdf_content):
        # Create mock pdfplumber module
        mock_pdfplumber_module = MagicMock()
        mock_pdf = Mock()
        mock_page = Mock()
        mock_page.extract_text.return_value = "Sample PDF text"
        mock_page.width = 612
        mock_page.height = 792
        mock_pdf.pages = [mock_page]
        mock_pdf.metadata = {"Title": "Test PDF"}
        mock_pdfplumber_module.open.return_value.__enter__.return_value = mock_pdf

        import modules.services.content_extraction_service as ces_module
        with patch.object(ces_module, 'PDF_AVAILABLE', True), \
             patch.object(ces_module, 'pdfplumber', mock_pdfplumber_module, create=True), \
             patch.object(ces_module, 'get_file_cache_service'):

            extractor = PDFExtractor(mock_ecosystem_id)

            with tempfile.NamedTemporaryFile(suffix='.pdf', delete=False) as temp_file:
                temp_file.write(sample_pdf_content)
                temp_file.flush()

                result = await extractor.extract_content(
                    temp_file.name, "application/pdf"
                )

                assert result["success"] == True
                assert "Sample PDF text" in result["text_content"]
                assert len(result["pages"]) == 1
                assert "pdfplumber" in result["extraction_methods"]

            # Cleanup
            os.unlink(temp_file.name)

class TestVectorEmbeddingService:
    """Test vector embedding service"""
    
    @pytest.mark.asyncio
    async def test_embedding_service_initialization(self, mock_ecosystem_id):
        with patch('modules.services.vector_embedding_service.get_file_cache_service'), \
             patch('modules.services.vector_embedding_service.get_content_extraction_service'):
            
            service = VectorEmbeddingService(mock_ecosystem_id)
            
            assert service.ecosystem_id == mock_ecosystem_id
            assert service.embedding_dimensions == 1536
            assert service.text_chunker is not None
    
    @pytest.mark.asyncio
    async def test_configure_embedding_model(self, mock_ecosystem_id):
        with patch('modules.services.vector_embedding_service.get_file_cache_service'), \
             patch('modules.services.vector_embedding_service.get_content_extraction_service'):
            
            service = VectorEmbeddingService(mock_ecosystem_id)
            
            config = {"dimensions": 768, "model_type": "sentence-transformers"}
            success = await service.configure_embedding_model("test-model", config)
            
            assert success == True
            assert service.embedding_model["name"] == "test-model"
            assert service.embedding_dimensions == 768
    
    @pytest.mark.asyncio
    async def test_generate_embeddings(self, mock_ecosystem_id):
        with patch('modules.services.vector_embedding_service.get_file_cache_service'), \
             patch('modules.services.vector_embedding_service.get_content_extraction_service'):
            
            service = VectorEmbeddingService(mock_ecosystem_id)
            service.embedding_model = {"name": "test", "config": {}, "dimensions": 1536}
            
            text = "Sample text for embedding"
            embedding = await service.generate_embeddings(text)
            
            assert len(embedding) == 1536
            assert all(isinstance(val, (int, float)) for val in embedding)
    
    @pytest.mark.asyncio
    async def test_process_file_for_embeddings(self, mock_ecosystem_id):
        with patch('modules.services.vector_embedding_service.get_file_cache_service') as mock_cache_factory, \
             patch('modules.services.vector_embedding_service.get_content_extraction_service') as mock_extraction, \
             patch('modules.services.vector_embedding_service.file_message_bus'):

            # Mock cache service with async methods
            mock_cache_service = MagicMock()
            mock_cache_service.get_cached_file_metadata = AsyncMock(return_value=None)
            mock_cache_service.set_cached_file_metadata = AsyncMock(return_value=True)
            mock_cache_service.cache_file_metadata = AsyncMock(return_value=True)
            mock_cache_factory.return_value = mock_cache_service

            # Mock content extraction with async method
            mock_extraction_service = MagicMock()
            mock_extraction_service.extract_content = AsyncMock(return_value={
                "success": True,
                "text_content": "Sample extracted text for embedding generation"
            })
            mock_extraction.return_value = mock_extraction_service

            service = VectorEmbeddingService(mock_ecosystem_id)
            service.embedding_model = {"name": "test", "config": {}, "dimensions": 1536}
            
            with tempfile.NamedTemporaryFile(suffix='.txt', delete=False) as temp_file:
                temp_file.write(b"Sample text content")
                temp_file.flush()
                
                result = await service.process_file_for_embeddings(
                    temp_file.name, "text/plain", "semantic"
                )
                
                assert result["success"] == True
                assert result["total_chunks"] > 0
                assert len(result["embeddings"]) > 0
            
            # Cleanup
            os.unlink(temp_file.name)

class TestFileTransformationService:
    """Test file transformation service"""
    
    @pytest.mark.asyncio
    async def test_transformation_service_initialization(self, mock_ecosystem_id):
        with patch('modules.services.file_transformation_service.get_file_cache_service'):
            service = FileTransformationService(mock_ecosystem_id)
            
            assert service.ecosystem_id == mock_ecosystem_id
            assert len(service.transformers) > 0
            assert "image/jpeg" in service.transformation_capabilities
    
    @pytest.mark.asyncio
    async def test_get_supported_transformations(self, mock_ecosystem_id):
        with patch('modules.services.file_transformation_service.get_file_cache_service'):
            service = FileTransformationService(mock_ecosystem_id)
            
            transformations = await service.get_supported_transformations()
            assert len(transformations) > 0
    
    @pytest.mark.asyncio
    async def test_can_transform(self, mock_ecosystem_id):
        with patch('modules.services.file_transformation_service.get_file_cache_service'):
            service = FileTransformationService(mock_ecosystem_id)
            
            # Test supported transformation
            assert await service.can_transform("image/jpeg", "image/png") == True
            
            # Test unsupported transformation
            assert await service.can_transform("text/plain", "image/jpeg") == False

class TestImageTransformer:
    """Test image transformation capabilities"""
    
    @pytest.mark.asyncio
    async def test_image_transformer_initialization(self, mock_ecosystem_id):
        with patch('modules.services.file_transformation_service.get_file_cache_service'):
            transformer = ImageTransformer(mock_ecosystem_id)
            
            assert transformer.transformer_name == "image_transformer"
            assert "image/jpeg" in transformer.supported_input_types
            assert "image/png" in transformer.supported_output_types
    
    @pytest.mark.asyncio
    async def test_image_resize_transformation(self, mock_ecosystem_id, sample_image_content):
        with patch('modules.services.file_transformation_service.get_file_cache_service'), \
             patch('modules.services.file_transformation_service.IMAGE_PROCESSING_AVAILABLE', True):
            
            transformer = ImageTransformer(mock_ecosystem_id)
            
            with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as input_file, \
                 tempfile.NamedTemporaryFile(suffix='.jpg', delete=False) as output_file:
                
                # Save sample image
                sample_image_content.save(input_file.name, 'PNG')
                
                options = {
                    "resize": {"width": 50, "height": 50},
                    "jpeg_quality": 90
                }
                
                result = await transformer.transform(
                    input_file.name, output_file.name, "image/png", "image/jpeg", options
                )
                
                assert result["success"] == True
                assert "resize_to_(50, 50)" in result["transformations_applied"]
                assert result["output_stats"]["width"] == 50
                assert result["output_stats"]["height"] == 50
                
                # Cleanup
                os.unlink(input_file.name)
                os.unlink(output_file.name)

class TestBatchProcessingService:
    """Test batch processing service"""
    
    @pytest.mark.asyncio
    async def test_batch_service_initialization(self, mock_ecosystem_id):
        with patch('modules.services.batch_processing_service.get_file_cache_service'), \
             patch('modules.services.batch_processing_service.get_content_extraction_service'), \
             patch('modules.services.batch_processing_service.get_vector_embedding_service'), \
             patch('modules.services.batch_processing_service.get_file_transformation_service'):
            
            service = BatchProcessingService(mock_ecosystem_id)
            
            assert service.ecosystem_id == mock_ecosystem_id
            assert len(service.workflows) > 0
            assert "content_extraction" in service.workflows
            assert "vector_embedding" in service.workflows
    
    @pytest.mark.asyncio
    async def test_create_batch_job(self, mock_ecosystem_id):
        with patch('modules.services.batch_processing_service.get_file_cache_service'), \
             patch('modules.services.batch_processing_service.get_content_extraction_service'), \
             patch('modules.services.batch_processing_service.get_vector_embedding_service'), \
             patch('modules.services.batch_processing_service.get_file_transformation_service'), \
             patch('modules.services.batch_processing_service.file_message_bus'):

            service = BatchProcessingService(mock_ecosystem_id)

            # Prevent automatic processing to keep job in queue
            service._process_job_queue = AsyncMock()

            files = [
                {"file_path": "test1.pdf", "mime_type": "application/pdf"},
                {"file_path": "test2.docx", "mime_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
            ]

            job_id = await service.create_batch_job("content_extraction", files, user_id=1)

            assert job_id is not None
            assert len(job_id) > 0
            # Job should be in queue since we mocked _process_job_queue
            assert len(service.job_queue) == 1
    
    @pytest.mark.asyncio
    async def test_get_available_workflows(self, mock_ecosystem_id):
        with patch('modules.services.batch_processing_service.get_file_cache_service'), \
             patch('modules.services.batch_processing_service.get_content_extraction_service'), \
             patch('modules.services.batch_processing_service.get_vector_embedding_service'), \
             patch('modules.services.batch_processing_service.get_file_transformation_service'):
            
            service = BatchProcessingService(mock_ecosystem_id)
            
            workflows = await service.get_available_workflows()
            
            assert len(workflows) > 0
            workflow_names = [w["name"] for w in workflows]
            assert "content_extraction" in workflow_names
            assert "vector_embedding" in workflow_names
            assert "comprehensive" in workflow_names

class TestProcessingWorkflow:
    """Test processing workflow configuration"""
    
    def test_workflow_initialization(self):
        stages = [
            {"name": "stage1", "service": "service1", "description": "First stage"},
            {"name": "stage2", "service": "service2", "description": "Second stage"}
        ]
        
        workflow = ProcessingWorkflow("test_workflow", stages)
        
        assert workflow.name == "test_workflow"
        assert workflow.total_stages == 2
        assert workflow.get_stage(0)["name"] == "stage1"
        assert workflow.get_stage(1)["name"] == "stage2"
    
    def test_workflow_stage_management(self):
        stages = [
            {"name": "stage1", "service": "service1"},
            {"name": "stage2", "service": "service2"}
        ]
        
        workflow = ProcessingWorkflow("test_workflow", stages)
        
        # Test stage retrieval
        assert workflow.get_stage(0) is not None
        assert workflow.get_stage(2) is None
        
        # Test next stage
        assert workflow.get_next_stage(0)["name"] == "stage2"
        assert workflow.get_next_stage(1) is None
        
        # Test final stage detection
        assert workflow.is_final_stage(0) == False
        assert workflow.is_final_stage(1) == True

class TestBatchProcessingJob:
    """Test batch processing job management"""
    
    def test_job_initialization(self):
        workflow = ProcessingWorkflow("test", [{"name": "stage1", "service": "service1"}])
        files = [{"file_path": "test.pdf", "mime_type": "application/pdf"}]
        
        job = BatchProcessingJob("test-job-id", workflow, files, ecosystem_id=1, user_id=1)
        
        assert job.job_id == "test-job-id"
        assert job.workflow == workflow
        assert len(job.files) == 1
        assert job.status == "queued"
        assert job.current_stage == 0
        assert job.overall_progress == 0
    
    def test_job_status_updates(self):
        workflow = ProcessingWorkflow("test", [{"name": "stage1", "service": "service1"}])
        files = [{"file_path": "test.pdf", "mime_type": "application/pdf"}]
        
        job = BatchProcessingJob("test-job-id", workflow, files, ecosystem_id=1, user_id=1)
        
        # Test status updates
        job.update_status("running", progress=25)
        assert job.status == "running"
        assert job.overall_progress == 25
        assert job.start_time is not None
        
        job.update_status("completed", progress=100)
        assert job.status == "completed"
        assert job.overall_progress == 100
        assert job.end_time is not None
    
    def test_job_stage_results(self):
        workflow = ProcessingWorkflow("test", [{"name": "stage1", "service": "service1"}])
        files = [{"file_path": "test.pdf", "mime_type": "application/pdf"}]
        
        job = BatchProcessingJob("test-job-id", workflow, files, ecosystem_id=1, user_id=1)
        
        # Add stage result
        stage_result = {"success": True, "files_processed": 1}
        job.add_stage_result(0, stage_result)
        
        assert 0 in job.stage_results
        assert job.stage_results[0] == stage_result
    
    def test_job_summary(self):
        workflow = ProcessingWorkflow("test", [{"name": "stage1", "service": "service1"}])
        files = [{"file_path": "test.pdf", "mime_type": "application/pdf"}]
        
        job = BatchProcessingJob("test-job-id", workflow, files, ecosystem_id=1, user_id=1)
        job.update_status("running", progress=50)
        
        summary = job.get_job_summary()
        
        assert summary["job_id"] == "test-job-id"
        assert summary["workflow_name"] == "test"
        assert summary["status"] == "running"
        assert summary["overall_progress"] == 50
        assert summary["files_count"] == 1
        assert summary["ecosystem_id"] == 1
        assert summary["user_id"] == 1

if __name__ == "__main__":
    # Run tests
    pytest.main([__file__, "-v", "-s"]) 