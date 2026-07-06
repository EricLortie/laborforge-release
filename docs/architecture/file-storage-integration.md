# File Storage Integration & Workflow Implementation

## Overview

This document details the specific integration points and workflows for replacing basic file storage with the new provider-agnostic system. It covers vector processing, agent operations, user media, and other critical integration areas.

## Core Integration Points

### 1. Vector Database Flow Replacement

#### Current Flow
```
File Upload → Local Storage → Content Extraction → Vector Processing → Vector DB
```

#### New Flow
```
File Upload → Provider Storage → Content Extraction → Vector Processing → Vector DB
```

#### Implementation Details

**File Upload Handler**:
```python
class FileUploadHandler:
    def __init__(self, ecosystem_id: int):
        self.ecosystem = get_ecosystem_config(ecosystem_id)
        self.storage_provider = get_storage_provider(self.ecosystem.storage_config)
        self.vector_processor = get_vector_processor(self.ecosystem.vector_config)
    
    async def upload_and_process(self, file: UploadFile, metadata: Dict) -> FileRecord:
        # 1. Store file in configured provider
        file_id = await self.storage_provider.upload(
            file=file.file,
            filename=file.filename,
            metadata=metadata,
            ecosystem_id=self.ecosystem.id
        )
        
        # 2. Extract content based on file type
        content = await self.extract_content(file_id, file.filename)
        
        # 3. Process for vector storage
        vector_result = await self.vector_processor.process(
            content=content,
            file_id=file_id,
            ecosystem_id=self.ecosystem.id
        )
        
        # 4. Store in vector database
        vector_id = await self.store_in_vector_db(vector_result)
        
        # 5. Create file record
        return FileRecord(
            id=file_id,
            filename=file.filename,
            storage_provider=self.ecosystem.storage_config.provider,
            vector_id=vector_id,
            metadata=metadata,
            ecosystem_id=self.ecosystem.id
        )
```

**Content Extraction Pipeline**:
```python
class ContentExtractor:
    def __init__(self, ecosystem_config: EcosystemConfig):
        self.config = ecosystem_config
        self.extractors = self.load_extractors()
    
    async def extract_content(self, file_id: str, filename: str) -> ExtractedContent:
        file_type = self.detect_file_type(filename)
        
        if not self.config.file_types.get(file_type, False):
            raise UnsupportedFileType(f"File type {file_type} not enabled for ecosystem")
        
        extractor = self.extractors.get(file_type)
        if not extractor:
            raise UnsupportedFileType(f"No extractor for file type {file_type}")
        
        # Download file from storage provider
        file_content = await self.storage_provider.download(file_id)
        
        # Extract content using appropriate extractor
        extracted = await extractor.extract(file_content, filename)
        
        return ExtractedContent(
            text=extracted.text,
            metadata=extracted.metadata,
            file_type=file_type,
            extraction_method=extractor.name
        )
```

### 2. Agent Operations Integration

#### File Generation & Storage
Agents will generate various types of content that need storage:

**Newsletter Generation**:
```python
class NewsletterGenerator:
    def __init__(self, agent_id: int, ecosystem_id: int):
        self.agent = get_agent(agent_id)
        self.ecosystem = get_ecosystem_config(ecosystem_id)
        self.storage = get_storage_provider(self.ecosystem.storage_config)
    
    async def generate_andStore(self, topic: str, content: str) -> NewsletterRecord:
        # 1. Generate newsletter content
        newsletter_content = await self.agent.generate_newsletter(topic, content)
        
        # 2. Create file in configured storage
        filename = f"newsletter_{topic}_{datetime.now().strftime('%Y%m%d')}.md"
        file_id = await self.storage.upload(
            content=newsletter_content.encode('utf-8'),
            filename=filename,
            metadata={
                'type': 'newsletter',
                'agent_id': self.agent.id,
                'topic': topic,
                'generated_at': datetime.now().isoformat()
            },
            ecosystem_id=self.ecosystem.id
        )
        
        # 3. Store record in database
        return await self.create_newsletter_record(
            file_id=file_id,
            topic=topic,
            agent_id=self.agent.id,
            ecosystem_id=self.ecosystem.id
        )
```

