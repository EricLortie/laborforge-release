# Document Seeding from Imports - Development Roadmap

## Overview

This roadmap outlines the implementation of automatic document seeding from the `/imports/ecosystems/{ecosystem}` directories during the launcher.py seeding process. Documents will be automatically uploaded, vectorized, and made available for RAG operations in the ecosystem.

## Current State Analysis

### ✅ What's Already Implemented

**Note**: As of the latest update, agent slugs have been simplified to remove ecosystem prefixes (e.g., `admin-admin-agent` → `admin-agent`). This makes the system cleaner and more intuitive while maintaining uniqueness through composite database constraints.

**Update**: Document seeding has been implemented in the **YAMLSeeder system** (`modules/yaml_seeder.py`) which is the current, active seeding system. The old `seed_complete_database.py` is legacy code that's no longer used.

1. **DocumentBatchImporter Infrastructure**
   - Located in `modules/batch_importers/document_importer.py`
   - Supports ecosystem-level document processing
   - Default source directory: `/app/data/imports/ecosystem_{ecosystem_id}`
   - Supports multiple formats: PDF, DOCX, TXT, MD, HTML, JSON, CSV, XML
   - Has recursive scanning capabilities
   - Integrates with `DocumentProcessor` for basic processing

2. **RAG Processing Pipeline**
   - Complete RAG task system for background processing
   - Smart chunking and vectorization
   - Vector database integration
   - Status tracking and progress updates
   - `ContentVectorService` for orchestrating vectorization

3. **Seeding Process Structure**
   - Main seeding entry point: `modules/seed_complete_database.py`
   - Uses `modules/import_data.py` for CSV/YAML data import
   - Processes ecosystems in order (admin first, then others)
   - Has infrastructure for adding new seeding steps

### ❌ What's Missing

1. **No Automatic Document Seeding in Main Process**
   - The `seed_complete_database()` function doesn't include document import
   - `DocumentBatchImporter` exists but isn't called during seeding
   - No integration between seeding process and document import

2. **No Agent-Level Document Support**
   - `DocumentBatchImporter` only supports ecosystem-level imports
   - No logic to detect agent subfolders and route documents to specific agents
   - No agent slug matching functionality

3. **Missing Bridge Between File Processing and RAG System**
   - `DocumentBatchImporter` processes files but doesn't create `Content` records
   - No integration with `RAGTaskService` for background processing
   - Documents are processed but not vectorized

## Development Phases

### Phase 1: Basic Document Seeding Infrastructure (Week 1)

#### 1.1 Create Seeding-Specific Document Processor
- **File**: `modules/seed_complete_database.py`
- **Function**: `seed_documents_from_imports()`
- **Purpose**: Main entry point for document seeding during database initialization

```python
def seed_documents_from_imports():
    """Seed documents from imports/ecosystems directories using existing infrastructure."""
    # Implementation details in roadmap
```

#### 1.2 Bridge File Processing to RAG System
- **File**: `modules/seed_complete_database.py`
- **Function**: `process_document_for_rag()`
- **Purpose**: Create Content records and RAG tasks for document processing

```python
async def process_document_for_rag(ecosystem_id: int, source: str, importer: DocumentBatchImporter):
    """Process a single document through the RAG pipeline."""
    # Implementation details in roadmap
```

#### 1.3 Integration with Main Seeding Process
- **File**: `modules/seed_complete_database.py`
- **Function**: `seed_complete_database()`
- **Change**: Add Step 8 for document seeding

#### 1.4 Testing Infrastructure
- Create test documents in `/imports/ecosystems/admin/documents/`
- Test ecosystem-level document seeding
- Verify RAG task creation and processing

**Deliverables:**
- [ ] Basic document seeding function
- [ ] Integration with main seeding process
- [ ] Test ecosystem-level document processing
- [ ] Documentation for basic usage

### Phase 2: Agent-Level Document Support (Week 2)

