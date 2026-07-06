# Document Schema

Documents are content files that can be vectorized for RAG (Retrieval-Augmented Generation) and made searchable by agents.

## File Location

```
ecosystems/{ecosystem-slug}/documents/
├── index.json              # Document manifest (required)
├── {category}/             # Documents organized by category
│   ├── {filename}.md
│   └── ...
└── ...
```

## Index Schema (index.json)

```json
{
  "default_category": "documentation",
  "default_rag_enabled": true,
  "collection_name": "admin",
  "collection_description": "Admin ecosystem documentation",
  "embedding_model": "openai:text-embedding-3-small",
  "chunk_size": 1000,
  "chunk_overlap": 200,
  "documents": [
    {
      "filename": "CORE_SYSTEMS_GUIDE.md",
      "title": "Core Systems Guide",
      "subtitle": "Conceptual Overview of Platform Architecture",
      "category": "architecture",
      "tags": ["platform", "architecture", "concepts"],
      "word_count": 557,
      "rag_enabled": true,
      "featured": false
    }
  ]
}
```

### Index Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `default_category` | string | No | Default category (default: "documentation") |
| `default_rag_enabled` | boolean | No | RAG enabled by default (default: true) |
| `collection_name` | string | No | Vector collection name |
| `collection_description` | string | No | Collection description |
| `embedding_model` | string | No | Embedding model to use |
| `chunk_size` | integer | No | Chunk size for splitting |
| `chunk_overlap` | integer | No | Overlap between chunks |
| `documents` | array | Yes | List of document entries |

### Document Entry Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `filename` | string | Yes | Filename relative to category |
| `title` | string | Yes | Document title |
| `subtitle` | string | No | Document subtitle |
| `category` | string | No | Category (overrides default) |
| `tags` | array | No | Tags for search |
| `agent_slug` | string | No | Associated agent |
| `author` | string | No | Document author |
| `post_date` | string | No | Publication date (YYYY-MM-DD) |
| `summary` | string | No | Brief summary |
| `word_count` | integer | No | Approximate word count |
| `rag_enabled` | boolean | No | Override RAG setting |
| `featured` | boolean | No | Featured document |
| `sort_order` | integer | No | Manual sort order |

## Vector Collection Configuration

Documents are vectorized into collections for semantic search:

```json
{
  "collection_name": "my-ecosystem",
  "collection_description": "Documentation for my ecosystem",
  "embedding_model": "openai:text-embedding-3-small",
  "chunk_size": 1000,
  "chunk_overlap": 200
}
```

### Collection Fields

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `collection_name` | string | ecosystem slug | Vector collection name |
| `collection_description` | string | null | Description for display |
| `embedding_model` | string | system default | Model for embeddings |
| `chunk_size` | integer | 1000 | Characters per chunk |
| `chunk_overlap` | integer | 200 | Overlap between chunks |

## Document Categories

Standard categories (extensible):

| Category | Description |
|----------|-------------|
| `documentation` | General documentation |
| `architecture` | System architecture docs |
| `configuration` | Configuration guides |
| `guides` | How-to guides |
| `tutorials` | Step-by-step tutorials |
| `reference` | API/reference docs |
| `blog` | Blog posts |
| `whitepapers` | Technical whitepapers |
| `research_papers` | Research documents |

## Document Format

Documents should be Markdown files with clear structure:

```markdown
# Document Title

Brief introduction paragraph.

## Section 1

Content for section 1.

### Subsection 1.1

More detailed content.

## Section 2

Content for section 2.

## Related Documents

- Link to related doc 1
- Link to related doc 2
```

### Best Practices

1. **Use clear headings**: H1 for title, H2 for main sections
2. **Keep paragraphs focused**: One concept per paragraph
3. **Use lists**: For enumerations and steps
4. **Add code blocks**: For examples with syntax highlighting
5. **Include metadata**: Word count, tags, categories

## Supported File Types

| Extension | Type | RAG Support |
|-----------|------|-------------|
| `.md` | Markdown | Full |
| `.txt` | Plain text | Full |
| `.html` | HTML | Full |
| `.json` | JSON | Partial |
| `.pdf` | PDF | Via extraction |

## Examples

### Minimal Document Entry

```json
{
  "filename": "README.md",
  "title": "README"
}
```

### Full Document Entry

```json
{
  "filename": "AGENT_LIFECYCLE.md",
  "title": "Agent Lifecycle",
  "subtitle": "How agents are created, operate, and archived",
  "category": "documentation",
  "tags": ["agents", "lifecycle", "platform"],
  "author": "LaborForge",
  "post_date": "2026-01-15",
  "summary": "Explains the lifecycle of agents from creation to archival",
  "word_count": 599,
  "rag_enabled": true,
  "featured": true,
  "sort_order": 1
}
```

### Blog Post Entry

```json
{
  "filename": "public_alpha_announcement.md",
  "title": "Announcing LaborForge Public Alpha",
  "subtitle": "Our journey to democratize AI agent development",
  "category": "blog",
  "tags": ["announcement", "alpha", "launch"],
  "author": "LaborForge Team",
  "post_date": "2026-02-01",
  "word_count": 1200,
  "featured": true
}
```

## Full Index Example

```json
{
  "default_category": "documentation",
  "default_rag_enabled": true,
  "collection_name": "laborforge",
  "collection_description": "LaborForge ecosystem documentation",
  "documents": [
    {
      "filename": "LABORFORGE_ONE_PAGER.md",
      "title": "LaborForge One Pager",
      "category": "laborforge",
      "tags": ["overview", "introduction"],
      "word_count": 450,
      "featured": true
    },
    {
      "filename": "CAPABILITY_FABRIC.md",
      "title": "Capability Fabric",
      "subtitle": "How capabilities flow through the platform",
      "category": "documentation",
      "tags": ["architecture", "capabilities"],
      "word_count": 800
    },
    {
      "filename": "USE_CASE_CATALOG.md",
      "title": "Use Case Catalog",
      "category": "documentation",
      "tags": ["use-cases", "examples"],
      "word_count": 1500
    },
    {
      "filename": "public_alpha_announcement.md",
      "title": "Public Alpha Announcement",
      "category": "blog",
      "tags": ["announcement", "launch"],
      "post_date": "2026-02-01",
      "word_count": 1200
    }
  ]
}
```

## Cross-Ecosystem Search

Ecosystems can opt into cross-ecosystem content search:

```yaml
# In ecosystem.yaml
settings:
  content_publicly_searchable: true
```

When enabled, documents in this ecosystem are searchable by agents in other ecosystems. The `source_ecosystem_id` is included in search results for attribution.

## Generating Document Index

For existing document directories, generate an index:

```python
from modules.import_package.reader import PackageReader

reader = PackageReader("imports/packages/platform")
doc_index = reader.get_document_index("admin")

# The reader will generate an index from files if none exists
print(f"Found {len(doc_index.documents)} documents")
```

Or use the file-based approach:
```python
import os
import json
from pathlib import Path

def generate_document_index(docs_path: Path) -> dict:
    """Generate index.json from document directory."""
    documents = []

    for category_dir in docs_path.iterdir():
        if not category_dir.is_dir():
            continue

        for doc_file in category_dir.glob("*.md"):
            # Extract title from first heading
            content = doc_file.read_text()
            title = content.split("\n")[0].lstrip("# ").strip()

            documents.append({
                "filename": doc_file.name,
                "title": title,
                "category": category_dir.name,
                "word_count": len(content.split())
            })

    return {
        "default_category": "documentation",
        "default_rag_enabled": True,
        "documents": documents
    }
```