**Blog Post Generation**:
```python
class BlogPostGenerator:
    def __init__(self, agent_id: int, ecosystem_id: int):
        self.agent = get_agent(agent_id)
        self.ecosystem = get_ecosystem_config(ecosystem_id)
        self.storage = get_storage_provider(self.ecosystem.storage_config)
    
    async def generateAndStore(self, title: str, outline: str) -> BlogPostRecord:
        # 1. Generate blog post content
        blog_content = await self.agent.generate_blog_post(title, outline)
        
        # 2. Create multiple file formats
        files = {}
        
        # Markdown version
        md_filename = f"blog_{slugify(title)}.md"
        files['markdown'] = await self.storage.upload(
            content=blog_content.markdown.encode('utf-8'),
            filename=md_filename,
            metadata={'type': 'blog_post', 'format': 'markdown'},
            ecosystem_id=self.ecosystem.id
        )
        
        # HTML version
        html_filename = f"blog_{slugify(title)}.html"
        files['html'] = await self.storage.upload(
            content=blog_content.html.encode('utf-8'),
            filename=html_filename,
            metadata={'type': 'blog_post', 'format': 'html'},
            ecosystem_id=self.ecosystem.id
        )
        
        # 3. Store record in database
        return await self.create_blog_post_record(
            title=title,
            files=files,
            agent_id=self.agent.id,
            ecosystem_id=self.ecosystem.id
        )
```

#### Agent Media Assets
Agents may need to store and reference media files:

```python
class AgentMediaManager:
    def __init__(self, agent_id: int, ecosystem_id: int):
        self.agent = get_agent(agent_id)
        self.ecosystem = get_ecosystem_config(ecosystem_id)
        self.storage = get_storage_provider(self.ecosystem.storage_config)
    
    async def storeAgentImage(self, image_data: bytes, description: str) -> MediaAsset:
        filename = f"agent_{self.agent.id}_{uuid.uuid4()}.png"
        
        file_id = await self.storage.upload(
            content=image_data,
            filename=filename,
            metadata={
                'type': 'agent_media',
                'agent_id': self.agent.id,
                'description': description,
                'media_type': 'image'
            },
            ecosystem_id=self.ecosystem.id
        )
        
        return MediaAsset(
            id=file_id,
            filename=filename,
            description=description,
            agent_id=self.agent.id,
            ecosystem_id=self.ecosystem.id
        )
```

### 3. User & Ecosystem Media Integration

#### Profile Assets
```python
class ProfileMediaManager:
    def __init__(self, user_id: int, ecosystem_id: int):
        self.user = get_user(user_id)
        self.ecosystem = get_ecosystem_config(ecosystem_id)
        self.storage = get_storage_provider(self.ecosystem.storage_config)
    
    async def updateAvatar(self, image_data: bytes) -> str:
        # Delete old avatar if exists
        if self.user.avatar_url:
            await self.storage.delete(self.user.avatar_url)
        
        # Upload new avatar
        filename = f"avatar_{self.user.id}_{uuid.uuid4()}.png"
        file_id = await self.storage.upload(
            content=image_data,
            filename=filename,
            metadata={
                'type': 'user_avatar',
                'user_id': self.user.id,
                'ecosystem_id': self.ecosystem.id
            },
            ecosystem_id=self.ecosystem.id
        )
        
        # Update user record
        await self.update_user_avatar(self.user.id, file_id)
        
        return file_id
```

#### Ecosystem Branding
```python
class EcosystemBrandingManager:
    def __init__(self, ecosystem_id: int):
        self.ecosystem = get_ecosystem_config(ecosystem_id)
        self.storage = get_storage_provider(self.ecosystem.storage_config)
    
    async def updateLogo(self, logo_data: bytes, logo_type: str) -> str:
        filename = f"logo_{self.ecosystem.id}_{logo_type}_{uuid.uuid4()}.png"
        
        file_id = await self.storage.upload(
            content=logo_data,
            filename=filename,
            metadata={
                'type': 'ecosystem_logo',
                'ecosystem_id': self.ecosystem.id,
                'logo_type': logo_type
            },
            ecosystem_id=self.ecosystem.id
        )
        
        # Update ecosystem record
        await self.update_ecosystem_logo(self.ecosystem.id, file_id, logo_type)
        
        return file_id
```