#### 2.1 Agent Slug Detection and Matching
- **File**: `modules/seed_complete_database.py`
- **Function**: `process_agent_documents()`
- **Purpose**: Detect agent subfolders and route documents to specific agents

```python
def process_agent_documents(ecosystem_id: int, ecosystem_dir: Path):
    """Process documents in agent subfolders."""
    # Implementation details in roadmap
```

#### 2.2 Agent ID Resolution
- **File**: `modules/seed_complete_database.py`
- **Function**: `get_agent_id_by_slug()`
- **Purpose**: Map agent slugs to agent IDs using existing ecosystem data

#### 2.3 Enhanced Document Processing
- Modify `process_document_for_rag()` to accept agent_id parameter
- Update RAG task creation to include agent context
- Ensure agent-specific collections are created

#### 2.4 Testing Agent-Level Processing
- Create test documents in `/imports/ecosystems/laborforge/documents/research-agent/`
- Test agent-specific document routing
- Verify agent context in RAG tasks

**Deliverables:**
- [ ] Agent slug detection and matching
- [ ] Agent-specific document routing
- [ ] Test agent-level document processing
- [ ] Updated documentation

### Phase 3: Enhanced Features and Error Handling (Week 3)

#### 3.1 Robust Error Handling
- Add comprehensive error handling for file processing failures
- Implement retry logic for failed document processing
- Add detailed logging for troubleshooting

#### 3.2 Progress Tracking and Reporting
- Add progress tracking for document seeding
- Implement summary reporting of seeding results
- Add statistics for processed documents, chunks, and errors

#### 3.3 Configuration Options
- Add configuration options for document seeding
- Support for custom chunking strategies
- Configurable file size limits and format restrictions

#### 3.4 Performance Optimization
- Implement parallel processing for multiple documents
- Add caching for repeated document processing
- Optimize memory usage for large document batches

**Deliverables:**
- [ ] Comprehensive error handling
- [ ] Progress tracking and reporting
- [ ] Configuration options
- [ ] Performance optimizations

### Phase 4: Advanced Features and Integration (Week 4)

#### 4.1 Nested Folder Structure Support
- Support for nested folder structures within agent directories
- Automatic metadata extraction from folder names
- Hierarchical document organization

#### 4.2 Document Metadata Enhancement
- Extract metadata from folder structure
- Add support for document tags and categories
- Implement automatic document classification

#### 4.3 Integration with Existing Systems
- Ensure compatibility with existing document upload workflows
- Add support for document updates and re-processing
- Integrate with document deletion and cleanup processes

#### 4.4 Monitoring and Analytics
- Add monitoring for document seeding performance
- Implement analytics for document processing success rates
- Add alerts for seeding failures

**Deliverables:**
- [ ] Nested folder structure support
- [ ] Enhanced document metadata
- [ ] Full system integration
- [ ] Monitoring and analytics

## Expected Folder Structure

```
imports/ecosystems/
├── admin/
│   ├── ecosystem.yaml
│   ├── users.yaml
│   ├── agents.yaml
│   └── documents/           # Ecosystem-level documents
│       ├── admin_guide.pdf
│       └── system_docs.md
├── laborforge/
│   ├── ecosystem.yaml
│   ├── users.yaml
│   ├── agents.yaml
│   └── documents/           # Ecosystem-level documents
│       ├── company_handbook.pdf
│       └── policies.md
│       └── research-agent/  # Agent-specific documents
│           ├── research_paper_1.pdf
│           └── methodology.md
│       └── support-agent/   # Agent-specific documents
│           ├── faq.pdf
│           └── troubleshooting.md
```

## Technical Implementation Details

### Key Functions to Implement

1. **`seed_documents_from_imports()`**
   - Main entry point for document seeding
   - Scans `/imports/ecosystems/` directories
   - Processes each ecosystem's documents

2. **`process_document_for_rag()`**
   - Bridges file processing to RAG system
   - Creates Content records in database
   - Creates RAG tasks for background processing

