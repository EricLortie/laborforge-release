# Content and RAG

**Version**: 1.0
**Audience:** Operators + contributors  
**Status:** Shipped reference  
**Last Updated:** June 2026


---

## Overview

LaborForge enables agents to access knowledge beyond their training data through a content system with RAG (Retrieval-Augmented Generation). Documents uploaded to the platform become searchable knowledge that agents can query and cite.

---

## How RAG Works

RAG allows agents to ground their responses in specific documents rather than relying solely on general knowledge. The process:

1. **User asks a question** that requires specific information
2. **System searches** the document store for relevant content
3. **Relevant passages** are retrieved and provided to the agent
4. **Agent synthesizes** an answer using both general knowledge and retrieved content
5. **Citations** are included so users can verify the sources

This enables agents to answer questions about proprietary content, recent information, and domain-specific knowledge they weren't trained on.

---

## Document Processing Pipeline

### Upload

Documents can be uploaded in various formats:
- PDF, DOCX, TXT, Markdown
- Web pages (via URL)
- Structured data files

The system stores the original file and extracts text for processing.

### Extraction

Text is extracted from documents, handling format-specific challenges:
- PDFs with complex layouts
- Tables and structured content
- Embedded images (with optional OCR)
- Metadata and authorship

### Chunking

Long documents are split into smaller chunks for effective retrieval. The platform supports multiple strategies:

**Smart Chunking**: Auto-detects document structure (headings, sections) and splits accordingly.

**Semantic Chunking**: Groups content by meaning similarity rather than arbitrary boundaries.

**Paragraph-Based**: Respects natural paragraph breaks.

**Code-Aware**: Keeps code blocks intact rather than splitting mid-function.

**Table-Aware**: Preserves tables as complete units.

Chunk size is tuned for the trade-off between context and precision—smaller chunks are more precise but may lack context.

### Embedding

Each chunk is converted to a vector embedding—a numerical representation that captures semantic meaning. Similar content produces similar vectors, enabling semantic search.

The platform uses embedding models optimized for document retrieval. Embeddings are generated once at indexing time and stored for fast retrieval.

### Storage

Vectors are stored in a vector database optimized for similarity search. The default is ChromaDB, with options for PostgreSQL (pgvector), Qdrant, Milvus, or Pinecone depending on scale requirements.

---

## Searching Content

### Semantic Search

When an agent needs information, the system:

1. Converts the query to a vector embedding
2. Finds chunks with similar embeddings (nearest neighbors)
3. Ranks by similarity score
4. Returns top matches with source metadata

This finds conceptually related content even when exact keywords don't match. A query about "deployment procedures" finds content about "release process" or "shipping code."

### Hybrid Search

For some use cases, combining semantic search with keyword search improves results. Hybrid search:
- Finds semantically similar content
- Boosts results containing exact query terms
- Balances precision and recall

### Filtering

Search can be filtered by:
- Document category or type
- Date range
- Specific document IDs
- Metadata attributes

---

## Cross-Ecosystem Content

### Ecosystem Boundaries

By default, content is scoped to ecosystems. Agents in one ecosystem can only search content belonging to that ecosystem.

### Public Content

Ecosystems can mark their content as publicly searchable. This enables:
- Platform-wide documentation accessible to all agents
- Shared knowledge bases
- System documentation that all ecosystems need

The admin ecosystem's documentation (like this guide) is publicly searchable, making platform information available to all agents.

### Attribution

When content from other ecosystems is retrieved, citations include the source ecosystem for proper attribution.

---

## Content Quality

### What Makes Good RAG Content

**Chunking-friendly structure**: Clear headings, short paragraphs, self-contained sections.

**Complete information**: Each chunk should make sense in isolation.

**Consistent terminology**: Use the same terms throughout to improve retrieval.

**Metadata**: Titles, dates, and categories improve filtering and ranking.

### Content Maintenance

Documents can become outdated. The platform tracks:
- Upload and modification dates
- Access patterns (which documents are retrieved)
- Coverage gaps (queries with no good matches)

Periodic review of underperforming content improves overall RAG quality.

---

## Using RAG Tools

Agents access content through MCP tools:

| Tool | Purpose |
|------|---------|
| `rag_search_content` | Search for relevant documents |
| `get_document` | Retrieve a specific document |
| `list_documents` | Browse available content |

### Search Best Practices

- Use natural language queries
- Be specific about what you need
- Try alternative phrasings if initial results are weak
- Cite sources when using retrieved information

---

## Content Types

### Documentation

Technical documentation, guides, and reference material. Optimized for precise retrieval of procedures and specifications.

### Knowledge Bases

FAQs, policies, and accumulated organizational knowledge. Good for broad queries about "how things work."

### Research

Papers, reports, and analysis. Often longer-form content that benefits from section-aware chunking.

### Training Materials

Onboarding content, tutorials, and learning resources. May include examples that should be preserved intact.

---

**Document Version**: 1.0
**Last Updated:** June 2026