### 4. Chat & Communication Integration

#### File Attachments
```python
class ChatFileManager:
    def __init__(self, conversation_id: int, ecosystem_id: int):
        self.conversation = get_conversation(conversation_id)
        self.ecosystem = get_ecosystem_config(ecosystem_id)
        self.storage = get_storage_provider(self.ecosystem.storage_config)
    
    async def attachFile(self, file: UploadFile, user_id: int) -> ChatAttachment:
        filename = f"chat_{self.conversation.id}_{uuid.uuid4()}_{file.filename}"
        
        file_id = await self.storage.upload(
            content=file.file.read(),
            filename=filename,
            metadata={
                'type': 'chat_attachment',
                'conversation_id': self.conversation.id,
                'user_id': user_id,
                'original_filename': file.filename
            },
            ecosystem_id=self.ecosystem.id
        )
        
        # Create chat attachment record
        return await self.create_chat_attachment(
            file_id=file_id,
            conversation_id=self.conversation.id,
            user_id=user_id,
            original_filename=file.filename
        )
```

#### Generated Media in Chat
```python
class ChatMediaGenerator:
    def __init__(self, conversation_id: int, ecosystem_id: int):
        self.conversation = get_conversation(conversation_id)
        self.ecosystem = get_ecosystem_config(ecosystem_id)
        self.storage = get_storage_provider(self.ecosystem.storage_config)
    
    async def generateAndStoreImage(self, prompt: str, agent_id: int) -> GeneratedMedia:
        # Generate image using agent
        image_data = await self.generate_image(prompt, agent_id)
        
        filename = f"generated_image_{self.conversation.id}_{uuid.uuid4()}.png"
        
        file_id = await self.storage.upload(
            content=image_data,
            filename=filename,
            metadata={
                'type': 'generated_media',
                'conversation_id': self.conversation.id,
                'agent_id': agent_id,
                'prompt': prompt,
                'media_type': 'image'
            },
            ecosystem_id=self.ecosystem.id
        )
        
        return GeneratedMedia(
            id=file_id,
            filename=filename,
            prompt=prompt,
            conversation_id=self.conversation.id,
            agent_id=agent_id
        )
```

### 5. Content Import/Export Workflows

#### Bulk Import
```python
class ContentImporter:
    def __init__(self, ecosystem_id: int):
        self.ecosystem = get_ecosystem_config(ecosystem_id)
        self.storage = get_storage_provider(self.ecosystem.storage_config)
    
    async def importFromZip(self, zip_file: UploadFile) -> ImportResult:
        # Extract ZIP contents
        with zipfile.ZipFile(zip_file.file, 'r') as zip_ref:
            files = zip_ref.namelist()
        
        imported_files = []
        for filename in files:
            if self.should_import_file(filename):
                content = zip_ref.read(filename)
                
                file_id = await self.storage.upload(
                    content=content,
                    filename=f"import_{uuid.uuid4()}_{filename}",
                    metadata={
                        'type': 'imported_content',
                        'original_filename': filename,
                        'import_source': 'zip_upload'
                    },
                    ecosystem_id=self.ecosystem.id
                )
                
                imported_files.append({
                    'original_filename': filename,
                    'file_id': file_id
                })
        
        return ImportResult(
            total_files=len(files),
            imported_files=len(imported_files),
            file_details=imported_files
        )
```

#### Export Workflow
```python
class ContentExporter:
    def __init__(self, ecosystem_id: int):
        self.ecosystem = get_ecosystem_config(ecosystem_id)
        self.storage = get_storage_provider(self.ecosystem.storage_config)
    
    async def exportToZip(self, file_ids: List[str], export_format: str) -> bytes:
        # Create ZIP file in memory
        zip_buffer = io.BytesIO()
        
        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            for file_id in file_ids:
                # Download file from storage
                content = await self.storage.download(file_id)
                
                # Get file metadata
                metadata = await self.storage.get_metadata(file_id)
                
                # Add to ZIP with appropriate filename
                zip_filename = f"{export_format}/{metadata.get('original_filename', file_id)}"
                zip_file.writestr(zip_filename, content)
        
        return zip_buffer.getvalue()
```