3. **`process_agent_documents()`**
   - Handles agent-specific document routing
   - Maps agent slugs to agent IDs
   - Processes documents in agent subfolders

4. **`get_agent_id_by_slug()`**
   - Utility function for agent ID resolution
   - Uses existing ecosystem data for mapping

### Integration Points

1. **Existing DocumentBatchImporter**
   - Use `scan_directory()` for file discovery
   - Use `get_source_info()` for file metadata
   - Leverage existing validation and processing

2. **Existing RAG System**
   - Use `RAGTaskService` for task creation
   - Use `ContentVectorService` for vectorization
   - Integrate with existing background processing

3. **Existing Seeding Process**
   - Add as Step 8 in `seed_complete_database()`
   - Follow existing error handling patterns
   - Use existing logging infrastructure

## Testing Strategy

### Unit Tests
- Test individual functions with mock data
- Test error handling scenarios
- Test agent slug resolution

### Integration Tests
- Test full document seeding pipeline
- Test ecosystem and agent-level processing
- Test RAG task creation and processing

### End-to-End Tests
- Test complete seeding process with real documents
- Test document availability in vector database
- Test search functionality with seeded documents

## Success Criteria

### Phase 1 Success Criteria
- [ ] Documents in `/imports/ecosystems/{ecosystem}/documents/` are automatically processed during seeding
- [ ] Documents appear in the ecosystem's content list
- [ ] RAG tasks are created and processed successfully
- [ ] Documents are available for vector search

### Phase 2 Success Criteria
- [x] Documents in `/imports/ecosystems/{ecosystem}/documents/{agent-slug}/` are routed to specific agents
- [ ] Agent-specific collections are created
- [ ] Documents are associated with correct agents
- [ ] Agent context is preserved in RAG tasks

### Phase 3 Success Criteria
- [ ] Robust error handling prevents seeding failures
- [ ] Progress tracking provides clear feedback
- [ ] Configuration options allow customization
- [ ] Performance is optimized for large document sets

### Phase 4 Success Criteria
- [ ] Nested folder structures are supported
- [ ] Enhanced metadata is extracted and stored
- [ ] Full integration with existing systems
- [ ] Monitoring and analytics are implemented

## Risk Mitigation

### Technical Risks
- **File Processing Failures**: Implement comprehensive error handling and retry logic
- **Memory Issues**: Optimize for large document processing with streaming
- **Performance**: Implement parallel processing and caching

### Integration Risks
- **Existing System Conflicts**: Thorough testing with existing workflows
- **Database Issues**: Proper transaction handling and rollback capabilities
- **RAG System Overload**: Implement rate limiting and queuing

### Operational Risks
- **Seeding Timeouts**: Implement progress tracking and resumable processing
- **Storage Issues**: Monitor disk space and implement cleanup
- **User Experience**: Provide clear feedback and error messages

## Future Enhancements

### Potential Future Features
1. **Document Versioning**: Support for document updates and version control
2. **Automatic Re-processing**: Detect changes and re-process documents
3. **Document Relationships**: Support for document dependencies and references
4. **Advanced Metadata**: Extract and store rich document metadata
5. **Document Templates**: Support for document templates and schemas

### Scalability Considerations
1. **Distributed Processing**: Support for multiple processing nodes
2. **Cloud Storage**: Integration with cloud storage providers
3. **Batch Processing**: Support for large-scale document imports
4. **Real-time Processing**: Support for real-time document updates

## Conclusion

This roadmap provides a comprehensive plan for implementing automatic document seeding from the imports directory. The phased approach ensures that basic functionality is delivered quickly while allowing for iterative improvement and feature enhancement. The implementation leverages existing infrastructure to minimize development time and ensure compatibility with the current system.

The key to success is proper integration with existing systems while maintaining the flexibility to support both ecosystem-level and agent-specific document organization. This will provide users with a seamless way to seed their ecosystems with relevant documents that are immediately available for RAG operations.