## Workflow Orchestration

### File Processing Orchestrator
```python
class FileProcessingOrchestrator:
    def __init__(self, ecosystem_id: int):
        self.ecosystem = get_ecosystem_config(ecosystem_id)
        self.storage = get_storage_provider(self.ecosystem.storage_config)
        self.vector_processor = get_vector_processor(self.ecosystem.vector_config)
    
    async def processFile(self, file_id: str, processing_type: str) -> ProcessingResult:
        # 1. Get file from storage
        file_content = await self.storage.download(file_id)
        metadata = await self.storage.get_metadata(file_id)
        
        # 2. Determine processing workflow
        if processing_type == 'vector':
            return await self.processForVector(file_content, metadata, file_id)
        elif processing_type == 'media':
            return await self.processForMedia(file_content, metadata, file_id)
        elif processing_type == 'code':
            return await self.processForCode(file_content, metadata, file_id)
        else:
            raise UnsupportedProcessingType(f"Processing type {processing_type} not supported")
    
    async def processForVector(self, content: bytes, metadata: Dict, file_id: str) -> ProcessingResult:
        # Extract text content
        extracted = await self.extract_text_content(content, metadata)
        
        # Process for vector storage
        vector_result = await self.vector_processor.process(
            content=extracted.text,
            metadata=metadata,
            file_id=file_id
        )
        
        return ProcessingResult(
            success=True,
            vector_id=vector_result.vector_id,
            processing_type='vector',
            metadata=vector_result.metadata
        )
```

### Batch Processing Manager
```python
class BatchProcessingManager:
    def __init__(self, ecosystem_id: int):
        self.ecosystem = get_ecosystem_config(ecosystem_id)
        self.storage = get_storage_provider(self.ecosystem.storage_config)
        self.orchestrator = FileProcessingOrchestrator(ecosystem_id)
    
    async def processBatch(self, file_ids: List[str], processing_type: str) -> BatchResult:
        results = []
        errors = []
        
        # Process files in parallel with concurrency limit
        semaphore = asyncio.Semaphore(10)  # Limit concurrent processing
        
        async def process_single_file(file_id: str):
            async with semaphore:
                try:
                    result = await self.orchestrator.processFile(file_id, processing_type)
                    results.append(result)
                except Exception as e:
                    errors.append({
                        'file_id': file_id,
                        'error': str(e),
                        'timestamp': datetime.now().isoformat()
                    })
        
        # Process all files
        tasks = [process_single_file(file_id) for file_id in file_ids]
        await asyncio.gather(*tasks, return_exceptions=True)
        
        return BatchResult(
            total_files=len(file_ids),
            successful=len(results),
            failed=len(errors),
            results=results,
            errors=errors
        )
```

## Error Handling & Recovery

### Storage Provider Failover
```python
class StorageProviderManager:
    def __init__(self, ecosystem_id: int):
        self.ecosystem = get_ecosystem_config(ecosystem_id)
        self.primary_provider = get_storage_provider(self.ecosystem.storage_config.primary)
        self.fallback_provider = get_storage_provider(self.ecosystem.storage_config.fallback)
    
    async def uploadWithFallback(self, content: bytes, filename: str, metadata: Dict) -> str:
        try:
            return await self.primary_provider.upload(content, filename, metadata)
        except StorageProviderError as e:
            logger.warning(f"Primary storage provider failed: {e}, using fallback")
            return await self.fallback_provider.upload(content, filename, metadata)
    
    async def downloadWithFallback(self, file_id: str) -> bytes:
        try:
            return await self.primary_provider.download(file_id)
        except StorageProviderError as e:
            logger.warning(f"Primary storage provider failed: {e}, using fallback")
            return await self.fallback_provider.download(file_id)
```

### Circuit Breaker Pattern
```python
class StorageCircuitBreaker:
    def __init__(self, failure_threshold: int = 5, recovery_timeout: int = 60):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.failure_count = 0
        self.last_failure_time = None
        self.state = 'CLOSED'  # CLOSED, OPEN, HALF_OPEN
    
    async def execute(self, operation: Callable, *args, **kwargs):
        if self.state == 'OPEN':
            if time.time() - self.last_failure_time > self.recovery_timeout:
                self.state = 'HALF_OPEN'
            else:
                raise CircuitBreakerOpen("Circuit breaker is open")
        
        try:
            result = await operation(*args, **kwargs)
            if self.state == 'HALF_OPEN':
                self.state = 'CLOSED'
                self.failure_count = 0
            return result
        except Exception as e:
            self.failure_count += 1
            self.last_failure_time = time.time()
            
            if self.failure_count >= self.failure_threshold:
                self.state = 'OPEN'
            
            raise e
```

## Performance Optimization

### Caching Strategy
```python
class FileCacheManager:
    def __init__(self, cache_size: int = 1000):
        self.cache = LRUCache(cache_size)
        self.storage = None  # Will be set per ecosystem
    
    async def getFile(self, file_id: str) -> bytes:
        # Check cache first
        if file_id in self.cache:
            return self.cache[file_id]
        
        # Download from storage
        content = await self.storage.download(file_id)
        
        # Cache the content
        self.cache[file_id] = content
        
        return content
    
    async def prefetchFiles(self, file_ids: List[str]):
        """Prefetch files in background for better performance"""
        for file_id in file_ids:
            if file_id not in self.cache:
                asyncio.create_task(self.prefetch_single_file(file_id))
    
    async def prefetch_single_file(self, file_id: str):
        try:
            content = await self.storage.download(file_id)
            self.cache[file_id] = content
        except Exception as e:
            logger.warning(f"Failed to prefetch file {file_id}: {e}")
```

### Batch Operations
```python
class BatchStorageOperations:
    def __init__(self, storage_provider):
        self.storage = storage_provider
    
    async def uploadMultiple(self, files: List[Tuple[bytes, str, Dict]]) -> List[str]:
        """Upload multiple files in a single batch operation"""
        if hasattr(self.storage, 'upload_batch'):
            return await self.storage.upload_batch(files)
        else:
            # Fallback to individual uploads
            results = []
            for content, filename, metadata in files:
                file_id = await self.storage.upload(content, filename, metadata)
                results.append(file_id)
            return results
    
    async def downloadMultiple(self, file_ids: List[str]) -> List[bytes]:
        """Download multiple files in parallel"""
        tasks = [self.storage.download(file_id) for file_id in file_ids]
        return await asyncio.gather(*tasks)
```

## Monitoring & Observability

### Storage Metrics Collector
```python
class StorageMetricsCollector:
    def __init__(self):
        self.metrics = {}
    
    async def recordOperation(self, operation: str, provider: str, duration: float, success: bool):
        key = f"{provider}_{operation}"
        
        if key not in self.metrics:
            self.metrics[key] = {
                'count': 0,
                'success_count': 0,
                'total_duration': 0,
                'min_duration': float('inf'),
                'max_duration': 0
            }
        
        self.metrics[key]['count'] += 1
        self.metrics[key]['total_duration'] += duration
        
        if success:
            self.metrics[key]['success_count'] += 1
        
        self.metrics[key]['min_duration'] = min(self.metrics[key]['min_duration'], duration)
        self.metrics[key]['max_duration'] = max(self.metrics[key]['max_duration'], duration)
    
    def getMetrics(self) -> Dict:
        result = {}
        for key, data in self.metrics.items():
            result[key] = {
                'success_rate': data['success_count'] / data['count'] if data['count'] > 0 else 0,
                'avg_duration': data['total_duration'] / data['count'] if data['count'] > 0 else 0,
                'min_duration': data['min_duration'],
                'max_duration': data['max_duration'],
                'total_operations': data['count']
            }
        return result
```

This comprehensive integration plan provides the foundation for replacing basic file storage with a flexible, provider-agnostic system that integrates seamlessly with all existing workflows while adding new capabilities for agent-generated content and ecosystem-specific requirements. 